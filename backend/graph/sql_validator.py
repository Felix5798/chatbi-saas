"""轻量 SQL 校验：单表 SELECT、禁止写操作、表名白名单。"""

from __future__ import annotations

import re
from collections.abc import Iterable


_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|merge|grant|revoke|call|execute)\b",
    re.IGNORECASE,
)
_FROM = re.compile(
    r"\bfrom\s+([`\"]?[\w]+[`\"]?)(?:\s+as)?\s+([\w]+)?",
    re.IGNORECASE | re.DOTALL,
)


def _strip_sql_comments(sql: str) -> str:
    s = re.sub(r"--.*?$", "", sql, flags=re.MULTILINE)
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.DOTALL)
    return s


def validate_select_sql(
    sql: str,
    allowed_tables: Iterable[str],
    *,
    max_length: int = 8000,
) -> tuple[bool, str]:
    if not sql or not sql.strip():
        return False, "SQL 为空"
    raw = sql.strip()
    if len(raw) > max_length:
        return False, f"SQL 过长（>{max_length}）"
    if ";" in raw.rstrip().rstrip(";"):
        return False, "不允许在同一字符串中包含多条语句（分号）"
    cleaned = _strip_sql_comments(raw).strip()
    if not cleaned.lower().startswith("select"):
        return False, "仅允许以 SELECT 开头的查询"
    if _FORBIDDEN.search(cleaned):
        return False, "检测到潜在写操作或危险关键字"
    allow = {t.lower() for t in allowed_tables}
    for m in _FROM.finditer(cleaned):
        table_token = m.group(1)
        if table_token is None:
            continue
        name = table_token.strip("`\"")
        if name.lower() not in allow:
            return False, f"表 {name} 不在白名单内，当前仅允许: {', '.join(sorted(allow))}"
    if not _FROM.search(cleaned):
        return False, "未检测到 FROM 子句"
    return True, ""
