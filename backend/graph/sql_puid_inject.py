"""用 sqlglot AST 在每条 SELECT（含子查询、JOIN、CTE）上为物理表追加 `别名.puid = <值>`。"""

from __future__ import annotations

from sqlglot import exp, parse_one
from sqlglot.errors import ParseError


def _and_all(exprs: list[exp.Expression]) -> exp.Expression:
    out = exprs[0]
    for e in exprs[1:]:
        out = exp.And(this=out, expression=e)
    return out


def _direct_physical_tables(sel: exp.Select) -> list[exp.Table]:
    """当前 SELECT 的 FROM / JOIN 上的物理表（不含派生表子查询）。"""
    tables: list[exp.Table] = []
    from_obj = sel.args.get("from_")
    if isinstance(from_obj, exp.From):
        root = from_obj.this
        if isinstance(root, exp.Table):
            tables.append(root)
    for join in sel.args.get("joins") or []:
        if isinstance(join, exp.Join) and isinstance(join.this, exp.Table):
            tables.append(join.this)
    return tables


def inject_puid_into_select_sql(sql: str, puid: str) -> tuple[bool, str, str]:
    """
    解析 MySQL 方言 SELECT，在每个包含物理表的 SELECT 上 AND 拼接限定后的 puid 条件。
    返回 (是否成功, 注入后的 SQL 或空串, 错误说明)。
    """
    raw = (sql or "").strip()
    if not raw:
        return False, "", "SQL 为空"
    puid_s = str(puid).strip()
    if not puid_s:
        return False, "", "puid 为空"

    try:
        tree = parse_one(raw, dialect="mysql")
    except ParseError as e:
        return False, "", f"SQL AST 解析失败：{e}"

    lit = exp.Literal.string(puid_s)
    for sel in tree.find_all(exp.Select):
        tables = _direct_physical_tables(sel)
        if not tables:
            continue
        preds: list[exp.Expression] = []
        for t in tables:
            alias = t.alias_or_name
            preds.append(exp.EQ(this=exp.column("puid", alias), expression=lit))
        sel.where(_and_all(preds), append=True, copy=False)

    try:
        out = tree.sql(dialect="mysql")
    except Exception as e:  # noqa: BLE001
        return False, "", f"SQL 反序列化失败：{e}"
    return True, out, ""
