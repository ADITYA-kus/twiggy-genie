from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, BigInteger, CheckConstraint, DateTime, ForeignKey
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
