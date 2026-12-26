"""Run three concurrent, isolated simulated checkout and cancellation flows."""

import argparse
import asyncio
from contextlib import AsyncExitStack

import httpx

from scripts.check_release import prepare, tracking
from scripts.check_tracking import HEADERS, signup


async def check(origin):
    async with AsyncExitStack() as stack:
        clients = [
            await stack.enter_async_context(
                httpx.AsyncClient(
                    base_url=origin,
                    headers={**HEADERS, "Origin": origin},
                    trust_env=False,
                    timeout=30,
                )
            )
            for _ in range(3)
        ]
        await asyncio.gather(*(signup(c) for c in clients))
        previews = await asyncio.gather(*(prepare(c) for c in clients))
        flows = [
            tracking(c, clients[i - 1], previews[i][0]) for i, c in enumerate(clients)
        ]
        results = await asyncio.gather(*flows, clients[0].get("/readyz"))
        assert results[-1].raise_for_status().json()["status"] == "ready"
        for c in clients:
            (await c.post("/api/auth/logout")).raise_for_status()
        print("Independent tracking streams", results[:-1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True)
    asyncio.run(check(parser.parse_args().origin.rstrip("/")))
