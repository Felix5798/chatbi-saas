"""兼容 `uvicorn api.testapi:app`；与 `main:app` 相同。"""

from __future__ import annotations

from main import app

__all__ = ["app"]
