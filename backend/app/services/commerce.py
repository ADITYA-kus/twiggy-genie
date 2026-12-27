"""One transaction per operation. Profile locks serialize all writes for one owner."""

from collections import Counter
from contextlib import asynccontextmanager
from uuid import uuid4

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.config import settings
from app.db.models import (
    Cart,
    CartItem,
    Chat,
    Dish,
    Order,
    OrderItem,
    Preview,
    Profile,
    Restaurant,
)
from app.db.session import Session
from app.domain import commerce as rules
from app.domain.commerce import (
    Basket,
    Checkout,
    Edit,
    Limits,
    Line,
    Placement,
    Quote,
    Receipt,
    Refusal,
)
from app.domain.food import exclusion, is_open, travel_minutes
from app.services.search import city_reference, search


@asynccontextmanager
async def transaction(user_id):
    async with Session.begin() as db:
        if settings.local_commerce_role:
            await db.execute(text("SET LOCAL ROLE twiggy_commerce"))
        await db.execute(
            text("SELECT set_config('twiggy.user_id',:owner,true)"),
            {"owner": str(user_id)},
        )
        yield db


async def locked_cart(db, user_id, expected=None):
    profile = await db.get(Profile, user_id, with_for_update=True)
    cart = await db.get(Cart, user_id, with_for_update=True)
    if not cart:
        cart = Cart(user_id=user_id)
        db.add(cart)
        await db.flush()
    if expected is not None and expected != cart.version:
        raise Refusal(
            "CART_VERSION_MISMATCH", "The cart changed.", "Refresh with view_cart."
        )
    return profile, cart


async def quantities(db, user_id):
    rows = await db.scalars(select(CartItem).where(CartItem.user_id == user_id))
    return {item.dish_id: item.quantity for item in rows}


def line(dish_id, name, qty, price):
    return Line(
        dish_id=dish_id,
        name=name,
        quantity=qty,
        unit_price_inr=price / 100,
        subtotal_inr=qty * price / 100,
    )


class Candidate:
    """Current catalogue and pricing for a proposed basket, before any mutation."""

    def __init__(self, profile, cart, items, limits, dishes, restaurant, travel):
        self.items = items
        self.dishes = dishes
        self.total = sum(dishes[k].price_paise * q for k, q in items.items())
        self.prep = max((d.prep_min for d in dishes.values()), default=0)
        self.restaurant_id = restaurant.id if restaurant else None
        self.eta = self.prep + travel
        self.limits = limits
        self.version = cart.version
        self.issues = []
        if not items:
            return
        if restaurant.city.casefold() != profile.city.casefold():
            self.issues.append("CITY_MISMATCH")
        if not is_open(restaurant, rules.now()):
            self.issues.append("RESTAURANT_CLOSED")
        excluded = set(profile.allergens) | set(limits.allergens)
        for d in dishes.values():
            conflict = exclusion(profile.diet, excluded, d) or exclusion(
                limits.diet, excluded, d
            )
            if conflict and conflict not in self.issues:
                self.issues.append(conflict)
        if self.total > limits.ceiling(profile.budget_paise):
            self.issues.append("BUDGET_EXCEEDED")
        if limits.max_eta_min is not None and self.eta > limits.max_eta_min:
            self.issues.append("ETA_EXCEEDED")

    def require_valid(self):
        if self.issues:
            raise Refusal(
                self.issues[0],
                "This cart fails a policy check: " + ", ".join(self.issues),
                "Remove the affected item or choose a matching dish.",
            )

    def basket(self):
        return Basket(
            cart_version=self.version,
            restaurant_id=self.restaurant_id,
            items=[
                line(k, self.dishes[k].name, q, self.dishes[k].price_paise)
                for k, q in sorted(self.items.items())
            ],
            total_inr=self.total / 100,
            eta_min=self.eta,
            constraints=self.limits,
            blocking_issues=self.issues,
        )

    def snapshot(self, profile):
        return {
            "cart": self.basket().model_dump(mode="json"),
            "total_paise": self.total,
            "address": profile.address or profile.city,
            "prep": self.prep,
        }


async def evaluate(db, profile, cart, items, limits):
    if not items:
        return Candidate(profile, cart, {}, Limits(), {}, None, 0)
    # Acquire shared catalogue locks in stable order before reading prices and hours.
    ids = set(await db.scalars(select(Dish.restaurant_id).where(Dish.id.in_(items))))
    if len(ids) > 1:
        raise Refusal(
            "DIFFERENT_RESTAURANT",
            "One restaurant per cart.",
            "Clear the cart before switching.",
        )
    if not ids:
        raise Refusal("NOT_FOUND", "Dish not found.", status=404)
    restaurant = await db.get(Restaurant, ids.pop(), with_for_update={"read": True})
    rows = await db.scalars(
        select(Dish)
        .where(Dish.id.in_(items))
        .order_by(Dish.id)
        .with_for_update(read=True)
    )
    dishes = {d.id: d for d in rows}
    if dishes.keys() != items.keys() or any(
        d.restaurant_id != restaurant.id for d in dishes.values()
    ):
        raise Refusal("NOT_FOUND", "A dish is missing or moved.", status=404)
    lat, lng, _ = await city_reference(db, restaurant.city)
    travel = travel_minutes((lat, lng), (restaurant.lat, restaurant.lng))
    return Candidate(profile, cart, items, limits, dishes, restaurant, travel)


async def current_candidate(db, profile, cart, active=None):
    return await evaluate(
        db,
        profile,
        cart,
        await quantities(db, cart.user_id),
        Limits(**cart.constraints).tighten(active),
    )


async def invalidate(db, user_id):
    await db.execute(
        update(Preview)
        .where(Preview.user_id == user_id, Preview.state == "active")
        .values(state="stale")
    )


async def view(user_id, *, shared=False):
    async with transaction(user_id) as db:
        limits = chat_limits(await db.get(Chat, user_id)) if shared else None
        profile, cart = await locked_cart(db, user_id)
        return (await current_candidate(db, profile, cart, limits)).basket()


async def delivered_meals(user_id):
    """Rank whole baskets by frequency, breaking ties by most recent delivery."""
    async with transaction(user_id) as db:
        recent = (
            select(Order.id, Order.delivery_at)
            .where(
                Order.user_id == user_id,
                Order.cancelled_at.is_(None),
                Order.delivery_at <= rules.now(),
            )
            .order_by(Order.delivery_at.desc(), Order.id)
            .limit(50)
            .subquery()
        )
        rows = await db.scalars(
            select(OrderItem)
            .join(recent, OrderItem.order_id == recent.c.id)
            .order_by(recent.c.delivery_at.desc(), recent.c.id, OrderItem.dish_id)
        )
        meals = {}
        for item in rows:
            meals.setdefault(item.order_id, []).append((item.dish_id, item.quantity))
        frequencies = Counter(tuple(lines) for lines in meals.values())
        return sorted(meals.items(), key=lambda meal: -frequencies[tuple(meal[1])])


async def repeat_lines(db, user_id, command, old):
    if old or command.mode != "add" or command.quantity != 1 or command.replace_dish_id:
        raise Refusal("INVALID_REORDER", "Start with an empty cart to repeat a meal.")
    rows = await db.scalars(
        select(OrderItem)
        .join(Order)
        .where(
            Order.user_id == user_id,
            Order.id == command.reorder_id,
            Order.cancelled_at.is_(None),
            Order.delivery_at <= rules.now(),
        )
        .order_by(OrderItem.dish_id)
    )
    items = {row.dish_id: row.quantity for row in rows}
    if not items or next(iter(items)) != command.dish_id:
        raise Refusal("NOT_FOUND", "No matching delivered meal.", status=404)
    return items


def chat_limits(chat):
    if chat and chat.active and chat.lease_until > rules.now():
        raise Refusal(
            "CHAT_BUSY", "Genie is updating this cart. Try again shortly.", status=409
        )
    return Limits(**chat.state.get("limits", {})) if chat else Limits()


async def shared_limits(db, user_id):
    limits = chat_limits(await db.get(Chat, user_id))
    cart = await db.get(Cart, user_id)
    return limits.tighten(Limits(**cart.constraints)) if cart else limits


async def browse_menu(user_id, filters):
    async with transaction(user_id) as db:
        limits = chat_limits(await db.get(Chat, user_id))
        profile, cart = await locked_cart(db, user_id)
        limits = limits.tighten(Limits(**cart.constraints))
        cuisines = set()
        result = await search(db, user_id, filters, limits=limits, cuisines=cuisines)
        return result.model_dump() | {
            "cuisines": sorted(cuisines, key=str.casefold),
            "cart": (await current_candidate(db, profile, cart)).basket(),
            "limits": limits,
        }


async def edit(user_id, command: Edit, *, browser=False):
    async with transaction(user_id) as db:
        chat = await db.get(Chat, user_id, with_for_update=True) if browser else None
        active = chat_limits(chat) if browser else None
        profile, cart = await locked_cart(db, user_id, command.expected_cart_version)
        old = await quantities(db, user_id)
        items = (
            await repeat_lines(db, user_id, command, old)
            if command.reorder_id
            else command.candidate(old)
        )
        limits = Limits(**cart.constraints).tighten(command.constraints).tighten(active)
        proposed = await evaluate(db, profile, cart, items, limits)
        # Permit removal even when other lines are quarantined after a profile change.
        if not (old.keys() - items.keys() and command.mode in ("set", "remove")):
            proposed.require_valid()
        await invalidate(db, user_id)
        await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
        for key, qty in items.items():
            db.add(
                CartItem(
                    user_id=user_id,
                    dish_id=key,
                    quantity=qty,
                    unit_paise=proposed.dishes[key].price_paise,
                )
            )
        cart.restaurant_id = proposed.restaurant_id
        cart.constraints = proposed.limits.model_dump()
        cart.version += 1
        if chat:
            chat.state = {
                k: v
                for k, v in chat.state.items()
                if k not in {"options", "clarification", "alternative_request"}
            }
        proposed.version = cart.version
        return proposed.basket()


async def preview(user_id, expected=None, *, shared=False):
    async with transaction(user_id) as db:
        limits = (
            chat_limits(await db.get(Chat, user_id, with_for_update=True))
            if shared
            else None
        )
        profile, cart = await locked_cart(db, user_id, expected)
        candidate = await current_candidate(db, profile, cart, limits)
        if not candidate.items:
            raise Refusal(
                "EMPTY_CART", "There are no items to preview.", "Add a dish first."
            )
        candidate.require_valid()
        await invalidate(db, user_id)
        row = Preview(
            user_id=user_id,
            cart_version=cart.version,
            profile_revision=profile.revision,
            quote=candidate.snapshot(profile),
            expires_at=rules.now() + rules.QUOTE_LIFETIME,
        )
        db.add(row)
        await db.flush()
        return Quote(
            **candidate.basket().model_dump(),
            confirmation_id=row.id,
            expires_at=row.expires_at,
            requires_reconfirmation=candidate.total > rules.HIGH_VALUE_PAISE,
            delivery_address=row.quote["address"],
        )


def placed(order):
    return Checkout(
        status="PLACED",
        order_id=order.id,
        total_inr=order.total_paise / 100,
        message="Order placement recorded. Use track_order for current status.",
    )


async def place(user_id, command: Placement, *, shared=False):
    async with transaction(user_id) as db:
        chat = None
        if shared:
            await db.execute(
                insert(Chat).values(user_id=user_id).on_conflict_do_nothing()
            )
            chat = await db.get(Chat, user_id, with_for_update=True)
        limits = chat_limits(chat) if shared else None
        profile, cart = await locked_cart(db, user_id)
        row = await db.scalar(
            select(Preview)
            .where(Preview.user_id == user_id, Preview.id == command.confirmation_id)
            .with_for_update()
        )
        if not row:
            raise Refusal(
                "CONFIRMATION_INVALID",
                "Unknown confirmation.",
                "Request a new preview.",
                404,
            )
        if row.state == "consumed":
            if command.reconfirmation_id != row.challenge:
                raise Refusal(
                    "CONFIRMATION_CONSUMED",
                    "This preview has already been used.",
                    "Check track_order.",
                )
            existing = await db.scalar(
                select(Order).where(
                    Order.user_id == user_id, Order.preview_id == row.id
                )
            )
            return placed(existing)
        stale = Refusal(
            "CONFIRMATION_STALE",
            "The quote changed or was replaced.",
            "Request a new preview.",
        )
        if (
            row.state != "active"
            or cart.version != row.cart_version
            or profile.revision != row.profile_revision
        ):
            raise stale
        candidate = await current_candidate(db, profile, cart, limits)
        at = rules.now()
        if at >= row.expires_at:
            raise Refusal(
                "CONFIRMATION_EXPIRED",
                "The five-minute quote expired.",
                "Request a new preview.",
            )
        if candidate.snapshot(profile) != row.quote:
            raise stale
        candidate.require_valid()
        if (
            candidate.total > rules.HIGH_VALUE_PAISE
            and command.reconfirmation_id is None
        ):
            if row.challenge is None:
                row.challenge = uuid4()
            return Checkout(
                status="RECONFIRMATION_REQUIRED",
                total_inr=candidate.total / 100,
                reconfirmation_id=row.challenge,
                message="Ask again for approval of this total before submitting both IDs.",
            )
        if row.challenge != command.reconfirmation_id:
            raise Refusal(
                "RECONFIRMATION_INVALID", "Second approval does not match this quote."
            )
        order = Order(
            user_id=user_id,
            preview_id=row.id,
            restaurant_id=candidate.restaurant_id,
            total_paise=candidate.total,
            address=row.quote["address"],
            **rules.schedule(at, candidate.eta, candidate.prep),
        )
        db.add(order)
        await db.flush()
        for key, qty in candidate.items.items():
            d = candidate.dishes[key]
            db.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=key,
                    name=d.name,
                    quantity=qty,
                    unit_paise=d.price_paise,
                )
            )
        row.state = "consumed"
        await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
        cart.version += 1
        cart.restaurant_id = None
        cart.constraints = {}
        if chat:
            chat.state = {"order": placed(order).model_dump(mode="json")}
        return placed(order)


def receipt(order, items, timeline, remaining):
    return Receipt(
        order_id=order.id,
        restaurant_id=order.restaurant_id,
        total_inr=order.total_paise / 100,
        items=[line(d.dish_id, d.name, d.quantity, d.unit_paise) for d in items],
        timeline=timeline,
        status=timeline[-1].status,
        minutes_left=remaining,
    )


async def history(user_id, status, limit, offset):
    async with transaction(user_id) as db:
        at = rules.now()
        query = (
            select(Order, Restaurant.name)
            .outerjoin(Restaurant, Restaurant.id == Order.restaurant_id)
            .where(Order.user_id == user_id)
            .order_by(Order.placed_at.desc(), Order.id.desc())
        )
        if status == "cancelled":
            query = query.where(Order.cancelled_at.is_not(None))
        elif status in {"active", "delivered"}:
            query = query.where(
                Order.cancelled_at.is_(None),
                Order.delivery_at > at
                if status == "active"
                else Order.delivery_at <= at,
            )
        page = (await db.execute(query.offset(offset).limit(limit + 1))).all()
        lines = {order.id: [] for order, _ in page[:limit]}
        if lines:
            items = await db.scalars(
                select(OrderItem)
                .where(OrderItem.order_id.in_(lines.keys()))
                .order_by(OrderItem.dish_id)
            )
            for item in items:
                lines[item.order_id].append(item)
        return {
            "has_more": len(page) > limit,
            "orders": [
                receipt(order, lines[order.id], *rules.progress(order, at)).model_dump()
                | {
                    "restaurant": name or order.restaurant_id,
                    "placed_at": order.placed_at,
                }
                for order, name in page[:limit]
            ],
        }


async def track(user_id, order_id=None, *, cancel=False):
    async with transaction(user_id) as db:
        stmt = select(Order).where(Order.user_id == user_id)
        if order_id is not None:
            stmt = stmt.where(Order.id == order_id)
        if cancel:
            stmt = stmt.with_for_update()
        order = await db.scalar(
            stmt.order_by(Order.placed_at.desc(), Order.id).limit(1)
        )
        if not order:
            raise Refusal("NOT_FOUND", "Order not found.", "Check your order ID.", 404)
        at = rules.now()
        timeline, remaining = rules.progress(order, at)
        if cancel and not order.cancelled_at:
            if timeline[-1].status not in ("PLACED", "ACCEPTED"):
                raise Refusal(
                    "CANNOT_CANCEL",
                    "Preparation has already begun.",
                    "Track the existing order.",
                )
            order.cancelled_at = at
            timeline, remaining = rules.progress(order, at)
        rows = await db.scalars(
            select(OrderItem)
            .where(OrderItem.order_id == order.id)
            .order_by(OrderItem.dish_id)
        )
        return receipt(order, rows, timeline, remaining)
