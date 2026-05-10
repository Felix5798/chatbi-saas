"""多轮对话上下文：MongoDB（每轮用户原文、prompt 追踪、助手输出）。"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

from pymongo import MongoClient
from pymongo.collection import Collection

_client: MongoClient | None = None


def _collection() -> Collection:
    global _client
    uri = os.environ.get("MONGODB_URI", "mongodb://127.0.0.1:27017").strip()
    db_name = os.environ.get("MONGODB_DB", "chatbi").strip()
    if _client is None:
        _client = MongoClient(uri)
    return _client[db_name]["chatbi_turn"]


def ensure_turn_indexes() -> None:
    coll = _collection()
    coll.create_index([("conversation_id", 1), ("turn_index", 1)], unique=True)
    coll.create_index([("conversation_id", 1), ("created_at", 1)])


def next_turn_index(conversation_id: str) -> int:
    coll = _collection()
    doc = coll.find_one({"conversation_id": conversation_id}, sort=[("turn_index", -1)])
    if not doc:
        return 1
    return int(doc["turn_index"]) + 1


def insert_turn(
    *,
    conversation_id: str,
    puid: str,
    turn_index: int,
    user_query: str,
    prompt_trace: list[dict[str, Any]],
    assistant: dict[str, Any],
) -> None:
    coll = _collection()
    coll.insert_one(
        {
            "conversation_id": conversation_id,
            "puid": puid,
            "turn_index": turn_index,
            "user_query": user_query,
            "prompt_trace": prompt_trace,
            "assistant": assistant,
            "created_at": datetime.utcnow(),
        }
    )


def fetch_recent_turns_for_prompt(conversation_id: str, limit: int = 5) -> list[dict[str, Any]]:
    """取最近 limit 轮（含 user_query 与 assistant 摘要），按时间正序。"""
    coll = _collection()
    cur = coll.find({"conversation_id": conversation_id}).sort("turn_index", -1).limit(limit)
    rows = list(cur)
    rows.reverse()
    out: list[dict[str, Any]] = []
    for r in rows:
        ast = r.get("assistant") or {}
        out.append(
            {
                "user_query": r.get("user_query", ""),
                "final_answer": ast.get("final_answer", ""),
                "terminal": ast.get("terminal"),
            }
        )
    return out
