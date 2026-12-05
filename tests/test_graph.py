from __future__ import annotations

import pytest

from travel_agent.graph import build_graph

from .conftest import FakeLLM, FakeToolkit


@pytest.mark.asyncio
async def test_offline_graph_generates_markdown(fake_toolkit: FakeToolkit, fake_llm: FakeLLM) -> None:
    graph = build_graph(toolkit=fake_toolkit, llm=fake_llm)
    result = await graph.ainvoke(
        {
            "city": "北京",
            "days": 3,
            "start_date": "2026-12-20",
            "errors": [],
            "retries": 0,
            "fatal": False,
            "valid": False,
            "auto_fallback": False,
        }
    )
    md = result.get("markdown", "")
    assert "北京 3 日行程（2026-12-20 出发）" in md
    assert "## Day 1" in md and "## Day 3" in md
    assert "| 时间 | 地点/活动 | 类型 | 距离/耗时 | 备注 |" in md
    assert "用于室内景点与交通方式调整" in md
    assert "雨雪天已优先室内景点、禁用骑行，步行限 1km 内" in md
    assert "已禁用骑行，步行仅限 1km 内路段，其余路段驾车" in md
    assert len(result.get("weather_days", [])) == 3
    assert any("替换为室内景点" in note for note in result.get("weather_notes", []))

    day1_ids = {item["poi_id"] for item in result["draft"]["days"][0]["attractions"]}
    assert day1_ids <= {"p7", "p8", "p9"}
    day1_routes = result.get("day_routes", {}).get(1, [])
    assert day1_routes
    assert all(route["mode"] != "bicycling" for route in day1_routes)
    assert all(
        route.get("distance_m") is not None and route.get("duration_s") is not None
        for route in day1_routes
    )
    assert result.get("valid") is True
    assert result.get("retries", 0) <= 2
    assert fake_toolkit.calls.count("maps_geo") == 1
    assert fake_toolkit.calls.count("maps_weather") == 1
    assert fake_toolkit.calls.count("maps_text_search") <= 6


@pytest.mark.asyncio
async def test_graph_degrades_when_no_candidates(fake_llm: FakeLLM) -> None:
    class EmptyToolkit(FakeToolkit):
        async def call(self, name, parser, **kwargs):
            self.calls.append(name)
            if name == "maps_geo":
                return parser(
                    {"status": "1", "infocode": "10000", "geocodes": [{"location": "116.4,39.9"}]}
                )
            if name == "maps_text_search":
                return parser({"status": "1", "infocode": "10000", "pois": []})
            return await super().call(name, parser, **kwargs)

    toolkit = EmptyToolkit()
    graph = build_graph(toolkit=toolkit, llm=fake_llm)
    result = await graph.ainvoke(
        {
            "city": "未知城市",
            "days": 2,
            "start_date": "2026-12-20",
            "errors": [],
            "retries": 0,
            "fatal": False,
            "valid": False,
            "auto_fallback": False,
        }
    )
    assert result.get("fatal") is True
    assert "未能生成行程" in result.get("markdown", "")
