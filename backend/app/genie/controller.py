"""The model proposes an edit. Only an explicit, stage-bound user turn can approve."""

import re
from difflib import get_close_matches
from types import SimpleNamespace
from uuid import uuid4

from pydantic import ValidationError

from app.domain.commerce import (
    HIGH_VALUE_PAISE,
    Basket,
    Checkout,
    Limits,
    Quote,
    Refusal,
    now,
)
from app.domain.food import eligible, menu_time, paise
from app.genie.intent import Change, meal_language, normalized, propose, restrictions
from app.services.commerce import delivered_meals

YES = {
    "yes",
    "yes please",
    "confirm",
    "yes confirm",
    "yes, confirm",
    "haan",
    "haan, confirm",
    "haan confirm",
    "haan confirm kar do",
    "haan, confirm kar do",
    "haan order kar do",
    "haan, order kar do",
    "हाँ",
    "place order",
    "yes, place order",
}
NO = {
    "no",
    "no thanks",
    "no, thanks",
    "decline",
    "cancel",
    "stop",
    "nahi",
    "nahin",
    "नहीं",
    "nahi, rehne do",
    "nahi rehne do",
    "rehne do",
    "mat karo",
    "order mat karo",
    "don't order",
    "do not order",
}
TOOLS = {
    "view_cart": "Checked your cart",
    "search_restaurants": "Searched open restaurants",
    "get_menu": "Checked the menu",
    "add_to_cart": "Updated your cart",
    "preview_order": "Calculated the total",
    "place_order": "Checked approval",
    "track_order": "Checked delivery",
    "cancel_order": "Cancelled the order",
}


def approved(text):
    plain = " ".join(text.casefold().split())
    return plain in YES or (plain.endswith((".", "!")) and plain[:-1] in YES)


def verified_quote(data, cart):
    try:
        quote = Quote.model_validate(data)
        total = paise(quote.total_inr)
        if (
            Basket.model_validate(data) != Basket.model_validate(cart)
            or not quote.items
            or quote.blocking_issues
            or quote.requires_reconfirmation != (total > HIGH_VALUE_PAISE)
            or any(
                i.quantity <= 0
                or paise(i.unit_price_inr) * i.quantity != paise(i.subtotal_inr)
                for i in quote.items
            )
            or sum(paise(i.subtotal_inr) for i in quote.items) != total
        ):
            raise ValueError
        return quote.model_dump(mode="json")
    except (ValueError, TypeError, OverflowError) as exc:
        raise Refusal(
            "INVALID_QUOTE",
            "I couldn't verify the total. Review the cart and request a fresh preview.",
        ) from exc


def verified_receipt(data, quote):
    try:
        receipt = Checkout.model_validate(data)
        challenge = quote["requires_reconfirmation"] and quote["stage"] == 1
        if (
            receipt.total_inr != quote["total_inr"]
            or (receipt.status == "RECONFIRMATION_REQUIRED") != challenge
            or bool(receipt.reconfirmation_id) != challenge
            or bool(receipt.order_id) == challenge
        ):
            raise ValueError
        return receipt.model_dump(mode="json")
    except (ValidationError, ValueError) as exc:
        raise Refusal(
            "INVALID_RECEIPT",
            "I couldn't verify checkout. Track your order before trying again.",
        ) from exc


def browse_rank(dish, hour):
    """Among equally fast suggestions prefer familiar meal-time choices."""
    if 5 <= hour < 11:
        terms = ("idli", "dosa", "upma", "paratha")
    elif 16 <= hour < 19:
        terms = ("chaat", "puri", "vada", "dabeli")
    else:
        terms = ("rice", "thali", "biryani", "khichdi")
    preferred = any(term in dish["name"].casefold() for term in terms)
    return dish["eta_min"], not preferred, dish["price_inr"], dish["dish_id"]


def asks_availability(text):
    """Recognize general menu questions without discarding named dishes or filters."""
    if text in {
        "show menu",
        "show me the menu",
        "show available dishes",
        "show me available dishes",
        "show options",
        "show me options",
    }:
        return True
    question = re.fullmatch(
        r"what(?:'s| is)?(?: (?:dish(?:es)?|food|items?|options?))?(?: (?:is|are))? "
        r"([a-z]+)(?: (?:now|today|right now))?",
        text,
    )
    return bool(
        question
        and (
            question[1] == "open"
            or get_close_matches(question[1], ["available"], cutoff=0.70)
        )
    )


def public_state(state):
    quote = state.get("quote")
    preview = None
    if quote:
        preview = {
            k: v
            for k, v in quote.items()
            if k not in ("confirmation_id", "reconfirmation_id")
        }
    return {
        "preview": preview,
        "options": state.get("options", []),
        "limits": state.get("limits", {}),
        "order": state.get("order"),
    }


def permitted(dish, limits):
    return eligible(
        limits.diet,
        set(limits.allergens),
        SimpleNamespace(**dish, conflict=False, available=True),
    )


class Controller:
    def __init__(self, state, profile, emit, user_id):
        self.user_id = user_id
        self.state = state
        self.profile = profile
        self.emit = emit
        self.cart = None
        self.trace = []
        self.usage = {}
        self.outcome = "error"
        self.explanation = None
        self.can_browse = False

    async def call(self, name, **kwargs):
        if len(self.trace) >= 8:
            raise RuntimeError("Tool limit")
        info = {"name": name, "label": TOOLS[name]}
        self.trace.append(info)
        response = await self.session.call_tool(name, kwargs)
        data = response.structuredContent or {}
        if response.isError:
            info.update(
                label="Blocked · " + name.replace("_", " "),
                error=data.get("code", "TOOL_ERROR"),
            )
        elif name in ("add_to_cart", "preview_order", "place_order"):
            info.update(total_inr=data["total_inr"], status=data.get("status"))
            if "items" in data:
                info["items"] = [
                    {"dish_id": i["dish_id"], "quantity": i["quantity"]}
                    for i in data["items"]
                ]
        self.emit("tool", info)
        if response.isError:
            raise Refusal(
                info["error"], data.get("message", "Could not complete this action.")
            )
        if name in ("view_cart", "add_to_cart"):
            self.cart = data
            self.emit("cart", data)
        return data

    def reply(self, outcome, text):
        self.outcome = outcome
        return text

    async def run(self, session, message):
        self.session = session
        try:
            return await self.handle(message)
        except Refusal as error:
            code = error.detail["code"]
            text = {
                "BUDGET_EXCEEDED": "That edit would exceed your budget. I kept your previous cart.",
                "ETA_EXCEEDED": "That would miss your delivery deadline. Your cart is unchanged.",
                "EMPTY_CART": "Your cart is empty. What would you like to eat?",
                "CONFIRMATION_EXPIRED": "That preview expired. Request a fresh preview to continue.",
                "CONFIRMATION_STALE": "The order details changed. Please request a new preview.",
            }.get(code, error.detail["message"])
            return self.reply("blocked", text)

    async def handle(self, message):
        state = self.state
        text = normalized(message.text)
        quote = state.pop("quote", None)
        pending = state.pop("clarification", None)
        alternative = state.pop("alternative_request", None)
        await self.call("view_cart")
        cart = self.cart
        # MCP clients can edit independently between the browser claim and tool call.
        if (
            message.expected_cart_version is not None
            and message.expected_cart_version != cart["cart_version"]
        ):
            return self.reply(
                "blocked",
                "Your cart changed. Check the updated quantities before retrying.",
            )
        lines = cart["items"]
        limits = Limits(**state.get("limits", {})).tighten(
            Limits(**cart["constraints"])
        )
        if text in NO or re.search(
            r"\b(?:confirm|order|place) mat (?:karo|karna)\b", text
        ):
            return self.reply(
                "declined",
                "I stopped checkout and kept your cart. You’ll need a new preview to order.",
            )
        if text in {
            "my usual",
            "review my usual",
            "order my usual",
            "reorder",
            "repeat my order",
        }:
            if lines:
                return self.reply(
                    "blocked",
                    "Your cart already has items. Empty it before repeating a meal.",
                )
            state.pop("options", None)
            meals = await delivered_meals(self.user_id)
            if not meals:
                return self.reply(
                    "clarify",
                    "I don’t have a delivered meal to repeat yet. What would you like?",
                )
            # The same transaction that adds the basket checks current restrictions.
            # A rejected candidate leaves the cart unchanged. Try distinct meals only.
            tried = set()
            for order_id, items in meals:
                if tuple(items) in tried:
                    continue
                tried.add(tuple(items))
                try:
                    await self.call(
                        "add_to_cart",
                        dish_id=items[0][0],
                        reorder_id=str(order_id),
                        constraints=limits.model_dump(),
                        expected_cart_version=cart["cart_version"],
                    )
                except Refusal as error:
                    if error.detail["code"] in {
                        "CART_VERSION_MISMATCH",
                        "INTERNAL_ERROR",
                        "INVALID_REORDER",
                    }:
                        raise
                    if len(tried) >= 3:
                        break
                    continue
                return await self.preview()
            return self.reply(
                "refused",
                "I couldn’t find a recent meal that fits your current profile and menu. Would you like a different dish?",
            )
        if text in YES:
            if not approved(message.text):
                return self.reply(
                    "clarify",
                    "I haven’t placed an order. Would you like a fresh preview?",
                )
            if not quote or str(message.approval) != quote["approval"]:
                return self.reply(
                    "blocked",
                    "There’s no matching approval. Ask for a fresh preview first.",
                )
            result = await self.call(
                "place_order",
                confirmation_id=quote["confirmation_id"],
                reconfirmation_id=quote.get("reconfirmation_id"),
            )
            result = verified_receipt(result, quote)
            if result["status"] == "RECONFIRMATION_REQUIRED":
                state["quote"] = dict(
                    quote,
                    approval=str(uuid4()),
                    stage=2,
                    reconfirmation_id=result["reconfirmation_id"],
                )
                return self.reply(
                    "second",
                    f"₹{result['total_inr']:g} is above ₹2,000. Confirm a second time to place this order.",
                )
            state.clear()
            state["order"] = result
            await self.call("view_cart")
            return self.reply(
                "placed",
                f"Simulated order placed for ₹{result['total_inr']:g}. You can track it here.",
            )
        text = {
            "mera order kahan hai": "track",
            "order kaha hai": "track",
            "order kahan hai": "track",
            "order cancel kar do": "cancel order",
            "preview dikhao": "preview",
            "cart dikhao": "cart",
            "kya available hai": "show menu",
            "kya mil sakta hai": "show menu",
        }.get(text, text)
        if text in {
            "track",
            "track order",
            "where is my order",
            "track my order",
            "cancel order",
            "cancel my order",
        }:
            cancel = text.startswith("cancel")
            order_id = state.get("order", {}).get("order_id")
            if cancel and not order_id:
                return self.reply(
                    "clarify",
                    "Which order should I cancel? Track your latest order first.",
                )
            receipt = await self.call(
                "cancel_order" if cancel else "track_order", order_id=order_id
            )
            state["order"] = receipt
            return self.reply(
                "status",
                f"Order {receipt['status'].lower().replace('_', ' ')} · {receipt['minutes_left']} min remaining.",
            )
        if text in {
            "preview",
            "preview order",
            "checkout",
            "review cart",
            "review order",
            "new preview",
        }:
            if lines and limits != Limits(**cart["constraints"]):
                await self.edit(
                    "set", lines[0]["dish_id"], lines[0]["quantity"], limits
                )
            return await self.preview()
        if text in {"cart", "view cart", "show cart"}:
            return self.reply(
                "cart",
                f"You have {len(lines)} different items totalling ₹{cart['total_inr']:g}.",
            )
        # Exact selections from the UI need no language model.
        selected = re.fullmatch(r"add ([a-z0-9_-]+)", text)
        option = next(
            (
                d
                for d in state.get("options", [])
                if selected and d["dish_id"].lower() == selected[1]
            ),
            None,
        )
        control = re.fullmatch(r"(set|remove) ([a-z0-9_-]+)(?: to (\d+))?", text)
        named = [
            i
            for i in lines
            if text == i["dish_id"].lower() or text in i["name"].lower()
        ]
        if (
            pending
            and pending["version"] == cart["cart_version"]
            and len(named) == 1
            and text
        ):
            change = Change.model_validate(pending["change"])
            change.target = named[0]["dish_id"]
        elif control and any(line["dish_id"].lower() == control[2] for line in lines):
            change = Change(
                action=control[1],
                target=control[2],
                quantity=int(control[3]) if control[3] else None,
            )
        elif option:
            change = Change(
                action="add", quantity=message.option_quantity or option["quantity"]
            )
        elif alternative and text == "show alternatives" and not lines:
            change = Change(action="find", **alternative)
        elif asks_availability(text):
            change = Change(action="find")
        else:
            # Persist explicit restrictions even if the provider fails or quota runs out.
            limits = limits.tighten(restrictions(meal_language(text)))
            state["limits"] = limits.model_dump()
            change, self.usage = await propose(
                message.text,
                {
                    "profile": self.profile,
                    "constraints": limits.model_dump(),
                    "cart": [{"quantity": i["quantity"]} for i in lines],
                    "option_count": len(state.get("options", [])),
                },
            )
        limits = limits.tighten(change.limits)
        state["limits"] = limits.model_dump()
        action = change.action
        if action == "clarify":
            return self.reply("clarify", "Which dish or cuisine would you like?")
        target = None
        if action in ("set", "remove", "swap"):
            matching = [
                i
                for i in lines
                if not change.target
                or change.target.lower() == i["dish_id"].lower()
                or change.target.lower() in i["name"].lower()
            ]
            if len(matching) != 1:
                if lines:
                    state["clarification"] = {
                        "version": cart["cart_version"],
                        "change": change.model_dump(),
                    }
                return self.reply("clarify", "Which dish should I change?")
            target = matching[0]
        if action in ("set", "remove"):
            if action == "set" and change.quantity is None:
                return self.reply("clarify", "How many portions should I set?")
            await self.edit(action, target["dish_id"], change.quantity or 0, limits)
        else:
            quantity = (
                change.quantity
                if change.quantity is not None
                else target["quantity"]
                if target
                else 1
            )
            if quantity <= 0:
                return self.reply("clarify", "How many portions would you like?")
            options = (
                [option]
                if option
                else await self.matches(change, limits, target, quantity)
            )
            state["options"] = options[:3]
            if not options:
                if self.explanation:
                    reason = self.explanation
                elif cart["restaurant_id"]:
                    reason = "No match at the restaurant in your cart. Try another dish from its menu."
                else:
                    reason = "No dishes fit your current diet, exclusions, budget and delivery limits."
                specific_request = (
                    quantity > 1
                    or " from " in text
                    or change.query.casefold()
                    in {
                        "dessert",
                        "desserts",
                        "chinese",
                        "south indian",
                        "north indian",
                        "street food",
                        "healthy",
                        "seafood",
                    }
                )
                if self.can_browse and change.query and not target:
                    alternatives = await self.matches(
                        change.model_copy(update={"query": "", "action": "find"}),
                        limits,
                        None,
                        quantity,
                    )
                    if quantity > 1:
                        cap = limits.ceiling(round(self.profile["budget"] * 100))
                        reason += (
                            f" For {quantity} portions, your ₹{cap / 100:g} limit allows"
                            f" up to ₹{cap // quantity / 100:g} each."
                        )
                    if not alternatives:
                        reason += (
                            " No other dishes fit these limits. Nothing was added."
                        )
                    elif specific_request:
                        state["alternative_request"] = {
                            "quantity": quantity,
                            "min_spice": change.min_spice,
                        }
                        reason += " Nothing was added. Type “show alternatives” to see other dishes within your limits."
                    else:
                        unique = {}
                        for dish in alternatives:
                            unique.setdefault(dish["name"], dish)
                        state["options"] = list(unique.values())[:3]
                        reason += " Here are other options that fit your limits. Choose one to add it."
                return self.reply("refused", reason)
            if action == "find":
                return self.reply(
                    "options",
                    "Here are matching dishes. Choose one to add it to your cart.",
                )
            await self.edit(
                "replace" if target else "add",
                options[0]["dish_id"],
                quantity,
                limits,
                target,
            )
        state.pop("options", None)
        removed = (
            f"{target['name']} removed. "
            if action == "remove" or (action == "set" and change.quantity == 0)
            else ""
        )
        if not self.cart["items"]:
            state.pop("limits", None)
            return self.reply("cart", removed + "Your cart is empty.")
        return removed + await self.preview()

    async def matches(self, change, limits, target, quantity):
        q = change.query.casefold()
        restaurant = self.cart["restaurant_id"]
        if restaurant:
            sources = [await self.call("get_menu", restaurant_id=restaurant)]
        else:
            result = await self.call(
                "search_restaurants",
                query=q,
                min_spice=change.min_spice,
                max_eta_min=limits.max_eta_min,
                veg_only=limits.diet in ("veg", "jain"),
                max_price_inr=max(
                    0,
                    limits.ceiling(round(self.profile["budget"] * 100)) // quantity,
                )
                / 100,
            )
            sources = result["restaurants"]
            self.explanation = result.get("explanation")
            self.can_browse = result.get("can_browse", False)
        old_spice = next(
            (
                d["spice"]
                for r in sources
                for d in r["dishes"]
                if target and d["dish_id"] == target["dish_id"]
            ),
            None,
        )
        remaining = limits.ceiling(round(self.profile["budget"] * 100)) - round(
            self.cart["total_inr"] * 100
        )
        if target:
            remaining += round(target["subtotal_inr"] * 100)
        choices = []
        for r in sources:
            for d in r["dishes"]:
                if q not in f"{r['name']} {r['cuisine']} {d['name']}".casefold():
                    continue
                if target and d["dish_id"] == target["dish_id"]:
                    continue
                if change.milder and (old_spice is None or d["spice"] >= old_spice):
                    continue
                if d["spice"] < change.min_spice or not permitted(d, limits):
                    continue
                if limits.max_eta_min is not None and d["eta_min"] > limits.max_eta_min:
                    continue
                if round(d["price_inr"] * 100) * quantity <= remaining:
                    choices.append(
                        dict(
                            d,
                            restaurant=r["name"],
                            cuisine=r["cuisine"],
                            rating=r["rating"],
                            quantity=quantity,
                        )
                    )
        if change.action == "find":
            hour = int(menu_time(now())[:2])
            return sorted(choices, key=lambda d: browse_rank(d, hour))
        return sorted(
            choices, key=lambda d: (d["eta_min"], d["price_inr"], d["dish_id"])
        )

    async def edit(self, mode, dish_id, quantity, limits, target=None):
        await self.call(
            "add_to_cart",
            dish_id=dish_id,
            quantity=quantity,
            mode=mode,
            replace_dish_id=target["dish_id"] if target else None,
            constraints=limits.model_dump(),
            expected_cart_version=self.cart["cart_version"],
        )

    async def preview(self):
        quote = await self.call(
            "preview_order", expected_cart_version=self.cart["cart_version"]
        )
        self.state["quote"] = dict(
            verified_quote(quote, self.cart), approval=str(uuid4()), stage=1
        )
        return self.reply(
            "preview",
            "Review the items, delivery address and total. Should I place this simulated order?",
        )
