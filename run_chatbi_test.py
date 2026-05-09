"""本地 ChatBI 测试入口。

默认**逐步打印**（每完成一个图节点就输出，不等整轮结束）：

  cd d:\\DevelopProject\\chatbi
  python run_chatbi_test.py -q "按区域统计订单金额"
  python run_chatbi_test.py "你好"

仅最终一行（旧行为）：

  python run_chatbi_test.py --final -q "按区域统计订单金额"

NDJSON 流式（每行一个 JSON，便于管道）：

  python run_chatbi_test.py --ndjson -q "按区域统计订单金额"

在项目根目录 `.env` 中配置 `DASHSCOPE_API_KEY`、`DATABASE_URL` 即可走通义与数据库链路。
"""

from __future__ import annotations

import argparse
import json
import sys


def _configure_stdout_line_buffering() -> None:
    try:
        sys.stdout.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
    except Exception:
        pass


def _emit_ndjson(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _emit_pretty(ev: dict) -> None:
    et = ev.get("event")
    if et == "start":
        print(f">>> 开始处理：{ev.get('query', '')!r}\n", flush=True)
        return
    if et == "end":
        print("\n>>> 结束\n", flush=True)
        return
    if et == "error":
        print(f"\n!!! 错误：{ev.get('message')}\n", flush=True)
        return
    if et == "progress":
        print(f"\n… {ev.get('message', '')}\n", flush=True)
        return
    if et == "terminal":
        t = ev.get("terminal")
        if t != "success":
            print(f"\n—— 结束状态：{t} ——\n", flush=True)
        return
    if et == "step":
        content = ev.get("content", "")
        print("\n" + content.strip() + "\n", flush=True)
        return
    print(json.dumps(ev, ensure_ascii=False), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="ChatBI 单轮测试（默认分步流式打印；可用 --final 只打最终答案）"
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
        help="非流式：阻塞到结束，只打印最终 final_answer 一行",
    )
    parser.add_argument(
        "--ndjson",
        action="store_true",
        help="流式时使用 NDJSON（每行一个 JSON）；默认为人可读分步打印",
    )
    args = parser.parse_args()
    query = args.query or args.query_positional or "asin为B003GHI001和asin为B003GHI002的物流费用谁多"

    if args.final:
        from graph.chatbi_graph import run_chatbi

        state = run_chatbi(query)
        reply = (state.get("final_answer") or "").strip()
        print(reply or "（未生成回复）", flush=True)
        return 0

    from graph.chatbi_stream import stream_chatbi_steps

    _configure_stdout_line_buffering()

    try:
        if args.ndjson:
            _emit_ndjson({"event": "start", "query": query})
        else:
            _emit_pretty({"event": "start", "query": query})

        for ev in stream_chatbi_steps(query):
            if args.ndjson:
                _emit_ndjson(dict(ev))
            else:
                _emit_pretty(dict(ev))

        if args.ndjson:
            _emit_ndjson({"event": "end"})
        else:
            _emit_pretty({"event": "end"})
    except Exception as e:  # noqa: BLE001
        if args.ndjson:
            _emit_ndjson({"event": "error", "message": str(e)})
        else:
            _emit_pretty({"event": "error", "message": str(e)})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
