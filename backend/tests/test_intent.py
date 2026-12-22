import json

import httpx
import pytest

from app.config import settings
from app.genie.intent import propose


@pytest.mark.anyio
@pytest.mark.parametrize(
    "text,action,query,want,term",
    [
        ("Get me a light Jain lunch", "find", "light jain lunch", "add", ""),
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
