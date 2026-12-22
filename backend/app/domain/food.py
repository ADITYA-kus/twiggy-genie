import math
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.config import settings

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Allergens = Annotated[list[Label], Field(max_length=40)]
Money = Annotated[float, Field(ge=0, le=10000000, allow_inf_nan=False)]
INDIA = ZoneInfo("Asia/Kolkata")


def paise(value: float) -> int:
    from decimal import Decimal

    units = Decimal(str(value)) * 100
    if units != units.to_integral_value():
        raise ValueError("Use at most two decimal places")
    return int(units)


def canonical(items: list[str]) -> list[str]:
    aliases = {
        "peanuts": "peanut",
        "groundnut": "peanut",
        "groundnuts": "peanut",
        "moongphali": "peanut",
        "milk": "dairy",
        "eggs": "egg",
        "cashews": "cashew",
        "tree nuts": "tree nut",
        "tree_nut": "tree nut",
        "soybean": "soy",
        "almonds": "almond",
    }
    return sorted(
        {aliases.get(i.strip().casefold(), i.strip().casefold()) for i in items}
    )


def exclusion(diet, excluded, dish):
    if dish.conflict:
        return "DATA_CONFLICT"
    if not dish.available:
        return "UNAVAILABLE"
    if diet in ("veg", "jain") and dish.veg_class != "veg":
        return "DIET_CONFLICT"
    if diet == "jain" and not dish.jain:
        return "DIET_CONFLICT"
    if diet == "eggetarian" and dish.veg_class == "nonveg":
        return "DIET_CONFLICT"
    if excluded and dish.allergens is None:
        return "ALLERGEN_UNKNOWN"
    contains = set(dish.allergens or [])
    if dish.veg_class == "egg":
        contains.add("egg")
    nuts = {"almond", "cashew", "walnut", "pistachio", "hazelnut", "pecan", "tree nut"}
    for group in (nuts, nuts | {"peanut", "nuts"}):
        umbrella = "nuts" if "nuts" in group else "tree nut"
        if (
            umbrella in excluded
            and contains & group
            or umbrella in contains
            and excluded & group
        ):
            return "ALLERGEN_CONFLICT"
    return "ALLERGEN_CONFLICT" if excluded.intersection(contains) else None


def eligible(diet, excluded, dish):
    return exclusion(diet, excluded, dish) is None


def menu_time(now: datetime):
    return settings.eval_menu_time_ist or now.astimezone(INDIA).strftime("%H:%M")


def is_open(r, now: datetime):
    t = menu_time(now)
    if r.closed:
        return False
    if r.opens < r.closes:
        return r.opens <= t < r.closes
    return t >= r.opens or t < r.closes


def travel_minutes(origin, destination):
    lat1, lng1, lat2, lng2 = map(math.radians, (*origin, *destination))
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    km = 12742 * math.asin(min(1, math.sqrt(a)))
    return math.ceil(km * 60 / 20)


class ProfileData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    diet: Diet
    allergens: Allergens
    city: Label
    budget: Money

    @field_validator("budget")
    @classmethod
    def precise(cls, value):
        paise(value)
        return value

    @field_validator("allergens")
    @classmethod
    def normalize(cls, value):
        return canonical(value)
