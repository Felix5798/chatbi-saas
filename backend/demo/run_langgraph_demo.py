"""Run minimal LangGraph + 通义 demo。

在 backend 目录执行（会读取仓库根目录 `.env` 中的 `DASHSCOPE_API_KEY`）:

  cd d:\\DevelopProject\\chatbi\\backend
  python -m demo.run_langgraph_demo

可选环境变量（`.env` 或 shell）:

  TONGYI_MODEL=qwen-plus
"""

from __future__ import annotations

import sys
from pathlib import Path

# 支持 `python demo/run_langgraph_demo.py`（此时 sys.path 默认只有 demo/）
_root = Path(__file__).resolve().parents[1]
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from env import load_dotenv_if_available

load_dotenv_if_available()

from demo.demo_graph import run_once


def main() -> None:
    q = "我要查我们公司销量top3的asin的销售额"
    print("Question:", q)
    print("Answer:", run_once(q))


if __name__ == "__main__":
    main()
