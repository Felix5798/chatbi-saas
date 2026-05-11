"""ChatBI LangGraph：状态定义、条件路由、状态图与同步/流式入口。"""

from __future__ import annotations

import operator
from collections.abc import Iterator, Mapping
from typing import Annotated, Any, Literal, TypedDict

from env import load_dotenv_if_available

load_dotenv_if_available()

from langgraph.graph import END, START, StateGraph

MAX_SQL_ATTEMPTS = 3
TEMPLATE_SINGLE_TABLE = "single_table_select"


class ChatBiState(TypedDict, total=False):
    user_query: str
    conversation_context: str
    puid: str
    llm_traces: Annotated[list[dict[str, Any]], operator.add]
    need_sql: bool
    template_id: str
    target_table: str
    table_pick_reason: str
    dimensions: list[str]
    metrics: list[str]
    analysis_summary: str
    sql: str
    sql_valid: bool
    validation_error: str
    sql_attempts: int
    execution_ok: bool
    execution_error: str
    query_row_count: int
    query_result_preview: list[dict[str, Any]]
    phase: str
    final_answer: str
    terminal: Literal["refuse", "sql_error", "success", "llm_error"]


def route_after_classify(state: ChatBiState) -> Literal["need", "skip", "error"]:
    if state.get("terminal") == "llm_error":
        return "error"
    return "need" if state.get("need_sql") else "skip"


def route_after_semantic_analysis(state: ChatBiState) -> Literal["ok", "error"]:
    if state.get("terminal") == "llm_error":
        return "error"
    return "ok"


def route_after_sql_generation(
    state: ChatBiState,
) -> Literal["continue", "error", "fatal"]:
    if state.get("terminal") == "llm_error":
        return "error"
    if state.get("terminal") == "sql_error":
        return "fatal"
    return "continue"


def route_after_execute(state: ChatBiState) -> Literal["ok", "retry", "fail"]:
    if state.get("execution_ok"):
        return "ok"
    attempts = int(state.get("sql_attempts", 0))
    if attempts >= MAX_SQL_ATTEMPTS:
        return "fail"
    return "retry"


def sql_retry_exhausted(state: ChatBiState) -> dict[str, Any]:
    err = (
        (state.get("execution_error") or "").strip()
        or (state.get("validation_error") or "").strip()
        or "未知错误"
    )
    sql = (state.get("sql") or "").strip()
    msg = (
        f"SQL 多次生成、校验或执行未通过，已停止重试。\n最后错误：{err}\n"
        f"最后一次生成的 SQL：\n```sql\n{sql}\n```"
    )
    return {"final_answer": msg, "terminal": "sql_error", "phase": "done"}


from graph.steps.classify_need_sql import classify_need_sql
from graph.steps.execute_query import execute_query
from graph.steps.semantic_analysis import semantic_analysis
from graph.steps.sql_generation import sql_generation
from graph.steps.summarize_answer import summarize_answer

__all__ = [
    "MAX_SQL_ATTEMPTS",
    "TEMPLATE_SINGLE_TABLE",
    "ChatBiState",
    "build_chatbi_graph",
    "run_chatbi",
    "stream_chatbi_phases",
]


def build_chatbi_graph() -> Any:
    g = StateGraph(ChatBiState)
    g.add_node("classify_need_sql", classify_need_sql)
    g.add_node("semantic_analysis", semantic_analysis)
    g.add_node("sql_generation", sql_generation)
    g.add_node("execute_query", execute_query)
    g.add_node("summarize_answer", summarize_answer)
    g.add_node("sql_retry_exhausted", sql_retry_exhausted)

    g.add_edge(START, "classify_need_sql")
    g.add_conditional_edges(
        "classify_need_sql",
        route_after_classify,
        {"need": "semantic_analysis", "skip": END, "error": END},
    )
    g.add_conditional_edges(
        "semantic_analysis",
        route_after_semantic_analysis,
        {"ok": "sql_generation", "error": END},
    )
    g.add_conditional_edges(
        "sql_generation",
        route_after_sql_generation,
        {"continue": "execute_query", "error": END, "fatal": END},
    )
    g.add_conditional_edges(
        "execute_query",
        route_after_execute,
        {"ok": "summarize_answer", "retry": "sql_generation", "fail": "sql_retry_exhausted"},
    )
    g.add_edge("summarize_answer", END)
    g.add_edge("sql_retry_exhausted", END)
    return g.compile()


def run_chatbi(
    user_query: str,
    *,
    conversation_context: str = "",
    puid: str = "",
) -> ChatBiState:
    app = build_chatbi_graph()
    return app.invoke(
        {
            "user_query": user_query,
            "conversation_context": conversation_context,
            "puid": (puid or "").strip(),
            "llm_traces": [],
        }
    )


def stream_chatbi_phases(
    user_query: str,
    *,
    conversation_context: str = "",
    puid: str = "",
) -> Iterator[Mapping[str, Any]]:
    """按节点产出阶段信息，便于前端展示「生成中」等状态。"""
    app = build_chatbi_graph()
    for update in app.stream(
        {
            "user_query": user_query,
            "conversation_context": conversation_context,
            "puid": (puid or "").strip(),
            "llm_traces": [],
        },
        stream_mode="updates",
    ):
        for node, payload in update.items():
            phase = payload.get("phase") if isinstance(payload, dict) else None
            yield {"node": node, "phase": phase, "partial": payload}
