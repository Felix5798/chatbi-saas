"""ChatBI FastAPI 入口：主流程路由与存活检查。"""

from __future__ import annotations

import asyncio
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
    from storage.mysql_conversations import ensure_conversations_table

    await asyncio.to_thread(ensure_conversations_table)
    yield


app = FastAPI(
    title="ChatBI API",
    description=(
        "ChatBI 多轮会话：puid 服务端固定为 1003；请求只需 query，可选 conversation_id。"
        "会话元数据在 MySQL（chatbi_conversations），每轮完整上下文与 LLM prompt/回复在 MongoDB。"
        "GET /chatbi/conversations 列出历史会话；GET /chatbi/conversations/{id}/turns 拉取全部轮次；DELETE 删除会话。"
        "POST /chatbi/stream 为 SSE；阶段日志为 logging INFO。"
    ),
    version="0.2.0",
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
