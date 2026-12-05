from __future__ import annotations

from travel_agent.models import POI
from travel_agent.weather_rules import is_bad_weather, is_indoor_poi, weather_for_date


def test_is_bad_weather() -> None:
    assert is_bad_weather({"weather": "小雨"})
    assert is_bad_weather({"weather": "中雪"})
    assert not is_bad_weather({"weather": "晴"})
    assert not is_bad_weather(None)


def test_is_indoor_poi() -> None:
    indoor = POI(
        id="p1",
        name="故宫博物院",
        location=(116.4, 39.9),
        category="风景名胜;博物馆",
    )
    outdoor = POI(
        id="p2",
        name="天安门广场",
        location=(116.4, 39.9),
        category="风景名胜;公园广场",
    )
    assert is_indoor_poi(indoor)
    assert not is_indoor_poi(outdoor)


def test_weather_for_date() -> None:
    days = [{"date": "2026-12-20", "weather": "小雨"}, {"date": "2026-12-21", "weather": "晴"}]
    assert weather_for_date(days, "2026-12-20")["weather"] == "小雨"
    assert weather_for_date(days, "2026-12-25") is None
