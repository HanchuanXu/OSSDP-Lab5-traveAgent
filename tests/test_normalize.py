from __future__ import annotations

import json

import pytest

from travel_agent.normalize import (
    AmapToolError,
    as_float,
    parse_location,
    parse_amap_json,
    to_distance_rows,
    to_geocode,
    to_poi_detail,
    to_poi_summaries,
    to_pois,
    to_route,
    to_weather,
    to_weather_forecasts,
)


def test_parse_amap_json_accepts_text_block() -> None:
    payload = {"status": "1", "infocode": "10000", "pois": []}
    result = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
    assert parse_amap_json(result)["status"] == "1"


def test_parse_amap_json_rejects_business_error() -> None:
    with pytest.raises(AmapToolError) as exc:
        parse_amap_json('{"status":"0","infocode":"10001","info":"INVALID_KEY"}')
    assert exc.value.infocode == "10001"


def test_field_shapes() -> None:
    assert as_float("1200") == 1200.0
    assert as_float("[]") is None
    assert as_float([]) is None
    assert parse_location("116.4,39.9") == (116.4, 39.9)
    assert parse_location([116.4, 39.9]) == (116.4, 39.9)


def test_to_pois_parses_string_biz_ext() -> None:
    raw = {
        "status": "1",
        "infocode": "10000",
        "pois": [
            {
                "id": "p1",
                "name": "景点",
                "location": "116.4,39.9",
                "biz_ext": json.dumps({"rating": "4.8", "cost": "50"}),
            }
        ],
    }
    pois = to_pois(raw)
    assert len(pois) == 1
    assert pois[0].rating == 4.8
    assert pois[0].cost == 50.0


def test_to_weather_and_distance_and_route() -> None:
    weather = to_weather(
        {"status": "1", "infocode": "10000", "lives": [{"weather": "晴", "temperature": "20"}]}
    )
    assert weather is not None and weather.weather == "晴"

    rows = to_distance_rows(
        {
            "status": "1",
            "infocode": "10000",
            "result": {"distance": "1000|2000", "duration": "300|600"},
        }
    )
    assert rows == [(1000.0, 300.0), (2000.0, 600.0)]

    assert to_geocode({"results": [{"location": "116.4,39.9"}]}) == (116.4, 39.9)

    forecast = to_weather(
        {
            "city": "北京市",
            "forecasts": [
                {
                    "date": "2026-12-20",
                    "dayweather": "晴",
                    "nightweather": "多云",
                    "daytemp": "9",
                    "nighttemp": "0",
                }
            ],
        },
        "2026-12-20",
    )
    assert forecast is not None and forecast.date == "2026-12-20"

    multi = to_weather_forecasts(
        {
            "city": "北京市",
            "forecasts": [
                {"date": "2026-12-20", "dayweather": "小雨", "nightweather": "小雨", "daytemp": "9", "nighttemp": "0"},
                {"date": "2026-12-21", "dayweather": "晴", "nightweather": "晴", "daytemp": "10", "nighttemp": "1"},
            ],
        }
    )
    assert len(multi) == 2 and multi[0].date == "2026-12-20"

    summaries = to_poi_summaries({"pois": [{"id": "p1", "name": "景点"}]})
    assert summaries[0]["name"] == "景点"
    detail = to_poi_detail({"id": "p1", "location": "116.4,39.9", "rating": "4.9"})
    assert detail is not None and detail.rating == 4.9

    assert to_distance_rows(
        {"results": [{"distance": "1000", "duration": "300"}]}
    ) == [(1000.0, 300.0)]

    route = to_route(
        {
            "status": "1",
            "infocode": "10000",
            "route": {
                "origin": "116.4,39.9",
                "destination": "116.5,40.0",
                "paths": [{"distance": "1500", "duration": "600"}],
            },
        },
        "walking",
    )
    assert route is not None and route.distance_m == 1500.0

    # 实测：驾车/骑行接口返回扁平结构，坐标与路径同层。
    flat = to_route(
        {
            "origin": "116.4,39.9",
            "destination": "116.5,40.0",
            "paths": [{"distance": 2319, "duration": 1365}],
        },
        "driving",
    )
    assert flat is not None
    assert flat.origin == (116.4, 39.9)
    assert flat.distance_m == 2319.0 and flat.duration_s == 1365.0

    # 接口未回传坐标时，用调用方传入的起终点兜底。
    no_coords = to_route(
        {"paths": [{"distance": "500", "duration": "300"}]},
        "walking",
        (116.4, 39.9),
        (116.5, 40.0),
    )
    assert no_coords is not None and no_coords.distance_m == 500.0
