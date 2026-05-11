"""ChatBI `POST /chatbi/stream`：SSE 帧编码与 StreamingResponse 组装。"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from typing import Any

from fastapi.responses import StreamingResponse

from graph.chatbi_stream import stream_chatbi_steps

log = logging.getLogger(__name__)

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "close",
    "X-Accel-Buffering": "no",
}

_NEXT_DONE = object()


def _next_chunk_or_done(it: Iterator[Mapping[str, Any]]) -> Mapping[str, Any] | object:
    try:
        return next(it)
    except StopIteration:
        return _NEXT_DONE


def _sse_frame(data: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")


def _thinking_line_from_sse_event(ev: Mapping[str, Any]) -> str | None:
    """与前端 `formatDetail` 对齐，便于历史会话还原「思考过程」。"""
    kind = ev.get("event")
    if kind == "step":
        n = ev.get("step")
        ns = str(n) if n is not None else "?"
        body = str(ev.get("content") or "").strip()
        if not body:
            return None
        return f"[步骤 {ns}]\n{body}"
    if kind == "progress":
        m = str(ev.get("message") or "").strip()
        return f"· {m}" if m else None
    if kind == "terminal":
        return f"[结束] {ev.get('terminal', '')}"
    if kind == "error":
        return f"[错误] {ev.get('message', '')}"
    return None


async def sse_bytes_iter(
    *,
    puid: str,
    conversation_id: str,
    new_conversation: bool,
    query: str,
    context_block: str,
    persist_turn: Callable[[str, str, str, dict[str, Any]], None],
) -> AsyncIterator[bytes]:
    log.info(
        "chatbi_sse_start puid=%s cid=%s new=%s query_len=%s",
        puid,
        conversation_id,
        new_conversation,
        len(query),
    )
    yield _sse_frame(
        {
            "event": "start",
            "puid": puid,
            "conversation_id": conversation_id,
            "new_conversation": new_conversation,
            "query": query,
        }
    )
    merged_acc: dict[str, Any] = {}
    thinking_lines: list[str] = []
    iterator = iter(
        stream_chatbi_steps(
            query,
            conversation_context=context_block,
            puid=puid,
            merged_accumulator=merged_acc,
        )
    )
    try:
        while True:
            chunk = await asyncio.to_thread(_next_chunk_or_done, iterator)
            if chunk is _NEXT_DONE:
                break
            payload = dict(chunk)
            line = _thinking_line_from_sse_event(payload)
            if line:
                thinking_lines.append(line)
            yield _sse_frame(payload)
        yield _sse_frame({"event": "end"})
    except Exception as e:  # noqa: BLE001
        log.exception("chatbi_sse_failed")
        err_ev = {"event": "error", "message": str(e)}
        el = _thinking_line_from_sse_event(err_ev)
        if el:
            thinking_lines.append(el)
        yield _sse_frame(err_ev)
        yield _sse_frame({"event": "end"})
    finally:
        to_save = dict(merged_acc)
        to_save["thinking_trace"] = thinking_lines
        await asyncio.to_thread(persist_turn, puid, conversation_id, query, to_save)
        log.info("chatbi_sse_finished")


def streaming_sse_response(
    *,
    puid: str,
    conversation_id: str,
    new_conversation: bool,
    query: str,
    context_block: str,
    persist_turn: Callable[[str, str, str, dict[str, Any]], None],
) -> StreamingResponse:
    return StreamingResponse(
        sse_bytes_iter(
            puid=puid,
            conversation_id=conversation_id,
            new_conversation=new_conversation,
            query=query,
            context_block=context_block,
            persist_turn=persist_turn,
        ),
        media_type="text/event-stream; charset=utf-8",
        headers=dict(_SSE_HEADERS),
    )
