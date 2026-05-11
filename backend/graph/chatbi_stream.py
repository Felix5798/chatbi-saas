"""五步结构流式事件：合并 LangGraph updates 后产出 step / progress / terminal。"""

from __future__ import annotations

import json
import logging
from typing import Any, Iterator, Mapping

from graph.chatbi_graph import MAX_SQL_ATTEMPTS, TEMPLATE_SINGLE_TABLE, build_chatbi_graph
from metadata.semantic_model import get_table_model

log = logging.getLogger(__name__)


def _step(step: int, content: str) -> dict[str, Any]:
    return {
        "event": "step",
        "step": step,
        "content": content.strip(),
    }


def _labels_join(meta: Any, fields: list[str], labels: dict[str, str]) -> str:
    parts: list[str] = []
    for f in fields:
        lab = labels.get(f, f)
        parts.append(f"{lab}（`{f}`）")
    return "、".join(parts) if parts else "—"


def _events_after_node(node: str, merged: dict[str, Any]) -> list[dict[str, Any]]:
    if merged.get("terminal") == "llm_error" and node in (
        "classify_need_sql",
        "semantic_analysis",
        "sql_generation",
        "summarize_answer",
    ):
        msg = (merged.get("final_answer") or "").strip() or "模型调用失败。"
        return [
            _step(5, msg),
            {"event": "terminal", "terminal": "llm_error"},
        ]

    out: list[dict[str, Any]] = []

    if node == "classify_need_sql":
        if merged.get("terminal") == "refuse":
            body = (merged.get("final_answer") or "").strip()
            out.append(
                _step(
                    1,
                    "当前问题不属于数据分析取数场景，无法按数据查询流程回答。\n" + body,
                )
            )
            out.append({"event": "terminal", "terminal": "refuse"})
        elif merged.get("need_sql"):
            out.append(
                _step(1, "这是一个数据分析类的问题，下面我们进行回答。")
            )

    elif node == "semantic_analysis":
        tid = merged.get("template_id") or TEMPLATE_SINGLE_TABLE
        out.append(
            _step(
                2,
                "本次回答采用单表模板：基于一张业务表编写 SELECT 查询"
                f"（模板标识：`{tid}`；当前系统仅支持该模板）。",
            )
        )
        tbl = (merged.get("target_table") or "").strip()
        if tbl:
            out.append(
                {
                    "event": "progress",
                    "message": f"已选定数据表 `{tbl}`，正在分析维度与指标…",
                }
            )
        meta = get_table_model(merged.get("target_table"))
        dims = list(merged.get("dimensions") or [])
        mets = list(merged.get("metrics") or [])
        if dims and mets:
            dim_txt = _labels_join(meta, dims, meta.dimension_labels)
            met_txt = _labels_join(meta, mets, meta.metric_labels)
            reason = (merged.get("table_pick_reason") or "").strip()
            reason_line = f"选表说明：{reason}\n" if reason else ""
            out.append(
                _step(
                    3,
                    "经过分析，本问题的指标为："
                    f"{met_txt}\n维度为：{dim_txt}\n{reason_line}"
                    f"将查询数据表：`{meta.table}`。",
                )
            )

    elif node == "sql_generation":
        if merged.get("terminal") == "sql_error":
            err = (
                (merged.get("execution_error") or "").strip()
                or (merged.get("validation_error") or "").strip()
                or "未知错误"
            )
            sql = (merged.get("sql") or "").strip()
            out.append(
                _step(
                    4,
                    "多次校验或执行未通过，最后一次 SQL 如下：\n"
                    f"错误：{err}\n```sql\n{sql}\n```",
                )
            )
            out.append(
                _step(
                    5,
                    "已超过最大重试次数；请检查数据库连接、语义层与 SQL 后重试。",
                )
            )
            out.append({"event": "terminal", "terminal": "sql_error"})
        elif merged.get("sql_valid"):
            sql = (merged.get("sql") or "").strip()
            out.append(
                _step(4, "我们生成的 SQL 如下：\n```sql\n" + sql + "\n```")
            )
            out.append(
                {
                    "event": "progress",
                    "message": "SQL 校验通过，正在连接数据库执行查询…",
                }
            )

    elif node == "execute_query":
        if merged.get("execution_ok"):
            n = int(merged.get("query_row_count") or 0)
            out.append(
                {
                    "event": "progress",
                    "message": f"查询已执行成功，共返回 {n} 行（节选将用于总结）。",
                }
            )
        else:
            ee = (merged.get("execution_error") or "").strip()
            attempts = int(merged.get("sql_attempts") or 0)
            if attempts < MAX_SQL_ATTEMPTS:
                out.append(
                    {
                        "event": "progress",
                        "message": f"查询执行失败或超时，将根据错误信息重新生成 SQL：{ee[:300]}",
                    }
                )

    elif node == "summarize_answer":
        ans = (merged.get("final_answer") or "").strip()
        out.append({"event": "progress", "message": "正在生成简要结论…"})
        out.append(_step(5, ans))

    elif node == "sql_retry_exhausted":
        err = (
            (merged.get("execution_error") or "").strip()
            or (merged.get("validation_error") or "").strip()
            or "未知错误"
        )
        sql = (merged.get("sql") or "").strip()
        out.append(
            _step(
                4,
                "多次校验或执行未通过，最后一次 SQL 如下：\n"
                f"错误：{err}\n```sql\n{sql}\n```",
            )
        )
        out.append(
            _step(
                5,
                "已超过最大重试次数；请检查数据库连接、语义层与 SQL 后重试。",
            )
        )
        out.append({"event": "terminal", "terminal": "sql_error"})

    return out


def stream_chatbi_steps(
    user_query: str,
    *,
    conversation_context: str = "",
    puid: str = "",
    merged_accumulator: dict[str, Any] | None = None,
) -> Iterator[Mapping[str, Any]]:
    """产出 step / progress / terminal 事件，供 CLI 或 SSE 使用。"""
    app = build_chatbi_graph()
    merged: dict[str, Any] = {
        "user_query": user_query,
        "conversation_context": conversation_context,
        "puid": (puid or "").strip(),
    }
    if merged_accumulator is not None:
        merged_accumulator.clear()
        merged_accumulator.update(merged)
    for update in app.stream(
        {
            "user_query": user_query,
            "conversation_context": conversation_context,
            "puid": (puid or "").strip(),
            "llm_traces": [],
        },
        stream_mode="updates",
    ):
        if not isinstance(update, dict):
            continue
        for node, payload in update.items():
            if isinstance(payload, dict):
                merged.update(payload)
                if merged_accumulator is not None:
                    merged_accumulator.clear()
                    merged_accumulator.update(merged)
            for ev in _events_after_node(str(node), merged):
                log.info(
                    "chatbi_stage node=%s event=%s payload=%s",
                    node,
                    ev.get("event"),
                    json.dumps(ev, ensure_ascii=False, default=str),
                )
                yield ev
