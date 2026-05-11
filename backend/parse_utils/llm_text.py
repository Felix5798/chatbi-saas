"""从大模型返回的文本中解析 JSON 对象与 SQL 代码块。"""

from __future__ import annotations

import json
import re
from typing import Any


def parse_json_object_from_llm_text(text: str) -> dict[str, Any]:
    """从模型输出中提取首个 JSON 对象（支持 ```json 围栏或裸 `{`…`}`）。"""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.DOTALL)
    if m:
        t = m.group(1)
    else:
        start = t.find("{")
        end = t.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("no json object in model output")
        t = t[start : end + 1]
    return json.loads(t)


def extract_sql_from_llm_text(text: str) -> str:
    """从模型输出中提取一条 SELECT（```sql 围栏或以 select 开头的文本）。"""
    t = text.strip()
    m = re.search(r"```(?:sql)?\s*(.*?)```", t, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    if t.lower().startswith("select"):
        return t.strip()
    raise ValueError("no SQL found in model output")
