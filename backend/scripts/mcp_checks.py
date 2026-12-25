from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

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
async def connect(raw, origin="http://127.0.0.1:8010"):
    async with (
        httpx.AsyncClient(
            headers={"Authorization": "Bearer " + raw}, trust_env=False
        ) as http,
        streamable_http_client(origin + "/mcp", http_client=http) as (read, write, _),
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
