"""图节点共用的 LLM 追踪、错误返回、上下文字符串与多轮历史格式化。"""

from __future__ import annotations

from typing import Any

from graph.chatbi_graph import ChatBiState
from metadata.semantic_model import SingleTableModel

MSG_NO_API_KEY = (
    "大模型不可用：请配置环境变量 DASHSCOPE_API_KEY 后重试。"
)
MSG_MODEL_FAILED = "大模型调用失败，请稍后重试或检查网络与 API Key。"
MSG_MODEL_OUTPUT = "大模型返回内容无法解析为所需格式，已终止本轮。"
MSG_ANALYSIS_INCOMPLETE = "大模型未返回有效的维度或指标，已终止本轮。"


def user_block(state: ChatBiState, current_question: str) -> str:
    ctx = (state.get("conversation_context") or "").strip()
    if ctx:
        return f"{ctx}\n\n---\n\n当前用户问题：\n{current_question}"
    return current_question


def llm_trace(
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


def llm_error_return(
    message: str,
    *,
    node: str,
    system_text: str,
    user_text: str,
    assistant: str = "",
) -> dict[str, Any]:
    a = (assistant or message).strip()
    return {
        **llm_trace(node, system_text=system_text, user_text=user_text, assistant=a),
        "final_answer": message.strip(),
        "terminal": "llm_error",
        "phase": "done",
    }


def table_context_line(state: ChatBiState, meta: SingleTableModel) -> str:
    tr = (state.get("table_pick_reason") or "").strip()
    head = f"数据表：`{meta.table}`"
    if tr:
        head += f"（{tr}）"
    return head + "\n"


def sql_regeneration_feedback(state: ChatBiState) -> str:
    parts: list[str] = []
    ve = (state.get("validation_error") or "").strip()
    ee = (state.get("execution_error") or "").strip()
    if ve:
        parts.append(f"静态校验未通过：{ve}")
    if ee:
        parts.append(f"数据库执行未通过：{ee}")
    return "\n".join(parts)


def format_history_block(turns: list[dict[str, Any]], max_chars: int = 12000) -> str:
    """turns: [{user_query, final_answer, terminal}, ...] 不含当前轮。"""
    if not turns:
        return ""
    parts: list[str] = ["【最近对话（按时间顺序，含至多 5 轮）】"]
    for i, t in enumerate(turns, start=1):
        u = str(t.get("user_query") or "").strip()
        a = str(t.get("final_answer") or "").strip()
        term = t.get("terminal")
        line = f"轮次{i}·用户：{u}\n轮次{i}·助手：{a}"
        if term:
            line += f"\n（结束状态：{term}）"
        parts.append(line)
    block = "\n\n".join(parts)
    if len(block) > max_chars:
        block = block[-max_chars:]
        block = "…（前文已截断）\n" + block
    return block


def merge_user_query(history_block: str, current_query: str) -> str:
    cur = current_query.strip()
    if not history_block:
        return cur
    return f"{history_block}\n\n【本轮用户输入】\n{cur}"
