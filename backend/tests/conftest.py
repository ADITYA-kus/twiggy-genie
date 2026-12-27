"""Run against a temporary schema on the local PostgreSQL server."""

from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.api import identity
from app.config import settings
from app.db.models import Base
from app.db.session import Session
from app.main import app
from scripts.seed import seed

URL = settings.public_origin
FIXTURE = Path(__file__).resolve().parents[1] / "data" / "demo.json"


@pytest.fixture(autouse=True)
def isolate_throttle(monkeypatch):
    # Independent scenarios share the ASGI client IP. Keep all limits within each test.
    monkeypatch.setattr(identity, "attempts", {})


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
async def api():
    assert make_url(settings.db_url).host in {"127.0.0.1", "localhost", "db"}, (
        "Run on local PostgreSQL"
    )
    schema = "test_" + uuid4().hex
    engine = create_async_engine(
        settings.db_url, connect_args={"server_settings": {"search_path": schema}}
    )
    previous = Session.kw["bind"]
    Session.configure(bind=engine)
    try:
        async with engine.begin() as db:
            await db.execute(text(f'CREATE SCHEMA "{schema}"'))
            await db.run_sync(Base.metadata.create_all)
        await seed(FIXTURE, "demo")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url=URL
            ) as client,
        ):
            yield client
    finally:
        Session.configure(bind=previous)
        async with engine.begin() as db:
            await db.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()
