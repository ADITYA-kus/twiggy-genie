# Twiggy with Codex CLI

Tested locally with Codex CLI 0.165.0 on Windows. Orders and payments are simulated. The MCP server runs on loopback. Natural-language prompts and tool results go to the signed-in Codex service. Use fictional account details and a test address.

## Use the website and Codex together

1. Start the [local official catalogue](../README.md#official-catalogue-and-live-evaluation) and install the backend dependencies. Check [readiness](http://127.0.0.1:8010/readyz). The enabled Bengaluru restaurants in v1 list 10:00–23:00 IST.
2. Open [Twiggy](http://127.0.0.1:8010/). Create a test account with a unique email, fictional address, Bengaluru, vegetarian diet and ₹600 budget. Stay signed in.
3. Open PowerShell in the project root. Check `codex login status`. Use `codex login` if needed. Start a separate CLI session with the following command.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m scripts.codex_local
```

Enter the **same local Twiggy credentials** in the terminal prompts. Keep passwords and tokens out of chat. The [launcher](../backend/scripts/codex_local.py) applies [the server settings](../config/codex-twiggy.toml) only to that process. It leaves global Codex settings and existing desktop conversations unchanged. Check the connection with `/mcp` inside the new CLI.

4. Ask Codex “Use Twiggy to find vegetarian Rava Upma under ₹300. Add one ₹272 Rava Upma. Show the cart and stop before checkout.” Review any permission requests.
5. Reload Twiggy. Check the cart or tap **View cart**. Increase the quantity to two. Ask Codex “Read my Twiggy cart again and preview it. Wait for my approval.” Expect two items totaling ₹544. An attempt to add a third exceeds this account's budget.
6. Inspect the dish, quantity, total, ETA and delivery address. To simulate checkout, explicitly approve the latest preview within five minutes. Ask Codex to track the order. Open **My Orders** in the browser and compare the order ID prefix and total. Ask Codex to cancel before preparation starts. Keep the active timeline open to see the live update. Reopen or refresh the page for new orders and cart changes.
7. Exit Codex. The launcher logs out its own web session and revokes all assistant tokens on that Twiggy account. A separate browser session stays signed in. If the launcher is killed, sign out on the website to revoke tokens or wait for expiry.

## Account and consent

- Streamable HTTP uses `http://127.0.0.1:8010/mcp` with an Authorization bearer header. A signed-in session can request a one-hour token with `POST /api/mcp/token`. Use `DELETE /api/mcp/token` to revoke all assistant tokens on that account. Both endpoints require the session cookie, matching Origin and `X-Twiggy: web`. The server stores a digest. The launcher supplies the bearer via `TWIGGY_MCP_TOKEN` in the child process environment.
- Each `POST /api/eval/token` intentionally creates a separate evaluation user. Those identities cannot access a website account. Browser cookies alone cannot authenticate MCP.
- Connected clients share the cart, profile restrictions and order records. They have separate conversations. Cart changes invalidate old quotes. Request another preview after any edit. The external assistant must obtain user consent before calling `place_order`. Above ₹2,000 ask again for the second approval. The interactive launcher requests Codex permission prompts for placement and cancellation.
- The eight tools include `track_order` for the latest or a specified order. Full paginated history is on **My Orders**. A 401 usually means the token expired or was revoked. Relaunch and sign in again.

## Reproduce the checks

Use the official dataset, installed Edge and the backend and web dependencies. Start the local test clock in the project root, run the checks and restore real menu hours afterward. This creates disposable local accounts, carts and order records. The test clock changes restaurant hours only.

```powershell
docker compose -f compose.yaml -f compose.official.yaml -f compose.eval.yaml up -d --build --wait
try {
  $env:TWIGGY_CODEX_TEST = '1'
  npm.cmd --prefix web run test:e2e -- codex.spec.mjs
  if ($LASTEXITCODE -ne 0) { throw 'Codex client test failed' }
  # Optional live prompt using Codex account quota
  Push-Location backend
  try {
    .\.venv\Scripts\python.exe -m scripts.codex_local --smoke
    if ($LASTEXITCODE -ne 0) { throw 'Codex prompt check failed' }
  } finally { Pop-Location }
} finally {
  Remove-Item Env:TWIGGY_CODEX_TEST -ErrorAction SilentlyContinue
  docker compose -f compose.yaml -f compose.official.yaml up -d --wait
}
```

### What the tests cover

The [browser test](../web/tests/codex.spec.mjs) calls all eight tools through the installed Codex client. It checks shared edits, stale quotes, the budget limit, checkout, tracking, cancellation and token revocation. The test supplies approval in code.

The [local conversation test](codex-natural-27.json) used two prompts. In the first, Codex added one Rava Upma (Regular) for ₹272 and asked for confirmation. The website showed no orders. The second prompt approved the quote and requested tracking and cancellation. The website then showed one cancelled order and an empty cart. The available tools were restricted separately for each prompt.

The optional `--smoke` command stops at the preview and uses Codex account quota.
