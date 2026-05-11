"""节点：根据查询结果生成自然语言结论。"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from graph.chatbi_graph import ChatBiState
from graph.llm_helpers import (
    MSG_MODEL_FAILED,
    MSG_NO_API_KEY,
    llm_error_return,
    llm_trace,
    user_block,
)
from llm.llm_factory import try_make_chat_model


def summarize_answer(state: ChatBiState) -> dict[str, Any]:
    q = state["user_query"]
    sql = (state.get("sql") or "").strip()
    analysis = state.get("analysis_summary", "")
    n = int(state.get("query_row_count") or 0)
    preview = state.get("query_result_preview") or []
    preview_json = json.dumps(preview, ensure_ascii=False, default=str)[:6000]
    sys_text = (
        "你是数据分析助手。查询已在数据库执行。根据下方「结果节选」用 2～5 句中文给出简要结论，"
        "可概括行数或明显趋势；勿重复粘贴完整 SQL；勿编造节选之外的数据。"
    )
    core_human = (
        f"用户问题：{q}\n分析说明：{analysis}\nSQL：\n{sql}\n\n"
        f"返回行数（最多截断预览）：{n}\n结果节选（JSON）：\n{preview_json}"
    )
    user_text = user_block(state, core_human)
    llm = try_make_chat_model()
    if llm is None:
        return llm_error_return(
            MSG_NO_API_KEY,
            node="summarize_answer",
            system_text=sys_text,
            user_text=user_text,
        )
    sys = SystemMessage(content=sys_text)
    human = HumanMessage(content=user_text)
    try:
        out = llm.invoke([sys, human])
        content = out.content if isinstance(out.content, str) else str(out.content)
    except Exception as e:
        return llm_error_return(
            f"{MSG_MODEL_FAILED}（{type(e).__name__}）",
            node="summarize_answer",
            system_text=sys_text,
            user_text=user_text,
        )
    if not str(content).strip():
        return llm_error_return(
            "大模型返回空内容，无法生成结论。",
            node="summarize_answer",
            system_text=sys_text,
            user_text=user_text,
            assistant=str(content),
        )
    trace_out = content if isinstance(content, str) else str(content)
    return {
        **llm_trace(
            "summarize_answer",
            system_text=sys_text,
            user_text=user_text,
            assistant=trace_out.strip(),
        ),
        "final_answer": content,
        "terminal": "success",
        "phase": "done",
    }
