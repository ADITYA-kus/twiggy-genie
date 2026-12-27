import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  Star,
  Check,
  Clock3,
  Flame,
  Leaf,
  MapPin,
  Minus,
  Plus,
  ShoppingBag,
  Soup,
  X,
  Trash2,
} from "lucide-react";
import "./genie.css";
import { DeliverySteps, Loading } from "./feedback";
import { openSheet, useSheet } from "./useSheet";
import { DishArt, DishSymbols } from "./dishArt";

import {
  allergyLabel,
  CartBar,
  context,
  dietName,
  issue,
  money,
  Notice,
  type Cart,
  type Limits,
} from "./cart";
type Preview = Cart & {
  approval: string;
  stage: number;
  delivery_address: string;
  expires_at: string;
  requires_reconfirmation: boolean;
};
type Turn = {
  text: string;
  answer: string;
  trace: { name: string; label: string; total_inr?: number }[];
};
type Option = {
  dish_id: string;
  name: string;
  price_inr: number;
  eta_min: number;
  restaurant: string;
  quantity: number;
  spice: number;
  veg_class: string;
  allergens: string[] | null;
  rating?: number;
  cuisine?: string;
};
function Recommendations({
  options,
  available,
  add,
}: {
  options: Option[];
  available: number;
  add: (item: Option, quantity: number) => void;
}) {
  const [index, select] = useState(0);
  const [quantities, setQuantities] = useState<Record<string, number>>({});
  const d = options[index] ?? options[0];
  const qty = quantities[d.dish_id] ?? d.quantity;
  const unit = Math.round(d.price_inr * 100);
  const total = unit * qty;
  const atLimit = total + unit > available;
  function change(delta: number) {
    setQuantities((prev) => ({ ...prev, [d.dish_id]: qty + delta }));
  }
  return (
    <section aria-label="Genie recommendations" className="recommendations">
      <DishSymbols />
      <div className="pick-heading">
        <b>Genie picks</b>
        {options.length > 1 && (
          <div>
            <button
              aria-label="Previous recommendation"
              onClick={() =>
                select((index + options.length - 1) % options.length)
              }
            >
              <ChevronLeft size={19} />
            </button>
            <span>
              {index + 1} of {options.length}
            </span>
            <button
              aria-label="Next recommendation"
              onClick={() => select((index + 1) % options.length)}
            >
              <ChevronRight size={19} />
            </button>
          </div>
        )}
      </div>
      <div className="pick-info" aria-live="polite" aria-atomic="true">
        <DishArt name={d.name} />
        <div>
          <h3>{d.name}</h3>
          <div className="pick-restaurant">
            {d.restaurant}
            {d.rating != null && (
              <span aria-label={"Restaurant rating " + d.rating + " out of 5"}>
                <Star size={13} fill="currentColor" />
                {d.rating}
              </span>
            )}
          </div>
          <span>
            {[d.cuisine, d.eta_min + " min"].filter(Boolean).join(" · ")}
          </span>
        </div>
      </div>
      <div className="pick-details">
        {dietName(d.veg_class)} · Spice {d.spice}/5 · {money(d.price_inr)} each
        <div>{allergyLabel(d.allergens)}</div>
      </div>
      <div className="pick-actions">
        <div className="counter">
          <button
            disabled={qty <= 1}
            aria-label={"Decrease portions of " + d.name}
            onClick={() => change(-1)}
          >
            <Minus size={16} />
          </button>
          <b aria-live="polite">{qty}</b>
          <button
            disabled={atLimit || qty >= 1000}
            aria-label={"Increase portions of " + d.name}
            onClick={() => change(1)}
          >
            <Plus size={16} />
          </button>
        </div>
        <button
          className="primary"
          disabled={total > available}
          onClick={() => add(d, qty)}
          aria-label={
            "Add " + qty + " × " + d.name + " for " + money(total / 100)
          }
        >
          Add · {money(total / 100)}
        </button>
      </div>
      {atLimit && (
        <small>
          {total > available
            ? "This exceeds your budget."
            : "Another portion would exceed your budget."}
        </small>
      )}
    </section>
  );
}
type Snapshot = {
  turns: Turn[];
  cart_allergens: Record<string, string[] | null>;
  cart: Cart;
  preview: Preview | null;
  busy: boolean;
  options: Option[];
  model: string;
  has_deliveries: boolean;
  eval_menu_time_ist?: string;
  limits: Limits;
  order: {
    order_id: string;
    status: string;
    total_inr: number;
    minutes_left?: number;
    timeline?: { status: string; at: string }[];
  } | null;
};
type Props = {
  city: string;
  diet: string;
  budget: number;
  allergens: string[];
  menu: () => void;
  history: () => void;
  openCart: boolean;
  draft: string;
  write: React.Dispatch<React.SetStateAction<string>>;
  onBusy: (busy: boolean) => void;
};
export default function Genie({
  city,
  diet,
  budget,
  allergens,
  menu,
  history,
  openCart,
  draft,
  write,
  onBusy,
}: Props) {
  const [data, set] = useState<Snapshot | null>(null);
  const [sendError, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const error = loadError || sendError;
  const [compact, resize] = useState(false);
  const sheet = useSheet();
  const panel = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const delivery = useRef<HTMLDivElement>(null);
  const jump = useRef<HTMLButtonElement>(null);
  const opened = useRef(false);
  const [notice, showNotice] = useState("");
  const hasItems = !!data?.cart.items.length;
  useEffect(() => {
    const media = window.matchMedia("(max-width: 820px)");
    const sync = () => resize(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);
  function openReview() {
    if (sheet.current) openSheet(sheet.current);
    else {
      panel.current?.focus();
      panel.current?.scrollIntoView({ block: "nearest" });
    }
  }
  useEffect(() => {
    if (
      openCart &&
      hasItems &&
      !opened.current &&
      compact === window.matchMedia("(max-width: 820px)").matches
    ) {
      opened.current = true;
      openReview();
    }
  }, [hasItems, compact, openCart]);
  const [pending, wait] = useState<Turn | null>(null);
  useEffect(() => {
    if (!pending && !hasItems && sheet.current?.open) sheet.current.close();
  }, [hasItems, pending]);
  const [now, tick] = useState(Date.now);
  const feed = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLInputElement>(null);
  const sending = useRef(false);
  const [connection, showConnection] = useState("");
  const orderId = data?.order?.order_id;
  const terminal = ["DELIVERED", "CANCELLED"].includes(
    data?.order?.status ?? "",
  );
  useEffect(() => {
    if (!orderId || terminal) {
      showConnection("");
      return;
    }
    const source = new EventSource(
      "/api/orders/" + encodeURIComponent(orderId) + "/events",
    );
    showConnection("Connecting…");
    source.addEventListener("order", (event) => {
      const receipt = JSON.parse(event.data);
      if (receipt.order_id !== orderId) return;
      set((old) =>
        old?.order?.order_id === orderId
          ? {
              ...old,
              order: receipt,
              has_deliveries:
                old.has_deliveries || receipt.status === "DELIVERED",
            }
          : old,
      );
      showConnection("Live");
      if (["DELIVERED", "CANCELLED"].includes(receipt.status)) source.close();
    });
    source.addEventListener("expired", () => {
      source.close();
      showConnection("Session ended. Sign in again.");
    });
    source.onerror = () =>
      showConnection(
        source.readyState === EventSource.CLOSED
          ? "Tracking paused. Refresh to reconnect."
          : "Reconnecting…",
      );
    return () => source.close();
  }, [orderId, terminal]);
  async function load() {
    try {
      const response = await fetch("/api/chat", { cache: "no-store" });
      if (!response.ok)
        throw new Error(
          "Couldn’t refresh your chat. Reload to check your session.",
        );
      set(await response.json());
      setLoadError("");
      return true;
    } catch (e) {
      setLoadError(
        e instanceof TypeError
          ? "Couldn’t reach Genie. Check your connection."
          : (e as Error).message,
      );
      return false;
    }
  }
  useEffect(() => {
    void load();
    const t = setInterval(() => tick(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (!data?.busy) return;
    let stopped = false;
    let delay = 1200;
    async function refresh() {
      // Successful loads replace data and reschedule this effect if still busy.
      if (!(await load()) && !stopped) {
        delay = Math.min(delay * 2, 15000);
        timer = setTimeout(refresh, delay);
      }
    }
    let timer = setTimeout(refresh, delay);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [data]);
  useEffect(() => {
    if ((pending || data?.turns.length) && following.current && feed.current)
      feed.current.scrollTop = feed.current.scrollHeight;
  }, [pending, data?.turns]);
  async function send(
    input: string,
    source: "composer" | "cart" | "receipt" = "cart",
    display = input,
    optionQuantity?: number,
  ) {
    const text = input.trim();
    if (!data || data.busy || !text || sending.current) return;
    sending.current = true;
    following.current = true;
    onBusy(true);
    showNotice("");
    const turn: Turn = { text: display.trim(), answer: "", trace: [] };
    wait({ ...turn });

    setError("");
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Twiggy": "web" },
        body: JSON.stringify({
          message_id: crypto.randomUUID(),
          text,
          option_quantity: optionQuantity,
          approval: data.preview?.approval,
          expected_cart_version:
            source === "receipt" ? undefined : data.cart.cart_version,
          expected_order_id:
            source === "cart" ? undefined : data.order?.order_id,
        }),
      });
      if (!res.ok || !res.body) {
        const detail = (await res.json()).detail;
        throw new Error(
          typeof detail === "string" ? detail : "Couldn’t send this message.",
        );
      }
      // Only clear a draft accepted by the server. Preserve newer typing.
      if (source === "composer")
        write((current) => (current === input ? "" : current));
      let buffer = "",
        done = false;
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buffer += chunk.value;
        const events = buffer.split("\n\n");
        buffer = events.pop()!;
        for (const frame of events) {
          const [kind, raw] = frame.split("\n");
          const value = JSON.parse(raw.slice(6));
          switch (kind.slice(7)) {
            case "tool":
              turn.trace = [...turn.trace, value];
              wait({ ...turn });
              break;
            case "cart":
              set((old) => old && { ...old, cart: value, preview: null });
              break;
            case "delta":
              turn.answer += value;
              wait({ ...turn });
              break;
            case "text":
              // The saved answer replaces the draft, including after a provider fallback.
              turn.answer = value;
              wait({ ...turn });
              break;
            case "done":
              done = true;
              wait(null);
              set(
                (old) =>
                  old && {
                    ...old,
                    ...value,
                    order:
                      value.outcome === "placed" || value.outcome === "status"
                        ? value.order
                        : old.order,
                    turns: [...old.turns.slice(-39), turn],
                  },
              );
              if (
                [
                  "error",
                  "blocked",
                  "refused",
                  "declined",
                  "second",
                  "clarify",
                ].includes(value.outcome)
              )
                showNotice(turn.answer);
              if (value.outcome === "error") await load();
              break;
            case "error":
              throw new Error(value);
          }
        }
      }
      if (!done)
        throw new Error(
          "Connection interrupted. Check the latest cart before retrying.",
        );
    } catch (e) {
      setError(
        e instanceof TypeError || e instanceof SyntaxError
          ? "Connection interrupted. Check your cart and messages before retrying."
          : (e as Error).message,
      );
      await load();
    } finally {
      wait(null);
      sending.current = false;
      onBusy(false);
    }
  }
  if (!data && !error) return <Loading label="Checking your cart…" />;
  if (!data)
    return (
      <p className="mt-8" role="status">
        {error || "Checking your cart…"}
        {error && (
          <button
            className="link"
            onClick={() => {
              setLoadError("");
              void load();
            }}
          >
            Retry
          </button>
        )}
      </p>
    );
  const busy = !!pending || data.busy;
  const quote = busy ? null : data.preview;
  const cart = quote || data.cart;
  const seconds = quote
    ? Math.min(
        300,
        Math.max(0, Math.ceil((Date.parse(quote.expires_at) - now) / 1000)),
      )
    : 0;
  const caps = context(
    { city, diet, budget, allergens },
    data.limits,
    cart.constraints,
  );
  const lines = pending ? [...data.turns, pending] : data.turns;
  function suggest(text: string) {
    write(text);
    composer.current?.focus();
  }
  const spicy = "Spicy food " + caps.price.toLowerCase();
  function setQuantity(item: Cart["items"][number], quantity: number) {
    return send(
      "Set " + item.dish_id + " to " + quantity,
      "cart",
      quantity
        ? "Change " + item.name + " quantity to " + quantity
        : "Remove " + item.name,
    );
  }
  const basket = (
    <div
      ref={panel}
      tabIndex={-1}
      className="basket"
      aria-label="Order summary"
      role="region"
    >
      <div className="flex justify-between items-center">
        <h2 id="cart-title" aria-live="polite">
          {quote ? "Review order" : "Your cart"}
        </h2>
        {compact ? (
          <button
            aria-label="Close cart"
            className="close-sheet"
            onClick={() => sheet.current?.close()}
          >
            <X size={21} />
          </button>
        ) : (
          <ShoppingBag size={22} />
        )}
      </div>
      {!cart.items.length && (
        <div className="emptycart">
          <p>Your cart is empty. Add a dish here or from the menu.</p>
          <button className="link" disabled={busy} onClick={menu}>
            Explore dishes →
          </button>
        </div>
      )}
      {cart.items.map((i) => (
        <div className="cartline" key={i.dish_id}>
          <div className="flex justify-between gap-3">
            <b>{i.name}</b>
            <b>{money(i.subtotal_inr)}</b>
          </div>
          <small className="ingredients">
            {allergyLabel(data.cart_allergens?.[i.dish_id])}
          </small>
          <div className="flex justify-between items-center mt-2">
            <div className="counter">
              <button
                disabled={busy}
                aria-label={
                  (i.quantity === 1 ? "Remove " : "Decrease ") + i.name
                }
                onClick={() => setQuantity(i, i.quantity - 1)}
              >
                {i.quantity === 1 ? <Trash2 size={14} /> : <Minus size={14} />}
              </button>
              {i.quantity}
              <button
                disabled={busy}
                aria-label={"Increase " + i.name}
                onClick={() => setQuantity(i, i.quantity + 1)}
              >
                <Plus size={14} />
              </button>
            </div>
            <span>{money(i.unit_price_inr)} each</span>
          </div>
        </div>
      ))}
      <div className="total">
        <b>Total</b>
        <b>{money(cart.total_inr)}</b>
      </div>
      {cart.items.length > 0 && (
        <>
          <Notice />
          <div className="flex gap-2 items-center">
            <Clock3 size={16} />
            {cart.eta_min} min estimated delivery
          </div>
          {cart.blocking_issues.length > 0 && (
            <p role="alert">{cart.blocking_issues.map(issue).join(" ")}</p>
          )}
          {notice && (
            <p role="status" className="notice-line">
              {notice}
            </p>
          )}
          {compact && error && <p role="alert">{error}</p>}
          {quote && seconds > 0 ? (
            <div className="approval">
              <div className="flex gap-2">
                <MapPin size={16} />
                {quote.delivery_address}
              </div>
              <small>
                {quote.requires_reconfirmation
                  ? "Approval " + quote.stage + " of 2 · "
                  : ""}
                Expires in {Math.floor(seconds / 60)}:
                {String(seconds % 60).padStart(2, "0")}
              </small>
              <button className="primary" onClick={() => send("Yes")}>
                <Check size={17} />
                {quote.stage === 2
                  ? "Confirm again"
                  : quote.requires_reconfirmation
                    ? "First approval"
                    : "Place order"}{" "}
                · {money(cart.total_inr)}
              </button>
              <button className="link" onClick={() => send("No")}>
                Decline and keep cart
              </button>
            </div>
          ) : (
            <button
              className="primary mt-4 w-full"
              disabled={busy || !!cart.blocking_issues.length}
              onClick={() => send("Preview order")}
            >
              {quote ? "Expired · Refresh preview" : "Review order"}
            </button>
          )}
        </>
      )}
    </div>
  );
  return (
    <section className="genie">
      <div className="context">
        <span>
          <MapPin size={16} />
          {city}
        </span>
        <span>
          <Leaf size={16} />
          {caps.diet}
        </span>
        <span>{caps.price}</span>
        {caps.eta && <span>{caps.eta}</span>}
        {caps.avoid && <span>{caps.avoid}</span>}
      </div>
      <div className="desk">
        <div className="chatbox">
          <div
            className="feed"
            role="region"
            aria-label="Conversation"
            ref={feed}
            tabIndex={0}
            onScroll={(e) => {
              const el = e.currentTarget;
              following.current =
                el.scrollHeight - el.scrollTop - el.clientHeight < 48;
            }}
            aria-live="polite"
            aria-busy={!!pending}
          >
            {!lines.length && (
              <div className="greeting">
                <div className="eyebrow">
                  <Soup size={20} /> Ask Genie
                </div>
                <h1>
                  What sounds <em>good?</em>
                </h1>
                <p>
                  Ask for a dish or try a suggestion. You can edit it before
                  sending.
                </p>
                <div className="prompts">
                  <button
                    disabled={busy || !!draft.trim()}
                    onClick={() => suggest("Show me " + spicy.toLowerCase())}
                  >
                    <Flame size={17} />
                    {spicy}
                  </button>
                  <button
                    disabled={busy || !!draft.trim()}
                    onClick={() => suggest("Show menu")}
                  >
                    <Leaf size={17} />
                    Suggest dishes
                  </button>
                  <button disabled={busy} onClick={menu}>
                    <Soup size={17} />
                    Browse menus
                  </button>
                </div>
              </div>
            )}
            {lines.map((turn, i) => (
              <div key={i} className="exchange">
                <div className="question">{turn.text}</div>
                <div className="eyebrow">
                  <Soup size={16} />
                  Genie
                </div>
                {turn.trace.length > 0 && (
                  <details>
                    <summary>
                      {turn.trace.length} tool{" "}
                      {turn.trace.length === 1 ? "call" : "calls"} ·{" "}
                      {turn.trace.at(-1)?.label}
                    </summary>
                    {turn.trace.map((t, j) => (
                      <div key={j}>
                        {t.label}
                        {t.total_inr != null && " · " + money(t.total_inr)}{" "}
                        <code>{t.name}</code>
                      </div>
                    ))}
                  </details>
                )}
                <div>
                  {turn.answer ||
                    (busy ? "Checking…" : "Turn interrupted. Check your cart.")}
                  {turn === pending && turn.answer && (
                    <span className="stream-caret" aria-hidden="true" />
                  )}
                </div>
              </div>
            ))}
            {!busy && data.options.length > 0 && (
              <Recommendations
                options={data.options}
                available={
                  caps.ceilingPaise - Math.round(data.cart.total_inr * 100)
                }
                add={(d, quantity) =>
                  send("Add " + d.dish_id, "cart", "Add " + d.name, quantity)
                }
              />
            )}
          </div>
          {data.order && (
            <div
              className="chat-delivery"
              role="status"
              ref={delivery}
              tabIndex={-1}
            >
              <Clock3 size={16} aria-hidden="true" />
              <span>
                {terminal ? "Last order" : "Delivery"} ·{" "}
                {data.order.status.toLowerCase().replaceAll("_", " ")}
                {!terminal &&
                  data.order.minutes_left != null &&
                  " · " + data.order.minutes_left + " min left"}
              </span>
              {!terminal && <small>{connection}</small>}
            </div>
          )}
          <form
            className="compose"
            onSubmit={(e) => {
              e.preventDefault();
              void send(draft, "composer");
            }}
          >
            <input
              aria-label="Message Genie"
              ref={composer}
              value={draft}
              maxLength={600}
              placeholder="Ask Genie…"
              onChange={(e) => write(e.target.value)}
            />
            <button
              aria-label="Send message"
              className="primary"
              disabled={busy || !draft.trim()}
            >
              <ArrowUp size={21} />
            </button>
          </form>
          {error && (
            <p role="alert">
              {error}{" "}
              {loadError && !data.busy && (
                <button className="link" onClick={() => void load()}>
                  Retry
                </button>
              )}
            </p>
          )}
          <small>
            {data.model} · Simulated orders only
            {data.eval_menu_time_ist &&
              " · Test menu at " + data.eval_menu_time_ist + " IST"}
          </small>
        </div>
        <aside>
          {compact ? (
            <dialog
              ref={sheet}
              aria-labelledby="cart-title"
              className="sheet review-sheet"
              onClose={() =>
                (jump.current ?? delivery.current ?? feed.current)?.focus()
              }
            >
              {basket}
            </dialog>
          ) : (
            basket
          )}
          {data.order && (
            <div className="basket receipt">
              <b>Last order · {money(data.order.total_inr)}</b>
              <div aria-live="polite">
                {data.order.status.replaceAll("_", " ")}
                {!terminal &&
                  data.order.minutes_left != null &&
                  " · " + data.order.minutes_left + " min left"}
                {connection && <small>{connection}</small>}
              </div>
              {!terminal && <DeliverySteps status={data.order.status} />}
              <ol className="journey">
                {data.order.timeline?.map((step) => (
                  <li key={step.status}>
                    <Check size={14} />
                    {step.status.toLowerCase().replaceAll("_", " ")}
                    <time dateTime={step.at}>
                      {new Date(step.at).toLocaleTimeString("en-IN", {
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </time>
                  </li>
                ))}
              </ol>
              <div className="flex gap-4">
                <button
                  className="link"
                  disabled={busy}
                  onClick={
                    terminal ? history : () => send("Track order", "receipt")
                  }
                >
                  {terminal ? "View order history" : "Track order"}
                </button>
                {["PLACED", "ACCEPTED"].includes(data.order.status) && (
                  <button
                    className="link"
                    disabled={busy}
                    onClick={() => send("Cancel order", "receipt")}
                  >
                    Cancel order
                  </button>
                )}
              </div>
            </div>
          )}
          {!cart.items.length && data.has_deliveries && (
            <div className="basket receipt">
              <b>Want a favourite again?</b>
              <div>
                Check a past delivery against today’s menu and your current
                limits.
              </div>
              <button
                className="primary"
                disabled={busy}
                onClick={() => send("Review my usual")}
              >
                Review my usual
              </button>
            </div>
          )}
        </aside>
      </div>
      {compact && hasItems && (
        <CartBar
          cart={cart}
          action={openReview}
          buttonRef={jump}
          label={
            busy
              ? "Updating…"
              : quote && seconds > 0
                ? "Review order"
                : "View cart"
          }
        />
      )}
    </section>
  );
}
