"""Wait out a real quote, then verify double approval with one simulated purchase."""

import argparse
import asyncio
from time import monotonic

import httpx

from scripts.mcp_checks import call, connect


async def check(origin):
    profile = {
        "city": "Bengaluru",
        "diet": "veg",
        "allergens": ["peanut"],
        "budget": 4000,
    }
    async with httpx.AsyncClient(base_url=origin, trust_env=False, timeout=25) as http:
        response = await http.post("/api/eval/token", json=profile)
        token = response.raise_for_status().json()["token"]
    async with connect(token, origin) as client:
        search = await call(client, "search_restaurants")
        assert search["dataset"] == "official"
        if not search["restaurants"]:
            raise RuntimeError(
                "No eligible open menu. Retry during Bengaluru service hours."
            )
        rid = search["restaurants"][0]["restaurant_id"]
        menu = await call(client, "get_menu", restaurant_id=rid)
        dish = next(item for item in menu["dishes"] if 0 < item["price_inr"] <= 2000)
        await call(client, "add_to_cart", dish_id=dish["dish_id"])
        expired = await call(client, "preview_order")
        assert not expired["requires_reconfirmation"]
        start = monotonic()
    print("Waiting five minutes for expiry", flush=True)
    await asyncio.sleep(302)
    async with connect(token, origin) as client:
        await call(
            client,
            "place_order",
            "CONFIRMATION_EXPIRED",
            confirmation_id=expired["confirmation_id"],
        )
        await call(client, "track_order", "NOT_FOUND")
        assert (await call(client, "view_cart"))["items"] == expired["items"]
        print(
            "Expired after",
            round(monotonic() - start),
            "seconds, no order, cart retained",
            flush=True,
        )
        quantity = int(2000 // dish["price_inr"]) + 1
        await call(
            client,
            "add_to_cart",
            dish_id=dish["dish_id"],
            mode="set",
            quantity=quantity,
        )
        quote = await call(client, "preview_order")
        assert quote["requires_reconfirmation"] and 2000 < quote["total_inr"] <= 4000
        cid = quote["confirmation_id"]
        first = await call(client, "place_order", confirmation_id=cid)
        assert first["status"] == "RECONFIRMATION_REQUIRED" and not first["order_id"]
        await call(client, "track_order", "NOT_FOUND")
        arguments = {
            "confirmation_id": cid,
            "reconfirmation_id": first["reconfirmation_id"],
        }
        receipt = await call(client, "place_order", **arguments)
        assert receipt["status"] == "PLACED"
        try:
            assert await call(client, "place_order", **arguments) == receipt
        finally:
            cancelled = await call(client, "cancel_order", order_id=receipt["order_id"])
            assert cancelled["status"] == "CANCELLED"
        print("Double approval, replay and cancellation passed", receipt["total_inr"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True)
    asyncio.run(check(parser.parse_args().origin.rstrip("/")))
