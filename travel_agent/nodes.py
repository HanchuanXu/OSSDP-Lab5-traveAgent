"""LangGraph 节点实现：事实数据全部来自高德，LLM 只负责选点与编排。"""
from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.state import TripState
from .markdown import render_itinerary
from .models import DaySelection, ItineraryDraft, RouteSegment, SelectedPOI, TimeWindow
from .normalize import (
    AmapToolError,
    to_distance_rows,
    to_geocode,
    to_poi_detail,
    to_poi_summaries,
    to_pois,
    to_route,
    to_weather,
    to_weather_forecasts,
)
from .prompts import SYSTEM_PROMPT, build_user_prompt
from .tools import AmapToolkit
from .weather_rules import is_bad_weather, is_indoor_poi, weather_for_date

logger = logging.getLogger(__name__)

SEARCH_KEYWORDS = ("景点", "博物馆", "公园", "古镇", "观景台", "特色街区")
DATE_FMT = "%Y-%m-%d"


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lat2 = math.radians(a[1]), math.radians(b[1])
    dlat = lat2 - lat1
    dlng = math.radians(b[0] - a[0])
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, h)))


def _append_errors(state: TripState, message: str) -> dict[str, Any]:
    return {"errors": list(state.get("errors", [])) + [message]}


def _append_notes(state: TripState, notes: list[str]) -> dict[str, Any]:
    return {"weather_notes": list(state.get("weather_notes", [])) + notes}


def _apply_weather_preference(
    draft_model: ItineraryDraft,
    candidates: list[dict[str, Any]],
    weather_days: list[dict[str, Any]] | None,
) -> tuple[ItineraryDraft, list[str]]:
    """雨雪天把户外景点替换为候选池中的室内景点；室内不足则保留并说明。"""
    notes: list[str] = []
    by_id = {poi["id"]: poi for poi in candidates}
    indoor_pool = sorted(
        (poi for poi in candidates if is_indoor_poi(poi)),
        key=lambda poi: poi.get("distance_km", 0.0),
    )
    for day in draft_model.days:
        weather = weather_for_date(weather_days, day.date)
        if not weather or not is_bad_weather(weather):
            continue
        used = {item.poi_id for item in day.attractions}
        outdoor_count = sum(
            1 for item in day.attractions if by_id.get(item.poi_id) and not is_indoor_poi(by_id[item.poi_id])
        )
        changed = 0
        for slot, item in enumerate(day.attractions):
            poi = by_id.get(item.poi_id)
            if not poi or is_indoor_poi(poi):
                continue
            replacement = next((p for p in indoor_pool if p["id"] not in used), None)
            if replacement:
                day.attractions[slot].poi_id = replacement["id"]
                used.add(replacement["id"])
                changed += 1
        label = weather.get("weather", "雨雪")
        if outdoor_count == 0:
            notes.append(f"Day {day.day} {label}：所选景点均为室内，无需调整")
        elif changed:
            notes.append(f"Day {day.day} {label}：已将 {changed} 个户外景点替换为室内景点")
        else:
            notes.append(f"Day {day.day} {label}：室内候选不足，保留原安排")
    return draft_model, notes


def _fallback_draft(state: TripState) -> ItineraryDraft:
    """LLM 失败时的确定性兜底：按距中心点由近到远均分。"""
    candidates = sorted(
        state.get("poi_candidates", []),
        key=lambda c: c.get("distance_km", 0.0),
    )
    days = max(1, int(state.get("days", 1)))
    try:
        start = date.fromisoformat(state.get("start_date", date.today().isoformat()))
    except ValueError:
        start = date.today()
    windows = [
        TimeWindow(start="09:00", end="10:30"),
        TimeWindow(start="11:00", end="12:30"),
        TimeWindow(start="14:00", end="15:30"),
        TimeWindow(start="16:00", end="17:30"),
    ]
    result: list[DaySelection] = []
    idx = 0
    for day_num in range(1, days + 1):
        picks = candidates[idx : idx + 3]
        idx += 3
        if not picks:
            break
        result.append(
            DaySelection(
                day=day_num,
                date=(start + timedelta(days=day_num - 1)).isoformat(),
                theme="城市游览" if day_num == 1 else f"深度探索 {day_num}",
                attractions=[
                    SelectedPOI(
                        poi_id=c["id"],
                        window=windows[min(i, len(windows) - 1)],
                        remark="高德候选景点",
                    )
                    for i, c in enumerate(picks)
                ],
            )
        )
    return ItineraryDraft(days=result)


class TripNodes:
    def __init__(self, toolkit: AmapToolkit, llm: Any):
        self.toolkit = toolkit
        self.llm = llm

    async def parse_input(self, state: TripState) -> dict[str, Any]:
        city = state["city"]
        try:
            center = await self.toolkit.call("maps_geo", to_geocode, address=city, city=city)
            return {"center": center, "step": "城市定位完成", "errors": []}
        except Exception as exc:  # noqa: BLE001 - 致命错误进入降级分支
            return _append_errors(state, f"城市定位失败：{exc}") | {"fatal": True}

    async def fetch_weather(self, state: TripState) -> dict[str, Any]:
        if state.get("fatal"):
            return {}
        try:
            forecasts = await self.toolkit.call(
                "maps_weather", to_weather_forecasts, city=state["city"]
            )
            weather_days = [item.model_dump(mode="json") for item in forecasts]
            current = weather_for_date(weather_days, state.get("start_date", ""))
            if current is None and weather_days:
                current = weather_days[0]
            return {
                "weather": current,
                "weather_days": weather_days,
                "step": f"已获取 {len(weather_days)-1} 日天气",
            }
        except Exception as exc:  # noqa: BLE001 - 非致命
            return _append_errors(state, f"天气查询失败（不做天气调整）：{exc}") | {
                "weather": None,
                "weather_days": [],
            }

    async def search_pois(self, state: TripState) -> dict[str, Any]:
        if state.get("fatal"):
            return {}
        summaries: dict[str, dict[str, Any]] = {}
        errors: list[str] = []
        for keyword in SEARCH_KEYWORDS:
            try:
                items = await self.toolkit.call(
                    "maps_text_search", to_poi_summaries, keywords=keyword, city=state["city"]
                )
                for item in items:
                    summaries.setdefault(item["id"], item)
            except Exception as exc:  # noqa: BLE001 - 单个关键词失败可容忍
                errors.append(f"{keyword} 搜索失败：{exc}")

        # 搜索接口不返回坐标，需用详情接口补全；限制数量以控制配额。
        candidates: list[dict[str, Any]] = []
        for item in list(summaries.values())[:20]:
            try:
                poi = await self.toolkit.call(
                    "maps_search_detail", to_poi_detail, id=item["id"]
                )
                if poi:
                    candidates.append(poi.model_dump(mode="json"))
            except Exception as exc:  # noqa: BLE001 - 单个详情失败可跳过
                errors.append(f"地点 {item.get('name', item['id'])} 详情失败：{exc}")
        return {
            "poi_candidates": candidates,
            "errors": list(state.get("errors", [])) + errors,
            "step": f"已检索到 {len(candidates)} 个候选地点",
        }

    async def prune_candidates(self, state: TripState) -> dict[str, Any]:
        candidates = state.get("poi_candidates", [])
        center = state.get("center")
        if not candidates or not center:
            return {"poi_candidates": []}

        for poi in candidates:
            poi["distance_km"] = round(_haversine_km(center, poi["location"]), 2)
        candidates.sort(key=lambda p: p["distance_km"])

        # 批量调用距离接口，减少配额消耗；失败时退回直线距离。
        for offset in range(0, min(len(candidates), 40), 20):
            batch = candidates[offset : offset + 20]
            origins = "|".join(f"{p['location'][0]},{p['location'][1]}" for p in batch)
            try:
                rows = await self.toolkit.call(
                    "maps_distance",
                    to_distance_rows,
                    origins=origins,
                    destination=f"{center[0]},{center[1]}",
                    type="1",
                )
                for poi, row in zip(batch, rows):
                    if row and row[0] is not None:
                        poi["drive_distance_km"] = round(row[0] / 1000, 2)
            except Exception as exc:  # noqa: BLE001 - 非致命
                logger.info("批量测距失败，使用直线距离：%s", exc)

        kept = [p for p in candidates if p["distance_km"] <= 30][:40]
        return {
            "poi_candidates": kept,
            "step": f"候选精简至 {len(kept)} 个",
        }

    async def select_attractions(self, state: TripState) -> dict[str, Any]:
        candidates = state.get("poi_candidates", [])
        if not candidates:
            return {"draft": None, "validation_feedback": "候选 POI 为空"}
        structured = self.llm.with_structured_output(ItineraryDraft)
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=build_user_prompt(
                    state["city"],
                    state["days"],
                    state["start_date"],
                    candidates,
                    state.get("validation_feedback", ""),
                    state.get("weather_days", []),
                )
            ),
        ]
        try:
            draft_model = await structured.ainvoke(messages)
            draft = draft_model.model_dump(mode="json")
            valid_ids = {poi["id"] for poi in candidates}
            bad = [
                poi["id"]
                for day in draft_model.days
                for poi in day.attractions
                if poi.poi_id not in valid_ids
            ]
            if bad:
                return {
                    "draft": None,
                    "validation_feedback": f"存在不在候选池的 poi_id：{bad[:5]}",
                }
            draft_model, notes = _apply_weather_preference(
                draft_model, candidates, state.get("weather_days", [])
            )
            return {
                "draft": draft_model.model_dump(mode="json"),
                "validation_feedback": "",
                "weather_notes": list(state.get("weather_notes", [])) + notes,
                "step": "LLM 已完成景点编排（含天气调整）" if notes else "LLM 已完成景点编排",
            }
        except Exception as exc:  # noqa: BLE001 - 解析/网络失败交给校验节点处理
            return {
                "draft": None,
                "validation_feedback": f"LLM 输出解析失败：{type(exc).__name__}: {exc}",
            }

    async def find_restaurants(self, state: TripState) -> dict[str, Any]:
        draft = state.get("draft")
        if not draft:
            return {}
        by_id = {poi["id"]: poi for poi in state.get("poi_candidates", [])}
        result: dict[int, list[dict[str, Any]]] = {}
        errors: list[str] = []
        for day in draft.get("days", []):
            points = [
                tuple(by_id[item["poi_id"]]["location"])
                for item in day.get("attractions", [])
                if item.get("poi_id") in by_id
            ]
            if not points:
                continue
            center = (
                sum(p[0] for p in points) / len(points),
                sum(p[1] for p in points) / len(points),
            )
            try:
                summaries = await self.toolkit.call(
                    "maps_around_search",
                    to_poi_summaries,
                    keywords="餐厅",
                    location=f"{center[0]},{center[1]}",
                    radius="3000",
                )
                meals: list[dict[str, Any]] = []
                for item in summaries[:2]:
                    try:
                        poi = await self.toolkit.call(
                            "maps_search_detail", to_poi_detail, id=item["id"]
                        )
                        if poi:
                            meals.append(poi.model_dump(mode="json"))
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"餐厅 {item.get('name', '')} 详情失败：{exc}")
                result[day["day"]] = meals
            except Exception as exc:  # noqa: BLE001 - 非致命
                errors.append(f"Day {day['day']} 餐厅检索失败：{exc}")
                result[day["day"]] = []
        return {"day_meals": result, "errors": list(state.get("errors", [])) + errors}

    async def compute_routes(self, state: TripState) -> dict[str, Any]:
        draft = state.get("draft")
        if not draft:
            return {}
        by_id = {poi["id"]: poi for poi in state.get("poi_candidates", [])}
        result: dict[int, list[dict[str, Any]]] = {}
        errors: list[str] = []
        rain_notes: list[str] = []
        for day in draft.get("days", []):
            weather = weather_for_date(state.get("weather_days", []), day.get("date", ""))
            bad_weather = is_bad_weather(weather)
            day_routes: list[dict[str, Any]] = []
            attractions = day.get("attractions", [])
            for i in range(len(attractions) - 1):
                first = by_id.get(attractions[i].get("poi_id"))
                second = by_id.get(attractions[i + 1].get("poi_id"))
                if not first or not second:
                    continue
                a, b = tuple(first["location"]), tuple(second["location"])
                km = _haversine_km(a, b)
                if bad_weather:
                    # 雨雪天禁用骑行：1km 内可步行，超过 1km 一律驾车。
                    tool_name, mode = (
                        ("maps_direction_walking", "walking")
                        if km <= 1.0
                        else ("maps_direction_driving", "driving")
                    )
                elif km < 1.2:
                    tool_name, mode = "maps_direction_walking", "walking"
                elif km < 6:
                    tool_name, mode = "maps_direction_bicycling", "bicycling"
                else:
                    tool_name, mode = "maps_direction_driving", "driving"
                try:
                    segment = await self.toolkit.call(
                        tool_name,
                        lambda res, m=mode, o=a, d=b: to_route(res, m, o, d),  # type: ignore[arg-type,call-arg]
                        origin=f"{a[0]},{a[1]}",
                        destination=f"{b[0]},{b[1]}",
                    )
                    if segment:
                        # 双保险：雨雪天绝不把骑行写进行程。
                        if bad_weather and segment.mode == "bicycling":
                            segment = segment.model_copy(update={"mode": "driving"})
                        day_routes.append(segment.model_dump(mode="json"))
                    else:
                        errors.append(f"Day {day['day']} 路径返回为空，已用占位数据")
                        day_routes.append(
                            RouteSegment(
                                mode=mode,  # type: ignore[arg-type]
                                origin=a,
                                destination=b,
                            ).model_dump(mode="json")
                        )
                except Exception as exc:  # noqa: BLE001 - 非致命
                    errors.append(f"Day {day['day']} 路径规划失败：{exc}")
                    day_routes.append(
                        RouteSegment(
                            mode=mode,  # type: ignore[arg-type]
                            origin=a,
                            destination=b,
                        ).model_dump(mode="json")
                    )
            result[day["day"]] = day_routes
            if bad_weather:
                rain_notes.append(
                    f"Day {day['day']} {weather.get('weather', '雨雪')}："
                    "已禁用骑行，步行仅限 1km 内路段，其余路段驾车"
                )
        return {
            "day_routes": result,
            "errors": list(state.get("errors", [])) + errors,
            "weather_notes": list(state.get("weather_notes", [])) + rain_notes,
        }

    async def render_markdown(self, state: TripState) -> dict[str, Any]:
        markdown = render_itinerary(
            city=state["city"],
            days=state["days"],
            start_date=state["start_date"],
            draft=state.get("draft") or {},
            weather=state.get("weather"),
            weather_days=state.get("weather_days", []),
            weather_notes=state.get("weather_notes", []),
            poi_catalog={poi["id"]: poi for poi in state.get("poi_candidates", [])},
            day_meals=state.get("day_meals", {}),
            day_routes=state.get("day_routes", {}),
            errors=state.get("errors", []),
            auto_fallback=state.get("auto_fallback", False),
        )
        return {"markdown": markdown, "valid": True, "step": "行程表已生成"}

    async def validate_output(self, state: TripState) -> dict[str, Any]:
        """只校验 LLM 编排结果；高德数据缺失已用占位文本处理，不触发重试。"""
        draft = state.get("draft")
        retries = int(state.get("retries", 0))
        problem = ""
        if not draft:
            problem = state.get("validation_feedback") or "缺少行程草稿"
        else:
            try:
                model = ItineraryDraft.model_validate(draft)
                if len(model.days) != state["days"]:
                    problem = f"天数不符：期望 {state['days']}，实际 {len(model.days)}"
                else:
                    valid_ids = {poi["id"] for poi in state.get("poi_candidates", [])}
                    for day in model.days:
                        if not 2 <= len(day.attractions) <= 4:
                            problem = f"Day {day.day} 景点数应为 2-4"
                            break
                        if any(a.poi_id not in valid_ids for a in day.attractions):
                            problem = f"Day {day.day} 包含未知 poi_id"
                            break
                        for prev, nxt in zip(day.attractions, day.attractions[1:]):
                            if nxt.window.start < prev.window.end:
                                problem = f"Day {day.day} 时间窗重叠或倒序"
                                break
                        if problem:
                            break
            except Exception as exc:  # noqa: BLE001
                problem = f"草稿结构非法：{exc}"
        if not problem:
            return {"valid": True, "validation_feedback": "", "retries": retries}
        return {
            "valid": False,
            "validation_feedback": problem,
            "retries": retries + 1,
            "step": f"校验未通过（第 {retries} 次）：{problem}",
        }

    async def handle_error(self, state: TripState) -> dict[str, Any]:
        """重试耗尽后的降级输出：仍用高德候选生成，但明确标注未经 LLM 优化。"""
        errors = list(state.get("errors", []))
        try:
            if state.get("poi_candidates"):
                fallback_model, weather_notes = _apply_weather_preference(
                    _fallback_draft(state),
                    state.get("poi_candidates", []),
                    state.get("weather_days", []),
                )
                fallback = fallback_model.model_dump(mode="json")
            else:
                fallback, weather_notes = {}, []
            note = "行程由规则自动生成（未经 LLM 优化）；部分数据可能缺失。"
            errors.append(note)
            markdown = render_itinerary(
                city=state["city"],
                days=state["days"],
                start_date=state["start_date"],
                draft=fallback,
                weather=state.get("weather"),
                weather_days=state.get("weather_days", []),
                weather_notes=list(state.get("weather_notes", [])) + weather_notes,
                poi_catalog={poi["id"]: poi for poi in state.get("poi_candidates", [])},
                day_meals=state.get("day_meals", {}),
                day_routes=state.get("day_routes", {}),
                errors=errors,
                auto_fallback=True,
            )
        except Exception as exc:  # noqa: BLE001
            markdown = (
                f"# {state['city']} {state['days']} 日行程\n\n"
                f"> 生成失败：{exc}。高德数据不足，请参考错误提示后重试。\n"
            )
        return {
            "markdown": markdown,
            "draft": None,
            "valid": False,
            "auto_fallback": True,
            "errors": errors,
            "weather_notes": list(state.get("weather_notes", [])) + weather_notes,
            "fatal": True,
            "step": "已输出降级行程",
        }


def build_node_map(toolkit: AmapToolkit, llm: Any) -> dict[str, Callable[[TripState], Any]]:
    nodes = TripNodes(toolkit, llm)
    return {
        "parse_input": nodes.parse_input,
        "fetch_weather": nodes.fetch_weather,
        "search_pois": nodes.search_pois,
        "prune_candidates": nodes.prune_candidates,
        "select_attractions": nodes.select_attractions,
        "find_restaurants": nodes.find_restaurants,
        "compute_routes": nodes.compute_routes,
        "render_markdown": nodes.render_markdown,
        "validate_output": nodes.validate_output,
        "handle_error": nodes.handle_error,
    }
