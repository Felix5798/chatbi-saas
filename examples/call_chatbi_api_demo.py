"""
调用 ChatBI HTTP API 的示例（需先启动服务）。

在项目根目录执行：
  uvicorn main:app --host 127.0.0.1 --port 8000

再运行：
  python examples/call_chatbi_api_demo.py
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from typing import Any


BASE = "http://127.0.0.1:8000"


def post_json(path: str, body: dict[str, Any]) -> dict[str, Any]:
    url = BASE.rstrip("/") + path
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
            f"无法连接 {url}，请先启动：uvicorn main:app --host 127.0.0.1 --port 8000"
        ) from e
    return json.loads(raw)


def main() -> int:
    health = json.loads(
        urllib.request.urlopen(BASE + "/health", timeout=10).read().decode("utf-8")
    )
    print("GET /health ->", json.dumps(health, ensure_ascii=False))

    query = (
        sys.argv[1]
        if len(sys.argv) > 1
        else "asin为B003GHI001和asin为B003GHI002的物流费用谁多"
    )
    out = post_json("/chatbi/run", {"query": query})
    print("POST /chatbi/run ->")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    fa = (out.get("final_answer") or "").strip()
    if fa:
        print("\n--- final_answer ---\n", fa, sep="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
