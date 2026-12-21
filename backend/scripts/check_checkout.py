"""Local-only evidence from real MCP clients and the matching Compose database."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select, text

from app.api.identity import digest
from app.db.models import Order, Token
from app.db.session import engine

ORIGIN = "http://127.0.0.1:8010"
EXPECTED = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


@asynccontextmanager
async def connect(raw):
    async with (
        httpx.AsyncClient(
            headers={"Authorization": "Bearer " + raw}, trust_env=False
        ) as http,
        streamable_http_client(ORIGIN + "/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        yield client


async def call(client, tool, error=None, **data):
    response = await client.call_tool(tool, data)
    result = response.structuredContent
    if response.isError != (error is not None) or (
        error and result.get("code") != error
    ):
        raise RuntimeError(
            f"{tool} failed the check, code {(result or {}).get('code')}"
        )
    return result


async def check_database(tokens, confirmation, order_id):
    # Check independent of the agent and of any owner predicates in the services.
    async with engine.connect() as conn:
        async with conn.begin():
            owners = [
                await conn.scalar(
                    select(Token.user_id).where(Token.digest == digest(t))
                )
                for t in tokens
            ]
            assert all(owners) and owners[0] != owners[1]
            count = await conn.scalar(
                select(func.count())
                .select_from(Order)
                .where(Order.preview_id == UUID(confirmation))
            )
            assert count == 1
        results = []
        for user_id in [owners[0], owners[1], None]:
            async with conn.begin():
                await conn.execute(text("SET LOCAL ROLE twiggy_commerce"))
                if user_id:
                    await conn.execute(
                        text("SELECT set_config('twiggy.user_id', :uid, true)"),
                        {"uid": str(user_id)},
                    )
                counts = (
                    await conn.execute(
                        text("""
                    SELECT (SELECT count(*) FROM orders WHERE id=:oid),
                           (SELECT count(*) FROM order_items WHERE order_id=:oid),
                           (SELECT count(*) FROM order_previews WHERE id=:cid),
                           (SELECT count(*) FROM carts WHERE user_id=:owner),
                           (SELECT count(*) FROM cart_items WHERE user_id=:owner)
                """),
                        {
                            "oid": UUID(order_id),
                            "cid": UUID(confirmation),
                            "owner": owners[0],
                        },
                    )
                ).one()
                results.append(list(counts))
        assert results == [[1, 2, 1, 1, 1], [0] * 5, [0] * 5], results
        return {
            "orders_for_preview": count,
            "tables": [
                "orders",
                "order_items",
                "order_previews",
                "carts",
                "cart_items",
            ],
            "rows_on_reused_connection": {
                "owner": results[0],
                "different_user": results[1],
                "unset_user": results[2],
            },
        }


async def check():
    if engine.url.host not in ("localhost", "127.0.0.1") or engine.url.port != 55432:
        raise RuntimeError("Use the local Compose database on port 55432.")
    async with httpx.AsyncClient(base_url=ORIGIN, trust_env=False) as api:
        assert (await api.post("/mcp")).status_code == 401
        profile = {
            "city": "Bengaluru",
            "budget": 300,
            "diet": "veg",
            "allergens": ["peanut"],
        }
        tokens = [
            (await api.post("/api/eval/token", json=profile))
            .raise_for_status()
            .json()["token"]
            for _ in range(2)
        ]
        assert tokens[0] != tokens[1]
    async with (
        connect(tokens[0]) as a,
        connect(tokens[0]) as retry,
        connect(tokens[1]) as b,
    ):
        tools = (await a.list_tools()).tools
        assert len(tools) == 8 and {t.name for t in tools} == EXPECTED
        assert all(t.inputSchema and t.outputSchema for t in tools)
        search = await call(a, "search_restaurants", query="paneer")
        assert search["dataset"] == "demo"
        menu = await call(a, "get_menu", restaurant_id="r1")
        assert {d["dish_id"] for d in menu["dishes"]} == {"d1", "d3"}
        await call(a, "add_to_cart", "ALLERGEN_CONFLICT", dish_id="d2")
        await call(a, "add_to_cart", dish_id="d1")
        assert not (await call(b, "view_cart"))["items"]
        first = await call(a, "preview_order")
        await call(a, "add_to_cart", dish_id="d3")
        stale = await call(
            a,
            "place_order",
            "CONFIRMATION_STALE",
            confirmation_id=first["confirmation_id"],
        )
        second = await call(a, "preview_order")
        cid = second["confirmation_id"]
        await call(b, "place_order", "CONFIRMATION_INVALID", confirmation_id=cid)
        one, two = await asyncio.gather(
            *(call(client, "place_order", confirmation_id=cid) for client in (a, retry))
        )
        assert one == two and one["status"] == "PLACED" and one["total_inr"] == 300
        oid = one["order_id"]
        assert not (await call(a, "view_cart"))["items"]
        order = await call(a, "track_order", order_id=oid)
        assert len(order["items"]) == 2
        await call(b, "track_order", "NOT_FOUND", order_id=oid)
        await call(b, "cancel_order", "NOT_FOUND", order_id=oid)
        cancelled = await call(a, "cancel_order", order_id=oid)
        assert cancelled["status"] == "CANCELLED"
        await call(a, "add_to_cart", dish_id="d3")
        evidence = await check_database(tokens, cid, oid)
        await call(a, "add_to_cart", dish_id="d3", mode="remove")
        return {
            "time_utc": datetime.now(UTC).isoformat(),
            "origin": ORIGIN,
            "dataset": "demo",
            "typed_mcp_tools": sorted(t.name for t in tools),
            "steps": [
                {"preview_inr": first["total_inr"]},
                {"edit": "add Jeera Rice"},
                {"old_preview_refusal": stale["code"]},
                {"new_preview_inr": second["total_inr"], "items": second["items"]},
                {
                    "concurrent_submissions": 2,
                    "same_receipt": one == two,
                    "status": one["status"],
                },
                {
                    "tracked": order["status"],
                    "foreign_access": "NOT_FOUND",
                    "final_status": cancelled["status"],
                },
            ],
            "postgres": evidence,
        }


async def main():
    try:
        print(json.dumps(await check(), indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
