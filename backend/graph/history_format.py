"""将最近多轮对话格式化为模型可读上下文。"""

from __future__ import annotations

from typing import Any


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
