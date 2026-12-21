from typing import Literal
from urllib.parse import urlsplit

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.identity import owner
from app.config import settings
from app.db.session import Session
from app.services.search import Filters, SearchResponse, search

origins = [settings.public_origin] + [
    s.strip() for s in settings.allowed_mcp_origins.split(",") if s.strip()
]
mcp = FastMCP(
    "Twiggy Genie",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[urlsplit(settings.public_origin).netloc],
        allowed_origins=origins,
    ),
)


@mcp.tool()
async def search_restaurants(
    ctx: Context,
    query: str = "",
    cuisine: str = "",
    veg_only: bool = False,
    min_spice: int = 0,
    max_price_inr: float | None = None,
    min_rating: float = 0,
    max_eta_min: int | None = None,
    sort: Literal["eta", "price", "rating"] = "eta",
) -> SearchResponse:
    """Find open restaurants and eligible dishes for this user. Spice is 0–5, prices in INR and ETA in minutes."""
    filters = Filters(
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        min_spice=min_spice,
        max_price_inr=max_price_inr,
        min_rating=min_rating,
        max_eta_min=max_eta_min,
        sort=sort,
    )
    async with Session() as db:
        return await search(db, ctx.request_context.request.state.user_id, filters)


class AuthenticatedMCP:
    """Check identity on the exact ASGI route, including initialization and discovery."""

    def __init__(self):
        self.transport = mcp.streamable_http_app()

    async def __call__(self, scope, receive, send):
        req = Request(scope)
        scheme, _, raw = req.headers.get("authorization", "").partition(" ")
        user_id = None
        if scheme.lower() == "bearer":
            async with Session() as db:
                user_id = await owner(db, raw, "eval")
        if not user_id:
            return await JSONResponse(
                {"detail": "Bearer token required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
        req.state.user_id = user_id
        await self.transport(scope, receive, send)
