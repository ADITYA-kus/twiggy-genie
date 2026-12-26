# Twiggy Genie

**Architecture and implementation plan · India AI Open · AI Engineer, Build**

Twiggy lets a user find food, edit a cart and confirm a simulated order from Genie or an external MCP client. Both clients use the same eight tools. Python owns pricing, eligibility, checkout and order state. The model interprets language and proposes actions.

## 1. System boundaries

```mermaid
flowchart LR
    UI["Next.js web app"] -->|"Chat and streamed replies"| Agent["Genie orchestrator"]
    UI -->|"Profile, cart and status events"| API["FastAPI routes"]
    Agent <-->|"Intent and typed proposals"| Model["Tool-calling LLM"]
    Agent -->|"Python MCP client"| MCP["/mcp · Streamable HTTP"]
    Client["External assistant or Inspector"] -->|"User bearer token"| MCP
    Judge["Evaluation harness"] -->|"POST /api/eval/token"| API
    Judge -->|"Test token"| MCP
    MCP --> Services["Commerce services"]
    API --> Services
    Services --> Policy["Diet, allergens, budget, ETA and consent"]
    Services --> DB[("PostgreSQL")]
    Agent -->|"Conversation state"| DB
```

**Deployment choice.** Serve a [static Next.js export](https://nextjs.org/docs/app/guides/static-exports) and a FastAPI application from one HTTPS origin. Build the TypeScript UI in a separate Docker build stage. Register API and MCP routes before the static fallback. The UI uses browser requests for dynamic data. This keeps deployment to one Python service and one managed PostgreSQL database. It rules out Next.js server actions and adds an HTTP round trip for each Genie tool call.

**One commerce path.** Genie uses the [official Python MCP SDK](https://github.com/modelcontextprotocol/python-sdk) over HTTP against the same route the judges use. Use an async client and a fixed server-configured base URL. Release database connections before waiting for the model, an MCP call or a user reply. The agent can store chat state but cannot write orders or cart rows directly.

| Planned location | Responsibility |
|---|---|
| `backend/app/main.py` | FastAPI lifespan, MCP transport lifecycle, middleware, health and static files |
| `backend/app/api/` | Authentication, profile, eval token, REST commerce endpoints, chat and order streams |
| `backend/app/mcp_server/` | Eight typed tool adapters, bearer identity, structured results and errors |
| `backend/app/domain/` | Pure Python policy, money, ETA, order transitions and injectable clock |
| `backend/app/services/` | Transactions for search, cart edits, previews, checkout, tracking and cancellation |
| `backend/app/db/`, `backend/alembic/` | Async SQLAlchemy repositories, PostgreSQL constraints and Alembic migrations |
| `backend/app/genie/` | Pydantic intent changes, turn handling, MCP client, approval and trace rendering |
| `backend/scripts/`, `backend/tests/`, `backend/evals/` | Catalogue importer, pytest suites, official intent runner and independent outcome checks |
| `web/` | Next.js, TypeScript and Tailwind. Streaming chat, tool activity, cart, preview and tracking |

## 2. Public contract

The [participant brief](https://placement.acciojob.com/aiopen/) fixes the token endpoint, transport, tool names and confirmation requirement. The optional fields and business error codes below are design choices. Check them against the official sample files before freezing schemas.

### Identity

- `POST /api/eval/token` accepts a profile without an existing login. Each request creates a fresh isolated user and returns a usable MCP bearer token. Identical inputs must produce separate accounts. The request budget is in rupees.
- `POST /api/auth/signup`, `POST /api/auth/login` and `POST /api/auth/logout` manage browser sessions. `GET /api/profile` and `PATCH /api/profile` manage address, city, diet, allergens and default budget.
- Use Argon2id for passwords, secure HttpOnly same-site session cookies, and CSRF protection for browser writes. Store only digests of random, expiring bearer tokens. Genie obtains a short-lived token scoped to the signed-in user on the server. Keep credentials outside prompts, browser traces and logs.
- Authenticate each MCP request. Derive ownership from the credential. A tool argument cannot select another user. Validate the [Streamable HTTP origin](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) when supplied. Test authenticated non-browser clients too.

Illustrative eval request and response, with the city chosen from the imported catalogue at runtime.

```json
{"diet":"veg","allergens":["peanut"],"city":"<catalogue city>","budget":500}
```

```json
{"token":"<fresh bearer token>"}
```

Accept `veg`, `jain`, `eggetarian` and `nonveg`. The eval endpoint requires neither an email nor a street address. Rate-limit token creation and expire temporary accounts without disrupting an active evaluation.

### Eight MCP tools

Expose **`/mcp`** directly over Streamable HTTP with `Authorization: Bearer <token>`. Test initialization, discovery and calls at that exact path. Use Pydantic models for inputs and outputs. Return [structured results](https://modelcontextprotocol.io/specification/2025-06-18/server/tools) plus matching text content. Business failures use `isError` with a stable code, user-facing explanation and recovery hint. Reserve protocol errors for malformed requests.

| Tool | Proposed inputs | Result and behavior |
|---|---|---|
| `search_restaurants` | Optional query, cuisine, veg, spice, price, rating, ETA and sort filters | Eligible restaurants with matching dishes, prices, rating, ETA and applied filters |
| `get_menu` | `restaurant_id`, optional category | Available eligible dishes, structured attributes and count hidden by policy |
| `add_to_cart` | `dish_id`, quantity, optional mode, replacement target, constraints, `reorder_id` and expected cart version | Updated cart. Set zero to remove. Replace validates the complete cart. A delivered order ID with its first dish ID restores all lines atomically into an empty cart. |
| `view_cart` | None | Current items, quantities, version, constraints, total, ETA and any blocking issues |
| `preview_order` | Optional expected cart version | Revalidated itemized summary, `confirmation_id`, expiry and second-approval requirement |
| `place_order` | Required `confirmation_id`, optional `reconfirmation_id` | Confirmed order, pending second approval or explicit refusal. Only this operation creates orders. |
| `track_order` | Optional `order_id`, default to latest owned order | Current status, timeline and remaining estimate |
| `cancel_order` | `order_id` | Owned order's terminal cancellation or `CANNOT_CANCEL` |

REST routes under `/api/restaurants`, `/api/cart` and `/api/orders` delegate to the same services. Any REST checkout must run the identical confirmation procedure. The web client refreshes its cart from committed results after every edit or error.

## 3. Data model and ownership

Use integer paise for storage and arithmetic. Convert decimal INR exactly at the boundary. Store timestamps in UTC and evaluate restaurant hours in `Asia/Kolkata`. Each table has a primary key. Use foreign keys for the relationships below.

| Records | Important fields and constraints |
|---|---|
| `users`, `profiles`, `api_tokens` | Unique login email for regular users, eval flag, one profile per user, profile revision, address, coordinates, diet, allergens, budget, unique token digest, kind and expiry |
| `restaurants` → `dishes` | Stable source IDs, city, coordinates, hours, rating, cuisine, availability, prep time, price, spice, veg class, Jain flag, allergens, known-data and conflict flags |
| `carts` → `cart_items` | The user ID doubles as the permanent cart ID. Each cart has a version, restaurant and active constraints. Unique cart/dish pair, positive quantity and price snapshot. Empty cart has no restaurant. |
| `order_previews` | Owner, cart ID and version, profile revision, immutable quoted items, address, total, constraints, expiry, state and optional second challenge. One active preview per cart. |
| `orders` → `order_items` | Owner, unique preview reference, restaurant, total, address and dish snapshots, placement and cancellation times, scheduled transitions |
| `chat_sessions` → `chat_messages` | Owner, structured constraints, selected item, pending preview, approval stage, turn IDs and messages. Unique client message ID per session prevents duplicate turns. |
| `tool_audit` | Trace ID, owner, tool, outcome code, duration and redacted identifiers. Exclude raw prompts, tokens, confirmation IDs and delivery addresses. |

Scope every private read and write to the authenticated owner, including child rows and event subscriptions. Add [PostgreSQL row policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) for private commerce and chat tables using transaction-local identity and a non-owner application role without bypass privileges. Verify isolation with the deployed application role and a reused pooled connection. Index catalogue lookups by city and restaurant, order history by owner and placement time, and previews by cart and state.

## 4. Catalogue and ordering policy

**Import.** Validate source IDs, relationships, currency, coordinates, hours and dietary fields. Reconcile JSON and CSV where both exist. Upsert by source ID and report counts, missing fields, conflicts and rejected rows. Check the expected six cities, 120 restaurants and 3,000 dishes. Keep sample intents out of model context.

**Untrusted text.** Raw restaurant descriptions stay outside prompts and tool results. Return only approved structured fields and bounded display labels. Treat names and labels as data. Text matching can flag suspicious records for review. It cannot authorize actions, change policies or establish allergen safety.

**Policy decisions.** One Python validator checks the proposed cart at mutation, preview and placement. Search and menus reuse its eligibility rules. Re-read the latest profile, catalogue and opening hours before committing. A profile change invalidates pending approval and forces cart revalidation. Remove or quarantine newly ineligible lines before the cart can proceed.

| Rule | Decision |
|---|---|
| Diet and allergens | Combine profile and request exclusions. Never weaken profile restrictions through chat. Require explicit Jain eligibility. Normalize known aliases, distinguish unknown from explicitly empty allergen data and block uncertain matches for affected users. |
| Spending | Use the profile budget as the default ceiling. A lower explicit request tightens it. A higher amount requires an intentional profile change under this conservative design. Include all stated charges and quantities. Preserve strict “under” versus inclusive “up to”. |
| Cart edits | One restaurant per cart. Reject closed shops, unavailable items and conflicting replacements. Validate a candidate copy before committing. Failed edits preserve the previous cart and show the reason. Allow removal of an invalid line. |
| ETA | Use the longest dish preparation time plus distance-based travel. For a city-only user, use a documented city reference point. Apply the same calculation to search, cart and checkout. |
| No match | State which condition failed and ask one useful question. Offer alternatives within policy. Never quietly relax a limit. |

**Dataset-dependent decisions.** Validate egg and Jain labels, allergen aliases, city reference points, travel speed, hours, fees and sample budget semantics against the official files. Record chosen defaults in the README. Avoid arbitrary distance cutoffs, fees and preparation buffers. Catalogue data cannot establish real-world food safety.

## 5. Checkout and approval

A preview is a time-limited quote for one user and one cart revision. Use a random opaque ID backed by a database row. This keeps expiry, revocation and consumption in one place. A separate signed payload would still need storage for single use.

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> AwaitingYes: preview_order
    AwaitingYes --> Placed: Approved and total at most INR 2000
    AwaitingYes --> AwaitingSecondYes: Approved and total above INR 2000
    AwaitingSecondYes --> Placed: New approval and valid challenge
    AwaitingYes --> Draft: Decline, edit, expiry or stale quote
    AwaitingSecondYes --> Draft: Decline, edit, expiry or stale quote
    Placed --> [*]
```

1. **Preview.** Lock the cart, validate all lines, compute the total and supersede earlier active previews. Save the quote with a proposed five-minute expiry. Commit and display the exact items, total, delivery summary and ETA. No transaction stays open during a conversation.
2. **First approval.** Genie accepts an unambiguous new user turn tied to the displayed preview. Its controller supplies the ID to `place_order`. The model cannot invent consent. A decline revokes the pending quote. An edit resets approval even if the user starts with “yes”.
3. **Above ₹2,000.** The first valid placement call persists a pending challenge and returns `RECONFIRMATION_REQUIRED` with a fresh `reconfirmation_id` and the total. No order exists yet. A repeated first call stays pending. After a second distinct affirmative turn, submit both IDs. Reject a boolean shortcut, an unrelated challenge or an expired quote. Exactly ₹2,000 needs one approval.
4. **Commit.** Acquire relevant [row locks in consistent order](https://www.postgresql.org/docs/current/explicit-locking.html) across writers, starting with profile, cart and preview. Verify ownership, state, expiry, revisions and challenge. Recompute eligibility, prices and totals from current records. Reject changed terms with `CONFIRMATION_STALE`. In one transaction insert the order and item snapshots, consume the preview, clear the cart and increment its version.
5. **Retries.** A unique order reference to the preview prevents double creation. A repeat of the same completed request by its owner returns the existing receipt without writing another order. A foreign ID discloses nothing. Test simultaneous calls from independent connections.

**Trust boundary.** The server can verify the preview and challenge sequence. Genie can additionally check actual user messages against the current stage. An independent MCP client controls its own approval UI, so the server cannot prove that a human clicked yes there.

## 6. Genie and delivery

The local build accepts common Roman Hindi food phrases and replies in English. In [intent.py](backend/app/genie/intent.py), “ke andar” sets a strict upper bound and “moongphali bilkul nahi” excludes peanuts. Short quantity changes and swaps can bypass the provider. The model can propose one cart change. It has no checkout action.

[Chat](backend/app/api/chat.py) and the [controller](backend/app/genie/controller.py) use the same approval check. “Haan?” invalidates the pending quote and prompts for clarification. “Haan, lekin do kar do” requests an edit. “Haan, confirm kar do” can advance one stage with the current approval. The commerce service rechecks the cart and quote during placement.

Browsing ranks eligible choices by ETA. A tie favours breakfast items from 05:00 to 10:59 IST, snacks from 16:00 to 18:59 and rice or thali dishes at other times. Price and dish ID break remaining ties. This heuristic uses dish names and leaves eligibility unchanged.

**Runtime.** Revision `0003` adds `chats` and `chat_turns` with per-owner row policies. Each submitted message has a unique ID within the account. A short database transaction reserves the turn for 50 seconds. MCP and intent processing have 35 seconds and a maximum of eight tool calls. Reply streaming has a separate twelve-second timeout. The worker continues after a browser disconnect. A duplicate request returns 409 and the client reads the persisted history and latest cart. Only the 40 most recent turns are returned.

The controller creates a two-minute bearer credential for the signed-in owner, stores its digest and removes it on exit. It connects to the same HTTP MCP route as external clients. A single optional OpenAI-compatible model can propose one validated `Change` per language turn. An empty model name selects the limited development parser. Exact approvals, declines, cart controls, tracking and cancellation follow deterministic paths. The UI receives a fresh approval handle per stage. The controller retains both MCP checkout identifiers. When a turn abandons a preview, the chat transaction revokes only that owner's matching quote before attempting any new edit.

A turn begins with the authenticated profile, persisted request constraints, current cart and selected line. The model proposes a typed change. Merge only fields the user changed, validate them and retain all other limits. Store active restrictions with the cart so another client cannot accidentally discard them. An external client must communicate any extra constraints that exist only in its own conversation.

| Example turn | Controller behavior |
|---|---|
| “Spicy veg under ₹300, no peanuts, within 30 minutes.” | Capture all limits, search and show matching dishes. |
| “Make it two.” | If one line is selected, set its quantity to two. If two lines are plausible, ask which one. Two ₹180 items exceed the limit, so retain the original line. |
| “Yes, but swap the paneer for something milder.” | Treat as an edit. Invalidate approval, attempt one atomic swap, then present a fresh preview. |
| “Haan, confirm.” | Accept only in the correct approval stage after a displayed quote. A duplicate message cannot advance two stages. |

Limit model steps and time per turn. Keep checkout under controller control. Require a clear cancellation request and identify the order before calling `cancel_order`. If the model times out, show the last committed cart and allow retry. Never retry a mutation blindly.

**Streaming chat.** `POST /api/chat` emits `tool` and `cart` events during execution. For model-parsed suggestions and previews with usage data, [replies.py](backend/app/genie/replies.py) builds two permitted responses from verified prices and delivery estimates. A second streaming request chooses wording with no tools, credentials, addresses, raw user input or menu descriptions in the prompt. A strict JSON schema restricts the reply to the two verified strings. The decoder reads partial strings, including escaped currency symbols, as the response arrives. A provider chunk may contain more than one token. Python emits a `delta` only if the accumulated prefix still matches a permitted answer. Divergence, timeout or disconnect completes the matching sentence locally without repeating a tool call. The usage record includes a fallback reason when the provider response is incomplete. Rule-based replies use local word fragments. This constrains phrasing and adds a provider round trip in exchange for control over every visible claim. The evaluation counts both calls and withholds a total estimate if streaming usage is missing.

The browser appends deltas to one pending turn. After persistence the server sends the canonical `text` and then `done` with the preview and approval state. The browser replaces the draft and enables checkout only at completion. A client that loses the connection reloads state instead of resubmitting the order.

**Tracking.** `GET /api/orders/{id}/events` checks the browser session and order owner before sending HTTP 200. Each connection starts with a current receipt and full timeline. One EventSource drives the status above the chat composer and the cart timeline. EventSource reconnects after a dropped connection. Every two seconds the server rechecks the session and order, sending a snapshot when status or remaining minutes change. It sends a heartbeat during quiet periods and stops on logout, cancellation or delivery. This keeps restart recovery simple at the cost of periodic database reads per subscriber.

**Simulator.** Persist transition times at placement. An injectable clock derives `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` consistently for REST, MCP and SSE. The proposed cancellation window covers PLACED and ACCEPTED. Lock the order, calculate current state and persist `CANCELLED` as terminal. No worker or per-order timer is required.

**Delivered meals.** For “review my usual”, rank identical sets of dish IDs and quantities by frequency over the owner's latest 50 completed deliveries. Recency breaks ties. Exclude cancellations and orders still in flight. With an empty cart, try at most three distinct baskets through MCP. The service verifies ownership again, restores all quantities in one transaction and rechecks current prices, availability, profile, allergens, budget and ETA. The resulting preview needs fresh approval. Existing carts stay intact.

## 7. Verification and operations

- **End-to-end evaluation.** Target all 40 official intents, with 25 as the required minimum. Run fresh profiles through the actual agent, model and HTTP MCP path. A scripted user supplies only the replies specified by the case. An independent checker compares expected outcomes with tool calls, final cart and orders. It must detect forbidden intermediate actions even if the final reply looks correct.
- **Report.** Include success count over all attempted cases, violations by type, average tool calls, latency and cost. Keep failures and timeouts in the denominator. Record commit, model, dataset version, run settings, token counts and price assumptions. Publish redacted results and one genuine failure analysis in the README.
- **Release.** Run migrations, seed twice to check repeatability, verify `/healthz` and database-backed `/readyz`, then test both a clean browser and MCP Inspector against the public URL. Keep secrets in deployment configuration. Check model quota, streaming behavior and database availability through 31 January 2027.
