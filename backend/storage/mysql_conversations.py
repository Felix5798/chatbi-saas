"""ChatBI 会话基础信息：MySQL（与业务查询库共用 DATABASE_URL）。"""

from __future__ import annotations

import os
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import create_engine, text

_engine = None


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "缺少 DATABASE_URL：请在项目根目录 `.env` 中配置 "
            "（例如 mysql+pymysql://用户:密码@主机:3306/库名?charset=utf8mb4）。"
        )
    return url


def _get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(
            _database_url(),
            pool_pre_ping=True,
            connect_args={"ssl_disabled": True},
        )
    return _engine


def ensure_conversations_table() -> None:
    ddl = """
    CREATE TABLE IF NOT EXISTS chatbi_conversations (
      id BIGINT NOT NULL AUTO_INCREMENT,
      conversation_id VARCHAR(64) NOT NULL,
      puid VARCHAR(128) NOT NULL,
      created_at DATETIME(6) NOT NULL,
      updated_at DATETIME(6) NOT NULL,
      PRIMARY KEY (id),
      UNIQUE KEY uk_conversation_id (conversation_id),
      KEY idx_puid (puid)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """
    eng = _get_engine()
    with eng.begin() as conn:
        conn.execute(text(ddl))


def create_conversation(puid: str) -> str:
    cid = str(uuid.uuid4())
    now = datetime.utcnow()
    eng = _get_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO chatbi_conversations "
                "(conversation_id, puid, created_at, updated_at) "
                "VALUES (:cid, :puid, :created_at, :updated_at)"
            ),
            {"cid": cid, "puid": puid, "created_at": now, "updated_at": now},
        )
    return cid


def get_conversation(conversation_id: str, puid: str) -> dict[str, Any] | None:
    eng = _get_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT conversation_id, puid, created_at, updated_at "
                "FROM chatbi_conversations "
                "WHERE conversation_id = :cid AND puid = :puid LIMIT 1"
            ),
            {"cid": conversation_id, "puid": puid},
        ).mappings().first()
    return dict(row) if row else None


def touch_conversation(conversation_id: str, puid: str) -> None:
    now = datetime.utcnow()
    eng = _get_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                "UPDATE chatbi_conversations SET updated_at = :ts "
                "WHERE conversation_id = :cid AND puid = :puid"
            ),
            {"ts": now, "cid": conversation_id, "puid": puid},
        )


def list_conversations(puid: str, *, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
    """按最近更新时间倒序列出会话（仅 MySQL 元数据）。"""
    lim = max(1, min(int(limit), 500))
    off = max(0, int(offset))
    eng = _get_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT conversation_id, puid, created_at, updated_at "
                "FROM chatbi_conversations "
                "WHERE puid = :puid "
                "ORDER BY updated_at DESC "
                "LIMIT :lim OFFSET :off"
            ),
            {"puid": puid, "lim": lim, "off": off},
        ).mappings().all()
    return [dict(r) for r in rows]


def delete_conversation_row(conversation_id: str, puid: str) -> bool:
    """删除会话元数据行；返回是否删除到至少一行。"""
    eng = _get_engine()
    with eng.begin() as conn:
        r = conn.execute(
            text(
                "DELETE FROM chatbi_conversations "
                "WHERE conversation_id = :cid AND puid = :puid"
            ),
            {"cid": conversation_id, "puid": puid},
        )
    return (getattr(r, "rowcount", 0) or 0) > 0
