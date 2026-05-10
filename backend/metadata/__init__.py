"""数据库语义层：表清单、维度与指标元数据。"""

from metadata.semantic_model import (
    DEFAULT_SINGLE_TABLE,
    SingleTableModel,
    TABLE_CATALOG,
    all_allowed_table_names,
    allowed_tables,
    format_table_catalog_for_llm,
    get_table_model,
)

__all__ = [
    "DEFAULT_SINGLE_TABLE",
    "SingleTableModel",
    "TABLE_CATALOG",
    "all_allowed_table_names",
    "allowed_tables",
    "format_table_catalog_for_llm",
    "get_table_model",
]
