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
            yield _sse_frame(dict(chunk))
        yield _sse_frame({"event": "end"})
    except Exception as e:  # noqa: BLE001
        log.exception("chatbi_sse_failed")
        yield _sse_frame({"event": "error", "message": str(e)})
        yield _sse_frame({"event": "end"})
    finally:
        await asyncio.to_thread(persist_turn, puid, conversation_id, query, merged_acc)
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
