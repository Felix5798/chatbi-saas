"""只读 SELECT 执行：仅连接 MySQL（SQLAlchemy + PyMySQL），不使用 PostgreSQL 或其它库的连接器。"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, text

MAX_FETCH_ROWS = int(os.environ.get("CHATBI_QUERY_MAX_ROWS", "500"))

_engine = None


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "缺少 DATABASE_URL：请在项目根目录 `.env` 中设置 "
            "（SQLAlchemy URL，例如 mysql+pymysql://用户:密码@主机:3306/库名?charset=utf8mb4）。"
        )
    return url


def _get_engine():
    global _engine
    if _engine is None:
        # JDBC：useSSL=false → 不使用 SSL。
        _engine = create_engine(
            _database_url(),
            pool_pre_ping=True,
            connect_args={"ssl_disabled": True},
        )
    return _engine


def _jsonable_row(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if v is None:
            out[k] = None
        elif isinstance(v, (datetime, date)):
            out[k] = v.isoformat()
        elif isinstance(v, Decimal):
            out[k] = float(v)
        elif isinstance(v, (bytes, bytearray)):
            out[k] = v.decode("utf-8", errors="replace")
        else:
            out[k] = v
    return out


def execute_select_readonly(
    sql: str,
    *,
    timeout_sec: float | None = None,
) -> tuple[bool, list[dict[str, Any]], str, int]:
    """
    执行一条已通过静态校验的 SELECT。
    返回 (成功, 行列表, 错误信息, 实际获取行数)。
    """
    engine = _get_engine()

    tsec = timeout_sec if timeout_sec is not None else float(os.environ.get("CHATBI_QUERY_TIMEOUT_SEC", "30"))

    def _run() -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        with engine.connect() as conn:
            result = conn.execute(text(sql))
            for i, r in enumerate(result.mappings()):
                if i >= MAX_FETCH_ROWS:
                    break
                rows.append(_jsonable_row(dict(r)))
        return rows

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(_run)
            data = fut.result(timeout=tsec)
        return True, data, "", len(data)
    except FuturesTimeout:
        return False, [], f"查询执行超时（超过 {tsec:g} 秒）", 0
    except Exception as e:  # noqa: BLE001
        return False, [], str(e), 0
