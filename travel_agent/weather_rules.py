"""天气对行程的影响规则：雨雪天优先室内景点、减少步行/骑行。"""
from __future__ import annotations

from typing import Any

from .models import POI, WeatherInfo

BAD_WEATHER_KEYWORDS = ("雨", "雪", "冰雹")
INDOOR_KEYWORDS = (
    "博物馆",
    "博物院",
    "美术馆",
    "艺术馆",
    "展览馆",
    "科技馆",
    "纪念馆",
    "图书馆",
    "文化馆",
    "剧院",
    "音乐厅",
    "影院",
    "商场",
    "购物中心",
    "室内",
    "水族馆",
    "档案馆",
)
OUTDOOR_KEYWORDS = (
    "公园",
    "广场",
    "山",
    "湖",
    "古镇",
    "步行街",
    "观景台",
    "海滩",
    "森林",
    "植物园",
    "动物园",
    "长城",
    "景区",
)


def is_bad_weather(weather: WeatherInfo | dict[str, Any] | None) -> bool:
    """雨雪/冰雹视为坏天气；无数据时不调整。"""
    if weather is None:
        return False
    text = weather.weather if isinstance(weather, WeatherInfo) else str(weather.get("weather", ""))
    return any(keyword in text for keyword in BAD_WEATHER_KEYWORDS)


def is_indoor_poi(poi: POI | dict[str, Any]) -> bool:
    """根据高德返回的地点类型与名称判断是否为室内景点。"""
    if isinstance(poi, POI):
        name, category = poi.name, poi.category
    else:
        name, category = str(poi.get("name", "")), str(poi.get("category", ""))
    text = f"{name} {category}"
    if any(keyword in text for keyword in INDOOR_KEYWORDS):
        return True
    if any(keyword in text for keyword in OUTDOOR_KEYWORDS):
        return False
    # 类型不明时按户外处理，避免在雨雪天误判为室内。
    return False


def weather_for_date(
    weather_days: list[dict[str, Any]] | None,
    target_date: str,
) -> dict[str, Any] | None:
    """按日期查找高德预报；没有该日预报则返回 None（不做天气调整）。"""
    for item in weather_days or []:
        if item.get("date") == target_date:
            return item
    return None
