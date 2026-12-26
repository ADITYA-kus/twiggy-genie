"""Observe one simulated delivery in real time and preview a repeat without placing it."""

import argparse
import asyncio
import json
import time

import httpx

from scripts.check_tracking import HEADERS, chat, signup, snapshot


async def check(origin):
    async with httpx.AsyncClient(
        base_url=origin,
        headers={**HEADERS, "Origin": origin},
        timeout=35,
        trust_env=False,
    ) as c:
        await signup(c)
        menu = (await c.get("/api/restaurants")).raise_for_status().json()
        dish = min(
            (
                d
                for r in menu["restaurants"]
                for d in r["dishes"]
                if d["price_inr"] <= 2000
            ),
            key=lambda d: d["eta_min"],
            default=None,
        )
        if dish is None:
            raise RuntimeError(
                "No eligible open menu. Retry during Bengaluru service hours."
            )
        print("ETA minutes", dish["eta_min"], flush=True)
        (
            await c.post("/api/cart", json={"dish_id": dish["dish_id"], "quantity": 1})
        ).raise_for_status()
        q = (await chat(c, "preview"))["preview"]
        start = time.monotonic()
        placed = await chat(c, "yes", q)
        assert placed["outcome"] == "placed"
        path = f"/api/orders/{placed['order']['order_id']}/events"
        marker, receipt = await snapshot(c, path)
        seen = [receipt["status"]]
        async with asyncio.timeout((dish["eta_min"] + 3) * 60):
            while seen[-1] != "DELIVERED":
                try:
                    async with c.stream(
                        "GET", path, headers={"Last-Event-ID": marker}
                    ) as stream:
                        stream.raise_for_status()
                        async for line in stream.aiter_lines():
                            if line.startswith("id: "):
                                marker = line[4:]
                            if line.startswith("data: "):
                                receipt = json.loads(line[6:])
                                if receipt["status"] != seen[-1]:
                                    seen.append(receipt["status"])
                                    print(
                                        seen[-1],
                                        round(time.monotonic() - start),
                                        flush=True,
                                    )
                                if seen[-1] == "DELIVERED":
                                    break
                except httpx.TransportError:
                    await asyncio.sleep(2)
        assert [e["status"] for e in receipt["timeline"]] == [
            "PLACED",
            "ACCEPTED",
            "PREPARING",
            "OUT_FOR_DELIVERY",
            "DELIVERED",
        ]
        assert (await c.get("/api/chat")).json()["has_deliveries"]
        repeat = await chat(c, "review my usual")
        assert (
            repeat["outcome"] == "preview" and repeat["preview"]["items"] == q["items"]
        )
        assert repeat["preview"]["approval"] != q["approval"]
        decline = await chat(c, "no", repeat["preview"])
        assert decline["outcome"] == "declined" and not decline["preview"]
        (await c.post("/api/auth/logout")).raise_for_status()
        print("Observed", seen, "repeat preview verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True)
    asyncio.run(check(parser.parse_args().origin.rstrip("/")))
