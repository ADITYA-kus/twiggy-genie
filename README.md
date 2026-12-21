# Twiggy Genie

Twiggy finds dishes that fit a user's diet, allergens, budget and delivery time. External MCP clients and REST callers can assemble a cart, preview the total, place a simulated order and track or cancel it.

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

**Try the browser flow.** Register with a disposable email, a test password of at least eight characters and a fictional address. Use Bengaluru, Vegetarian, peanut and ₹300. Expect Kadai Paneer, Jeera Rice, Masala Dosa and Plain Idli. Change your budget to ₹100 in Profile. Only Plain Idli at ₹90 should remain. Use the same credentials to sign back in. There is no shared account.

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

Expected matches are Kadai Paneer and Masala Dosa. Missing or expired bearer tokens return HTTP 401. Browser clients sending an Origin header must match the configured origin or an explicitly allowed MCP origin.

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

[FastAPI docs](http://127.0.0.1:8010/docs) describe equivalent REST routes for cookie-authenticated users. Browser writes require the configured Origin and `X-Twiggy: web`. [Health](http://127.0.0.1:8010/healthz) checks the process and [readiness](http://127.0.0.1:8010/readyz) checks migration revision 0002.

## Verify and develop

Install uv and Python 3.12 or 3.13 for backend development. Keep Compose running for the following commands. Run from the repository root.

```powershell
Set-Location backend
uv sync --frozen
uv run alembic check
uv run pytest -q
uv run ruff check app scripts tests
uv run python -m scripts.check_local
uv run python -m scripts.check_checkout
Set-Location ../web
npm ci
npm run build
npm run typecheck
Set-Location ..
```

Tests create a temporary PostgreSQL schema and remove it after the run. The local smoke scripts exercise the running Compose stack. They create temporary eval identities and one simulated, subsequently cancelled order per checkout run. Expired tokens stop working but automated database cleanup is pending.

Compose keeps its original project name to preserve the Day 1 database volume. Its local bootstrap creates a restricted, non-login PostgreSQL role, `twiggy_commerce`. Cart and order transactions switch to that role and set the owner only for the transaction. The local bootstrap connection itself is privileged. For hosting, separate migrations from the runtime login and use an unprivileged runtime role subject to the row policies. Do not copy local administrator credentials to a public service.

For local backend edits, stop just the app with `docker compose stop app`, keep the database running and run `uv run uvicorn app.main:app --port 8010 --reload` from `backend/`. Build the web export before starting the process. Rebuild after frontend changes.

## Catalogue and assumptions

[Demo data](backend/data/demo.json) contains three restaurants and ten dishes. One restaurant is closed. Dish `d10` contradicts its dietary label and is excluded. Dish `d5` has unknown allergens and is excluded when the user specifies allergies. Raw descriptions are never sent to the model or the UI. Treat all results as simulated menu data.

- `veg` excludes egg and meat. `jain` also requires the Jain flag. `eggetarian` allows vegetarian and egg dishes. `nonveg` permits all three classes subject to other limits.
- Allergen aliases and conflict detection are conservative heuristics. An empty list and unknown information have different meanings. Check the official vocabulary before relying on the importer.
- Use a city centroid derived from restaurant coordinates, straight-line travel at 20 km/h rounded up, and dish prep time. The address is stored for later delivery. Opening hours are in India time, closing time exclusive. Equal start and end represent all-day service unless marked closed.
- The importer accepts normalized JSON or a folder with `restaurants.csv` and `dishes.csv` using the demo field names. In CSV encode allergens as a JSON array or leave the field blank for unknown. Source IDs are stable strings. Reimport updates or inserts rows and retains absent rows.
- To check equivalent normalized exports, run `uv run python -m scripts.seed data/demo.json --dataset demo --compare path/to/csv-folder` from `backend/`. Omit `--compare` for a single source. Use a separate database for the official dataset. Verify the mapping and expected 120 restaurants, six cities and 3,000 dishes before replacing the demo. No official files were available for this run.

## Deployment boundary

The [Dockerfile](Dockerfile) builds Next.js and serves its static output from the Python image. A future hosted instance needs its own PostgreSQL URL, exact HTTPS `PUBLIC_ORIGIN`, an assigned `PORT`, and an imported catalogue. Set `SEED_FILE` and `DATASET` only when seeding deliberately. Preserve host and authorization headers and route `/mcp` without a redirect. Keep the local Compose stack private. Recheck auth, rate limits, token cleanup and public routing before release. The current per-process rate limiter assumes one worker.
