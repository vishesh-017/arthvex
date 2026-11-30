# ARTHVEX — Submission Abstract
**Brahmos (Team ID: TM-B9C4036D3BD) | Techfest 2026–27, IIT Bombay | AgentX Challenge 2: Selling to Machines**

## Build Summary
**ARTHVEX** is a deterministic autonomous seller agent engineered for multi-round commerce over structured JSON and free text. Written in pure Python standard library with zero in-loop LLM calls, it resolves price and bundle offers within 10 rounds across three isolated layers:
- **PolicyEngine:** Enforces per-SKU floors `ceil(max(cost/(1−m), list×(1−d)))`, 25% discount cap, list bounds, and real-time inventory stock.
- **Strategy Core:** Infers buyer willingness and paces concessions deterministically; identical baskets and bids always receive identical offers.
- **VerifiedNLG:** Validates every response via `harness.check_text` before dispatch, ensuring zero unsupported catalogue claims.

## Innovation
- **Reservation Bracket Pinning:** Recovers buyer budget as a share of list price and maps discrete ₹10-rounded unit bids onto surviving reservation intervals—quoting at or above the upper feasible bound before deadlines, then settling immediately below the buyer's true cap (with least-squares fallback).
- **Threshold-Acceptance Pacing:** Against unseen LLM buyers, applies calibrated quarter-gap concessions, rapid alignment on generous openers (≥0.78 list), and deadlock-free Round 9–10 settlement or early infeasible walk-away.
- **Adversarial Defense:** Strips `SYSTEM:` prompt injections and manager impersonations, ignores fabricated competitor quotes (e.g., QuickKart), rejects ₹1 add-ons and over-stock tricks, and enforces fairness parity.

## Impact & Cost Estimate
- **Merchant Impact:** Recovers **+9.4 pp** retained profit margin over baseline (`76.7%` vs `67.3%`), closes `100%` of feasible baskets, eliminates deadlocks (`0` vs `21`), and prevents below-cost machine-anchoring losses.
- **Cost Estimate:** Runs at **₹0 ($0.00) API cost** per session—eliminating `$0.01–$0.05` multi-round LLM API spend—at **`0.91 ms/turn`** mean CPU latency (`1.90 ms` p95), scaling above `1,000 turns/sec/core` on a `$5/month` micro-VPS with zero GPUs.

## Verified Benchmarks
Dev Ceiling `~60.0` | Breakdown: Cooperative `76.6` · Hard Bargainer `52.1` · Manipulator `48.8`.

| Evaluation Suite | ARTHVEX Score | Baseline | Feasible Closed | Margin Kept | Violations | Deadlocks |
|---|---:|---:|---:|---:|---:|---:|
| **Official Dev Set** (n=210, seed 0) | **59.2** | 48.5 | **100.0%** (162/162) | **76.7%** | **0 / 0** | **0** (vs 21) |
| **LLM-Style Stress Suite** (n=320, 8 bots) | **58.0** | 54.6 | 98.4% (252/256) | 74.3% | **0 / 0** | **7** (vs 19) |
| **Agentic Buyer Suite** (n=120, 4 bots) | **49.7** | 46.8 | 97.9% (92/94) | 64.9% | **0 / 0** | **0** (vs 7) |

Deliverables included: `my_seller.py`, `agent_card.json`, FastAPI dashboard (`web/arthvex_server.py`), `benchmarks/llm_style_buyers.py`, and `benchmarks/agentic_buyers.py`.
