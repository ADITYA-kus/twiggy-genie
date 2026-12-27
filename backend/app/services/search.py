from datetime import time
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from app.db.models import Dish, Profile, Restaurant
from app.domain import commerce
from app.domain.commerce import Refusal
from app.domain.food import Money, eligible, is_open, menu_time, paise, travel_minutes


class Filters(BaseModel):
    query: str = Field(default="", max_length=100)
    cuisine: str = Field(default="", max_length=100)
    veg_only: bool = False
    min_spice: int = Field(default=0, ge=0, le=5)
    max_price_inr: Money | None = None
    min_rating: float = Field(default=0, ge=0, le=5)
    max_eta_min: int | None = Field(default=None, ge=0)
    sort: Literal["eta", "price", "rating"] = "eta"

    @field_validator("max_price_inr")
    @classmethod
    def validate_price(cls, value):
        if value is not None:
            paise(value)
        return value


class Match(BaseModel):
    dish_id: str
    name: str
    price_inr: float
    spice: int
    eta_min: int
    veg_class: str
    jain: bool
    allergens: list[str] | None


class Result(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    dishes: list[Match]


class Menu(Result):
    hidden_count: int


class SearchResponse(BaseModel):
    city: str
    diet: str
    max_price_inr: float
    dataset: str | None
    restaurants: list[Result]
    explanation: str | None = None
    can_browse: bool = False


def explain_empty(response, rows, query, now):
    """Distinguish catalogue coverage from opening hours and eligibility."""
    city = response.city
    enabled = {r.id: r for r, _ in rows if not r.closed}
    matching = {
        r.id: r
        for r, name in rows
        if query.casefold() in f"{r.name} {r.cuisine} {name or ''}".casefold()
    }
    opened = {key for key, r in enabled.items() if is_open(r, now)}
    response.can_browse = bool(opened and query)
    messages = []
    if query and not matching:
        messages.append(f"“{query}” isn’t on the menu in {city}.")
    if not opened or (matching and not opened.intersection(matching)):
        schedule = (
            enabled
            if not opened
            else {k: r for k, r in matching.items() if k in enabled}
        )
        messages.append(
            f"All restaurants in {city} are closed right now."
            if not opened
            else "The matching restaurants are closed right now."
        )
        if schedule:
            clock = menu_time(now)
            start = min(
                (r.opens for r in schedule.values()), key=lambda s: (s <= clock, s)
            )
            label = time.fromisoformat(start).strftime("%I:%M %p").lstrip("0")
            day = "tomorrow" if start <= clock else "today"
            messages.append(f"The next opening is {day} at {label} IST.")
    if not messages:
        messages.append(
            "No available dishes match all your filters. Try a different dish or check your budget and delivery time."
        )
    response.explanation = " ".join(messages)


async def city_reference(db, city_name):
    return (
        await db.execute(
            select(
                func.avg(Restaurant.lat),
                func.avg(Restaurant.lng),
                func.min(Restaurant.dataset),
            ).where(func.lower(Restaurant.city) == city_name.lower())
        )
    ).one()


async def search(
    db, user_id, filters: Filters, restaurant_id=None, *, limits=None, cuisines=None
):
    profile = await db.get(Profile, user_id)
    ceiling = profile.budget_paise
    if limits:
        ceiling = limits.ceiling(ceiling)
    if filters.max_price_inr is not None:
        ceiling = min(ceiling, paise(filters.max_price_inr))
    city = func.lower(Restaurant.city) == profile.city.lower()
    # A city-only profile uses the mean of all its restaurants, independent of filters.
    lat, lng, dataset = await city_reference(db, profile.city)
    response = SearchResponse(
        city=profile.city,
        diet=profile.diet,
        max_price_inr=ceiling / 100,
        dataset=dataset,
        restaurants=[],
    )
    if lat is None:
        response.explanation = (
            f"We don’t have menus for {profile.city}. Check the city in your profile."
        )
        return response
    stmt = (
        select(Restaurant, Dish)
        .join(Dish)
        .where(
            city,
            Restaurant.rating >= filters.min_rating,
            Dish.price_paise <= ceiling,
            Dish.spice >= filters.min_spice,
            Dish.available.is_(True),
        )
    )
    if restaurant_id is not None:
        stmt = stmt.where(Restaurant.id == restaurant_id)
    now = commerce.now()
    by_id = {}
    for r, d in (await db.execute(stmt)).all():
        if not is_open(r, now) or not eligible(profile.diet, set(profile.allergens), d):
            continue
        if limits and not eligible(limits.diet, set(limits.allergens), d):
            continue
        if filters.veg_only and d.veg_class != "veg":
            continue
        eta = d.prep_min + travel_minutes((lat, lng), (r.lat, r.lng))
        if limits and limits.max_eta_min is not None and eta > limits.max_eta_min:
            continue
        # Keep the web filter choices stable across queries and the result cap.
        if cuisines is not None and r.cuisine.strip():
            cuisines.add(r.cuisine.strip())
        if filters.cuisine.strip().casefold() not in r.cuisine.casefold():
            continue
        if (
            filters.query.strip().casefold()
            not in f"{r.name} {r.cuisine} {d.name}".casefold()
        ):
            continue
        if filters.max_eta_min is not None and eta > filters.max_eta_min:
            continue
        if r.id not in by_id:
            by_id[r.id] = Result(
                restaurant_id=r.id,
                name=r.name,
                cuisine=r.cuisine,
                rating=r.rating,
                dishes=[],
            )
        by_id[r.id].dishes.append(
            Match(
                dish_id=d.id,
                name=d.name,
                price_inr=d.price_paise / 100,
                spice=d.spice,
                eta_min=eta,
                veg_class=d.veg_class,
                jain=d.jain,
                allergens=d.allergens,
            )
        )

    def dish_key(item):
        return (
            item.price_inr if filters.sort == "price" else item.eta_min,
            item.dish_id,
        )

    for r in by_id.values():
        r.dishes.sort(key=dish_key)

    def rank(r):
        return (
            -r.rating if filters.sort == "rating" else dish_key(r.dishes[0])[0],
            r.restaurant_id,
        )

    response.restaurants = sorted(by_id.values(), key=rank)[:10]
    if not by_id and restaurant_id is None:
        rows = (
            await db.execute(select(Restaurant, Dish.name).outerjoin(Dish).where(city))
        ).all()
        explain_empty(response, rows, filters.query.strip(), now)
    return response


async def menu(db, user_id, restaurant_id, filters: Filters, *, limits=None):
    restaurant = await db.get(Restaurant, restaurant_id)
    profile = await db.get(Profile, user_id)
    if not restaurant or restaurant.city.casefold() != profile.city.casefold():
        raise Refusal(
            "NOT_FOUND",
            "Restaurant not found in your city.",
            "Search for a restaurant.",
            404,
        )
    if not is_open(restaurant, commerce.now()):
        raise Refusal(
            "RESTAURANT_CLOSED", "Restaurant is closed.", "Choose an open restaurant."
        )
    found = await search(db, user_id, filters, restaurant_id, limits=limits)
    dishes = found.restaurants[0].dishes if found.restaurants else []
    count = await db.scalar(
        select(func.count())
        .select_from(Dish)
        .where(Dish.restaurant_id == restaurant_id)
    )
    return Menu(
        restaurant_id=restaurant_id,
        name=restaurant.name,
        cuisine=restaurant.cuisine,
        rating=restaurant.rating,
        dishes=dishes,
        hidden_count=count - len(dishes),
    )
