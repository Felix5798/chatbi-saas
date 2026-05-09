"""ChatBI LangGraph 路由：同步结果与阶段流式输出。"""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from graph.chatbi_graph import run_chatbi
from graph.chatbi_stream import stream_chatbi_steps

router = APIRouter(prefix="/chatbi", tags=["chatbi"])


class ChatBiRequest(BaseModel):
    query: str = Field(..., min_length=1, description="用户自然语言问题")


@router.post("/run")
async def chatbi_run(body: ChatBiRequest) -> dict[str, Any]:
    state = run_chatbi(body.query)
    return {
        "ok": True,
        "terminal": state.get("terminal"),
        "phase": state.get("phase"),
        "need_sql": state.get("need_sql"),
        "template_id": state.get("template_id"),
        "target_table": state.get("target_table"),
        "table_pick_reason": state.get("table_pick_reason"),
        "dimensions": state.get("dimensions"),
        "metrics": state.get("metrics"),
        "analysis_summary": state.get("analysis_summary"),
        "sql": state.get("sql"),
        "sql_valid": state.get("sql_valid"),
        "validation_error": state.get("validation_error"),
        "execution_ok": state.get("execution_ok"),
        "execution_error": state.get("execution_error"),
        "query_row_count": state.get("query_row_count"),
        "sql_attempts": state.get("sql_attempts"),
        "final_answer": state.get("final_answer"),
    }


@router.post("/stream")
async def chatbi_stream(body: ChatBiRequest) -> StreamingResponse:
    async def gen() -> AsyncIterator[bytes]:
        yield _sse({"event": "start", "query": body.query})
        try:
            for chunk in stream_chatbi_steps(body.query):
                yield _sse(dict(chunk))
            yield _sse({"event": "end"})
        except Exception as e:  # noqa: BLE001 — 演示接口返回错误事件
            yield _sse({"event": "error", "message": str(e)})

    return StreamingResponse(gen(), media_type="text/event-stream")


def _sse(data: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
