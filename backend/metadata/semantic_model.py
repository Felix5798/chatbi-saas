"""数据库表语义元数据：多表清单，供选表与单表 SELECT 模板使用。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SingleTableModel:
    """单表 SELECT 模板依赖的元数据（每张表一条）。"""

    table: str
    table_alias: str
    dimensions: tuple[str, ...]
    metrics: tuple[str, ...]
    dimension_labels: dict[str, str]
    metric_labels: dict[str, str]
    description: str = ""
    match_keywords: tuple[str, ...] = ()


# --- 表清单：后续可改为 YAML / 数据库加载 ---
SALES_ORDERS = SingleTableModel(
    table="sales_orders",
    table_alias="t",
    dimensions=("order_date", "region", "category"),
    metrics=("order_amount", "order_count"),
    dimension_labels={
        "order_date": "订单日期",
        "region": "区域",
        "category": "品类",
    },
    metric_labels={
        "order_amount": "订单金额(求和)",
        "order_count": "订单数(计数)",
    },
    description="订单明细：按时间、区域、品类分析成交金额与单量。",
    match_keywords=("订单", "销售", "区域", "品类", "金额", "下单", "成交"),
)

WAREHOUSE_INVENTORY = SingleTableModel(
    table="warehouse_inventory",
    table_alias="t",
    dimensions=("sku", "warehouse_code", "snapshot_date"),
    metrics=("stock_qty", "sku_count"),
    dimension_labels={
        "sku": "SKU",
        "warehouse_code": "仓库编码",
        "snapshot_date": "快照日期",
    },
    metric_labels={
        "stock_qty": "在库数量(求和)",
        "sku_count": "SKU 个数(计数)",
    },
    description="仓库库存快照：按 SKU、仓库查看在库数量与 SKU 数。",
    match_keywords=("库存", "仓库", "在库", "备货", "sku", "仓"),
)

SALES_PROFIT_HOUR = SingleTableModel(
    table="dws_sales_profit_hour",
    table_alias="t",
    dimensions=(
        "stat_date",
        "stat_hour",
        "puid",
        "shop_id",
        "asin",
        "parent_asin",
        "sku",
        "spu",
    ),
    metrics=(
        "sales_amount",
        "sales_amount_no_tax",
        "tax_amount",
        "commission",
        "product_discount_tax",
        "promo_discount_tax",
        "buyer_logistics_fee",
        "fba_logistics_fee",
        "seckill_fee",
        "sp_ad_fee",
        "sb_ad_fee",
        "sd_ad_fee",
        "total_ad_fee",
        "purchase_cost",
        "first_mile_logistics_fee",
        "amazon_over_storage_fee",
        "profit",
    ),
    dimension_labels={
        "stat_date": "统计日期(天粒度，字段 stat_date)",
        "stat_hour": "统计小时(小时粒度，字段 stat_hour)",
        "puid": "电商公司主账号ID",
        "shop_id": "店铺ID",
        "asin": "商品ASIN",
        "parent_asin": "父ASIN",
        "sku": "商品SKU",
        "spu": "商品SPU",
    },
    metric_labels={
        "sales_amount": "销售额(求和)",
        "sales_amount_no_tax": "不含税销售额(求和)",
        "tax_amount": "税费(求和)",
        "commission": "佣金(求和)",
        "product_discount_tax": "商品折扣税(求和)",
        "promo_discount_tax": "促销折扣税(求和)",
        "buyer_logistics_fee": "买家物流费(求和)",
        "fba_logistics_fee": "FBA物流费(求和)",
        "seckill_fee": "秒杀费(求和)",
        "sp_ad_fee": "SP广告费(求和)",
        "sb_ad_fee": "SB广告费(求和)",
        "sd_ad_fee": "SD广告费(求和)",
        "total_ad_fee": "广告费合计(求和)",
        "purchase_cost": "采购成本(求和)",
        "first_mile_logistics_fee": "头程物流费(求和)",
        "amazon_over_storage_fee": "亚马逊超量仓储费(求和)",
        "profit": "利润(求和)",
    },
    description=(
        "销售利润宽表：支持按 stat_date（日）、stat_hour（小时）及主账号、店铺、商品等维度统计销售额、费用、成本与利润。"
        "按天汇总用 stat_date GROUP BY；按小时趋势用 stat_hour GROUP BY；可同时保留商品维度。"
    ),
    match_keywords=(
        "销售",
        "利润",
        "销售额",
        "佣金",
        "广告费",
        "成本",
        "仓储费",
        "物流费",
        "亚马逊",
        "店铺",
        "商品",
        "asin",
        "erp",
        "小时",
        "天",
        "日",
        "日期",
        "时间",
        "趋势",
        "stat_date",
        "stat_hour",
    ),
)

TABLE_CATALOG: tuple[SingleTableModel, ...] = (WAREHOUSE_INVENTORY,SALES_PROFIT_HOUR)

# 兼容旧引用：默认取清单中的第一张表
DEFAULT_SINGLE_TABLE = TABLE_CATALOG[0]


def all_allowed_table_names() -> frozenset[str]:
    return frozenset(m.table for m in TABLE_CATALOG)


def get_table_model(table_name: str | None) -> SingleTableModel:
    """按物理表名解析；未知或空则回退到清单首表。"""
    if not table_name:
        return TABLE_CATALOG[0]
    for m in TABLE_CATALOG:
        if m.table == table_name:
            return m
    return TABLE_CATALOG[0]


def format_table_catalog_for_llm() -> str:
    """给大模型的可读表清单（须从中选一个 table 字段）。"""
    lines: list[str] = []
    for m in TABLE_CATALOG:
        kws = "、".join(m.match_keywords) if m.match_keywords else "—"
        lines.append(
            f"- 表名 `{m.table}`：{m.description.strip()} "
            f"【匹配词：{kws}】"
        )
    return "\n".join(lines)


def allowed_tables() -> frozenset[str]:
    return all_allowed_table_names()
