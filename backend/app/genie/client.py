"""A short-lived owner credential, never passed to the browser or intent parser."""

from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import delete

from app.api.identity import digest, issue
from app.config import settings
from app.db.models import Token
from app.db.session import Session


def transport():
    return httpx.AsyncHTTPTransport()


@asynccontextmanager
async def connect(user_id):
    async with Session.begin() as db:
        raw = issue(db, user_id, "genie")
    try:
        headers = {
            "Authorization": "Bearer " + raw,
            "Host": urlsplit(settings.public_origin).netloc,
        }
        url = settings.mcp_internal_url or settings.public_origin + "/mcp"
        async with (
            httpx.AsyncClient(
                headers=headers, transport=transport(), trust_env=False, timeout=8
            ) as http,
            streamable_http_client(url, http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            yield session
    finally:
        async with Session.begin() as db:
            await db.execute(delete(Token).where(Token.digest == digest(raw)))
