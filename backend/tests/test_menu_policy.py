from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.domain.food import INDIA, eligible, is_open
from app.services.search import SearchResponse, explain_empty
from scripts.seed import dish_record, load


@pytest.mark.parametrize(
    "dish_id,expected", [("d1", True), ("d2", False), ("d5", False), ("d10", False)]
)
def test_direct_dish_policy(dish_id, expected):
    data = load(Path("data/demo.json"))
    dish = next(d for d in data.dishes if d.id == dish_id)
    assert eligible("veg", {"peanut"}, SimpleNamespace(**dish_record(dish))) is expected


def test_explicit_closure_overrides_all_day_hours():
    data = load(Path("data/demo.json"))
    assert not is_open(data.restaurants[2], datetime(2026, 12, 21, 12, tzinfo=INDIA))


@pytest.mark.parametrize("hour,day", [(9, "today"), (23, "tomorrow")])
def test_next_opening_skips_disabled_restaurants(hour, day):
    response = SearchResponse(
        city="Bengaluru", diet="veg", max_price_inr=300, dataset="demo", restaurants=[]
    )
    rows = [
        (
            SimpleNamespace(
                id=i,
                name="Kitchen",
                cuisine="Indian",
                opens=start,
                closes="23:00",
                closed=closed,
            ),
            "Dosa",
        )
        for i, (start, closed) in enumerate(
            [("09:30", True), ("10:00", False), ("18:00", False)]
        )
    ]
    explain_empty(
        response, rows, "pizza", datetime(2026, 12, 22, hour, 46, tzinfo=INDIA)
    )
    assert f"{day} at 10:00 AM IST" in response.explanation
    assert "pizza" in response.explanation and "closed" in response.explanation
    assert not response.can_browse
