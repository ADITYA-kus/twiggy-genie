"""Launch Codex with a short-lived Twiggy MCP connection on loopback."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import tomllib
from getpass import getpass
from pathlib import Path

import httpx

ORIGIN = "http://127.0.0.1:8010"
CONFIG = Path(__file__).resolve().parents[2] / "config/codex-twiggy.toml"


def command(smoke):
    binary = shutil.which("codex.cmd" if os.name == "nt" else "codex")
    if not binary:
        raise SystemExit("Install Codex CLI and sign in with ChatGPT.")
    options = tomllib.loads(CONFIG.read_text(encoding="utf8"))["mcp_servers"]["twiggy"]
    if (
        options["url"] != ORIGIN + "/mcp"
        or options["bearer_token_env_var"] != "TWIGGY_MCP_TOKEN"
    ):
        raise SystemExit("Expected the local Twiggy MCP configuration.")
    cmd = [binary]
    if smoke:
        cmd += [
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--json",
            "--ignore-user-config",
        ]
        # Noninteractive Codex cannot show permission prompts. Limit this disposable
        # account to discovery, cart edits and preview. Never expose checkout here.
        tools = [
            "search_restaurants",
            "get_menu",
            "add_to_cart",
            "view_cart",
            "preview_order",
        ]
        cmd += ["-c", "mcp_servers.twiggy.enabled_tools=" + repr(tools)]
        for tool in tools:
            cmd += ["-c", f"mcp_servers.twiggy.tools.{tool}.approval_mode='approve'"]
    else:
        for tool in ("place_order", "cancel_order"):
            cmd += ["-c", f"mcp_servers.twiggy.tools.{tool}.approval_mode='prompt'"]
    cmd += [
        "--sandbox",
        "read-only",
        "--disable",
        "shell_tool",
        "--disable",
        "apps",
        "-c",
        "shell_environment_policy.exclude=['TWIGGY_MCP_TOKEN']",
    ]
    for key, value in options.items():
        literal = repr(value) if isinstance(value, str) else json.dumps(value)
        cmd += ["-c", f"mcp_servers.twiggy.{key}={literal}"]
    return cmd


def smoke_test(cmd, env, client):
    prompt = (
        "Use only the twiggy MCP tools. In this disposable simulated account search for "
        "vegetarian Rava Upma under INR 300, add exactly one Rava Upma priced INR 272, "
        "then view the cart and preview the order. Stop and ask for confirmation. "
        "Do not place an order. If unavailable report why and stop."
    )
    with tempfile.TemporaryDirectory() as folder:
        result = subprocess.run(
            cmd + ["-"],
            check=False,
            input=prompt,
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf8",
            errors="replace",
            timeout=150,
        )
    calls = []
    for line in result.stdout.splitlines():
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        item = event.get("item", {})
        if event["type"] == "item.completed" and item.get("type") == "mcp_tool_call":
            print(item["server"], item["tool"], item["status"])
            if item["server"] == "twiggy" and item["status"] == "completed":
                calls.append(item["tool"])
        if event["type"] == "error" or item.get("type") == "agent_message":
            print(
                (event.get("message") or item.get("text", "")).replace(
                    env["TWIGGY_MCP_TOKEN"], "[redacted]"
                )[:350]
            )
    if result.returncode:
        raise SystemExit("Codex exited with code " + str(result.returncode))
    cart = client.get("/api/cart").raise_for_status().json()
    orders = client.get("/api/orders").raise_for_status().json()
    if (
        not {
            "search_restaurants",
            "add_to_cart",
            "view_cart",
            "preview_order",
        }.issubset(calls)
        or cart["total_inr"] != 272
        or orders["orders"]
    ):
        raise SystemExit("Check the tool calls, menu hours and cart.")
    print("Website session verified INR 272 and zero orders.")


def main():
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Use a disposable test account and one Codex prompt",
    )
    args = parser.parse_args()
    cmd = command(args.smoke)
    with httpx.Client(
        base_url=ORIGIN,
        headers={"Origin": ORIGIN, "X-Twiggy": "web"},
        trust_env=False,
        timeout=15,
    ) as client:
        if args.smoke:
            response = client.post(
                "/api/auth/signup",
                json={
                    "email": secrets.token_hex(12) + "@example.com",
                    "password": secrets.token_urlsafe(24),
                    "profile": {
                        "diet": "veg",
                        "budget": 300,
                        "allergens": ["peanut"],
                        "city": "Bengaluru",
                        "address": "Test Road",
                    },
                },
            )
        else:
            response = client.post(
                "/api/auth/login",
                json={
                    "email": input("Local Twiggy email: ").strip(),
                    "password": getpass("Local Twiggy password: "),
                },
            )
        response.raise_for_status()
        try:
            token = client.post("/api/mcp/token").raise_for_status().json()["token"]
            env = {
                k: v
                for k, v in os.environ.items()
                if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY", "GENIE_API_KEY"}
            }
            env["TWIGGY_MCP_TOKEN"] = token
            if args.smoke:
                smoke_test(cmd, env, client)
            else:
                print(
                    "Twiggy MCP connected for up to one hour. Exit revokes assistant tokens for this account."
                )
                raise SystemExit(subprocess.call(cmd, env=env))
        finally:
            client.post("/api/auth/logout").raise_for_status()


if __name__ == "__main__":
    main()
