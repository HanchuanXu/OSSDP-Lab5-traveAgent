"""LangGraph 状态定义。"""
from __future__ import annotations

from typing import Any, TypedDict


class TripState(TypedDict, total=False):
    city: str
    days: int
    start_date: str  # YYYY-MM-DD
    center: tuple[float, float]  # GCJ-02: (lng, lat)
    weather: dict[str, Any] | None
    weather_days: list[dict[str, Any]]
    weather_notes: list[str]
    poi_candidates: list[dict[str, Any]]
    draft: dict[str, Any] | None
    day_meals: dict[int, list[dict[str, Any]]]
    day_routes: dict[int, list[dict[str, Any]]]
    markdown: str
    errors: list[str]
    retries: int
    validation_feedback: str
    step: str
    fatal: bool
    valid: bool
    auto_fallback: bool
