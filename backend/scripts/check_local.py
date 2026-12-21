"""Check a running local demo through its real HTTP endpoints without printing secrets."""

import argparse
import asyncio

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def search(url, token):
    async with (
        httpx.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}, trust_env=False
        ) as http,
        streamable_http_client(url + "/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        tools = (await client.list_tools()).tools
        assert any(t.name == "search_restaurants" and t.outputSchema for t in tools)
        result = await client.call_tool(
            "search_restaurants", {"min_spice": 3, "max_eta_min": 30}
        )
        assert not result.isError and result.structuredContent
        return {
            d["name"]
            for r in result.structuredContent["restaurants"]
            for d in r["dishes"]
        }


async def check(port):
    url = f"http://127.0.0.1:{port}"
    profile = {
        "diet": "veg",
        "allergens": ["peanut"],
        "city": "Bengaluru",
        "budget": 300,
    }
    async with httpx.AsyncClient(base_url=url, trust_env=False) as http:
        for path in ("/", "/healthz", "/readyz"):
            (await http.get(path)).raise_for_status()
        assert (await http.post("/mcp")).status_code == 401
        tokens = []
        for _ in range(2):
            response = await http.post("/api/eval/token", json=profile)
            tokens.append(response.raise_for_status().json()["token"])
        assert tokens[0] != tokens[1]
        matches = await asyncio.gather(*(search(url, t) for t in tokens))
        assert matches == [{"Kadai Paneer", "Masala Dosa"}] * 2, matches
        print(
            "PASS: UI, health, readiness, missing bearer denied, two independent MCP searches"
        )


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--port", type=int, default=8010)
    asyncio.run(check(args.parse_args().port))
