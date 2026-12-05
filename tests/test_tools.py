from __future__ import annotations

import asyncio

import pytest

from travel_agent.normalize import AmapToolError
from travel_agent.tools import AmapToolkit, CallBudget


def test_budget_exhausted() -> None:
    budget = CallBudget({"maps_geo": 1})
    budget.used["maps_geo"] = 1
    toolkit = AmapToolkit({}, budget=budget)
    with pytest.raises(AmapToolError, match="超出预算"):
        asyncio.run(toolkit.call("maps_geo", lambda payload: payload, address="北京"))


def test_budget_records_success() -> None:
    budget = CallBudget({"maps_geo": 1})

    class Tool:
        async def ainvoke(self, kwargs):
            return {"status": "1", "infocode": "10000"}

    toolkit = AmapToolkit({"maps_geo": Tool()}, budget=budget)
    result = asyncio.run(
        toolkit.call("maps_geo", lambda payload: payload["status"], address="北京")
    )
    assert result == "1"
    assert budget.summary()["maps_geo"] == 1


@pytest.mark.asyncio
async def test_min_interval_throttles_calls() -> None:
    class Tool:
        async def ainvoke(self, kwargs):
            return kwargs

    toolkit = AmapToolkit(
        {"maps_geo": Tool()},
        budget=CallBudget({"maps_geo": 5}),
        min_interval=0.1,
    )
    loop = asyncio.get_running_loop()
    start = loop.time()
    await toolkit.call("maps_geo", lambda payload: payload, address="北京")
    await toolkit.call("maps_geo", lambda payload: payload, address="上海")
    assert loop.time() - start >= 0.09
