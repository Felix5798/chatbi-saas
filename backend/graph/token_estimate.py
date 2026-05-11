"""方案 C：用字符/字节启发式估算 token，供历史裁剪与 prompt 护栏（非精确 tokenizer）。"""

from __future__ import annotations

import math
import os


def estimate_tokens_scheme_c(text: str) -> int:
    """
    保守上界：偏中文混合场景，避免低估导致顶穿模型上限。
    """
    if not text:
        return 0
    ratio = float(os.environ.get("CHATBI_TOKEN_ESTIMATE_RATIO", "1.35"))
    char_est = len(text) * ratio
    byte_est = len(text.encode("utf-8")) * 0.35
    return int(math.ceil(max(char_est, byte_est)))


def llm_messages_estimated_tokens(system_text: str, user_text: str) -> int:
    overhead = int(os.environ.get("CHATBI_LLM_PROMPT_OVERHEAD_TOKENS", "128"))
    return (
        overhead
        + estimate_tokens_scheme_c(system_text)
        + estimate_tokens_scheme_c(user_text)
    )


def prompt_over_hard_limit_message(system_text: str, user_text: str) -> str | None:
    """超过终极 harness 时返回错误文案，否则 None。"""
    limit = int(os.environ.get("CHATBI_PROMPT_MAX_ESTIMATED_TOKENS", "28000"))
    total = llm_messages_estimated_tokens(system_text, user_text)
    if total > limit:
        return (
            f"输入过长（估算约 {total} tokens，上限 {limit}），请缩短问题或开启新会话。"
        )
    return None
