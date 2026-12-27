import { test, expect } from "@playwright/test";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { createInterface } from "node:readline";
import { copyFile, mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const origin = "http://127.0.0.1:8010";
const headers = { Origin: origin, "X-Twiggy": "web" };

async function codex(token, home) {
  await mkdir(home, { recursive: true });
  await copyFile(
    fileURLToPath(new URL("../../config/codex-twiggy.toml", import.meta.url)),
    home + "/config.toml",
  );
  const windows = process.platform === "win32";
  const child = spawn(
    windows ? "cmd.exe" : "codex",
    windows ? ["/d", "/c", "codex.cmd app-server"] : ["app-server"],
    {
      cwd: home,
      windowsHide: true,
      env: { ...process.env, CODEX_HOME: home, TWIGGY_MCP_TOKEN: token },
      stdio: ["pipe", "pipe", "ignore"],
    },
  );
  let id = 0;
  const pending = new Map();
  const lines = createInterface({ input: child.stdout });
  lines.on("line", (line) => {
    const msg = JSON.parse(line);
    if (pending.has(msg.id)) pending.get(msg.id)(msg);
  });
  function stop() {
    child.stdin.end();
  }
  function rpc(method, params) {
    const key = ++id;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(key);
        reject(Error("Timeout: " + method));
      }, 25000);
      pending.set(key, (msg) => {
        clearTimeout(timer);
        pending.delete(key);
        if (msg.error)
          reject(
            Error(
              method + " " + msg.error.message.replaceAll(token, "[redacted]"),
            ),
          );
        else resolve(msg.result);
      });
      child.stdin.write(
        JSON.stringify({ jsonrpc: "2.0", id: key, method, params }) + "\n",
      );
    });
  }
  try {
    await rpc("initialize", {
      clientInfo: { name: "twiggy_test", title: "Twiggy test", version: "1.0" },
      capabilities: { experimentalApi: true },
    });
    child.stdin.write('{"jsonrpc":"2.0","method":"initialized"}\n');
    const { thread } = await rpc("thread/start", {
      ephemeral: true,
      approvalPolicy: "never",
      sandbox: "read-only",
    });
    const { data } = await rpc("mcpServerStatus/list", {});
    const server = data.find((s) => s.name === "twiggy");
    expect(Object.keys(server?.tools ?? {}).sort()).toEqual([
      "add_to_cart",
      "cancel_order",
      "get_menu",
      "place_order",
      "preview_order",
      "search_restaurants",
      "track_order",
      "view_cart",
    ]);
    return {
      stop,
      async call(tool, args = {}, error = false) {
        const res = await rpc("mcpServer/tool/call", {
          threadId: thread.id,
          server: "twiggy",
          tool,
          arguments: args,
        });
        expect(
          !!res.isError,
          tool + " " + (res.structuredContent?.code ?? ""),
        ).toBe(error);
        return res.structuredContent;
      },
    };
  } catch (e) {
    stop();
    throw e;
  }
}

test.skip(
  process.env.TWIGGY_CODEX_TEST !== "1",
  "Requires the installed Codex CLI and local official menu",
);
test("Codex and website use one cart and order history", async ({
  page: p,
}, info) => {
  await p.goto(origin);
  await p.locator("[name=email]").fill(randomUUID() + "@example.com");
  await p.locator("[name=password]").fill(randomUUID() + "Aa1!");
  await p.locator("[name=address]").fill("Test Road");
  await p.locator("[name=budget]").fill("600");
  await p.getByRole("button", { name: "Start chatting" }).click();
  await expect(p.locator(".compose")).toBeVisible();
  const issued = await p.request.post(origin + "/api/mcp/token", { headers });
  expect(issued.status()).toBe(200);
  const { token } = await issued.json();
  let agent;
  try {
    agent = await codex(token, info.outputPath("codex-home"));
    const { call } = agent;
    const found = await call("search_restaurants", {
      query: "Rava Upma",
      max_price_inr: 300,
      veg_only: true,
    });
    const restaurant = found.restaurants.find((r) =>
      r.dishes.some((d) => d.name === "Rava Upma" && d.price_inr === 272),
    );
    expect(restaurant, "Use the official menu at 20:00 IST").toBeDefined();
    const menu = await call("get_menu", {
      restaurant_id: restaurant.restaurant_id,
    });
    const dish = menu.dishes.find(
      (d) => d.name === "Rava Upma" && d.price_inr === 272,
    );
    const dish_id = dish.dish_id;
    await call("add_to_cart", { dish_id });
    const before = await call("preview_order");
    expect(before.total_inr).toBe(272);
    await p.reload();
    await expect(p.locator(".basket .counter")).toHaveText("1");
    await p.getByRole("button", { name: "Increase Rava Upma" }).click();
    await expect(p.locator(".basket .counter")).toHaveText("2");
    const cart = await call("view_cart");
    expect(cart.total_inr).toBe(544);
    expect(
      (
        await call(
          "place_order",
          { confirmation_id: before.confirmation_id },
          true,
        )
      ).code,
    ).toBe("CONFIRMATION_STALE");
    expect((await call("add_to_cart", { dish_id }, true)).code).toBe(
      "BUDGET_EXCEEDED",
    );
    const quote = await call("preview_order");
    expect(quote.total_inr).toBe(544);
    expect(quote.items.map((d) => [d.name, d.quantity])).toEqual([
      ["Rava Upma", 2],
    ]);
    expect(
      (await (await p.request.get(origin + "/api/orders")).json()).orders,
    ).toEqual([]);
    // The synthetic user approves exactly this two-item simulated quote.
    const { order_id } = await call("place_order", {
      confirmation_id: quote.confirmation_id,
    });
    const receipt = await call("track_order", { order_id });
    expect(receipt.total_inr).toBe(544);
    await p.getByRole("button", { name: "My Orders" }).click();
    const row = p.locator("article.order");
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(order_id.slice(0, 8));
    await expect(row).toContainText("2 × Rava Upma");
    await expect(row.locator(".order-live")).toContainText("Live");
    await call("cancel_order", { order_id });
    await expect(row.locator(".order-status")).toHaveAttribute(
      "data-status",
      "CANCELLED",
    );
    expect((await call("view_cart")).items).toHaveLength(0);
    await p.screenshot({ path: info.outputPath("shared-order.png") });
    await p.getByRole("button", { name: "Genie", exact: true }).click();
    await expect(p.locator(".chat-delivery")).toContainText(/cancelled/i);
    await p.request.delete(origin + "/api/mcp/token", { headers });
    const denied = await p.request.post(origin + "/mcp", {
      headers: { Authorization: "Bearer " + token },
    });
    expect(denied.status()).toBe(401);
  } finally {
    agent?.stop();
    await p.request.delete(origin + "/api/mcp/token", { headers });
    await p.request.post(origin + "/api/auth/logout", { headers });
  }
});
