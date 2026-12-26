import json

import httpx
import pytest

from app.config import settings
from app.genie.controller import approved, browse_rank
from app.genie.intent import propose


@pytest.mark.anyio
@pytest.mark.parametrize("text,count", [("make it two", 2), ("Make that 3.", 3)])
async def test_quantity_only_edit_retains_count_before_disambiguation(
    monkeypatch, text, count
):
    monkeypatch.setattr(settings, "genie_model", "mock")

    async def generic_clarification(self, url, **kwargs):
        fn = {"name": "propose_change", "arguments": '{"action":"clarify"}'}
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"tool_calls": [{"function": fn}]}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", generic_clarification)
    change, usage = await propose(text, {"cart": [{"name": "Dosa"}, {"name": "Upma"}]})
    assert (change.action, change.quantity) == ("set", count)
    assert not change.target and not usage


@pytest.mark.parametrize(
    "text",
    ["yes?", "haan?", "confirm?", "haan, lekin do kar do", "no", "yes, but change it"],
)
def test_approval_requires_certainty(text):
    assert not approved(text)


def test_meal_time_breaks_eta_ties_only():
    dishes = [
        {"name": name, "price_inr": 100, "eta_min": eta, "dish_id": name}
        for name, eta in [("Rice", 15), ("Idli", 15), ("Soup", 10)]
    ]
    for hour, expected in [(8, "Idli"), (13, "Rice")]:
        assert [d["name"] for d in sorted(dishes, key=lambda d: browse_rank(d, hour))][
            :2
        ] == ["Soup", expected]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "text,action,query,want,term",
    [
        ("Get me a light Jain lunch", "find", "light jain lunch", "add", ""),
        (
            "₹300 ke andar spicy veg chahiye, peanut bilkul nahi, 30 minute mein.",
            "find",
            "veg",
            "add",
            "",
        ),
        (
            "A vegetarian dinner without dairy under 350",
            "clarify",
            "vegetarian dinner without dairy",
            "add",
            "",
        ),
        ("Jain food, gluten free", "clarify", "jain food, gluten free", "add", ""),
        ("Order something spicy under 300 in 30 minutes", "find", "", "add", ""),
        ("I want prawn curry", "clarify", "", "add", "prawn curry"),
        ("A dessert under 150", "find", "dessert", "add", "dessert"),
        ("Show vegetarian dinner options", "find", "vegetarian dinner", "find", ""),
        ("Something nice", "clarify", "", "clarify", ""),
        ("Something nice", "add", "", "clarify", ""),
        ("I want something tasty", "add", "pizza", "clarify", ""),
        ("Make it two", "add", "", "clarify", ""),
        ("Please don't order paneer", "clarify", "", "clarify", ""),
        (
            "Get me two chicken biryanis",
            "add",
            "chicken biryanis",
            "add",
            "chicken biryani",
        ),
        (
            "Order from Blue Bowl 12, whatever they recommend",
            "add",
            "blue bowl",
            "add",
            "blue bowl 12",
        ),
    ],
)
async def test_normalize_model_meal_requests(
    monkeypatch, text, action, query, want, term
):
    monkeypatch.setattr(settings, "genie_model", "mock")

    async def post(self, url, **kwargs):
        fn = {
            "name": "propose_change",
            "arguments": json.dumps({"action": action, "query": query}),
        }
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"tool_calls": [{"function": fn}]}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    change, _ = await propose(text, {"cart": []})
    assert (change.action, change.query) == (want, term)
