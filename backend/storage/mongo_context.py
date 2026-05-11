"""多轮上下文：MongoDB 存全量回合；供 LLM 的摘要仅取最近 MAX_CONTEXT_TURNS 轮。"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from pymongo import MongoClient

from graph.token_estimate import estimate_tokens_scheme_c

MAX_CONTEXT_TURNS = 5

_client: MongoClient | None = None
_db_name: str | None = None


def _uri() -> str:
    u = os.environ.get("MONGODB_URI", "").strip()
    if not u:
        raise RuntimeError(
            "缺少 MONGODB_URI：请在 `.env` 中配置，例如 "
            "mongodb://127.0.0.1:27017 或带认证的连接串。"
        )
    return u


def _collection():
    global _client, _db_name
    if _client is None:
        uri = _uri()
        _client = MongoClient(uri, serverSelectionTimeoutMS=8000)
        _db_name = os.environ.get("MONGODB_DB", "chatbi").strip() or "chatbi"
    dbn = _db_name or "chatbi"
    return _client[dbn]["chatbi_conversation_context"]


def load_turns(conversation_id: str) -> list[dict[str, Any]]:
    col = _collection()
    doc = col.find_one({"_id": conversation_id}, projection={"turns": 1})
    if not doc:
        return []
    turns = doc.get("turns")
    return list(turns) if isinstance(turns, list) else []


def delete_conversation_context(conversation_id: str) -> int:
    """删除 Mongo 中该会话的上下文文档；返回删除文档数（0 或 1）。"""
    col = _collection()
    r = col.delete_one({"_id": conversation_id})
    return int(getattr(r, "deleted_count", 0) or 0)


def build_conversation_context_block(conversation_id: str) -> str:
    """供当前轮 LLM 使用：最近 MAX_CONTEXT_TURNS 轮；超过估算 token 预算则丢最旧轮或截断正文。"""
    turns = load_turns(conversation_id)
    if not turns:
        return ""
    max_tok = max(64, int(os.environ.get("CHATBI_HISTORY_MAX_ESTIMATED_TOKENS", "2500")))
    header: list[str] = [
        "以下是本对话中此前的用户问题与助手最终回复（最多保留最近 "
        f"{MAX_CONTEXT_TURNS} 轮），仅供理解指代与延续分析；"
        "仍须以本轮「当前用户问题」为准执行取数流程。",
        "",
    ]

    def render_slice(start_idx: int, slice_turns: list[dict[str, Any]]) -> str:
        lines = list(header)
        for j, t in enumerate(slice_turns):
            i = start_idx + j + 1
            uq = (t.get("user_query") or "").strip()
            fa = (t.get("final_answer") or "").strip()
            lines.append(f"【第 {i} 轮】")
            lines.append(f"用户：{uq}")
            lines.append(f"助手：{fa}")
            lines.append("")
        return "\n".join(lines).strip()

    start = max(0, len(turns) - MAX_CONTEXT_TURNS)
    chunk: list[dict[str, Any]] = list(turns[start:])
    while chunk:
        text = render_slice(start, chunk)
        if estimate_tokens_scheme_c(text) <= max_tok:
            return text
        if len(chunk) > 1:
            chunk = chunk[1:]
            start += 1
            continue
        lone = dict(chunk[0])
        uq = str(lone.get("user_query") or "")
        fa = str(lone.get("final_answer") or "")
        for lim in (3000, 1500, 800, 400, 200):
            lone["user_query"] = uq[:lim]
            lone["final_answer"] = fa[:lim]
            text = render_slice(start, [lone])
            if estimate_tokens_scheme_c(text) <= max_tok:
                return text
        return text
    return "\n".join(header).strip()


def append_turn(
    *,
    conversation_id: str,
    puid: str,
    turn: dict[str, Any],
) -> None:
    """追加一轮到 `turns`（全量保留）；窗口截取仅在 build_conversation_context_block 读取时进行。"""
    col = _collection()
    now = datetime.now(timezone.utc).isoformat()
    col.update_one(
        {"_id": conversation_id},
        {
            "$setOnInsert": {
                "_id": conversation_id,
                "puid": puid,
                "created_at": now,
            },
            "$set": {"updated_at": now},
            "$push": {"turns": turn},
        },
        upsert=True,
    )


def build_turn_document(*, user_query: str, merged_state: dict[str, Any]) -> dict[str, Any]:
    """Mongo 单轮文档：用户问题、完整 llm_traces、可序列化状态快照。"""
    preview = merged_state.get("query_result_preview")
    if isinstance(preview, list) and len(preview) > 30:
        preview = preview[:30]

    keys = (
        "terminal",
        "phase",
        "need_sql",
        "template_id",
        "target_table",
        "table_pick_reason",
        "dimensions",
        "metrics",
        "analysis_summary",
        "sql",
        "sql_valid",
        "validation_error",
        "execution_ok",
        "execution_error",
        "query_row_count",
        "sql_attempts",
    )
    snap: dict[str, Any] = {k: merged_state.get(k) for k in keys}
    snap["query_result_preview"] = preview

    return {
        "user_query": user_query,
        "final_answer": (merged_state.get("final_answer") or "").strip(),
        "llm_traces": merged_state.get("llm_traces") or [],
        "state": snap,
    }
