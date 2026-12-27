import { useEffect, useRef, useState } from "react";
import { Check, Clock3, RefreshCw, ShoppingBag } from "lucide-react";
import { issue, money, type Cart } from "./cart";
import "./orders.css";
import { DeliverySteps, Loading } from "./feedback";

const filters = ["All", "Active", "Delivered", "Cancelled"] as const;
const labels = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};
type Status = keyof typeof labels;
type Receipt = {
  order_id: string;
  restaurant: string;
  placed_at: string;
  status: Status;
  minutes_left: number;
  total_inr: number;
  items: Cart["items"];
  timeline: { status: Status; at: string }[];
};
type Page = { orders: Receipt[]; has_more: boolean };
const active = (o: Receipt) => !["DELIVERED", "CANCELLED"].includes(o.status);
const clock = new Intl.DateTimeFormat("en-IN", {
  hour: "numeric",
  minute: "2-digit",
});
const date = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  year: "numeric",
});
const size = 12;
const headers = { "X-Twiggy": "web", "Content-Type": "application/json" };

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch("/api/" + path, { cache: "no-store", ...init });
  if (response.status === 401)
    throw new Error("Session ended. Reload to sign in.");
  const data = await response.json();
  if (!response.ok) {
    if (data.code === "CANNOT_CANCEL")
      throw new Error(
        "Preparation has started. This order can no longer be cancelled.",
      );
    if (data.code === "INVALID_REORDER")
      throw new Error("Review your current cart before reordering.");
    throw new Error(
      data.code
        ? issue(data.code)
        : "Couldn’t load order information. Try again.",
    );
  }
  return data;
}

export default function Orders({
  review,
  menu,
  onBusy,
}: {
  review: () => void;
  menu: () => void;
  onBusy: (value: boolean) => void;
}) {
  const [filter, filterBy] = useState<(typeof filters)[number]>("All");
  const [offset, move] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [error, fail] = useState("");
  const [refresh, reload] = useState(0);
  const [tracking, track] = useState("");
  const [connection, connect] = useState("");
  const [confirm, ask] = useState("");
  const [busy, work] = useState("");
  const lock = useRef(false);
  const [feedback, notify] = useState({ id: "", message: "", cart: false });
  const [notice, announce] = useState("");
  const orders = page?.orders ?? [];
  const live = orders.filter(active);
  const watched = (live.find((o) => o.order_id === tracking) ?? live[0])
    ?.order_id;
  const multiple = live.length > 1;

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const next = await request<Page>(
          "orders?status=" +
            filter.toLowerCase() +
            "&offset=" +
            offset +
            "&limit=" +
            size,
          { signal },
        );
        if (signal.aborted) return;
        if (offset && !next.orders.length) {
          move(Math.max(0, offset - size));
          return;
        }
        setPage(next);
        fail("");
      } catch (e) {
        if (!signal.aborted)
          fail(
            e instanceof TypeError
              ? "Check your connection and try again."
              : (e as Error).message,
          );
      }
      if (!signal.aborted && multiple) timer = setTimeout(load, 15000);
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [filter, offset, refresh, multiple]);

  useEffect(() => {
    if (!watched) return;
    connect("Connecting…");
    const stream = new EventSource("/api/orders/" + watched + "/events");
    stream.addEventListener("order", (event) => {
      const update: Receipt = JSON.parse(event.data);
      if (update.order_id !== watched) return;
      connect("Live");
      setPage(
        (old) =>
          old && {
            ...old,
            orders: old.orders.map((o) =>
              o.order_id === watched && active(o) ? { ...o, ...update } : o,
            ),
          },
      );
      if (!active(update)) {
        stream.close();
        announce(
          "Order " + watched.slice(0, 8) + " · " + labels[update.status],
        );
        reload((n) => n + 1);
      }
    });
    stream.addEventListener("expired", () => {
      stream.close();
      connect("Session ended. Sign in again.");
    });
    stream.onerror = () =>
      connect(
        stream.readyState === EventSource.CLOSED
          ? "Tracking paused. Refresh to retry."
          : "Reconnecting…",
      );
    return () => stream.close();
  }, [watched, refresh]);

  function navigate(next: typeof filter, start = 0) {
    if (lock.current) return;
    setPage(null);
    fail("");
    ask("");
    track("");
    announce("");
    notify({ id: "", message: "", cart: false });
    filterBy(next);
    move(start);
    reload((n) => n + 1);
    window.scrollTo(0, 0);
  }
  async function act(order: Receipt, cancel: boolean) {
    if (lock.current) return;
    const id = order.order_id;
    lock.current = true;
    onBusy(true);
    work(id);
    ask("");
    announce("");
    notify({ id: "", message: "", cart: false });
    try {
      if (cancel) {
        const result = await request<Receipt>("orders/" + id + "/cancel", {
          method: "POST",
          headers,
        });
        setPage(
          (old) =>
            old && {
              ...old,
              orders: old.orders.map((o) =>
                o.order_id === id ? { ...o, ...result } : o,
              ),
            },
        );
        announce("Order " + id.slice(0, 8) + " cancelled.");
        reload((n) => n + 1);
      } else {
        const cart = await request<Cart>("cart");
        if (cart.items.length) {
          notify({
            id,
            cart: true,
            message: "Your cart already has items. Empty it before reordering.",
          });
          return;
        }
        await request<Cart>("cart", {
          method: "POST",
          headers,
          body: JSON.stringify({
            reorder_id: id,
            dish_id: order.items[0].dish_id,
            expected_cart_version: cart.cart_version,
          }),
        });
        review();
      }
    } catch (e) {
      const uncertain = e instanceof TypeError || e instanceof SyntaxError;
      notify({
        id,
        cart: !cancel,
        message: uncertain
          ? "Connection interrupted. Check the latest order and cart before retrying."
          : (e as Error).message,
      });
      if (cancel) reload((n) => n + 1);
    } finally {
      lock.current = false;
      work("");
      onBusy(false);
    }
  }
  return (
    <section className="orders">
      <div className="orders-title">
        <h1>
          My <em>orders</em>
        </h1>
        <button
          className="link"
          disabled={!!busy}
          onClick={() => navigate(filter, offset)}
        >
          <RefreshCw size={16} /> Refresh
        </button>
      </div>
      <p>Simulated orders only. No payments or deliveries.</p>
      <div role="group" aria-label="Filter orders" className="order-filters">
        {filters.map((f) => (
          <button
            key={f}
            disabled={!!busy}
            aria-pressed={f === filter}
            onClick={() => navigate(f)}
          >
            {f}
          </button>
        ))}
      </div>
      {notice && <p role="status">{notice}</p>}
      {error ? (
        <p role="alert">
          {error}{" "}
          <button className="link" onClick={() => navigate(filter, offset)}>
            Retry
          </button>
        </p>
      ) : !page ? (
        <Loading label="Loading orders…" count={2} />
      ) : (
        !orders.length && (
          <div className="no-orders">
            <ShoppingBag size={32} aria-hidden="true" />
            <h2>
              {filter === "All"
                ? "No orders yet"
                : "No " + filter.toLowerCase() + " orders"}
            </h2>
            <button className="primary" onClick={menu}>
              Browse menu
            </button>
          </div>
        )
      )}
      {orders.map((order) => {
        const id = order.order_id;
        const canCancel =
          order.status === "PLACED" || order.status === "ACCEPTED";
        const placed = new Date(order.placed_at);
        return (
          <article
            className="order"
            key={id}
            aria-label={"Order " + id.slice(0, 8)}
          >
            <div className="order-top">
              <div>
                <h2>{order.restaurant}</h2>
                <small>
                  #{id.slice(0, 8)} ·{" "}
                  <time dateTime={order.placed_at}>
                    {date.format(placed)} · {clock.format(placed)}
                  </time>
                </small>
              </div>
              <div
                className="order-status"
                data-status={order.status}
                role="status"
              >
                {labels[order.status]}
                {active(order) && <span> · {order.minutes_left} min left</span>}
              </div>
            </div>
            <ul>
              {order.items.map((item) => (
                <li key={item.dish_id}>
                  <span>
                    {item.quantity} × {item.name}
                  </span>
                  <b>{money(item.subtotal_inr)}</b>
                </li>
              ))}
            </ul>
            <div className="order-total">
              Total <strong>{money(order.total_inr)}</strong>
            </div>
            {active(order) && <DeliverySteps status={order.status} />}
            {watched === id && (
              <div className="order-live">
                <Clock3 size={15} />
                {connection}
              </div>
            )}
            <details
              key={watched === id ? "live" : "history"}
              open={watched === id}
            >
              <summary>Order timeline</summary>
              <ol>
                {order.timeline.map((step) => (
                  <li key={step.status}>
                    <Check size={15} />
                    {labels[step.status]}
                    <time dateTime={step.at}>
                      {clock.format(new Date(step.at))}
                    </time>
                  </li>
                ))}
              </ol>
            </details>
            {order.status === "DELIVERED" && (
              <small>
                Reorder checks today’s menu, prices and your current limits
                before cart review.
              </small>
            )}
            <div className="order-actions">
              {busy === id ? (
                <span role="status">Updating…</span>
              ) : (
                <>
                  {active(order) && watched !== id && (
                    <button
                      className="primary"
                      disabled={!!busy}
                      onClick={() => track(id)}
                    >
                      Track live
                    </button>
                  )}
                  {canCancel &&
                    (confirm === id ? (
                      <>
                        <span>Cancel this order?</span>
                        <button
                          className="link"
                          disabled={!!busy}
                          onClick={() => ask("")}
                        >
                          Keep order
                        </button>
                        <button
                          className="cancel"
                          disabled={!!busy}
                          onClick={() => act(order, true)}
                        >
                          Confirm cancellation
                        </button>
                      </>
                    ) : (
                      <button
                        className="cancel"
                        disabled={!!busy}
                        onClick={() => ask(id)}
                      >
                        Cancel order
                      </button>
                    ))}
                  {order.status === "DELIVERED" && (
                    <button
                      className="primary"
                      disabled={!!busy}
                      onClick={() => act(order, false)}
                    >
                      Reorder
                    </button>
                  )}
                </>
              )}
            </div>
            {feedback.id === id && (
              <div role="alert">
                {feedback.message}{" "}
                {feedback.cart && (
                  <button className="link" onClick={review}>
                    View cart
                  </button>
                )}
              </div>
            )}
          </article>
        );
      })}
      {page && (offset > 0 || page.has_more) && (
        <div className="order-pages">
          <button
            className="link"
            disabled={!!busy || !offset}
            onClick={() => navigate(filter, offset - size)}
          >
            Newer
          </button>
          Page {offset / size + 1}
          <button
            className="link"
            disabled={!!busy || !page.has_more}
            onClick={() => navigate(filter, offset + size)}
          >
            Older
          </button>
        </div>
      )}
    </section>
  );
}
