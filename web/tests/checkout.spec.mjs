import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";
const button = (p, name) =>
  p.getByRole("button", { name, exact: typeof name === "string" });
async function signup(p, budget = 1200) {
  await p.goto("/");
  await expect(button(p, "Start chatting")).toBeEnabled();
  const email = randomUUID() + "@example.com";
  const password = "Aa7!" + randomUUID();
  await p.locator("[name=email]").fill(email);
  await p.locator("[name=password]").fill(password);
  await p.locator("[name=address]").fill("12 Test Road, Bengaluru");
  await p.locator("[name=budget]").fill(String(budget));
  const response = p.waitForResponse("**/api/auth/signup");
  await button(p, "Start chatting").click();
  const signupResponse = await response;
  if (signupResponse.status() === 429) {
    // Only retry a signup explicitly rejected by the local per-IP limit.
    const seconds = Number(signupResponse.headers()["retry-after"] || 60);
    test.setTimeout(test.info().timeout + (seconds + 1) * 1000);
    await p.waitForTimeout((seconds + 1) * 1000);
    await button(p, "Start chatting").click();
  }
  await expect(p.locator(".compose input")).toBeVisible();
  return { email, password };
}
test.describe("Small screen onboarding", () => {
  test.use({
    viewport: { width: 320, height: 568 },
    isMobile: true,
    hasTouch: true,
    reducedMotion: "reduce",
  });
  test("suggestions, navigation, recovery and reduced motion", async ({
    page: p,
  }) => {
    await signup(p);
    await expect(p.locator(".greeting h1")).toBeInViewport({ ratio: 0.95 });
    await expect(p.locator(".feed")).toHaveJSProperty("scrollTop", 0);
    await button(p, /Spicy/).tap();
    const input = p.getByLabel("Message Genie");
    await expect(input).toBeFocused();
    await expect(input).toHaveValue(/spicy/i);
    await expect(input).not.toHaveValue(/peanut|order/i);
    await button(p, "Profile").tap();
    await expect(p.locator("[name=city]")).toBeInViewport();
    await button(p, "Menu").tap();
    const q = p.getByRole("searchbox");
    await q.fill("xyzdoesnotexist");
    await q.press("Enter");
    await button(p, "Show all dishes").tap();
    await expect(q).toHaveValue("");
    await expect(p.locator(".dish").first()).toBeVisible();
    await button(p, "Genie").tap();
    await expect(input).toHaveValue(/spicy/i);
    await input.press("Enter");
    await expect(
      p.getByRole("region", { name: "Genie recommendations" }),
    ).toBeVisible();
    await expect(p.locator(".context")).toContainText("1,200");
    expect((await (await p.request.get("/api/cart")).json()).items).toEqual([]);
    await layout(p);
    expect(await p.evaluate(() => document.getAnimations().length)).toBe(0);
  });
});
for (const width of [375, 1366, 320]) {
  test.describe("Discovery " + width, () => {
    const mobile = width < 821;
    test.use({
      viewport: { width, height: width === 320 ? 568 : 800 },
      isMobile: mobile,
      hasTouch: mobile,
    });
    test("cuisine filters and interactive recommendations", async ({
      page: p,
    }, info) => {
      const hit = (l) => (mobile ? l.tap() : l.click());
      const errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      await signup(p);
      await hit(button(p, "Menu"));
      const pick = p.getByRole("combobox", { name: "Cuisine" });
      const choices = p.getByRole("group", { name: "Cuisine" });
      const q = p.getByRole("searchbox");
      const summary = p.locator(".results-summary");
      const rows = p.locator(".dish");
      const select = async (name) => {
        if (mobile) await pick.selectOption({ label: name });
        else await hit(button(choices, name));
      };
      const active = async (name) => {
        if (mobile)
          await expect(pick).toHaveValue(name === "All cuisines" ? "" : name);
        else
          await expect(button(choices, name)).toHaveAttribute(
            "aria-pressed",
            "true",
          );
      };
      await expect(rows.first()).toBeVisible();
      await active("All cuisines");
      await q.fill("dosa");
      await p.getByLabel("Sort").selectOption("price");
      await p.getByLabel("Maximum delivery minutes").fill("60");
      const response = p.waitForResponse(
        (r) =>
          r.url().includes("api/menu?") && r.url().includes("cuisine=South"),
      );
      await select("South Indian");
      const menu = await (await response).json();
      expect(menu.restaurants.length).toBeGreaterThan(0);
      expect(
        menu.restaurants.every((r) => r.cuisine === "South Indian"),
      ).toBeTruthy();
      await expect(summary).toContainText("South Indian");
      await expect(rows).toHaveCount(
        menu.restaurants.flatMap((r) => r.dishes).length,
      );
      await active("South Indian");
      await layout(p);
      await p.screenshot({ path: info.outputPath("cuisine.jpg") });
      await hit(button(p, "Genie"));
      await hit(button(p, "Menu"));
      await active("South Indian");
      await expect(q).toHaveValue("dosa");
      await expect(p.getByLabel("Sort")).toHaveValue("price");
      await expect(p.getByLabel("Maximum delivery minutes")).toHaveValue("60");
      await q.fill("no-such-dish-xyz");
      await select("North Indian");
      await expect(summary).toContainText(/no |nothing|isn/i);
      await expect(rows).toHaveCount(0);
      await hit(button(p, "Clear all"));
      await active("All cuisines");
      await expect(rows.first()).toBeVisible();
      await hit(button(p, "Genie"));
      const message = p.getByLabel("Message Genie");
      await message.fill("show menu");
      await message.press("Enter");
      const card = p.getByRole("region", { name: "Genie recommendations" });
      await expect(card).toBeVisible();
      const art = await card.locator(".dish-art").boundingBox();
      const bounds = await card.locator(".pick-info").boundingBox();
      expect(art.width).toBeGreaterThanOrEqual(60);
      expect(art.x).toBeGreaterThanOrEqual(bounds.x);
      expect(art.y).toBeGreaterThanOrEqual(bounds.y);
      expect(art.x + art.width).toBeLessThanOrEqual(
        bounds.x + bounds.width + 1,
      );
      expect(art.y + art.height).toBeLessThanOrEqual(
        bounds.y + bounds.height + 1,
      );
      const done = await (await p.request.get("/api/chat")).json();
      const first = done.options[0];
      await expect(card.locator("h3")).toHaveText(first.name);
      await expect(card).toContainText(first.cuisine);
      await expect(card).toContainText(first.restaurant);
      await expect(card).toContainText(
        /Contains |No allergens listed|Allergen information unavailable/,
      );
      await expect(button(card, /^Decrease portions/)).toBeDisabled();
      await hit(button(card, /^Increase portions/));
      const price = "₹" + (2 * first.price_inr).toLocaleString("en-IN");
      await expect(button(card, /^Add 2/)).toContainText(price);
      await hit(button(card, "Next recommendation"));
      await expect(card.locator("h3")).toHaveText(done.options[1].name);
      await expect(card.locator(".counter")).toContainText("1");
      await button(card, "Previous recommendation").press("Enter");
      await expect(card.locator(".counter")).toContainText("2");
      expect((await (await p.request.get("/api/cart")).json()).items).toEqual(
        [],
      );
      await layout(p);
      await p.screenshot({ path: info.outputPath("recommendations.jpg") });
      await hit(button(card, /^Add 2/));
      if (mobile) {
        await expect(p.locator(".cart-jump")).toContainText("2 items");
        await hit(p.locator(".cart-jump"));
      }
      await expect(button(p, /^Place order/)).toContainText(price);
      await expect(p.locator(".basket .counter")).toContainText("2");
      await expect(p.locator(".chat-delivery")).toHaveCount(0);
      await expect(card).toHaveCount(0);
      await hit(button(p, "Decline and keep cart"));
      await expect(button(p, "Review order")).toBeEnabled();
      expect(errors).toEqual([]);
    });
  });
}
test("Discovery respects budget and rejects an outdated card", async ({
  page: p,
  context,
}) => {
  await signup(p, 300);
  const input = p.getByLabel("Message Genie");
  await input.fill("show menu");
  await input.press("Enter");
  const card = p.getByRole("region", { name: "Genie recommendations" });
  await expect(card).toBeVisible();
  const increase = button(card, /^Increase portions/);
  while (await increase.isEnabled()) await increase.click();
  await expect(card).toContainText("Another portion would exceed your budget");
  const second = await context.newPage();
  await second.goto("/");
  const row = await upma(second);
  await button(row, /^Add /).click();
  await expect(second.locator(".cart-jump")).toContainText("1 item");
  await second.close();
  await button(card, /^Add /).click();
  await expect(p.locator(".genie").getByRole("alert")).toContainText(
    "cart changed",
  );
  await expect(card).toHaveCount(0);
  await expect(p.locator(".basket .counter")).toHaveText("1");
  await expect(p.locator(".basket")).toContainText("Rava Upma");
  await expect(p.locator(".chat-delivery")).toHaveCount(0);
});
async function checkLoop(p) {
  const dialog = p.getByRole("dialog");
  const buttons = dialog.locator("button:visible:enabled");
  await expect(buttons.first()).toBeFocused();
  for (let i = 0; i < 2; i++) {
    await p.keyboard.press("Shift+Tab");
    await expect(buttons.last()).toBeFocused({ timeout: 2000 });
    await p.keyboard.press("Tab");
    await expect(buttons.first()).toBeFocused({ timeout: 2000 });
  }
}

for (const width of [375, 650]) {
  test("sheet regression " + width, async ({ page: p }) => {
    await p.setViewportSize({ width, height: 625 });
    await signup(p, 300);
    const row = await upma(p);
    const name = row.locator(".dish-name");
    await name.click();
    await checkLoop(p);
    const dialog = p.getByRole("dialog");
    await button(dialog, /^Add /).click();
    await expect(dialog.locator(".counter")).toContainText("1");
    // Add is replaced by quantity controls. Reach the first stop by keyboard.
    await expect(dialog.locator("button:focus")).toHaveCount(1);
    for (let i = 0; i < 4; i++) {
      const focused = dialog.locator("button:focus");
      if ((await focused.getAttribute("aria-label")) === "Close details") break;
      await p.keyboard.press("Shift+Tab");
    }
    await checkLoop(p);
    await p.keyboard.press("Escape");
    await expect(name).toBeFocused();
    const query = p.getByRole("searchbox");
    await query.fill("Sweet Corner 85");
    await query.press("Enter");
    const dosa = p
      .locator(".dish")
      .filter({ hasText: "Mysore Masala Dosa" })
      .first();
    const add = button(dosa, /^Add /);
    await add.waitFor();
    const bar = p.locator(".cart-jump");
    for (let i = 0; i < 2; i++) {
      await add.evaluate((b) =>
        window.scrollBy(
          0,
          b.getBoundingClientRect().bottom -
            document.querySelector(".cart-jump").getBoundingClientRect().top +
            18,
        ),
      );
      const box = await add.boundingBox();
      const rejection = p.waitForResponse("**/api/cart");
      await p.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
      expect((await rejection).status()).toBe(409);
      const alert = dosa.getByRole("alert");
      await expect(alert).toContainText("₹28");
      await expect(alert).toContainText("₹244");
      await expect(add).toBeFocused();
      await expect
        .poll(async () => {
          const a = await add.boundingBox();
          return (await bar.boundingBox()).y - a.y - a.height;
        })
        .toBeGreaterThanOrEqual(12);
      await expect
        .poll(async () => {
          const a = await alert.boundingBox();
          return a ? (await bar.boundingBox()).y - a.y - a.height : -1;
        })
        .toBeGreaterThanOrEqual(12);
      await expect(bar).toContainText("1 item");
    }
    await bar.click();
    await checkLoop(p);
    await p.keyboard.press("Escape");
    await expect(bar).toBeFocused();
    await bar.click();
    await button(p, "Remove Rava Upma").click();
    await expect(p.locator(".question").last()).toHaveText("Remove Rava Upma");
    await expect(p.locator(".feed")).toContainText("Rava Upma removed");
    await p.reload();
    await expect(p.locator(".question").last()).toHaveText("Remove Rava Upma");
    await expect(p.locator(".feed")).not.toContainText("D2107");
  });
}
async function layout(p) {
  expect(
    await p.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1);
  const bad = await p.locator("button:visible").evaluateAll((bs) =>
    bs
      .filter(
        (b) => !document.querySelector("dialog[open]") || b.closest("dialog"),
      )
      .filter((b) => b.offsetHeight < 44 || b.offsetWidth < 44)
      .map((b) => b.outerHTML.slice(0, 70)),
  );
  expect(bad.slice(0, 3)).toEqual([]);
}
for (const width of [380, 1366, 320, 360, 390, 430, 768]) {
  const mobile = width < 821;
  test.describe(width + "px", () => {
    test.use({
      viewport: { width, height: width === 320 ? 568 : 800 },
      hasTouch: mobile,
      isMobile: mobile,
    });
    test("menu to simulated checkout and cancellation", async ({
      page: p,
    }, info) => {
      const errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      const hit = (l) => (mobile ? l.tap() : l.click());
      const press = (name) => hit(button(p, name));
      const snap = async (name) => {
        if ([380, 1366].includes(width))
          await p.screenshot({ path: info.outputPath(name + ".jpg") });
      };
      await signup(p);
      const draft = p.getByLabel("Message Genie");
      await draft.fill("A draft");
      await press("Menu");
      const q = p.getByRole("searchbox"),
        eta = p.getByLabel("Maximum delivery minutes"),
        sort = p.getByLabel("Sort");
      await q.fill("dosa");
      await eta.fill("60");
      await sort.selectOption("price");
      await press("Search");
      const rows = p.locator(".dish");
      await expect(rows.first()).toBeVisible();
      const prices = await rows.locator(".dish-price").allTextContents();
      expect(prices.length).toBe(await rows.count());
      const amounts = prices.map((price) =>
        Number(price.replace(/[^0-9.]/g, "")),
      );
      expect(amounts).toEqual([...amounts].sort((a, b) => a - b));
      const names = await rows.allTextContents();
      await press("Genie");
      await expect(draft).toHaveValue("A draft");
      await press("Menu");
      await expect(q).toHaveValue("dosa");
      await expect(eta).toHaveValue("60");
      await expect(sort).toHaveValue("price");
      await expect(rows.first().locator(".dish-name")).toHaveAttribute(
        "aria-label",
        /dosa/i,
      );
      expect(await rows.allTextContents()).toEqual(names);
      await q.fill("xyzdoesnotexist");
      await expect(rows).toHaveCount(0);
      await q.press("Enter");
      await expect(p.locator(".results-summary")).toHaveText(
        /no |couldn|nothing|isn/i,
      );
      await press("Clear all");
      await expect(q).toBeFocused();
      await expect(q).toHaveValue("");
      await expect(eta).toHaveValue("");
      await expect(sort).toHaveValue("eta");
      await expect(rows.first()).toBeVisible();
      await snap("catalogue");
      const grid = await rows.evaluateAll((cards) =>
        cards.map((card) => {
          const { x, y, width, height } = card.getBoundingClientRect();
          const action = card
            .querySelector(".add-item")
            .getBoundingClientRect();
          return { x, y, width, height, bottom: action.bottom };
        }),
      );
      const columns = width >= 1200 ? 4 : width >= 600 ? 2 : 1;
      expect(grid.length).toBeGreaterThan(columns);
      for (const [i, card] of grid.entries()) {
        const start = grid[i - (i % columns)];
        expect(card.x).toBeCloseTo(grid[i % columns].x, 0);
        expect(card.y).toBe(start.y);
        expect(card.height).toBe(start.height);
        expect(card.bottom).toBeCloseTo(start.bottom, 0);
        if (i >= columns)
          expect(
            card.y - grid[i - columns].y - grid[i - columns].height,
          ).toBeLessThanOrEqual(20);
      }
      await q.fill("Rava Upma");
      await q.press("Enter");
      const row = rows
        .filter({ has: button(p, /^Details for Rava Upma from /i) })
        .first();
      await expect(p.locator(".safety").first()).toContainText(
        "Allergen lists may",
      );
      const details = row.locator(".dish-name");
      await expect(details).toBeVisible();
      await snap("menu");
      await layout(p);
      if (mobile) await hit(details);
      else {
        await details.focus();
        await p.keyboard.press("Enter");
      }
      const dialog = p.getByRole("dialog");
      await expect(dialog).toBeVisible();
      await p.keyboard.press("Escape");
      await expect(details).toBeFocused();
      await hit(details);
      await hit(button(dialog, /^Add /));
      await expect(dialog.locator(".counter")).toContainText("1");
      await press("Close details");
      const bar = p.locator(".cart-jump");
      await expect(bar).toContainText("1 item");
      await hit(button(row, /^Increase /));
      await expect(bar).toContainText("2 items");
      await hit(button(row, /^Decrease /));
      await expect(bar).toContainText("1 item");
      await hit(button(row, /^Remove /));
      await expect(bar).toHaveCount(0);
      await hit(button(row, /^Add /));
      await expect(bar).toBeInViewport();
      if (!mobile) {
        const tops = await rows
          .locator(".action-line")
          .evaluateAll((lines) =>
            lines.slice(0, 4).map((line) => line.getBoundingClientRect().top),
          );
        expect(new Set(tops).size).toBe(1);
      }
      await snap("added");
      await hit(bar);
      if (mobile) {
        await expect(dialog).toBeVisible();
        await press("Close cart");
        await expect(bar).toBeFocused();
        expect(
          (await draft.boundingBox()).y + (await draft.boundingBox()).height,
        ).toBeLessThan((await bar.boundingBox()).y);
        await expect(bar).toBeInViewport();
        await snap("genie");
        await hit(bar);
      }
      await press("Review order");
      const place = button(p, /^Place order/);
      await expect(place).toBeVisible();
      await expect(p.locator(".approval")).toContainText("12 Test Road");
      await expect(p.locator(".basket .safety")).toContainText("No payment");
      await snap("review");
      await layout(p);
      await press("Decline and keep cart");
      await expect(button(p, "Review order")).toBeEnabled();
      await press("Review order");
      await hit(place);
      const status = p.locator(".chat-delivery");
      await expect(status).toContainText(/placed|accepted/i);
      await expect(dialog).toHaveCount(0);
      if (mobile) await expect(status).toBeFocused();
      await snap("placed");
      await press("Cancel order");
      await expect(status).toContainText(/cancelled/i);
      await press("Profile");
      await press("Save changes");
      await expect(status).toContainText(/cancelled/i);
      await press("View order history");
      await expect(p.locator(".order-status").first()).toHaveAttribute(
        "data-status",
        "CANCELLED",
      );
      await press("Sign out");
      await expect(p.getByText("Welcome back")).toBeVisible();
      expect(errors).toEqual([]);
    });
  });
}
if (process.env.TWIGGY_FAST_ORDERS === "1") {
  for (const width of [375, 1366]) {
    test.describe("My Orders " + width, () => {
      const mobile = width < 821;
      test.use({
        baseURL: "http://127.0.0.1:8011",
        viewport: { width, height: 800 },
        hasTouch: mobile,
        isMobile: mobile,
      });
      test("track, reorder, review and cancel", async ({ page: p }, info) => {
        const errors = [];
        p.on("pageerror", (e) => errors.push(e.message));
        const hit = (l) => (mobile ? l.tap() : l.click());
        const press = (name) => hit(button(p, name));
        const orders = p.locator("article.order");
        const latest = orders.first();
        const status = latest.locator(".order-status");
        const place = async () => {
          await press("Review order");
          await expect(p.locator(".approval")).toContainText("272");
          await press(/^Place order/);
          await expect(p.locator(".chat-delivery")).toContainText(
            /placed|accepted/i,
          );
          await press("My Orders");
        };
        await signup(p);
        await p.route("**/api/orders?*", (route) => route.abort(), {
          times: 1,
        });
        await press("My Orders");
        await press("Retry");
        await expect(p.getByText("No orders yet")).toBeVisible();
        await press("Genie");
        const row = await upma(p);
        await hit(button(row, /^Add /));
        await hit(p.locator(".cart-jump"));
        await place();
        await expect(latest).toContainText("Rava Upma");
        await expect(latest.locator(".order-live")).toContainText("Live");
        await expect(status).toHaveAttribute("data-status", "ACCEPTED");
        await expect(latest.getByRole("progressbar")).toHaveAttribute(
          "aria-valuenow",
          "2",
        );
        await expect(latest.locator("ol li")).toHaveCount(2);
        await layout(p);
        await p.screenshot({ path: info.outputPath("live.jpg") });
        await expect(status).toHaveAttribute("data-status", "PREPARING", {
          timeout: 15000,
        });
        await expect(button(p, "Cancel order")).toHaveCount(0);
        await expect(status).toHaveAttribute("data-status", "OUT_FOR_DELIVERY");
        await expect(status).toHaveAttribute("data-status", "DELIVERED");
        await expect(latest.getByRole("progressbar")).toHaveCount(0);
        await press("Delivered");
        await hit(latest.locator("summary"));
        await expect(latest.locator("ol li:visible")).toHaveCount(5);
        await press("Reorder");
        await expect(button(p, "Review order")).toBeEnabled();
        await expect(
          p.getByRole("region", { name: "Order summary" }),
        ).toContainText("Rava Upma");
        if (mobile) await press("Close cart");
        await press("My Orders");
        await expect(orders).toHaveCount(1);
        await press("Reorder");
        await expect(latest.getByRole("alert")).toContainText(
          "already has items",
        );
        await press("View cart");
        await place();
        await expect(orders).toHaveCount(2);
        await press("Active");
        await expect(orders).toHaveCount(1);
        await press("Cancel order");
        await press("Keep order");
        await press("Cancel order");
        await press("Confirm cancellation");
        await expect(p.getByText("No active orders")).toBeVisible();
        await press("Cancelled");
        await expect(status).toHaveAttribute("data-status", "CANCELLED");
        await expect(button(p, "Reorder")).toHaveCount(0);
        await press("All");
        await expect(orders).toHaveCount(2);
        await expect(status).toHaveAttribute("data-status", "CANCELLED");
        await layout(p);
        await p.screenshot({
          path: info.outputPath("history.jpg"),
          fullPage: true,
        });
        expect(errors).toEqual([]);
      });
    });
  }
}
async function upma(p) {
  await button(p, "Menu").click();
  const q = p.getByRole("searchbox");
  await q.fill("Rava Upma");
  await q.press("Enter");
  const row = p
    .locator(".dish")
    .filter({ has: button(p, /^Details for Rava Upma from /i) })
    .first();
  await expect(row).toBeVisible();
  return row;
}
test("retry, stale tabs, budget, restaurant conflict and uncertain writes", async ({
  page: p,
  context,
}) => {
  await signup(p, 500);
  await p.route("**/api/menu?*", (r) => r.abort(), { times: 1 });
  await button(p, "Menu").click();
  await button(p, "Retry").click();
  await expect(p.locator(".dish").first()).toBeVisible();
  await button(p, "Genie").click();
  const a = await upma(p);
  const second = await context.newPage();
  await second.goto("/");
  const b = await upma(second);
  await button(a, /^Add /).click();
  const bar = p.locator(".cart-jump");
  await expect(bar).toContainText("1 item");
  await button(b, /^Add /).click();
  await expect(b.getByRole("alert")).toContainText("cart changed");
  await expect(second.locator(".cart-jump")).toContainText("1 item");
  await second.close();
  await button(a, /^Increase /).click();
  await expect(a.getByRole("alert")).toContainText("budget");
  await expect(bar).toContainText("1 item");
  await button(p, "Clear all").click();
  const other = p
    .locator(".dish")
    .filter({ hasText: "Different restaurant" })
    .first();
  await button(other, /^Add /).click();
  await expect(other.getByRole("alert")).toContainText("another restaurant");
  await expect(bar).toContainText("1 item");
  await p.route(
    "**/api/cart",
    async (r) => {
      await r.fetch();
      await r.abort();
    },
    { times: 1 },
  );
  await button(p, "Genie").click();
  const row = await upma(p);
  await button(row, /^Remove /).click();
  await expect(row.getByRole("alert")).toContainText("Connection interrupted");
  await expect(bar).toHaveCount(0);
  await expect(button(row, /^Add /)).toBeEnabled();
});
test("expiry, editing invalidates the quote, two explicit approvals", async ({
  page: p,
}) => {
  await signup(p, 4000);
  const row = await upma(p);
  await button(row, /^Add /).click();
  const bar = p.locator(".cart-jump");
  await expect(bar).toContainText("1 item");
  await bar.click();
  await button(p, "Review order").click();
  await expect(button(p, /^Place order/)).toBeVisible();
  await p.clock.setFixedTime(Date.now() + 310000);
  await expect(button(p, /Refresh preview/)).toBeVisible();
  await expect(button(p, /^Place order/)).toHaveCount(0);
  await p.clock.setFixedTime(Date.now());
  await button(p, /Refresh preview/).click();
  await expect(button(p, /^Place order/)).toBeVisible();
  await button(p, "Increase Rava Upma").click();
  // Genie immediately calculates a fresh preview after an inline edit.
  await expect(button(p, /^Place order/)).toContainText("544");
  await expect(p.locator(".chat-delivery")).toHaveCount(0);
  const again = await upma(p);
  for (let n = 3; n <= 8; n++) {
    await button(again, /^Increase /).click();
    await expect(bar).toContainText(n + " items");
  }
  await bar.click();
  await button(p, "Review order").click();
  await button(p, /First approval/).click();
  await expect(button(p, /Confirm again/)).toBeVisible();
  await expect(p.locator(".chat-delivery")).toHaveCount(0);
  await button(p, /Confirm again/).click();
  await button(p, "Cancel order").click();
  await expect(p.locator(".chat-delivery")).toContainText(/cancelled/i);
});

for (const width of [380, 1366]) {
  test(
    "Chat preview and menu edit survive reload at " + width,
    async ({ page: p }) => {
      await p.setViewportSize({ width, height: 760 });
      await signup(p);
      const row = await upma(p);
      await button(row, /^Add /).click();
      await expect(p.locator(".cart-jump")).toContainText("1 item");
      await button(p, "Genie").click();
      const message = p.getByLabel("Message Genie");
      await message.fill("Preview order");
      await message.press("Enter");
      const open = async () => {
        if (width === 380) await p.locator(".cart-jump").click();
      };
      if (width === 380)
        await expect(p.locator(".cart-jump")).toContainText("Review order");
      await open();
      await expect(button(p, /^Place order/)).toBeVisible();
      if (width === 380) await p.keyboard.press("Escape");
      await button(p, "Menu").click();
      await button(row, /^Increase /).click();
      await expect(p.locator(".cart-jump")).toContainText("2 items");
      await p.reload();
      await open();
      await expect(button(p, "Review order")).toBeEnabled();
      await expect(button(p, /^Place order/)).toHaveCount(0);
      await expect(p.locator(".basket .counter")).toContainText("2");
      await expect(p.locator(".chat-delivery")).toHaveCount(0);
      await button(p, "Decrease Rava Upma").click();
      await expect(button(p, "Remove Rava Upma")).toBeEnabled();
      await button(p, "Remove Rava Upma").click();
      await expect(p.locator(".cart-jump")).toHaveCount(0);
      await expect(p.locator(".basket .counter")).toHaveCount(0);
      await expect(p.getByRole("dialog")).toHaveCount(0);
      await button(p, "Sign out").click();
    },
  );
}

test.describe("recovery", () => {
  test("Genie detects edits in a second tab before removing a line", async ({
    page: p,
    context,
  }) => {
    await signup(p);
    const row = await upma(p);
    await button(row, /^Add /).click();
    await expect(p.locator(".cart-jump")).toContainText("1 item");
    await button(p, "Genie").click();
    const remove = button(p, "Remove Rava Upma");
    await expect(remove).toBeVisible();
    const second = await context.newPage();
    await second.goto("/");
    const b = await upma(second);
    await button(b, /^Increase /).click();
    await expect(second.locator(".cart-jump")).toContainText("2 items");
    await second.close();
    await remove.click();
    await expect(p.locator(".basket .counter")).toContainText("2", {
      timeout: 4000,
    });
    await expect(p.locator(".genie")).toContainText(/cart (has )?changed/i);
  });
  test("rejected messages keep the draft", async ({ page: p }) => {
    await signup(p);
    await p.route("**/api/chat", (r) =>
      r.request().method() === "POST"
        ? r.fulfill({
            status: 429,
            json: { detail: "Please wait before trying again" },
          })
        : r.continue(),
    );
    const input = p.getByLabel("Message Genie");
    await input.fill("Show veg options");
    await input.press("Enter");
    await expect(p.locator(".genie").getByRole("alert")).toContainText(
      "Please wait",
    );
    await expect(input).toHaveValue("Show veg options", { timeout: 2000 });
  });
  test("busy chat recovers from a failed poll", async ({ page: p }) => {
    let polls = 0;
    await p.route("**/api/chat", async (r) => {
      polls++;
      if (polls === 1) {
        const response = await r.fetch();
        return r.fulfill({
          response,
          json: { ...(await response.json()), busy: true },
        });
      }
      if (polls === 2) return r.abort();
      return r.continue();
    });
    await signup(p);
    await p.getByLabel("Message Genie").fill("Preview order");
    await expect(button(p, "Send message")).toBeEnabled({ timeout: 5500 });
    await expect(p.locator(".genie").getByRole("alert")).toHaveCount(0);
  });
});

test("tablet resize, keyboard controls and sign-in restore the cart", async ({
  page: p,
}) => {
  await p.setViewportSize({ width: 821, height: 640 });
  const account = await signup(p);
  await layout(p);
  const row = await upma(p);
  await layout(p);
  await button(row, /^Add /).press("Space");
  const bar = p.locator(".cart-jump");
  await expect(bar).toContainText("1 item");
  await bar.press("Enter");
  await expect(button(p, "Review order")).toBeVisible();
  await p.setViewportSize({ width: 820, height: 640 });
  await bar.press("Enter");
  await expect(p.getByRole("dialog")).toBeVisible();
  await p.setViewportSize({ width: 1024, height: 768 });
  await expect(p.getByRole("dialog")).toHaveCount(0);
  await expect(button(p, "Review order")).toBeVisible();
  await layout(p);
  await p.getByLabel("Message Genie").fill("Private draft");
  await button(p, "Sign out").click();
  await p.locator("[name=email]").fill(account.email);
  await p.locator("[name=password]").fill(account.password);
  await button(p, "Sign in").click();
  await expect(p.getByLabel("Message Genie")).toHaveValue("");
  await expect(p.locator(".basket .counter")).toContainText("1");
  await button(p, "Sign out").click();
});
