"""节点：SQL 生成与静态校验（内部重试直至通过或耗尽次数）。"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from graph.chatbi_graph import MAX_SQL_ATTEMPTS, ChatBiState
from graph.llm_helpers import (
    MSG_MODEL_FAILED,
    MSG_MODEL_OUTPUT,
    MSG_NO_API_KEY,
    llm_error_return,
    llm_trace,
    sql_regeneration_feedback,
    user_block,
)
from graph.sql_ast_limits import apply_sql_ast_limits
from graph.sql_puid_inject import inject_puid_into_select_sql
from graph.sql_validator import validate_select_sql
from graph.token_estimate import prompt_over_hard_limit_message
from llm.llm_factory import try_make_chat_model
from metadata.semantic_model import all_allowed_table_names, get_table_model
from parse_utils.llm_text import extract_sql_from_llm_text


def _validate_sql(sql: str) -> tuple[bool, str]:
    return validate_select_sql(sql, allowed_tables=all_allowed_table_names())


def sql_generation(state: ChatBiState) -> dict[str, Any]:
    merged: dict[str, Any] = dict(state)
    all_traces: list[dict[str, Any]] = []

    while True:
        attempts = int(merged.get("sql_attempts", 0)) + 1
        meta = get_table_model(merged.get("target_table"))
        prev_error = sql_regeneration_feedback(merged)
        err = f"\n上次错误（请修正 SQL）：\n{prev_error}" if prev_error else ""
        sys_text = (
            "你是 SQL 生成器。只输出一条可在 MySQL 8 上直接执行的 SELECT（单语句），"
            f"目标表名小写 `{meta.table}`，表别名 `{meta.table_alias}`。"
            f"仅允许使用维度列: {list(meta.dimensions)}；指标用 SUM、COUNT 等与元数据语义一致的聚合。"
            "使用 MySQL 语法（如需要可用反引号包裹标识符）；末尾不要分号；建议使用 LIMIT 限制行数；"
            "禁止 SELECT *，须明确列出列；SELECT 投影至多 10 列（仅保留关键维度与指标）；"
            "WHERE 中 IN 枚举项勿超过约 50 个（大范围请改聚合或分段查询）；"
            "不要输出解释；SQL 请放在 ```sql 代码块内。"
            f"{err}"
        )
        core_human = (
            f"目标物理表：{meta.table}\n"
            f"用户问题：{merged['user_query']}\n"
            f"维度：{merged.get('dimensions')}\n指标：{merged.get('metrics')}\n"
            "生成单表查询 SQL。"
        )
        user_text = user_block(merged, core_human)
        llm = try_make_chat_model()
        if llm is None:
            r = llm_error_return(
                MSG_NO_API_KEY,
                node="generate_sql",
                system_text=sys_text,
                user_text=user_text,
            )
            r["llm_traces"] = all_traces + list(r.get("llm_traces") or [])
            return r
        budget_err = prompt_over_hard_limit_message(sys_text, user_text)
        if budget_err:
            r = llm_error_return(
                budget_err,
                node="generate_sql",
                system_text=sys_text,
                user_text=user_text,
            )
            r["llm_traces"] = all_traces + list(r.get("llm_traces") or [])
            return r
        sys = SystemMessage(content=sys_text)
        human = HumanMessage(content=user_text)
        try:
            out = llm.invoke([sys, human])
            text = out.content if isinstance(out.content, str) else str(out.content)
        except Exception as e:
            r = llm_error_return(
                f"{MSG_MODEL_FAILED}（{type(e).__name__}）",
                node="generate_sql",
                system_text=sys_text,
                user_text=user_text,
            )
            r["llm_traces"] = all_traces + list(r.get("llm_traces") or [])
            return r
        try:
            sql = extract_sql_from_llm_text(text)
        except ValueError as e:
            r = llm_error_return(
                f"{MSG_MODEL_OUTPUT}（{e}）",
                node="generate_sql",
                system_text=sys_text,
                user_text=user_text,
                assistant=text.strip(),
            )
            r["llm_traces"] = all_traces + list(r.get("llm_traces") or [])
            return r

        gt = llm_trace(
            "generate_sql",
            system_text=sys_text,
            user_text=user_text,
            assistant=text.strip() if isinstance(text, str) else str(text),
        )
        all_traces.extend(gt["llm_traces"])
        merged["sql"] = sql
        merged["sql_attempts"] = attempts

        ok, verr = _validate_sql(sql)
        if ok:
            ast_ok, ast_err, sql_ast = apply_sql_ast_limits(sql)
            if not ast_ok:
                ok, verr = False, ast_err
            else:
                sql = sql_ast
                ok, verr = _validate_sql(sql)
        if ok:
            puid = (merged.get("puid") or "").strip()
            if puid:
                inj_ok, sql_i, ierr = inject_puid_into_select_sql(sql, puid)
                if not inj_ok:
                    ok, verr = False, (ierr or "").strip() or "puid 条件注入失败"
                else:
                    sql = sql_i
                    ok, verr = _validate_sql(sql)
            if ok:
                return {
                    "llm_traces": all_traces,
                    "sql": sql,
                    "sql_attempts": attempts,
                    "sql_valid": True,
                    "validation_error": "",
                    "execution_error": "",
                    "phase": "sql_validated",
                }
        merged["sql_valid"] = False
        merged["validation_error"] = verr
        merged["execution_error"] = ""
        merged["phase"] = "sql_invalid"
        if attempts >= MAX_SQL_ATTEMPTS:
            err = (verr or "").strip() or "未知错误"
            msg = (
                f"SQL 多次生成、校验或执行未通过，已停止重试。\n最后错误：{err}\n"
                f"最后一次生成的 SQL：\n```sql\n{sql.strip()}\n```"
            )
            return {
                "llm_traces": all_traces,
                "sql": sql,
                "sql_attempts": attempts,
                "sql_valid": False,
                "validation_error": verr,
                "final_answer": msg,
                "terminal": "sql_error",
                "phase": "done",
            }
