"""LangGraph 图构建。"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph

from app.config import Settings, get_settings
from app.state import TripState
from .mcp_client import amap_toolkit
from .nodes import build_node_map
from .tools import AmapToolkit


def build_llm(settings: Settings) -> ChatOpenAI:
    base_url, api_key, model = settings.require_llm()
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0.2,
        timeout=60,
        max_retries=2,
    )


def _after_select(state: TripState) -> str:
    return "find_restaurants" if state.get("draft") else "validate_output"


def _after_validate(state: TripState) -> str:
    if state.get("valid"):
        return END
    if state.get("fatal") or int(state.get("retries", 0)) >= 2:
        return "handle_error"
    return "select_attractions"


def build_graph(
    toolkit: AmapToolkit | None = None,
    llm: Any | None = None,
    settings: Settings | None = None,
):
    """构建并编译状态图。测试时注入 toolkit / llm 即可离线运行。"""
    settings = settings or get_settings()
    if toolkit is None:
        raise ValueError(
            "build_graph 需要 toolkit；请在 graph_with_session 上下文中调用，"
            "或自行传入 AmapToolkit。"
        )
    if llm is None:
        llm = build_llm(settings)

    nodes = build_node_map(toolkit, llm)
    builder = StateGraph(TripState)
    for name, node in nodes.items():
        builder.add_node(name, node)

    builder.add_edge(START, "parse_input")
    builder.add_edge("parse_input", "fetch_weather")
    builder.add_edge("fetch_weather", "search_pois")
    builder.add_edge("search_pois", "prune_candidates")
    builder.add_edge("prune_candidates", "select_attractions")
    builder.add_conditional_edges(
        "select_attractions",
        _after_select,
        {"find_restaurants": "find_restaurants", "validate_output": "validate_output"},
    )
    builder.add_edge("find_restaurants", "compute_routes")
    builder.add_edge("compute_routes", "render_markdown")
    builder.add_edge("render_markdown", "validate_output")
    builder.add_conditional_edges(
        "validate_output",
        _after_validate,
        {
            "select_attractions": "select_attractions",
            "handle_error": "handle_error",
            END: END,
        },
    )
    builder.add_edge("handle_error", END)
    return builder.compile()


@asynccontextmanager
async def graph_with_session(
    settings: Settings | None = None,
) -> AsyncIterator[Any]:
    """在一次运行的事件循环内持有 MCP 会话，产出已编译的图。"""
    settings = settings or get_settings()
    async with amap_toolkit(settings) as toolkit:
        yield build_graph(toolkit=toolkit, llm=build_llm(settings), settings=settings)
