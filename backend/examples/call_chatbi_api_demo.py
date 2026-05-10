"""
通过 FastAPI 调用 ChatBI（默认：**流式** POST /chatbi/stream，逐条解析 SSE）。

请求体为 `query`（可选 `conversation_id`）；服务端 puid 固定为 `1003`。省略 `conversation_id` 则新建会话。

先启动服务（在 backend 目录）：
  cd d:\\DevelopProject\\chatbi\\backend
  uvicorn main:app --host 127.0.0.1 --port 8000

再运行：
  python backend/examples/call_chatbi_api_demo.py
  python examples/call_chatbi_api_demo.py

环境变量：
  CHATBI_CONVERSATION_ID（可选，续聊时设置为首轮返回的 conversation_id）

API 根地址写死为 http://127.0.0.1:8000（与 uvicorn 示例一致）。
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
    return "http://127.0.0.1:8000"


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
            f"无法连接 {url} ，请先启动：cd backend && uvicorn main:app --host 127.0.0.1 --port 8000"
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
            f"无法连接 {url} ，请先启动：cd backend && uvicorn main:app --host 127.0.0.1 --port 8000"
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


def run_stream_demo(query: str, conversation_id: str | None) -> int:
    print("[stream] POST /chatbi/stream (SSE line-by-line)\n", flush=True)
    body: dict[str, Any] = {"query": query}
    if conversation_id:
        body["conversation_id"] = conversation_id
    try:
        for ev in iter_sse_post("/chatbi/stream", body):
            print(json.dumps(ev, ensure_ascii=False), flush=True)
            if ev.get("event") == "error":
                return 1
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


def run_sync_demo(query: str, conversation_id: str | None) -> int:
    print("[sync] POST /chatbi/run\n", flush=True)
    body: dict[str, Any] = {"query": query}
    if conversation_id:
        body["conversation_id"] = conversation_id
    try:
        out = post_json("/chatbi/run", body)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2), flush=True)
    fa = (out.get("final_answer") or "").strip()
    if fa:
        print("\n--- final_answer ---\n", fa, sep="", flush=True)
    cid = (out.get("conversation_id") or "").strip()
    if cid:
        print("\n--- conversation_id（续聊可 export CHATBI_CONVERSATION_ID）---\n", cid, sep="", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="ChatBI HTTP 示例：多轮会话（puid 服务端固定）")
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
    parser.add_argument(
        "--cid",
        "--conversation-id",
        dest="conversation_id",
        default=os.environ.get("CHATBI_CONVERSATION_ID") or None,
        help="已有会话 ID（环境变量 CHATBI_CONVERSATION_ID）",
    )
    args = parser.parse_args()
    query = args.query
    cid = (args.conversation_id or "").strip() or None

    base = _base()
    try:
        health_raw = urllib.request.urlopen(f"{base}/health", timeout=10).read().decode("utf-8")
        health = json.loads(health_raw)
        print("GET /health ->", json.dumps(health, ensure_ascii=False), "\n", flush=True)
    except OSError as e:
        print(f"health check failed: {e}", file=sys.stderr)
        return 1

    if args.sync:
        return run_sync_demo(query, cid)
    return run_stream_demo(query, cid)


if __name__ == "__main__":
    raise SystemExit(main())
