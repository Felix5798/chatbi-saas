"""ChatBI 日志：统一级别与格式（避免 uvicorn root 过滤导致 INFO 不可见）。"""

from __future__ import annotations

import logging
import os

_DEFAULT_FMT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def configure_chatbi_logging() -> None:
    """为各业务包挂载 StreamHandler（stderr），默认 INFO。"""
    level_name = os.environ.get("CHATBI_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    fmt = logging.Formatter(_DEFAULT_FMT)

    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=level, format=_DEFAULT_FMT)
    else:
        root.setLevel(min(root.level, level))

    for name in (
        "graph",
        "api",
        "llm",
        "storage",
        "metadata",
        "logconfig",
        "parse_utils",
        "__main__",
    ):
        lg = logging.getLogger(name)
        lg.setLevel(level)
        if not lg.handlers:
            h = logging.StreamHandler()
            h.setLevel(level)
            h.setFormatter(fmt)
            lg.addHandler(h)
        lg.propagate = False
