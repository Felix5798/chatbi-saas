"""项目环境加载：从仓库根目录读取 `.env`（与 `backend/` 同级：`chatbi/.env`）。"""

from __future__ import annotations

from pathlib import Path

# backend/env → 仓库根目录（与 `.env` 同级：chatbi/.env）
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(_PROJECT_ROOT / ".env", override=False)
