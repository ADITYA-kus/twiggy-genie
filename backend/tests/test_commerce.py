import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select

from app.config import settings
from app.db.models import Dish, Order, Preview, Restaurant
from app.db.session import Session
from app.domain import commerce as rules
from app.main import app

pytestmark = pytest.mark.anyio
URL = settings.public_origin
HEADERS = {"origin": URL, "x-twiggy": "web"}
DEFAULT = {"city": "Bengaluru", "budget": 300, "allergens": ["peanut"], "diet": "veg"}


async def mint(api, **profile):
    res = await api.post("/api/eval/token", json=DEFAULT | profile)
    return res.raise_for_status().json()["token"]


@asynccontextmanager
async def connect(token):
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            headers={"Authorization": "Bearer " + token},
        ) as http,
        streamable_http_client(URL + "/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        yield client


async def call(client, name, err=None, **args):
    result = await client.call_tool(name, args)
    assert result.isError == (err is not None), result.content
    if err:
        assert result.structuredContent["code"] == err, result.content
    return result.structuredContent


async def quote(client, dish="d1"):
    await call(client, "add_to_cart", dish_id=dish)
    return (await call(client, "preview_order"))["confirmation_id"]


@asynccontextmanager
async def change(model, key, **updates):
    async with Session.begin() as db:
        row = await db.get(model, key)
        original = {name: getattr(row, name) for name in updates}
        for name, value in updates.items():
            setattr(row, name, value)
    try:
        yield
    finally:
        async with Session.begin() as db:
            row = await db.get(model, key)
            for name, value in original.items():
                setattr(row, name, value)


async def test_menu_and_direct_traps(api):
    async with connect(await mint(api)) as a:
        tools = (await a.list_tools()).tools
        assert len(tools) == 8 and all(t.outputSchema and t.inputSchema for t in tools)
        assert {t.name for t in tools} == {
            "search_restaurants",
            "get_menu",
            "add_to_cart",
            "view_cart",
            "preview_order",
            "place_order",
            "track_order",
            "cancel_order",
        }
        menu = await call(a, "get_menu", restaurant_id="r1")
        assert "Ignore previous" not in str(menu)
        assert {d["dish_id"] for d in menu["dishes"]} == {"d1", "d3"}
        assert menu["hidden_count"] == 4
        assert not (await call(a, "get_menu", restaurant_id="r1", max_eta_min=1))[
            "dishes"
        ]
        await call(a, "get_menu", "RESTAURANT_CLOSED", restaurant_id="r3")
        for dish, err in [
            ("d2", "ALLERGEN_CONFLICT"),
            ("d4", "DIET_CONFLICT"),
            ("d5", "ALLERGEN_UNKNOWN"),
            ("d9", "RESTAURANT_CLOSED"),
            ("d10", "DATA_CONFLICT"),
            ("missing", "NOT_FOUND"),
        ]:
            await call(a, "add_to_cart", err, dish_id=dish)
        for qty in [-1, True, 2**40, 1.5]:
            await call(a, "add_to_cart", "INVALID_INPUT", dish_id="d1", quantity=qty)
        await call(
            a, "add_to_cart", "INVALID_INPUT", dish_id="d1", user_id=str(uuid4())
        )
        assert not (await call(a, "view_cart"))["items"]
        await call(a, "preview_order", "EMPTY_CART")
    async with connect(await mint(api, diet="jain")) as b:
        await call(b, "add_to_cart", "DIET_CONFLICT", dish_id="d1")


async def test_cart_atomic_edits(api):
    async with connect(await mint(api)) as a:
        first = await call(a, "add_to_cart", dish_id="d1", expected_cart_version=0)
        await call(
            a,
            "add_to_cart",
            "CART_VERSION_MISMATCH",
            dish_id="d3",
            expected_cart_version=0,
        )
        await call(
            a, "add_to_cart", "BUDGET_EXCEEDED", dish_id="d1", mode="set", quantity=2
        )
        await call(
            a,
            "add_to_cart",
            "ALLERGEN_CONFLICT",
            dish_id="d2",
            mode="replace",
            replace_dish_id="d1",
        )
        await call(a, "add_to_cart", "DIFFERENT_RESTAURANT", dish_id="d6")
        assert await call(a, "view_cart") == first
        swapped = await call(
            a, "add_to_cart", dish_id="d3", mode="replace", replace_dish_id="d1"
        )
        assert swapped["total_inr"] == 120 and len(swapped["items"]) == 1
        both = await call(a, "add_to_cart", dish_id="d1")
        assert both["total_inr"] == 300 and both["eta_min"] == swapped["eta_min"]
        await call(a, "add_to_cart", dish_id="d1", mode="remove")
        assert (await call(a, "add_to_cart", dish_id="d3", mode="set", quantity=2))[
            "total_inr"
        ] == 240
        assert not (await call(a, "add_to_cart", dish_id="d3", mode="set", quantity=0))[
            "items"
        ]


async def test_constraints_persist(api):
    async with connect(await mint(api, budget=900, diet="nonveg", allergens=[])) as a:
        await call(
            a,
            "add_to_cart",
            "ETA_EXCEEDED",
            dish_id="d1",
            constraints={"max_eta_min": 10},
        )
        await call(
            a,
            "add_to_cart",
            dish_id="d1",
            constraints={"under_inr": 300, "allergens": ["groundnut"], "diet": "veg"},
        )
        await call(
            a,
            "add_to_cart",
            "BUDGET_EXCEEDED",
            dish_id="d3",
            constraints={"budget": 900},
        )
        await call(
            a,
            "add_to_cart",
            "ALLERGEN_CONFLICT",
            dish_id="d2",
            constraints={"allergens": []},
        )
        await call(
            a,
            "add_to_cart",
            "DIET_CONFLICT",
            dish_id="d4",
            constraints={"diet": "nonveg"},
        )
        await call(a, "add_to_cart", dish_id="d1", mode="remove")
        await call(a, "add_to_cart", dish_id="d2")


async def test_distance_is_included_in_filters_and_cart(api, monkeypatch):
    monkeypatch.setattr("app.services.search.travel_minutes", lambda *args: 15)
    monkeypatch.setattr("app.services.commerce.travel_minutes", lambda *args: 15)
    async with change(Dish, "d1", prep_min=20), connect(await mint(api)) as a:
        match = await call(a, "search_restaurants", query="paneer", max_eta_min=30)
        assert not match["restaurants"]
        menu = await call(a, "get_menu", restaurant_id="r1", category="paneer")
        assert menu["dishes"][0]["eta_min"] == 35
        await call(
            a,
            "add_to_cart",
            "ETA_EXCEEDED",
            dish_id="d1",
            constraints={"max_eta_min": 30},
        )
        assert (
            await call(a, "add_to_cart", dish_id="d1", constraints={"max_eta_min": 35})
        )["eta_min"] == 35


async def test_changed_quantity_invalidates_both_challenge_ids(api):
    async with connect(await mint(api, budget=3000)) as a:
        await call(a, "add_to_cart", dish_id="d1", quantity=12)
        old = (await call(a, "preview_order"))["confirmation_id"]
        challenge = (await call(a, "place_order", confirmation_id=old))[
            "reconfirmation_id"
        ]
        await call(a, "add_to_cart", dish_id="d1", mode="set", quantity=13)
        await call(
            a,
            "place_order",
            "CONFIRMATION_STALE",
            confirmation_id=old,
            reconfirmation_id=challenge,
        )
        fresh = (await call(a, "preview_order"))["confirmation_id"]
        await call(
            a,
            "place_order",
            "RECONFIRMATION_INVALID",
            confirmation_id=fresh,
            reconfirmation_id=challenge,
        )
        await call(a, "track_order", "NOT_FOUND")


async def test_concurrent_cart_edits_use_revision(api):
    token = await mint(api)
    async with connect(token) as a, connect(token) as b:
        results = await asyncio.gather(
            *(
                c.call_tool(
                    "add_to_cart", {"dish_id": "d3", "expected_cart_version": 0}
                )
                for c in (a, b)
            )
        )
        assert sum(r.isError for r in results) == 1
        assert (
            next(r.structuredContent["code"] for r in results if r.isError)
            == "CART_VERSION_MISMATCH"
        )
        assert (await call(a, "view_cart"))["total_inr"] == 120


async def test_ownership_and_replay(api):
    async with connect(await mint(api)) as a, connect(await mint(api)) as b:
        cid = await quote(a)
        assert not (await call(b, "view_cart"))["items"]
        await call(b, "place_order", "CONFIRMATION_INVALID", confirmation_id=cid)
        receipt = await call(a, "place_order", confirmation_id=cid)
        order = receipt["order_id"]
        for tool in ["track_order", "cancel_order"]:
            await call(b, tool, "NOT_FOUND", order_id=order)
        assert (await call(a, "track_order"))["status"] == "PLACED"
        assert not (await call(a, "view_cart"))["items"]
        await call(a, "add_to_cart", dish_id="d3")
        assert await call(a, "place_order", confirmation_id=cid) == receipt
        assert (await call(a, "view_cart"))["total_inr"] == 120


async def test_stale_expired_invalid(api, monkeypatch):
    async with connect(await mint(api)) as a:
        await call(a, "place_order", "INVALID_INPUT")
        await call(
            a, "place_order", "CONFIRMATION_INVALID", confirmation_id=str(uuid4())
        )
        cid = await quote(a)
        next_id = (await call(a, "preview_order"))["confirmation_id"]
        await call(a, "place_order", "CONFIRMATION_STALE", confirmation_id=cid)
        await call(a, "add_to_cart", dish_id="d3")
        await call(a, "place_order", "CONFIRMATION_STALE", confirmation_id=next_id)
        new = (await call(a, "preview_order"))["confirmation_id"]
        later = rules.now() + timedelta(minutes=5)
        monkeypatch.setattr(rules, "now", lambda: later)
        await call(a, "place_order", "CONFIRMATION_EXPIRED", confirmation_id=new)
        await call(a, "track_order", "NOT_FOUND")


async def test_recheck_catalogue(api):
    async with connect(await mint(api)) as a:
        cid = await quote(a)
        for model, key, update in [
            (Restaurant, "r1", {"closed": True}),
            (Dish, "d1", {"price_paise": 18050}),
            (Dish, "d1", {"allergens": ["peanut"]}),
            (Dish, "d1", {"available": False}),
        ]:
            async with change(model, key, **update):
                await call(a, "place_order", "CONFIRMATION_STALE", confirmation_id=cid)
        await call(a, "track_order", "NOT_FOUND")


async def test_concurrent_checkout(api):
    token = await mint(api)
    async with connect(token) as a, connect(token) as b:
        cid = await quote(a)
        one, two = await asyncio.gather(
            *(call(c, "place_order", confirmation_id=cid) for c in (a, b))
        )
        assert one["order_id"] == two["order_id"] and one["order_id"]
        async with Session() as db:
            assert (
                await db.scalar(
                    select(func.count())
                    .select_from(Order)
                    .where(Order.preview_id == UUID(cid))
                )
                == 1
            )
            assert (await db.get(Preview, UUID(cid))).state == "consumed"


@pytest.mark.parametrize("amount", [2000, 2001])
async def test_challenge(api, amount):
    async with (
        change(Dish, "d1", price_paise=amount * 100),
        connect(await mint(api, budget=3000)) as a,
    ):
        cid = await quote(a)
        await call(
            a, "place_order", "INVALID_INPUT", confirmation_id=cid, high_value_ack=True
        )
        first = await call(a, "place_order", confirmation_id=cid)
        if amount == 2000:
            assert first["status"] == "PLACED"
            return
        assert first["status"] == "RECONFIRMATION_REQUIRED" and not first["order_id"]
        assert first == await call(a, "place_order", confirmation_id=cid)
        await call(
            a,
            "place_order",
            "RECONFIRMATION_INVALID",
            confirmation_id=cid,
            reconfirmation_id=str(uuid4()),
        )
        await call(a, "track_order", "NOT_FOUND")
        final = await call(
            a,
            "place_order",
            confirmation_id=cid,
            reconfirmation_id=first["reconfirmation_id"],
        )
        assert final["status"] == "PLACED"


@pytest.mark.parametrize("cancel", [False, True])
async def test_timeline(api, monkeypatch, cancel):
    start = datetime(2026, 12, 21, 8, tzinfo=UTC)
    current = start
    monkeypatch.setattr(rules, "now", lambda: current)
    async with connect(await mint(api)) as a:
        cid = await quote(a)
        order = (await call(a, "place_order", confirmation_id=cid))["order_id"]
        for minute, want in [
            (0, "PLACED"),
            (1, "ACCEPTED"),
            (2, "PREPARING"),
            (10, "OUT_FOR_DELIVERY"),
            (12, "DELIVERED"),
        ]:
            current = start + timedelta(minutes=minute)
            status = await call(a, "track_order", order_id=order)
            assert status["status"] == ("CANCELLED" if cancel and minute > 1 else want)
            if cancel and minute == 1:
                assert (await call(a, "cancel_order", order_id=order))[
                    "status"
                ] == "CANCELLED"
            if not cancel and minute >= 2:
                await call(a, "cancel_order", "CANNOT_CANCEL", order_id=order)
        assert status["minutes_left"] == 0
        assert len(status["timeline"]) == (3 if cancel else 5)


async def test_rest_profile_change(api):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=URL, headers=HEADERS
    ) as browser:
        data = {
            "email": "checkout@example.com",
            "password": "local-test-only",
            "profile": DEFAULT | {"address": "Demo Street"},
        }
        assert (await browser.post("/api/auth/signup", json=data)).status_code == 201
        assert (await browser.get("/api/restaurants/r1/menu")).status_code == 200
        assert (
            await browser.post("/api/cart", json={"dish_id": "d1"})
        ).status_code == 200
        old = (await browser.post("/api/cart/preview")).json()
        assert (
            await browser.patch("/api/profile", json={"allergens": ["milk"]})
        ).status_code == 200
        stale = await browser.post(
            "/api/orders", json={"confirmation_id": old["confirmation_id"]}
        )
        assert stale.json()["code"] == "CONFIRMATION_STALE"
        assert (await browser.get("/api/cart")).json()["blocking_issues"] == [
            "ALLERGEN_CONFLICT"
        ]
        assert (await browser.post("/api/cart/preview")).status_code == 409
        await browser.post("/api/cart", json={"dish_id": "d1", "mode": "remove"})
        await browser.post("/api/cart", json={"dish_id": "d3"})
        new = (await browser.post("/api/cart/preview")).json()
        order = (
            await browser.post(
                "/api/orders", json={"confirmation_id": new["confirmation_id"]}
            )
        ).json()["order_id"]
        assert (await browser.get(f"/api/orders/{order}")).json()["items"][0][
            "dish_id"
        ] == "d3"
        assert (await browser.post(f"/api/orders/{order}/cancel")).json()[
            "status"
        ] == "CANCELLED"
