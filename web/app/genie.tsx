import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Check,
  Clock3,
  Flame,
  Leaf,
  MapPin,
  Minus,
  Plus,
  ShoppingBag,
  Soup,
  Trash2,
} from "lucide-react";
import "./genie.css";

type Limits = {
  under_inr?: number;
  budget?: number;
  max_eta_min?: number;
  allergens?: string[];
  diet?: string;
};
type Item = {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price_inr: number;
  subtotal_inr: number;
};
type Cart = {
  items: Item[];
  total_inr: number;
  eta_min: number;
  blocking_issues: string[];
  constraints: Limits;
};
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
};
type Snapshot = {
  turns: Turn[];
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
};
const money = (n: number) =>
  "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 2 });

export default function Genie({ city, diet, budget, allergens, menu }: Props) {
  const [data, set] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");
  const [draft, write] = useState("");
  const [pending, wait] = useState<Turn | null>(null);
  const [now, tick] = useState(Date.now);
  const feed = useRef<HTMLDivElement>(null);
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
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void load();
    const t = setInterval(() => tick(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (data?.busy) {
      const t = setTimeout(load, 1200);
      return () => clearTimeout(t);
    }
  }, [data]);
  useEffect(() => {
    if (feed.current) feed.current.scrollTop = feed.current.scrollHeight;
  }, [pending, data?.turns]);
  async function send(input: string) {
    const text = input.trim();
    if (!data || data.busy || !text || sending.current) return;
    sending.current = true;
    const turn: Turn = { text, answer: "", trace: [] };
    wait({ ...turn });
    write("");
    setError("");
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Twiggy": "web" },
        body: JSON.stringify({
          message_id: crypto.randomUUID(),
          text,
          approval: data.preview?.approval,
        }),
      });
      if (!res.ok || !res.body) {
        const detail = (await res.json()).detail;
        throw new Error(
          typeof detail === "string" ? detail : "Couldn’t send this message.",
        );
      }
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
      setError((e as Error).message);
      await load();
    } finally {
      wait(null);
      sending.current = false;
    }
  }
  if (!data)
    return (
      <p className="mt-8" role="status">
        {error || "Checking your cart…"}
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
  const limits = { ...cart.constraints, ...data.limits };
  const cap = Math.min(budget, limits.budget ?? budget);
  const avoid = Array.from(
    new Set([...allergens, ...(limits.allergens || [])]),
  );
  const lines = pending ? [...data.turns, pending] : data.turns;
  return (
    <section className="genie">
      <div className="context">
        <span>
          <MapPin size={16} />
          {city}
        </span>
        <span>
          <Leaf size={16} />
          {limits.diet || diet}
        </span>
        <span>
          {limits.under_inr != null && limits.under_inr <= cap
            ? "Under " + money(limits.under_inr)
            : "Up to " + money(cap)}
        </span>
        {limits.max_eta_min != null && (
          <span>Within {limits.max_eta_min} min</span>
        )}
        {avoid.length > 0 && <span>No {avoid.join(", ")}</span>}
      </div>
      <div className="desk">
        <div className="chatbox">
          <div className="feed" ref={feed} aria-live="polite" aria-busy={!!pending}>
            {!lines.length && (
              <div className="greeting">
                <div className="eyebrow">
                  <Soup size={20} /> Ask Genie
                </div>
                <h1>
                  What sounds <em>good?</em>
                </h1>
                <p>
                  Tell me a dish, a budget or how soon you need it. I’ll check
                  the menu and ask before ordering.
                </p>
                <div className="prompts">
                  <button
                    onClick={() =>
                      send(
                        "Order something spicy under ₹300 in 30 minutes, no peanuts",
                      )
                    }
                  >
                    <Flame size={17} />
                    Spicy under ₹300 in 30 min
                  </button>
                  <button onClick={() => send("Show me vegetarian options")}>
                    <Leaf size={17} />
                    Show vegetarian options
                  </button>
                  <button onClick={menu}>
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
                        {t.label}{t.total_inr != null && " · " + money(t.total_inr)}
                        {" "}<code>{t.name}</code>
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
            {!busy &&
              data.options.map((d) => (
                <button
                  className="suggestion"
                  key={d.dish_id}
                  onClick={() => send("Add " + d.dish_id)}
                >
                  <span>
                    <b>
                      {d.quantity} × {d.name}
                    </b>
                    <small>
                      {d.restaurant} · {d.eta_min} min · Spice {d.spice}/5
                    </small>
                  </span>
                  <strong>
                    {money(d.price_inr * d.quantity)} <Plus size={16} />
                  </strong>
                </button>
              ))}
          </div>
          {data.order && (
            <div className="chat-delivery" role="status">
              <Clock3 size={16} aria-hidden="true" />
              <span>
                {terminal ? "Last order" : "Delivery"} · {data.order.status.toLowerCase().replaceAll("_", " ")}
                {!terminal && data.order.minutes_left != null &&
                  " · " + data.order.minutes_left + " min left"}
              </span>
              {!terminal && <small>{connection}</small>}
            </div>
          )}
          <form
            className="compose"
            onSubmit={(e) => {
              e.preventDefault();
              void send(draft);
            }}
          >
            <input
              aria-label="Message Genie"
              value={draft}
              maxLength={600}
              placeholder="Ask for food or edit your cart…"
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
          {error && <p role="alert">{error}</p>}
          <small>
            {data.model} · Simulated orders only
            {data.eval_menu_time_ist &&
              " · Test menu at " + data.eval_menu_time_ist + " IST"}
          </small>
        </div>
        <aside>
          <div className="basket">
            <div className="flex justify-between items-center">
              <h2>{quote ? "Review order" : "Your cart"}</h2>
              <ShoppingBag size={22} />
            </div>
            {!cart.items.length && (
              <p className="emptycart">
                Your cart is empty. Ask Genie for a dish to get started.
              </p>
            )}
            {cart.items.map((i) => (
              <div className="cartline" key={i.dish_id}>
                <div className="flex justify-between gap-3">
                  <b>{i.name}</b>
                  <b>{money(i.subtotal_inr)}</b>
                </div>
                <div className="flex justify-between items-center mt-2">
                  <div className="counter">
                    <button
                      disabled={busy}
                      aria-label={"Decrease " + i.name}
                      onClick={() =>
                        send("Set " + i.dish_id + " to " + (i.quantity - 1))
                      }
                    >
                      {i.quantity === 1 ? (
                        <Trash2 size={14} />
                      ) : (
                        <Minus size={14} />
                      )}
                    </button>
                    {i.quantity}
                    <button
                      disabled={busy}
                      aria-label={"Increase " + i.name}
                      onClick={() =>
                        send("Set " + i.dish_id + " to " + (i.quantity + 1))
                      }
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
                <div className="flex gap-2 items-center">
                  <Clock3 size={16} />
                  {cart.eta_min} min estimated delivery
                </div>
                {cart.blocking_issues.length > 0 && (
                  <p role="alert">
                    {cart.blocking_issues
                      .join(", ")
                      .replaceAll("_", " ")
                      .toLowerCase()}
                  </p>
                )}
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
                  onClick={() => send("Track order")}
                >
                  Track order
                </button>
                {["PLACED", "ACCEPTED"].includes(data.order.status) && (
                  <button
                    className="link"
                    disabled={busy}
                    onClick={() => send("Cancel order")}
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
    </section>
  );
}
