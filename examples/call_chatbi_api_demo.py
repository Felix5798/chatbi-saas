"""
通过 FastAPI 调用 ChatBI（默认：**流式** POST /chatbi/stream，逐条解析 SSE）。

先启动服务（项目根目录）：
  uvicorn main:app --host 127.0.0.1 --port 8000

再运行：
  python examples/call_chatbi_api_demo.py
  python examples/call_chatbi_api_demo.py "你的问题"
  python examples/call_chatbi_api_demo.py --sync "你的问题"   # 一次性 JSON：POST /chatbi/run

可选环境变量：CHATBI_API_BASE（默认 http://127.0.0.1:8000）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Iterator


def _base() -> str:
    return os.environ.get("CHATBI_API_BASE", "http://127.0.0.1:8000").rstrip("/")


def post_json(path: str, body: dict[str, Any]) -> dict[str, Any]:
    url = _base() + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code}: {err_body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"无法连接 {url} ，请先启动：uvicorn main:app --host 127.0.0.1 --port 8000"
        ) from e
    return json.loads(raw)


def iter_sse_post(path: str, body: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """按行读取响应体，解析 `data: {...}`（不缓冲整包）。"""
    url = _base() + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "text/event-stream",
        },
    )
    try:
        resp = urllib.request.urlopen(req, timeout=600)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code}: {err_body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"无法连接 {url} ，请先启动：uvicorn main:app --host 127.0.0.1 --port 8000"
        ) from e

    try:
        with resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                payload = line[5:].lstrip()
                if not payload:
                    continue
                yield json.loads(payload)
    finally:
        pass


def run_stream_demo(query: str) -> int:
    print("[stream] POST /chatbi/stream (SSE line-by-line)\n", flush=True)
    final_answer = ""
    try:
        for ev in iter_sse_post("/chatbi/stream", {"query": query}):
            print(json.dumps(ev, ensure_ascii=False), flush=True)
            if ev.get("event") == "step" and isinstance(ev.get("content"), str):
                final_answer = ev.get("content") or final_answer
            if ev.get("event") == "error":
                return 1
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


def run_sync_demo(query: str) -> int:
    print("[sync] POST /chatbi/run\n", flush=True)
    try:
        out = post_json("/chatbi/run", {"query": query})
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2), flush=True)
    fa = (out.get("final_answer") or "").strip()
    if fa:
        print("\n--- final_answer ---\n", fa, sep="", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="ChatBI HTTP 示例：默认流式 SSE")
    parser.add_argument(
        "query",
        nargs="?",
        default="asin为B003GHI001和asin为B003GHI002的物流费用谁多",
        help="自然语言问题",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="改为调用 POST /chatbi/run（非流式，一次性 JSON）",
    )
    args = parser.parse_args()
    query = args.query

    base = _base()
    try:
        health_raw = urllib.request.urlopen(f"{base}/health", timeout=10).read().decode("utf-8")
        health = json.loads(health_raw)
        print("GET /health ->", json.dumps(health, ensure_ascii=False), "\n", flush=True)
    except OSError as e:
        print(f"health check failed: {e}", file=sys.stderr)
        return 1

    if args.sync:
        return run_sync_demo(query)
    return run_stream_demo(query)


if __name__ == "__main__":
    raise SystemExit(main())
