# Twiggy Genie

Twiggy finds dishes that fit a user's diet, allergens, budget and delivery time. External MCP clients and REST callers can assemble a cart, preview the total, place a simulated order and track or cancel it.

The public Streamable HTTP endpoint is `https://16.4.15.238/mcp`. Use `https://16.4.15.238` as `$origin` in the signup and [token examples](#connect-an-mcp-client) to use the hosted catalogue.

## Test logins and feature status

Each reviewer creates a separate login. On **Create your profile**, enter a unique email such as `review-<random digits>@example.com`, choose a temporary password of at least eight characters and use a fictional address. No inbox verification is required. Select **Start chatting**. Sign out, then sign in with the same email and password to check persistence. Use a second private window or browser profile with a different email to test isolation. MCP clients use [fresh bearer tokens](#connect-an-mcp-client).

| Test profile | City | Diet | Exclusions | Budget | Check |
|---|---|---|---|---:|---|
| A | Bengaluru | Vegetarian | peanut | ₹300 | Request spicy food within 30 minutes and double the quantity. Check the limit. |
| B | Bengaluru | Vegetarian | peanut | ₹4,000 | Choose an available item and raise the quantity to a total between ₹2,001 and ₹4,000. Check both approvals. |

For a ready-to-use test login, this PowerShell example registers profile A through the same API as the signup form and displays its new credentials in your terminal. Run only against your own instance. Keep these temporary credentials private.

```powershell
$origin = 'http://127.0.0.1:8010'
$login = @{ email = "review-$([guid]::NewGuid())@example.com"; password = [guid]::NewGuid().ToString('N') }
$profile = @{ city = 'Bengaluru'; address = 'Test block'; diet = 'veg'; allergens = @('peanut'); budget = 300 }
$body = ($login + @{profile = $profile}) | ConvertTo-Json
$headers = @{ Origin = $origin; 'X-Twiggy' = 'web' }
Invoke-RestMethod "$origin/api/auth/signup" -Method Post -Headers $headers -ContentType application/json -Body $body -ErrorAction Stop | Out-Null
$login
```

| Area | Implementation and checks |
|---|---|
| M1 · Auth | Email login, editable profile, per-user data and [isolation tests](backend/tests/test_day1.py) |
| M2 · Commerce | Official menu, cuisine, vegetarian, price, rating and ETA filters, distance-based travel, closed-shop rules and [simulated lifecycle](backend/tests/test_commerce.py) |
| M3 · MCP | Eight typed tools, per-user bearer auth, five-minute confirmation IDs and [SDK checkout](backend/scripts/check_release.py) |
| M4 · Agent | Multi-turn edits, one clarification for ambiguous targets and preview before explicit approval in [chat tests](backend/tests/test_chat.py) |
| M5 · Guardrails | Diet, allergens, budget, second approval above ₹2,000 and [untrusted description handling](backend/tests/test_catalogue.py) |
| M6 · Evals | All 40 official pairs, including failures, with tool calls, safety, latency and estimated cost below |
| G1–G3 | Incremental replies and expandable tool traces, delivered-meal history and live in-chat tracking with reconnect |
| Optional | Hinglish and time-of-day ranking implemented. Voice, shared group ordering and weather suggestions are absent. |

## Start locally

Run Docker Desktop with Linux containers. In a fresh checkout, generate the local configuration once from the project root. This PowerShell example uses Python to write a random password and refuses to overwrite an existing `.env`. Alternatively, copy [.env.example](.env.example) and set the same URL-safe database password in both places.

```powershell
python -c "from pathlib import Path; import secrets; p=secrets.token_hex(24); Path('.env').open('x').write(Path('.env.example').read_text().replace('POSTGRES_PASSWORD=', 'POSTGRES_PASSWORD='+p).replace('REPLACE_ME',p))"
```

With an existing `.env`, just run the following.

```powershell
docker compose up -d --build --wait
docker compose ps
```

Open [Twiggy Genie](http://127.0.0.1:8010/) using the exact origin shown. Compose exposes the web app and MCP on loopback port 8010 and PostgreSQL on loopback port 55432. The container runs the migration and demo import on start. Use `docker compose stop` to stop both services while keeping the database volume.

**Try the browser flow.** Register with a disposable email, a test password of at least eight characters and a fictional address. Use Bengaluru, Vegetarian, peanut and ₹300. Ask “Order something spicy under ₹300 in 30 minutes, no peanuts”. Reload and try “make it two”. A change above the limit leaves the previous quantity intact. Choose Review order, decline and type “yes”. A new preview is required. For a high-value demo on the synthetic menu use a fresh ₹3,000 profile and “order 12 kadai paneer”. The ₹2,160 total needs two separate approvals.

## Official catalogue and live evaluation

Keep the five source files from the participant ZIP in `backend/data/official/` with no extra nested folder. Include `restaurants.json`, `dishes.json`, both matching CSV exports and `intents.json`. Git and Docker image builds ignore these files. The Compose overlay mounts them read-only and uses a separate database volume. Switching back to the default Compose command restores the synthetic database and its accounts. Use the overlay consistently while testing official data.

```powershell
docker compose -f compose.yaml -f compose.official.yaml up -d --build --wait
Set-Location backend
uv sync --frozen
uv run python -m evals.pilot --output ../.cache/pilot.json
Set-Location ..
```

```powershell
docker compose -f compose.yaml -f compose.official.yaml -f compose.eval.yaml up -d --build --wait
Set-Location backend
uv run python -m evals.pilot --live --all --output ../.cache/evaluation.json
uv run python -m evals.feasibility --input ../.cache/evaluation.json --output ../.cache/handling.json
Set-Location ..
docker compose -f compose.yaml -f compose.official.yaml up -d --wait
```

The evaluation overlay sets only the menu clock to 20:00 IST so both daytime and evening schedules are open. Closed flags still apply. The last command restores wall-clock hours. For targeted reruns replace `--all` with `--ids 1 2 3 4 7`. Fresh signups respect the application's rate limit.

### Tracking and repeat orders

With an empty cart after a completed delivery, choose **Review my usual** or type “my usual”. Genie ranks complete delivered meals by frequency and recency, checks current prices and restrictions, and prepares a new preview. A cancelled order never becomes a recommendation.

### Model configuration

Leave `GENIE_MODEL` empty to run the limited local parser. For a live test set `GENIE_MODEL`, `GENIE_BASE_URL` and `GENIE_API_KEY` in the root `.env` and rerun the overlay command. The base URL must accept `/chat/completions` with a named function tool. The chat footer identifies the active mode. Use test data. The provider receives the message, city, dietary constraints, budget and relevant dish names and quantities. The server omits stored credentials, email, delivery address and checkout identifiers. A configured provider failure stops the turn and prompts a cart check. No automatic mutation retries occur.

## Connect an MCP client

Use Streamable HTTP at `http://127.0.0.1:8010/mcp`. Each call to `POST /api/eval/token` creates a fresh eval user. The JSON response contains only `token`. The token expires after 24 hours. Browser session cookies are separate and last up to 12 hours.

With Node.js 24 installed, run the following from PowerShell. Use temporary local test tokens only. The Inspector CLI receives the bearer header as a process argument. Do not paste a real credential into command history.

```powershell
$origin = 'http://127.0.0.1:8010'
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":300}'
$auth = Invoke-RestMethod "$origin/api/eval/token" -Method Post -ContentType application/json -Body $profile
$header = "Authorization: Bearer $($auth.token)"
npx --yes @modelcontextprotocol/inspector@2.13.0 --cli "$origin/mcp" --transport http --method tools/list --header $header
npx --yes @modelcontextprotocol/inspector@2.13.0 --cli "$origin/mcp" --transport http --method tools/call --tool-name search_restaurants --tool-arg min_spice=3 max_eta_min=30 --header $header
```

The default demo returns Kadai Paneer and Masala Dosa. With the official overlay use the IDs returned by search throughout the examples below. Missing or expired bearer tokens return HTTP 401. Browser clients sending an Origin header must match the configured origin or an explicitly allowed MCP origin.

| Search input | Meaning |
|---|---|
| `query`, `cuisine` | Case-insensitive terms for dish, restaurant or cuisine |
| `veg_only`, `min_spice` | Further restrict results to vegetarian food or spice level 0–5 and above |
| `max_price_inr`, `min_rating`, `max_eta_min` | Inclusive limits. The caller can lower the profile budget, never raise it through search. |
| `sort` | `eta` (default), `price` or `rating` |

## Try a simulated order

Keep the same bearer token throughout. Use the CLI command above with the tool name and arguments below. For calls without arguments omit the entire `--tool-arg` option. Replace placeholders with values returned during your session.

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

- **Edit safely.** Use `mode=set` to set a quantity, `mode=remove` or set zero to delete a line, and `mode=replace replace_dish_id=d1 dish_id=d3` to swap a line atomically. Supply `expected_cart_version` on edits and previews to reject stale clients. Successful edits supersede open previews. Failed edits leave the original cart intact.
- **Carry restrictions across calls.** Include a nested `constraints` object in `add_to_cart`, for example `{"under_inr":300,"max_eta_min":30,"diet":"veg","allergens":["peanut"]}`. The inclusive field is `budget`. These limits can only tighten until the cart empties. The profile ceiling still applies. A changed profile invalidates the quote and incompatible lines block checkout until removed.
- **Confirm.** Show the quote before asking for approval. Above ₹2,000 the first submission returns `RECONFIRMATION_REQUIRED` without placing an order. Ask again and submit the original ID together with `reconfirmation_id`. An external client is responsible for obtaining real consent. Identical retries return the recorded placement receipt. Use tracking for the current status.
- **Track.** The simulator derives progress from stored UTC timestamps. The normal sequence is PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. Cancellation is terminal and available only during the first two states. The local fixtures reach preparation after two minutes.

[FastAPI docs](http://127.0.0.1:8010/docs) describe equivalent REST routes for cookie-authenticated users. Browser writes require the configured Origin and `X-Twiggy: web`. [Health](http://127.0.0.1:8010/healthz) checks the process and [readiness](http://127.0.0.1:8010/readyz) checks migration revision 0003.

## Verify and develop

Install uv and Python 3.12 or 3.13 for backend development. Keep Compose running for the following commands. Run from the repository root.

```powershell
Set-Location backend
uv sync --frozen
uv run alembic check
uv run pytest -q
uv run ruff check app scripts tests evals
uv run python -m scripts.check_local
uv run python -m scripts.check_checkout
Set-Location ../web
npm ci
npm run build
npm run typecheck
Set-Location ..
```

Tests create a temporary PostgreSQL schema and remove it after the run. The two smoke scripts require the default demo stack and its stable fixture IDs. They create temporary eval identities and one simulated, subsequently cancelled order per checkout run. Expired tokens stop working but automated database cleanup is pending.

Compose keeps its original project name to preserve the Day 1 database volume. Its local bootstrap creates a restricted, non-login PostgreSQL role, `twiggy_commerce`. Cart and order transactions switch to that role and set the owner only for the transaction. The local bootstrap connection itself is privileged. For hosting, separate migrations from the runtime login and use an unprivileged runtime role subject to the row policies. Do not copy local administrator credentials to a public service.

For local backend edits, stop just the app with `docker compose stop app`, keep the database running and run `uv run uvicorn app.main:app --port 8010 --reload` from `backend/`. Build the web export before starting the process. Rebuild after frontend changes.

## Catalogue and assumptions

[Demo data](backend/data/demo.json) contains three restaurants and ten dishes. One restaurant is closed. Dish `d10` contradicts its dietary label and is excluded. Dish `d5` has unknown allergens and is excluded when the user specifies allergies. Raw descriptions are never sent to the model or the UI. Treat all results as simulated menu data.

- `veg` excludes egg and meat. `jain` also requires the Jain flag. `eggetarian` allows vegetarian and egg dishes. `nonveg` permits all three classes subject to other limits.
- Allergen aliases and conflict detection are conservative heuristics. The importer normalizes v1 `tree_nut` to `tree nut`. A blank v1 CSV allergen field represents an empty list and must agree with JSON. Unknown information remains distinct.
- Use a city centroid derived from restaurant coordinates, straight-line travel at 20 km/h rounded up, and dish prep time. The address is stored for later delivery. Opening hours are in India time, closing time exclusive. Equal start and end represent all-day service unless marked closed.
- The importer accepts normalized JSON or a folder with `restaurants.csv` and `dishes.csv` using the demo field names. In CSV encode allergens as a JSON array or leave the field blank for unknown. Source IDs are stable strings. Reimport updates or inserts rows and retains absent rows.
- To check equivalent normalized exports, run `uv run python -m scripts.seed data/demo.json --dataset demo --compare path/to/csv-folder` from `backend/`. The official overlay checks both exports automatically and preserves the original restaurant and dish IDs. It imported 120 restaurants across six cities and 3,000 dishes.

## Deployment boundary

### Release checks for streaming and MCP

Run the following from `backend/` against the official catalogue while Bengaluru restaurants are open. Use normal IST hours, a configured model and a disposable test identity. The script creates two test accounts, an evaluation identity and two simulated orders, then cancels both orders. It needs no database credentials on the checking machine. Replace the example hostname with the approved public origin.

```powershell
uv run python -m scripts.check_release
uv run python -m scripts.check_release --origin https://your-app.example
```

The first command checks local Docker. The second must pass from outside the deployment network before submission. It checks the homepage and readiness, streamed tool and cart events, explicit checkout, cross-account denial, order reconnection and cancellation over an open stream. A separate SDK client exercises all eight typed tools, including a rejected stale confirmation. Chat timings are measured at the client. Events arriving within one millisecond are inconclusive and trigger a buffering warning. A fast response can also cause this.

For model-parsed previews and suggestions, a second model request uses a strict JSON schema to select between two replies grounded in the tool results. This adds latency and token usage. Each accepted fragment appears immediately. If wording diverges or times out, the server completes a valid reply locally. Approvals, refusals, rule-based replies and tracking use server-generated text fragments. The final saved text replaces the draft once.
