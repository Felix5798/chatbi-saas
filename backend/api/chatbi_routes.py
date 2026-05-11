"""ChatBI LangGraph 路由：多轮会话（MySQL 元数据 + MongoDB 上下文）、同步与 SSE。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from api.chatbi_sse import streaming_sse_response
from graph.chatbi_graph import run_chatbi
from storage import (
    append_turn,
    build_conversation_context_block,
    build_turn_document,
    create_conversation,
    delete_conversation_context,
    delete_conversation_row,
    get_conversation,
    list_conversations,
    load_turns,
    touch_conversation,
)

router = APIRouter(prefix="/chatbi", tags=["chatbi"])
log = logging.getLogger(__name__)

# 当前版本固定用户标识（与客户端入参解耦）
CHATBI_FIXED_PUID = "1003"


class ChatBiChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    query: str = Field(..., min_length=1, description="用户自然语言问题")
    conversation_id: str | None = Field(
        None,
        description="会话 ID；省略或空字符串则开启新会话并自动生成",
    )


class ConversationSummary(BaseModel):
    conversation_id: str
    puid: str
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    ok: bool = True
    conversations: list[ConversationSummary]


def _resolve_conversation(puid: str, conversation_id: str | None) -> tuple[str, bool]:
    cid_in = (conversation_id or "").strip()
    if not cid_in:
        return create_conversation(puid), True
    row = get_conversation(cid_in, puid)
    if not row:
        raise HTTPException(status_code=404, detail="conversation_id 不存在或与 puid 不匹配")
    return cid_in, False


def _persist_turn(puid: str, cid: str, user_query: str, merged: dict[str, Any]) -> None:
    if not merged:
        return
    turn = build_turn_document(user_query=user_query, merged_state=merged)
    append_turn(conversation_id=cid, puid=puid, turn=turn)
    touch_conversation(cid, puid)


def _response_fields(state: Mapping[str, Any]) -> dict[str, Any]:
    return {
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


@router.get("/conversations", response_model=ConversationListResponse)
async def chatbi_list_conversations(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> ConversationListResponse:
    """列出当前固定用户的全部会话（按最近更新时间倒序）。"""
    puid = CHATBI_FIXED_PUID
    rows = await asyncio.to_thread(list_conversations, puid, limit=limit, offset=offset)
    return ConversationListResponse(conversations=[ConversationSummary(**r) for r in rows])


@router.get("/conversations/{conversation_id}/turns")
async def chatbi_get_conversation_turns(
    conversation_id: str,
    include_thinking: bool = Query(
        False,
        description="为 true 时返回每轮 thinking_trace（与流式「思考过程」文案一致；体积小于 llm_traces）",
    ),
    include_llm_traces: bool = Query(
        False,
        description="为 true 时返回每轮 llm_traces（完整 prompt，体积较大，调试用途）",
    ),
) -> dict[str, Any]:
    """返回指定会话在 MongoDB 中的全部轮次（含 user_query、final_answer、state 等）。"""
    puid = CHATBI_FIXED_PUID
    cid = conversation_id.strip()
    row = await asyncio.to_thread(get_conversation, cid, puid)
    if not row:
        raise HTTPException(status_code=404, detail="conversation_id 不存在或与 puid 不匹配")
    turns = await asyncio.to_thread(load_turns, cid)
    indexed: list[dict[str, Any]] = []
    for i, t in enumerate(turns, start=1):
        item = dict(t) if isinstance(t, dict) else {"value": t}
        item["turn_index"] = i
        if not include_thinking:
            item.pop("thinking_trace", None)
        if not include_llm_traces:
            item.pop("llm_traces", None)
        indexed.append(item)
    return {
        "ok": True,
        "conversation_id": cid,
        "turn_count": len(indexed),
        "turns": indexed,
    }


@router.delete("/conversations/{conversation_id}")
async def chatbi_delete_conversation(conversation_id: str) -> dict[str, Any]:
    """删除会话：移除 MySQL 元数据行并删除 MongoDB 上下文文档。"""
    puid = CHATBI_FIXED_PUID
    cid = conversation_id.strip()
    row = await asyncio.to_thread(get_conversation, cid, puid)
    if not row:
        raise HTTPException(status_code=404, detail="conversation_id 不存在或与 puid 不匹配")
    deleted_mysql = await asyncio.to_thread(delete_conversation_row, cid, puid)
    deleted_mongo = await asyncio.to_thread(delete_conversation_context, cid)
    log.info(
        "chatbi_conversation_deleted cid=%s mysql_row=%s mongo_docs=%s",
        cid,
        deleted_mysql,
        deleted_mongo,
    )
    return {
        "ok": True,
        "conversation_id": cid,
        "deleted_mysql": deleted_mysql,
        "deleted_mongo_docs": deleted_mongo,
    }


@router.post("/run")
async def chatbi_run(body: ChatBiChatRequest) -> dict[str, Any]:
    puid = CHATBI_FIXED_PUID
    cid, is_new = _resolve_conversation(puid, body.conversation_id)
    ctx = build_conversation_context_block(cid)
    state = await asyncio.to_thread(
        run_chatbi, body.query, conversation_context=ctx, puid=puid
    )
    await asyncio.to_thread(_persist_turn, puid, cid, body.query, dict(state))
    log.info(
        "chatbi_run_done cid=%s terminal=%s phase=%s",
        cid,
        state.get("terminal"),
        state.get("phase"),
    )
    out = {
        "ok": True,
        "puid": puid,
        "conversation_id": cid,
        "new_conversation": is_new,
        **_response_fields(state),
    }
    return out


@router.post("/stream")
async def chatbi_stream_post(body: ChatBiChatRequest) -> StreamingResponse:
    """SSE（POST）：`data:` 每行为 JSON；首包含 conversation_id。"""
    puid = CHATBI_FIXED_PUID
    cid, is_new = _resolve_conversation(puid, body.conversation_id)
    ctx = build_conversation_context_block(cid)
    return streaming_sse_response(
        puid=puid,
        conversation_id=cid,
        new_conversation=is_new,
        query=body.query,
        context_block=ctx,
        persist_turn=_persist_turn,
    )
