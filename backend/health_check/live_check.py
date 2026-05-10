"""对已启动的服务发真实 HTTP GET /health（默认 http://127.0.0.1:8000）。

在 `backend` 目录、且 uvicorn 已监听 8000 时：

  python health_check/live_check.py
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request


def main() -> int:
    base = "http://127.0.0.1:8000"
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=5) as r:
            raw = r.read().decode("utf-8")
    except OSError as e:
        print(f"live health check failed: {e}", file=sys.stderr)
        return 1
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        print(f"invalid JSON: {raw!r}", file=sys.stderr)
        return 1
    if data.get("status") != "ok" or "ts" not in data:
        print(f"unexpected body: {data}", file=sys.stderr)
        return 1
    print("GET /health ->", json.dumps(data, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
