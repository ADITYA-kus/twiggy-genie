"""Transport-independent order rules and typed inputs and outputs."""

from datetime import UTC, datetime, timedelta
from math import ceil
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.food import Allergens, Diet, Label, Money, canonical, paise

HIGH_VALUE_PAISE = 200_000
QUOTE_LIFETIME = timedelta(minutes=5)
Version = Annotated[int, Field(ge=0, strict=True)]
Quantity = Annotated[int, Field(ge=0, le=2147483647, strict=True)]
Mode = Literal["add", "set", "remove", "replace"]


def now():
    return datetime.now(UTC)


class Refusal(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        hint: str = "Check the cart and try again.",
        status: int = 409,
    ):
        super().__init__(message)
        self.detail = {"code": code, "message": message, "hint": hint}
        self.status = status


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Limits(Command):
    budget: Money | None = None
    under_inr: Money | None = None
    max_eta_min: Annotated[int, Field(ge=0)] | None = None
    diet: Diet | None = None
    allergens: Allergens = Field(default_factory=list)

    @field_validator("budget", "under_inr")
    @classmethod
    def precise(cls, value):
        if value is not None:
            paise(value)
        return value

    def tighten(self, other):
        if not other:
            return self
        merged = self.model_dump()
        for name in ("budget", "under_inr", "max_eta_min"):
            new = getattr(other, name)
            if new is not None:
                merged[name] = new if merged[name] is None else min(new, merged[name])
        priority = ["jain", "veg", "eggetarian", "nonveg", None]
        merged["diet"] = min(self.diet, other.diet, key=priority.index)
        merged["allergens"] = canonical(self.allergens + other.allergens)
        if len(merged["allergens"]) > 40:
            raise Refusal("INVALID_INPUT", "Too many active exclusions.")
        return Limits(**merged)

    def ceiling(self, profile_budget):
        cap = profile_budget
        if self.budget is not None:
            cap = min(cap, paise(self.budget))
        if self.under_inr is not None:
            cap = min(cap, paise(self.under_inr) - 1)
        return cap


class Edit(Command):
    dish_id: Label
    reorder_id: UUID | None = None
    quantity: Quantity = 1
    mode: Mode = "add"
    replace_dish_id: Label | None = None
    constraints: Limits | None = None
    expected_cart_version: Version | None = None

    def candidate(self, original: dict[str, int]):
        items = original.copy()
        if self.mode == "replace":
            if (
                self.replace_dish_id not in items
                or self.replace_dish_id == self.dish_id
            ):
                raise Refusal(
                    "INVALID_REPLACEMENT",
                    "Select an existing line and a different replacement.",
                )
            del items[self.replace_dish_id]
        elif self.replace_dish_id is not None:
            raise Refusal("INVALID_INPUT", "Replacement target requires replace mode.")
        if self.mode == "remove" or (self.mode == "set" and self.quantity == 0):
            if self.dish_id not in items:
                raise Refusal("NOT_FOUND", "Dish is absent from the cart.", status=404)
            del items[self.dish_id]
            return items
        if not self.quantity:
            raise Refusal("INVALID_QUANTITY", "Choose a positive quantity.")
        quantity = self.quantity + (
            0 if self.mode == "set" else items.get(self.dish_id, 0)
        )
        if quantity > 2147483647:
            raise Refusal("INVALID_QUANTITY", "Quantity exceeds the supported range.")
        items[self.dish_id] = quantity
        return items


class PreviewRequest(Command):
    expected_cart_version: Version | None = None


class Placement(Command):
    confirmation_id: UUID
    reconfirmation_id: UUID | None = None


class Line(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price_inr: float
    subtotal_inr: float


class Basket(BaseModel):
    cart_version: int
    restaurant_id: str | None
    items: list[Line]
    total_inr: float
    eta_min: int
    constraints: Limits
    blocking_issues: list[str]


class Quote(Basket):
    confirmation_id: UUID
    expires_at: datetime
    requires_reconfirmation: bool
    delivery_address: str


Status = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]


class Event(BaseModel):
    status: Status
    at: datetime


class Receipt(BaseModel):
    order_id: UUID
    restaurant_id: str
    items: list[Line]
    total_inr: float
    status: Status
    timeline: list[Event]
    minutes_left: int


class Checkout(BaseModel):
    status: Literal["RECONFIRMATION_REQUIRED", "PLACED"]
    total_inr: float
    order_id: UUID | None = None
    reconfirmation_id: UUID | None = None
    message: str


def schedule(start: datetime, eta: int, prep: int):
    # Milestones are fractions of the quoted time for very short deliveries.
    total = timedelta(minutes=eta)
    return {
        "placed_at": start,
        "accepted_at": start + min(total / 5, timedelta(minutes=1)),
        "preparing_at": start + min(total * 0.4, timedelta(minutes=2)),
        "dispatched_at": start
        + max(total * 0.5, min(timedelta(minutes=prep), total * 0.95)),
        "delivery_at": start + total,
    }


def progress(order, at: datetime):
    steps = [
        ("PLACED", order.placed_at),
        ("ACCEPTED", order.accepted_at),
        ("PREPARING", order.preparing_at),
        ("OUT_FOR_DELIVERY", order.dispatched_at),
        ("DELIVERED", order.delivery_at),
    ]
    timeline = [
        Event(status=status, at=t)
        for status, t in steps
        if t <= (order.cancelled_at or at)
    ]
    if order.cancelled_at:
        timeline.append(Event(status="CANCELLED", at=order.cancelled_at))
    remaining = (
        0
        if order.cancelled_at
        else max(0, ceil((order.delivery_at - at).total_seconds() / 60))
    )
    return timeline, remaining
