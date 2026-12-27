# How Twiggy processes an order

The web app and MCP clients use the same Python services and PostgreSQL database. A user can edit a cart in one client and review it in another. Conversations stay separate.

```mermaid
flowchart LR
    Web[Next.js static site] --> API[FastAPI]
    API --> Chat[Genie]
    Chat -->|Parse requests and stream replies| Model[Optional model provider]
    Chat -->|Tool calls| MCP[MCP server]
    Client[External assistant] -->|Streamable HTTP| MCP
    API --> Services[Commerce services]
    MCP --> Services
    Services --> DB[(PostgreSQL)]
```

## Identity and access

The [API](backend/app/api/) authenticates browser requests with a session cookie. Browser writes require the configured origin and `X-Twiggy: web`. Sessions last up to 12 hours.

The [MCP server](backend/app/mcp_server/) accepts bearer tokens. An account token shares the browser user's profile, cart and order history. An evaluation token belongs to a new user. The server derives ownership from the credential. PostgreSQL row policies restrict access to the current owner during each transaction.

## Data model

The [SQLAlchemy models](backend/app/db/models.py) define 12 PostgreSQL tables. The diagram follows their foreign keys. A user can have one current cart and many past orders.

```mermaid
erDiagram
    users ||--o| profiles : has
    users ||--o{ api_tokens : owns
    users ||--o| chats : maintains
    users ||--o{ chat_turns : sends
    users ||--o| carts : owns
    restaurants ||--o{ dishes : offers
    restaurants |o--o{ carts : supplies
    carts ||--o{ cart_items : contains
    dishes ||--o{ cart_items : identifies
    carts ||--o{ order_previews : generates
    order_previews ||--o| orders : authorizes
    users ||--o{ orders : places
    orders ||--|{ order_items : contains
```

- **Cart edits.** Each cart line uses the pair `(user_id, dish_id)` as its key. An empty cart can have no restaurant. Adding the first dish selects one.
- **Approval.** Each preview records the cart version, profile revision, quoted items and expiry. A partial unique index allows one active preview per user. The unique `orders.preview_id` prevents two orders from the same approval.
- **Receipts.** Order lines store the dish name, quantity and unit price in paise at checkout. Later menu changes leave the original receipt intact.

## Finding a dish

[Genie](backend/app/genie/) interprets requests in English or Hinglish. The model can suggest a search or cart edit. [Commerce services](backend/app/services/) check the request against the catalogue and profile before changing the cart. Raw dish descriptions stay out of the model prompt.

- Vegetarian profiles exclude meat and eggs. Jain profiles also require the Jain flag. Eggetarian profiles allow vegetarian and egg dishes.
- Conflicting diet labels exclude a dish. Unknown allergen information excludes it when a user has declared an allergy. These checks depend on menu data.
- Travel time uses the straight-line distance from a city centre estimated from restaurant coordinates, at 20 km/h, plus preparation time. A street address does not change this estimate.
- Restaurant hours use India time. A restaurant closes at the end of its stated interval. The evaluation clock overrides menu time only.

## Cart and approval

1. A cart holds dishes from one restaurant. A request can tighten the profile limits. These additional restrictions last until the cart empties. For example, `under_inr: 300` excludes ₹300 while `budget: 300` includes it.
2. Use `mode=set` to change quantity, `mode=remove` to delete a line or `mode=replace` with `replace_dish_id` to swap dishes. Passing `expected_cart_version` protects edits and previews against changes made in another client. A failed edit leaves the cart intact.
3. `preview_order` returns an itemized quote valid for five minutes. A cart or profile change invalidates it. The client must show the quote and obtain explicit approval before sending its `confirmation_id` to `place_order`.
4. Above ₹2,000 the first approval returns `RECONFIRMATION_REQUIRED`. Ask again and send both the original ID and `reconfirmation_id`. A retry of a completed checkout returns the original receipt. An external assistant is responsible for collecting consent.

## Tracking and repeat orders

The simulator calculates status from stored UTC timestamps. Orders progress from placed to accepted, preparing, out for delivery and delivered. Cancellation is allowed only while placed or accepted.

The browser uses server-sent events for chat and delivery updates. It can resume tracking after a reload. MCP clients call `track_order`. **My Orders** shows the full history. A reorder checks current prices and restrictions and needs fresh approval.

## Design trade-offs

| Decision | Benefit | Cost |
|---|---|---|
| Genie calls the same MCP tools as external assistants | Both clients exercise the same checkout rules and error handling. | Each tool call adds an HTTP round trip and requires a short-lived credential. |
| Stream browser updates with server-sent events | The browser can reconnect and resume tracking after a refresh. | Updates flow one way. Edits and approvals need separate requests, and the proxy must forward events without buffering. |
| Calculate delivery progress from stored timestamps | Tracking survives restarts without a background worker. | The simulation cannot reflect traffic or courier delays. |
| Run the app and database on one host | A small deployment needs fewer services to operate. | A host outage takes both offline. Adding workers also requires shared rate limits. |

## Hosting

The [Docker build](Dockerfile) packages the static site with FastAPI. The [hosted installation](deploy/lightsail/README.md) runs nginx, one Python worker and PostgreSQL on the same machine. nginx passes the authorization header and disables buffering for streams. The daily provider counter persists in SQLite across restarts. Request throttling uses process memory, so multiple workers would need shared counters.
