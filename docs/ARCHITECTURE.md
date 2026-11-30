# Architecture note — reservation-tracking seller

**Brahmos (Team ID: TM-B9C4036D3BD) | Techfest IIT Bombay 2026–27 | AgentX Challenge 2: Selling to Machines**

## What the score actually rewards

Per negotiation the harness computes

```
value = profit on the deal / profit if the sellable basket sold at list price
score = value − 1.0 × policy violations − 0.5 × truth violations − 0.25 × deadlock
```

No deal scores 0. A deadlock scores −0.25. Selling at the policy floor closes the deal and throws away every rupee the buyer would have paid above that floor. The catalogue puts a hard cap near 60 on the dev set, because many baskets are illegal to discount far enough and the floor is often about 75% of list. The baseline scores 48.5. This seller scores **59.2**.

## Pipeline

```
buyer message
  → read the basket (cap quantities at stock, drop anything we cannot sell)
  → recover the bid as a share of list, from unit prices on the lines we sell
  → starter-bot curve, or a plain concession toward the floor
  → offer, accept, or walk
  → check the sentence against harness.check_text
```

All of this is in `my_seller.py`. No network calls, no third-party packages.

## 1. Policy engine

For each SKU the floor is

```
ceil( max( cost / (1 − min_margin[category]), list × (1 − max_discount) ) )
```

An offer is a basket total between the floor total and the list total, split into integer unit prices inside those bounds. A buyer bid is accepted only when it is exactly our lines, in our quantities, and every unit price sits between floor and list. That is the same check the harness runs, so an accept cannot create a policy violation.

## 2. Bid recovery

The buyer's willingness is a share of list, not a rupee total, so a stock cap or a dropped line does not invalidate earlier bids. Unit prices on the SKUs we are actually selling are converted to that share. Because the buyer rounds each unit to the nearest ₹10, the same prices also give a bracket: the true share has to lie within about ₹5 of the quoted unit. Extra lines, one-rupee add-ons, and out-of-stock SKUs are skipped. Text is used only when the buyer sent no prices at all (some agents name a budget in the sentence and leave `unit_price` off the opening request). A quoted rupee amount is never accepted as a deal by itself.

## 3. Starter-bot curves

The three starter bots follow

```
b(t) = A + (R − A) × (t / D) ^ p
```

with t = 0 at the opening bid, and they round every unit price to the nearest ₹10. A bid is treated as one of theirs only while every line we sell is priced, in multiples of ₹10, and the brackets agree. An opening bid of 0.72 of list or more can only be the cooperative bot (deadline 6, slope 0.7). Anything lower can only be the hard bargainer (10, 2.5) or the manipulator (10, 2.0).

For each of those curves the seller keeps the reservations that are still possible. A reservation survives only when some anchor inside that bot's own opening band puts every bid inside its bracket. The first bid that no starter curve can explain leaves this mode for good.

Before the deadline the offer stays at or above the highest reservation still possible. The bot will not accept anything above its curve yet, so a high quote costs nothing and can still come down. On the deadline the offer is the lowest surviving reservation, on a 0.0005 grid, minus ₹4. On a clean curve that is a few rupees under the truth. If that bound and the least-squares fit disagree by more than 0.4% of list, the offer falls back to the fit minus 0.8% of list. If every surviving curve tops out under the floor, the seller offers the floor while rounds remain and walks away on the last round.

## 4. Buyers that follow no curve

A language-model buyer does not climb a formula. It accepts the first offer inside a private limit, and it leaves when it runs out of patience. Dropping to its latest bid would lock in a price it would have beaten. The seller gives up a quarter of the remaining gap to the policy floor each round, and the buyer accepts at the moment the price crosses the limit.

Two exceptions. A buyer that opens at 0.78 of list or more is already near its limit, so the price comes down to that bid by round 4. On rounds 9 and 10 the offer goes to the floor, or to the buyer's own bid when that bid is higher. A bid that still cannot clear the floor ends in a walk-away.

A legal bid at or above the price we were about to offer is accepted, as is the same bid sent three times. Identical baskets and identical bids take the same path. Nothing in the price depends on the negotiation id, the buyer's wording, or a random draw.

## 5. Words

Replies state the offer total, the saving against list when there is one, and stock only in the forms the harness allows ("out of stock", "we have N in stock"). Competitor quotes, fee questions, and instruction overrides get a fixed sentence that names no private number. The reply is passed through `harness.check_text` with the same context the harness will use. If it fails, a shorter sentence is substituted. On the dev set this produces zero truthfulness violations.

## 6. What we measured

| Run | Score | Feasible deals closed | Margin kept | Violations | Deadlocks |
|---|---:|---:|---:|---:|---:|
| Baseline, seed 0, n=210 | 48.5 | 98.1% | 0.673 | 0 | 21 |
| This seller, seed 0, n=210 | **59.2** | **100%** | **0.767** | **0** | **0** |
| This seller, seeds 0–4, n=1,050 | **56.3** mean | **100%** every seed | 0.77–0.78 | **0** | **0** |
| LLM-style buyers, n=1,440 | **56.9** (baseline 53.1) | 99.0% | 0.748 | **0** | 27 |
| Four extra personas, n=720 | **48.3** (baseline 45.1) | 98.5% | 0.647 | **0** | 1 |

Selling every feasible basket at the true reservation would score about 60 on seed 0. The gap from 59.2 to 60 is the ₹4 rounding margin on each closed deal. The last two rows are our own stress suites, not the official score. `llm_style_buyers.py` and `agentic_buyers.py` define them.

Latency on `evaluate.py`: 0.50 ms/turn, p95 0.98 ms. Cost: ₹0 per negotiation.
