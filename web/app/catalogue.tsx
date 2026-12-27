import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { openSheet, useSheet } from "./useSheet";
import { DishArt, DishSymbols } from "./dishArt";
import { Loading } from "./feedback";
import {
  Clock3,
  MapPin,
  Minus,
  Plus,
  Search,
  Star,
  Trash2,
  X,
} from "lucide-react";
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
  type Profile,
} from "./cart";

type Dish = {
  dish_id: string;
  name: string;
  price_inr: number;
  eta_min: number;
  spice: number;
  veg_class: string;
  allergens: string[] | null;
};
type Restaurant = {
  restaurant_id: string;
  name: string;
  cuisine: string;
  rating: number;
  dishes: Dish[];
};
type Results = {
  restaurants: Restaurant[];
  cuisines: string[];
  dataset: string;
  explanation?: string;
  cart: Cart;
  limits: Limits;
};
export const defaults = {
  query: "",
  cuisine: "",
  max_eta_min: "",
  sort: "eta",
};
type Filters = typeof defaults;
type Props = {
  profile: Profile;
  filters: Filters;
  changeFilters: (v: Filters) => void;
  review: () => void;
  onBusy: (v: boolean) => void;
};

export function Catalogue({
  profile,
  filters,
  changeFilters,
  review,
  onBusy,
}: Props) {
  const [draft, write] = useState(filters);
  const [data, set] = useState<Results | null>(null);
  const [reload, refresh] = useState(0);
  const [loading, load] = useState(true);
  const [error, fail] = useState("");
  const [editing, edit] = useState("");
  const [feedback, notify] = useState({ id: "", text: "", failed: false });
  const lock = useRef(false);
  const restore = useRef<(() => void) | null>(null);
  useLayoutEffect(() => {
    // Disabled controls can only regain focus after React commits the edit.
    if (!editing && restore.current) {
      restore.current();
      restore.current = null;
    }
  }, [editing, feedback]);
  const search = useRef<HTMLInputElement>(null);
  const dialog = useSheet();
  const opener = useRef<HTMLButtonElement | null>(null);
  const alert = useRef<HTMLElement>(null);
  const [detail, show] = useState<{ r: Restaurant; d: Dish } | null>(null);
  const dirty = Object.keys(defaults).some(
    (k) => draft[k as keyof Filters] !== filters[k as keyof Filters],
  );
  useEffect(() => {
    const request = new AbortController();
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v) params.set(k, v);
    });
    load(true);
    fail("");
    fetch("/api/menu?" + params, { signal: request.signal, cache: "no-store" })
      .then(async (response) => {
        if (!response.ok)
          throw new Error(
            response.status === 401
              ? "Your session ended. Reload to sign in."
              : response.status === 422
                ? "Check your search and enter whole minutes."
                : response.status === 409
                  ? issue("CHAT_BUSY")
                  : "Couldn’t load the menu. Check your connection.",
          );
        return response.json();
      })
      .then((value) => {
        if (!request.signal.aborted) set(value);
      })
      .catch((e) => {
        if (!request.signal.aborted)
          fail(
            e instanceof TypeError
              ? "Couldn’t reach the menu. Check your connection."
              : e.message,
          );
      })
      .finally(() => {
        if (!request.signal.aborted) load(false);
      });
    return () => request.abort();
  }, [filters, reload]);
  useEffect(() => {
    if (detail && dialog.current) openSheet(dialog.current);
  }, [detail]);
  useEffect(() => {
    const node = alert.current;
    if (!feedback.failed || !node) return;
    const sheet = node.closest("dialog");
    const dock = document.querySelector(".cart-jump");
    const bottom = sheet
      ? sheet.getBoundingClientRect().bottom
      : Math.min(
          window.innerHeight,
          dock?.getBoundingClientRect().top ?? Infinity,
        );
    const bounds = node.closest(".dish-actions") ?? node;
    const overflow = Math.ceil(
      bounds.getBoundingClientRect().bottom + 16 - bottom,
    );
    if (overflow > 0) (sheet ?? window).scrollBy(0, overflow);
  }, [feedback, loading, detail]);
  function apply(v: Filters) {
    if (lock.current) return;
    const next = { ...v, query: v.query.trim() };
    write(next);
    changeFilters(next);
    load(true);
    fail("");
    notify({ id: "", text: "", failed: false });
  }
  const cart = data?.cart;
  const caps = context(profile, data?.limits || {});
  async function update(d: Dish, quantity: number, focus: HTMLButtonElement) {
    if (!cart || lock.current || loading) return;
    focus.focus({ preventScroll: true });
    lock.current = true;
    onBusy(true);
    edit(d.dish_id);
    notify({ id: "", text: "", failed: false });
    const target = focus.closest<HTMLElement>(".dish-actions");
    try {
      const response = await fetch("/api/cart", {
        method: "POST",
        headers: { "X-Twiggy": "web", "Content-Type": "application/json" },
        body: JSON.stringify({
          dish_id: d.dish_id,
          mode: "set",
          quantity,
          expected_cart_version: cart.cart_version,
        }),
      });
      const result = await response.json();
      if (!response.ok) {
        if (result.code === "CART_VERSION_MISMATCH") refresh((n) => n + 1);
        if (result.code === "BUDGET_EXCEEDED") {
          const previous =
            cart.items.find((i) => i.dish_id === d.dish_id)?.subtotal_inr ?? 0;
          const remaining =
            caps.ceilingPaise - Math.round(cart.total_inr * 100);
          const extra =
            quantity * Math.round(d.price_inr * 100) -
            Math.round(previous * 100);
          if (remaining >= 0 && extra > remaining)
            throw new Error(
              "You have " +
                money(remaining / 100) +
                " left. This change exceeds your budget by " +
                money((extra - remaining) / 100) +
                ".",
            );
        }
        throw new Error(
          response.status === 401
            ? "Session ended. Reload to sign in."
            : issue(result.code),
        );
      }
      const updated: Cart = result;
      set((old) => old && { ...old, cart: updated });
      notify({
        id: d.dish_id,
        text:
          (quantity
            ? quantity + " × " + d.name + " in cart"
            : d.name + " removed") +
          " · " +
          money(updated.total_inr) +
          " total",
        failed: false,
      });
    } catch (e) {
      const uncertain = e instanceof TypeError || e instanceof SyntaxError;
      if (uncertain) refresh((n) => n + 1);
      notify({
        id: d.dish_id,
        text: uncertain
          ? "Connection interrupted. Check your cart before retrying."
          : (e as Error).message,
        failed: true,
      });
    } finally {
      edit("");
      onBusy(false);
      lock.current = false;
      restore.current = () => {
        if (
          document.activeElement !== document.body &&
          document.activeElement !== dialog.current &&
          document.activeElement !== focus
        )
          return;
        if (focus.isConnected) focus.focus({ preventScroll: true });
        else
          target
            ?.querySelector<HTMLButtonElement>("button:last-of-type")
            ?.focus({ preventScroll: true });
      };
    }
  }
  function controls(r: Restaurant, d: Dish, inSheet = false) {
    const count =
      cart?.items.find((i) => i.dish_id === d.dish_id)?.quantity || 0;
    const label = d.name + " from " + r.name;
    const conflict =
      cart?.restaurant_id && cart.restaurant_id !== r.restaurant_id;
    const status =
      feedback.id === d.dish_id && Boolean(detail) === inSheet
        ? feedback
        : null;
    return (
      <div className="dish-actions">
        <small className="dish-state" hidden={!!status}>
          {editing === d.dish_id
            ? "Updating…"
            : conflict
              ? "Different restaurant"
              : count
                ? "In your cart"
                : caps.overBudget(d.price_inr + (cart?.total_inr || 0))
                  ? "Over remaining budget"
                  : ""}
        </small>
        <div className="action-line">
          {!inSheet && (
            <strong className="dish-price">{money(d.price_inr)}</strong>
          )}
          {count ? (
            <div className="counter">
              <button
                disabled={!!editing}
                aria-label={(count === 1 ? "Remove " : "Decrease ") + label}
                onClick={(e) => update(d, count - 1, e.currentTarget)}
              >
                {count === 1 ? <Trash2 size={16} /> : <Minus size={16} />}
              </button>
              <b>{count}</b>
              <button
                disabled={!!editing}
                aria-label={"Increase " + label}
                onClick={(e) => update(d, count + 1, e.currentTarget)}
              >
                <Plus size={16} />
              </button>
            </div>
          ) : (
            <button
              className="add-item"
              disabled={!!editing}
              aria-label={"Add " + label}
              onClick={(e) =>
                conflict
                  ? notify({
                      id: d.dish_id,
                      text: issue("DIFFERENT_RESTAURANT"),
                      failed: true,
                    })
                  : update(d, 1, e.currentTarget)
              }
            >
              <Plus size={16} /> Add
            </button>
          )}
        </div>
        {status && (
          <small
            ref={status.failed ? alert : undefined}
            className="notice-line"
            aria-atomic="true"
            role={status.failed ? "alert" : "status"}
          >
            {status.text}
          </small>
        )}
      </div>
    );
  }
  const results = !dirty && !loading && !error ? data : null;
  const cuisines = Array.from(
    new Set(["", ...(data?.cuisines ?? []), filters.cuisine]),
  );
  // The search API groups dishes by restaurant. Rank individual listings
  // together so a slower or pricier dish never jumps ahead with its group.
  const listings = (results?.restaurants ?? [])
    .flatMap((r) => r.dishes.map((d) => ({ r, d })))
    .sort((a, b) =>
      filters.sort === "rating"
        ? b.r.rating - a.r.rating
        : filters.sort === "price"
          ? a.d.price_inr - b.d.price_inr
          : a.d.eta_min - b.d.eta_min,
    );
  function clearSearch() {
    apply(defaults);
    search.current?.focus();
  }
  return (
    <section className="catalogue">
      <DishSymbols />
      <div className="menu-intro">
        <h1>
          On the <em>menu</em>
        </h1>
        <div className="menu-context">
          <div className="eyebrow">
            <MapPin size={16} />
            {profile.city}
            {data?.dataset === "demo" ? " · Demo menu" : ""}
          </div>
          <p>
            {[caps.diet, caps.price, caps.eta, caps.avoid]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
      </div>
      <Notice />
      <form
        className="bar"
        onSubmit={(e) => {
          e.preventDefault();
          apply(draft);
        }}
      >
        <label>
          Search menus
          <input
            ref={search}
            type="search"
            name="query"
            maxLength={100}
            placeholder="Dish, cuisine or restaurant"
            value={draft.query}
            onChange={(e) => write({ ...draft, query: e.target.value })}
          />
        </label>
        <label>
          Max minutes
          <input
            name="max_eta_min"
            aria-label="Maximum delivery minutes"
            type="number"
            min="1"
            placeholder="Any time"
            value={draft.max_eta_min}
            onChange={(e) => write({ ...draft, max_eta_min: e.target.value })}
          />
        </label>
        <label>
          Sort
          <select
            name="sort"
            value={draft.sort}
            onChange={(e) => write({ ...draft, sort: e.target.value })}
          >
            <option value="eta">Fastest</option>
            <option value="price">Lowest price</option>
            <option value="rating">Top rated</option>
          </select>
        </label>
        <label className="cuisine-select">
          Cuisine
          <select
            value={draft.cuisine}
            disabled={!!editing}
            onChange={(e) => {
              const next = { ...draft, cuisine: e.target.value };
              if (e.currentTarget.form?.reportValidity()) apply(next);
              else write(next);
            }}
          >
            {cuisines.map((c) => (
              <option key={c} value={c}>
                {c || "All cuisines"}
              </option>
            ))}
          </select>
        </label>
        <button className="primary" disabled={!!editing}>
          <Search size={17} />
          Search
        </button>
        <button
          className="link"
          disabled={!!editing}
          type="button"
          onClick={clearSearch}
        >
          Clear all
        </button>
        <div className="cuisines" role="group" aria-label="Cuisine">
          {cuisines.map((c) => (
            <button
              key={c}
              disabled={!!editing}
              type="button"
              aria-pressed={draft.cuisine === c}
              onClick={(e) => {
                if (e.currentTarget.form?.reportValidity())
                  apply({ ...draft, cuisine: c });
              }}
            >
              {c || "All cuisines"}
            </button>
          ))}
        </div>
      </form>
      {error && !dirty ? (
        <div role="alert">
          {error}{" "}
          <button className="link" onClick={() => apply(filters)}>
            Retry
          </button>
        </div>
      ) : loading && !dirty ? (
        <Loading label="Checking open restaurants…" count={3} />
      ) : (
        <p className="results-summary" role="status">
          {dirty
            ? "Search to apply these changes."
            : results?.restaurants.length
              ? listings.length +
                (listings.length === 1 ? " dish" : " dishes") +
                (filters.cuisine ? " · " + filters.cuisine : "") +
                (filters.query ? " for “" + filters.query + "”" : "")
              : results?.explanation ||
                "No matches. Clear the search or check your meal preferences."}
        </p>
      )}
      {results && !listings.length && (
        <div className="empty-results">
          {filters.query || filters.cuisine || filters.max_eta_min ? (
            <button className="primary" onClick={clearSearch}>
              Show all dishes
            </button>
          ) : (
            <p>
              Check your city, budget and diet in Profile, or try again later.
            </p>
          )}
        </div>
      )}
      <div
        className="menus"
        aria-label="Menu results"
        role="region"
        aria-busy={loading}
      >
        {listings.map(({ r, d }) => (
          <article className="dish" key={d.dish_id}>
            <h2>
              <button
                className="dish-name"
                aria-label={"Details for " + d.name + " from " + r.name}
                onClick={(e) => {
                  opener.current = e.currentTarget;
                  show({ r, d });
                }}
              >
                <DishArt name={d.name} />
                <span>{d.name}</span>
              </button>
            </h2>
            <div className="seller">
              <span>{r.name}</span>
              <span
                className="seller-rating"
                aria-label={"Restaurant rating " + r.rating + " out of 5"}
              >
                <Star size={14} fill="currentColor" aria-hidden="true" />
                {r.rating}
              </span>
            </div>
            <div className="dish-facts">
              <span>
                {dietName(d.veg_class)} · Spice {d.spice}/5
              </span>
              <span>
                <Clock3 size={14} aria-hidden="true" />
                {d.eta_min} min
              </span>
            </div>
            <small className="ingredients">{allergyLabel(d.allergens)}</small>
            {controls(r, d)}
          </article>
        ))}
      </div>
      {cart && cart.items.length > 0 && (
        <CartBar
          cart={cart}
          label="View cart"
          action={review}
          disabled={!!editing}
        />
      )}
      <dialog
        ref={dialog}
        className="sheet dish-detail"
        aria-labelledby="dish-title"
        onClose={() => {
          show(null);
          opener.current?.focus({ preventScroll: true });
          opener.current = null;
        }}
      >
        {detail && (
          <>
            <div className="sheet-top">
              <b>{detail.r.name}</b>
              <button
                aria-label="Close details"
                onClick={() => dialog.current?.close()}
              >
                <X size={20} />
              </button>
            </div>
            <div className="detail-heading">
              <DishArt name={detail.d.name} />
              <h2 id="dish-title">{detail.d.name}</h2>
            </div>
            <p>
              {detail.r.cuisine} · Restaurant rating {detail.r.rating}/5
            </p>
            <strong>
              {money(detail.d.price_inr)} · {detail.d.eta_min} min
            </strong>
            <p>
              {dietName(detail.d.veg_class)} · Spice {detail.d.spice}/5
            </p>
            <p>{allergyLabel(detail.d.allergens)}</p>
            <Notice />
            {controls(detail.r, detail.d, true)}
            {!!cart?.items.length && (
              <button
                className="primary w-full"
                disabled={!!editing}
                onClick={review}
              >
                View cart · {money(cart.total_inr)}
              </button>
            )}
          </>
        )}
      </dialog>
    </section>
  );
}
