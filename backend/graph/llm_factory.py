"""通义千问 Chat 模型：优先环境变量，无 Key 时返回 None（走本地桩逻辑）。"""

from __future__ import annotations

import os

from langchain_community.chat_models.tongyi import ChatTongyi
from langchain_core.language_models.chat_models import BaseChatModel


def try_make_chat_model() -> BaseChatModel | None:
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        return None
    model = os.environ.get("TONGYI_MODEL", "qwen-turbo").strip() or "qwen-turbo"
    return ChatTongyi(
        model=model,
        dashscope_api_key=key,
        temperature=float(os.environ.get("TONGYI_TEMPERATURE", "0.1")),
    )
