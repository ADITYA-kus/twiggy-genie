from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    is_eval: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (
        CheckConstraint(
            "(is_eval AND email IS NULL AND password_hash IS NULL) OR "
            "(NOT is_eval AND email IS NOT NULL AND password_hash IS NOT NULL)"
        ),
    )


class Profile(Base):
    __tablename__ = "profiles"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    city: Mapped[str]
    address: Mapped[str | None]
    allergens: Mapped[list[str]] = mapped_column(JSON)
    diet: Mapped[str]
    budget_paise: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(default=1)
    __table_args__ = (
        CheckConstraint("diet IN ('veg','jain','eggetarian','nonveg')"),
        CheckConstraint("budget_paise >= 0"),
    )


class Token(Base):
    __tablename__ = "api_tokens"
    digest: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Chat(Base):
    __tablename__ = "chats"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    active: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatTurn(Base):
    __tablename__ = "chat_turns"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    message_id: Mapped[UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    question: Mapped[str]
    answer: Mapped[str | None]
    trace: Mapped[list] = mapped_column(JSON, default=list)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    rating: Mapped[float]
    lat: Mapped[float]
    lng: Mapped[float]
    opens: Mapped[str]
    closes: Mapped[str]
    closed: Mapped[bool]
    dataset: Mapped[str]


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_class: Mapped[str]
    jain: Mapped[bool]
    allergens: Mapped[list[str] | None] = mapped_column(JSON)
    conflict: Mapped[bool]
    available: Mapped[bool]
    spice: Mapped[int]
    price_paise: Mapped[int] = mapped_column(BigInteger)
    prep_min: Mapped[int]
    __table_args__ = (CheckConstraint("price_paise >= 0 AND prep_min >= 0"),)


class Cart(Base):
    __tablename__ = "carts"
    # The owner's ID is also the permanent cart ID.
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    version: Mapped[int] = mapped_column(BigInteger, default=0)
    constraints: Mapped[dict] = mapped_column(JSON, default=dict)


class CartItem(Base):
    __tablename__ = "cart_items"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("carts.user_id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]
    unit_paise: Mapped[int] = mapped_column(BigInteger)
    __table_args__ = (CheckConstraint("quantity > 0 AND unit_paise >= 0"),)


class Preview(Base):
    __tablename__ = "order_previews"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("carts.user_id", ondelete="CASCADE")
    )
    cart_version: Mapped[int] = mapped_column(BigInteger)
    profile_revision: Mapped[int]
    quote: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(default="active")
    challenge: Mapped[UUID | None]
    __table_args__ = (
        CheckConstraint("state IN ('active','stale','consumed')"),
        Index(
            "uq_active_preview",
            "user_id",
            unique=True,
            postgresql_where=text("state = 'active'"),
        ),
    )


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    preview_id: Mapped[UUID] = mapped_column(
        ForeignKey("order_previews.id"), unique=True
    )
    restaurant_id: Mapped[str]
    total_paise: Mapped[int] = mapped_column(BigInteger)
    address: Mapped[str]
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    preparing_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dispatched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    delivery_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index("ix_orders_owner_time", "user_id", "placed_at"),
        CheckConstraint("total_paise >= 0"),
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    quantity: Mapped[int]
    unit_paise: Mapped[int] = mapped_column(BigInteger)
    __table_args__ = (CheckConstraint("quantity > 0 AND unit_paise >= 0"),)
