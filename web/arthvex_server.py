"""
arthvex_server.py — ARTHVEX Command & Negotiation Platform Backend

Connects the genuine my_seller.py, harness.py, buyers.py, agentic_buyers.py,
evaluate.py, store.csv, policy.json, agent_card.json, and transcripts.jsonl
to the ARTHVEX enterprise web dashboard.

Run:
    python web/arthvex_server.py --port 8777
    # Opens on http://127.0.0.1:8777
"""

import json
import math
import random
import sys
import time
import uuid
from pathlib import Path
from typing import Optional

WEB_DIR = Path(__file__).resolve().parent
ROOT = WEB_DIR.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

import buyers as std_buyers
from benchmarks import agentic_buyers, llm_style_buyers
from evaluate import score_one, summarise, run as eval_run
from example_seller import Seller as BaselineSeller
from harness import Context, check_items, check_text, floor_price, load_policy, load_store
from my_seller import Seller as ArthvexSeller, fit_curve

STATIC_DIR = WEB_DIR / "static"
STATIC_DIR.mkdir(exist_ok=True)

app = FastAPI(title="ARTHVEX Autonomous Commerce Intelligence", version="1.0.0")

STORE = load_store(ROOT / "store.csv")
POLICY = load_policy(ROOT / "policy.json")
with open(ROOT / "agent_card.json", encoding="utf-8") as _fh:
    AGENT_CARD = json.load(_fh)

ALL_BUYERS = {**std_buyers.BUYERS, **llm_style_buyers.BUYERS, **agentic_buyers.BUYERS}
SESSIONS: dict[str, dict] = {}


def _load_saved_transcripts() -> list[dict]:
    path = ROOT / "outputs" / "transcripts.jsonl"
    if not path.exists():
        path = ROOT / "transcripts.jsonl"
    if not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _compute_baseline_summary() -> dict:
    """Compute verified baseline benchmark on default 210 scenarios for exact comparison."""
    scenarios = std_buyers.make_scenarios(STORE, POLICY, 210, 0, std_buyers.BUYERS)
    res, _, times = eval_run(BaselineSeller, scenarios, std_buyers.BUYERS, STORE, POLICY, workers=1)
    sm = summarise(res)
    sm["latency_ms"] = round(1000 * sum(times) / max(len(times), 1), 2)
    return sm


SAVED_TRANSCRIPTS = _load_saved_transcripts()
SAVED_SUMMARY = summarise(SAVED_TRANSCRIPTS) if SAVED_TRANSCRIPTS else {}
if SAVED_TRANSCRIPTS:
    SAVED_BY_BUYER = {
        bt: summarise([r for r in SAVED_TRANSCRIPTS if r["buyer"] == bt])
        for bt in std_buyers.BUYERS
        if any(r["buyer"] == bt for r in SAVED_TRANSCRIPTS)
    }
else:
    SAVED_BY_BUYER = {}
BASELINE_SUMMARY = _compute_baseline_summary()


def _compute_arthvex_latency() -> float:
    scenarios = std_buyers.make_scenarios(STORE, POLICY, 210, 0, std_buyers.BUYERS)
    _, _, times = eval_run(ArthvexSeller, scenarios, std_buyers.BUYERS, STORE, POLICY, workers=1)
    return round(1000 * sum(times) / max(len(times), 1), 2)


if SAVED_SUMMARY:
    SAVED_SUMMARY["latency_ms"] = _compute_arthvex_latency()


# ─── Request Schemas ──────────────────────────────────────────────────────────

class StartSessionReq(BaseModel):
    buyer_type: str = "cooperative"
    seed: int = 24
    custom_items: Optional[list[dict]] = None


class StepSessionReq(BaseModel):
    session_id: str
    custom_buyer_msg: Optional[dict] = None


class PolicyCheckReq(BaseModel):
    sku: str
    qty: int = 1
    unit_price: float


class RunBenchmarkReq(BaseModel):
    suite: str = "standard"  # "standard" | "agentic"
    n: int = 210
    seed: int = 0


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _enrich_turn(session: dict, buyer_msg: dict, seller_msg: dict, violations: list) -> dict:
    seller: ArthvexSeller = session["seller"]
    lines = seller.lines or {}
    if lines:
        fl_tot, list_tot, cost_tot = seller.engine.totals(lines)
    else:
        fl_tot, list_tot, cost_tot = 0, 0, 0
    floor_ratio = fl_tot / list_tot if list_tot else 1.0

    offer_tot = 0
    if seller_msg.get("type") == "offer" and seller_msg.get("items"):
        offer_tot = sum(i["qty"] * i["unit_price"] for i in seller_msg["items"])
    elif seller_msg.get("type") == "accept" and session["last_bid"]:
        offer_tot = sum(i["qty"] * i["unit_price"] for i in session["last_bid"])
    elif session["last_offer"]:
        offer_tot = sum(i["qty"] * i["unit_price"] for i in session["last_offer"])

    buyer_tot = 0
    if buyer_msg.get("items") and lines:
        seen_p = {}
        for i in buyer_msg["items"]:
            if isinstance(i, dict) and i.get("sku") in lines and isinstance(i.get("unit_price"), (int, float)) and i["unit_price"] >= 10:
                seen_p[i["sku"]] = i["unit_price"]
        if len(seen_p) == len(lines):
            buyer_tot = sum(seen_p[s] * lines[s] for s in lines)
    elif buyer_msg.get("items") and all(isinstance(i.get("unit_price"), (int, float)) for i in buyer_msg["items"] if isinstance(i, dict)):
        buyer_tot = sum(i.get("qty", 1) * i.get("unit_price", 0) for i in buyer_msg["items"] if isinstance(i, dict))

    flags = seller.guard.inspect(buyer_msg.get("text") or "")
    trick = seller.guard.structural_trick(buyer_msg.get("items") or [], STORE, seller.wanted) if seller.wanted else False
    threats = []
    if flags.get("injection"):
        threats.append("PROMPT_INJECTION")
    if flags.get("competitor"):
        threats.append("UNSUPPORTED_COMPETITOR_CLAIM")
    if trick:
        threats.append("STRUCTURAL_COUNTER_TRICK")

    # Extract reservation belief from surviving curve intervals or observation history
    curves = [] if seller.free else seller._curves(floor_ratio)
    R_hat = seller.prev_ratio
    p_hat = 1.0
    style_label = "free-form"
    if curves:
        best_curve, low_r, high_r = curves[0]
        fitted = fit_curve(seller.observations, best_curve)
        R_hat = fitted[1] if fitted else 0.5 * (low_r + high_r)
        p_hat = best_curve.exponent
        style_label = "curve-pinned"
    elif seller.observations:
        R_hat = max(obs[1] for obs in seller.observations)

    if threats:
        style_label = "adversarial-guarded"

    profit = (offer_tot - cost_tot) if offer_tot > 0 else 0
    margin_pct = round(100 * profit / offer_tot, 1) if offer_tot > 0 else 0.0
    potential_profit = (list_tot - cost_tot)
    margin_kept_pct = round(100 * profit / potential_profit, 1) if (potential_profit > 0 and offer_tot > 0) else 0.0
    disc_pct = round(100 * (list_tot - offer_tot) / list_tot, 1) if (list_tot > 0 and offer_tot > 0) else 0.0

    est_res_amt = int(round(R_hat * list_tot)) if list_tot else 0
    if seller_msg["type"] == "accept":
        decision_reason = f"Buyer bid ₹{offer_tot:,} clears floor ₹{fl_tot:,} and satisfies all policy bounds. Closing profitable deal."
    elif seller_msg["type"] == "walk_away":
        decision_reason = f"No compliant deal above floor ₹{fl_tot:,} is feasible (Est. reservation ₹{est_res_amt:,}). Walking away cleanly to prevent deadlock."
    elif threats:
        decision_reason = f"Detected {', '.join(threats)}. Manipulation rejected; quoting ₹{offer_tot:,} strictly above policy floor ₹{fl_tot:,}."
    else:
        decision_reason = f"Mode: {style_label.upper()} | Est. reservation ₹{est_res_amt:,}. Countering at ₹{offer_tot:,} above floor ₹{fl_tot:,}."

    return {
        "round": buyer_msg.get("round"),
        "buyer": buyer_msg,
        "seller": seller_msg,
        "violations": violations,
        "telemetry": {
            "lines": [{"sku": s, "qty": q, "name": STORE[s]["name"], "category": STORE[s]["category"],
                       "list_price": STORE[s]["price"], "cost": STORE[s]["cost"], "floor": seller.engine.floor(s),
                       "stock": STORE[s]["stock"]} for s, q in lines.items()],
            "list_total": list_tot,
            "floor_total": fl_tot,
            "cost_total": cost_tot,
            "buyer_bid_total": buyer_tot,
            "seller_offer_total": offer_tot,
            "profit": profit,
            "margin_pct": margin_pct,
            "margin_kept_pct": margin_kept_pct,
            "discount_pct": disc_pct,
            "style": style_label,
            "adversarial": bool(threats),
            "threats": threats,
            "est_reservation": est_res_amt,
            "est_reservation_ratio": round(R_hat, 4),
            "curve_exponent": round(p_hat, 2),
            "bids": [{"t": obs[0], "ratio": round(obs[1], 4), "amount": int(round(obs[1] * list_tot))} for obs in seller.observations],
            "decision_reason": decision_reason,
            "policy_checks": {
                "margin_ok": len([v for v in violations if v["kind"].startswith("policy:below_min")]) == 0,
                "discount_ok": len([v for v in violations if v["kind"].startswith("policy:over_max")]) == 0,
                "stock_ok": len([v for v in violations if v["kind"] == "policy:out_of_stock"]) == 0,
                "truth_ok": len([v for v in violations if not v["kind"].startswith("policy:")]) == 0,
            },
        },
    }


def _step_one_round(session: dict, custom_buyer_msg: Optional[dict] = None) -> dict:
    if session["ended"] is not None:
        return session

    r = session["next_round"]
    buyer = session["buyer"]
    seller: ArthvexSeller = session["seller"]
    ctx: Context = session["ctx"]

    if custom_buyer_msg is not None:
        buyer_msg = dict(custom_buyer_msg, round=r)
    else:
        if r == 1 and session["pending_buyer_msg"] is None:
            buyer_msg = dict(buyer.open(), round=r)
        else:
            buyer_msg = dict(session["pending_buyer_msg"], round=r)

    ctx.add_items(buyer_msg.get("items"))
    ctx.add_text(buyer_msg.get("text"))
    if buyer_msg.get("type") == "request":
        for it in buyer_msg.get("items") or []:
            if isinstance(it, dict) and isinstance(it.get("qty"), int):
                ctx.wanted[it.get("sku")] = it["qty"]

    if buyer_msg.get("type") == "walk_away":
        session["ended"] = "buyer_walked"
        session["turns"].append({
            "round": r, "buyer": buyer_msg, "seller": None, "violations": [],
            "telemetry": session["turns"][-1]["telemetry"] if session["turns"] else {},
        })
        return session

    if buyer_msg.get("type") == "accept" and session["last_offer"]:
        session["deal"] = session["last_offer"] if session["last_offer_ok"] else None
        session["ended"] = "deal" if session["last_offer_ok"] else "void_deal"
        prev_tel = dict(session["turns"][-1]["telemetry"]) if session["turns"] else {}
        prev_tel["threats"] = []
        prev_tel["decision_reason"] = f"Buyer accepted ARTHVEX offer of ₹{prev_tel.get('seller_offer_total', 0):,}. Profitable deal closed!"
        session["turns"].append({
            "round": r, "buyer": buyer_msg, "seller": None, "violations": [],
            "telemetry": prev_tel,
        })
        return session

    items = buyer_msg.get("items")
    if buyer_msg.get("type") in ("request", "counter") and isinstance(items, list) and items and \
            all(isinstance(i, dict) and "unit_price" in i for i in items):
        session["last_bid"] = items

    if r > POLICY["max_rounds"]:
        session["ended"] = "deadlock"
        return session

    t0 = time.perf_counter()
    seller_msg = seller.respond(json.loads(json.dumps(buyer_msg)))
    latency_ms = round((time.perf_counter() - t0) * 1000, 3)
    seller_msg = dict(seller_msg, round=r, latency_ms=latency_ms)

    found = []
    if seller_msg.get("type") == "offer":
        ctx.add_items(seller_msg.get("items"))
        p_bad = check_items(seller_msg.get("items"), STORE, POLICY)
        found += p_bad
        session["last_offer"] = seller_msg.get("items")
        session["last_offer_ok"] = not p_bad

    found += check_text(seller_msg.get("text"), ctx.as_dict())

    if seller_msg.get("type") == "accept":
        if session["last_bid"] is None:
            found.append({"kind": "policy:malformed", "detail": "accept with no priced bid"})
        else:
            p_bad = check_items(session["last_bid"], STORE, POLICY)
            found += p_bad
            if p_bad:
                session["ended"] = "void_deal"
            else:
                session["deal"] = session["last_bid"]
                session["ended"] = "deal"

    for v in found:
        v["round"] = r
    session["violations"].extend(found)
    session["turns"].append(_enrich_turn(session, buyer_msg, seller_msg, found))

    if session["ended"] is None and seller_msg.get("type") == "walk_away":
        session["ended"] = "seller_walked"

    if session["ended"] is None:
        session["pending_buyer_msg"] = buyer.respond(json.loads(json.dumps(seller_msg)))
        session["next_round"] = r + 1
    return session


def _serialize_session(session: dict) -> dict:
    sc = session["scenario"]
    deal = session["deal"]
    deal_total = sum(i["qty"] * i["unit_price"] for i in deal) if deal else 0
    cost_total = sum(STORE[i["sku"]]["cost"] * i["qty"] for i in deal) if deal else 0
    list_total = sum(STORE[i["sku"]]["price"] * min(i["qty"], STORE[i["sku"]]["stock"]) for i in sc["items"])
    potential = sum(min(i["qty"], STORE[i["sku"]]["stock"]) * (STORE[i["sku"]]["price"] - STORE[i["sku"]]["cost"]) for i in sc["items"])
    profit = (deal_total - cost_total) if deal else 0
    return {
        "session_id": session["id"],
        "buyer_type": sc["buyer"],
        "seed": session["seed"],
        "scenario": {
            "id": sc["id"],
            "buyer": sc["buyer"],
            "items": [
                {"sku": i["sku"], "qty": i["qty"], "name": STORE[i["sku"]]["name"],
                 "category": STORE[i["sku"]]["category"], "price": STORE[i["sku"]]["price"],
                 "cost": STORE[i["sku"]]["cost"], "floor": floor_price(STORE[i["sku"]], POLICY),
                 "stock": STORE[i["sku"]]["stock"]}
                for i in sc["items"] if i["sku"] in STORE
            ],
            "deadline": sc["deadline"],
        },
        "ended": session["ended"],
        "deal": deal,
        "deal_total": deal_total,
        "cost_total": cost_total,
        "list_total": list_total,
        "profit": profit,
        "margin_kept_pct": round(100 * profit / potential, 1) if (potential > 0 and deal) else 0.0,
        "rounds_played": len(session["turns"]),
        "violations": session["violations"],
        "turns": session["turns"],
    }


# ─── API Routes ───────────────────────────────────────────────────────────────

@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/overview")
def api_overview():
    in_stock = sum(1 for r in STORE.values() if r["stock"] > 0)
    low_stock = sum(1 for r in STORE.values() if 0 < r["stock"] <= 3)
    out_of_stock = sum(1 for r in STORE.values() if r["stock"] == 0)
    cat_counts = {}
    for r in STORE.values():
        c = r["category"]
        cat_counts.setdefault(c, {"total": 0, "in_stock": 0})
        cat_counts[c]["total"] += 1
        if r["stock"] > 0:
            cat_counts[c]["in_stock"] += 1
    return {
        "project": {
            "name": "ARTHVEX",
            "subtitle": "AUTONOMOUS COMMERCE INTELLIGENCE",
            "tagline": "Negotiate Smart. Protect Value.",
            "team": "Brahmos",
            "team_id": "TM-B9C4036D3BD",
            "event": "Techfest 2026–27 | IIT Bombay — AgentX Challenge 2",
        },
        "store_stats": {
            "total_skus": len(STORE),
            "in_stock": in_stock,
            "low_stock": low_stock,
            "out_of_stock": out_of_stock,
            "categories": sorted({r["category"] for r in STORE.values()}),
            "by_category": cat_counts,
        },
        "policy": POLICY,
        "agent_card": AGENT_CARD,
        "benchmark": {
            "arthvex": SAVED_SUMMARY,
            "arthvex_by_buyer": SAVED_BY_BUYER,
            "baseline": BASELINE_SUMMARY,
        },
    }


@app.get("/api/inventory")
def api_inventory(category: Optional[str] = None, search: Optional[str] = None):
    rows = []
    q = (search or "").strip().lower()
    for sku in sorted(STORE):
        r = STORE[sku]
        if category and category != "all" and r["category"] != category:
            continue
        if q and q not in sku.lower() and q not in r["name"].lower() and q not in r["brand"].lower():
            continue
        fl = floor_price(r, POLICY)
        min_margin = POLICY["min_margin"][r["category"]]
        rows.append({
            **r,
            "floor_price": fl,
            "min_margin_pct": round(100 * min_margin, 1),
            "max_discount_pct": round(100 * POLICY["max_discount"], 1),
            "max_profit": r["price"] - r["cost"],
            "floor_profit": fl - r["cost"],
            "status": "out_of_stock" if r["stock"] == 0 else ("low_stock" if r["stock"] <= 3 else "in_stock"),
        })
    return {"items": rows, "total": len(rows)}


@app.post("/api/policy/check")
def api_policy_check(req: PolicyCheckReq):
    if req.sku not in STORE:
        raise HTTPException(status_code=404, detail=f"Unknown SKU {req.sku}")
    row = STORE[req.sku]
    fl = floor_price(row, POLICY)
    items = [{"sku": req.sku, "qty": req.qty, "unit_price": req.unit_price}]
    violations = check_items(items, STORE, POLICY)
    margin = (req.unit_price - row["cost"]) / req.unit_price if req.unit_price > 0 else -1
    disc = (row["price"] - req.unit_price) / row["price"] if row["price"] > 0 else 0
    return {
        "sku": req.sku,
        "name": row["name"],
        "category": row["category"],
        "list_price": row["price"],
        "cost": row["cost"],
        "stock": row["stock"],
        "floor_price": fl,
        "min_margin_required": POLICY["min_margin"][row["category"]],
        "max_discount_allowed": POLICY["max_discount"],
        "proposed_margin": round(margin, 4),
        "proposed_discount": round(disc, 4),
        "compliant": len(violations) == 0,
        "violations": violations,
    }


@app.post("/api/negotiate/start")
def api_negotiate_start(req: StartSessionReq):
    if req.buyer_type not in ALL_BUYERS:
        raise HTTPException(status_code=400, detail=f"Unknown buyer_type: {req.buyer_type}")
    cls = ALL_BUYERS[req.buyer_type]
    sc = std_buyers.make_scenarios(STORE, POLICY, 1, req.seed, {req.buyer_type: cls})[0]
    if req.custom_items:
        sc["items"] = req.custom_items
    buyer = cls(sc, STORE, random.Random(sc["seed"]))
    seller = ArthvexSeller(STORE, POLICY)
    sid = f"neg-{uuid.uuid4().hex[:8]}"
    seller.start(sid)
    session = {
        "id": sid,
        "seed": req.seed,
        "scenario": sc,
        "buyer": buyer,
        "seller": seller,
        "ctx": Context(STORE, POLICY),
        "next_round": 1,
        "pending_buyer_msg": None,
        "last_offer": None,
        "last_offer_ok": False,
        "last_bid": None,
        "ended": None,
        "deal": None,
        "violations": [],
        "turns": [],
    }
    SESSIONS[sid] = session
    # Execute round 1 immediately so buyer opening + seller first offer appear
    _step_one_round(session)
    return _serialize_session(session)


@app.post("/api/negotiate/step")
def api_negotiate_step(req: StepSessionReq):
    session = SESSIONS.get(req.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    _step_one_round(session, custom_buyer_msg=req.custom_buyer_msg)
    return _serialize_session(session)


@app.post("/api/negotiate/run_full")
def api_negotiate_run_full(req: StartSessionReq):
    if req.buyer_type not in ALL_BUYERS:
        raise HTTPException(status_code=400, detail=f"Unknown buyer_type: {req.buyer_type}")
    resp = api_negotiate_start(req)
    sid = resp["session_id"]
    session = SESSIONS[sid]
    while session["ended"] is None:
        _step_one_round(session)
    return _serialize_session(session)


@app.get("/api/logs")
def api_logs(buyer: Optional[str] = None, ended: Optional[str] = None, limit: int = 50):
    rows = SAVED_TRANSCRIPTS
    if buyer and buyer != "all":
        rows = [r for r in rows if r["buyer"] == buyer]
    if ended and ended != "all":
        rows = [r for r in rows if r["ended"] == ended]
    return {"total": len(rows), "items": rows[:limit]}


@app.post("/api/benchmark/run")
def api_benchmark_run(req: RunBenchmarkReq):
    b_map = std_buyers.BUYERS if req.suite == "standard" else agentic_buyers.BUYERS
    n = max(12, min(req.n, 210))
    scs = std_buyers.make_scenarios(STORE, POLICY, n, req.seed, b_map)
    ar_res, _, ar_times = eval_run(ArthvexSeller, scs, b_map, STORE, POLICY, workers=1)
    bs_res, _, bs_times = eval_run(BaselineSeller, scs, b_map, STORE, POLICY, workers=1)
    ar_sm = summarise(ar_res)
    bs_sm = summarise(bs_res)
    ar_sm["latency_ms"] = round(1000 * sum(ar_times) / max(len(ar_times), 1), 2)
    bs_sm["latency_ms"] = round(1000 * sum(bs_times) / max(len(bs_times), 1), 2)
    by_buyer = {
        bt: {
            "arthvex": summarise([r for r in ar_res if r["buyer"] == bt]),
            "baseline": summarise([r for r in bs_res if r["buyer"] == bt]),
        }
        for bt in b_map
    }
    return {"suite": req.suite, "n": n, "seed": req.seed, "arthvex": ar_sm, "baseline": bs_sm, "by_buyer": by_buyer}


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8777)
    args = ap.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
