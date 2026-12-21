from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.domain.food import INDIA, eligible, is_open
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
