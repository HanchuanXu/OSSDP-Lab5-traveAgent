from __future__ import annotations

from travel_agent.markdown import render_itinerary


def _draft() -> dict:
    return {
        "days": [
            {
                "day": 1,
                "date": "2026-12-20",
                "theme": "城市经典",
                "attractions": [
                    {
                        "poi_id": "p1",
                        "window": {"start": "09:00", "end": "10:30"},
                        "remark": "历史悠久",
                    },
                    {
                        "poi_id": "p2",
                        "window": {"start": "11:00", "end": "12:30"},
                        "remark": "适合散步",
                    },
                ],
            }
        ]
    }


def test_render_itinerary_contains_required_parts() -> None:
    md = render_itinerary(
        city="北京",
        days=1,
        start_date="2026-12-20",
        draft=_draft(),
        weather={"weather": "晴", "temperature": "22", "reporttime": "2026-12-02 10:00:00"},
        poi_catalog={
            "p1": {"name": "景点一", "address": "地址一"},
            "p2": {"name": "景点二", "address": "地址二"},
        },
        day_meals={1: [{"name": "餐厅一", "cost": 80}]},
        day_routes={
            1: [
                {
                    "mode": "walking",
                    "origin": [116.4, 39.9],
                    "destination": [116.5, 40.0],
                    "distance_m": 1200.0,
                    "duration_s": 900.0,
                }
            ]
        },
    )
    assert "| 时间 | 地点/活动 | 类型 | 距离/耗时 | 备注 |" in md
    assert "用于室内景点与交通方式调整" in md
    assert "景点一" in md
    assert "步行 → 下一站" in md
    assert "1.2km / 15min" in md
    assert "餐厅一" in md
