"""本地 ChatBI 多轮会话测试（需 MySQL + MongoDB）。

在仓库根 `.env` 配置：`DATABASE_URL`、`MONGODB_URI`（可选 `MONGODB_DB`，默认 chatbi）、
`DASHSCOPE_API_KEY` 等。

puid 与 API 一致，固定为 `1003`（见 `api.chatbi_routes.CHATBI_FIXED_PUID`）。

  cd d:\\DevelopProject\\chatbi\\backend
  python run_chatbi_test.py -q "按区域统计订单金额"
  python run_chatbi_test.py --cid <上轮打印的 conversation_id> -q "那上一问里最多的是哪个区域"

仅打印最终答案：

  python run_chatbi_test.py --final -q "..."

流式阶段日志（graph.chatbi_stream INFO）：

  python run_chatbi_test.py -q "..."
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

# 保证 `python run_chatbi_test.py` 在 backend 目录执行时可导入 graph / storage
_BACKEND_ROOT = os.path.dirname(os.path.abspath(__file__))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from api.chatbi_routes import CHATBI_FIXED_PUID
from graph.logging_setup import configure_chatbi_logging

log = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="ChatBI 多轮测试：puid 固定为 1003；省略 cid 则新建会话",
    )
    parser.add_argument(
        "query_positional",
        nargs="?",
        default=None,
        help="问题（可省略，与 -q 二选一）",
    )
    parser.add_argument(
        "-q",
        "--query",
        default=None,
        help="用户自然语言问题",
    )
    parser.add_argument(
        "--cid",
        "--conversation-id",
        dest="conversation_id",
        default=None,
        help="已有会话 ID；省略则新建",
    )
    parser.add_argument(
        "--final",
        action="store_true",
        help="非流式：阻塞到结束，只记录最终 final_answer 一行日志",
    )
    args = parser.parse_args()
    query = args.query or args.query_positional or (
        "asin为B003GHI001和asin为B003GHI002的物流费用谁多"
    )

    configure_chatbi_logging()

    from storage import (
        append_turn,
        build_conversation_context_block,
        build_turn_document,
        create_conversation,
        get_conversation,
    )
    from storage.mysql_conversations import touch_conversation

    puid = CHATBI_FIXED_PUID
    cid_in = (args.conversation_id or "").strip()
    if cid_in:
        if not get_conversation(cid_in, puid):
            log.error("conversation_id 与 puid 不匹配或不存在: %s", cid_in)
            return 1
        cid = cid_in
        is_new = False
    else:
        cid = create_conversation(puid)
        is_new = True

    ctx = build_conversation_context_block(cid)
    log.info(
        "chatbi_cli_start puid=%r conversation_id=%s new=%s query=%r ctx_len=%s",
        puid,
        cid,
        is_new,
        query,
        len(ctx or ""),
    )

    if args.final:
        from graph.chatbi_graph import run_chatbi

        state = run_chatbi(query, conversation_context=ctx)
        merged = dict(state)
        turn = build_turn_document(user_query=query, merged_state=merged)
        append_turn(conversation_id=cid, puid=puid, turn=turn)
        touch_conversation(cid, puid)
        reply = (state.get("final_answer") or "").strip()
        log.info("%s", reply or "（未生成回复）")
        log.info("conversation_id=%s （续聊请传 --cid）", cid)
        return 0

    from graph.chatbi_stream import stream_chatbi_steps

    merged_acc: dict = {}
    try:
        for _ev in stream_chatbi_steps(
            query,
            conversation_context=ctx,
            merged_accumulator=merged_acc,
        ):
            pass
        turn = build_turn_document(user_query=query, merged_state=merged_acc)
        append_turn(conversation_id=cid, puid=puid, turn=turn)
        touch_conversation(cid, puid)
        log.info("chatbi_cli_done conversation_id=%s", cid)
    except Exception:  # noqa: BLE001
        log.exception("chatbi_cli_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
