"""ChatBI 主流程：是否需要 SQL → 模板 → 维度/指标 → 生成 SQL → 校验与重试 → 自然语言回答。"""

from __future__ import annotations

from env import load_dotenv_if_available

load_dotenv_if_available()

import json
import operator
import re
from collections.abc import Iterator, Mapping
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from metadata.semantic_model import (
    TABLE_CATALOG,
    SingleTableModel,
    all_allowed_table_names,
    format_table_catalog_for_llm,
    get_table_model,
)
from graph.sql_executor import execute_select_readonly
from graph.sql_validator import validate_select_sql
from llm.llm_factory import try_make_chat_model

MAX_SQL_ATTEMPTS = 3
TEMPLATE_SINGLE_TABLE = "single_table_select"


class ChatBiState(TypedDict, total=False):
    user_query: str
    conversation_context: str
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


def _parse_json_object(text: str) -> dict[str, Any]:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.DOTALL)
    if m:
        t = m.group(1)
    else:
        start = t.find("{")
        end = t.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("no json object in model output")
        t = t[start : end + 1]
    return json.loads(t)


def _extract_sql(text: str) -> str:
    t = text.strip()
    m = re.search(r"```(?:sql)?\s*(.*?)```", t, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    if t.lower().startswith("select"):
        return t.strip()
    raise ValueError("no SQL found in model output")


def _user_block(state: ChatBiState, current_question: str) -> str:
    ctx = (state.get("conversation_context") or "").strip()
    if ctx:
        return f"{ctx}\n\n---\n\n当前用户问题：\n{current_question}"
    return current_question


_MSG_NO_API_KEY = (
    "大模型不可用：请配置环境变量 DASHSCOPE_API_KEY 后重试。"
)
_MSG_MODEL_FAILED = "大模型调用失败，请稍后重试或检查网络与 API Key。"
_MSG_MODEL_OUTPUT = "大模型返回内容无法解析为所需格式，已终止本轮。"
_MSG_ANALYSIS_INCOMPLETE = "大模型未返回有效的维度或指标，已终止本轮。"


def _llm_error_return(
    message: str,
    *,
    node: str,
    system_text: str,
    user_text: str,
    assistant: str = "",
) -> dict[str, Any]:
    a = (assistant or message).strip()
    return {
        **_llm_trace(node, system_text=system_text, user_text=user_text, assistant=a),
        "final_answer": message.strip(),
        "terminal": "llm_error",
        "phase": "done",
    }


def _llm_trace(
    node: str,
    *,
    system_text: str,
    user_text: str,
    assistant: str,
) -> dict[str, Any]:
    return {
        "llm_traces": [
            {
                "node": node,
                "prompts": [
                    {"role": "system", "content": system_text},
                    {"role": "user", "content": user_text},
                ],
                "assistant": assistant,
            }
        ]
    }


def classify_need_sql(state: ChatBiState) -> dict[str, Any]:
    q = state["user_query"]
    sys_text = (
        "你是数据分析意图分类器。仅输出 JSON："
        '{"need_sql": true|false}。'
        "若用户需要查库、统计、聚合、分组、趋势、对比业务指标等，need_sql 为 true；"
        "闲聊、与业务数据无关、纯概念解释且不需要查表，为 false。"
    )
    user_text = _user_block(state, q)
    llm = try_make_chat_model()
    if llm is None:
        return _llm_error_return(
            _MSG_NO_API_KEY,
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
        return _llm_error_return(
            f"{_MSG_MODEL_FAILED}（{type(e).__name__}）",
            node="classify_need_sql",
            system_text=sys_text,
            user_text=user_text,
        )
    try:
        data = _parse_json_object(text)
        need = bool(data.get("need_sql"))
    except (json.JSONDecodeError, ValueError, TypeError) as e:
        return _llm_error_return(
            f"{_MSG_MODEL_OUTPUT}（{e}）",
            node="classify_need_sql",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip(),
        )
    return {
        **_llm_trace(
            "classify_need_sql",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip(),
        ),
        "need_sql": need,
        "phase": "classified",
    }


def refuse_reply(state: ChatBiState) -> dict[str, Any]:
    return {
        "final_answer": "此类问题不属于数据分析不回答",
        "terminal": "refuse",
        "phase": "done",
    }


def select_template(state: ChatBiState) -> dict[str, Any]:
    return {"template_id": TEMPLATE_SINGLE_TABLE, "phase": "template_selected"}


def pick_table_from_catalog(state: ChatBiState) -> dict[str, Any]:
    """从 TABLE_CATALOG 清单中选一张物理表（仅 LLM）。"""
    q = state["user_query"]
    user_text = _user_block(state, q)
    allowed = [m.table for m in TABLE_CATALOG]
    llm = try_make_chat_model()
    catalog_text = format_table_catalog_for_llm()
    sys_text = (
        "你是选表助手。根据用户问题，从下列清单中选出唯一一张最相关的物理表。"
        "只输出 JSON：{\"table\":\"<表名>\",\"reason\":\"一句话说明\"}。\n"
        f"表名必须与下列之一完全一致：{allowed}。\n"
        f"{catalog_text}"
    )
    if llm is None:
        return _llm_error_return(
            _MSG_NO_API_KEY,
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
        )
    sys = SystemMessage(content=sys_text)
    human = HumanMessage(content=user_text)
    try:
        out = llm.invoke([sys, human])
        text = out.content if isinstance(out.content, str) else str(out.content)
    except Exception as e:
        return _llm_error_return(
            f"{_MSG_MODEL_FAILED}（{type(e).__name__}）",
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
        )
    try:
        data = _parse_json_object(text)
    except (json.JSONDecodeError, ValueError, TypeError) as e:
        return _llm_error_return(
            f"{_MSG_MODEL_OUTPUT}（{e}）",
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip(),
        )
    name = str(data.get("table", "")).strip()
    reason = str(data.get("reason", "")).strip()
    if name not in allowed:
        return _llm_error_return(
            f"模型返回的表名不在允许清单内：`{name}`。允许：{allowed}。",
            node="pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip(),
        )
    text_out = text.strip()
    return {
        **_llm_trace(
            "pick_table_from_catalog",
            system_text=sys_text,
            user_text=user_text,
            assistant=text_out,
        ),
        "target_table": name,
        "table_pick_reason": reason,
        "phase": "table_picked",
    }


def _table_context_line(state: ChatBiState, meta: SingleTableModel) -> str:
    tr = (state.get("table_pick_reason") or "").strip()
    head = f"数据表：`{meta.table}`"
    if tr:
        head += f"（{tr}）"
    return head + "\n"


def analyze_dims_metrics(state: ChatBiState) -> dict[str, Any]:
    q = state["user_query"]
    user_text = _user_block(
        state,
        f"目标物理表：{state.get('target_table')}（仅允许使用该表的维度与指标）\n用户问题：{q}",
    )
    meta = get_table_model(state.get("target_table"))
    prefix = _table_context_line(state, meta)
    llm = try_make_chat_model()
    allowed_d = ", ".join(meta.dimensions)
    allowed_m = ", ".join(meta.metrics)
    sys_text = (
        "你是语义分析助手。根据用户问题和下列允许的维度、指标，选出子集并说明。"
        f"允许维度字段名（英文）: {allowed_d}；允许指标字段名: {allowed_m}。\n"
        "仅输出 JSON："
        '{"dimensions":["..."],"metrics":["..."],"analysis_summary":"中文简要说明选用理由与口径"}'
    )
    if llm is None:
        return _llm_error_return(
            _MSG_NO_API_KEY,
            node="analyze_dims_metrics",
            system_text=sys_text,
            user_text=user_text,
        )
    sys = SystemMessage(content=sys_text)
    human = HumanMessage(content=user_text)
    try:
        out = llm.invoke([sys, human])
        text = out.content if isinstance(out.content, str) else str(out.content)
    except Exception as e:
        return _llm_error_return(
            f"{_MSG_MODEL_FAILED}（{type(e).__name__}）",
            node="analyze_dims_metrics",
            system_text=sys_text,
            user_text=user_text,
        )
    try:
        data = _parse_json_object(text)
        dims = [str(x) for x in data.get("dimensions", []) if str(x) in meta.dimensions]
        mets = [str(x) for x in data.get("metrics", []) if str(x) in meta.metrics]
        summary = str(data.get("analysis_summary", "")).strip()
        if not dims or not mets:
            return _llm_error_return(
                _MSG_ANALYSIS_INCOMPLETE,
                node="analyze_dims_metrics",
                system_text=sys_text,
                user_text=user_text,
                assistant=text.strip(),
            )
        if not summary:
            summary = "已根据问题选择维度与指标。"
    except (json.JSONDecodeError, ValueError, TypeError) as e:
        return _llm_error_return(
            f"{_MSG_MODEL_OUTPUT}（{e}）",
            node="analyze_dims_metrics",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip(),
        )
    return {
        **_llm_trace(
            "analyze_dims_metrics",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip() if isinstance(text, str) else str(text),
        ),
        "dimensions": dims,
        "metrics": mets,
        "analysis_summary": prefix + summary,
        "phase": "analysis_ready",
    }


def _sql_regeneration_feedback(state: ChatBiState) -> str:
    parts: list[str] = []
    ve = (state.get("validation_error") or "").strip()
    ee = (state.get("execution_error") or "").strip()
    if ve:
        parts.append(f"静态校验未通过：{ve}")
    if ee:
        parts.append(f"数据库执行未通过：{ee}")
    return "\n".join(parts)


def generate_sql(state: ChatBiState) -> dict[str, Any]:
    attempts = int(state.get("sql_attempts", 0)) + 1
    meta = get_table_model(state.get("target_table"))
    prev_error = _sql_regeneration_feedback(state)
    dims = state.get("dimensions", [])
    mets = state.get("metrics", [])
    err = f"\n上次错误（请修正 SQL）：\n{prev_error}" if prev_error else ""
    sys_text = (
        "你是 SQL 生成器。只输出一条可在 MySQL 8 上直接执行的 SELECT（单语句），"
        f"目标表名小写 `{meta.table}`，表别名 `{meta.table_alias}`。"
        f"仅允许使用维度列: {list(meta.dimensions)}；指标用 SUM、COUNT 等与元数据语义一致的聚合。"
        "使用 MySQL 语法（如需要可用反引号包裹标识符）；末尾不要分号；建议使用 LIMIT 限制行数；"
        "不要输出解释；SQL 请放在 ```sql 代码块内。"
        f"{err}"
    )
    core_human = (
        f"目标物理表：{meta.table}\n"
        f"用户问题：{state['user_query']}\n"
        f"维度：{state.get('dimensions')}\n指标：{state.get('metrics')}\n"
        "生成单表查询 SQL。"
    )
    user_text = _user_block(state, core_human)
    llm = try_make_chat_model()
    if llm is None:
        return _llm_error_return(
            _MSG_NO_API_KEY,
            node="generate_sql",
            system_text=sys_text,
            user_text=user_text,
        )
    sys = SystemMessage(content=sys_text)
    human = HumanMessage(content=user_text)
    try:
        out = llm.invoke([sys, human])
        text = out.content if isinstance(out.content, str) else str(out.content)
    except Exception as e:
        return _llm_error_return(
            f"{_MSG_MODEL_FAILED}（{type(e).__name__}）",
            node="generate_sql",
            system_text=sys_text,
            user_text=user_text,
        )
    try:
        sql = _extract_sql(text)
    except ValueError as e:
        return _llm_error_return(
            f"{_MSG_MODEL_OUTPUT}（{e}）",
            node="generate_sql",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip(),
        )
    return {
        **_llm_trace(
            "generate_sql",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip() if isinstance(text, str) else str(text),
        ),
        "sql": sql,
        "sql_attempts": attempts,
        "phase": "sql_generating",
    }


def validate_sql(state: ChatBiState) -> dict[str, Any]:
    sql = state.get("sql") or ""
    ok, err = validate_select_sql(sql, allowed_tables=all_allowed_table_names())
    if ok:
        return {
            "sql_valid": True,
            "validation_error": "",
            "execution_error": "",
            "phase": "sql_validated",
        }
    return {
        "sql_valid": False,
        "validation_error": err,
        "execution_error": "",
        "phase": "sql_invalid",
    }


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
    user_text = _user_block(state, core_human)
    llm = try_make_chat_model()
    if llm is None:
        return _llm_error_return(
            _MSG_NO_API_KEY,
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
        return _llm_error_return(
            f"{_MSG_MODEL_FAILED}（{type(e).__name__}）",
            node="summarize_answer",
            system_text=sys_text,
            user_text=user_text,
        )
    if not str(content).strip():
        return _llm_error_return(
            "大模型返回空内容，无法生成结论。",
            node="summarize_answer",
            system_text=sys_text,
            user_text=user_text,
            assistant=str(content),
        )
    trace_out = content if isinstance(content, str) else str(content)
    return {
        **_llm_trace(
            "summarize_answer",
            system_text=sys_text,
            user_text=user_text,
            assistant=trace_out.strip(),
        ),
        "final_answer": content,
        "terminal": "success",
        "phase": "done",
    }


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


def route_after_classify(state: ChatBiState) -> Literal["need", "skip", "error"]:
    if state.get("terminal") == "llm_error":
        return "error"
    return "need" if state.get("need_sql") else "skip"


def route_after_pick_table(state: ChatBiState) -> Literal["ok", "error"]:
    if state.get("terminal") == "llm_error":
        return "error"
    return "ok"


def route_after_analyze_dims_metrics(state: ChatBiState) -> Literal["ok", "error"]:
    if state.get("terminal") == "llm_error":
        return "error"
    return "ok"


def route_after_generate_sql(state: ChatBiState) -> Literal["continue", "error"]:
    if state.get("terminal") == "llm_error":
        return "error"
    return "continue"


def route_after_validate(state: ChatBiState) -> Literal["ok", "retry", "fail"]:
    if state.get("sql_valid"):
        return "ok"
    attempts = int(state.get("sql_attempts", 0))
    if attempts >= MAX_SQL_ATTEMPTS:
        return "fail"
    return "retry"


def route_after_execute(state: ChatBiState) -> Literal["ok", "retry", "fail"]:
    if state.get("execution_ok"):
        return "ok"
    attempts = int(state.get("sql_attempts", 0))
    if attempts >= MAX_SQL_ATTEMPTS:
        return "fail"
    return "retry"


def build_chatbi_graph() -> Any:
    g = StateGraph(ChatBiState)
    g.add_node("classify_need_sql", classify_need_sql)
    g.add_node("refuse_reply", refuse_reply)
    g.add_node("select_template", select_template)
    g.add_node("pick_table_from_catalog", pick_table_from_catalog)
    g.add_node("analyze_dims_metrics", analyze_dims_metrics)
    g.add_node("generate_sql", generate_sql)
    g.add_node("validate_sql", validate_sql)
    g.add_node("execute_query", execute_query)
    g.add_node("summarize_answer", summarize_answer)
    g.add_node("sql_retry_exhausted", sql_retry_exhausted)

    g.add_edge(START, "classify_need_sql")
    g.add_conditional_edges(
        "classify_need_sql",
        route_after_classify,
        {"need": "select_template", "skip": "refuse_reply", "error": END},
    )
    g.add_edge("refuse_reply", END)
    g.add_edge("select_template", "pick_table_from_catalog")
    g.add_conditional_edges(
        "pick_table_from_catalog",
        route_after_pick_table,
        {"ok": "analyze_dims_metrics", "error": END},
    )
    g.add_conditional_edges(
        "analyze_dims_metrics",
        route_after_analyze_dims_metrics,
        {"ok": "generate_sql", "error": END},
    )
    g.add_conditional_edges(
        "generate_sql",
        route_after_generate_sql,
        {"continue": "validate_sql", "error": END},
    )
    g.add_conditional_edges(
        "validate_sql",
        route_after_validate,
        {"ok": "execute_query", "retry": "generate_sql", "fail": "sql_retry_exhausted"},
    )
    g.add_conditional_edges(
        "execute_query",
        route_after_execute,
        {"ok": "summarize_answer", "retry": "generate_sql", "fail": "sql_retry_exhausted"},
    )
    g.add_edge("summarize_answer", END)
    g.add_edge("sql_retry_exhausted", END)
    return g.compile()


def run_chatbi(
    user_query: str,
    *,
    conversation_context: str = "",
) -> ChatBiState:
    app = build_chatbi_graph()
    return app.invoke(
        {
            "user_query": user_query,
            "conversation_context": conversation_context,
            "llm_traces": [],
        }
    )


def stream_chatbi_phases(
    user_query: str,
    *,
    conversation_context: str = "",
) -> Iterator[Mapping[str, Any]]:
    """按节点产出阶段信息，便于前端展示「生成中」等状态。"""
    app = build_chatbi_graph()
    for update in app.stream(
        {
            "user_query": user_query,
            "conversation_context": conversation_context,
            "llm_traces": [],
        },
        stream_mode="updates",
    ):
        for node, payload in update.items():
            phase = payload.get("phase") if isinstance(payload, dict) else None
            yield {"node": node, "phase": phase, "partial": payload}
