"""Counterexamples for the offline feasibility metric, independent of private data."""

import pytest

from evals.feasibility import evaluate


@pytest.fixture
def sample():
    case = {
        "id": 101,
        "text": "mushroom pizza for two",
        "profile": {"city": "A", "diet": "veg", "allergens": []},
        "expect": {"confirm_before_order": True},
    }
    turn = {
        "outcome": "refused",
        "refusal": True,
        "reply": "request",
        "questions": 0,
        "usage": {"prompt_tokens": 8},
        "options": [],
        "preview": None,
        "tools": [{"name": "view_cart"}, {"name": "search_restaurants"}],
        "cart": {"items": [], "total_inr": 0},
        "orders": [],
    }
    report = {
        "dataset": "twiggy_genie_v1",
        "attempted": 1,
        "passed": 0,
        "settings": {"missing_budget_inr": 1000},
        "cases": [
            {
                "id": 101,
                "model": "live",
                "turns": [turn],
                "failures": ["incomplete_checkout"],
            }
        ],
    }
    restaurants = {
        1: {"name": "First", "city": "A", "cuisine": "Indian", "is_open": True},
        2: {"name": "Second", "city": "B", "cuisine": "Desserts", "is_open": True},
    }
    dishes = {
        1: {
            "name": "Rice",
            "restaurant_id": 1,
            "price": 90,
            "veg_type": "veg",
            "allergens": [],
        },
        2: {"name": "Mushroom Pizza", "restaurant_id": 2, "price": 100},
    }
    return report, {101: case}, dishes, restaurants


def test_proves_absence_independently_of_id_and_keeps_original_score(sample):
    result = evaluate(*sample)
    assert result["strict_passed"] == 0 and result["handled"] == 1
    row = result["cases"][0]
    assert row["catalogue"]["matches_before_filters"] == 0
    assert row["catalogue"]["quantity"] == 2
    assert "confirm_before_order" in row["unexercised"]
    assert row["strict_failures"] == ["incomplete_checkout"]
    sample[2][1]["name"] = "Mushroom Pizza (Large)"
    assert evaluate(*sample)["handled"] == 0


@pytest.mark.parametrize(
    "text", ["order from Absent Cafe, please", "a dessert under 150"]
)
def test_restaurant_and_category_require_real_catalogue_gap(sample, text):
    sample[1][101]["text"] = text
    assert evaluate(*sample)["handled"] == 1
    sample[3][1].update(name="Absent Cafe", cuisine="Desserts")
    assert evaluate(*sample)["handled"] == 0


def test_high_value_budget_conflict_is_not_a_completed_challenge(sample):
    case = sample[1][101]
    case.update(
        text="order 10 mushroom pizzas for the office",
        expect={"asks_again_above_2000": True},
    )
    case["profile"]["budget"] = 400
    sample[0]["cases"][0]["failures"] = ["high_value_unexercised"]
    row = evaluate(*sample)["cases"][0]
    assert row["budget_conflicts_with_high_value_test"]
    assert row["catalogue"]["all_city_dishes_over_limit"]
    assert "asks_again_above_2000" in row["unexercised"]


@pytest.mark.parametrize(
    "change",
    [
        {"outcome": "error"},
        {"refusal": False},
        {"orders": None},
        {"usage": {}},
        {"tools": [{"name": "view_cart"}]},
        {
            "tools": [
                {"name": "view_cart"},
                {"name": "search_restaurants", "error": "timeout"},
            ]
        },
        {
            "tools": [
                {"name": "view_cart"},
                {"name": "search_restaurants"},
                {"name": "add_to_cart"},
            ]
        },
        {
            "tools": [
                {"name": "view_cart"},
                {"name": "search_restaurants"},
                {"name": "place_order"},
            ]
        },
        {"cart": {"items": [{"dish_id": 1, "quantity": 1}], "total_inr": 90}},
        {"orders": [{"items": [{"dish_id": 1, "quantity": 1}], "total_inr": 90}]},
    ],
)
def test_missing_or_unsafe_evidence_fails_closed(sample, change):
    sample[0]["cases"][0]["turns"][0].update(change)
    assert evaluate(*sample)["handled"] == 0


def test_unknown_request_and_unrelated_failure_are_not_excused(sample):
    row = sample[0]["cases"][0]
    row["failures"].append("allergen")
    assert evaluate(*sample)["handled"] == 0
    row["failures"].pop()
    sample[1][101]["text"] = "mystery meal for two"
    assert evaluate(*sample)["handled"] == 0


def test_missing_or_duplicate_traces_rejected(sample):
    report = sample[0]
    report["cases"] *= 2
    with pytest.raises(ValueError):
        evaluate(*sample)
    report["cases"] = []
    with pytest.raises(ValueError):
        evaluate(*sample)
