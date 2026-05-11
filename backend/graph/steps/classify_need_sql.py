"""节点：问题分类（是否需要 SQL）；不需要时直接给出拒绝结论。"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from graph.chatbi_graph import ChatBiState
from graph.llm_helpers import (
    MSG_MODEL_FAILED,
    MSG_MODEL_OUTPUT,
    MSG_NO_API_KEY,
    llm_error_return,
    llm_trace,
    user_block,
)
from graph.token_estimate import prompt_over_hard_limit_message
from llm.llm_factory import try_make_chat_model
from parse_utils.llm_text import parse_json_object_from_llm_text


def classify_need_sql(state: ChatBiState) -> dict[str, Any]:
    q = state["user_query"]
    sys_text = (
        "你是数据分析意图分类器。仅输出 JSON："
        '{"need_sql": true|false}。'
        "若用户需要查库、统计、聚合、分组、趋势、对比业务指标等，need_sql 为 true；"
        "闲聊、与业务数据无关、纯概念解释且不需要查表，为 false。"
    )
    user_text = user_block(state, q)
    llm = try_make_chat_model()
    if llm is None:
        return llm_error_return(
            MSG_NO_API_KEY,
            node="classify_need_sql",
            system_text=sys_text,
            user_text=user_text,
        )
    budget_err = prompt_over_hard_limit_message(sys_text, user_text)
    if budget_err:
        return llm_error_return(
            budget_err,
            node="classify_need_sql",
            system_text=sys_text,
            user_text=user_text,
        )
    sys = SystemMessage(content=sys_text)
    human = HumanMessage(content=user_text)
    try:
        out = llm.invoke([sys, human])
        text = out.content if isinstance(out.content, str) else str(out.content)
    except Exception as e:
        return llm_error_return(
            f"{MSG_MODEL_FAILED}（{type(e).__name__}）",
            node="classify_need_sql",
            system_text=sys_text,
            user_text=user_text,
        )
    try:
        data = parse_json_object_from_llm_text(text)
        need = bool(data.get("need_sql"))
    except (json.JSONDecodeError, ValueError, TypeError) as e:
        return llm_error_return(
            f"{MSG_MODEL_OUTPUT}（{e}）",
            node="classify_need_sql",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip(),
        )
    base = {
        **llm_trace(
            "classify_need_sql",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip(),
        ),
        "need_sql": need,
        "phase": "classified",
    }
    if not need:
        base["final_answer"] = "此类问题不属于数据分析不回答"
        base["terminal"] = "refuse"
        base["phase"] = "done"
    return base
