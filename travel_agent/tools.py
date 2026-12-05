"""高德工具调用包装：预算、超时、重试与解析。"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from typing import Any, Callable

from .normalize import AmapToolError

logger = logging.getLogger(__name__)

DEFAULT_LIMITS: dict[str, int] = {
    "maps_geo": 1,
    "maps_weather": 1,
    "maps_text_search": 6,
    "maps_around_search": 8,
    "maps_distance": 3,
    "maps_direction_driving": 8,
    "maps_direction_walking": 8,
    "maps_direction_bicycling": 8,
    "maps_direction_transit_integrated": 4,
    "maps_search_detail": 50,
}


class CallBudget:
    def __init__(self, limits: dict[str, int] | None = None):
        self.limits = dict(DEFAULT_LIMITS) if limits is None else dict(limits)
        self.used: Counter[str] = Counter()

    def check(self, name: str) -> None:
        limit = self.limits.get(name, 10)
        if self.used[name] >= limit:
            raise AmapToolError(f"工具 {name} 调用超出预算（{limit} 次）")

    def record(self, name: str) -> None:
        self.used[name] += 1

    def summary(self) -> dict[str, int]:
        return dict(self.used)


class AmapToolkit:
    """对 MCP 工具的薄封装；测试中可用 FakeToolkit 替换。"""

    def __init__(
        self,
        raw_tools: dict[str, Any] | None,
        timeout: float = 15.0,
        budget: CallBudget | None = None,
        min_interval: float = 0.0,
    ):
        self.raw_tools = raw_tools or {}
        self.timeout = timeout
        self.budget = budget or CallBudget()
        self.min_interval = min_interval
        self._last_call = 0.0
        self._throttle_lock = asyncio.Lock()

    async def _throttle(self) -> None:
        """按最小间隔串行化调用，避免高德 QPS 限流。"""
        if self.min_interval <= 0:
            return
        async with self._throttle_lock:
            now = asyncio.get_running_loop().time()
            wait = self.min_interval - (now - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = asyncio.get_running_loop().time()

    async def call(
        self,
        name: str,
        parser: Callable[[Any], Any],
        **kwargs: Any,
    ) -> Any:
        self.budget.check(name)
        tool = self.raw_tools.get(name)
        if tool is None:
            raise AmapToolError(f"高德工具不可用：{name}")
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                await self._throttle()
                result = await asyncio.wait_for(tool.ainvoke(kwargs), timeout=self.timeout)
                parsed = parser(result)
                self.budget.record(name)
                return parsed
            except AmapToolError:
                raise
            except (TimeoutError, asyncio.TimeoutError) as exc:
                last_exc = exc
                logger.warning("工具 %s 第 %d 次调用超时", name, attempt + 1)
            except Exception as exc:  # noqa: BLE001 - 网络/协议异常统一重试
                last_exc = exc
                logger.warning("工具 %s 第 %d 次调用失败：%s", name, attempt + 1, exc)
        raise AmapToolError(f"工具 {name} 调用失败：{last_exc}")
