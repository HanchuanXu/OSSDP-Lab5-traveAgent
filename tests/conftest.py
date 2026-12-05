"""离线测试夹具：模拟高德 MCP 实测返回结构，不依赖真实 key 与网络。"""
from __future__ import annotations

import json
import re
from typing import Any

import pytest

from travel_agent.models import DaySelection, ItineraryDraft, SelectedPOI, TimeWindow


class FakeToolkit:
    """返回预置高德格式数据，并记录调用次数。"""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.pois = [
            {
                "id": f"p{i}",
                "name": f"景点{i}" if i <= 6 else f"博物馆{i}",
                "address": f"地点{i}地址",
                "typecode": "110000",
            }
            for i in range(1, 13)
        ]

    async def call(self, name: str, parser: Any, **kwargs: Any) -> Any:
        self.calls.append(name)
        if name == "maps_geo":
            payload = {
                "results": [{"location": "116.40,39.90", "city": "北京市"}],
            }
        elif name == "maps_weather":
            payload = {
                "city": "北京市",
                "forecasts": [
                    {
                        "date": "2026-12-20",
                        "dayweather": "小雨",
                        "nightweather": "小雨",
                        "daytemp": "9",
                        "nighttemp": "0",
                        "daywind": "北",
                        "nightpower": "1-3",
                    },
                    {
                        "date": "2026-12-21",
                        "dayweather": "晴",
                        "nightweather": "多云",
                        "daytemp": "10",
                        "nighttemp": "1",
                        "daywind": "南",
                        "nightpower": "1-3",
                    },
                    {
                        "date": "2026-12-22",
                        "dayweather": "中雪",
                        "nightweather": "小雪",
                        "daytemp": "2",
                        "nighttemp": "-4",
                        "daywind": "北",
                        "nightpower": "3-5",
                    },
                ],
            }
        elif name in {"maps_text_search", "maps_around_search"}:
            payload = {"pois": self.pois}
        elif name == "maps_search_detail":
            pid = str(kwargs.get("id", "p1"))
            index = int(pid[1:]) if pid.startswith("p") and pid[1:].isdigit() else 1
            payload = {
                "id": pid,
                "name": f"景点{index}" if index <= 6 else f"博物馆{index}",
                "address": f"地点{index}地址",
                "location": f"{116.39 + index * 0.002},{39.90 + index * 0.001}",
                "type": "风景名胜" if index <= 6 else "博物馆",
                "rating": "4.7",
                "cost": "80",
            }
        elif name == "maps_distance":
            origins = str(kwargs.get("origins", "")).split("|")
            payload = {
                "results": [
                    {
                        "distance": str(1000 + i * 300),
                        "duration": str(300 + i * 60),
                    }
                    for i in range(len(origins))
                ]
            }
        elif name.startswith("maps_direction_"):
            path = {"distance": "1200", "duration": "900"}
            # 实测：步行返回 route 包装，骑行/驾车返回扁平结构。
            if name == "maps_direction_walking":
                payload = {
                    "route": {
                        "origin": kwargs.get("origin"),
                        "destination": kwargs.get("destination"),
                        "paths": [path],
                    }
                }
            else:
                payload = {
                    "origin": kwargs.get("origin"),
                    "destination": kwargs.get("destination"),
                    "paths": [path],
                }
        else:
            raise AssertionError(f"未预期的工具调用：{name}")
        return parser(payload)


class _FakeStructured:
    def __init__(self, schema: type):
        self.schema = schema

    async def ainvoke(self, messages: list[Any]) -> Any:
        text = "\n".join(str(getattr(m, "content", "")) for m in messages)
        day_count = int(re.search(r"出行天数：(\d+)", text).group(1))
        start = re.search(r"出发日期：(\d{4}-\d{2}-\d{2})", text).group(1)
        ids = re.findall(r'"id": "(p\d+)"', text)
        windows = [
            TimeWindow(start="09:00", end="10:30"),
            TimeWindow(start="11:00", end="12:30"),
            TimeWindow(start="14:00", end="15:30"),
            TimeWindow(start="16:00", end="17:30"),
        ]
        days = []
        for i in range(day_count):
            picks = ids[i * 3 : i * 3 + 2] or ["p1", "p2"]
            days.append(
                DaySelection(
                    day=i + 1,
                    date=start,
                    theme=f"主题{i + 1}",
                    attractions=[
                        SelectedPOI(poi_id=p, window=windows[j], remark="测试备注")
                        for j, p in enumerate(picks)
                    ],
                )
            )
        return self.schema(days=days)


class FakeLLM:
    """模拟 with_structured_output，返回合法 ItineraryDraft。"""

    def with_structured_output(self, schema: type) -> _FakeStructured:
        return _FakeStructured(schema)


@pytest.fixture
def fake_toolkit() -> FakeToolkit:
    return FakeToolkit()


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()
