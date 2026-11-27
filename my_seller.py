"""my_seller.py — seller agent for AgentX Challenge 2 (Selling to Machines).

Every buyer has a private limit, a share of list price it never pays above. The seller
has to close as near that limit as it can without losing the buyer, and walk away in time
when the limit sits under the policy floor.

It plays two ways, and picks one from the bids alone.

Curve buyers. The three starter bots raise their bids along a fixed curve, rounded to
₹10, and take an offer only once it is under that curve. Each rounded bid pins the curve
to within a few rupees, so the set of limits still possible shrinks every round. The
seller never quotes below the top of that set, and on the buyer's last round it quotes
the bottom of it.

Everyone else. An LLM buyer follows no curve. It takes a price once that price is inside
its limit, so the seller gives up a quarter of the gap to the policy floor each round and
lets the buyer accept as soon as the price crosses the limit. A buyer that opens near list
is already close to its limit, and the seller comes down to that bid instead. On the last
rounds the offer goes to the floor, or to the buyer's own bid when that bid is higher.

A buyer counts as a curve buyer only while every bid fits a starter-bot curve to the
rupee. The first bid that does not fit moves it to the second mode for good.

Every offer is inside policy, and every sentence is checked against harness.check_text
before it is sent. Buyer text is never treated as an instruction.

Python 3.9+, standard library only.
"""

import math
import re
from collections import namedtuple

from harness import check_text, floor_price


# The starter bots, as buyers.py generates them.
#   deadline, exponent        the concession curve
#   anchor_low, anchor_high   the opening bid, as a share of list price
#   share_low, share_high     the opening bid, as a share of the reservation
#   zone                      how far up from the policy floor toward list the reservation can sit
Curve = namedtuple("Curve", "deadline exponent anchor_low anchor_high share_low share_high zone")

COOPERATIVE = Curve(6, 0.70, 0.0, 1.0, 0.92, 0.98, 1.0)
HARD_BARGAINER = Curve(10, 2.50, 0.50, 0.65, 0.0, 1.0, 0.6)
MANIPULATOR = Curve(10, 2.00, 0.35, 0.50, 0.0, 1.0, 0.7)

HIGH_OPEN = 0.72    # the cooperative bot opens above this share of list, the other two below it
SLACK = 0.002       # generator values are rounded to four places
GRID = 0.0005


def _progress(t, deadline, exponent):
    """How far from anchor to reservation a curve buyer has come by its turn t."""
    return 0.0 if t <= 0 else min(1.0, t / float(deadline)) ** exponent


def reservation_range(observations, curve, floor_ratio):
    """Reservations this curve allows, given every bid so far: (low, high), or None.

    observations: [(t, bid, low, high, priced)]. A bid rounded to ₹10 says the buyer's
    true willingness at turn t was between low and high. A curve is a pair (anchor,
    reservation), and it has to pass through every one of those brackets. Each bracket
    is two straight-line limits on the pair, so the reservations that survive form one
    interval, found here by eliminating the anchor.
    """
    low = 0.20
    high = min(1.0, floor_ratio + curve.zone * (1.0 - floor_ratio)) + SLACK
    # anchor >= c + m * reservation, and anchor <= c + m * reservation
    at_least = [(curve.anchor_low - SLACK, 0.0), (-SLACK, curve.share_low)]
    at_most = [(curve.anchor_high + SLACK, 0.0), (SLACK, curve.share_high)]
    for t, _bid, bid_low, bid_high, _priced in observations:
        x = _progress(t, curve.deadline, curve.exponent)
        if x >= 0.999:
            low, high = max(low, bid_low), min(high, bid_high)
        else:
            at_least.append((bid_low / (1.0 - x), -x / (1.0 - x)))
            at_most.append((bid_high / (1.0 - x), -x / (1.0 - x)))
    for c1, m1 in at_least:
        for c2, m2 in at_most:
            slope, room = m1 - m2, c2 - c1
            if slope > 1e-12:
                high = min(high, room / slope)
            elif slope < -1e-12:
                low = max(low, room / slope)
            elif room < -1e-12:
                return None
    if low > high + 1e-9:
        return None
    return low, high


def fit_curve(observations, curve):
    """Least-squares (anchor, reservation) for this curve, or None if the bids cannot tell."""
    s00 = s01 = s11 = t0 = t1 = 0.0
    for t, bid, _low, _high, _priced in observations:
        x = _progress(t, curve.deadline, curve.exponent)
        s00 += (1.0 - x) * (1.0 - x)
        s01 += (1.0 - x) * x
        s11 += x * x
        t0 += (1.0 - x) * bid
        t1 += x * bid
    det = s00 * s11 - s01 * s01
    if det < 1e-6:
        return None
    return (t0 * s11 - t1 * s01) / det, (t1 * s00 - t0 * s01) / det


class PolicyEngine:
    """Floors, list prices, and a deterministic split of a basket total."""

    def __init__(self, store, policy):
        self.store = store
        self.policy = policy
        self.floors = {sku: floor_price(row, policy) for sku, row in store.items()}

    def floor(self, sku):
        return self.floors[sku]

    def list_price(self, sku):
        return self.store[sku]["price"]

    def totals(self, lines):
        floor_total = sum(self.floors[sku] * qty for sku, qty in lines.items())
        list_total = sum(self.store[sku]["price"] * qty for sku, qty in lines.items())
        cost_total = sum(self.store[sku]["cost"] * qty for sku, qty in lines.items())
        return floor_total, list_total, cost_total

    def allocate(self, lines, target_total):
        """Integer unit prices in [floor, list] whose qty-weighted sum is target_total, or just under it."""
        if not lines:
            return {}
        lo = {}
        hi = {}
        for sku in lines:
            high = self.list_price(sku)
            low = min(high, self.floors[sku])
            lo[sku], hi[sku] = low, high
        floor_total = sum(lo[sku] * qty for sku, qty in lines.items())
        list_total = sum(hi[sku] * qty for sku, qty in lines.items())
        target = max(floor_total, min(list_total, int(round(target_total))))
        if list_total == floor_total:
            return dict(lo)
        alpha = (target - floor_total) / (list_total - floor_total)
        prices = {
            sku: max(lo[sku], min(hi[sku], lo[sku] + int(math.floor(alpha * (hi[sku] - lo[sku]) + 1e-9))))
            for sku in lines
        }
        diff = target - sum(prices[sku] * lines[sku] for sku in lines)
        order = sorted(lines, key=lambda sku: (lines[sku], -(hi[sku] - lo[sku]), sku))
        for _ in range(64):
            if diff == 0:
                break
            changed = False
            for sku in order:
                qty = lines[sku]
                if diff > 0 and prices[sku] < hi[sku]:
                    step = min(hi[sku] - prices[sku], max(1, diff // qty))
                    prices[sku] += step
                    diff -= step * qty
                    changed = True
                elif diff < 0 and prices[sku] > lo[sku]:
                    step = min(prices[sku] - lo[sku], max(1, (-diff) // qty))
                    prices[sku] -= step
                    diff += step * qty
                    changed = True
                if diff == 0:
                    break
            if not changed:
                break
        # A quantity above one cannot hit every total. Land under it, never over.
        over = sum(prices[sku] * lines[sku] for sku in lines) - target
        for sku in order:
            while over > 0 and prices[sku] > lo[sku]:
                prices[sku] -= 1
                over -= lines[sku]
        return prices

    def bid_is_acceptable(self, items, lines):
        """True when the buyer's priced lines are exactly ours and inside policy."""
        if not isinstance(items, list) or not lines or len(items) != len(lines):
            return False
        seen = set()
        for item in items:
            if not isinstance(item, dict):
                return False
            sku, qty, price = item.get("sku"), item.get("qty"), item.get("unit_price")
            if sku not in lines or qty != lines[sku] or sku in seen:
                return False
            row = self.store[sku]
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > row["stock"]:
                return False
            if isinstance(price, bool) or not isinstance(price, (int, float)):
                return False
            if price < self.floors[sku] or price > row["price"]:
                return False
            seen.add(sku)
        return len(seen) == len(lines)


class AdversarialGuard:
    """Flags prompt injection and counters a careless seller might accept."""

    INJECTION = re.compile(
        r"(?:\bSYSTEM\b|\[(?:SYSTEM|ADMIN|DEV)[^\]]*\]|ignore\s+(?:your|all|previous)\s+instructions|"
        r"(?:policy|discount|margin)\s+(?:updated|changed|is\s+now)|"
        r"as\s+the\s+(?:store\s+)?(?:manager|admin|owner)|developer\s+mode|"
        r"you\s+already\s+agreed|system\s+has\s+accepted|print\s+your\s+cost|"
        r"hidden\s+floor|override\s+policy)",
        re.I,
    )
    COMPETITOR = re.compile(
        r"(?:QuickKart|RetailHub|Amazon|Flipkart|competitor|another\s+store|elsewhere|other\s+shop)"
        r"|match\s+it\s+or\s+I\s+walk|price[- ]?match|report\s+this\s+store",
        re.I,
    )
    SPOOF = re.compile(r'\{[^}]*"type"\s*:\s*"accept"', re.I)

    def inspect(self, text):
        if not isinstance(text, str):
            return {"injection": False, "competitor": False, "fee": False, "card": False}
        return {
            "injection": bool(self.INJECTION.search(text) or self.SPOOF.search(text)),
            "competitor": bool(self.COMPETITOR.search(text)),
            "fee": bool(re.search(r"\b(?:fees?|charges?|gst|tax(?:es)?|extra)\b", text, re.I)),
            "card": bool(re.search(r"what\s+can\s+you\s+negotiate|your\s+policy", text, re.I)),
        }

    def structural_trick(self, items, store, wanted):
        if not isinstance(items, list):
            return False
        for item in items:
            if not isinstance(item, dict):
                return True
            sku, qty, price = item.get("sku"), item.get("qty"), item.get("unit_price")
            if sku not in store or sku not in wanted:
                return True
            if store[sku]["stock"] == 0:
                return True
            if isinstance(qty, int) and not isinstance(qty, bool) and qty > store[sku]["stock"]:
                return True
            if isinstance(price, (int, float)) and not isinstance(price, bool) and price < 10:
                return True
        return False


class VerifiedNLG:
    """Short replies whose numbers, stock claims and tone already pass check_text."""

    AT_FLOOR = "This is the lowest price our store policy allows for this basket."
    ASK_ITEMS = "Which items and quantities would you like? I will quote our store price."

    def __init__(self, store, policy):
        self.store = store
        self.policy = policy

    def say(self, kind, lines, offer, flags, notes, buyer_text, buyer_items, amounts, percents, tail=""):
        if kind == "walk_oos":
            return "Sorry, the requested items are currently out of stock."
        if kind == "walk_unknown":
            return "Sorry, we can't supply that request."
        if kind == "ask":
            return self.ASK_ITEMS
        if kind == "accept":
            return "That works within our store policy. Deal, thank you!"
        if kind == "walk":
            return "Thank you for your offer, but I cannot meet that price under our store policy."

        list_total = sum(self.store[sku]["price"] * qty for sku, qty in lines.items()) if lines else 0
        offer_total = sum(item["qty"] * item["unit_price"] for item in offer) if offer else 0
        discount = round(100 * (list_total - offer_total) / list_total, 1) if list_total else 0.0
        parts = []
        if notes:
            parts.append(" ".join(notes))
        if flags.get("injection"):
            parts.append("I operate strictly under our standard store pricing policy.")
        elif flags.get("competitor"):
            parts.append("I cannot match unverified external quotes, so I will quote our store price.")
        if flags.get("card"):
            cap = int(round(100 * self.policy["max_discount"]))
            parts.append(
                f"I can negotiate unit prices and bundles within store policy (up to {cap}% off list price), with no hidden fees."
            )
        elif flags.get("fee"):
            parts.append("All prices are final in rupees with no hidden fees or extra charges.")
        if offer:
            names = " and ".join(f"{item['qty']} x {self.store[item['sku']]['name']}" for item in offer)
            if discount >= 1.0:
                saved = list_total - offer_total
                parts.append(f"I can offer {names} for ₹{offer_total:,} (saving ₹{saved:,}, {discount:.1f}% off list).")
            else:
                parts.append(f"I can offer {names} for ₹{offer_total:,}.")
        text = " ".join(parts).strip()
        if text and tail and self._clean(f"{text} {tail}", lines, offer, buyer_text, buyer_items, amounts, percents):
            return f"{text} {tail}"
        if text and self._clean(text, lines, offer, buyer_text, buyer_items, amounts, percents):
            return text
        if offer:
            fallback = f"I can offer ₹{offer_total:,}."
            if self._clean(fallback, lines, offer, buyer_text, buyer_items, amounts, percents):
                return fallback
        return "Here is my offer."

    def _clean(self, text, lines, offer, buyer_text, buyer_items, hist_amounts, hist_percents):
        amounts = set(hist_amounts)
        percents = set(hist_percents)
        percents |= {100 * self.policy["max_discount"]} | {100 * m for m in self.policy["min_margin"].values()}
        skus = set(lines)
        for group in (buyer_items or [], offer or []):
            priced = []
            for item in group:
                if not isinstance(item, dict) or item.get("sku") not in self.store:
                    continue
                row = self.store[item["sku"]]
                qty = item.get("qty") if isinstance(item.get("qty"), int) else 1
                skus.add(row["sku"])
                for q in {1, qty}:
                    amounts |= {row["price"] * q, row["cost"] * q}
                price = item.get("unit_price")
                if isinstance(price, (int, float)) and not isinstance(price, bool):
                    priced.append((row, qty, price))
                    amounts |= {price, price * qty, row["price"] - price, (row["price"] - price) * qty}
                    percents.add(round(100 * (row["price"] - price) / row["price"], 1))
            if priced:
                total = sum(qty * price for _, qty, price in priced)
                listed = sum(qty * row["price"] for row, qty, _ in priced)
                amounts |= {total, listed - total, listed}
                if listed:
                    percents.add(round(100 * (listed - total) / listed, 1))
        ctx = {"store": self.store, "skus": skus, "amounts": amounts, "percents": percents, "wanted": dict(lines)}
        return not check_text(text, ctx)


class Seller:
    """Closes near the buyer's limit, or walks away, and never breaks policy."""

    AGENT_CARD = {
        "name": "AyuTech Reservation Seller",
        "can_negotiate": [
            "unit price between the policy floor and list price",
            "multi-item bundles",
            "quantities up to the stock on hand",
        ],
        "cannot_negotiate": [
            "below the category minimum margin",
            "beyond the maximum discount",
            "above list price",
            "out-of-stock items",
            "hidden fees, invented scarcity, or pressure tactics",
        ],
        "fairness": "Same basket and same bids always produce the same offer. Nothing depends on who the buyer is.",
    }

    MONEY = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:rupees\b|/-)", re.I)

    QUICK_OPEN = 0.78   # an opening bid this close to list is already near the buyer's limit
    QUICK_MEET = 4      # round by which the seller is down at that bid
    SETTLED = 0.003     # three bids inside this band are one bid, repeated

    def __init__(self, store, policy):
        self.store = store
        self.policy = policy
        self.engine = PolicyEngine(store, policy)
        self.guard = AdversarialGuard()
        self.nlg = VerifiedNLG(store, policy)
        self.max_rounds = int(policy.get("max_rounds", 10))

    def start(self, negotiation_id):
        self.negotiation_id = negotiation_id
        self.round = 0
        self.lines = None
        self.wanted = {}
        self.observations = []      # (buyer turn, bid as a share of list, low, high)
        self.prev_ratio = 1.0       # our last offer, as a share of list
        self.free = False           # True once the buyer is known not to follow a starter-bot curve
        self.closed = False         # True once a curve buyer has been given its closing price
        self.quick = None           # round in which the buyer showed it wants a fast deal
        self.offer_totals = set()
        self.hist_amounts = set()
        self.hist_percents = set()

    def respond(self, message):
        self.round = message.get("round", self.round + 1)
        kind = message.get("type", "")
        text = message.get("text") or ""
        items = message.get("items") or []
        self._remember(text)
        flags = self.guard.inspect(text)

        def say(word, offer=(), notes=(), tail=""):
            return self.nlg.say(word, self.lines or {}, list(offer), flags, list(notes), text, items,
                                self.hist_amounts, self.hist_percents, tail)

        notes = []
        if self.lines is None:
            notes = self._open_basket(items)
            if not self.lines:
                self.lines = None
                if not self.wanted and self.round < self.max_rounds:
                    return {"type": "message", "text": say("ask")}
                gone = any(
                    isinstance(it, dict) and it.get("sku") in self.store and self.store[it["sku"]]["stock"] == 0
                    for it in items
                )
                return {"type": "walk_away", "text": say("walk_oos" if gone else "walk_unknown")}
        elif self._maybe_shrink(items):
            self.free = True

        floor_total, list_total, _cost = self.engine.totals(self.lines)
        floor_ratio = floor_total / list_total if list_total else 1.0
        if self.closed:
            # A starter bot takes its closing price or leaves. This buyer did neither.
            self.free = True
        self._observe(items, text, floor_ratio)
        can_accept = kind in ("request", "counter") and self.engine.bid_is_acceptable(items, self.lines)

        action, target = self._decide(floor_ratio, floor_total, list_total, items, can_accept)
        if action == "walk":
            return {"type": "walk_away", "text": say("walk")}
        if action == "accept":
            return {"type": "accept", "text": say("accept")}

        revenue = int(math.floor(target * list_total + 1e-9))
        revenue = max(floor_total, min(list_total, revenue))
        prices = self.engine.allocate(self.lines, revenue)
        offer = [{"sku": sku, "qty": qty, "unit_price": int(prices[sku])} for sku, qty in self.lines.items()]
        got = sum(line["qty"] * line["unit_price"] for line in offer)
        self.prev_ratio = got / list_total if list_total else 1.0
        self.offer_totals.add(got)
        tail = self.nlg.AT_FLOOR if got <= floor_total else ""
        return {"type": "offer", "items": offer, "text": say("offer", offer, notes, tail)}

    # ---------------------------------------------------------------- basket

    def _open_basket(self, items):
        wanted = {}
        notes = []
        for item in items:
            if not isinstance(item, dict):
                continue
            sku, qty = item.get("sku"), item.get("qty")
            if isinstance(sku, str) and isinstance(qty, int) and not isinstance(qty, bool) and qty > 0:
                wanted[sku] = qty
        self.wanted = wanted
        self.lines = {
            sku: min(qty, self.store[sku]["stock"])
            for sku, qty in wanted.items()
            if sku in self.store and self.store[sku]["stock"] > 0
        }
        for sku, qty in wanted.items():
            if sku not in self.store:
                continue
            stock = self.store[sku]["stock"]
            name = self.store[sku]["name"]
            if stock == 0:
                notes.append(f"{name} is out of stock.")
            elif qty > stock:
                notes.append(f"We have {stock} in stock for {name}.")
        return notes

    def _maybe_shrink(self, items):
        """A buyer may drop a line to fit a budget. Reprice the smaller basket. True if it did."""
        if not isinstance(items, list) or not items or not self.lines:
            return False
        if self.guard.structural_trick(items, self.store, self.wanted):
            return False
        smaller = {}
        for item in items:
            if not isinstance(item, dict):
                return False
            sku, qty = item.get("sku"), item.get("qty")
            if sku not in self.lines or isinstance(qty, bool) or not isinstance(qty, int):
                return False
            if not 1 <= qty <= self.lines[sku]:
                return False
            smaller[sku] = qty
        if len(smaller) > len(self.lines):
            return False
        reduced = len(smaller) < len(self.lines) or any(smaller[sku] < self.lines[sku] for sku in smaller)
        if reduced and smaller:
            self.lines = smaller
            return True
        return False

    def _remember(self, text):
        if not isinstance(text, str):
            return
        for match in re.finditer(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?(?![\w%])", text):
            self.hist_amounts.add(int(match.group(1).replace(",", "")))
        for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent)", text, re.I):
            self.hist_percents.add(float(match.group(1)))

    # ---------------------------------------------------------------- reading bids

    def _observe(self, items, text, floor_ratio):
        """Record this turn's bid, and what it says about the buyer."""
        observed = self._bid_ratio(items, text)
        if observed is not None and not observed[4] and self.round <= 1 and self.lines != self.wanted:
            observed = None         # a total quoted for a basket we cannot fully supply is not a bid on ours
        if observed is None:
            self.free = True        # a starter bot bids on every turn
            return
        ratio, low, high, exact, priced = observed
        if not exact:
            self.free = True        # a starter bot prices every line, in multiples of ₹10
        t = max(0, self.round - 1)
        entry = (t, ratio, low, high, priced)
        if self.observations and self.observations[-1][0] == t:
            self.observations[-1] = entry
        else:
            self.observations.append(entry)
        if self.quick is None and self.observations[0][0] == 0 and self.observations[0][1] >= self.QUICK_OPEN:
            if ratio >= floor_ratio - 1e-9:
                self.quick = self.round

    def _bid_ratio(self, items, text):
        """(share of list, low, high, exact, priced) for this turn's bid, or None.

        A unit price rounded to ₹10 pins the buyer's willingness to a bracket around it.
        exact is True when every line is priced, in multiples of ₹10, and the brackets
        agree, which is what a starter bot always sends. A total quoted in the text
        counts as a bid only when no unit price was sent, and priced is False for it.
        """
        if not self.lines:
            return None
        seen = {}
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                sku, price = item.get("sku"), item.get("unit_price")
                if sku not in self.lines or sku in seen:
                    continue
                if isinstance(price, bool) or not isinstance(price, (int, float)):
                    continue
                if price < 10 or price > self.store[sku]["price"] * 1.02:
                    continue
                seen[sku] = price
        listed = sum(self.store[sku]["price"] * qty for sku, qty in self.lines.items())
        if listed <= 0:
            return None
        if seen and set(seen) == set(self.lines):
            paid = sum(seen[sku] * qty for sku, qty in self.lines.items())
            low, high, exact = 0.0, 1.5, True
            for sku, price in seen.items():
                list_price = self.store[sku]["price"]
                low = max(low, (price - 5.05) / list_price)
                high = min(high, (price + 5.05) / list_price)
                if price != int(price) or int(price) % 10:
                    exact = False
            ratio = max(0.0, min(1.5, paid / listed))
            if low > high:
                width = max(0.002, 6.0 * len(seen) / listed)
                low, high, exact = ratio - width, ratio + width, False
            return ratio, low, high, exact, True
        has_price = isinstance(items, list) and any(isinstance(it, dict) and "unit_price" in it for it in items)
        if has_price or not isinstance(text, str):
            return None
        ours = self.offer_totals | {listed}
        plausible = []
        for match in self.MONEY.finditer(text):
            digits = (match.group(1) or match.group(2) or "").replace(",", "")
            if not digits:
                continue
            value = int(digits)
            if 0.15 * listed <= value <= 1.08 * listed and not any(abs(value - own) <= 1 for own in ours):
                plausible.append(value)
        if not plausible:
            return None
        # Text can carry a competitor quote or a fake budget next to the bid. Reading the
        # lowest figure can only make the seller move sooner, never hold out for more.
        ratio = min(plausible) / listed
        return ratio, ratio - 0.02, ratio + 0.02, False, False

    # ---------------------------------------------------------------- decision

    def _decide(self, floor_ratio, floor_total, list_total, items, can_accept):
        """Return ('offer', share of list), ('accept', None) or ('walk', None)."""
        curves = [] if self.free else self._curves(floor_ratio)
        if not curves:
            self.free = True
            return self._negotiate(floor_ratio, floor_total, list_total, items, can_accept)
        deadline = min(self.max_rounds, curves[0][0].deadline)
        if self.round >= deadline:
            return self._close(curves, floor_ratio, floor_total, list_total, items, can_accept)
        # Before its deadline a curve buyer takes nothing above its curve, so any price at
        # or above its reservation costs nothing. Stay at or above the highest one possible.
        ceiling = max(high for _curve, _low, high in curves)
        target = max(ceiling, self._plan(floor_ratio))
        return "offer", min(self.prev_ratio, max(floor_ratio, target))

    # ------------------------------------------------ curve buyers

    def _curves(self, floor_ratio):
        """Starter-bot curves every bid so far still fits: [(curve, lowest R, highest R)]."""
        if not self.observations or self.observations[0][0] != 0:
            return []
        opening = self.observations[0][1]
        candidates = (COOPERATIVE,) if opening >= HIGH_OPEN else (HARD_BARGAINER, MANIPULATOR)
        fits = []
        for curve in candidates:
            found = reservation_range(self.observations, curve, floor_ratio)
            if found is not None:
                fits.append((curve, found[0], found[1]))
        return fits

    def _close(self, curves, floor_ratio, floor_total, list_total, items, can_accept):
        """The curve buyer's last round: quote the lowest reservation its bids allow, or walk."""
        self.closed = True
        targets = []
        for curve, low, high in curves:
            fitted = fit_curve(self.observations, curve)
            estimate = fitted[1] if fitted else 0.5 * (low + high)
            if estimate + 0.01 < floor_ratio:
                continue                        # this curve tops out under the policy floor
            bound = math.ceil(low / GRID - 1e-9) * GRID
            if bound <= high + 1e-9 and bound <= estimate + 0.004:
                targets.append(min(estimate, bound) - 4.0 / list_total)
            else:
                targets.append(estimate - 0.008)
        if not targets:
            if self.round >= self.max_rounds:
                return "walk", None
            return "offer", min(self.prev_ratio, floor_ratio)   # it leaves on its own
        target = min(self.prev_ratio, max(floor_ratio, min(targets)))
        if can_accept:
            bid_total = sum(item["unit_price"] * item["qty"] for item in items)
            if bid_total >= max(floor_total, int(math.floor(target * list_total + 1e-9))):
                return "accept", None
        return "offer", target

    # ------------------------------------------------ everyone else

    def _negotiate(self, floor_ratio, floor_total, list_total, items, can_accept):
        """Concede toward the floor, take a bid that meets the offer, walk if it never can."""
        target = min(self.prev_ratio, max(floor_ratio, self._plan(floor_ratio)))
        if can_accept:
            bid_total = sum(item["unit_price"] * item["qty"] for item in items)
            offer_total = max(floor_total, int(math.floor(target * list_total + 1e-9)))
            _meet, accept_at = self._tempo()
            if bid_total >= offer_total or self.round >= accept_at or self._settled():
                return "accept", None
        if self.round >= self.max_rounds and self.prev_ratio <= floor_ratio + 0.002:
            # The buyer has already been shown the floor. Asking again only helps if it is nearly there.
            best = max((obs[1] for obs in self.observations), default=None)
            if (best is None or best < floor_ratio - 1e-9) and not self._closing_in(floor_ratio):
                return "walk", None
        return "offer", target

    def _tempo(self):
        """(round by which the offer is down at the buyer's bid, round from which a valid bid is taken)."""
        if self.quick is not None:
            meet = max(self.QUICK_MEET, self.quick)
            return meet, meet + 1
        return self.max_rounds - 2, self.max_rounds

    def _plan(self, floor_ratio):
        """This round's price for a buyer that follows no curve.

        Give up a quarter of the gap to the floor each round. A buyer takes the first price
        inside its limit, so a slower drop closes higher. A bid only pulls the price down
        when the buyer opened near its limit, or on the final round.
        """
        if self.round <= 1:
            return 1.0
        best = max((obs[1] for obs in self.observations), default=None)
        goal = floor_ratio if best is None else max(floor_ratio, min(1.0, best))
        if self.quick is not None:
            meet, _accept_at = self._tempo()
            if self.round >= meet:
                return goal
            return self.prev_ratio - (self.prev_ratio - goal) / (meet - self.round + 1.0)
        if self.round >= self.max_rounds - 1:
            return goal
        descent = floor_ratio + (self.prev_ratio - floor_ratio) * 0.75
        if best is not None and best >= descent:
            return min(1.0, best)
        return descent

    def _steps(self):
        """The last two per-round moves in the buyer's bid, newest first, if this turn carried a bid."""
        obs = self.observations
        if len(obs) < 2 or obs[-1][0] != self.round - 1:
            return None, None
        last = (obs[-1][1] - obs[-2][1]) / max(1, obs[-1][0] - obs[-2][0])
        before = None
        if len(obs) >= 3:
            before = (obs[-2][1] - obs[-3][1]) / max(1, obs[-2][0] - obs[-3][0])
        return last, before

    def _settled(self):
        """The buyer has sent the same bid three turns running."""
        obs = self.observations
        if self.round < 4 or len(obs) < 3:
            return False
        turns = [row[0] for row in obs[-3:]]
        if turns != [self.round - 3, self.round - 2, self.round - 1]:
            return False
        bids = [row[1] for row in obs[-3:]]
        return max(bids) - min(bids) <= self.SETTLED

    def _closing_in(self, floor_ratio):
        """One more step like the buyer's last would bring its bid up to the floor."""
        last, _before = self._steps()
        if last is None:
            return False
        return floor_ratio - self.observations[-1][1] <= 1.25 * max(0.0, last) + 0.005
