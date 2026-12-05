"""高德 MCP 返回的防御式解析与归一化。

MCP 工具只声明输入 schema，输出可能是 JSON 字符串、content block 列表或结构化对象；
字段在生产环境可能出现字符串/数组两种形态，这里统一收口。
"""
from __future__ import annotations

import json
from typing import Any, Literal

from .models import POI, RouteSegment, WeatherInfo


class AmapToolError(RuntimeError):
    """高德接口返回业务错误。"""

    def __init__(self, info: str, infocode: str | None = None):
        self.info = info
        self.infocode = infocode
        super().__init__(f"高德接口错误：{info}（infocode={infocode}）")


def extract_text(result: Any) -> str:
    """从工具返回值中抽出 JSON 文本。"""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        for key in ("text", "content", "result"):
            if key in result:
                return extract_text(result[key])
        return json.dumps(result, ensure_ascii=False)
    if isinstance(result, (list, tuple)):
        parts = [extract_text(item) for item in result]
        return "\n".join(p for p in parts if p)
    if hasattr(result, "text"):
        return str(result.text)
    if hasattr(result, "content"):
        return extract_text(result.content)
    return str(result)


def parse_amap_json(result: Any) -> dict[str, Any]:
    text = extract_text(result).strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AmapToolError(f"无法解析高德返回：{text[:120]}") from exc
    if not isinstance(payload, dict):
        raise AmapToolError("高德返回不是 JSON 对象")
    status = str(payload.get("status", ""))
    infocode = str(payload.get("infocode", ""))
    if status and status != "1":
        raise AmapToolError(str(payload.get("info", "unknown error")), infocode or None)
    if infocode and infocode != "10000":
        raise AmapToolError(str(payload.get("info", "unknown error")), infocode)
    return payload


def as_float(value: Any) -> float | None:
    """字符串/数值/空数组 → float | None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, list):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text or text in {"[]", "null"}:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def parse_location(value: Any) -> tuple[float, float] | None:
    """解析 "lng,lat" / [lng, lat] / {"lng":..,"lat":..}。"""
    if isinstance(value, dict):
        lng = as_float(value.get("lng", value.get("longitude")))
        lat = as_float(value.get("lat", value.get("latitude")))
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        lng, lat = as_float(value[0]), as_float(value[1])
    elif isinstance(value, str):
        parts = value.split(",")
        if len(parts) < 2:
            return None
        lng, lat = as_float(parts[0]), as_float(parts[1])
    else:
        return None
    if lng is None or lat is None:
        return None
    return lng, lat


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def to_geocode(result: Any) -> tuple[float, float]:
    payload = parse_amap_json(result)
    # 高德 MCP 实测返回 results；部分版本返回 geocodes。
    geocodes = payload.get("geocodes") or payload.get("results") or []
    if not isinstance(geocodes, list) or not geocodes:
        raise AmapToolError("未找到城市坐标")
    location = parse_location(geocodes[0].get("location"))
    if location is None:
        raise AmapToolError("城市坐标格式异常")
    return location


def to_weather(result: Any, target_date: str | None = None) -> WeatherInfo | None:
    """兼容实况 lives 与多日预报 forecasts（高德 MCP 实测返回后者）。"""
    payload = parse_amap_json(result)
    lives = payload.get("lives") or []
    if isinstance(lives, list) and lives and isinstance(lives[0], dict):
        item = lives[0]
        return WeatherInfo(
            weather=str(item.get("weather", "")),
            temperature=str(item.get("temperature", "")),
            winddirection=str(item.get("winddirection", "")),
            windpower=str(item.get("windpower", "")),
            humidity=str(item.get("humidity", "")),
            reporttime=str(item.get("reporttime", "")),
            city=str(item.get("city", "")),
            source="实况",
        )

    forecasts = payload.get("forecasts") or []
    if not isinstance(forecasts, list) or not forecasts:
        return None
    chosen = next(
        (
            f
            for f in forecasts
            if isinstance(f, dict) and target_date and f.get("date") == target_date
        ),
        None,
    )
    fallback_note = ""
    if chosen is None:
        chosen = forecasts[0] if isinstance(forecasts[0], dict) else {}
        fallback_note = "（最近可用日期）" if target_date else ""
    if not isinstance(chosen, dict):
        return None
    return _forecast_to_weather(payload, chosen, fallback_note)


def _forecast_to_weather(
    payload: dict[str, Any],
    chosen: dict[str, Any],
    fallback_note: str = "",
) -> WeatherInfo:
    day_weather = str(chosen.get("dayweather", ""))
    night_weather = str(chosen.get("nightweather", ""))
    weather_text = day_weather if day_weather == night_weather else f"{day_weather}转{night_weather}"
    return WeatherInfo(
        weather=weather_text.strip("转"),
        temperature=f"{chosen.get('nighttemp', '')}~{chosen.get('daytemp', '')}℃",
        winddirection=str(chosen.get("daywind", "")),
        windpower=str(chosen.get("daypower", "")),
        reporttime=str(chosen.get("date", "")),
        city=str(payload.get("city", "")),
        date=str(chosen.get("date", "")),
        source=f"预报{fallback_note}",
    )


def to_weather_forecasts(result: Any) -> list[WeatherInfo]:
    """解析高德多日预报为逐日列表；实况接口则作为单条返回。"""
    payload = parse_amap_json(result)
    lives = payload.get("lives") or []
    if isinstance(lives, list) and lives and isinstance(lives[0], dict):
        item = lives[0]
        return [
            WeatherInfo(
                weather=str(item.get("weather", "")),
                temperature=str(item.get("temperature", "")),
                winddirection=str(item.get("winddirection", "")),
                windpower=str(item.get("windpower", "")),
                humidity=str(item.get("humidity", "")),
                reporttime=str(item.get("reporttime", "")),
                city=str(item.get("city", "")),
                date=str(item.get("reporttime", ""))[:10],
                source="实况",
            )
        ]
    forecasts = payload.get("forecasts") or []
    if not isinstance(forecasts, list):
        return []
    return [
        _forecast_to_weather(payload, item)
        for item in forecasts
        if isinstance(item, dict) and item.get("date")
    ]


def to_poi_summaries(result: Any) -> list[dict[str, Any]]:
    """POI 搜索/周边搜索只返回摘要；坐标与评分需用详情接口补全。"""
    payload = parse_amap_json(result)
    raw_pois = payload.get("pois") or []
    if not isinstance(raw_pois, list):
        return []
    return [
        {
            "id": str(item.get("id", "")),
            "name": str(item.get("name", "")),
            "address": str(item.get("address", "")),
            "typecode": str(item.get("typecode", "")),
        }
        for item in raw_pois
        if isinstance(item, dict) and item.get("id")
    ]


def to_poi_detail(result: Any) -> POI | None:
    """maps_search_detail 返回扁平 POI 对象（无 pois 包装）。"""
    payload = parse_amap_json(result)
    item = payload.get("pois")
    if isinstance(item, list) and item:
        item = item[0]
    if not isinstance(item, dict):
        item = payload
    location = parse_location(item.get("location"))
    if location is None:
        return None
    biz = _as_dict(item.get("biz_ext"))
    return POI(
        id=str(item.get("id", "")),
        name=str(item.get("name", "")),
        address=str(item.get("address", "")),
        location=location,
        category=str(item.get("type", "")),
        rating=as_float(biz.get("rating") or item.get("rating")),
        cost=as_float(biz.get("cost") or item.get("cost")),
    )


def to_pois(result: Any) -> list[POI]:
    payload = parse_amap_json(result)
    raw_pois = payload.get("pois") or []
    if not isinstance(raw_pois, list):
        return []
    pois: list[POI] = []
    for item in raw_pois:
        if not isinstance(item, dict):
            continue
        location = parse_location(item.get("location"))
        if location is None:
            continue
        biz = _as_dict(item.get("biz_ext"))
        pois.append(
            POI(
                id=str(item.get("id", "")),
                name=str(item.get("name", "")),
                address=str(item.get("address", "")),
                location=location,
                category=str(item.get("type", "")),
                rating=as_float(biz.get("rating") or item.get("rating")),
                cost=as_float(biz.get("cost") or item.get("cost")),
            )
        )
    return pois


def to_distance_rows(result: Any) -> list[tuple[float | None, float | None]]:
    """distance 接口：把字符串/数组形态统一成 [(distance_m, duration_s), ...]。"""
    payload = parse_amap_json(result)
    # 高德 MCP 实测返回 results 列表，每项含 distance/duration。
    rows_raw = payload.get("results")
    if isinstance(rows_raw, list) and rows_raw:
        rows: list[tuple[float | None, float | None]] = []
        for item in rows_raw:
            if isinstance(item, dict):
                rows.append((as_float(item.get("distance")), as_float(item.get("duration"))))
        return rows
    body = payload.get("result") or payload
    if not isinstance(body, dict):
        return []

    def _split(value: Any) -> list[Any]:
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            return value.split("|")
        return [value]

    distances = _split(body.get("distance"))
    durations = _split(body.get("duration"))
    rows = []
    for idx, distance in enumerate(distances):
        duration = durations[idx] if idx < len(durations) else None
        rows.append((as_float(distance), as_float(duration)))
    return rows


def to_route(
    result: Any,
    mode: Literal["walking", "bicycling", "driving"],
    origin: Any = None,
    destination: Any = None,
) -> RouteSegment | None:
    """解析路径规划。步行返回 {"route": {...}}，驾车/骑行为扁平 {...}，两者都要兼容。"""
    payload = parse_amap_json(result)
    raw_route = payload.get("route")
    body = raw_route if isinstance(raw_route, dict) else payload
    paths = body.get("paths") or []
    parsed_origin = parse_location(body.get("origin")) or parse_location(origin)
    parsed_destination = parse_location(body.get("destination")) or parse_location(destination)
    if not isinstance(paths, list) or not paths or parsed_origin is None or parsed_destination is None:
        return None
    first = paths[0] if isinstance(paths[0], dict) else {}
    return RouteSegment(
        mode=mode,
        origin=parsed_origin,
        destination=parsed_destination,
        distance_m=as_float(first.get("distance")),
        duration_s=as_float(first.get("duration")),
    )
