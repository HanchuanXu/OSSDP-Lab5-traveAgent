"""高德 MCP 客户端：在一次运行的事件循环内复用同一个会话。

langchain-mcp-adapters 的 ``get_tools()`` 会给**每次工具调用**新建 MCP 会话；
在网络较慢或高德端限流时，建连 + initialize 握手很容易把 15 秒的调用超时吃掉。
这里改为显式持有 ``client.session()``，把 session 传给 ``load_mcp_tools``，
让同一批工具调用复用一条连接。
"""
from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

from app.config import Settings, get_settings
from .tools import AmapToolkit

logger = logging.getLogger(__name__)

# 高德端点未显式声明 transport，保留 fallback。
_TRANSPORT_CANDIDATES: tuple[str, ...] = ("streamable_http", "sse")
_SESSION_TIMEOUT = 30.0


async def _open_session(transport: str, url: str) -> tuple[Any, list[Any]]:
    """建立会话并加载工具；必须在调用方同一 task 内 enter/exit。"""
    client = MultiServerMCPClient({"amap": {"url": url, "transport": transport}})
    session_cm = client.session("amap")
    async with asyncio.timeout(_SESSION_TIMEOUT):
        session = await session_cm.__aenter__()
        try:
            tools = await load_mcp_tools(session, server_name="amap")
        except BaseException:
            await session_cm.__aexit__(*sys.exc_info())
            raise
    return session_cm, list(tools)


@asynccontextmanager
async def amap_toolkit(settings: Settings | None = None) -> AsyncIterator[AmapToolkit]:
    """产出绑定长连接的 AmapToolkit；退出上下文时关闭会话。"""
    settings = settings or get_settings()
    url = settings.mcp_url
    errors: list[str] = []
    for transport in _TRANSPORT_CANDIDATES:
        session_cm: Any = None
        try:
            session_cm, tools = await _open_session(transport, url)
        except Exception as exc:  # noqa: BLE001 - 尝试下一种 transport
            errors.append(f"transport={transport}: {type(exc).__name__}: {exc}")
            continue
        if not tools:
            await session_cm.__aexit__(None, None, None)
            errors.append(f"transport={transport}: 未返回工具")
            continue
        logger.info("高德 MCP 会话已建立，transport=%s，工具数=%d", transport, len(tools))
        try:
            yield AmapToolkit(
                {tool.name: tool for tool in tools},
                timeout=settings.mcp_timeout,
                min_interval=settings.mcp_min_interval,
            )
            return
        finally:
            await session_cm.__aexit__(None, None, None)
    raise ConnectionError("无法连接高德 MCP：" + " | ".join(errors))
