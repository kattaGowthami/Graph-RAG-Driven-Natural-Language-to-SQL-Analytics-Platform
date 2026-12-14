"""Builds the LangGraph agent graph.

    START → router ─┬─ small talk / out of scope ─────────────────────────────┐
                    ├─ about the previous answer → explain_previous ─────────┤
                    └─ data_question → load_schema_context → sql_agent         │
                                                               │               │
                         ┌──── retry (max N) ◄── validate_sql ◄┘               │
                         │                         │ ok                        │
                         └──── retry (max N) ◄── execute_sql                   │
                                                   │ ok                        │
                                       ┌───────────┴───────────┐               │
                                  chart_agent            insight_agent         │
                                       └───────────┬───────────┘               │
                                                finalize ◄─────────────────────┘ → END
"""

from __future__ import annotations

from functools import lru_cache

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.graph import nodes
from app.graph.state import AgentState

NODE_LABELS = {
    "router": "Understanding the question",
    "load_schema_context": "Loading schema context",
    "sql_agent": "Writing SQL",
    "validate_sql": "Validating SQL",
    "execute_sql": "Running query",
    "chart_agent": "Designing chart",
    "insight_agent": "Generating insights",
    "explain_previous": "Looking at the previous answer",
    "finalize": "Finishing up",
}


def build_graph(sql_only: bool = False) -> CompiledStateGraph:
    """The full agent graph. `sql_only=True` skips the router, chart and insight agents (used by the SQL accuracy
    evaluation: question -> schema context -> SQL loop -> finalize)."""
    if sql_only:
        return _build_sql_only_graph()
    g = StateGraph(AgentState)
    g.add_node("router", nodes.router)
    g.add_node("load_schema_context", nodes.load_schema_context)
    g.add_node("sql_agent", nodes.sql_agent)
    g.add_node("validate_sql", nodes.validate_sql_node)
    g.add_node("execute_sql", nodes.execute_sql)
    g.add_node("chart_agent", nodes.chart_agent)
    g.add_node("insight_agent", nodes.insight_agent)
    g.add_node("explain_previous", nodes.explain_previous)
    g.add_node("finalize", nodes.finalize)

    g.add_edge(START, "router")
    g.add_conditional_edges("router", nodes.route_after_router,
                            ["load_schema_context", "explain_previous", "finalize"])
    g.add_edge("explain_previous", "finalize")
    g.add_edge("load_schema_context", "sql_agent")
    g.add_conditional_edges("sql_agent", nodes.route_after_sql_agent, ["validate_sql", "finalize"])
    g.add_conditional_edges("validate_sql", nodes.route_after_validate, ["execute_sql", "sql_agent", "finalize"])
    g.add_conditional_edges(
        "execute_sql", nodes.route_after_execute, ["chart_agent", "insight_agent", "sql_agent", "finalize"]
    )
    g.add_edge("chart_agent", "finalize")
    g.add_edge("insight_agent", "finalize")
    g.add_edge("finalize", END)
    return g.compile()


def _build_sql_only_graph() -> CompiledStateGraph:
    g = StateGraph(AgentState)
    g.add_node("load_schema_context", nodes.load_schema_context)
    g.add_node("sql_agent", nodes.sql_agent)
    g.add_node("validate_sql", nodes.validate_sql_node)
    g.add_node("execute_sql", nodes.execute_sql)
    g.add_node("finalize", nodes.finalize)
    g.add_edge(START, "load_schema_context")
    g.add_edge("load_schema_context", "sql_agent")
    g.add_conditional_edges("sql_agent", nodes.route_after_sql_agent, ["validate_sql", "finalize"])
    g.add_conditional_edges("validate_sql", nodes.route_after_validate, ["execute_sql", "sql_agent", "finalize"])
    g.add_conditional_edges("execute_sql", nodes.route_after_execute_sql_only, ["sql_agent", "finalize"])
    g.add_edge("finalize", END)
    return g.compile()


@lru_cache
def get_graph() -> CompiledStateGraph:
    return build_graph()
