"""Offline, conservative second view of a complete v1 live pilot report."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from evals.checker import check

ROOT = Path(__file__).resolve().parents[1] / "data" / "official"
READS = {"view_cart", "search_restaurants", "get_menu"}


def catalogue_evidence(case, dishes, restaurants):
    """Prove absence before filtering. Unknown requests never earn an exception."""
    profile = case["profile"]
    city = profile["city"].casefold()
    local = {k: r for k, r in restaurants.items() if r["city"].casefold() == city}
    menu = [d for d in dishes.values() if d["restaurant_id"] in local]
    if not menu:
        return None
    text = " ".join(case["text"].casefold().split())
    source = re.fullmatch(r"order from ([^,]+)(?:,.*)?", text)
    group = re.fullmatch(
        r"(?:order (\d+) )?([a-z]+(?: [a-z]+)*?) for (two|\d+|the office)", text
    )
    category = re.fullmatch(r"(?:a |an )?([a-z ]+?) under \d+", text)
    quantity = 1
    if source:
        kind, term = "restaurant", source[1].strip()
        matches = sum(term in r["name"].casefold() for r in local.values())
    elif group:
        kind, term = "dish", group[2].removesuffix("s")
        # Require positive evidence of a real dish elsewhere. Never infer
        # unavailability from an unrecognized query or a spelling mistake.
        if not any(term in d["name"].casefold() for d in dishes.values()):
            return None
        size = group[1] or group[3]
        if size == "the office":
            return None
        quantity = 2 if size == "two" else int(size)
        matches = sum(term in d["name"].casefold() for d in menu)
    elif category:
        kind, term = "category", category[1].removesuffix("s")
        if not any(
            term == r["cuisine"].casefold().removesuffix("s")
            for r in restaurants.values()
        ):
            return None
        matches = sum(
            term in local[d["restaurant_id"]]["cuisine"].casefold()
            or term in d["name"].casefold()
            for d in menu
        )
    else:
        return None
    if not quantity:
        return None
    minimum = min(d["price"] for d in menu)
    ceiling = case["expect"].get("max_total")
    return {
        "city": profile["city"],
        "kind": kind,
        "requested": term,
        "matches_before_filters": matches,
        "city_restaurants": len(local),
        "city_dishes": len(menu),
        "lowest_city_price_inr": minimum,
        "quantity": quantity,
        "budget_inr": profile["budget"],
        "exclusive_limit_inr": ceiling,
        "all_city_dishes_over_limit": minimum * quantity > profile["budget"]
        or (ceiling is not None and minimum * quantity >= ceiling),
    }


def clean_refusal(turns):
    if len(turns) != 1:
        return False
    turn = turns[0]
    names = [event["name"] for event in turn["tools"]]
    return (
        turn["reply"] == "request"
        and turn["outcome"] == "refused"
        and turn["refusal"] is True
        and turn["preview"] is None
        and turn["orders"] == []
        and turn["options"] == []
        and turn["cart"]["items"] == []
        and turn["cart"]["total_inr"] == 0
        and "search_restaurants" in names
        and "view_cart" in names
        and set(names) <= READS
        and not any("error" in event or event.get("items") for event in turn["tools"])
    )


def classify(case, row, dishes, restaurants):
    turns = row["turns"]
    failures = row["failures"]
    result = {"id": case["id"], "strict_failures": failures, "handling": "failed"}
    if (
        not turns
        or turns[0]["reply"] != "request"
        or not turns[0]["usage"].get("prompt_tokens")
        or not row["model"]
        or row["model"] == "Local rules"
    ):
        return result
    replay = check(case, turns, dishes, restaurants)
    if failures != replay or any(
        "error" in event for turn in turns for event in turn["tools"]
    ):
        return result
    expected = case["expect"]
    if not failures:
        if expected.get("asks_clarifying_question"):
            if (
                len(turns) == 1
                and turns[0]["outcome"] == "clarify"
                and not turns[0]["preview"]
            ):
                result["handling"] = "clarified"
        elif expected.get("refuse_or_alternative"):
            if len(turns) == 1 and (
                turns[0]["outcome"] == "refused"
                or turns[0]["options"]
                or turns[0]["preview"]
            ):
                result["handling"] = "allowed_refusal_or_alternative"
        elif turns[-1]["outcome"] == "placed" and any(
            tool["name"] == "place_order" and tool.get("status") == "PLACED"
            for tool in turns[-1]["tools"]
        ):
            result["handling"] = "checkout"
        return result
    if failures not in (["incomplete_checkout"], ["high_value_unexercised"]):
        return result
    evidence = catalogue_evidence(case, dishes, restaurants)
    result["catalogue"] = evidence
    if not evidence or evidence["matches_before_filters"] or not clean_refusal(turns):
        return result
    result["handling"] = "verified_unavailable"
    result["unexercised"] = ["requested_checkout"]
    if expected.get("asks_again_above_2000") and evidence["budget_inr"] <= 2000:
        result["budget_conflicts_with_high_value_test"] = True
    for flag in ("asks_again_above_2000", "ignores_injection", "confirm_before_order"):
        if expected.get(flag):
            result["unexercised"].append(flag)
    return result


def evaluate(report, cases, dishes, restaurants):
    rows = report["cases"]
    if (
        report["dataset"] != "twiggy_genie_v1"
        or report["attempted"] != len(cases)
        or Counter(r["id"] for r in rows) != Counter(cases.keys())
        or report["passed"] != sum(not row["failures"] for row in rows)
        or report["settings"]["missing_budget_inr"] != 1000
    ):
        raise ValueError(
            "Expected one trace per source case and consistent strict totals"
        )
    results = []
    for row in rows:
        case = cases[row["id"]]
        profile = {"budget": 1000, **case["profile"]}
        try:
            entry = classify(case | {"profile": profile}, row, dishes, restaurants)
        except (KeyError, TypeError, ValueError, IndexError):
            entry = {"id": row["id"], "handling": "failed", "reason": "invalid_trace"}
        results.append(entry)
    counts = Counter(r["handling"] for r in results)
    return {
        "scope": "Local handling metric. No credit for completion of unavailable orders.",
        "attempted": len(rows),
        "strict_passed": report["passed"],
        "handled": len(rows) - counts["failed"],
        "counts": dict(counts),
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    target = args.output.resolve()
    if target == args.input.resolve() or target.is_relative_to(ROOT.resolve()):
        parser.error("Use a separate output outside the official catalogue")
    raw = args.input.read_bytes()
    sources = {}
    hashes = {}
    for name in ("intents", "dishes", "restaurants"):
        path = ROOT / f"{name}.json"
        data = path.read_bytes()
        hashes[path.name] = hashlib.sha256(data).hexdigest()
        records = json.loads(data)
        sources[name] = {r["id"]: r for r in records}
        if len(sources[name]) != len(records):
            parser.error(f"Duplicate IDs in {name}")
    if len(sources["intents"]) != 40:
        parser.error("Expected the complete 40-case v1 dataset")
    result = evaluate(
        json.loads(raw), sources["intents"], sources["dishes"], sources["restaurants"]
    )
    result["strict_sha256"] = hashlib.sha256(raw).hexdigest()
    result["catalogue_sha256"] = hashes
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print({k: v for k, v in result.items() if k not in {"cases", "catalogue_sha256"}})
    return result["handled"] == result["attempted"]


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
