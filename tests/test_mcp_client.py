from __future__ import annotations

import pytest

from app.config import Settings
from travel_agent import mcp_client


class FakeTool:
    name = "maps_text_search"

    async def ainvoke(self, kwargs):
        return kwargs


class FakeSessionCM:
    def __init__(self) -> None:
        self.entered = 0
        self.exited = 0

    async def __aenter__(self):
        self.entered += 1
        return object()

    async def __aexit__(self, *exc):
        self.exited += 1
        return False


class FakeClient:
    created: list["FakeClient"] = []

    def __init__(self, connections) -> None:
        self.connections = connections
        self.cm = FakeSessionCM()
        self.created.append(self)

    def session(self, name, **kwargs):
        assert name == "amap"
        return self.cm


@pytest.mark.asyncio
async def test_amap_toolkit_reuses_one_session(monkeypatch) -> None:
    FakeClient.created.clear()
    monkeypatch.setattr(mcp_client, "MultiServerMCPClient", FakeClient)

    async def fake_load(session, **kwargs):
        return [FakeTool()]

    monkeypatch.setattr(mcp_client, "load_mcp_tools", fake_load)

    settings = Settings(amap_api_key="dummy", mcp_timeout=2)
    async with mcp_client.amap_toolkit(settings) as toolkit:
        assert "maps_text_search" in toolkit.raw_tools
        # 两次工具调用只复用同一个会话，不再每次调用都建连。
        await toolkit.call("maps_text_search", lambda payload: payload, keywords="景点")
        await toolkit.call("maps_text_search", lambda payload: payload, keywords="博物馆")

    assert len(FakeClient.created) == 1
    cm = FakeClient.created[0].cm
    assert cm.entered == 1
    assert cm.exited == 1
