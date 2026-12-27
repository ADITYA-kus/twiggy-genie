import hashlib
import secrets
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Profile, Token, User
from app.db.session import database
from app.domain.food import Allergens, Diet, Label, Money, ProfileData, paise

router = APIRouter(prefix="/api")
DB = Annotated[AsyncSession, Depends(database)]
hasher = PasswordHasher()
COOKIE = "twiggy_session"
ASSISTANT_TTL = timedelta(hours=1)
attempts: dict[tuple, deque] = {}


async def throttle(request: Request):
    # The rate limit is per process. Multiple workers would need shared counters.
    key = (request.client.host if request.client else "", request.url.path)
    now = time.monotonic()
    if len(attempts) > 2048:
        for old in list(attempts):
            if attempts[old][-1] <= now - 60:
                del attempts[old]
    recent = attempts.setdefault(key, deque())
    while recent and recent[0] <= now - 60:
        recent.popleft()
    if len(recent) >= (60 if key[1] in {"/api/eval/token", "/api/chat"} else 15):
        raise HTTPException(
            429, "Please wait before trying again", headers={"Retry-After": "60"}
        )
    recent.append(now)


async def csrf(request: Request):
    if (
        request.headers.get("origin") != settings.public_origin
        or request.headers.get("x-twiggy") != "web"
    ):
        raise HTTPException(403, "Expected a same-origin web request")


class Login(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=8, max_length=128)


class WebProfile(ProfileData):
    address: Label


class Signup(Login):
    profile: WebProfile


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address: Label | None = None
    diet: Diet | None = None
    allergens: Allergens | None = None
    city: Label | None = None
    budget: Money | None = None


def digest(token: str):
    return hashlib.sha256(token.encode()).hexdigest()


def issue(db, user_id, kind):
    raw = secrets.token_urlsafe(32)
    ttl = {
        "eval": timedelta(hours=24),
        "session": timedelta(hours=12),
        "genie": timedelta(minutes=2),
        "assistant": ASSISTANT_TTL,
    }[kind]
    db.add(
        Token(
            digest=digest(raw),
            user_id=user_id,
            kind=kind,
            expires_at=datetime.now(UTC) + ttl,
        )
    )
    return raw


async def credential(db, raw, kind):
    if not raw or len(raw) > 128:
        return None
    return await db.scalar(
        select(Token).where(
            Token.digest == digest(raw),
            Token.kind.in_(kind if isinstance(kind, tuple) else (kind,)),
            Token.expires_at > datetime.now(UTC),
        )
    )


async def owner(db, raw, kind):
    token = await credential(db, raw, kind)
    return token.user_id if token else None


async def current(request: Request, db: DB):
    user_id = await owner(db, request.cookies.get(COOKIE), "session")
    # Release the auth connection before entering the commerce transaction.
    await db.rollback()
    if user_id is None:
        raise HTTPException(401, "Please sign in")
    return user_id


def write_profile(row, data):
    row.city = data.city
    row.address = getattr(data, "address", None)
    row.diet = data.diet
    row.allergens = data.allergens
    row.budget_paise = paise(data.budget)


def read_profile(row):
    return WebProfile(
        city=row.city,
        address=row.address,
        diet=row.diet,
        allergens=row.allergens,
        budget=row.budget_paise / 100,
    )


async def create_user(db, profile, login=None):
    user = User(is_eval=login is None)
    if login:
        user.email = login.email.casefold()
        user.password_hash = await run_in_threadpool(
            hasher.hash, login.password.get_secret_value()
        )
    db.add(user)
    await db.flush()
    row = Profile(user_id=user.id)
    write_profile(row, profile)
    db.add(row)
    return user.id


@router.post("/eval/token", dependencies=[Depends(throttle)])
async def eval_token(profile: ProfileData, db: DB, response: Response):
    user_id = await create_user(db, profile)
    token = issue(db, user_id, "eval")
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"token": token}


async def begin_session(db, user_id, response):
    raw = issue(db, user_id, "session")
    row = await db.get(Profile, user_id)
    await db.commit()
    response.set_cookie(
        COOKIE,
        raw,
        httponly=True,
        samesite="strict",
        secure=settings.public_origin.startswith("https://"),
        max_age=43200,
    )
    return read_profile(row)


@router.post(
    "/auth/signup", status_code=201, dependencies=[Depends(csrf), Depends(throttle)]
)
async def signup(data: Signup, db: DB, response: Response):
    try:
        user_id = await create_user(db, data.profile, data)
    except IntegrityError:
        raise HTTPException(409, "Email already registered")
    return await begin_session(db, user_id, response)


@router.post("/auth/login", dependencies=[Depends(csrf), Depends(throttle)])
async def login(data: Login, db: DB, response: Response):
    user = await db.scalar(select(User).where(User.email == data.email.casefold()))
    error = HTTPException(401, "Invalid email or password")
    if user is None:
        raise error
    try:
        await run_in_threadpool(
            hasher.verify, user.password_hash, data.password.get_secret_value()
        )
    except VerifyMismatchError:
        raise error
    return await begin_session(db, user.id, response)


CurrentUser = Annotated[UUID, Depends(current)]


@router.post("/mcp/token", dependencies=[Depends(csrf), Depends(throttle)])
async def assistant_token(user_id: CurrentUser, db: DB, response: Response):
    """Connect an external MCP client to this signed-in account."""
    token = issue(db, user_id, "assistant")
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"token": token, "expires_in": int(ASSISTANT_TTL.total_seconds())}


async def disconnect_assistants(db, user_id):
    await db.execute(
        delete(Token).where(Token.user_id == user_id, Token.kind == "assistant")
    )


@router.delete("/mcp/token", dependencies=[Depends(csrf)])
async def revoke_assistants(user_id: CurrentUser, db: DB):
    await disconnect_assistants(db, user_id)
    await db.commit()
    return {"ok": True}


@router.post("/auth/logout", dependencies=[Depends(csrf)])
async def logout(request: Request, response: Response, db: DB):
    user_id = await owner(db, request.cookies.get(COOKIE), "session")
    if user_id:
        await disconnect_assistants(db, user_id)
    await db.execute(
        delete(Token).where(
            Token.digest == digest(request.cookies.get(COOKIE, "")),
            Token.kind == "session",
        )
    )
    await db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/profile")
async def profile(db: DB, user_id: CurrentUser):
    return read_profile(await db.get(Profile, user_id))


@router.patch("/profile", dependencies=[Depends(csrf)])
async def patch_profile(data: Changes, db: DB, user_id: CurrentUser):
    row = await db.get(Profile, user_id, with_for_update=True)
    try:
        updated = WebProfile.model_validate(
            read_profile(row).model_dump() | data.model_dump(exclude_unset=True)
        )
    except ValidationError:
        raise HTTPException(422, "Invalid profile fields or budget")
    write_profile(row, updated)
    row.revision += 1
    await db.commit()
    return updated
