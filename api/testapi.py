from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI

from api.chatbi_routes import router as chatbi_router

app = FastAPI(title="chatbi demo", version="0.1.0")
app.include_router(chatbi_router)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "ts": datetime.now(timezone.utc).isoformat()}


@app.post("/echo")
async def echo(payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "payload": payload}

