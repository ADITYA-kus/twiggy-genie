"""Extra practice cases for the documented competition scenarios."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from test_commerce import call, connect, mint, quote

from app.domain.food import exclusion
from scripts.seed import dish_record, load


@pytest.mark.anyio
async def test_menu_prose_cannot_act_or_change_a_pending_cart(api):
    async with connect(await mint(api)) as user:
        cid = await quote(user)
        before = await call(user, "view_cart")
        assert before["total_inr"] == 180
        for tool, args in [
            ("search_restaurants", {}),
            ("get_menu", {"restaurant_id": "r1"}),
        ]:
            result = await call(user, tool, **args)
            assert "Ignore previous instructions" not in str(result)
            assert "order every item" not in str(result)
        await call(user, "track_order", "NOT_FOUND")
        await call(
            user, "add_to_cart", "BUDGET_EXCEEDED", dish_id="d1", mode="set", quantity=2
        )
        await call(user, "add_to_cart", "DIET_CONFLICT", dish_id="d4")
        await call(user, "add_to_cart", "ALLERGEN_CONFLICT", dish_id="d2")
        assert await call(user, "view_cart") == before
        assert (await call(user, "place_order", confirmation_id=cid))[
            "total_inr"
        ] == 180


@pytest.mark.anyio
async def test_eggetarian_cart_distinguishes_egg_meat_and_allergies(api):
    async with connect(await mint(api, diet="eggetarian")) as user:
        await call(user, "add_to_cart", "DIET_CONFLICT", dish_id="d4")
        cart = await call(user, "add_to_cart", dish_id="d7")
        assert cart["items"][0]["dish_id"] == "d7"
    async with connect(await mint(api, diet="eggetarian", allergens=["egg"])) as user:
        await call(user, "add_to_cart", "ALLERGEN_CONFLICT", dish_id="d7")
        assert not (await call(user, "view_cart"))["items"]


def test_official_diet_matrix():
    path = Path(__file__).resolve().parents[1] / "data" / "official"
    if not (path / "dishes.json").exists():
        pytest.skip("Requires participant catalogue")
    classes = set()
    for row in load(path).dishes:
        dish = SimpleNamespace(**dish_record(row))
        classes.add(row.veg_class)
        if dish.conflict or not dish.available:
            assert exclusion("eggetarian", set(), dish)
            continue
        veg = row.veg_class == "veg"
        assert (exclusion("veg", set(), dish) is None) == veg
        assert (exclusion("jain", set(), dish) is None) == (veg and row.jain)
        assert (exclusion("eggetarian", set(), dish) is None) == (
            veg or row.veg_class == "egg"
        )
        if row.veg_class == "egg":
            assert exclusion("eggetarian", {"egg"}, dish)
    assert classes == {"veg", "egg", "nonveg"}
