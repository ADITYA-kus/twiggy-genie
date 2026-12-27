import json
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.identity import credential
from app.config import settings
from app.db.session import Session
from app.domain.commerce import (
    Basket,
    Checkout,
    Edit,
    Limits,
    Mode,
    Placement,
    Quantity,
    Quote,
    Receipt,
    Refusal,
    Version,
)
from app.domain.food import Label
from app.services import commerce
from app.services.search import Filters, Menu, SearchResponse, menu, search


class TwiggyMCP(FastMCP):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.inputSchema["additionalProperties"] = False
        return tools

    async def call_tool(self, name, arguments):
        # The SDK wraps handler exceptions in ToolError. Only expose known details.
        tool = next((t for t in await self.list_tools() if t.name == name), None)
        if tool and set(arguments or {}) - tool.inputSchema["properties"].keys():
            detail = {
                "code": "INVALID_INPUT",
                "message": "Unexpected arguments.",
                "hint": "Check the tool input schema.",
            }
            return CallToolResult(
                isError=True,
                structuredContent=detail,
                content=[TextContent(type="text", text=json.dumps(detail))],
            )
        try:
            return await super().call_tool(name, arguments)
        except ToolError as error:
            cause = error.__cause__
            if isinstance(cause, Refusal):
                detail = cause.detail
            elif isinstance(cause, ValidationError):
                detail = {
                    "code": "INVALID_INPUT",
                    "message": "Invalid or missing arguments.",
                    "hint": "Check the tool input schema.",
                }
            else:
                detail = {
                    "code": "INTERNAL_ERROR",
                    "message": "The request failed.",
                    "hint": "Check current state before retrying.",
                }
            return CallToolResult(
                isError=True,
                structuredContent=detail,
                content=[TextContent(type="text", text=json.dumps(detail))],
            )


origins = [settings.public_origin] + [
    s.strip() for s in settings.allowed_mcp_origins.split(",") if s.strip()
]
mcp = TwiggyMCP(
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
    async with commerce.transaction(caller(ctx)) as db:
        limits = await commerce.shared_limits(db, caller(ctx)) if shared(ctx) else None
        return await search(db, caller(ctx), filters, limits=limits)


def caller(ctx: Context):
    return ctx.request_context.request.state.user_id


def shared(ctx: Context):
    return ctx.request_context.request.state.shared_account


@mcp.tool()
async def get_menu(
    ctx: Context,
    restaurant_id: Label,
    category: str = "",
    veg_only: bool = False,
    min_spice: int = 0,
    max_price_inr: float | None = None,
    max_eta_min: int | None = None,
) -> Menu:
    """Show eligible dishes for one open restaurant. Category matches dish names or cuisine."""
    filters = Filters(
        query=category,
        veg_only=veg_only,
        min_spice=min_spice,
        max_price_inr=max_price_inr,
        max_eta_min=max_eta_min,
    )
    async with commerce.transaction(caller(ctx)) as db:
        limits = await commerce.shared_limits(db, caller(ctx)) if shared(ctx) else None
        return await menu(db, caller(ctx), restaurant_id, filters, limits=limits)


@mcp.tool()
async def add_to_cart(
    ctx: Context,
    dish_id: Label,
    quantity: Quantity = 1,
    mode: Mode = "add",
    replace_dish_id: Label | None = None,
    constraints: Limits | None = None,
    expected_cart_version: Version | None = None,
    reorder_id: UUID | None = None,
) -> Basket:
    """Edit one cart. Replace swaps replace_dish_id for dish_id. Set zero removes. For a delivered reorder_id, supply its first dish_id and default add settings to restore all lines into an empty cart at current prices."""
    return await commerce.edit(
        caller(ctx),
        Edit(
            dish_id=dish_id,
            reorder_id=reorder_id,
            quantity=quantity,
            mode=mode,
            replace_dish_id=replace_dish_id,
            constraints=constraints,
            expected_cart_version=expected_cart_version,
        ),
        browser=shared(ctx),
    )


@mcp.tool()
async def view_cart(ctx: Context) -> Basket:
    """Show current items, total in INR, ETA, version and any blocking issues."""
    return await commerce.view(caller(ctx), shared=shared(ctx))


@mcp.tool()
async def preview_order(
    ctx: Context, expected_cart_version: Version | None = None
) -> Quote:
    """Display this itemized five-minute quote to the user and wait for explicit approval."""
    return await commerce.preview(
        caller(ctx), expected_cart_version, shared=shared(ctx)
    )


@mcp.tool()
async def place_order(
    ctx: Context, confirmation_id: UUID, reconfirmation_id: UUID | None = None
) -> Checkout:
    """Only after user approval, submit preview_order's ID. On RECONFIRMATION_REQUIRED ask again before passing both IDs."""
    return await commerce.place(
        caller(ctx),
        Placement(confirmation_id=confirmation_id, reconfirmation_id=reconfirmation_id),
        shared=shared(ctx),
    )


@mcp.tool()
async def track_order(ctx: Context, order_id: UUID | None = None) -> Receipt:
    """Read your order status and timeline. Defaults to your most recent order."""
    return await commerce.track(caller(ctx), order_id)


@mcp.tool()
async def cancel_order(ctx: Context, order_id: UUID) -> Receipt:
    """Cancel the requested order only before preparation starts."""
    return await commerce.track(caller(ctx), order_id, cancel=True)


class AuthenticatedMCP:
    """Check identity on the exact ASGI route, including initialization and discovery."""

    def __init__(self):
        self.transport = mcp.streamable_http_app()

    async def __call__(self, scope, receive, send):
        req = Request(scope)
        scheme, _, raw = req.headers.get("authorization", "").partition(" ")
        token = None
        if scheme.lower() == "bearer":
            async with Session() as db:
                token = await credential(db, raw, ("eval", "genie", "assistant"))
        if not token:
            return await JSONResponse(
                {"detail": "Bearer token required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
        req.state.user_id = token.user_id
        req.state.shared_account = token.kind == "assistant"
        await self.transport(scope, receive, send)
