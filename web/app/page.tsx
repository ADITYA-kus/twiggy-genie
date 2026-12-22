"use client";

import { useEffect, useState, type FormEvent } from "react";
import Genie from "./genie";
import {
  ArrowRight,
  Clock3,
  Leaf,
  LogOut,
  MapPin,
  Search,
  SlidersHorizontal,
  Star,
  Utensils,
} from "lucide-react";

type Profile = {
  city: string;
  address: string;
  diet: string;
  allergens: string[];
  budget: number;
};
type Dish = {
  dish_id: string;
  name: string;
  price_inr: number;
  eta_min: number;
  spice: number;
  veg_class: string;
  allergens: string[] | null;
};
type Menu = {
  restaurant_id: string;
  name: string;
  cuisine: string;
  rating: number;
  dishes: Dish[];
};
type Results = {
  restaurants: Menu[];
  dataset: string | null;
  explanation?: string | null;
};
type View = "signup" | "login" | "profile" | "search" | "chat";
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
  const [results, setResults] = useState<Results | null>(null);
  const editing = view === "profile";
  const login = view === "login";

  function go(next: View) {
    setError("");
    setView(next);
  }
  async function browse(p: Profile) {
    setProfile(p);
    go("chat");
    setResults(null);
    setResults(await request("restaurants"));
  }
  useEffect(() => {
    request("profile")
      .then(browse, () => {})
      .catch((e) => setError(e.message))
      .finally(() => setBusy(false));
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const field = (key: string) => String(form.get(key) ?? "");
    setBusy(true);
    setError("");
    try {
      if (view === "search") {
        const params = new URLSearchParams();
        form.forEach((v, k) => {
          if (v) params.set(k, String(v));
        });
        setResults(await request("restaurants?" + params));
        return;
      }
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
      setResults(null);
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
          <div className="flex items-center gap-4">
            <button
              className="link"
              disabled={busy}
              onClick={() => go(view === "chat" ? "search" : "chat")}
            >
              {view === "chat" ? "Menu" : "Genie"}
            </button>
            <button
              disabled={busy}
              className="link flex items-center gap-1"
              onClick={() => go("profile")}
            >
              <SlidersHorizontal size={16} /> Profile
            </button>
            <button
              disabled={busy}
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
      {view === "chat" && profile ? (
        <Genie
          city={profile.city}
          diet={diets[profile.diet]}
          budget={profile.budget}
          allergens={profile.allergens}
          menu={() => go("search")}
        />
      ) : view !== "search" ? (
        <div className="welcome">
          <section className="intro">
            <div className="eyebrow">
              <Leaf size={17} /> PERSONAL FOOD FINDER
            </div>
            <h1>
              Find a meal
              <br />
              that <em>fits you.</em>
            </h1>
            <p>
              Tell Genie what you’re craving. Check the ingredients, delivery
              time and total before you confirm.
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
          <form key={view} className="panel" onSubmit={submit}>
            <h2>
              {editing
                ? "Your food profile"
                : login
                  ? "Welcome back"
                  : "Create your profile"}
            </h2>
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
                      required
                      defaultValue={profile?.city ?? "Bengaluru"}
                    />
                  </label>
                  <label>
                    Delivery address
                    <input
                      name="address"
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
                    placeholder="Peanut, egg, dairy"
                    defaultValue={profile?.allergens.join(", ")}
                  />
                </label>
              </>
            )}
            {error && <p role="alert">{error}</p>}
            <button className="primary" disabled={busy}>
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
              disabled={busy}
              type="button"
              className="link"
              onClick={() => go(editing ? "chat" : login ? "signup" : "login")}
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
          <section className="catalogue">
            <div className="eyebrow">
              <MapPin size={16} />
              {profile.city} {results?.dataset === "demo" ? " · Demo menu" : ""}
            </div>
            <h1>
              On the <em>menu</em>
            </h1>
            <p>
              {diets[profile.diet]} · Up to ₹{profile.budget}
              {profile.allergens.length
                ? " · Excluding " + profile.allergens.join(", ")
                : ""}
            </p>
            <form className="bar" onSubmit={submit}>
              <input
                aria-label="Search menus"
                name="query"
                placeholder="Dish, cuisine or restaurant"
              />
              <input
                aria-label="Maximum delivery minutes"
                type="number"
                min="1"
                name="max_eta_min"
                placeholder="Max minutes"
              />
              <select aria-label="Sort" name="sort">
                <option value="eta">Fastest</option>
                <option value="price">Lowest price</option>
                <option value="rating">Top rated</option>
              </select>
              <button className="primary" disabled={busy}>
                <Search size={18} /> Search
              </button>
            </form>
            {error && <p role="alert">{error}</p>}
            {results?.restaurants.length === 0 && (
              <p>
                {results.explanation ||
                  "No matches. Try a different search or check your city and budget."}
              </p>
            )}
            <div className="menus">
              {results?.restaurants.map((r) => (
                <article key={r.restaurant_id}>
                  <h2>
                    {r.name}
                    <span className="tag">
                      <Star size={14} />
                      {r.rating}
                    </span>
                  </h2>
                  <small>{r.cuisine}</small>
                  {r.dishes.map((d) => (
                    <div className="dish" key={d.dish_id}>
                      <div>
                        <b>{d.name}</b>
                        <strong>₹{d.price_inr}</strong>
                      </div>
                      <div>
                        <span>
                          {d.veg_class} · Spice {d.spice}/5
                        </span>
                        <span className="flex items-center gap-1">
                          <Clock3 size={14} /> {d.eta_min} min
                        </span>
                      </div>
                      <small>
                        Allergens:{" "}
                        {d.allergens === null
                          ? "unknown"
                          : d.allergens.join(", ") || "none listed"}
                      </small>
                    </div>
                  ))}
                </article>
              ))}
            </div>
            <small>
              Menu data is simulated. Check ingredients directly with the
              restaurant before eating.
            </small>
          </section>
        )
      )}
    </main>
  );
}
