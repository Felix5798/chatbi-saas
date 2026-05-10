"""会话基础信息：MySQL（与业务 SELECT 共用 `storage.mysql_engine`）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import text

from storage.mysql_engine import get_chatbi_mysql_engine


def _get_engine():
    return get_chatbi_mysql_engine()


DDL_CONVERSATION = """
CREATE TABLE IF NOT EXISTS chatbi_conversation (
    id VARCHAR(36) NOT NULL PRIMARY KEY,
    puid VARCHAR(128) NOT NULL,
    title VARCHAR(512) NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    INDEX idx_chatbi_conv_puid_updated (puid, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""


def ensure_conversation_table() -> None:
    eng = _get_engine()
    with eng.begin() as conn:
        conn.execute(text(DDL_CONVERSATION))


def create_conversation(puid: str, title: str | None = None) -> str:
    cid = str(uuid.uuid4())
    now = datetime.utcnow()
    eng = _get_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO chatbi_conversation (id, puid, title, created_at, updated_at) "
                "VALUES (:id, :puid, :title, :c, :u)"
            ),
            {
                "id": cid,
                "puid": puid,
                "title": title[:512] if title else None,
                "c": now,
                "u": now,
            },
        )
    return cid


def touch_conversation(conversation_id: str) -> None:
    eng = _get_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                "UPDATE chatbi_conversation SET updated_at = :u WHERE id = :id"
            ),
            {"id": conversation_id, "u": datetime.utcnow()},
        )


def get_conversation_for_puid(conversation_id: str, puid: str) -> dict[str, Any] | None:
    eng = _get_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT id, puid, title, created_at, updated_at "
                "FROM chatbi_conversation WHERE id = :id AND puid = :puid"
            ),
            {"id": conversation_id, "puid": puid},
        ).mappings().first()
    return dict(row) if row else None
