"use client";

import { useEffect, useState, useRef, type FormEvent } from "react";
import Genie from "./genie";
import Orders from "./orders";
import { Loading } from "./feedback";
import { Catalogue, defaults } from "./catalogue";
import {
  ArrowRight,
  Leaf,
  LogOut,
  MapPin,
  SlidersHorizontal,
  Utensils,
} from "lucide-react";

type Profile = {
  city: string;
  address: string;
  diet: string;
  allergens: string[];
  budget: number;
};
type View = "signup" | "login" | "profile" | "search" | "chat" | "orders";
const diets: Record<string, string> = {
  veg: "Vegetarian",
  jain: "Jain",
  eggetarian: "Eggetarian",
  nonveg: "Non-vegetarian",
};

async function request(path: string, method = "GET", body?: unknown) {
  const response = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json", "X-Twiggy": "web" },
    cache: "no-store",
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      Array.isArray(data.detail)
        ? data.detail[0].msg
        : data.detail || "Request failed",
    );
  return data;
}

export default function Home() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [view, setView] = useState<View>("signup");
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [filters, setFilters] = useState(defaults);
  const [review, setReview] = useState(false);
  const [draft, setDraft] = useState("");
  const [editingCart, setEditingCart] = useState(false);
  const [initializing, initialize] = useState(true);
  const content = useRef<HTMLDivElement>(null);
  useEffect(() => {
    window.scrollTo(0, 0);
    content.current?.focus({ preventScroll: true });
  }, [view]);
  const editing = view === "profile";
  const login = view === "login";

  function go(next: View, openCart = false) {
    setReview(openCart);
    setError("");
    setView(next);
  }
  async function browse(p: Profile) {
    setProfile(p);
    go("chat");
    setFilters(defaults);
  }
  useEffect(() => {
    request("profile")
      .then(browse, () => {})
      .catch((e) => setError(e.message))
      .finally(() => {
        initialize(false);
        setBusy(false);
      });
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const field = (key: string) => String(form.get(key) ?? "");
    setBusy(true);
    setError("");
    try {
      const details = {
        city: field("city"),
        address: field("address"),
        diet: field("diet"),
        budget: Number(field("budget")),
        allergens: field("allergens")
          .split(",")
          .map((v) => v.trim())
          .filter(Boolean),
      };
      const credentials = {
        email: field("email"),
        password: field("password"),
      };
      const saved = editing
        ? await request("profile", "PATCH", details)
        : await request(
            "auth/" + view,
            "POST",
            login ? credentials : { ...credentials, profile: details },
          );
      await browse(saved);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function logout() {
    try {
      await request("auth/logout", "POST");
      setProfile(null);
      setFilters(defaults);
      setDraft("");
      go("login");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <main>
      <header>
        <div className="brand">
          <span>
            <Utensils size={22} />
          </span>
          Twiggy <i>Genie</i>
        </div>
        {profile ? (
          <div
            className="account-nav flex items-center gap-4"
            role="navigation"
            aria-label="Main"
          >
            <button
              className="link"
              disabled={busy || editingCart}
              aria-current={view === "chat" ? "page" : undefined}
              onClick={() => go("chat")}
            >
              Genie
            </button>
            <button
              className="link"
              disabled={busy || editingCart}
              aria-current={view === "search" ? "page" : undefined}
              onClick={() => go("search")}
            >
              Menu
            </button>
            <button
              className="link"
              disabled={busy || editingCart}
              aria-current={view === "orders" ? "page" : undefined}
              onClick={() => go("orders")}
            >
              My Orders
            </button>
            <button
              disabled={busy || editingCart}
              className="link flex items-center gap-1"
              aria-current={editing ? "page" : undefined}
              onClick={() => go("profile")}
            >
              <SlidersHorizontal size={16} /> Profile
            </button>
            <button
              disabled={busy || editingCart}
              aria-label="Sign out"
              title="Sign out"
              onClick={logout}
            >
              <LogOut size={19} />
            </button>
          </div>
        ) : (
          <span className="tag">
            <MapPin size={15} /> Simulated orders
          </span>
        )}
      </header>
      {profile && !editing && error && <p role="alert">{error}</p>}
      <div
        ref={content}
        tabIndex={-1}
        className="view"
        role="region"
        aria-label={
          view === "chat" ? "Genie" : view === "search" ? "Menu" : view
        }
      >
        {initializing ? (
          <Loading label="Opening Twiggy Genie…" />
        ) : view === "orders" ? (
          <Orders
            menu={() => go("search")}
            review={() => go("chat", true)}
            onBusy={setEditingCart}
          />
        ) : view === "chat" && profile ? (
          <Genie
            city={profile.city}
            diet={profile.diet}
            openCart={review}
            history={() => go("orders")}
            draft={draft}
            write={setDraft}
            onBusy={setEditingCart}
            budget={profile.budget}
            allergens={profile.allergens}
            menu={() => go("search")}
          />
        ) : view !== "search" ? (
          <div className={editing ? "profile-view" : "welcome"}>
            {!editing && (
              <section className="intro">
                <div className="eyebrow">
                  <Leaf size={17} /> PERSONAL FOOD FINDER
                </div>
                <h1>
                  Find a meal <br />
                  that <em>fits you.</em>
                </h1>
                <p>
                  Tell Genie what you’re craving. Check the ingredients,
                  delivery time and total before you confirm.
                </p>
                <div className="sample">
                  <div>
                    <b>Masala Dosa</b>
                    <strong>₹130</strong>
                  </div>
                  <div>
                    <span>Dosa Corner</span>
                    <span>South Indian</span>
                  </div>
                </div>
                <small>Sample dish · Simulated menu and delivery</small>
              </section>
            )}
            <form key={view} className="panel" onSubmit={submit}>
              {editing ? (
                <h1>
                  Your food <em>profile</em>
                </h1>
              ) : (
                <h2>{login ? "Welcome back" : "Create your profile"}</h2>
              )}
              {!editing && (
                <>
                  <label>
                    Email
                    <input
                      required
                      type="email"
                      name="email"
                      autoComplete="email"
                      placeholder="you@example.com"
                    />
                  </label>
                  <label>
                    Password
                    <input
                      required
                      minLength={8}
                      maxLength={128}
                      name="password"
                      type="password"
                      autoComplete={login ? "current-password" : "new-password"}
                      placeholder="At least 8 characters"
                    />
                  </label>
                </>
              )}
              {!login && (
                <>
                  <div className="pair">
                    <label>
                      City
                      <input
                        name="city"
                        autoComplete="address-level2"
                        required
                        defaultValue={profile?.city ?? "Bengaluru"}
                      />
                    </label>
                    <label>
                      Delivery address
                      <input
                        name="address"
                        autoComplete="street-address"
                        required
                        defaultValue={profile?.address}
                        placeholder="Demo address"
                      />
                    </label>
                  </div>
                  <div className="pair">
                    <label>
                      Diet
                      <select name="diet" defaultValue={profile?.diet}>
                        {Object.entries(diets).map(([value, label]) => (
                          <option key={value} value={value}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Budget (₹)
                      <input
                        name="budget"
                        type="number"
                        required
                        min={0}
                        step="0.01"
                        defaultValue={profile?.budget ?? 300}
                      />
                    </label>
                  </div>
                  <label>
                    Allergens · optional
                    <input
                      name="allergens"
                      aria-describedby="allergy-hint"
                      placeholder="Peanut, egg, dairy"
                      defaultValue={profile?.allergens.join(", ")}
                    />
                    <span className="field-hint" id="allergy-hint">
                      Separate allergens with commas. Listings may be
                      incomplete. Check with the restaurant.
                    </span>
                  </label>
                </>
              )}
              {error && <p role="alert">{error}</p>}
              <button className="primary" disabled={busy || editingCart}>
                {busy
                  ? "Loading…"
                  : editing
                    ? "Save changes"
                    : login
                      ? "Sign in"
                      : "Start chatting"}{" "}
                <ArrowRight size={18} />
              </button>
              <button
                disabled={busy || editingCart}
                type="button"
                className="link"
                onClick={() =>
                  go(editing ? "chat" : login ? "signup" : "login")
                }
              >
                {editing
                  ? "Cancel"
                  : login
                    ? "Create a new profile"
                    : "Already have an account? Sign in"}
              </button>
            </form>
          </div>
        ) : (
          profile && (
            <Catalogue
              profile={profile}
              filters={filters}
              changeFilters={setFilters}
              onBusy={setEditingCart}
              review={() => go("chat", true)}
            />
          )
        )}
      </div>
    </main>
  );
}
