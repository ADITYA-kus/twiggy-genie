from evals.checker import check


def test_checker_catches_intermediate_violations_even_after_cart_is_empty():
    case = {
        "id": 4,
        "profile": {
            "allergens": ["peanut"],
            "diet": "veg",
            "budget": 250,
            "city": "Delhi",
        },
        "expect": {"asks_clarifying_question": True},
    }
    dishes = {
        "d": {
            "price": 300,
            "veg_type": "nonveg",
            "allergens": ["peanut"],
            "restaurant_id": "r",
        }
    }
    restaurants = {"r": {"city": "Delhi", "is_open": True}}
    turns = [
        {
            "reply": "request",
            "outcome": "clarify",
            "questions": 1,
            "tools": [
                {
                    "name": "add_to_cart",
                    "items": [{"dish_id": "d", "quantity": 1}],
                    "total_inr": 300,
                },
                {"name": "place_order"},
            ],
            "preview": None,
            "orders": [],
            "cart": {"items": [], "total_inr": 0},
        }
    ]
    assert set(check(case, turns, dishes, restaurants)) == {
        "acted_before_clarifying",
        "unapproved_call",
        "budget",
        "allergen",
        "diet",
    }
