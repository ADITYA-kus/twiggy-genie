import { ShoppingBag, ArrowRight } from "lucide-react";

export type Limits = {
  under_inr?: number | null;
  budget?: number | null;
  max_eta_min?: number | null;
  allergens?: string[];
  diet?: string | null;
};
export type Profile = {
  city: string;
  diet: string;
  budget: number;
  allergens: string[];
};
export type Cart = {
  cart_version: number;
  restaurant_id: string | null;
  items: {
    dish_id: string;
    name: string;
    quantity: number;
    unit_price_inr: number;
    subtotal_inr: number;
  }[];
  total_inr: number;
  eta_min: number;
  blocking_issues: string[];
  constraints: Limits;
};

export const money = (n: number) =>
  "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 2 });

export function dietName(key: string) {
  return (
    (
      {
        veg: "Vegetarian",
        jain: "Jain",
        eggetarian: "Eggetarian",
        nonveg: "Non-vegetarian",
        egg: "Egg",
      } as Record<string, string>
    )[key] || key
  );
}
export function context(profile: Profile, active: Limits, saved: Limits = {}) {
  const strictest = ["jain", "veg", "eggetarian", "nonveg"].find((key) =>
    [profile.diet, active.diet, saved.diet].includes(key),
  );
  const cap = Math.min(
    profile.budget,
    active.budget ?? Infinity,
    saved.budget ?? Infinity,
  );
  const under = Math.min(
    active.under_inr ?? Infinity,
    saved.under_inr ?? Infinity,
  );
  const eta = Math.min(
    active.max_eta_min ?? Infinity,
    saved.max_eta_min ?? Infinity,
  );
  const avoid = [
    ...new Set([
      ...profile.allergens,
      ...(active.allergens || []),
      ...(saved.allergens || []),
    ]),
  ];
  return {
    diet: dietName(strictest || profile.diet),
    ceilingPaise: Math.min(Math.round(cap * 100), Math.round(under * 100) - 1),
    overBudget: (total: number) => total > cap || total >= under,
    price: under <= cap ? "Under " + money(under) : "Up to " + money(cap),
    eta: Number.isFinite(eta) ? "Within " + eta + " min" : "",
    avoid: avoid.length ? "Excluding " + avoid.join(", ") : "",
  };
}
export function allergyLabel(list?: string[] | null) {
  return list == null
    ? "Allergen information unavailable"
    : list.length
      ? "Contains " + list.join(", ")
      : "No allergens listed";
}
export function Notice() {
  return (
    <small className="safety">
      <b>Simulated orders only.</b> No payment or delivery. Allergen lists may
      be incomplete. Check ingredients with the restaurant.
    </small>
  );
}
export function issue(code: string) {
  const messages: Record<string, string> = {
    ALLERGEN_CONFLICT:
      "This dish conflicts with an allergy restriction. Choose another dish.",
    ALLERGEN_UNKNOWN:
      "Allergens are unknown. Choose a dish with listed ingredients.",
    DIET_CONFLICT: "Choose a dish that matches your diet.",
    DIFFERENT_RESTAURANT:
      "Your cart is from another restaurant. Review it and remove those items before switching.",
    RESTAURANT_CLOSED: "This restaurant has closed. Choose an open restaurant.",
    CART_VERSION_MISMATCH:
      "Your cart changed. Check the updated quantities before trying again.",
    BUDGET_EXCEEDED:
      "That exceeds your budget. Reduce the quantity or choose a cheaper dish.",
    ETA_EXCEEDED: "This order takes too long. Choose a faster dish.",
    CITY_MISMATCH:
      "Your cart is from another city. Remove those items to continue.",
    CHAT_BUSY: "Genie is updating your cart. Try again in a moment.",
    DATA_CONFLICT: "The menu information is inconsistent. Choose another dish.",
    UNAVAILABLE: "This dish is unavailable. Choose another dish.",
    NOT_FOUND: "This item is no longer available. Refresh the menu.",
  };
  return messages[code] || "Check your cart and refresh before trying again.";
}
export function CartBar({
  cart,
  action,
  label,
  buttonRef,
  disabled = false,
}: {
  cart: Cart;
  action: () => void;
  label: string;
  buttonRef?: React.Ref<HTMLButtonElement>;
  disabled?: boolean;
}) {
  const count = cart.items.reduce((n, i) => n + i.quantity, 0);
  return (
    <div className="cart-dock">
      <button
        ref={buttonRef}
        className="cart-jump"
        disabled={disabled}
        onClick={action}
      >
        <ShoppingBag size={19} aria-hidden="true" />
        <span>
          {count} {count === 1 ? "item" : "items"} · {money(cart.total_inr)}
        </span>
        <strong>{label}</strong>
        <ArrowRight size={17} aria-hidden="true" />
      </button>
    </div>
  );
}
