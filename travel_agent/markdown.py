"""确定性 Markdown 渲染：LLM 不直接写表格。"""
from __future__ import annotations

from typing import Any

from .models import ItineraryDraft, RouteSegment
from .weather_rules import is_bad_weather, weather_for_date

MODE_LABEL = {"walking": "步行", "bicycling": "骑行", "driving": "驾车"}


def _esc(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _minutes(hhmm: str) -> int:
    try:
        hour, minute = hhmm.split(":")
        return int(hour) * 60 + int(minute)
    except (ValueError, AttributeError):
        return 0


def _route_text(item: dict[str, Any]) -> str:
    segment = RouteSegment.model_validate(item)
    if segment.distance_m is None or segment.duration_s is None:
        return "数据暂不可用"
    return f"{segment.distance_text} / {segment.duration_text}"


def render_itinerary(
    city: str,
    days: int,
    start_date: str,
    draft: dict[str, Any],
    weather: dict[str, Any] | None,
    poi_catalog: dict[str, dict[str, Any]],
    day_meals: dict[int, list[dict[str, Any]]],
    day_routes: dict[int, list[dict[str, Any]]],
    errors: list[str] | None = None,
    auto_fallback: bool = False,
    weather_days: list[dict[str, Any]] | None = None,
    weather_notes: list[str] | None = None,
) -> str:
    lines: list[str] = [
        f"# {city} {days} 日行程（{start_date} 出发）",
        "",
    ]
    if weather:
        source = weather.get("source") or "参考"
        date_text = weather.get("date") or ""
        temp = str(weather.get("temperature", ""))
        if temp and not temp.endswith("℃"):
            temp += "℃"
        lines.append(
            f"> 高德天气 · {_esc(source)}（用于室内景点与交通方式调整）"
            f"{' · ' + _esc(date_text) if date_text else ''}："
            f"{_esc(weather.get('weather', '未知'))} {_esc(temp)}"
            f"｜更新时间 {_esc(weather.get('reporttime', '未知'))}"
        )
    else:
        lines.append("> 天气数据暂不可用（本次不做天气调整）")
    if auto_fallback:
        lines.append("> ⚠️ 本行程由规则自动生成（未经 LLM 优化），部分数据可能缺失。")
    lines.append("")

    if not draft:
        lines.append("> 高德数据不足，未能生成行程，请更换城市或稍后重试。")
        return "\n".join(lines).rstrip() + "\n"

    try:
        model = ItineraryDraft.model_validate(draft)
    except Exception as exc:  # noqa: BLE001
        lines.append(f"> 行程草稿校验失败：{exc}")
        return "\n".join(lines).rstrip() + "\n"

    for day in model.days:
        lines.extend([f"## Day {day.day} · {day.date} · {day.theme or '城市游览'}", ""])
        day_weather = weather_for_date(weather_days or [], day.date)
        if day_weather:
            temp = str(day_weather.get("temperature", ""))
            if temp and not temp.endswith("℃"):
                temp += "℃"
            text = (
                f"> 当日天气：{_esc(day_weather.get('weather', '未知'))} {_esc(temp)}"
                f"（{_esc(day_weather.get('source', '预报'))}）"
            )
            if is_bad_weather(day_weather):
                text += "；雨雪天已优先室内景点、禁用骑行，步行限 1km 内"
            lines.append(text)
        day_notes = [
            note for note in (weather_notes or []) if note.startswith(f"Day {day.day} ")
        ]
        if day_notes:
            lines.append("> " + "；".join(_esc(note) for note in day_notes))
        if day_weather or day_notes:
            lines.append("")
        lines.append("| 时间 | 地点/活动 | 类型 | 距离/耗时 | 备注 |")
        lines.append("|---|---|---|---|---|")
        rows: list[tuple[int, list[str]]] = []

        for idx, item in enumerate(day.attractions):
            poi = poi_catalog.get(item.poi_id, {})
            name = poi.get("name") or f"景点 {idx + 1}"
            address = poi.get("address") or ""
            place = f"{name}（{address}）" if address else name
            rows.append(
                (
                    _minutes(item.window.start),
                    [
                        f"{item.window.start}-{item.window.end}",
                        _esc(place),
                        "景点",
                        "—",
                        _esc(item.remark),
                    ],
                )
            )
            if idx < len(day.attractions) - 1:
                next_item = day.attractions[idx + 1]
                routes = day_routes.get(day.day, [])
                route = routes[idx] if idx < len(routes) else None
                mode = route.get("mode", "walking") if route else "walking"
                if day_weather and is_bad_weather(day_weather) and mode == "bicycling":
                    mode = "driving"
                label = MODE_LABEL.get(mode, "交通")
                rows.append(
                    (
                        _minutes(item.window.end),
                        [
                            f"{item.window.end}-{next_item.window.start}",
                            f"{label} → 下一站",
                            "交通",
                            _route_text(route) if route else "数据暂不可用",
                            "高德路径规划" if route else "路径数据暂不可用",
                        ],
                    )
                )

        meals = day_meals.get(day.day, [])
        if meals:
            lunch = meals[0]
            rows.append(
                (
                    720,
                    [
                        "12:00-13:30",
                        _esc(lunch.get("name", "附近餐厅")),
                        "餐饮",
                        "—",
                        f"人均 ¥{lunch['cost']:.0f}" if lunch.get("cost") else "周边搜索推荐",
                    ],
                )
            )
        if len(meals) > 1:
            dinner = meals[1]
            rows.append(
                (
                    1080,
                    [
                        "18:00-19:30",
                        _esc(dinner.get("name", "附近餐厅")),
                        "餐饮",
                        "—",
                        f"人均 ¥{dinner['cost']:.0f}" if dinner.get("cost") else "周边搜索推荐",
                    ],
                )
            )

        rows.sort(key=lambda row: row[0])
        for _, row in rows:
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")

    if errors:
        lines.append("> 数据提示：" + "；".join(_esc(err) for err in errors[:6]))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
