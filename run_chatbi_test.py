"""本地 ChatBI 测试入口。

默认**分阶段输出日志**（每完成一个图节点就打 INFO，不等整轮结束）：

  cd d:\\DevelopProject\\chatbi
  python run_chatbi_test.py -q "按区域统计订单金额"
  python run_chatbi_test.py "你好"

仅最终一行（旧行为）：

  python run_chatbi_test.py --final -q "按区域统计订单金额"

NDJSON 选项已废弃（阶段信息均在 INFO 日志的 payload 中）。
在项目根目录 `.env` 中配置 `DASHSCOPE_API_KEY`、`DATABASE_URL` 即可走通义与数据库链路。
"""

from __future__ import annotations

import argparse
import logging

from graph.logging_setup import configure_chatbi_logging

log = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="ChatBI 单轮测试（分阶段日志见 graph.chatbi_stream INFO；可用 --final 只记录最终答案）"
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
        "--final",
        action="store_true",
        help="非流式：阻塞到结束，只记录最终 final_answer 一行日志",
    )
    parser.add_argument(
        "--ndjson",
        action="store_true",
        help="已废弃：阶段日志统一为 INFO（含 JSON payload），与默认相同",
    )
    args = parser.parse_args()
    query = args.query or args.query_positional or "asin为B003GHI001和asin为B003GHI002的物流费用谁多"

    configure_chatbi_logging()

    if args.final:
        from graph.chatbi_graph import run_chatbi

        state = run_chatbi(query)
        reply = (state.get("final_answer") or "").strip()
        log.info("%s", reply or "（未生成回复）")
        return 0

    from graph.chatbi_stream import stream_chatbi_steps

    log.info("chatbi_cli_start query=%r", query)
    try:
        for _ev in stream_chatbi_steps(query):
            pass
        log.info("chatbi_cli_done")
    except Exception:  # noqa: BLE001
        log.exception("chatbi_cli_failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
