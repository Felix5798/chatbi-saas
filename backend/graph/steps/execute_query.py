"""节点：只读执行 SQL。"""

from __future__ import annotations

from typing import Any

from graph.chatbi_graph import ChatBiState
from graph.sql_executor import execute_select_readonly


def execute_query(state: ChatBiState) -> dict[str, Any]:
    sql = (state.get("sql") or "").strip()
    ok, rows, err, n = execute_select_readonly(sql)
    if ok:
        return {
            "execution_ok": True,
            "execution_error": "",
            "query_row_count": n,
            "query_result_preview": rows,
            "phase": "query_executed",
        }
    return {
        "execution_ok": False,
        "execution_error": err,
        "query_row_count": 0,
        "query_result_preview": [],
        "phase": "query_execution_failed",
    }
