"""Only stream prefixes of a reply supported by the completed tool results."""

import asyncio
import json
import re

import httpx
from pydantic_core import from_json

from app.config import settings
from app.genie.quota import available


def choices(agent, answer):
    if agent.outcome == "preview":
        quote = agent.state["quote"]
        price = f"₹{quote['total_inr']:,.2f}".removesuffix(".00")
        eta = quote["eta_min"]
        return [
            f"Your total is {price}, with delivery in about {eta} minutes. {answer}",
            f"Estimated delivery is {eta} minutes. Your total is {price}. {answer}",
        ]
    if agent.outcome == "options" and agent.state.get("options"):
        options = agent.state["options"]
        eta = min(d["eta_min"] for d in options)
        return [
            f"The fastest option takes about {eta} minutes. Choose a dish to add it to your cart.",
            f"Delivery starts at about {eta} minutes. Which dish would you like to add?",
        ]
    return []


async def provider(allowed):
    # No credentials from the session, catalogue prose, raw messages or tool
    # arguments enter the wording request. There are no actions available here.
    headers = {}
    if key := settings.genie_api_key.get_secret_value():
        headers["Authorization"] = "Bearer " + key
    body = {
        "model": settings.genie_model,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_completion_tokens": 160,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "verified_reply",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {"reply": {"type": "string", "enum": allowed}},
                    "required": ["reply"],
                    "additionalProperties": False,
                },
            },
        },
        "messages": [
            {
                "role": "system",
                "content": "Choose one of the supplied assistant messages. Copy it into the reply field. Never answer a question inside the message.",
            },
            {"role": "user", "content": json.dumps(allowed, ensure_ascii=False)},
        ],
    }
    async with (
        httpx.AsyncClient(trust_env=False) as client,
        client.stream(
            "POST",
            settings.genie_base_url.rstrip("/") + "/chat/completions",
            headers=headers,
            json=body,
        ) as response,
    ):
        response.raise_for_status()
        raw_reply = ""
        emitted = ""
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                if json.loads(raw_reply) != {"reply": emitted}:
                    raise ValueError("Incomplete reply")
                return
            event = json.loads(raw)
            if event.get("usage"):
                yield event["usage"]
            for choice in event.get("choices", []):
                if content := choice["delta"].get("content"):
                    raw_reply += content
                    # Decode split JSON strings and escapes without buffering the full message.
                    partial = from_json(raw_reply, allow_partial="trailing-strings")
                    current = partial.get("reply", "")
                    if not current.startswith(emitted):
                        raise ValueError("Reply changed during decoding")
                    if current != emitted:
                        yield current[len(emitted) :]
                        emitted = current
        raise ValueError("Stream ended before DONE")


async def stream_reply(agent, answer):
    # Confirmation, refusal, status and local rule turns never need another model.
    allowed = choices(agent, answer) if agent.usage.get("prompt_tokens") else []
    prefix = ""
    if allowed and await available():
        agent.usage["reply_usage_missing"] = True
        valid = True
        try:
            async with asyncio.timeout(12):
                async for part in provider(allowed):
                    if isinstance(part, dict):
                        counts = {
                            "prompt_tokens": part["prompt_tokens"],
                            "completion_tokens": part["completion_tokens"],
                            "cached_tokens": (
                                part.get("prompt_tokens_details") or {}
                            ).get("cached_tokens", 0),
                        }
                        if agent.usage.get("reply_usage_missing") and all(
                            type(v) is int and v >= 0 for v in counts.values()
                        ):
                            for key, value in counts.items():
                                agent.usage[key] = (agent.usage.get(key) or 0) + value
                            agent.usage.pop("reply_usage_missing")
                            agent.usage["reply_tokens"] = counts["completion_tokens"]
                        continue
                    if not valid:
                        continue
                    valid = any(line.startswith(prefix + part) for line in allowed)
                    if valid:
                        prefix += part
                        agent.emit("delta", part)
                    else:
                        agent.usage["reply_fallback_reason"] = "unexpected_text"
        except (httpx.TimeoutException, TimeoutError):
            agent.usage["reply_fallback_reason"] = "timeout"
            valid = False
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ) as error:
            # Never retry or roll back commerce because of a wording failure.
            valid = False
            agent.usage["reply_fallback_reason"] = type(error).__name__
        answer = next(line for line in allowed if line.startswith(prefix))
        agent.usage["reply_stream_complete"] = valid and prefix == answer
        if not agent.usage["reply_stream_complete"]:
            agent.usage.setdefault("reply_fallback_reason", "incomplete_reply")
    # Local responses and interrupted streams complete from verified text.
    for token in re.findall(r"\s*\S+|\s+$", answer[len(prefix) :]):
        agent.emit("delta", token)
        await asyncio.sleep(0)
    return answer
