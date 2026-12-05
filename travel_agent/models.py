"""领域模型与 LLM 结构化输出模型。"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class TimeWindow(BaseModel):
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _valid_time(cls, value: str) -> str:
        if not _TIME_RE.match(value):
            raise ValueError(f"时间格式必须为 HH:MM，收到 {value!r}")
        return value


class SelectedPOI(BaseModel):
    poi_id: str = Field(description="必须来自候选 POI 池的 id")
    window: TimeWindow
    remark: str = Field(default="", max_length=40)


class DaySelection(BaseModel):
    day: int = Field(ge=1)
    date: str = Field(description="YYYY-MM-DD")
    theme: str = Field(default="", max_length=30)
    attractions: list[SelectedPOI] = Field(min_length=2, max_length=4)


class ItineraryDraft(BaseModel):
    days: list[DaySelection] = Field(min_length=1)


class POI(BaseModel):
    id: str
    name: str
    address: str = ""
    location: tuple[float, float]  # (lng, lat), GCJ-02
    category: str = ""
    rating: float | None = None
    cost: float | None = None

    @property
    def location_str(self) -> str:
        return f"{self.location[0]},{self.location[1]}"


class WeatherInfo(BaseModel):
    weather: str = ""
    temperature: str = ""
    winddirection: str = ""
    windpower: str = ""
    humidity: str = ""
    reporttime: str = ""
    city: str = ""
    date: str = ""
    source: str = "实况"


class RouteSegment(BaseModel):
    mode: Literal["walking", "bicycling", "driving"] = "walking"
    origin: tuple[float, float]
    destination: tuple[float, float]
    distance_m: float | None = None
    duration_s: float | None = None

    @property
    def distance_text(self) -> str:
        if self.distance_m is None:
            return "数据暂不可用"
        if self.distance_m < 1000:
            return f"{int(self.distance_m)}m"
        return f"{self.distance_m / 1000:.1f}km"

    @property
    def duration_text(self) -> str:
        if self.duration_s is None:
            return "数据暂不可用"
        if self.duration_s < 60:
            return f"{int(self.duration_s)}s"
        return f"{int(self.duration_s / 60)}min"
