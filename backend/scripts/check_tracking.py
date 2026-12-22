"""Local Docker smoke test. Run with --restart to restart just the app between reads."""

import argparse
import asyncio
import json
import secrets
from pathlib import Path
from uuid import uuid4

import httpx

BASE = "http://127.0.0.1:8010"
HEADERS = {"Origin": BASE, "X-Twiggy": "web"}


async def signup(client):
    res = await client.post(
        "/api/auth/signup",
        json={
            "email": f"{uuid4()}@example.com",
            "password": secrets.token_urlsafe(16),
            "profile": {
                "diet": "veg",
                "city": "Bengaluru",
                "allergens": ["peanut"],
                "address": "Test block",
                "budget": 4000,
            },
        },
    )
    res.raise_for_status()


async def chat(client, text, preview=None):
    response = await client.post(
        "/api/chat",
        json={
            "text": text,
            "message_id": str(uuid4()),
            "approval": preview["approval"] if preview else None,
        },
    )
    response.raise_for_status()
    return json.loads(response.text.split("event: done\ndata: ")[-1])


async def snapshot(client, path, marker=""):
    async with client.stream("GET", path, headers={"Last-Event-ID": marker}) as stream:
        stream.raise_for_status()
        assert stream.headers["content-type"].startswith("text/event-stream")
        async for line in stream.aiter_lines():
            if line.startswith("id: "):
                marker = line[4:]
            elif line.startswith("data: "):
                return marker, json.loads(line[6:])
    raise RuntimeError("No status snapshot")


async def restart_app():
    proc = await asyncio.create_subprocess_exec(
        "docker",
        "compose",
        "-f",
        "compose.yaml",
        "-f",
        "compose.official.yaml",
        "-f",
        "compose.eval.yaml",
        "restart",
        "app",
        cwd=Path(__file__).resolve().parents[2],
    )
    if await proc.wait():
        raise RuntimeError("Compose restart failed")
    async with httpx.AsyncClient(base_url=BASE, trust_env=False) as client:
        for _ in range(60):
            try:
                if (await client.get("/readyz")).is_success:
                    return
            except httpx.TransportError:
                pass
            await asyncio.sleep(1)
    raise RuntimeError("App did not recover")


async def run(restart):
    async with (
        httpx.AsyncClient(
            base_url=BASE, headers=HEADERS, trust_env=False, timeout=25
        ) as client,
        httpx.AsyncClient(
            base_url=BASE, headers=HEADERS, trust_env=False, timeout=25
        ) as other,
    ):
        await signup(client)
        await signup(other)
        menu = (await client.get("/api/restaurants")).raise_for_status().json()
        dish = menu["restaurants"][0]["dishes"][0]
        qty = int(2000 // dish["price_inr"]) + 1
        (
            await client.post(
                "/api/cart", json={"dish_id": dish["dish_id"], "quantity": qty}
            )
        ).raise_for_status()
        quote = (await chat(client, "preview"))["preview"]
        first = await chat(client, "yes", quote)
        assert first["outcome"] == "second" and not first["order"]
        assert first["preview"]["approval"] != quote["approval"]
        placed = await chat(client, "yes", first["preview"])
        assert placed["outcome"] == "placed"
        path = f"/api/orders/{placed['order']['order_id']}/events"
        marker, before = await snapshot(client, path)
        async with other.stream("GET", path) as stranger:
            denied = stranger.status_code
            assert denied == 404
        if restart:
            await restart_app()
        _, after = await snapshot(client, path, marker)
        assert after["order_id"] == before["order_id"]
        assert after["timeline"][: len(before["timeline"])] == before["timeline"]
        cancelled = await chat(client, "cancel order")
        assert cancelled["order"]["status"] == "CANCELLED"
        _, final = await snapshot(client, path)
        assert final["status"] == "CANCELLED"
        for user in (client, other):
            await user.post("/api/auth/logout")
        return {
            "dataset": menu["dataset"],
            "local_app_restarted": restart,
            "distinct_approvals": 2,
            "total_inr": quote["total_inr"],
            "initial": before["status"],
            "other_user_http": denied,
            "resumed": after["status"],
            "same_order": True,
            "terminal": final["status"],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--restart", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.dumps(asyncio.run(run(args.restart)), indent=2)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    print(result)
