import asyncio

import pytest

from app.config import settings
from app.domain.commerce import Refusal
from app.genie.intent import propose
from app.genie.quota import available, reserve


@pytest.mark.anyio
async def test_provider_quota(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "genie_usage_file", tmp_path / "calls.db")
    monkeypatch.setattr(settings, "genie_daily_calls", 3)
    monkeypatch.setattr(settings, "genie_model", "test")
    assert sum(await asyncio.gather(*(available() for _ in range(10)))) == 3
    with pytest.raises(Refusal) as error:
        await propose("order rice", {})
    assert error.value.detail["code"] == "MODEL_LIMIT"
    assert reserve("next-day")
    monkeypatch.setattr(settings, "genie_daily_calls", 0)
    assert await available()
