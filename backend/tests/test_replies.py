import json
from types import SimpleNamespace

import httpx
import pytest

from app.genie import replies
from evals.pilot import metrics


def preview(events):
    return SimpleNamespace(
        outcome="preview",
        state={
            "quote": {
                "total_inr": 275.5,
                "eta_min": 18,
                "delivery_address": "Private",
                "confirmation_id": "secret",
            }
        },
        usage={"prompt_tokens": 100, "completion_tokens": 20, "cached_tokens": 5},
        emit=lambda kind, part: events.append((kind, part)),
    )


@pytest.mark.anyio
async def test_provider_is_incremental_and_scoped(monkeypatch):
    events = []
    agent = preview(events)
    answer = "Should I place this simulated order?"
    line = replies.choices(agent, answer)[0]

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for chunk, token in [
                ('{"reply":"Your', "Your"),
                (json.dumps(line[4:])[1:] + "}", line[4:]),
            ]:
                frame = json.dumps(
                    {"choices": [{"delta": {"content": chunk}}]}, ensure_ascii=False
                )
                raw = f"data: {frame}\n\n".encode()
                for byte in raw:
                    yield bytes([byte])
                assert events[-1] == ("delta", token)
            yield b'data: {"choices":[],"usage":{"prompt_tokens":35,"completion_tokens":21}}\n\ndata: [DONE]\n\n'

    def handle(request):
        body = json.loads(request.content)
        assert body["stream"] and "tools" not in body
        schema = body["response_format"]["json_schema"]
        assert schema["strict"]
        assert schema["schema"]["properties"]["reply"]["enum"] == replies.choices(
            agent, answer
        )
        assert "Private" not in str(body) and "secret" not in str(body)
        return httpx.Response(200, stream=Stream())

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_: client)
    assert await replies.stream_reply(agent, answer) == line
    assert events == [("delta", "Your"), ("delta", line[4:])]
    assert agent.usage["prompt_tokens"] == 135
    assert agent.usage["completion_tokens"] == 41
    assert agent.usage["reply_stream_complete"]


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["timeout", "unsafe"])
async def test_interrupted_or_invalid_reply_completes_only_verified_text(
    monkeypatch, failure
):
    events = []
    agent = preview(events)
    answer = "Confirm?"

    async def broken(allowed):
        yield "Your total"
        if failure == "timeout":
            raise httpx.ReadTimeout("disconnected")
        yield " is ₹0. Order placed."

    monkeypatch.setattr(replies, "provider", broken)
    expected = replies.choices(agent, answer)[0]
    assert await replies.stream_reply(agent, answer) == expected
    assert "".join(part for _, part in events) == expected
    assert not agent.usage["reply_stream_complete"]
    assert agent.usage["reply_fallback_reason"] == (
        "timeout" if failure == "timeout" else "unexpected_text"
    )
    row = {"model": "gpt-5.4-mini", "turns": [{"usage": agent.usage}]}
    assert metrics([row])["model_cost_usd"] is None
