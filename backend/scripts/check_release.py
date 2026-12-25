"""Exercise an owned Twiggy origin over HTTP. Creates and cancels two simulated orders."""

import argparse
import asyncio
import json
from time import monotonic
from uuid import uuid4

import httpx

from scripts.check_tracking import BASE, HEADERS, chat, signup, snapshot
from scripts.mcp_checks import EXPECTED, call, connect


async def prepare(client, live=False):
    frames = []
    state = None
    deltas = []
    text = "Order something vegetarian under ₹500" if live else "show menu"
    start = monotonic()
    async with client.stream(
        "POST", "/api/chat", json={"text": text, "message_id": str(uuid4())}
    ) as response:
        response.raise_for_status()
        assert response.headers["content-type"].startswith("text/event-stream")
        async for line in response.aiter_lines():
            if line.startswith("event: "):
                frames.append((line[7:], round(1000 * (monotonic() - start), 2)))
            elif line.startswith("data: "):
                kind = frames[-1][0]
                if kind == "delta":
                    deltas.append(json.loads(line[6:]))
                elif kind == "text":
                    assert len(deltas) > 1 and "".join(deltas) == json.loads(line[6:])
                elif kind == "done":
                    state = json.loads(line[6:])
    kinds = [kind for kind, _ in frames]
    assert kinds[:2] == ["tool", "cart"] and kinds[-2:] == ["text", "done"], kinds
    if frames[-1][1] - frames[0][1] < 1:
        raise RuntimeError(
            "Chat events arrived together. Check proxy buffering and retry."
        )
    assert state and state["outcome"] == ("preview" if live else "options"), (
        "Check open restaurants"
    )
    if live:
        assert state["usage"].get("reply_stream_complete"), "Provider stream fell back"
        times = [ms for kind, ms in frames if kind == "delta"]
        assert times[-1] - times[0] >= 1, "Reply deltas arrived together"
    saved = (await client.get("/api/chat")).raise_for_status().json()
    assert saved["turns"][-1]["answer"] == "".join(deltas)
    if live:
        preview = state["preview"]
        assert preview == saved["preview"] and preview["total_inr"] < 500
    else:
        preview = (await chat(client, "add " + state["options"][0]["dish_id"]))[
            "preview"
        ]
    return preview, frames, state["usage"]


async def tracking(client, other, preview):
    assert preview and preview["total_inr"] <= 2000
    placed = await chat(client, "yes", preview)
    assert placed["outcome"] == "placed"
    path = f"/api/orders/{placed['order']['order_id']}/events"
    async with other.stream("GET", path) as denied:
        assert denied.status_code == 404
    marker, before = await snapshot(client, path)
    assert marker and before["order_id"] == placed["order"]["order_id"]
    updates = []
    async with (
        asyncio.timeout(15),
        client.stream("GET", path, headers={"Last-Event-ID": marker}) as response,
    ):
        response.raise_for_status()
        assert response.headers["content-type"].startswith("text/event-stream")
        async for line in response.aiter_lines():
            if not line.startswith("data: "):
                continue
            order = json.loads(line[6:])
            assert order["order_id"] == before["order_id"]
            assert order["timeline"][: len(before["timeline"])] == before["timeline"]
            updates.append(order["status"])
            if len(updates) == 1:
                assert order["status"] not in {"CANCELLED", "DELIVERED"}
                assert (await chat(client, "cancel order"))["order"][
                    "status"
                ] == "CANCELLED"
    assert len(updates) >= 2 and updates[-1] == "CANCELLED"
    return updates


async def external(client, origin):
    assert (await client.post("/mcp")).status_code == 401
    profile = {
        "city": "Bengaluru",
        "budget": 2000,
        "diet": "veg",
        "allergens": ["peanut"],
    }
    response = await client.post("/api/eval/token", json=profile)
    token = response.raise_for_status().json()["token"]
    async with connect(token, origin) as sdk:
        tools = (await sdk.list_tools()).tools
        assert len(tools) == 8 and {t.name for t in tools} == EXPECTED
        assert all(t.inputSchema and t.outputSchema for t in tools)
        search = await call(sdk, "search_restaurants")
        assert search["dataset"] == "official"
        restaurant = search["restaurants"][0]
        items = await call(sdk, "get_menu", restaurant_id=restaurant["restaurant_id"])
        dish = next(d["dish_id"] for d in items["dishes"] if d["price_inr"] <= 1000)
        await call(sdk, "add_to_cart", dish_id=dish)
        stale = await call(sdk, "preview_order")
        await call(sdk, "add_to_cart", dish_id=dish)
        await call(
            sdk,
            "place_order",
            "CONFIRMATION_STALE",
            confirmation_id=stale["confirmation_id"],
        )
        assert (await call(sdk, "view_cart"))["items"]
        quote = await call(sdk, "preview_order")
        assert quote["total_inr"] <= 2000
        order = await call(sdk, "place_order", confirmation_id=quote["confirmation_id"])
        oid = order["order_id"]
        assert (await call(sdk, "track_order", order_id=oid))["order_id"] == oid
        assert (await call(sdk, "cancel_order", order_id=oid))["status"] == "CANCELLED"
        return sorted(EXPECTED)


async def run(origin, live=False):
    url = httpx.URL(origin)
    if origin != BASE and (
        url.scheme != "https"
        or not url.host
        or url.userinfo
        or url.raw_path != b"/"
        or url.fragment
    ):
        raise ValueError("Use an HTTPS origin without credentials, query or path")
    config = {
        "base_url": origin,
        "headers": {**HEADERS, "Origin": origin},
        "trust_env": False,
        "timeout": 20,
    }
    async with (
        httpx.AsyncClient(**config) as client,
        httpx.AsyncClient(**config) as other,
    ):
        for path in ("/", "/healthz", "/readyz"):
            (await client.get(path)).raise_for_status()
        await signup(client)
        await signup(other)
        try:
            state = (await client.get("/api/chat")).raise_for_status().json()
            assert not state["eval_menu_time_ist"] and state["model"] != "Local rules"
            preview, frames, usage = await prepare(client, live)
            updates = await tracking(client, other, preview)
            tools = await external(other, origin)
            return {
                "origin": origin,
                "model": state["model"],
                "chat_events_ms": frames,
                "usage": usage,
                "resumed_order_events": updates,
                "cross_user_http": 404,
                "mcp_tools": tools,
                "stale_confirmation_rejected": True,
            }
        finally:
            for user in (client, other):
                await user.post("/api/auth/logout")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", default=BASE)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Make billable model requests and verify incremental reply delivery",
    )
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Run without Python optimization to enable checks")
    print(json.dumps(asyncio.run(run(args.origin.rstrip("/"), args.live)), indent=2))
