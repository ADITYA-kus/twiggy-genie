from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.identity import DB, CurrentUser, csrf
from app.domain.commerce import (
    Basket,
    Checkout,
    Edit,
    Placement,
    PreviewRequest,
    Quote,
    Receipt,
)
from app.services import commerce
from app.services.search import Filters, Menu, menu

router = APIRouter(prefix="/api", tags=["Commerce"])


@router.get("/restaurants/{restaurant_id}/menu")
async def get_menu(
    restaurant_id: str,
    db: DB,
    user_id: CurrentUser,
    filters: Annotated[Filters, Query()],
) -> Menu:
    return await menu(db, user_id, restaurant_id, filters)


@router.get("/cart")
async def view_cart(user_id: CurrentUser) -> Basket:
    return await commerce.view(user_id)


@router.post("/cart", dependencies=[Depends(csrf)])
async def add_to_cart(user_id: CurrentUser, command: Edit) -> Basket:
    return await commerce.edit(user_id, command)


@router.post("/cart/preview", dependencies=[Depends(csrf)])
async def preview_order(
    user_id: CurrentUser, command: PreviewRequest | None = None
) -> Quote:
    return await commerce.preview(
        user_id, command.expected_cart_version if command else None
    )


@router.post("/orders", dependencies=[Depends(csrf)])
async def place_order(user_id: CurrentUser, command: Placement) -> Checkout:
    return await commerce.place(user_id, command)


@router.get("/orders/{order_id}")
async def track_order(user_id: CurrentUser, order_id: UUID) -> Receipt:
    return await commerce.track(user_id, order_id)


@router.post("/orders/{order_id}/cancel", dependencies=[Depends(csrf)])
async def cancel_order(user_id: CurrentUser, order_id: UUID) -> Receipt:
    return await commerce.track(user_id, order_id, cancel=True)
