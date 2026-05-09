"""ChatBI LangGraph 路由：同步结果与 SSE 流式输出。"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, AsyncIterator

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from graph.chatbi_graph import run_chatbi
from graph.chatbi_stream import stream_chatbi_steps

router = APIRouter(prefix="/chatbi", tags=["chatbi"])
log = logging.getLogger(__name__)

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class ChatBiRequest(BaseModel):
    query: str = Field(..., min_length=1, description="用户自然语言问题")


async def _sse_bytes_iter(query: str) -> AsyncIterator[bytes]:
    log.info("chatbi_sse_start query_len=%s", len(query))
    yield _sse({"event": "start", "query": query})
    iterator = iter(stream_chatbi_steps(query))
    try:
        while True:
            try:
                chunk = await asyncio.to_thread(next, iterator)
            except StopIteration:
                break
            yield _sse(dict(chunk))
        yield _sse({"event": "end"})
    except Exception as e:  # noqa: BLE001
        log.exception("chatbi_sse_failed")
        yield _sse({"event": "error", "message": str(e)})
    finally:
        log.info("chatbi_sse_finished")


def _streaming_sse_response(query: str) -> StreamingResponse:
    return StreamingResponse(
        _sse_bytes_iter(query),
        media_type="text/event-stream; charset=utf-8",
        headers=dict(_SSE_HEADERS),
    )


@router.post("/run")
async def chatbi_run(body: ChatBiRequest) -> dict[str, Any]:
    state = await asyncio.to_thread(run_chatbi, body.query)
    log.info(
        "chatbi_run_done terminal=%s phase=%s",
        state.get("terminal"),
        state.get("phase"),
    )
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
async def chatbi_stream_post(body: ChatBiRequest) -> StreamingResponse:
    """SSE（POST）：`data:` 每行为 JSON，含 event / step / content 等。服务端同步打 INFO 日志。"""
    return _streaming_sse_response(body.query)


@router.get("/stream")
async def chatbi_stream_get(
    query: str = Query(..., min_length=1, description="用户自然语言问题"),
) -> StreamingResponse:
    """SSE（GET）：便于浏览器 `EventSource`；语义与 POST `/chatbi/stream` 相同。"""
    return _streaming_sse_response(query)


def _sse(data: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
