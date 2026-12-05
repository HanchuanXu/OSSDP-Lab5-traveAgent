from __future__ import annotations

import pytest
from pydantic import ValidationError

from travel_agent.models import DaySelection, ItineraryDraft, SelectedPOI, TimeWindow


def test_time_window_validation() -> None:
    with pytest.raises(ValidationError):
        TimeWindow(start="9:00", end="25:00")


def test_day_attractions_bounds() -> None:
    poi = SelectedPOI(poi_id="p1", window=TimeWindow(start="09:00", end="10:00"))
    with pytest.raises(ValidationError):
        DaySelection(day=1, date="2026-12-20", attractions=[poi])


def test_draft_roundtrip() -> None:
    draft = ItineraryDraft(
        days=[
            DaySelection(
                day=1,
                date="2026-12-20",
                attractions=[
                    SelectedPOI(poi_id="p1", window=TimeWindow(start="09:00", end="10:30")),
                    SelectedPOI(poi_id="p2", window=TimeWindow(start="11:00", end="12:30")),
                ],
            )
        ]
    )
    dumped = draft.model_dump(mode="json")
    assert ItineraryDraft.model_validate(dumped).days[0].attractions[0].poi_id == "p1"
