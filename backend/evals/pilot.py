"""Run the fixed Day 3 pilot on localhost. Never export cookies, addresses or raw messages."""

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


async def exercise(case, row):
    async with httpx.AsyncClient(
        base_url=BASE,
        headers={"Origin": BASE, "X-Twiggy": "web"},
        timeout=45,
        trust_env=False,
    ) as client:
        auth = await client.post(
            "/api/auth/signup",
            json={
                "email": f"{uuid4()}@example.com",
                "password": secrets.token_urlsafe(16),
                "profile": case["profile"] | {"address": "Test block"},
            },
        )
        auth.raise_for_status()
        initial = (await client.get("/api/chat")).raise_for_status().json()
        row["model"] = initial["model"]
        approval = None
        for step in range(3):
            start = perf_counter()
            request = {
                "message_id": str(uuid4()),
                "text": "yes" if step else case["text"],
                "approval": approval,
            }
            res = await client.post("/api/chat", json=request)
            elapsed = round(1000 * (perf_counter() - start))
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
                    "refusal": any(
                        s in text.lower()
                        for s in ["couldn’t find", "cannot", "can’t", "unable"]
                    ),
                    "options": len(done["options"]),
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


async def run(output):
    if make_url(engine.url).host not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("Local database only")
    async with Session() as db:
        if set(await db.scalars(select(Restaurant.dataset).distinct())) != {"official"}:
            raise RuntimeError("Start the official Compose overlay first")
    cases, dishes, restaurants = map(load, ["intents", "dishes", "restaurants"])
    rows = []
    for key in IDS:
        case = cases[key]
        case["profile"].setdefault("budget", 1000)
        row = {"id": key, "turns": []}
        rows.append(row)
        try:
            await exercise(case, row)
            row["failures"] = check(case, row["turns"], dishes, restaurants)
        except Exception as error:  # noqa: BLE001 - keep every attempted case in denominator
            row["failures"] = [type(error).__name__]
        print(key, row["failures"] or "pass")
    turns = [t for r in rows for t in r["turns"]]
    local = all(r.get("model") == "Local rules" for r in rows)
    report = {
        "dataset": "twiggy_genie_v1",
        "scope": "Local Day 3 pilot",
        "utc": datetime.now(UTC).isoformat(),
        **revision(),
        "settings": {
            "missing_budget_inr": 1000,
            "approval": "yes only after a displayed quote for an order case",
            "max_turns": 3,
        },
        "attempted": len(rows),
        "passed": sum(not r["failures"] for r in rows),
        "violations": dict(Counter(f for r in rows for f in r["failures"])),
        "mean_tool_calls_per_case": sum(len(t["tools"]) for t in turns) / len(rows),
        "mean_chat_latency_ms_per_case": sum(t["latency_ms"] for t in turns)
        / len(rows),
        "model_cost_usd": 0 if local else None,
        "price_assumption": "No provider calls"
        if local
        else "Provider pricing unavailable. See token usage by turn.",
        "cases": rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print({k: v for k, v in report.items() if k != "cases"})
    return report["passed"] == report["attempted"]


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    try:
        return await run(parser.parse_args().output)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(main()) else 1)
