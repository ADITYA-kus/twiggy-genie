# Twiggy Genie

Search for food, edit a cart and track a simulated order from the [website](https://16.4.15.238/) or an MCP client. Sign in to the same account to switch between them. You can start an order in Codex, change the quantity on the website and ask Codex to check the new total.

**No payment or delivery takes place.** Use fictional account details. Menu labels can be incomplete, so don’t rely on them for allergy safety.

[Architecture](ARCHITECTURE.md) · [Codex setup](docs/CODEX.md) · [Tests and results](docs/VERIFICATION.md) · [Hosting](deploy/lightsail/README.md)

![Menu with dish prices and filters](docs/demo-27/catalogue.jpg)

## System architecture

![The web app and MCP assistants share Python commerce services and PostgreSQL. Genie uses the same eight MCP tools as external clients.](docs/architecture.svg)

[Open the full diagram](docs/architecture.svg) · [Read how checkout works](ARCHITECTURE.md#cart-and-approval)

## Feature status

| Feature | Status | What you can try |
|---|---|---|
| Accounts and menu | Available | Set a diet, allergens and budget. Filter dishes by cuisine, price or delivery time. |
| Genie chat | Available | Ask in English or Hinglish, edit quantities and inspect tool calls. Streamed model replies require a configured provider. |
| MCP | Available | Use [all eight tools](#connect-an-mcp-client) and share a cart with the website through the same account. |
| Checkout | Simulated | Review a five-minute quote. Totals above ₹2,000 require a second approval. |
| Delivery and history | Simulated | Follow status updates, cancel before preparation or reorder at current prices. |

The [40-case evaluation](docs/VERIFICATION.md) passed 34 cases. Six requests had no matching restaurant or dish and ended without an order.

## Try an order

1. Choose **Create your profile**. Use a unique email such as `review-12345@example.com`, a temporary password of at least eight characters and a fictional address. No inbox verification is required.
2. Select Bengaluru, vegetarian, peanut allergy and a ₹300 budget. Ask Genie “Find something spicy under ₹300 that arrives in 30 minutes.” You can also search **Menu** and choose **Add**.
3. Try “make it two”. If the total exceeds ₹300, the previous quantity stays in the cart.
4. Review the items, price and address. Decline to keep the cart or approve within five minutes. Open **My Orders** to track delivery or cancel before preparation starts.

To check the second approval, create another profile with a ₹3,000 budget. On the local demo menu, 12 Kadai Paneer cost ₹2,160. The first approval alone leaves the order unplaced.

<details>
<summary>Create a test login with PowerShell</summary>

Run against your local instance. The last line prints the new credentials in your terminal.

```powershell
$origin = 'http://127.0.0.1:8010'
$login = @{ email = "review-$([guid]::NewGuid())@example.com"; password = [guid]::NewGuid().ToString('N') }
$profile = @{ city = 'Bengaluru'; address = 'Test block'; diet = 'veg'; allergens = @('peanut'); budget = 300 }
$body = ($login + @{profile = $profile}) | ConvertTo-Json
$headers = @{ Origin = $origin; 'X-Twiggy' = 'web' }
Invoke-RestMethod "$origin/api/auth/signup" -Method Post -Headers $headers -ContentType application/json -Body $body -ErrorAction Stop | Out-Null
$login
```

</details>

## Start locally

Use Docker Desktop with Linux containers. From the project root, run this once in PowerShell with Python installed. It creates `.env` from [.env.example](.env.example) with a random database password. If you already have `.env`, skip this step.

```powershell
python -c "from pathlib import Path; import secrets; p=secrets.token_hex(24); Path('.env').open('x').write(Path('.env.example').read_text().replace('POSTGRES_PASSWORD=', 'POSTGRES_PASSWORD='+p).replace('REPLACE_ME',p))"
```

```powershell
docker compose up -d --build --wait
docker compose ps
```

Open [localhost on port 8010](http://127.0.0.1:8010/). Compose runs migrations and imports [ten demo dishes](backend/data/demo.json). Check [readiness](http://127.0.0.1:8010/readyz) or browse the [REST API](http://127.0.0.1:8010/docs). Run `docker compose stop` to keep the database for next time.

With `GENIE_MODEL` blank, chat uses local rules. For model replies, set `GENIE_MODEL`, `GENIE_API_KEY` and `GENIE_BASE_URL` in `.env` and rerun Compose. The provider must accept named function calls at `/chat/completions`. It receives your message, food preferences, budget and relevant cart items. Keep sensitive information out of chat.

The hosted app allows 300 provider calls per day in India. A turn can use two calls. Failed attempts count. Menu, checkout and tracking work without model calls.

## Official catalogue and live evaluation

Extract `restaurants.json`, `dishes.json`, `restaurants.csv`, `dishes.csv` and `intents.json` from the participant ZIP into `backend/data/official/`. The files stay local. Compose mounts them read-only and uses a separate database for this catalogue.

```powershell
docker compose -f compose.yaml -f compose.official.yaml up -d --build --wait
Set-Location backend
uv sync --frozen
Set-Location ..
```

The Python tools require uv and Python 3.12 or 3.13. The catalogue has 120 restaurants and 3,000 dishes in six cities. Opening hours follow India time. Run the default Compose command to switch back to demo accounts.

## Connect an MCP client

Use Streamable HTTP at `https://16.4.15.238/mcp` or `http://127.0.0.1:8010/mcp`.

- **Shared cart** — Follow the [Codex instructions](docs/CODEX.md). For other clients, a signed-in browser session can request a one-hour bearer token with `POST /api/mcp/token`, the matching `Origin` and `X-Twiggy: web`. Signing out revokes assistant access.
- **Isolated test** — Each `POST /api/eval/token` creates a new account with a 24-hour token. Keep the same token throughout the test.

With Node.js 24, list the tools and run a search. Use a disposable token because Inspector receives the header as a process argument.

```powershell
$origin = 'http://127.0.0.1:8010'
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":300}'
$auth = Invoke-RestMethod "$origin/api/eval/token" -Method Post -ContentType application/json -Body $profile
$header = "Authorization: Bearer $($auth.token)"
npx --yes @modelcontextprotocol/inspector@2.13.0 --cli "$origin/mcp" --transport http --method tools/list --header $header
npx --yes @modelcontextprotocol/inspector@2.13.0 --cli "$origin/mcp" --transport http --method tools/call --tool-name search_restaurants --tool-arg min_spice=3 max_eta_min=30 --header $header
```

The examples below use the demo menu. For the official menu, use the IDs returned by search. Ask the user to approve the displayed quote before calling `place_order`.

| Tool | Example arguments | Expected result |
|---|---|---|
| `search_restaurants` | `query=paneer` | Tadka House, restaurant `r1` |
| `get_menu` | `restaurant_id=r1` | Kadai Paneer and Jeera Rice |
| `add_to_cart` | `dish_id=d1 quantity=1` | One paneer at ₹180 |
| `view_cart` | None | Current cart version, prices, ETA and blocking issues |
| `preview_order` | None | Itemized five-minute quote and a confirmation ID |
| `place_order` | `confirmation_id=<id>` | After explicit approval, an order ID or a second challenge |
| `track_order` | `order_id=<id>` | Status, timeline, remaining minutes and saved line items |
| `cancel_order` | `order_id=<id>` | Cancellation before preparation starts |

## AI usage log

- **21 Dec 2026** — Claude suggested the architecture. Codex helped build the Python API, web app and MCP tools. Tests checked that both clients applied the same cart rules.
- **22–26 Dec** — Codex helped debug chat and checkout. Tests caught an ambiguous “haan?” being treated as approval. A [regression test](backend/tests/test_intent.py) now checks for clear consent.
- **27 Dec** — Codex helped test mobile checkout and shared carts, rerun the [40 cases](docs/VERIFICATION.md) and edit the docs. The report includes all six failures.
