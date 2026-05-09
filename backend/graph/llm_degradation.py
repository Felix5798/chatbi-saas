"""模型不可用、输出不可解析或 invoke 失败时的统一降级策略。"""

from __future__ import annotations

from typing import Literal

from graph.semantic_model import SingleTableModel, TABLE_CATALOG

# 无模型时用于粗判「是否与取数相关」的关键词（与业务可后续改为配置）
DATA_QUERY_HINTS: tuple[str, ...] = (
    "查询",
    "统计",
    "分析",
    "sql",
    "多少",
    "总和",
    "均值",
    "平均",
    "分组",
    "按",
    "趋势",
    "对比",
    "销售",
    "订单",
    "金额",
    "数量",
    "维度",
    "指标",
    "库存",
    "仓库",
    "在库",
)


def fallback_pick_table(
    user_query: str,
    catalog: tuple[SingleTableModel, ...] = TABLE_CATALOG,
) -> SingleTableModel:
    """无 Key 或选表 JSON 无效时：按表名、描述、关键词在清单里打分选表。"""
    if not catalog:
        raise ValueError("table catalog is empty")
    if len(catalog) == 1:
        return catalog[0]
    q = user_query
    ql = q.lower()
    best = catalog[0]
    best_score = -1
    for m in catalog:
        score = 0
        if m.table.lower() in ql:
            score += 10
        for kw in m.match_keywords:
            if kw.lower() in ql:
                score += 3
        for token in m.description.replace("，", " ").replace("。", " ").split():
            t = token.strip()
            if len(t) > 1 and t in q:
                score += 1
        if score > best_score:
            best_score = score
            best = m
    return best


def fallback_need_sql(user_query: str) -> bool:
    """无 Key 或分类 JSON 解析失败时：用语义关键词粗判是否需要 SQL。"""
    return any(k in user_query for k in DATA_QUERY_HINTS)


def fallback_analyze_dims_metrics(
    user_query: str,
    meta: SingleTableModel,
) -> tuple[list[str], list[str], str]:
    """无 Key 或分析 JSON 解析失败时：按标签/字段名命中选维度/指标，否则用元数据首项。"""
    chosen_d: list[str] = []
    chosen_m: list[str] = []
    ql = user_query.lower()
    for d in meta.dimensions:
        lab = meta.dimension_labels.get(d, d)
        if lab in user_query or d.lower() in ql:
            chosen_d.append(d)
    if not chosen_d:
        chosen_d = [meta.dimensions[0]]
    for m in meta.metrics:
        lab = meta.metric_labels.get(m, m)
        if lab in user_query or m.lower() in ql:
            chosen_m.append(m)
    if not chosen_m:
        chosen_m = [meta.metrics[0]]
    labels_d = [f"{d}({meta.dimension_labels.get(d, d)})" for d in chosen_d]
    labels_m = [f"{m}({meta.metric_labels.get(m, m)})" for m in chosen_m]
    summary = f"- 维度：{', '.join(labels_d)}\n- 指标：{', '.join(labels_m)}"
    return chosen_d, chosen_m, summary


def _fallback_metric_expr(table_alias: str, metric: str) -> str:
    ml = metric.lower()
    if ml.endswith("_count") or ml == "order_count":
        return f"COUNT(*) AS {metric}"
    return f"SUM({table_alias}.{metric}) AS {metric}"


def fallback_generate_sql(
    meta: SingleTableModel,
    dimensions: list[str],
    metrics: list[str],
    _prev_error: str | None = None,
) -> str:
    """无 Key、SQL 块解析失败或生成 invoke 失败时：按维度/指标拼单表 SELECT。"""
    t = meta.table_alias
    group_cols: list[str] = []
    select_parts: list[str] = []
    for d in dimensions:
        if d not in meta.dimensions:
            continue
        col = f"{t}.{d}"
        group_cols.append(col)
        select_parts.append(col)
    for m in metrics:
        if m not in meta.metrics:
            continue
        select_parts.append(_fallback_metric_expr(t, m))
    if not any("SUM(" in p or p.startswith("COUNT(") for p in select_parts):
        m0 = meta.metrics[0]
        select_parts.append(_fallback_metric_expr(t, m0))
    select_clause = ",\n  ".join(select_parts)
    sql = f"SELECT\n  {select_clause}\nFROM {meta.table} {t}\nWHERE 1=1"
    if group_cols:
        sql += "\nGROUP BY\n  " + ",\n  ".join(group_cols)
    sql += "\nLIMIT 5000"
    return sql.strip()


def fallback_summarize_answer(
    analysis_summary: str,
    sql: str,
    *,
    cause: Literal["no_llm", "model_error"] = "no_llm",
    query_row_count: int = 0,
    preview_json: str = "",
) -> str:
    """无 Key、总结 invoke 失败或不可用时：模板化自然语言 + SQL 块。"""
    if cause == "no_llm":
        tail = (
            "说明：当前为离线桩模式，未调用大模型生成自然语言解读；"
            "配置 DASHSCOPE_API_KEY 后可启用通义总结。"
        )
    else:
        tail = (
            "说明：模型调用或解析失败，已降级为本地模板输出；"
            "请检查网络与 DASHSCOPE_API_KEY 后重试。"
        )
    data_block = ""
    if preview_json.strip():
        data_block = (
            f"\n\n查询已执行，返回预览行数标识为 {query_row_count}；"
            f"结果节选：\n{preview_json}\n"
        )
    return (
        f"{analysis_summary}\n\n"
        "（完整 SQL 已在其他步骤单独给出，此处不重复。）"
        f"{data_block}\n"
        f"{tail}"
    )
