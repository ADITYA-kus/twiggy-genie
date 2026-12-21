"""Load a normalized JSON catalogue or a directory of restaurants.csv and dishes.csv."""

import argparse
import asyncio
import csv
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.db.models import Dish, Restaurant
from app.db.session import Session, engine
from app.domain.food import Allergens, Label, Money, canonical, paise


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: Label
    name: Label
    description: str = ""  # Never persist or forward raw catalogue prose.


class RestaurantRow(Row):
    city: Label
    cuisine: Label
    rating: float = Field(ge=0, le=5)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    opens: str
    closes: str
    closed: bool = False

    @field_validator("opens", "closes")
    @classmethod
    def valid_time(cls, v):
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("Expected HH:MM")
        return v


class DishRow(Row):
    restaurant_id: Label
    veg_class: Literal["veg", "egg", "nonveg"]
    jain: bool
    allergens: Allergens | None = None
    available: bool = True
    spice: int = Field(ge=0, le=5)
    price: Money
    prep_min: int = Field(ge=0)

    @field_validator("allergens", mode="before")
    @classmethod
    def parse_csv(cls, v):
        if isinstance(v, str):
            return json.loads(v) if v else None
        return v


class Catalogue(BaseModel):
    restaurants: list[RestaurantRow] = Field(min_length=1)
    dishes: list[DishRow] = Field(min_length=1)


def official(path: Path, csv_export=False):
    """Map the v1 exports without changing IDs or trusting descriptive text."""

    def rows(name):
        if csv_export:
            with (path / f"{name}.csv").open(encoding="utf-8-sig", newline="") as f:
                return list(csv.DictReader(f))
        return json.loads((path / f"{name}.json").read_text(encoding="utf-8-sig"))

    restaurants = []
    for r in rows("restaurants"):
        opens, closes = r["open_hours"].split("-")
        restaurants.append(
            dict(
                **{
                    k: r[k]
                    for k in ("id", "name", "city", "cuisine", "rating", "lat", "lng")
                },
                opens=opens,
                closes=closes,
                closed={"true": False, "false": True}[str(r["is_open"]).lower()],
            )
        )
    dishes = []
    for d in rows("dishes"):
        allergens = d["allergens"]
        if csv_export:
            allergens = allergens.split(";") if allergens else []
        dishes.append(
            dict(
                **{k: d[k] for k in ("id", "name", "restaurant_id", "price")},
                allergens=allergens,
                veg_class=d["veg_type"],
                jain=d["jain_friendly"],
                spice=d["spice_level"],
                prep_min=d["prep_minutes"],
            )
        )
    return Catalogue(restaurants=restaurants, dishes=dishes)


def load(path: Path):
    if path.is_dir() and (path / "restaurants.json").exists():
        data = official(path)
        if data != official(path, csv_export=True):
            raise ValueError("Official JSON and CSV disagree")
        if len(data.restaurants) != 120 or len(data.dishes) != 3000:
            raise ValueError("Incomplete v1 catalogue")
        raw = data
    elif path.is_dir():
        raw = {}
        for name in ("restaurants", "dishes"):
            with (path / f"{name}.csv").open(encoding="utf-8-sig", newline="") as f:
                raw[name] = list(csv.DictReader(f))
    else:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    data = Catalogue.model_validate(raw)
    for rows in (data.restaurants, data.dishes):
        if len({r.id for r in rows}) != len(rows):
            raise ValueError("Duplicate source ID")
    ids = {r.id for r in data.restaurants}
    if any(d.restaurant_id not in ids for d in data.dishes):
        raise ValueError("Unknown restaurant reference")
    return data


def dish_record(d):
    allergens = None if d.allergens is None else canonical(d.allergens)
    meat = re.search(
        r"\b(chicken|mutton|pork|beef|prawn|fish)\b", d.name, re.IGNORECASE
    )
    conflict = (d.jain and d.veg_class != "veg") or (
        bool(meat) and d.veg_class != "nonveg"
    )
    # A positive, explicit warning can disqualify a record. Prose can never clear it.
    warnings = re.findall(
        r"\bcontains?\s+(peanuts?|groundnuts?|cashews?|almonds?|milk|dairy|eggs?|soy|gluten|sesame)\b",
        d.description,
        re.IGNORECASE,
    )
    if warnings and not set(canonical(warnings)).issubset(allergens or []):
        conflict = True
    return dict(
        **d.model_dump(exclude={"price", "description", "allergens"}),
        price_paise=paise(d.price),
        conflict=conflict,
        allergens=allergens,
    )


async def seed(path: Path, dataset: str, compare: Path | None = None):
    data = load(path)
    if compare:
        other = load(compare)
        for table in ("restaurants", "dishes"):
            left = {row.id: row for row in getattr(data, table)}
            right = {row.id: row for row in getattr(other, table)}
            mismatches = sorted(
                key
                for key in left.keys() | right.keys()
                if left.get(key) != right.get(key)
            )
            if mismatches:
                raise ValueError(f"{table} source mismatch on IDs {mismatches[:10]}")
    restaurants = [
        dict(**r.model_dump(exclude={"description"}), dataset=dataset)
        for r in data.restaurants
    ]
    dishes = [dish_record(d) for d in data.dishes]
    async with Session.begin() as db:
        if await db.scalar(
            select(Restaurant.id).where(Restaurant.dataset != dataset).limit(1)
        ):
            raise ValueError("Use a separate database for a different dataset")
        for model, rows in ((Restaurant, restaurants), (Dish, dishes)):
            stmt = insert(model)
            await db.execute(
                stmt.on_conflict_do_update(
                    index_elements=["id"],
                    set_={
                        col.name: stmt.excluded[col.name]
                        for col in model.__table__.columns
                        if col.name != "id"
                    },
                ),
                rows,
            )
        counts = {
            m.__tablename__: await db.scalar(select(func.count()).select_from(m))
            for m in (Restaurant, Dish)
        }
    return {
        **counts,
        "dataset": dataset,
        "cities": sorted({r.city for r in data.restaurants}),
        "conflicts": [d["id"] for d in dishes if d["conflict"]],
        "unknown_allergens": [d["id"] for d in dishes if d["allergens"] is None],
    }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument(
        "--compare",
        type=Path,
        help="Verify a second normalized export before any writes",
    )
    parser.add_argument("--dataset", required=True, choices=["demo", "official"])
    args = parser.parse_args()
    try:
        print(json.dumps(await seed(args.file, args.dataset, args.compare), indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
