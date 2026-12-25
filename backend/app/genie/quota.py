"""Single-host request budget. A reservation survives crashes and never retries."""

import asyncio
import sqlite3
from contextlib import closing
from datetime import datetime

from app.config import settings
from app.domain.food import INDIA


def reserve(day):
    with closing(sqlite3.connect(settings.genie_usage_file, timeout=1)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS calls(day TEXT PRIMARY KEY, used INTEGER)"
        )
        return (
            db.execute(
                "INSERT INTO calls VALUES (?, 1) ON CONFLICT(day) DO UPDATE "
                "SET used = used + 1 WHERE used < ?",
                (day, settings.genie_daily_calls),
            ).rowcount
            == 1
        )


async def available():
    if not settings.genie_daily_calls:
        return True
    try:
        return await asyncio.to_thread(reserve, datetime.now(INDIA).date().isoformat())
    except sqlite3.Error:
        return False
