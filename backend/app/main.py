from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.routing import Route

from app.api.chat import router as chat_router
from app.api.commerce import router as commerce_router
from app.api.events import router as events_router
from app.api.identity import DB, CurrentUser, router
from app.config import settings
from app.db.session import engine
from app.domain.commerce import Refusal
from app.mcp_server.server import AuthenticatedMCP, mcp
from app.services.search import Filters, SearchResponse, search


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield
    await engine.dispose()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
app.include_router(router)
app.include_router(commerce_router)
app.include_router(events_router)
app.include_router(chat_router)
app.router.routes.append(Route("/mcp", AuthenticatedMCP()))


@app.exception_handler(Refusal)
async def refused(request: Request, exc: Refusal):
    return JSONResponse(status_code=exc.status, content=exc.detail)


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    # Do not reflect submitted passwords or tokens in validation responses.
    return JSONResponse(
        status_code=422,
        content={"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]},
    )


@app.get("/healthz")
async def health():
    return {"status": "ok"}


@app.get("/readyz")
async def ready(db: DB):
    try:
        if await db.scalar(text("SELECT version_num FROM alembic_version")) == "0003":
            return {"status": "ready"}
    except (SQLAlchemyError, OSError):
        pass
    return JSONResponse(
        {"status": "database unavailable or migration required"}, status_code=503
    )


@app.get("/api/restaurants")
async def restaurants(
    db: DB, filters: Annotated[Filters, Query()], user_id: CurrentUser
) -> SearchResponse:
    return await search(db, user_id, filters)


if settings.web_dir.is_dir():
    app.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="web")
