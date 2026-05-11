"""SQL AST 约束：SELECT 列数、禁止 SELECT *、IN 列表长度；可选裁剪最外层投影列。"""

from __future__ import annotations

import os

from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

SQL_AST_APPLY_TRIM = os.environ.get("CHATBI_SQL_AST_TRIM_COLUMNS", "true").strip().lower() in (
    "1",
    "true",
    "yes",
)


def _root_union_selects(tree: exp.Expression) -> list[exp.Select]:
    """最外层 UNION 链上的 SELECT（用于统一裁剪列数以保持 UNION 列数一致）。"""
    out: list[exp.Select] = []

    def walk(e: exp.Expression) -> None:
        if isinstance(e, exp.Union):
            walk(e.this)
            walk(e.expression)
        elif isinstance(e, exp.Select):
            out.append(e)

    walk(tree)
    return out


def _has_projection_star(sel: exp.Select) -> bool:
    for e in sel.expressions:
        if isinstance(e, exp.Star):
            return True
        if isinstance(e, exp.Column) and isinstance(e.this, exp.Star):
            return True
    return False


def _trim_select_list(sel: exp.Select, max_cols: int) -> None:
    exprs = list(sel.expressions)
    if len(exprs) <= max_cols:
        return
    sel.set("expressions", exprs[:max_cols])


def _trim_root_projections(tree: exp.Expression, max_cols: int) -> None:
    if isinstance(tree, exp.Union):
        for s in _root_union_selects(tree):
            _trim_select_list(s, max_cols)
    elif isinstance(tree, exp.Select):
        _trim_select_list(tree, max_cols)


def _validate_inner_selects_no_star(tree: exp.Expression) -> tuple[bool, str]:
    """子查询内也禁止 SELECT *（避免宽表拖 token）。"""
    for sel in tree.find_all(exp.Select):
        if _has_projection_star(sel):
            return False, "禁止使用 SELECT *，请明确列出列（至多 10 列；超出将保留前列）。"
    return True, ""


def _max_in_list_items() -> int:
    return max(1, int(os.environ.get("CHATBI_SQL_MAX_IN_LIST_ITEMS", "50")))


def _max_select_columns() -> int:
    return max(1, int(os.environ.get("CHATBI_SQL_MAX_SELECT_COLUMNS", "10")))


def _validate_in_lists(tree: exp.Expression) -> tuple[bool, str]:
    lim = _max_in_list_items()
    for node in tree.find_all(exp.In):
        if node.args.get("query"):
            continue
        exprs = node.expressions
        if not exprs:
            continue
        vals = exprs if isinstance(exprs, list) else [exprs]
        if len(vals) > lim:
            return False, f"WHERE 中 IN 列表最多 {lim} 项，当前 {len(vals)}，请缩小范围或改聚合查询。"
    return True, ""


def _validate_select_column_counts(tree: exp.Expression, max_cols: int) -> tuple[bool, str]:
    for sel in tree.find_all(exp.Select):
        n = len(sel.expressions)
        if n > max_cols:
            return (
                False,
                f"SELECT 投影列数为 {n}，超过上限 {max_cols}；请只保留关键列或分为多次查询。",
            )
    return True, ""


def apply_sql_ast_limits(sql: str) -> tuple[bool, str, str]:
    """
    解析 MySQL SELECT，执行列数 / IN / SELECT * 约束。
    若开启 CHATBI_SQL_AST_TRIM_COLUMNS，则将最外层 UNION 链上各 SELECT 投影裁剪至 max_cols。
    返回 (是否仍合法, 错误信息, 可能改写后的 SQL)。
    """
    raw = (sql or "").strip()
    if not raw:
        return False, "SQL 为空", raw
    max_cols = _max_select_columns()
    try:
        tree = parse_one(raw, dialect="mysql")
    except ParseError as e:
        return False, f"SQL AST 解析失败：{e}", raw

    ok_star, err_star = _validate_inner_selects_no_star(tree)
    if not ok_star:
        return False, err_star, raw

    ok_in, err_in = _validate_in_lists(tree)
    if not ok_in:
        return False, err_in, raw

    if SQL_AST_APPLY_TRIM:
        _trim_root_projections(tree, max_cols)

    ok_cc, err_cc = _validate_select_column_counts(tree, max_cols)
    if not ok_cc:
        return False, err_cc, raw

    try:
        out = tree.sql(dialect="mysql")
    except Exception as e:  # noqa: BLE001
        return False, f"SQL AST 序列化失败：{e}", raw
    return True, "", out
