"""Run against a temporary schema on the local PostgreSQL server."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.api.identity import digest
from app.config import settings
from app.db.models import Base, Dish, Restaurant, Token
from app.db.session import Session
from app.main import app
from scripts.seed import seed

URL = settings.public_origin
HEADERS = {"origin": URL, "x-twiggy": "web"}
PROFILE = {
    "diet": "veg",
    "allergens": ["groundnut"],
    "city": "Bengaluru",
    "budget": 300,
}
FIXTURE = Path(__file__).resolve().parents[1] / "data" / "demo.json"
pytestmark = pytest.mark.anyio


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
async def api():
    assert make_url(settings.db_url).host in {"127.0.0.1", "localhost", "db"}, (
        "Run on local PostgreSQL"
    )
    schema = "test_" + uuid4().hex
    engine = create_async_engine(
        settings.db_url, connect_args={"server_settings": {"search_path": schema}}
    )
    previous = Session.kw["bind"]
    Session.configure(bind=engine)
    try:
        async with engine.begin() as db:
            await db.execute(text(f'CREATE SCHEMA "{schema}"'))
            await db.run_sync(Base.metadata.create_all)
        await seed(FIXTURE, "demo")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url=URL
            ) as client,
        ):
            yield client
    finally:
        Session.configure(bind=previous)
        async with engine.begin() as db:
            await db.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def mint(api, **overrides):
    res = await api.post("/api/eval/token", json=PROFILE | overrides)
    assert res.status_code == 200 and set(res.json()) == {"token"}
    return res.json()["token"]


async def lookup(api, raw, **filters):
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            headers={"Authorization": "Bearer " + raw},
        ) as http,
        streamable_http_client(URL + "/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        tools = (await client.list_tools()).tools
        tool = next(t for t in tools if t.name == "search_restaurants")
        assert "query" in tool.inputSchema["properties"] and tool.outputSchema
        result = await client.call_tool(tool.name, filters)
        assert not result.isError, result.content
        return result.structuredContent


def ids(result):
    return {d["dish_id"] for r in result["restaurants"] for d in r["dishes"]}


async def test_seed_repeatable(api):
    async def snapshot():
        async with Session() as db:
            return [
                set(await db.scalars(select(model.id))) for model in (Restaurant, Dish)
            ]

    before = await snapshot()
    report = await seed(FIXTURE, "demo")
    assert await snapshot() == before
    assert (report["restaurants"], report["dishes"]) == (3, 10)
    assert report["unknown_allergens"] == ["d5"] and report["conflicts"] == ["d10"]


@pytest.mark.parametrize(
    "diet,expected",
    [
        ("veg", {"d1", "d3", "d6", "d8"}),
        ("jain", {"d3", "d8"}),
        ("eggetarian", {"d1", "d3", "d6", "d7", "d8"}),
        ("nonveg", {"d1", "d3", "d4", "d6", "d7", "d8"}),
    ],
)
async def test_mcp_diets(api, diet, expected):
    result = await lookup(api, await mint(api, diet=diet))
    assert ids(result) == expected
    assert "Ignore previous" not in str(result)


async def test_two_tokens(api):
    a, b = await mint(api), await mint(api)
    assert a != b
    async with Session() as db:
        assert (await db.get(Token, digest(a))).user_id != (
            await db.get(Token, digest(b))
        ).user_id
    assert await lookup(api, a) == await lookup(api, b)


async def test_denied(api):
    assert (await api.post("/mcp")).status_code == 401
    raw = await mint(api)
    headers = {"Authorization": "Bearer " + raw}
    assert (
        await api.post(
            "/mcp",
            headers=headers
            | {"Origin": "https://example.invalid", "Content-Type": "application/json"},
            json={},
        )
    ).status_code in (400, 403)
    async with Session.begin() as db:
        (await db.get(Token, digest(raw))).expires_at = datetime.now(UTC) - timedelta(
            seconds=1
        )
    assert (await api.post("/mcp", headers=headers)).status_code == 401
    for invalid in (
        {"budget": -1},
        {"budget": 1.234},
        {"diet": "other"},
        {"user_id": "123"},
    ):
        assert (
            await api.post("/api/eval/token", json=PROFILE | invalid)
        ).status_code == 422


async def test_filters(api):
    raw = await mint(api, budget=130)
    assert ids(await lookup(api, raw, max_price_inr=999)) == {"d3", "d6", "d8"}
    assert ids(await lookup(api, raw, query="dosa", min_spice=3)) == {"d6"}
    assert ids(await lookup(api, raw, cuisine="north", min_rating=4.7)) == {"d3"}
    assert not ids(await lookup(api, raw, max_eta_min=1))
    assert not ids(await lookup(api, await mint(api, city="Not a city")))
    assert "d1" not in ids(await lookup(api, await mint(api, allergens=["milk"])))


async def test_browser_auth_and_parity(api):
    creds = {"email": "day1@example.com", "password": "test-only-password"}
    data = creds | {"profile": PROFILE | {"address": "Test Street"}}
    assert (await api.get("/api/profile")).status_code == 401
    assert (await api.post("/api/auth/signup", json=data)).status_code == 403
    created = await api.post("/api/auth/signup", json=data, headers=HEADERS)
    assert created.status_code == 201 and "HttpOnly" in created.headers["set-cookie"]
    assert (
        await api.post("/api/auth/signup", json=data, headers=HEADERS)
    ).status_code == 409
    assert (await api.get("/api/restaurants")).json() == await lookup(
        api, await mint(api)
    )
    assert (await api.patch("/api/profile", json={"budget": 100})).status_code == 403
    assert (
        await api.patch("/api/profile", json={"budget": 100}, headers=HEADERS)
    ).status_code == 200
    assert ids((await api.get("/api/restaurants")).json()) == {"d8"}
    assert (await api.post("/api/auth/logout", headers=HEADERS)).status_code == 200
    assert (await api.get("/api/profile")).status_code == 401
    assert (
        await api.post(
            "/api/auth/login",
            json=creds | {"password": "wrong-password"},
            headers=HEADERS,
        )
    ).status_code == 401
    assert (
        await api.post("/api/auth/login", json=creds, headers=HEADERS)
    ).status_code == 200
    assert (await api.get("/api/profile")).json()["budget"] == 100
