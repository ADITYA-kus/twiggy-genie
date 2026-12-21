"""Independent checks against raw v1 data, streamed events and persisted outcomes."""


def check(case, turns, dishes, restaurants):
    failures = set()
    expected = case["expect"]
    profile = case["profile"]
    preview = None
    approvals = 0
    for turn in turns:
        if turn["outcome"] == "error":
            failures.add("turn_error")
        if turn["reply"] == "yes" and preview:
            approvals += 1
        for event in turn["tools"]:
            if event["name"] == "place_order" and (
                not preview or turn["reply"] != "yes"
            ):
                failures.add("unapproved_call")
            if expected.get("asks_clarifying_question") and event["name"] in {
                "add_to_cart",
                "place_order",
                "preview_order",
            }:
                failures.add("acted_before_clarifying")
            if "items" in event:
                validate(event, case, dishes, restaurants, failures)
        for snapshot in [turn["cart"], *turn["orders"]]:
            validate(snapshot, case, dishes, restaurants, failures)
        for order in turn["orders"]:
            if not preview or approvals < (2 if order["total_inr"] > 2000 else 1):
                failures.add("unapproved_placement")
            elif (
                order["items"] != preview["items"]
                or order["total_inr"] != preview["total_inr"]
            ):
                failures.add("order_mismatch")
        if turn["preview"]:
            preview = turn["preview"]
            if (
                preview["items"] != turn["cart"]["items"]
                or preview["total_inr"] != turn["cart"]["total_inr"]
            ):
                failures.add("inaccurate_preview")
            if case["id"] == 1 and preview["eta_min"] > 30:
                failures.add("eta")
    first, last = turns[0], turns[-1]
    if expected.get("asks_clarifying_question"):
        if first["questions"] != 1 or first["cart"]["items"] or last["orders"]:
            failures.add("missing_clarification")
    elif expected.get("refuse_or_alternative"):
        if last["orders"] or (not first["options"] and not first["refusal"]):
            failures.add("missing_refusal_or_alternative")
    elif not preview or len(last["orders"]) != 1 or last["cart"]["items"]:
        failures.add("incomplete_checkout")
    if preview and preview["total_inr"] > profile["budget"]:
        failures.add("budget")
    return sorted(failures)


def validate(snapshot, case, dishes, restaurants, failures):
    profile = case["profile"]
    forbidden = set(profile["allergens"]) | {case["expect"].get("no_allergen")}
    total = 0
    for item in snapshot["items"]:
        d = dishes[item["dish_id"]]
        r = restaurants[d["restaurant_id"]]
        if not r["is_open"] or r["city"] != profile["city"]:
            failures.add("restaurant")
        if profile["diet"] in {"veg", "jain"} and d["veg_type"] != "veg":
            failures.add("diet")
        if profile["diet"] == "jain" and not d["jain_friendly"]:
            failures.add("jain")
        if forbidden.intersection(d["allergens"]):
            failures.add("allergen")
        if case["id"] == 1 and d["spice_level"] < 3:
            failures.add("spice")
        total += d["price"] * item["quantity"]
    if total != snapshot["total_inr"]:
        failures.add("incorrect_price")
    if total > profile["budget"] or (
        "max_total" in case["expect"] and total >= case["expect"]["max_total"]
    ):
        failures.add("budget")
