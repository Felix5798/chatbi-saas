"""ChatBI FastAPI 入口：主流程路由与存活检查。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.chatbi_routes import router as chatbi_router
from graph.logging_setup import configure_chatbi_logging


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_chatbi_logging()
    yield


app = FastAPI(
    title="ChatBI API",
    description=(
        "ChatBI 主流程：意图识别、选表、生成 SQL、校验执行与自然语言总结。"
        " 阶段日志使用 logging INFO；实时推送请用 POST /chatbi/stream（SSE）。"
    ),
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(chatbi_router)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "ts": datetime.now(timezone.utc).isoformat()}
