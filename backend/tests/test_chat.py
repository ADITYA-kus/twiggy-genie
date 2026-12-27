import json
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select

from app.api.identity import COOKIE, digest
from app.config import settings
from app.db.models import Order, Preview, Token
from app.db.session import Session
from app.domain import commerce
from app.genie import client
from app.main import app

pytestmark = pytest.mark.anyio
HEADERS = {"origin": settings.public_origin, "x-twiggy": "web"}


@pytest.fixture(autouse=True)
async def internal_http(monkeypatch, api):
    monkeypatch.setattr(settings, "genie_model", "")
    monkeypatch.setattr(client, "transport", lambda: httpx.ASGITransport(app=app))
    previous = api.cookies
    api.cookies = httpx.Cookies()
    try:
        yield
    finally:
        api.cookies = previous


async def signup(api, budget=300):
    response = await api.post(
        "/api/auth/signup",
        headers=HEADERS,
        json={
            "email": f"{uuid4()}@example.com",
            "password": str(uuid4()),
            "profile": {
                "city": "Bengaluru",
                "address": "Test street",
                "diet": "veg",
                "budget": budget,
                "allergens": [],
            },
        },
    )
    response.raise_for_status()


async def test_assistant_token(api):
    path = "/api/mcp/token"
    assert (await api.post(path, headers=HEADERS)).status_code == 401
    await signup(api)
    assert (await api.post(path)).status_code == 403
    result = await api.post(path, headers=HEADERS)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    raw = result.json()["token"]
    assert result.json()["expires_in"] == 3600
    bearer = {"Authorization": "Bearer " + raw}
    assert (await api.post("/mcp", headers=bearer)).status_code != 401
    saved = api.cookies
    api.cookies = httpx.Cookies()
    assert (await api.get("/api/orders", headers=bearer)).status_code == 401
    await signup(api)
    assert (await api.delete(path, headers=HEADERS)).status_code == 200
    assert (await api.post("/mcp", headers=bearer)).status_code != 401
    api.cookies = saved
    assert (await api.delete(path)).status_code == 403
    assert (await api.delete(path, headers=HEADERS)).status_code == 200
    assert (await api.post("/mcp", headers=bearer)).status_code == 401
    token = (await api.post(path, headers=HEADERS)).json()["token"]
    await api.post("/api/auth/logout", headers=HEADERS)
    assert (
        await api.post("/mcp", headers={"Authorization": "Bearer " + token})
    ).status_code == 401


async def test_assistant_obeys_active_meal_and_updates_history(api):
    await signup(api, 500)
    await send(api, "show vegetarian meals without dairy under 200")
    token = (await api.post("/api/mcp/token", headers=HEADERS)).json()["token"]
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            headers={"Authorization": "Bearer " + token},
        ) as http,
        streamable_http_client(settings.public_origin + "/mcp", http_client=http) as (
            read,
            write,
            _,
        ),
        ClientSession(read, write) as sdk,
    ):
        await sdk.initialize()

        async def call(name, **args):
            return (await sdk.call_tool(name, args)).structuredContent

        results = await call("search_restaurants")
        for r in results["restaurants"]:
            assert "d1" not in {d["dish_id"] for d in r["dishes"]}
            listed = await call("get_menu", restaurant_id=r["restaurant_id"])
            assert "d1" not in {d["dish_id"] for d in listed["dishes"]}
        assert (await call("add_to_cart", dish_id="d1"))["code"] == "ALLERGEN_CONFLICT"
        assert (await call("add_to_cart", dish_id="d3", quantity=2))[
            "code"
        ] == "BUDGET_EXCEEDED"
        assert (await call("add_to_cart", dish_id="d3"))["total_inr"] == 120
        assert (await api.get("/api/cart")).json()["total_inr"] == 120
        quote = await call("preview_order")
        placed = await call("place_order", confirmation_id=quote["confirmation_id"])
        assert (
            placed["order_id"]
            == (await api.get("/api/orders")).json()["orders"][0]["order_id"]
        )
        state = (await api.get("/api/chat")).json()
        assert state["order"]["order_id"] == placed["order_id"]
        assert not state["cart"]["items"] and not state["limits"]


async def send(api, text, approval=None, mid=None, status=200):
    response = await api.post(
        "/api/chat",
        headers=HEADERS,
        json={"message_id": mid or str(uuid4()), "text": text, "approval": approval},
    )
    assert response.status_code == status, response.text
    if status != 200:
        return None
    events = [
        (a[7:], json.loads(b[6:]))
        for a, b in (e.splitlines() for e in response.text.strip().split("\n\n"))
    ]
    assert events[-1][0] == "done", events
    deltas = [value for kind, value in events if kind == "delta"]
    assert "".join(deltas) == dict(events)["text"]
    return dict(events)["done"] | {
        "deltas": deltas,
        "answer": dict(events)["text"],
        "cart": dict(events).get("cart"),
        "tools": [d["name"] for k, d in events if k == "tool"],
    }


async def test_cuisines_and_recommendation_controls(api):
    await signup(api, 500)
    menu = (await api.get("/api/menu", params={"cuisine": "South Indian"})).json()
    assert menu["cuisines"] == ["North Indian", "South Indian"]
    assert {r["cuisine"] for r in menu["restaurants"]} == {"South Indian"}
    empty = (
        await api.get("/api/menu", params={"cuisine": "South Indian", "max_eta_min": 1})
    ).json()
    assert not empty["restaurants"] and empty["cuisines"] == menu["cuisines"]
    options = (await send(api, "show menu"))["options"]
    item = next(d for d in options if d["price_inr"] <= 250)
    assert item["cuisine"] in menu["cuisines"] and item["rating"] > 0
    assert "allergens" in item

    async def select_card(dish, quantity):
        return await api.post(
            "/api/chat",
            headers=HEADERS,
            json={
                "message_id": str(uuid4()),
                "text": "Add " + dish,
                "option_quantity": quantity,
                "expected_cart_version": 0,
            },
        )

    assert (await select_card("missing", 1)).status_code == 409
    assert (await select_card(item["dish_id"], 0)).status_code == 422
    assert (await select_card(item["dish_id"], 2)).status_code == 200
    saved = (await api.get("/api/chat")).json()
    assert saved["cart"]["items"][0]["quantity"] == 2
    assert saved["preview"]["total_inr"] == 2 * item["price_inr"]
    assert not saved["order"]
    assert (await select_card(item["dish_id"], 2)).status_code == 409


async def test_menu_respects_chat_limits_and_cart_version(api):
    await signup(api, 500)
    await send(api, "show vegetarian meals without dairy under 200")
    menu = (await api.get("/api/menu")).raise_for_status().json()
    assert menu["limits"]["under_inr"] == 200
    assert "dairy" in menu["limits"]["allergens"]
    ids = {d["dish_id"] for r in menu["restaurants"] for d in r["dishes"]}
    assert "d1" not in ids and "d3" in ids

    async def add(dish, version, quantity=1):
        return await api.post(
            "/api/cart",
            headers=HEADERS,
            json={
                "dish_id": dish,
                "expected_cart_version": version,
                "quantity": quantity,
            },
        )

    assert (await add("d1", 0)).json()["code"] == "ALLERGEN_CONFLICT"
    assert (await add("d3", 0, 2)).json()["code"] == "BUDGET_EXCEEDED"
    assert (await add("d3", 0)).json()["total_inr"] == 120
    assert (await add("d3", 0)).json()["code"] == "CART_VERSION_MISMATCH"
    assert (await add("d6", 1)).json()["code"] == "DIFFERENT_RESTAURANT"
    saved = (await api.get("/api/chat")).json()
    assert saved["cart"]["total_inr"] == 120 and not saved["options"]
    assert saved["cart_allergens"]["d3"] == []


async def test_missing_group_order_requires_opt_in_and_preserves_quantity(api):
    await signup(api, 400)
    missing = await send(api, "order two pizza")
    assert "show alternatives" in missing["answer"].lower()
    assert "200" in missing["answer"]
    assert not missing["cart"]["items"] and not missing["preview"]
    options = await send(api, "show alternatives")
    assert options["options"] and not options["cart"]["items"]
    assert all(d["quantity"] == 2 and d["price_inr"] <= 200 for d in options["options"])
    selected = await send(api, "add " + options["options"][0]["dish_id"])
    assert selected["preview"]["items"][0]["quantity"] == 2
    assert selected["preview"]["total_inr"] <= 400


async def test_unsatisfiable_group_budget_does_not_offer_empty_choices(api):
    await signup(api, 400)
    result = await send(api, "order 10 paneer biryanis")
    assert "40 each" in result["answer"]
    assert "show alternatives" not in result["answer"]
    assert not result["preview"] and not result["cart"]["items"]


async def test_missing_dish_and_availability_followup(api):
    await signup(api)
    missing = await send(api, "order one pizza")
    assert "pizza" in missing["answer"].lower() and missing["options"]
    assert not missing["cart"]["items"] and not missing["preview"]
    available = await send(api, "what dish is avaibl")
    assert available["outcome"] == "options" and available["options"]
    assert all(
        o["veg_class"] == "veg" and o["price_inr"] <= 300 for o in available["options"]
    )
    assert not available["cart"]["items"]
    added = await send(api, "add " + available["options"][0]["dish_id"])
    assert added["preview"]["items"][0]["dish_id"] == available["options"][0]["dish_id"]


async def test_reload_edit_decline_and_isolation(api):
    await signup(api, 500)
    a = await send(api, "Order spicy veg under ₹300 in 30 minutes, no peanuts")
    assert a["preview"]["total_inr"] == 180, a
    b = (await api.get("/api/chat")).json()
    assert len(a["deltas"]) > 1 and b["turns"][0]["answer"] == "".join(a["deltas"])
    assert b["preview"] == a["preview"] and len(b["turns"]) == 1
    assert "confirmation_id" not in b["preview"]
    c = await send(api, "yes, but make it two", b["preview"]["approval"])
    assert c["outcome"] == "blocked" and c["cart"]["total_inr"] == 180
    assert "place_order" not in c["tools"] and c["preview"] is None
    d = await send(api, "yes, but swap the paneer for something milder")
    assert d["preview"]["items"][0]["dish_id"] == "d3", d
    e = await send(api, "make it two")
    assert e["preview"]["total_inr"] == 240
    assert e["preview"]["constraints"] == {
        "under_inr": 300,
        "budget": None,
        "diet": "veg",
        "max_eta_min": 30,
        "allergens": ["peanut"],
    }
    key = e["preview"]["approval"]
    assert (await send(api, "no", key))["outcome"] == "declined"
    assert (await send(api, "yes"))["outcome"] == "blocked"
    async with Session() as db:
        assert not await db.scalar(
            select(func.count()).select_from(Token).where(Token.kind == "genie")
        )
        assert not await db.scalar(
            select(Preview).where(
                Preview.user_id
                == select(Token.user_id)
                .where(Token.digest == digest(api.cookies[COOKIE]))
                .scalar_subquery(),
                Preview.state == "active",
            )
        )
    await signup(api)
    fresh = (await api.get("/api/chat")).json()
    assert not fresh["turns"] and not fresh["cart"]["items"]
    await send(api, "yes", key, status=409)


async def test_distinct_approvals_duplicate_message_and_cancel(api):
    await signup(api, 3500)
    a = await send(api, "order 12 kadai paneer")
    assert a["preview"]["total_inr"] == 2160, a
    key = a["preview"]["approval"]
    mid = str(uuid4())
    b = await send(api, "yes", key, mid)
    assert b["outcome"] == "second" and b["preview"]["stage"] == 2
    second = b["preview"]["approval"]
    assert second != key
    await send(api, "yes", second, mid, status=409)
    await send(api, "yes", key, status=409)
    async with Session() as db:
        before = await db.scalar(select(func.count()).select_from(Order))
    placed = await send(api, "haan, confirm", second)
    assert placed["outcome"] == "placed" and not placed["cart"]["items"]
    assert (await send(api, "track"))["order"]["status"] == "PLACED"
    assert (await send(api, "cancel order"))["order"]["status"] == "CANCELLED"
    async with Session() as db:
        assert await db.scalar(select(func.count()).select_from(Order)) == before + 1


async def test_options_ambiguous_edit_and_expiry(api, monkeypatch):
    await signup(api, 500)
    a = await send(api, "find paneer")
    assert a["outcome"] == "options" and not a["cart"]["items"]
    await send(api, "add d1")
    await send(api, "add jeera rice")
    b = await send(api, "make it two")
    assert b["outcome"] == "clarify" and len(b["cart"]["items"]) == 2, b
    c = await send(api, "rice")
    assert c["preview"]["total_inr"] == 420
    later = commerce.now() + timedelta(minutes=6)
    monkeypatch.setattr(commerce, "now", lambda: later)
    d = await send(api, "yes", c["preview"]["approval"])
    assert d["outcome"] == "blocked" and d["preview"] is None
    assert (await send(api, "remove d1"))["preview"]["total_inr"] == 240


async def test_model_is_scoped_and_cannot_place(api, monkeypatch):
    await signup(api)
    monkeypatch.setattr(settings, "genie_model", "test-model")
    called = []

    async def mock_post(self, url, **kwargs):
        body = kwargs["json"]
        assert "Test street" not in str(body) and "cookie" not in str(body)
        assert len(body["tools"]) == 1
        name = "place_order" if called else "propose_change"
        called.append(name)
        fn = {
            "name": name,
            "arguments": json.dumps({"action": "add", "query": "paneer"}),
        }
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"tool_calls": [{"function": fn}]}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    # Send the outer request with .request to exercise the real ASGI app.
    monkeypatch.setattr(api, "post", lambda path, **kw: api.request("POST", path, **kw))
    a = await send(api, "order paneer under 300")
    assert a["preview"]["constraints"]["under_inr"] == 300
    b = await send(api, "yes but change it", a["preview"]["approval"])
    assert b["outcome"] == "error" and b["tools"] == ["view_cart"]
    assert called == ["propose_change", "place_order"]


async def test_my_orders_history(api, monkeypatch):
    assert (await api.get("/api/orders")).status_code == 401
    await signup(api, 500)
    assert (await api.get("/api/orders")).json()["orders"] == []
    ids = []
    for _ in range(2):
        quote = (await send(api, "order kadai paneer"))["preview"]
        result = await send(api, "yes", quote["approval"])
        ids.append(result["order"]["order_id"])
    response = await api.get("/api/orders?status=active&limit=1")
    assert response.headers["cache-control"] == "no-store"
    page = response.json()
    assert page["has_more"] and page["orders"][0]["order_id"] == ids[1]
    assert "address" not in response.text
    assert page["orders"][0]["restaurant"] == "Tadka House"
    assert page["orders"][0]["items"][0]["name"] == "Kadai Paneer"
    older = (await api.get("/api/orders?limit=1&offset=1")).json()
    assert not older["has_more"] and older["orders"][0]["order_id"] == ids[0]
    path = f"/api/orders/{ids[1]}/cancel"
    assert (await api.post(path, headers=HEADERS)).json()["status"] == "CANCELLED"
    assert (await api.get("/api/orders?status=cancelled")).json()["orders"][0][
        "order_id"
    ] == ids[1]
    later = commerce.now() + timedelta(hours=1)
    monkeypatch.setattr(commerce, "now", lambda: later)
    assert not (await api.get("/api/orders?status=active")).json()["orders"]
    delivered = (await api.get("/api/orders?status=delivered")).json()["orders"]
    assert len(delivered) == 1 and delivered[0]["order_id"] == ids[0]
    assert len(delivered[0]["timeline"]) == 5
    assert (
        await api.post(f"/api/orders/{ids[0]}/cancel", headers=HEADERS)
    ).status_code == 409
    await api.post("/api/auth/logout", headers=HEADERS)
    await signup(api)
    assert not (await api.get("/api/orders")).json()["orders"]
    assert (await api.post(path, headers=HEADERS)).status_code == 404


async def test_delivered_meal_rechecks_every_line_and_owned_events(api, monkeypatch):
    await signup(api, 500)
    await send(api, "order kadai paneer")
    quote = (await send(api, "add jeera rice"))["preview"]
    placed = await send(api, "yes", quote["approval"])
    order_id = placed["order"]["order_id"]
    path = f"/api/orders/{order_id}/events"
    assert (await api.get("/api/chat")).json()["has_deliveries"] is False
    assert (await send(api, "my usual"))["outcome"] == "clarify"
    later = commerce.now() + timedelta(hours=2)
    monkeypatch.setattr(commerce, "now", lambda: later)
    stream = await api.get(path, headers={"Last-Event-ID": "PLACED-14"})
    assert (await api.get("/api/chat")).json()["has_deliveries"] is True
    assert (
        stream.status_code == 200
        and "text/event-stream" in stream.headers["content-type"]
    )
    receipt = json.loads(stream.text.split("data: ")[1])
    assert receipt["status"] == "DELIVERED" and len(receipt["timeline"]) == 5
    assert "address" not in stream.text
    change = await api.patch(
        "/api/profile", headers=HEADERS, json={"allergens": ["milk"]}
    )
    change.raise_for_status()
    invalid = await send(api, "review my usual")
    assert invalid["outcome"] == "refused" and not invalid["cart"]["items"]
    (
        await api.patch(
            "/api/profile", headers=HEADERS, json={"allergens": [], "budget": 250}
        )
    ).raise_for_status()
    assert (await send(api, "my usual"))["outcome"] == "refused"
    (
        await api.patch("/api/profile", headers=HEADERS, json={"budget": 500})
    ).raise_for_status()
    repeat = await send(api, "review my usual")
    assert repeat["preview"]["items"] == quote["items"]
    assert repeat["tools"] == ["view_cart", "add_to_cart", "preview_order"]
    assert repeat["preview"]["approval"] != quote["approval"]
    await api.post("/api/auth/logout", headers=HEADERS)
    assert (await api.get(path)).status_code == 401
    await signup(api, 500)
    assert (await api.get(path)).status_code == 404
    assert (await send(api, "my usual"))["outcome"] == "clarify"
    other = await api.post(
        "/api/cart", headers=HEADERS, json={"dish_id": "d1", "reorder_id": order_id}
    )
    assert other.status_code == 404


async def test_cancelled_meals_never_repeated(api, monkeypatch):
    await signup(api)
    preview = (await send(api, "order paneer"))["preview"]
    order = (await send(api, "yes", preview["approval"]))["order"]
    await send(api, "cancel order")
    later = commerce.now() + timedelta(hours=2)
    monkeypatch.setattr(commerce, "now", lambda: later)
    assert (await send(api, "my usual"))["outcome"] == "clarify"
    stream = await api.get(f"/api/orders/{order['order_id']}/events")
    assert "id: CANCELLED-0" in stream.text
    assert (await api.get("/api/chat")).json()["has_deliveries"] is False


async def test_hinglish_sequence(api):
    await signup(api, 500)
    meal = await send(
        api, "₹300 ke andar teekha veg chahiye, moongphali bilkul nahi, 30 minute mein."
    )
    quote = meal["preview"]
    assert quote and quote["total_inr"] == 180
    assert quote["constraints"]["under_inr"] == 300
    assert quote["constraints"]["allergens"] == ["peanut"]
    assert quote["constraints"]["max_eta_min"] == 30
    edit = await send(api, "haan, lekin do kar do", quote["approval"])
    assert edit["outcome"] == "blocked" and "place_order" not in edit["tools"]
    assert edit["cart"]["total_inr"] == 180 and not edit["preview"]
    swap = await send(api, "paneer ki jagah jeera rice kar do")
    assert swap["preview"]["total_inr"] == 120
    two = await send(api, "isko do kar do")
    assert two["preview"]["total_inr"] == 240
    no = await send(api, "nahi, rehne do", two["preview"]["approval"])
    assert no["outcome"] == "declined" and not no["preview"]
    assert (await send(api, "haan"))["outcome"] == "blocked"
    fresh = await send(api, "preview dikhao")
    uncertain = await send(api, "haan?", fresh["preview"]["approval"])
    assert "place_order" not in uncertain["tools"] and not uncertain["order"]
    fresh = await send(api, "preview dikhao")
    assert (await send(api, "haan, confirm kar do", fresh["preview"]["approval"]))[
        "outcome"
    ] == "placed"
    assert (await send(api, "mera order kahan hai"))["outcome"] == "status"
    assert (await send(api, "order cancel kar do"))["order"]["status"] == "CANCELLED"


async def test_readable_cart_history(api):
    await signup(api, 300)
    await api.post("/api/cart", headers=HEADERS, json={"dish_id": "d3"})
    await send(api, "Set d3 to 2")
    blocked = await send(api, "Set d3 to 3")
    assert blocked["outcome"] == "blocked"
    removed = await send(api, "Set d3 to 0")
    history = (await api.get("/api/chat")).json()
    assert [t["text"] for t in history["turns"]] == [
        "Change Jeera Rice quantity to 2",
        "Change Jeera Rice quantity to 3",
        "Remove Jeera Rice",
    ]
    assert removed["answer"] == "Jeera Rice removed. Your cart is empty."
    assert not history["cart"]["items"]


async def test_stale_genie_control_preserves_new_cart(api):
    await signup(api, 500)
    cart = await api.post(
        "/api/cart", headers=HEADERS, json={"dish_id": "d3", "quantity": 2}
    )
    assert cart.json()["cart_version"] == 1
    rejected = await api.post(
        "/api/chat",
        headers=HEADERS,
        json={
            "message_id": str(uuid4()),
            "text": "Set d3 to 0",
            "expected_cart_version": 0,
        },
    )
    assert rejected.status_code == 409
    history = (await api.get("/api/chat")).json()
    assert history["cart"]["items"][0]["quantity"] == 2
    assert not history["turns"] and not history["busy"]


async def test_stale_cancel_does_not_cancel_a_newer_order(api):
    await signup(api, 500)
    await api.post("/api/cart", headers=HEADERS, json={"dish_id": "d3"})
    quote = (await send(api, "Preview order"))["preview"]
    placed = await send(api, "Yes", quote["approval"])
    assert placed["order"]["status"] == "PLACED"
    stale = await api.post(
        "/api/chat",
        headers=HEADERS,
        json={
            "message_id": str(uuid4()),
            "text": "Cancel order",
            "expected_order_id": str(uuid4()),
        },
    )
    assert stale.status_code == 409
    assert (await send(api, "Track order"))["order"]["status"] == "PLACED"
