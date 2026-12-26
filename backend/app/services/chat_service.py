"""Runs one chat turn: persist the question, stream the agent graph, persist the answer and all logs."""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.datasources import get_datasource
from app.datasources.change_writer import get_change_writer
from app.db.app_db import session_scope
from app.db.models import ChangeRequest, ChatSession, Feedback, Message, QueryRun
from app.graph.builder import NODE_LABELS, get_graph
from app.graph.state import AgentDeps, AgentState, HistoryTurn
from app.llm import get_agent_llm
from app.schemas.agents import ChangeProposal, ChartSpec, InsightReport, QueryResult
from app.schemas.api import ChangeOut, FeedbackOut, MessageOut, PastAnswer, RunResult, StreamEvent
from app.services.change_requests import save_proposal
from app.services.memory import past_answers, search_past
from app.services.metadata import get_schema_provider
from app.services.reference_date import get_as_of
from app.services.run_tracker import RunTracker

log = logging.getLogger(__name__)

PREVIEW_ROWS = 500
HISTORY_STATUSES = ("success", "clarification", "pending_change")


class ChatError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# --------------------------------------------------------------------------- serialization


def run_to_result(run: QueryRun, feedback: Feedback | None = None,
                  change: ChangeRequest | None = None, past: list[PastAnswer] | None = None) -> RunResult:
    return RunResult(
        run_id=run.id,
        status=run.status,
        intent=run.intent,
        sql=run.final_sql,
        columns=run.result_columns or [],
        rows=run.result_preview or [],
        row_count=run.row_count,
        chart=ChartSpec.model_validate(run.chart_spec) if run.chart_spec else None,
        insights=InsightReport.model_validate(run.insights) if run.insights else None,
        error=run.error,
        latency_ms=run.latency_ms,
        sql_attempts=run.sql_attempts,
        feedback=FeedbackOut.model_validate(feedback) if feedback else None,
        change=ChangeOut.from_change(change) if change else None,
        past_answers=past or [],
    )


def message_to_out(msg: Message, run: QueryRun | None, feedback: Feedback | None = None,
                   change: ChangeRequest | None = None, past: list[PastAnswer] | None = None) -> MessageOut:
    return MessageOut(
        id=msg.id,
        role=msg.role,  # type: ignore[arg-type]
        content=msg.content,
        created_at=msg.created_at,
        result=run_to_result(run, feedback, change, past) if run is not None else None,
    )


def saved_past_answers(db: Session, run: QueryRun) -> list[PastAnswer]:
    """Looked up on every read, so an answer from a chat deleted since then is gone here too."""
    return past_answers(db, run.user_id, [uuid.UUID(i) for i in run.recalled_run_ids or []])


# --------------------------------------------------------------------------- chat turn


def _title_from(question: str) -> str:
    q = " ".join(question.split())
    return q if len(q) <= 60 else q[:57].rstrip() + "…"


def _sse_progress(node: str, update: dict[str, Any], state: dict[str, Any]) -> StreamEvent:
    """Progress event for one finished graph node. Results are streamed as soon as they exist:
    the table right after execute_sql, the chart and the insights as each agent finishes."""
    data: dict[str, Any] = {}
    if node == "router":
        data = {"intent": update.get("intent")}
    elif node == "sql_agent":
        data = {"attempt": update.get("attempts"), "sql": update.get("candidate_sql")}
    elif node in ("validate_sql", "execute_sql") and update.get("error"):
        data = {"error": update.get("error")}
    elif node == "execute_sql" and isinstance(result := update.get("result"), QueryResult):
        data = {
            "sql": state.get("validated_sql"),
            "row_count": result.row_count,
            "truncated": result.truncated,
            "columns": [c.model_dump() for c in result.columns],
            "rows": result.rows[:PREVIEW_ROWS],
            "sql_attempts": state.get("attempts"),
        }
    elif node == "chart_agent" and isinstance(chart := update.get("chart"), ChartSpec):
        data = {"chart": chart.model_dump()}
    elif node == "insight_agent" and isinstance(insights := update.get("insights"), InsightReport):
        data = {"insights": insights.model_dump()}
    return StreamEvent(type="progress", node=node, label=NODE_LABELS.get(node, node), data=data or None)


def run_chat_turn(user_id: uuid.UUID, question: str, session_id: uuid.UUID | None,
                  role: str = "viewer") -> Iterator[StreamEvent]:
    """Stream one turn. The work runs in its own thread, so it finishes and is saved even if the user closes the tab
    and nobody reads the events any more."""
    turn = _chat_turn(user_id, question, session_id, role)
    yield next(turn)  # saves the question; ownership errors are raised here

    events: queue.Queue[StreamEvent | Exception | None] = queue.Queue()

    def work() -> None:
        try:
            for event in turn:
                events.put(event)
        except Exception as e:  # noqa: BLE001 - handed to the reader below
            log.exception("Chat turn failed")
            events.put(e)
        finally:
            events.put(None)

    threading.Thread(target=work, name="chat-turn", daemon=True).start()
    while (event := events.get()) is not None:
        if isinstance(event, Exception):
            raise event
        yield event


def close_abandoned_runs(older_than: timedelta = timedelta(hours=1)) -> int:
    """Runs still marked "running" long after they started belong to a server that was stopped: mark them failed."""
    with session_scope() as db:
        return db.execute(
            update(QueryRun)
            .where(QueryRun.status == "running", QueryRun.started_at < datetime.now(UTC) - older_than)
            .values(status="failed", error="The server stopped before this answer was finished.")
        ).rowcount


def _chat_turn(user_id: uuid.UUID, question: str, session_id: uuid.UUID | None, role: str) -> Iterator[StreamEvent]:
    settings = get_settings()
    question = question.strip()

    # 1) persist the question and open a process-level run
    with session_scope() as db:
        if session_id is None:
            chat = ChatSession(user_id=user_id, title=_title_from(question))
            db.add(chat)
            db.flush()
        else:
            chat = db.get(ChatSession, session_id)
            if chat is None or chat.user_id != user_id or chat.is_deleted:
                raise ChatError(404, "Chat session not found")
            if chat.title == "New chat":
                chat.title = _title_from(question)

        previous = db.scalars(
            select(QueryRun)
            .where(QueryRun.session_id == chat.id, QueryRun.status.in_(HISTORY_STATUSES))
            .order_by(QueryRun.started_at.desc())
            .limit(settings.history_turns)
        ).all()
        history = [HistoryTurn(question=r.question, sql=r.final_sql, answer=r.answer_text,
                               rows=(r.result_preview or [])[:50], row_count=r.row_count, chart=r.chart_spec,
                               asked_clarification=r.status == "clarification")
                   for r in reversed(previous)]

        user_msg = Message(session_id=chat.id, role="user", content=question)
        run = QueryRun(user_id=user_id, session_id=chat.id, question=question, status="running",
                       schema_context_mode=settings.schema_context_mode)
        db.add_all([user_msg, run])
        db.flush()
        user_msg.run_id = run.id
        chat.updated_at = datetime.now(UTC)
        ids = {"session_id": str(chat.id), "session_title": chat.title,
               "user_message_id": str(user_msg.id), "run_id": str(run.id)}
        run_id, chat_id = run.id, chat.id

    yield StreamEvent(type="session", data=ids)

    # 2) run the agent graph, streaming node updates
    tracker = RunTracker(run_id)
    state: dict[str, Any] = AgentState(run_id=str(run_id), question=question, history=history).model_dump()
    started = time.perf_counter()
    crash: str | None = None
    try:
        datasource = get_datasource()
        deps = AgentDeps(llm=get_agent_llm(), datasource=datasource, tracker=tracker,
                         schema_provider=get_schema_provider(), settings=settings,
                         as_of=get_as_of(settings, datasource), user_role=role, change_writer=get_change_writer(),
                         recall=lambda text: search_past(user_id, text, exclude_run=run_id))
        for chunk in get_graph().stream(
            AgentState(run_id=str(run_id), question=question, history=history),
            config={"configurable": {"deps": deps}, "recursion_limit": 40},
            stream_mode="updates",
        ):
            for node, changes in chunk.items():
                if not changes:
                    continue
                state.update(changes)
                yield _sse_progress(node, changes, state)
    except Exception as e:  # unexpected failure inside the graph
        log.exception("Agent graph crashed for run %s", run_id)
        crash = f"Internal error: {e}"
    latency_ms = int((time.perf_counter() - started) * 1000)

    # 3) persist the answer + process-level metrics
    result: QueryResult | None = state.get("result")
    chart: ChartSpec | None = state.get("chart")
    insights: InsightReport | None = state.get("insights")
    proposal: ChangeProposal | None = state.get("change")
    status = "failed" if crash else state.get("status", "failed")
    if status == "running":
        status = "failed"
    answer = crash or state.get("answer_text") or "Something went wrong."

    with session_scope() as db:
        run = db.get(QueryRun, run_id)
        assert run is not None
        run.status = status
        run.intent = state.get("intent")
        run.standalone_question = state.get("standalone_question")
        run.recalled_run_ids = state.get("recalled_run_ids") or None
        run.schema_context_mode = state.get("schema_mode") or run.schema_context_mode
        run.schema_context_chars = len(state["schema_context"]) if state.get("schema_context") else None
        run.final_sql = proposal.sql if proposal else state.get("validated_sql") or state.get("candidate_sql")
        run.sql_attempts = state.get("attempts", 0)
        run.row_count = result.row_count if result else None
        run.result_columns = [c.model_dump() for c in result.columns] if result else None
        run.result_preview = result.rows[:PREVIEW_ROWS] if result else None
        run.chart_spec = chart.model_dump() if chart else None
        run.insights = insights.model_dump() if insights else None
        run.answer_text = answer
        run.error = crash or (state.get("error") if status == "failed" else None)
        run.prompt_tokens = tracker.prompt_tokens
        run.completion_tokens = tracker.completion_tokens
        run.latency_ms = latency_ms
        run.finished_at = datetime.now(UTC)

        assistant = Message(session_id=chat_id, role="assistant", content=answer, run_id=run_id)
        db.add(assistant)
        chat = db.get(ChatSession, chat_id)
        if chat is not None:
            chat.updated_at = datetime.now(UTC)
        db.flush()
        change = None
        if proposal is not None and status == "pending_change":
            change = save_proposal(db, proposal, run_id=run_id, user_id=user_id,
                                   request_text=state.get("standalone_question") or question)
        db.refresh(assistant)
        out = message_to_out(assistant, run, change=change, past=saved_past_answers(db, run))

    yield StreamEvent(type="final", data={**ids, "assistant_message": out.model_dump(mode="json")})
