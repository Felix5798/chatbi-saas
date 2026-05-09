"""Minimal LangGraph demo: one LLM node using Alibaba DashScope (通义)."""

from __future__ import annotations

import os
from typing import TypedDict

from langchain_community.chat_models.tongyi import ChatTongyi
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph


class DemoState(TypedDict, total=False):
    """Graph state: user question in, model answer out."""

    question: str
    answer: str


def _make_llm() -> ChatTongyi:
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "Missing DASHSCOPE_API_KEY. Set it to your Alibaba DashScope (通义) API key."
        )
    return ChatTongyi(
        model=os.environ.get("TONGYI_MODEL", "qwen-turbo"),
        dashscope_api_key=key,
        temperature=0.2,
    )


def reply_node(state: DemoState) -> dict[str, str]:
    llm = _make_llm()
    system = SystemMessage(
        content="你是一个简洁的助手，用中文回答，控制在两三句话以内。"
    )
    human = HumanMessage(content=state["question"])
    result = llm.invoke([system, human])
    content = result.content if isinstance(result.content, str) else str(result.content)
    return {"answer": content}


def build_demo_graph():
    graph = StateGraph(DemoState)
    graph.add_node("reply", reply_node)
    graph.add_edge(START, "reply")
    graph.add_edge("reply", END)
    return graph.compile()


def run_once(question: str) -> str:
    app = build_demo_graph()
    final = app.invoke({"question": question})
    return final.get("answer", "")
