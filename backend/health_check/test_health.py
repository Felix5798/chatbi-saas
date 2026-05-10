"""测试 GET /health 返回 200 且 body 含 status、ts。

在 `backend` 目录下执行（需能加载 `main:app`；lifespan 会连 MySQL 建表）：

  python -m unittest health_check.test_health -v

或直接运行本文件（同上）：

  python health_check/test_health.py

对已启动的 uvicorn 做真实 HTTP 探测见 `live_check.py`。
"""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from main import app


class TestHealthInProcess(unittest.TestCase):
    """通过 ASGI TestClient 调用应用内路由（不单独起端口）。"""

    def test_health_status_ok_and_has_ts(self) -> None:
        with TestClient(app) as client:
            resp = client.get("/health")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body.get("status"), "ok")
        self.assertIn("ts", body)
        self.assertIsInstance(body["ts"], str)
        self.assertGreater(len(body["ts"]), 10)


if __name__ == "__main__":
    unittest.main()
