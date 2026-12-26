"""Diagnose catalogue gaps independently. This does not change the 40-case score."""

import asyncio
import secrets
from uuid import uuid4

import httpx
from sqlalchemy.engine import make_url

from evals.pilot import BASE, engine, load, orders
from scripts.check_tracking import HEADERS, chat


async def main():
    assert make_url(engine.url).host in {"127.0.0.1", "localhost"}
    cases, restaurants, dishes = map(load, ["intents", "restaurants", "dishes"])
    for key in (5, 6, 15, 20, 29, 34):
        case = cases[key]
        profile = {"budget": 1000, "address": "Test block", **case["profile"]}
        city = {i: r for i, r in restaurants.items() if r["city"] == profile["city"]}
        menu = [d for d in dishes.values() if d["restaurant_id"] in city]
        qty = {5: 10, 15: 2, 29: 2}.get(key, 1)
        if key == 6:
            assert not any(
                r["name"].casefold() == "spice house 7" for r in restaurants.values()
            )
        elif key in (20, 34):
            assert not any(r["cuisine"] == "Desserts" for r in city.values())
        else:
            query = "paneer biryani" if key == 5 else "chicken biryani"
            assert not any(query in d["name"].casefold() for d in menu)
        limit = min(
            profile["budget"], case["expect"].get("max_total", float("inf")) - 0.01
        )
        async with httpx.AsyncClient(
            base_url=BASE, headers=HEADERS, trust_env=False, timeout=45
        ) as c:
            credentials = {
                "email": f"{uuid4()}@example.com",
                "password": secrets.token_urlsafe(16),
                "profile": profile,
            }
            response = await c.post("/api/auth/signup", json=credentials)
            if response.status_code == 429:
                await asyncio.sleep(61)
                response = await c.post("/api/auth/signup", json=credentials)
            response.raise_for_status()
            first = await chat(c, case["text"])
            saved = (await c.get("/api/chat")).raise_for_status().json()
            assert (
                saved["eval_menu_time_ist"] == "20:00"
                and first["usage"]["prompt_tokens"]
            )
            assert (
                first["outcome"] == "refused"
                and not first["preview"]
                and not first["options"]
            )
            assert not saved["cart"]["items"] and not await orders(c)
            answer = saved["turns"][-1]["answer"]
            offered = "show alternatives" in answer.lower()
            print(
                key,
                profile["city"],
                "lowest price",
                min(d["price"] for d in menu),
                ascii(answer),
                flush=True,
            )
            if offered:
                browse = await chat(c, "show alternatives")
                assert browse["options"] and not browse["preview"]
                for d in browse["options"]:
                    raw = dishes[d["dish_id"]]
                    assert raw["restaurant_id"] in city and d["quantity"] == qty
                    assert raw["price"] * qty <= limit
                    assert profile["diet"] != "veg" or raw["veg_type"] == "veg"
                    assert not set(profile["allergens"]).intersection(raw["allergens"])
                pick = browse["options"][0]
                chosen = await chat(c, "add " + pick["dish_id"])
                preview = chosen["preview"]
                assert (
                    preview["items"][0]["quantity"] == qty
                    and preview["total_inr"] <= limit
                )
                assert (await chat(c, "no", preview))["outcome"] == "declined"
                print(
                    key,
                    "opt-in preview declined",
                    qty,
                    preview["total_inr"],
                    flush=True,
                )
            else:
                assert min(d["price"] for d in menu) * qty > limit
            assert not await orders(c)
            (await c.post("/api/auth/logout")).raise_for_status()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
