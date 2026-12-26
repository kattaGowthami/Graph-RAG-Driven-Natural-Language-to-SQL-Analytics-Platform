"""LangGraph nodes: router, schema context, SQL agent (+ validate/execute loop), chart agent, insight agent."""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.datasources.change_writer import ChangeError
from app.datasources.sqlalchemy_source import infer_kind
from app.graph import prompts
from app.graph.state import AgentDeps, AgentState, SQLAttempt
from app.llm.base import LLMError
from app.schemas.agents import (
    ChangeGeneration,
    ChangeProposal,
    ChartSpec,
    FollowUpAnswer,
    InsightDraft,
    InsightReport,
    IntentDecision,
    QueryResult,
    SQLGeneration,
)
from app.services.assumptions import sql_assumptions
from app.services.facts import compute_facts
from app.services.memory import is_recall_request
from app.services.metadata import get_full_provider, load_catalog
from app.services.number_verification import check_numbers, numbers_in_rows
from app.services.sql_validator import validate_change, validate_sql, values_not_from_user


def _deps(config: RunnableConfig) -> AgentDeps:
    return config["configurable"]["deps"]


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _history_dicts(state: AgentState) -> list[dict]:
    return [t.model_dump() for t in state.history]


# --------------------------------------------------------------------------- router


def _router_system() -> str:
    catalog = load_catalog()
    info = catalog.dataset
    return prompts.ROUTER_SYSTEM.format(subject=info.subject, topics=info.topics,
                                        tables=", ".join(t.name for t in catalog.tables))


def _greeting() -> str:
    areas = load_catalog().dataset.areas
    return f"Hello! Ask me about {areas}." if areas else "Hello! Ask me anything about your data."


def _vague_question() -> str:
    areas = load_catalog().dataset.areas
    return f"Which part do you mean: {areas}?" if areas else "Which part of the data do you mean?"


def router(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    d = _deps(config)
    start = time.perf_counter()
    if d.recall is not None and is_recall_request(state.question):  # plain code: instant, and no model can misread it
        d.tracker.record(node="router", agent="system", status="ok", latency_ms=_ms(start),
                         input={"question": state.question}, output={"intent": "recall_past"})
        return {"intent": "recall_past", "standalone_question": state.question}
    user = prompts.format_history(_history_dicts(state)) + f"Latest message: {state.question}"
    try:
        decision, usage = d.llm.invoke(agent="router", schema=IntentDecision, system=_router_system(), user=user)
    except LLMError as e:
        # Router failure should not block analytics: assume it is a data question.
        d.tracker.record(node="router", agent="router", model=d.llm.describe("router"), status="error",
                         latency_ms=_ms(start), input={"question": state.question}, error=str(e))
        return {"intent": "data_question", "standalone_question": state.question}

    d.tracker.record(node="router", agent="router", status="ok", latency_ms=_ms(start), usage=usage,
                     input={"question": state.question, "history_turns": len(state.history)}, output=decision)
    standalone = decision.standalone_question.strip()
    if not standalone:
        # A short answer such as "60000" means nothing without the question(s) it answers.
        standalone = state.question
        for turn in reversed(state.history):
            if not turn.asked_clarification:
                break
            standalone = f"{turn.question} ({turn.answer} {standalone})"
    intent, reply = _check_intent(decision.intent, decision.reply.strip(), standalone, state, d)
    return {"intent": intent, "reply": reply or None, "standalone_question": standalone}


_CHANGE_VERB = re.compile(
    r"\b(add|insert|create|register|update|change|set|edit|modify|delete|remove|correct|fix|mark|increase|decrease"
    r"|raise|lower|reduce|rename|activate|deactivate|cancel|assign|move|replace)\w*\b", re.IGNORECASE)


# "remove cancelled invoices and show it by region" changes the question, not the data.
_READ_VERB = re.compile(
    r"\b(show|list|display|compare|chart|plot|graph|group|break|split|filter|sort)\b", re.IGNORECASE)
_GREETING = re.compile(r"^\W*(hi|hello|hey|thanks|thank you|good (morning|afternoon|evening))\W*$", re.IGNORECASE)

# Whole messages with no subject at all. Small models rarely ask back on their own.
_VAGUE = re.compile(
    r"^\W*((can you |please )*(show|give|tell)( me| us)?|what about|how is|how's|what is|what's)?\s*"
    r"(the|our|my|some|a)?\s*"
    r"(overall |latest |current )?(performance|numbers|status|data|report|stats|statistics|details|results|info)\W*$"
    r"|^\W*how are (we|things)( doing| going)?\W*$", re.IGNORECASE)


def _check_intent(intent: str, reply: str, standalone: str, state: AgentState, d: AgentDeps) -> tuple[str, str]:
    """Plain-code rules on top of the model's choice: small models get some wrong."""
    last = state.history[-1] if state.history else None
    asked_before = last is not None and last.asked_clarification
    if _GREETING.match(state.question):
        return "small_talk", reply or _greeting()
    if not state.history and _VAGUE.match(state.question):
        return "needs_clarification", (reply if intent == "needs_clarification" and reply else
                                       _vague_question())
    if intent == "needs_clarification" and (asked_before or not reply):
        return "data_question", ""  # never ask twice in a row: answer with the best reading
    if intent == "data_change":
        said = f"{state.question} {standalone} {last.question if asked_before and last else ''}"
        if not _CHANGE_VERB.search(said) or _READ_VERB.search(state.question):
            return "data_question", ""
        if d.change_writer is None:
            return "change_denied", "This assistant is read-only here: data changes are switched off on this server."
        if d.user_role not in ("editor", "admin"):
            return "change_denied", ("Your role is viewer, so you can ask questions but not request data changes. "
                                     "Ask an admin for the editor role.")
    return intent, reply


def route_after_router(state: AgentState) -> str:
    if state.intent == "recall_past":
        return "recall_past"
    if state.intent == "about_previous_result" and any(t.rows for t in state.history):
        return "explain_previous"
    if state.intent in ("data_question", "about_previous_result", "data_change"):
        return "load_schema_context"
    return "finalize"


def route_after_schema(state: AgentState) -> str:
    return "change_agent" if state.intent == "data_change" else "sql_agent"


# --------------------------------------------------------------------------- schema context


def load_schema_context(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Full schema (baseline) or Graph RAG retrieval, depending on SCHEMA_CONTEXT_MODE."""
    d = _deps(config)
    start = time.perf_counter()
    question = state.standalone_question or state.question
    previous_sql = next((t.sql for t in reversed(state.history) if t.sql), None)
    status, error = "ok", None
    try:
        ctx = d.schema_provider.get_context(question, previous_sql=previous_sql)
    except Exception as e:  # noqa: BLE001 - e.g. Neo4j unreachable mid-run
        if not d.settings.graph_rag_fallback_full:
            raise
        status, error = "fallback", f"{d.schema_provider.mode} failed, used the full schema: {e}"
        ctx = get_full_provider().get_context(question)
    d.tracker.record(node="load_schema_context", agent="system", status=status, latency_ms=_ms(start),
                     input={"mode": ctx.mode, "question": question, "previous_sql": bool(previous_sql)},
                     output={"tables": ctx.tables, "chars": len(ctx.text), "approx_tokens": len(ctx.text) // 4,
                             **ctx.details},
                     error=error)
    return {"schema_mode": ctx.mode, "schema_context": ctx.text,
            "allowed_tables": ctx.allowed_tables or ctx.tables}


# --------------------------------------------------------------------------- SQL agent loop


def sql_agent(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    d = _deps(config)
    attempt = state.attempts + 1
    start = time.perf_counter()
    ds = d.datasource
    schema_rule = (f"- Tables are in schema `{ds.schema}` (the default schema is set, so unqualified names work)."
                   if ds.schema else "- Use unqualified table names.")
    system = prompts.SQL_SYSTEM.format(
        dialect_name=ds.display_name,
        schema_rule=schema_rule,
        today=(f"{d.as_of.isoformat()} (the latest day in the data)" if d.as_of else dt.date.today().isoformat()),
        dialect_hints=prompts.DIALECT_HINTS.get(ds.dialect, ""),
        dataset_rules="".join(f"- {r}\n" for r in load_catalog().dataset.sql_rules),
        schema_context=state.schema_context,
    )
    retry = ""
    if state.failed_attempts:
        listed = "\n".join(
            f"Attempt {i}:\n{a.sql}\nError ({a.stage}): {a.error}\n" for i, a in enumerate(state.failed_attempts, 1)
        )
        retry = prompts.SQL_RETRY.format(attempts=listed)
    user = prompts.SQL_USER.format(
        history=prompts.format_history(_history_dicts(state)),
        question=state.standalone_question or state.question,
        retry=retry,
    )
    try:
        gen, usage = d.llm.invoke(agent="sql", schema=SQLGeneration, system=system, user=user)
    except LLMError as e:
        d.tracker.record(node="sql_agent", agent="sql", model=d.llm.describe("sql"), status="error",
                         attempt=attempt, latency_ms=_ms(start), input={"user_prompt": user}, error=str(e))
        return {"attempts": attempt, "candidate_sql": None, "error": str(e), "error_stage": "llm"}

    d.tracker.record(node="sql_agent", agent="sql", status="ok", attempt=attempt, latency_ms=_ms(start),
                     usage=usage, input={"user_prompt": user, "is_retry": bool(state.failed_attempts)}, output=gen)
    return {"attempts": attempt, "candidate_sql": gen.sql, "sql_reasoning": gen.reasoning,
            "error": None, "error_stage": None}


def route_after_sql_agent(state: AgentState) -> str:
    return "finalize" if state.error_stage == "llm" else "validate_sql"


def validate_sql_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    d = _deps(config)
    start = time.perf_counter()
    outcome = validate_sql(
        state.candidate_sql or "",
        allowed_tables=set(state.allowed_tables),
        schema=d.datasource.schema,
        max_rows=d.settings.max_result_rows,
        dialect=d.datasource.dialect,
        as_of=d.as_of,
    )
    d.tracker.record(node="validate_sql", agent="system", status="ok" if outcome.ok else "error",
                     attempt=state.attempts, latency_ms=_ms(start), input={"sql": state.candidate_sql},
                     output=outcome, error=outcome.error)
    if outcome.ok:
        return {"validated_sql": outcome.sql, "error": None, "error_stage": None}
    failed = [*state.failed_attempts, SQLAttempt(sql=state.candidate_sql or "", error=outcome.error or "",
                                                 stage="validation")]
    return {"validated_sql": None, "error": outcome.error, "error_stage": "validation", "failed_attempts": failed}


def _retry_or_finalize(state: AgentState, config: RunnableConfig) -> str:
    return "sql_agent" if state.attempts < _deps(config).settings.max_sql_attempts else "finalize"


def route_after_validate(state: AgentState, config: RunnableConfig) -> str:
    return "execute_sql" if state.validated_sql else _retry_or_finalize(state, config)


def execute_sql(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    d = _deps(config)
    start = time.perf_counter()
    sql = state.validated_sql or ""
    try:
        result = d.datasource.run_readonly_query(sql)
    except Exception as e:  # DB errors go back to the SQL agent
        msg = _db_error_message(e)
        d.tracker.record(node="execute_sql", agent="system", status="error", attempt=state.attempts,
                         latency_ms=_ms(start), input={"sql": sql}, error=msg)
        failed = [*state.failed_attempts, SQLAttempt(sql=sql, error=msg, stage="execution")]
        return {"error": msg, "error_stage": "execution", "failed_attempts": failed}

    d.tracker.record(node="execute_sql", agent="system", status="ok", attempt=state.attempts,
                     latency_ms=_ms(start), input={"sql": sql},
                     output={"row_count": result.row_count, "truncated": result.truncated,
                             "columns": [c.model_dump() for c in result.columns]})
    return {"result": result, "error": None, "error_stage": None}


def _db_error_message(e: Exception) -> str:
    orig = getattr(e, "orig", None)
    text = str(orig or e)
    return " ".join(text.split("\n")[:3]).strip()[:800]


def route_after_execute(state: AgentState, config: RunnableConfig) -> str | list[str]:
    if state.result is not None:
        return ["chart_agent", "insight_agent"]  # run in parallel
    return _retry_or_finalize(state, config)


def route_after_execute_sql_only(state: AgentState, config: RunnableConfig) -> str:
    return "finalize" if state.result is not None else _retry_or_finalize(state, config)


# --------------------------------------------------------------------------- data changes (proposal only)


def change_agent(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Write ONE insert/update/delete for the user's instruction, or ask for the missing details."""
    d = _deps(config)
    attempt = state.attempts + 1
    start = time.perf_counter()
    ds = d.datasource
    schema_rule = (f"- Tables are in schema `{ds.schema}` (the default schema is set, so unqualified names work)."
                   if ds.schema else "- Use unqualified table names.")
    system = prompts.CHANGE_SYSTEM.format(dialect_name=ds.display_name, schema_rule=schema_rule,
                                          schema_context=state.schema_context)
    retry = ""
    if state.failed_attempts:
        retry = prompts.SQL_RETRY.format(attempts="\n".join(
            f"Attempt {i}:\n{a.sql}\nError: {a.error}\n" for i, a in enumerate(state.failed_attempts, 1)))
    user = prompts.CHANGE_USER.format(question=state.standalone_question or state.question, retry=retry)
    try:
        gen, usage = d.llm.invoke(agent="sql", schema=ChangeGeneration, system=system, user=user)
    except LLMError as e:
        d.tracker.record(node="change_agent", agent="sql", model=d.llm.describe("sql"), status="error",
                         attempt=attempt, latency_ms=_ms(start), input={"user_prompt": user}, error=str(e))
        return {"attempts": attempt, "candidate_sql": None, "error": str(e), "error_stage": "llm"}
    d.tracker.record(node="change_agent", agent="sql", status="ok", attempt=attempt, latency_ms=_ms(start),
                     usage=usage, input={"user_prompt": user}, output=gen)
    if not gen.sql.strip():
        ask = gen.missing_details.strip() or "Which record should change, and what is the new value?"
        return {"attempts": attempt, "intent": "needs_clarification", "reply": ask, "error": None,
                "error_stage": None}
    return {"attempts": attempt, "candidate_sql": gen.sql, "sql_reasoning": gen.explanation, "error": None,
            "error_stage": None}


def route_after_change_agent(state: AgentState) -> str:
    return "preview_change" if state.intent == "data_change" and state.error_stage != "llm" else "finalize"


def preview_change(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Check the statement, then try it in a transaction that is always rolled back, to see the affected rows."""
    d = _deps(config)
    start = time.perf_counter()
    catalog = load_catalog()
    keys = {t.name: t.primary_key for t in catalog.tables if t.primary_key}
    # The tables found for the question are only a hint; the checker accepts any table of the schema.
    plan, error = validate_change(state.candidate_sql or "", allowed_tables=catalog.table_names,
                                  schema=d.datasource.schema, primary_keys=keys, dialect=d.datasource.dialect)
    if plan is not None and (missing := values_not_from_user(plan.sql, _said_by_user(state), d.datasource.dialect)):
        names = [m.replace("_", " ") for m in missing if m]
        ask = (f"What should the {' and the '.join(names)} be?" if names else
               "Which record exactly do you mean? Please give its ID or full name.")
        d.tracker.record(node="preview_change", agent="system", status="error", attempt=state.attempts,
                         latency_ms=_ms(start), input={"sql": state.candidate_sql},
                         error=f"Value not given by the user: {', '.join(names) or 'record selection'}")
        return {"intent": "needs_clarification", "reply": ask, "error": None, "error_stage": None}
    stage, preview = "validation", None
    if plan is not None:
        assert d.change_writer is not None  # checked by the router
        try:
            preview = d.change_writer.preview(plan, keys.get(plan.table))
        except ChangeError as e:  # nothing matches, too many rows: rewriting would only change what the user asked
            error, stage = str(e), "blocked"
        except Exception as e:  # noqa: BLE001 - database error
            error = _db_error_message(e)
            broken_rule = getattr(getattr(e, "orig", None), "sqlstate", None) in ("23503", "23514", "42501")
            stage = "blocked" if broken_rule else "execution"
    d.tracker.record(node="preview_change", agent="system", status="ok" if preview else "error",
                     attempt=state.attempts, latency_ms=_ms(start), input={"sql": state.candidate_sql},
                     output={"operation": plan.operation, "table": plan.table,
                             "affected_rows": preview.affected} if plan and preview else None, error=error)
    if plan is None or preview is None:
        failed = [*state.failed_attempts, SQLAttempt(sql=state.candidate_sql or "", error=error or "",
                                                     stage="validation" if stage == "validation" else "execution")]
        return {"error": error, "error_stage": stage, "failed_attempts": failed}
    return {"error": None, "error_stage": None, "change": ChangeProposal(
        operation=plan.operation, table=plan.table, sql=plan.sql, explanation=state.sql_reasoning or "",
        affected_rows=preview.affected, before_rows=preview.before, after_rows=preview.after)}


def _said_by_user(state: AgentState) -> str:
    """Only words the user typed and data already shown to them. Not the router's rewrite: that is model output."""
    shown = [str(v) for t in state.history for r in t.rows for v in r.values() if isinstance(v, str)]
    return "\n".join([*(t.question for t in state.history), state.question, *shown])


def route_after_preview(state: AgentState, config: RunnableConfig) -> str:
    if state.change is not None or state.intent == "needs_clarification" or state.error_stage == "blocked":
        return "finalize"
    return "change_agent" if state.attempts < _deps(config).settings.max_sql_attempts else "finalize"


# --------------------------------------------------------------------------- chart agent


def _numeric_cols(result: QueryResult) -> list[str]:
    return [c.name for c in result.columns if c.kind == "number"]


def heuristic_chart(question: str, result: QueryResult) -> ChartSpec:
    cols = result.columns
    nums = _numeric_cols(result)
    dims = [c for c in cols if c.kind != "number"]
    if result.row_count == 0 or not nums:
        return ChartSpec(chart_type="table", title=question[:80], reasoning="No numeric data to plot.")
    if result.row_count == 1 and len(cols) <= 2 and len(nums) >= 1:
        return ChartSpec(chart_type="kpi", title=question[:80], y_fields=nums[:1], reasoning="Single value.")
    if dims:
        x = dims[0]
        if x.kind == "date":
            return ChartSpec(chart_type="line", title=question[:80], x_field=x.name, y_fields=nums[:3],
                             series_field=dims[1].name if len(dims) > 1 else None, reasoning="Time series.")
        kind = "horizontal_bar" if result.row_count > 12 else "bar"
        return ChartSpec(chart_type=kind, title=question[:80], x_field=x.name, y_fields=nums[:2],
                         reasoning="Compare categories.")
    if len(nums) >= 2:
        return ChartSpec(chart_type="scatter", title=question[:80], x_field=nums[0], y_fields=[nums[1]])
    return ChartSpec(chart_type="table", title=question[:80])


def _sanitize_chart(spec: ChartSpec, result: QueryResult, question: str) -> ChartSpec:
    names = {c.name for c in result.columns}
    nums = set(_numeric_cols(result))
    if spec.chart_type == "table":
        return spec
    y = [f for f in spec.y_fields if f in nums]
    x = spec.x_field if spec.x_field in names else None
    series = spec.series_field if spec.series_field in names and spec.series_field != x else None
    if spec.chart_type == "kpi":
        return spec.model_copy(update={"y_fields": y or _numeric_cols(result)[:1]})
    if not y or (x is None and spec.chart_type != "scatter"):
        return heuristic_chart(question, result)
    return spec.model_copy(update={"x_field": x, "y_fields": y, "series_field": series})


def chart_agent(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    d = _deps(config)
    result = state.result
    assert result is not None
    question = state.standalone_question or state.question
    start = time.perf_counter()

    # Trivial shapes do not need an LLM call.
    if result.row_count <= 1 or not _numeric_cols(result):
        spec = heuristic_chart(question, result)
        d.tracker.record(node="chart_agent", agent="chart", model="heuristic", status="ok",
                         latency_ms=_ms(start), input={"row_count": result.row_count}, output=spec)
        return {"chart": spec}

    user = prompts.CHART_USER.format(
        question=question,
        columns=", ".join(f"{c.name}: {c.kind}" for c in result.columns),
        row_count=result.row_count,
        sample=json.dumps(result.rows[:5], default=str),
    )
    try:
        spec, usage = d.llm.invoke(agent="chart", schema=ChartSpec,
                                   system=prompts.CHART_SYSTEM, user=user)
        final = _sanitize_chart(spec, result, question)
        d.tracker.record(node="chart_agent", agent="chart", status="ok", latency_ms=_ms(start), usage=usage,
                         input={"user_prompt": user}, output={"llm": spec.model_dump(), "final": final.model_dump()})
    except LLMError as e:
        final = heuristic_chart(question, result)
        d.tracker.record(node="chart_agent", agent="chart", model=d.llm.describe("chart"), status="error",
                         latency_ms=_ms(start), input={"user_prompt": user}, output={"fallback": final.model_dump()},
                         error=str(e))
    return {"chart": final}


# --------------------------------------------------------------------------- insight agent


def insight_agent(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Explain the result: facts computed in Python -> LLM writes a structured explanation -> every number in it is
    checked against the data (one retry if some don't match) -> assumptions read from the SQL are attached."""
    d = _deps(config)
    result = state.result
    assert result is not None
    question = state.standalone_question or state.question
    assumptions = sql_assumptions(state.validated_sql or "", load_catalog(), question)
    if result.row_count == 0:  # nothing to analyse: answer instantly instead of calling the model
        report = InsightReport(
            summary="The query ran successfully but returned no rows: no data matches this question.",
            follow_up_questions=["What date range does the data cover?",
                                 "Show the same question without filters"],
            assumptions=assumptions,
        )
        d.tracker.record(node="insight_agent", agent="insight", model="rule:empty_result", status="ok",
                         latency_ms=0, input={"row_count": 0}, output=report)
        return {"insights": report}

    facts = compute_facts(result)
    shown = min(result.row_count, 30)
    user = prompts.INSIGHT_USER.format(
        question=question,
        sql=state.validated_sql,
        facts=facts.render(),
        row_count=result.row_count,
        truncated=", truncated" if result.truncated else "",
        columns=", ".join(c.name for c in result.columns),
        shown=shown,
        rows="\n".join(json.dumps(r, default=str) for r in result.rows[:shown]),
    )
    allowed = numbers_in_rows(result.rows) + facts.numbers
    context = f"{question}\n{state.validated_sql}"
    system = prompts.INSIGHT_SYSTEM.format(subject=load_catalog().dataset.subject)
    draft, check, prompt = None, None, user
    for attempt in (1, 2):
        start = time.perf_counter()
        try:
            draft, usage = d.llm.invoke(agent="insight", schema=InsightDraft, system=system,
                                        user=prompt)
        except LLMError as e:
            d.tracker.record(node="insight_agent", agent="insight", model=d.llm.describe("insight"), status="error",
                             attempt=attempt, latency_ms=_ms(start), input={"user_prompt": prompt}, error=str(e))
            break
        check = check_numbers(_draft_text(draft), allowed, context)
        d.tracker.record(node="insight_agent", agent="insight", status="ok", attempt=attempt, latency_ms=_ms(start),
                         usage=usage, input={"user_prompt": prompt},
                         output={**draft.model_dump(), "numbers_checked": check.checked,
                                 "unverified_numbers": check.unverified})
        if check.ok:
            break
        prompt = user + prompts.INSIGHT_RETRY.format(numbers=", ".join(check.unverified))

    if draft is None:
        report = InsightReport(
            summary=f"The query returned {result.row_count} row(s). Automatic insights are unavailable right now.",
            key_findings=facts.lines[1:4], assumptions=assumptions, facts=facts.lines)
    else:
        report = InsightReport(**draft.model_dump(), assumptions=assumptions, facts=facts.lines,
                               numbers_checked=check.checked if check else 0,
                               unverified_numbers=check.unverified if check else [])
    return {"insights": report}


def _draft_text(draft: InsightDraft) -> str:
    return "\n".join([draft.summary, *draft.key_findings, *draft.recommendations])


# --------------------------------------------------------------------------- questions about the previous answer


def explain_previous(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Answer "explain this chart / why is X low / what does this SQL do" from the previous result, no new query."""
    d = _deps(config)
    prev = next(t for t in reversed(state.history) if t.rows)
    from app.schemas.agents import ColumnInfo  # local: only needed here

    result = QueryResult(columns=[ColumnInfo(name=k, kind=infer_kind([r.get(k) for r in prev.rows]))
                                  for k in prev.rows[0]],
                         rows=prev.rows, row_count=prev.row_count or len(prev.rows))
    facts = compute_facts(result)
    shown = min(len(prev.rows), 30)
    user = prompts.FOLLOW_UP_USER.format(
        question=prev.question, sql=prev.sql, chart=json.dumps(prev.chart) if prev.chart else "none",
        summary=prev.answer or "", facts=facts.render(), shown=shown, row_count=result.row_count,
        rows="\n".join(json.dumps(r, default=str) for r in prev.rows[:shown]), new_question=state.question)
    start = time.perf_counter()
    try:
        system = prompts.FOLLOW_UP_SYSTEM.format(subject=load_catalog().dataset.subject)
        ans, usage = d.llm.invoke(agent="insight", schema=FollowUpAnswer, system=system, user=user)
    except LLMError as e:
        d.tracker.record(node="explain_previous", agent="insight", model=d.llm.describe("insight"), status="error",
                         latency_ms=_ms(start), input={"user_prompt": user}, error=str(e))
        return {"reply": f"I couldn't answer that right now: {e}"}
    check = check_numbers(ans.answer, numbers_in_rows(prev.rows) + facts.numbers, f"{prev.question}\n{prev.sql}")
    d.tracker.record(node="explain_previous", agent="insight", status="ok", latency_ms=_ms(start), usage=usage,
                     input={"user_prompt": user},
                     output={**ans.model_dump(), "numbers_checked": check.checked,
                             "unverified_numbers": check.unverified})
    reply = ans.answer
    if check.unverified:
        reply += f"\n\n(Note: I couldn't verify these numbers against the data: {', '.join(check.unverified)}.)"
    return {"reply": reply}


# --------------------------------------------------------------------------- finalize


def recall_past(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Search the user's own earlier answers. No model writes the reply, so nothing can be made up."""
    d = _deps(config)
    assert d.recall is not None  # the router only comes here when it is set
    start = time.perf_counter()
    try:
        found = d.recall(state.question)
    except Exception as e:  # noqa: BLE001 - a broken search must not look like "nothing found"
        d.tracker.record(node="recall_past", agent="system", status="error", latency_ms=_ms(start), error=str(e))
        return {"reply": "I couldn't search your past questions just now. Please try again."}
    d.tracker.record(node="recall_past", agent="system", status="ok", latency_ms=_ms(start),
                     output={"found": len(found.run_ids)})
    return {"reply": found.message, "recalled_run_ids": [str(i) for i in found.run_ids]}


def finalize(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    d = _deps(config)
    explained = state.intent == "about_previous_result" and state.result is None and state.attempts == 0
    if state.intent in ("small_talk", "out_of_scope", "change_denied", "recall_past") or explained:
        status = "answered"
        text = state.reply or f"I can answer questions about the {load_catalog().dataset.subject} data."
    elif state.intent == "needs_clarification":
        status = "clarification"
        text = state.reply or "Could you tell me a bit more about what you need?"
    elif state.change is not None:
        status = "pending_change"
        n = state.change.affected_rows
        text = (f"I prepared this {state.change.operation} on {state.change.table} ({n} row{'s' if n != 1 else ''}). "
                "Nothing has changed yet: an admin has to approve it first.")
    elif state.result is not None:
        status = "success"
        text = state.insights.summary if state.insights else f"Returned {state.result.row_count} rows."
    else:
        status = "failed"
        if state.error_stage == "llm":
            text = f"The language model is not available: {state.error}"
        elif state.intent == "data_change":
            text = f"I couldn't prepare that change, so nothing was requested. {state.error}"
        else:
            text = (f"Sorry, I couldn't produce a working query after {state.attempts} attempt(s). "
                    f"Last error: {state.error}")
    d.tracker.record(node="finalize", agent="system", status="ok", latency_ms=0,
                     output={"status": status, "attempts": state.attempts})
    return {"status": status, "answer_text": text}
