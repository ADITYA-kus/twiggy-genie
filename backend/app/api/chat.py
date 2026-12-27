"""Persist one active conversation per owner. Never hold a DB lock over HTTP."""

import asyncio
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.api.identity import CurrentUser, csrf, throttle
from app.config import settings
from app.db.models import Cart, CartItem, Chat, ChatTurn, Dish, Order, Preview, Profile
from app.domain import commerce as rules
from app.domain.commerce import Command
from app.genie.client import connect
from app.genie.controller import Controller, approved, public_state
from app.genie.replies import stream_reply
from app.services.commerce import transaction

router = APIRouter(prefix="/api", tags=["Genie"])
log = logging.getLogger(__name__)
running = set()


class Message(Command):
    message_id: UUID
    text: str = Field(min_length=1, max_length=600, pattern=r"\S")
    approval: UUID | None = None
    expected_cart_version: rules.Version | None = None
    expected_order_id: UUID | None = None
    option_quantity: int | None = Field(None, ge=1, le=1000, strict=True)


async def cart_allergens(db, user_id):
    rows = await db.execute(
        select(Dish.id, Dish.allergens)
        .join(CartItem, CartItem.dish_id == Dish.id)
        .where(CartItem.user_id == user_id)
    )
    return {key: values for key, values in rows}


async def display_turns(db, turns):
    # Resolve button commands in existing conversations without rewriting stored input.
    commands = [
        re.fullmatch(r"(?:Set ([\w-]+) to (\d+)|Add ([\w-]+))", t.question)
        for t in turns
    ]
    ids = {m[1] or m[3] for m in commands if m}
    names = {}
    if ids:
        rows = await db.execute(select(Dish.id, Dish.name).where(Dish.id.in_(ids)))
        names = dict(rows.all())
    result = []
    for turn, match in zip(turns, commands, strict=True):
        text = turn.question
        if match and (name := names.get(match[1] or match[3])):
            if match[3]:
                text = f"Add {name}"
            elif match[2] == "0":
                text = f"Remove {name}"
            else:
                text = f"Change {name} quantity to {match[2]}"
        result.append({"text": text, "answer": turn.answer, "trace": turn.trace})
    return result


@router.get("/chat")
async def history(user_id: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    async with transaction(user_id) as db:
        chat = await db.get(Chat, user_id)
        allergens = await cart_allergens(db, user_id)
        has_deliveries = await db.scalar(
            select(
                select(Order.id)
                .where(
                    Order.user_id == user_id,
                    Order.cancelled_at.is_(None),
                    Order.delivery_at <= rules.now(),
                )
                .exists()
            )
        )
        state = chat.state.copy() if chat else {}
        turns = list(
            await db.scalars(
                select(ChatTurn)
                .where(ChatTurn.user_id == user_id)
                .order_by(ChatTurn.created_at.desc())
                .limit(40)
            )
        )
        history_turns = await display_turns(db, list(reversed(turns)))
        if quote := state.get("quote"):
            stored = await db.get(Preview, UUID(quote["confirmation_id"]))
            profile = await db.get(Profile, user_id)
            if (
                not stored
                or stored.state != "active"
                or stored.expires_at <= rules.now()
                or stored.profile_revision != profile.revision
            ):
                state.pop("quote")
        busy = bool(chat and chat.active and chat.lease_until > datetime.now(UTC))
    async with asyncio.timeout(12), connect(user_id) as session:
        result = await session.call_tool("view_cart", {})
        if result.isError:
            raise HTTPException(503, "Cart unavailable")
    return public_state(state) | {
        "model": settings.genie_model or "Local rules",
        "eval_menu_time_ist": settings.eval_menu_time_ist,
        "has_deliveries": has_deliveries,
        "cart": result.structuredContent,
        "cart_allergens": allergens,
        "busy": busy,
        "turns": history_turns,
    }


async def claim(user_id, message):
    async with transaction(user_id) as db:
        await db.execute(insert(Chat).values(user_id=user_id).on_conflict_do_nothing())
        chat = await db.get(Chat, user_id, with_for_update=True)
        now = datetime.now(UTC)
        if await db.get(ChatTurn, (user_id, message.message_id)):
            raise HTTPException(
                409, "Message already received. Refreshing the conversation."
            )
        if chat.active and chat.lease_until > now:
            raise HTTPException(409, "Another turn is in progress.")
        if message.expected_cart_version is not None:
            cart = await db.get(Cart, user_id)
            if message.expected_cart_version != (cart.version if cart else 0):
                raise HTTPException(
                    409,
                    "Your cart changed. Review the updated quantities and try again.",
                )
        profile = await db.get(Profile, user_id)
        state = chat.state.copy()
        if message.option_quantity is not None and (
            message.expected_cart_version is None
            or not any(
                message.text == "Add " + item["dish_id"]
                for item in state.get("options", [])
            )
        ):
            raise HTTPException(
                409, "These recommendations changed. Review the latest choices."
            )
        if message.expected_order_id is not None and str(message.expected_order_id) != (
            state.get("order") or {}
        ).get("order_id"):
            raise HTTPException(
                409,
                "Your latest order changed. Check the updated order before retrying.",
            )
        quote = state.get("quote")
        if message.approval and str(message.approval) != (quote or {}).get("approval"):
            raise HTTPException(
                409, "That preview changed. Please review the current cart."
            )
        if quote and (not approved(message.text) or not message.approval):
            # Withdraw only this conversation's approval, including on failed edits.
            await db.execute(
                update(Preview)
                .where(
                    Preview.user_id == user_id,
                    Preview.id == UUID(quote["confirmation_id"]),
                    Preview.state == "active",
                )
                .values(state="stale")
            )
            state.pop("quote")
        chat.state = {k: v for k, v in state.items() if k != "quote"}
        chat.active = message.message_id
        chat.lease_until = now + timedelta(seconds=50)
        db.add(
            ChatTurn(
                user_id=user_id,
                message_id=message.message_id,
                created_at=now,
                question=message.text,
            )
        )
        return state, {
            "city": profile.city,
            "diet": profile.diet,
            "allergens": profile.allergens,
            "budget": profile.budget_paise / 100,
        }


async def finish(user_id, message, agent, answer):
    async with transaction(user_id) as db:
        chat = await db.get(Chat, user_id, with_for_update=True)
        if chat.active != message.message_id:
            raise RuntimeError("Turn lease lost")
        chat.state = agent.state
        chat.active = None
        chat.lease_until = None
        turn = await db.get(ChatTurn, (user_id, message.message_id))
        turn.answer = answer
        turn.trace = agent.trace
        return await cart_allergens(db, user_id)


async def process(user_id, message, agent, queue):
    try:
        try:
            async with asyncio.timeout(35), connect(user_id) as session:
                answer = await agent.run(session, message)
        except Exception as exc:  # noqa: BLE001 - SDK task groups wrap provider errors
            # Provider errors can contain request data. Never log the body or auth.
            log.warning("Genie turn interrupted (%s)", type(exc).__name__)
            agent.state.pop("quote", None)
            answer = agent.reply(
                "error",
                "I couldn't finish this turn. Check the current cart and track any order before retrying.",
            )
        answer = await stream_reply(agent, answer)
        allergens = await finish(user_id, message, agent, answer)
        agent.emit("text", answer)
        agent.emit(
            "done",
            public_state(agent.state)
            | {
                "outcome": agent.outcome,
                "usage": agent.usage,
                "cart_allergens": allergens,
            },
        )
    except Exception as exc:  # noqa: BLE001 - terminate the stream without exposing internals
        log.error("Could not persist turn (%s)", type(exc).__name__)
        agent.emit("error", "Refresh to see the latest cart.")
    finally:
        queue.put_nowait(None)


@router.post("/chat", dependencies=[Depends(csrf), Depends(throttle)])
async def chat(user_id: CurrentUser, message: Message):
    state, profile = await claim(user_id, message)
    queue = asyncio.Queue()

    def emit(kind, data):
        queue.put_nowait(f"event: {kind}\ndata: {json.dumps(data)}\n\n")

    agent = Controller(state, profile, emit, user_id)
    # A browser reload must not cancel a committed tool call or lose its turn.
    task = asyncio.create_task(process(user_id, message, agent, queue))
    running.add(task)
    task.add_done_callback(running.discard)

    async def stream():
        while (event := await queue.get()) is not None:
            yield event

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
