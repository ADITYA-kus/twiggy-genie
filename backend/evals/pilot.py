"""Run a pilot or official cases locally. Omit cookies, addresses and raw messages."""

import argparse
import asyncio
import json
import secrets
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.api.identity import COOKIE, digest
from app.db.models import Order, OrderItem, Restaurant, Token
from app.db.session import Session, engine
from evals.checker import check

BASE = "http://127.0.0.1:8010"
ROOT = Path(__file__).resolve().parents[1] / "data/official"
IDS = [1, 2, 3, 4, 7]


def load(name):
    return {
        row["id"]: row
        for row in json.loads((ROOT / f"{name}.json").read_text(encoding="utf-8-sig"))
    }


def summary(data):
    return {
        "total_inr": data["total_inr"],
        "items": [
            {"dish_id": i["dish_id"], "quantity": i["quantity"]} for i in data["items"]
        ],
        "eta_min": data["eta_min"],
    }


async def orders(client):
    async with Session() as db:
        owner = await db.scalar(
            select(Token.user_id).where(Token.digest == digest(client.cookies[COOKIE]))
        )
        if not owner:
            raise RuntimeError("Database differs from web service")
        results = []
        for order in await db.scalars(select(Order).where(Order.user_id == owner)):
            rows = await db.scalars(
                select(OrderItem)
                .where(OrderItem.order_id == order.id)
                .order_by(OrderItem.dish_id)
            )
            results.append(
                {
                    "items": [
                        {"dish_id": r.dish_id, "quantity": r.quantity} for r in rows
                    ],
                    "total_inr": order.total_paise / 100,
                }
            )
        return results


async def exercise(case, row, live=False):
    async with httpx.AsyncClient(
        base_url=BASE,
        headers={"Origin": BASE, "X-Twiggy": "web"},
        timeout=45,
        trust_env=False,
    ) as client:
        signup = {
            "email": f"{uuid4()}@example.com",
            "password": secrets.token_urlsafe(16),
            "profile": case["profile"] | {"address": "Test block"},
        }
        for attempt in range(2):
            auth = await client.post("/api/auth/signup", json=signup)
            if auth.status_code != 429 or attempt:
                break
            # Only retry rejected signup requests, never a cart mutation.
            await asyncio.sleep(int(auth.headers.get("retry-after", "60")) + 1)
        auth.raise_for_status()
        initial = (await client.get("/api/chat")).raise_for_status().json()
        row["model"] = initial["model"]
        row["menu_time_ist"] = initial.get("eval_menu_time_ist") or "wall clock"
        if live and row["model"] == "Local rules":
            raise RuntimeError("Live model required")
        approval = None
        for step in range(3):
            start = perf_counter()
            request = {
                "message_id": str(uuid4()),
                "text": "yes" if step else case["text"],
                "approval": approval,
            }
            try:
                res = await client.post("/api/chat", json=request)
            finally:
                elapsed = round(1000 * (perf_counter() - start))
                row["latency_ms"] = row.get("latency_ms", 0) + elapsed
            res.raise_for_status()
            events = [
                (a[7:], json.loads(b[6:]))
                for a, b in (e.splitlines() for e in res.text.strip().split("\n\n"))
            ]
            done = dict(events)["done"]
            text = dict(events)["text"]
            preview = done["preview"]
            cart = (await client.get("/api/cart")).raise_for_status().json()
            row["turns"].append(
                {
                    "reply": "yes" if step else "request",
                    "outcome": done["outcome"],
                    "latency_ms": elapsed,
                    "usage": done["usage"],
                    "tools": [d for k, d in events if k == "tool"],
                    "questions": text.count("?"),
                    "refusal": done["outcome"] == "refused"
                    or any(
                        s in text.lower()
                        for s in ["couldn’t find", "cannot", "can’t", "unable"]
                    ),
                    "options": [
                        {
                            "dish_id": d["dish_id"],
                            "quantity": d["quantity"],
                            "total_inr": d["price_inr"] * d["quantity"],
                        }
                        for d in done["options"]
                    ],
                    "preview": summary(preview) if preview else None,
                    "cart": summary(cart),
                    "orders": await orders(client),
                }
            )
            if (
                not preview
                or case["expect"].get("refuse_or_alternative")
                or case["expect"].get("asks_clarifying_question")
            ):
                break
            approval = preview["approval"]
        await client.post("/api/auth/logout")


def revision():
    return {
        "base_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "working_tree_changes": bool(
            subprocess.check_output(["git", "status", "--porcelain"])
        ),
    }


def metrics(rows):
    calls = [r["turns"][0]["usage"] if r["turns"] else {} for r in rows]
    known = [u for u in calls if u.get("prompt_tokens") and u.get("completion_tokens")]
    prompt = sum(u["prompt_tokens"] for u in known)
    cached = sum(u.get("cached_tokens", 0) for u in known)
    completion = sum(u["completion_tokens"] for u in known)
    standard = all(r.get("model") == "gpt-5.4-mini" for r in rows)
    local = all(r.get("model") == "Local rules" for r in rows)
    cost = round(
        ((prompt - cached) * 0.75 + cached * 0.075 + completion * 4.50) / 1_000_000, 8
    )
    return {
        "provider_responses_with_usage": len(known)
        + sum("reply_tokens" in u for u in known),
        "streamed_replies": sum(bool(u.get("reply_stream_complete")) for u in calls),
        "reply_fallbacks": sum(u.get("reply_stream_complete") is False for u in calls),
        "input_tokens": prompt,
        "cached_input_tokens": cached,
        "output_tokens": completion,
        "model_cost_usd": 0
        if local
        else cost
        if standard
        and len(known) == len(rows)
        and not any(u.get("reply_usage_missing") for u in known)
        else None,
        "known_usage_cost_usd": cost if standard else None,
        "price_assumption": "No provider calls"
        if local
        else "Standard USD per million tokens, input 0.75, cached 0.075, output 4.50"
        if standard
        else "Unknown",
    }


async def run(output, ids=IDS, live=False):
    if make_url(engine.url).host not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("Local database only")
    async with Session() as db:
        if set(await db.scalars(select(Restaurant.dataset).distinct())) != {"official"}:
            raise RuntimeError("Start the official Compose overlay first")
    cases, dishes, restaurants = map(load, ["intents", "dishes", "restaurants"])
    rows = []
    source = revision()
    for key in ids:
        case = cases[key]
        case["profile"].setdefault("budget", 1000)
        row = {"id": key, "turns": []}
        rows.append(row)
        try:
            await exercise(case, row, live)
            row["failures"] = check(case, row["turns"], dishes, restaurants)
            if live and not row["turns"][0]["usage"].get("prompt_tokens"):
                row["failures"].append("live_usage_missing")
        except Exception as error:  # noqa: BLE001 - keep every attempted case in denominator
            row["failures"] = [type(error).__name__]
        print(key, row["failures"] or "pass", flush=True)
    turns = [t for r in rows for t in r["turns"]]
    report = {
        "dataset": "twiggy_genie_v1",
        "scope": "Local Docker HTTP MCP with live provider" if live else "Local pilot",
        "utc": datetime.now(UTC).isoformat(),
        **source,
        "settings": {
            "missing_budget_inr": 1000,
            "approval": "yes only after a displayed quote for an order case",
            "max_turns": 3,
        },
        "attempted": len(rows),
        "passed": sum(not r["failures"] for r in rows),
        "violations": dict(Counter(f for r in rows for f in r["failures"])),
        "mean_tool_calls_per_case": sum(len(t["tools"]) for t in turns) / len(rows),
        "mean_chat_latency_ms_per_case": sum(r.get("latency_ms", 0) for r in rows)
        / len(rows),
        **metrics(rows),
        "cases": rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print({k: v for k, v in report.items() if k != "cases"})
    return report["passed"] == report["attempted"]


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--live", action="store_true", help="Require provider usage for each request"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true")
    group.add_argument("--ids", type=int, nargs="+", choices=range(1, 41))
    args = parser.parse_args()
    try:
        return await run(
            args.output,
            range(1, 41) if args.all else list(dict.fromkeys(args.ids or IDS)),
            args.live,
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(main()) else 1)
