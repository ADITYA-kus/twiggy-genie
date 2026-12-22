"""One current snapshot on every connection, including after a process restart."""

import asyncio
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.api.identity import COOKIE, CurrentUser, owner
from app.db.session import Session
from app.services.commerce import track

router = APIRouter(prefix="/api", tags=["Commerce"])


async def updates(user_id, token, receipt):
    previous = None
    idle = 0
    while True:
        marker = (receipt.status, receipt.minutes_left)
        if marker != previous:
            # Full timeline makes reconnect independent of a worker's event buffer.
            yield f"id: {receipt.status}-{receipt.minutes_left}\nevent: order\ndata: {receipt.model_dump_json()}\n\n"
            previous = marker
            idle = 0
        elif idle >= 5:
            yield ": keep-alive\n\n"
            idle = 0
        if receipt.status in {"DELIVERED", "CANCELLED"}:
            return
        await asyncio.sleep(2)
        idle += 1
        async with Session() as db:
            valid = await owner(db, token, "session") == user_id
        if not valid:
            yield "event: expired\ndata: {}\n\n"
            return
        receipt = await track(user_id, receipt.order_id)


@router.get("/orders/{order_id}/events")
async def events(order_id: UUID, user_id: CurrentUser, request: Request):
    # Resolve ownership before sending HTTP 200 or any event.
    receipt = await track(user_id, order_id)
    return StreamingResponse(
        updates(user_id, request.cookies[COOKIE], receipt),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
