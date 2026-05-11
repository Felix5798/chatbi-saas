"""节点：语义分析（选模板、选表、维度与指标）。"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from graph.chatbi_graph import ChatBiState, TEMPLATE_SINGLE_TABLE
from graph.llm_helpers import (
    MSG_ANALYSIS_INCOMPLETE,
    MSG_MODEL_FAILED,
    MSG_MODEL_OUTPUT,
    MSG_NO_API_KEY,
    llm_error_return,
    llm_trace,
    table_context_line,
    user_block,
)
from graph.token_estimate import prompt_over_hard_limit_message
from llm.llm_factory import try_make_chat_model
from metadata.semantic_model import TABLE_CATALOG, format_table_catalog_for_llm, get_table_model
from parse_utils.llm_text import parse_json_object_from_llm_text


def _merge_llm_err(base: dict[str, Any], err: dict[str, Any]) -> dict[str, Any]:
    bt = list(base.get("llm_traces") or [])
    et = list(err.get("llm_traces") or [])
    merged = {**base}
    for k, v in err.items():
        if k != "llm_traces":
            merged[k] = v
    merged["llm_traces"] = bt + et
    return merged


def semantic_analysis(state: ChatBiState) -> dict[str, Any]:
    out: dict[str, Any] = {
        "template_id": TEMPLATE_SINGLE_TABLE,
        "phase": "template_selected",
    }
    q = state["user_query"]
    user_text = user_block({**state, **out}, q)
    allowed = [m.table for m in TABLE_CATALOG]
    llm = try_make_chat_model()
    catalog_text = format_table_catalog_for_llm()
    sys_text = (
        "你是选表助手。根据用户问题，从下列清单中选出唯一一张最相关的物理表。"
        '只输出 JSON：{"table":"<表名>","reason":"一句话说明"}。\n'
        f"表名必须与下列之一完全一致：{allowed}。\n"
        f"{catalog_text}"
    )
    if llm is None:
        return {**out, **llm_error_return(
            MSG_NO_API_KEY,
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
        )}
    budget_err = prompt_over_hard_limit_message(sys_text, user_text)
    if budget_err:
        return {**out, **llm_error_return(
            budget_err,
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
        )}
    sys = SystemMessage(content=sys_text)
    human = HumanMessage(content=user_text)
    try:
        pout = llm.invoke([sys, human])
        ptext = pout.content if isinstance(pout.content, str) else str(pout.content)
    except Exception as e:
        return {**out, **llm_error_return(
            f"{MSG_MODEL_FAILED}（{type(e).__name__}）",
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
        )}
    try:
        pdata = parse_json_object_from_llm_text(ptext)
    except (json.JSONDecodeError, ValueError, TypeError) as e:
        return {**out, **llm_error_return(
            f"{MSG_MODEL_OUTPUT}（{e}）",
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
            assistant=ptext.strip(),
        )}
    name = str(pdata.get("table", "")).strip()
    reason = str(pdata.get("reason", "")).strip()
    if name not in allowed:
        return {**out, **llm_error_return(
            f"模型返回的表名不在允许清单内：`{name}`。允许：{allowed}。",
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
            assistant=ptext.strip(),
        )}
    pick_trace = llm_trace(
        "pick_table_from_catalog",
        system_text=sys_text,
        user_text=user_text,
        assistant=ptext.strip(),
    )
    out.update(
        {
            **pick_trace,
            "target_table": name,
            "table_pick_reason": reason,
            "phase": "table_picked",
        }
    )
    work = {**state, **out}

    user_text_a = user_block(
        work,
        f"目标物理表：{work.get('target_table')}（仅允许使用该表的维度与指标）\n用户问题：{q}",
    )
    meta = get_table_model(work.get("target_table"))
    prefix = table_context_line(work, meta)
    allowed_d = ", ".join(meta.dimensions)
    allowed_m = ", ".join(meta.metrics)
    sys_text_a = (
        "你是语义分析助手。根据用户问题和下列允许的维度、指标，选出子集并说明。"
        f"允许维度字段名（英文）: {allowed_d}；允许指标字段名: {allowed_m}。\n"
        "仅输出 JSON："
        '{"dimensions":["..."],"metrics":["..."],"analysis_summary":"中文简要说明选用理由与口径"}'
    )
    sys_a = SystemMessage(content=sys_text_a)
    human_a = HumanMessage(content=user_text_a)
    budget_err_a = prompt_over_hard_limit_message(sys_text_a, user_text_a)
    if budget_err_a:
        return _merge_llm_err(
            out,
            llm_error_return(
                budget_err_a,
                node="analyze_dims_metrics",
                system_text=sys_text_a,
                user_text=user_text_a,
            ),
        )
    try:
        aout = llm.invoke([sys_a, human_a])
        atext = aout.content if isinstance(aout.content, str) else str(aout.content)
    except Exception as e:
        return _merge_llm_err(
            out,
            llm_error_return(
                f"{MSG_MODEL_FAILED}（{type(e).__name__}）",
                node="analyze_dims_metrics",
                system_text=sys_text_a,
                user_text=user_text_a,
            ),
        )
    try:
        adata = parse_json_object_from_llm_text(atext)
        dims = [str(x) for x in adata.get("dimensions", []) if str(x) in meta.dimensions]
        mets = [str(x) for x in adata.get("metrics", []) if str(x) in meta.metrics]
        summary = str(adata.get("analysis_summary", "")).strip()
        if not dims or not mets:
            return _merge_llm_err(
                out,
                llm_error_return(
                    MSG_ANALYSIS_INCOMPLETE,
                    node="analyze_dims_metrics",
                    system_text=sys_text_a,
                    user_text=user_text_a,
                    assistant=atext.strip(),
                ),
            )
        if not summary:
            summary = "已根据问题选择维度与指标。"
    except (json.JSONDecodeError, ValueError, TypeError) as e:
        return _merge_llm_err(
            out,
            llm_error_return(
                f"{MSG_MODEL_OUTPUT}（{e}）",
                node="analyze_dims_metrics",
                system_text=sys_text_a,
                user_text=user_text_a,
                assistant=atext.strip(),
            ),
        )
    analyze_tr = llm_trace(
        "analyze_dims_metrics",
        system_text=sys_text_a,
        user_text=user_text_a,
        assistant=atext.strip() if isinstance(atext, str) else str(atext),
    )
    out["llm_traces"] = (out.get("llm_traces") or []) + analyze_tr["llm_traces"]
    out.update(
        {
            "dimensions": dims,
            "metrics": mets,
            "analysis_summary": prefix + summary,
            "phase": "analysis_ready",
        }
    )
    return out
