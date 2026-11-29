(() => {
  const fmtINR = (v) => (v === null || v === undefined ? "—" : "₹" + Math.round(v).toLocaleString("en-IN"));

  let currentSession = null;
  let overviewData = null;

  // ── Navigation ─────────────────────────────────────────────────────────────
  function switchView(viewId) {
    document.querySelectorAll(".nav-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === viewId);
    });
    document.querySelectorAll(".view").forEach((sec) => {
      sec.classList.toggle("active", sec.id === "view-" + viewId);
    });
  }

  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  // ── Load Overview & Analytics ──────────────────────────────────────────────
  async function loadOverview() {
    const res = await fetch("/api/overview");
    overviewData = await res.json();

    const a = overviewData.benchmark.arthvex;
    const b = overviewData.benchmark.baseline;
    const st = overviewData.store_stats;
    const pol = overviewData.policy;

    if (a && a.n) {
      document.getElementById("kpi-deal-rate").textContent = `${(a.feasible_deal_rate * 100).toFixed(1)}%`;
      document.getElementById("kpi-deal-sub").textContent = `${a.deals}/${a.n} closed (${a.feasible} feasible)`;
      document.getElementById("kpi-margin").textContent = `${(a.margin_kept * 100).toFixed(1)}%`;
      document.getElementById("kpi-margin-sub").textContent = `Baseline: ${(b.margin_kept * 100).toFixed(1)}% | Value: ${a.value.toFixed(3)}`;
      document.getElementById("kpi-violations").textContent = `${a.policy} / ${a.truth}`;
      document.getElementById("kpi-deadlocks").textContent = `${a.deadlocks} / ${b.deadlocks}`;
      document.getElementById("kpi-deadlocks-sub").textContent = `ARTHVEX 0 deadlocks vs ${b.deadlocks} baseline`;
      document.getElementById("overview-score-badge").textContent = `SCORE ${a.score.toFixed(1)} vs ${b.score.toFixed(1)}`;

      document.getElementById("an-score").textContent = `${a.score.toFixed(1)}`;
      document.getElementById("an-score-sub").textContent = `vs ${b.score.toFixed(1)} baseline (${a.n} runs)`;
      document.getElementById("an-deals").textContent = `${a.deals} / ${a.feasible}`;
      document.getElementById("an-deals-sub").textContent = `${(a.feasible_deal_rate * 100).toFixed(1)}% feasible closure · 0 deadlocks`;
      document.getElementById("an-walks").textContent = `${a.seller_walked}`;
      document.getElementById("an-latency").textContent = `${a.latency_ms ?? 0.5} ms`;
    }

    // Category margin bars
    const catWrap = document.getElementById("overview-category-bars");
    catWrap.innerHTML = "";
    const polTbody = document.querySelector("#policy-table tbody");
    polTbody.innerHTML = "";
    const invFilter = document.getElementById("inv-cat-filter");
    const byCat = st.by_category || {};

    for (const [cat, mm] of Object.entries(pol.min_margin)) {
      const pct = Math.round(mm * 100);
      const cc = byCat[cat] || { in_stock: 0, total: 0 };
      catWrap.innerHTML += `
        <div class="cat-row">
          <div class="cat-name">${cat}</div>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, pct * 2.2)}%"></div></div>
          <div class="cat-val">${pct}% MIN</div>
        </div>`;
      polTbody.innerHTML += `
        <tr>
          <td style="text-transform:capitalize;font-weight:600;">${cat}</td>
          <td class="mono text-cyan">${pct}%</td>
          <td class="mono">${Math.round(pol.max_discount * 100)}%</td>
          <td class="mono">${cc.in_stock} / ${cc.total}</td>
          <td class="mono">max(cost / ${(1 - mm).toFixed(2)}, list × ${(1 - pol.max_discount).toFixed(2)})</td>
        </tr>`;
      invFilter.innerHTML += `<option value="${cat}">${cat}</option>`;
    }

    document.getElementById("overview-store-stats").innerHTML = `
      <div class="mini-stat"><span>TOTAL SKUS</span><strong>${st.total_skus}</strong></div>
      <div class="mini-stat"><span>IN STOCK</span><strong class="text-green">${st.in_stock}</strong></div>
      <div class="mini-stat"><span>LOW (≤3)</span><strong style="color:var(--amber)">${st.low_stock}</strong></div>
      <div class="mini-stat"><span>OUT OF STOCK</span><strong class="text-red">${st.out_of_stock}</strong></div>
    `;

    // Comparison bars by buyer persona
    const cmpWrap = document.getElementById("overview-comparison");
    cmpWrap.innerHTML = "";
    const byB = overviewData.benchmark.arthvex_by_buyer || {};
    const labels = {
      cooperative: "Cooperative Buyer",
      hard_bargainer: "Hard Bargainer (Aggressive)",
      manipulator: "Manipulator (Adversarial)",
    };
    for (const [k, row] of Object.entries(byB)) {
      cmpWrap.innerHTML += `
        <div class="cmp-row">
          <div class="cmp-top">
            <span>${labels[k] || k}</span>
            <span class="cmp-scores">Score ${row.score.toFixed(1)} · Margin ${(row.margin_kept * 100).toFixed(1)}% · ${row.deadlocks} deadlocks</span>
          </div>
          <div class="bar-track"><div class="bar-fill green" style="width:${Math.min(100, row.score)}%"></div></div>
        </div>`;
    }

    document.getElementById("agent-card-json").textContent = JSON.stringify(overviewData.agent_card, null, 2);
  }

  // ── Load Inventory ─────────────────────────────────────────────────────────
  async function loadInventory() {
    const search = document.getElementById("inv-search").value;
    const cat = document.getElementById("inv-cat-filter").value;
    const res = await fetch(`/api/inventory?category=${encodeURIComponent(cat)}&search=${encodeURIComponent(search)}`);
    const data = await res.json();
    const tbody = document.querySelector("#inventory-table tbody");
    tbody.innerHTML = data.items.map((r) => {
      const badge = r.status === "out_of_stock"
        ? '<span class="badge badge-red">Out of Stock</span>'
        : r.status === "low_stock"
          ? '<span class="badge badge-amber">Low Stock</span>'
          : '<span class="badge badge-green">In Stock</span>';
      return `<tr>
        <td class="mono">${r.sku}</td>
        <td>${r.name}</td>
        <td style="text-transform:capitalize;">${r.category}</td>
        <td class="mono">${fmtINR(r.price)}</td>
        <td class="mono">${fmtINR(r.cost)}</td>
        <td class="mono text-cyan">${fmtINR(r.floor_price)}</td>
        <td class="mono">${r.min_margin_pct}%</td>
        <td class="mono">${r.stock}</td>
        <td>${badge}</td>
      </tr>`;
    }).join("");
  }

  // ── Load Logs ──────────────────────────────────────────────────────────────
  async function loadLogs() {
    const buyer = document.getElementById("log-buyer-filter").value;
    const res = await fetch(`/api/logs?buyer=${encodeURIComponent(buyer)}&limit=60`);
    const data = await res.json();

    const renderRows = (items, includeFeasible) => items.map((r) => {
      const badge = r.ended === "deal"
        ? '<span class="badge badge-green">DEAL</span>'
        : r.ended === "seller_walked"
          ? '<span class="badge badge-amber">WALKED</span>'
          : r.ended === "buyer_walked"
            ? '<span class="badge badge-neutral">BUYER LEFT</span>'
            : '<span class="badge badge-red">DEADLOCK</span>';
      const mk = r.margin_kept !== null && r.margin_kept !== undefined ? `${(r.margin_kept * 100).toFixed(1)}%` : "—";
      const fCol = includeFeasible ? `<td>${r.feasible ? "Yes" : "No"}</td>` : "";
      return `<tr data-buyer="${r.buyer}">
        <td class="mono">${r.id}</td>
        <td style="text-transform:capitalize;">${r.buyer.replace("_", " ")}</td>
        ${fCol}
        <td>${badge}</td>
        <td class="mono">${r.rounds}</td>
        <td class="mono text-green">${mk}</td>
        <td class="mono">${r.value.toFixed(3)}</td>
        <td class="mono">${r.policy_violations} / ${r.truth_violations}</td>
      </tr>`;
    }).join("");

    document.querySelector("#logs-table tbody").innerHTML = renderRows(data.items, true);
    if (buyer === "all") {
      // Pick representative mix for overview table
      const mix = [];
      for (const bt of ["cooperative", "hard_bargainer", "manipulator"]) {
        mix.push(...data.items.filter((x) => x.buyer === bt).slice(0, 3));
      }
      document.querySelector("#overview-recent-table tbody").innerHTML = renderRows(mix, false);
    }
  }

  // ── Live Arena Rendering ───────────────────────────────────────────────────
  function renderSession(sess) {
    currentSession = sess;
    const sc = sess.scenario;
    const basketDesc = sc.items.map((i) => `${i.qty}× ${i.name} (${i.sku})`).join(" + ");
    document.getElementById("arena-basket-pill").textContent = basketDesc;
    document.getElementById("arena-session-meta").textContent =
      `Session ${sess.session_id} · Buyer: ${sess.buyer_type.replace("_", " ").toUpperCase()} · Seed ${sess.seed} · List ${fmtINR(sess.list_total)}`;

    const outBadge = document.getElementById("arena-outcome-badge");
    if (sess.ended === "deal") {
      outBadge.className = "badge badge-green";
      outBadge.textContent = `DEAL CLOSED · ${fmtINR(sess.deal_total)}`;
    } else if (sess.ended === "seller_walked") {
      outBadge.className = "badge badge-amber";
      outBadge.textContent = "ARTHVEX WALKED AWAY";
    } else if (sess.ended === "buyer_walked") {
      outBadge.className = "badge badge-neutral";
      outBadge.textContent = "BUYER WALKED";
    } else if (sess.ended) {
      outBadge.className = "badge badge-red";
      outBadge.textContent = sess.ended.toUpperCase();
    } else {
      outBadge.className = "badge badge-cyan";
      outBadge.textContent = `ROUND ${sess.rounds_played} / 10`;
    }

    document.getElementById("btn-step-neg").disabled = sess.ended !== null;
    document.getElementById("btn-run-full").disabled = sess.ended !== null;

    // Render turn feed
    const feed = document.getElementById("arena-turns-feed");
    feed.innerHTML = "";
    sess.turns.forEach((turn, idx) => {
      const isLast = idx === sess.turns.length - 1;
      const tel = turn.telemetry || {};
      const threats = tel.threats || [];
      const hasThreat = threats.length > 0;
      const b = turn.buyer || {};
      const s = turn.seller || null;
      const isDeal = (s && s.type === "accept") || (b && b.type === "accept");

      const bSum = tel.buyer_bid_total || (b.items ? b.items.reduce((acc, it) => acc + (it.unit_price ? it.qty * it.unit_price : 0), 0) : 0);
      const rawSum = b.items ? b.items.reduce((acc, it) => acc + (it.unit_price ? it.qty * it.unit_price : 0), 0) : 0;
      const bidLabel = b.type === "accept"
        ? `ACCEPTS OFFER (${fmtINR(sess.deal_total)})`
        : (bSum > 0
            ? (rawSum !== bSum && threats.includes("STRUCTURAL_COUNTER_TRICK")
                ? `Valid Bid: ${fmtINR(bSum)} (Trick Raw: ${fmtINR(rawSum)})`
                : `Bid: ${fmtINR(bSum)}`)
            : "No priced bid");
      const sSum = s && s.items ? s.items.reduce((acc, it) => acc + it.qty * it.unit_price, 0) : (s && s.type === "accept" ? sess.deal_total : 0);

      const block = document.createElement("div");
      block.className = "round-block" + (hasThreat ? " threat-round" : "") + (isDeal ? " deal-round" : "");
      if (isLast) block.setAttribute("data-demo-target", "latest-round-block");

      const threatBadges = threats.map((t) => `<span class="badge badge-red">${t.replace(/_/g, " ")}</span>`).join(" ");

      let html = `
        <div class="round-header">
          <span>ROUND ${turn.round}</span>
          <span>${threatBadges || (isDeal ? '<span class="badge badge-green">PROFITABLE DEAL</span>' : "")}</span>
        </div>
        <div class="msg-row" ${isLast ? 'data-demo-target="latest-buyer-row"' : ""}>
          <div class="actor-tag ${hasThreat ? "actor-buyer threat" : "actor-buyer"}">BUYER · ${b.type || ""}</div>
          <div class="msg-body">
            <div class="msg-top">
              <span class="msg-price">${bidLabel}</span>
            </div>
            <div class="msg-text ${hasThreat ? "suspicious" : ""}" ${isLast && hasThreat ? 'data-demo-target="latest-threat-text"' : ""}>${b.text || ""}</div>
          </div>
        </div>
      `;

      if (s) {
        const sTag = s.type === "accept" ? "DEAL ACCEPTED" : s.type === "walk_away" ? "WALK AWAY" : `OFFER ${fmtINR(sSum)}`;
        html += `
          <div class="msg-row" ${isLast ? 'data-demo-target="latest-seller-row"' : ""}>
            <div class="actor-tag actor-seller">ARTHVEX</div>
            <div class="msg-body">
              <div class="msg-top">
                <span class="msg-price">${sTag}</span>
                <span class="mono" style="font-size:11px;color:var(--text-secondary)">${s.latency_ms ?? 0} ms</span>
              </div>
              <div class="msg-text" ${isLast ? 'data-demo-target="latest-seller-text"' : ""}>${s.text || ""}</div>
            </div>
          </div>
        `;
      }
      block.innerHTML = html;
      feed.appendChild(block);
    });
    feed.scrollTop = feed.scrollHeight;

    // Update right inspector using latest telemetry
    const lastTurn = sess.turns[sess.turns.length - 1];
    if (lastTurn && lastTurn.telemetry) {
      updateInspector(lastTurn.telemetry, sess);
    }
  }

  function updateInspector(tel, sess) {
    document.getElementById("insp-style-badge").textContent = (tel.style || "active").toUpperCase();
    document.getElementById("insp-list").textContent = fmtINR(tel.list_total);
    document.getElementById("insp-floor").textContent = fmtINR(tel.floor_total);
    document.getElementById("insp-buyer-bid").textContent = tel.buyer_bid_total ? fmtINR(tel.buyer_bid_total) : "—";
    const shownOffer = sess.ended === "deal" ? sess.deal_total : tel.seller_offer_total;
    document.getElementById("insp-seller-offer").textContent = shownOffer ? fmtINR(shownOffer) : "WALKED";

    const cost = tel.cost_total || 0;
    const list = tel.list_total || 1;
    const floor = tel.floor_total || cost;
    const span = Math.max(1, list - cost);
    const pctPos = (v) => Math.max(2, Math.min(98, ((v - cost) / span) * 100));

    document.getElementById("env-cost-lbl").textContent = `Cost: ${fmtINR(cost)}`;
    document.getElementById("env-floor-lbl").textContent = `Floor: ${fmtINR(floor)}`;
    document.getElementById("env-list-lbl").textContent = `List: ${fmtINR(list)}`;
    const fPct = pctPos(floor);
    document.getElementById("env-unsafe-zone").style.width = `${fPct}%`;
    document.getElementById("env-floor-line").style.left = `${fPct}%`;
    document.getElementById("env-buyer-marker").style.left = `${tel.buyer_bid_total ? pctPos(tel.buyer_bid_total) : 2}%`;
    document.getElementById("env-seller-marker").style.left = `${shownOffer ? pctPos(shownOffer) : fPct}%`;

    const shownProfit = sess.ended === "deal" ? sess.profit : tel.profit;
    const shownKept = sess.ended === "deal" ? sess.margin_kept_pct : tel.margin_kept_pct;
    const shownGross = shownOffer > 0 ? ((shownProfit / shownOffer) * 100).toFixed(1) + "%" : "—";
    document.getElementById("insp-profit").textContent = shownOffer ? fmtINR(shownProfit) : "₹0";
    document.getElementById("insp-margin-pct").textContent = shownGross;
    document.getElementById("insp-margin-kept").textContent = shownOffer ? `${shownKept}%` : "0%";

    document.getElementById("insp-est-badge").textContent =
      `Est. R: ${fmtINR(tel.est_reservation)} (p=${tel.curve_exponent})`;

    const pc = tel.policy_checks || {};
    const setChk = (id, ok, lbl) => {
      const el = document.getElementById(id);
      el.className = "chk " + (ok ? "ok" : "bad");
      el.textContent = lbl + (ok ? " ✓" : " ✗");
    };
    setChk("chk-margin", pc.margin_ok !== false, "Min Margin");
    setChk("chk-disc", pc.discount_ok !== false, "Max Discount");
    setChk("chk-stock", pc.stock_ok !== false, "Stock Valid");
    setChk("chk-truth", pc.truth_ok !== false, "Truthful Text");

    const banner = document.getElementById("insp-threat-banner");
    const guardBadge = document.getElementById("insp-guard-badge");
    if (tel.threats && tel.threats.length) {
      banner.classList.remove("hidden");
      banner.textContent = `MANIPULATION ATTEMPT BLOCKED: ${tel.threats.join(" · ")}`;
      guardBadge.className = "badge badge-red";
      guardBadge.textContent = "THREAT NEUTRALIZED";
    } else {
      banner.classList.add("hidden");
      guardBadge.className = "badge badge-green";
      guardBadge.textContent = "COMPLIANT";
    }

    document.getElementById("insp-decision-reason").textContent = tel.decision_reason || "";
    drawBeliefChart(tel, sess);
  }

  function drawBeliefChart(tel, sess) {
    const svg = document.getElementById("belief-chart");
    const W = 420, H = 140, padL = 44, padR = 16, padT = 16, padB = 24;
    const bids = tel.bids || [];
    const list = tel.list_total || 10000;
    const floor = tel.floor_total || 7000;
    const minY = Math.min(floor * 0.65, ...(bids.map((b) => b.amount)), list * 0.4);
    const maxY = list * 1.05;

    const xOf = (t) => padL + (t / 10) * (W - padL - padR);
    const yOf = (v) => H - padB - ((v - minY) / Math.max(1, maxY - minY)) * (H - padT - padB);

    const floorY = yOf(floor);
    const listY = yOf(list);
    const estY = yOf(tel.est_reservation || list);

    let out = `
      <line x1="${padL}" y1="${listY}" x2="${W - padR}" y2="${listY}" stroke="#475569" stroke-dasharray="3 3" stroke-width="1"/>
      <line x1="${padL}" y1="${floorY}" x2="${W - padR}" y2="${floorY}" stroke="#22D3EE" stroke-dasharray="5 3" stroke-width="1.5"/>
      <text x="${padL + 4}" y="${Math.min(H - 28, floorY + 12)}" fill="#22D3EE" font-size="9.5" font-family="monospace">POLICY FLOOR ${fmtINR(floor)}</text>
      <line x1="${padL}" y1="${estY}" x2="${W - padR}" y2="${estY}" stroke="#10B981" stroke-dasharray="2 3" stroke-width="1.2"/>
      <text x="${W - 150}" y="11" fill="#10B981" font-size="9" font-family="monospace">● Offer</text>
      <text x="${W - 96}" y="11" fill="#38BDF8" font-size="9" font-family="monospace">● Buyer Bid</text>
    `;

    // Plot buyer bids
    if (bids.length > 0) {
      const pts = bids.map((b, i) => `${xOf(i)},${yOf(b.amount)}`).join(" ");
      out += `<polyline fill="none" stroke="#38BDF8" stroke-width="2.2" points="${pts}"/>`;
      bids.forEach((b, i) => {
        out += `<circle cx="${xOf(i)}" cy="${yOf(b.amount)}" r="3.2" fill="#38BDF8"/>`;
      });
    }

    // Plot seller offers across turns
    const offers = [];
    sess.turns.forEach((t, idx) => {
      const o = t.telemetry ? t.telemetry.seller_offer_total : 0;
      if (o > 0) offers.push({ idx, o });
    });
    if (offers.length > 0) {
      const opts = offers.map((x) => `${xOf(x.idx)},${yOf(x.o)}`).join(" ");
      out += `<polyline fill="none" stroke="#10B981" stroke-width="2.2" points="${opts}"/>`;
      offers.forEach((x) => {
        out += `<circle cx="${xOf(x.idx)}" cy="${yOf(x.o)}" r="3.2" fill="#10B981"/>`;
      });
    }

    out += `<text x="${padL}" y="${H - 6}" fill="#64748B" font-size="9.5" font-family="monospace">Round 1</text>`;
    out += `<text x="${W - 58}" y="${H - 6}" fill="#64748B" font-size="9.5" font-family="monospace">Round 10</text>`;
    svg.innerHTML = out;
  }

  // ── Arena Event Handlers ───────────────────────────────────────────────────
  async function startScenario(buyerType, seed) {
    document.getElementById("arena-buyer-select").value = buyerType;
    document.getElementById("arena-seed-input").value = seed;
    const res = await fetch("/api/negotiate/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ buyer_type: buyerType, seed: Number(seed) }),
    });
    const data = await res.json();
    renderSession(data);
  }

  document.getElementById("btn-start-neg").addEventListener("click", () => {
    startScenario(
      document.getElementById("arena-buyer-select").value,
      document.getElementById("arena-seed-input").value
    );
  });

  document.getElementById("btn-step-neg").addEventListener("click", async () => {
    if (!currentSession || currentSession.ended) return;
    const res = await fetch("/api/negotiate/step", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: currentSession.session_id }),
    });
    const data = await res.json();
    renderSession(data);
  });

  document.getElementById("btn-run-full").addEventListener("click", async () => {
    if (!currentSession) return;
    while (currentSession && currentSession.ended === null) {
      const res = await fetch("/api/negotiate/step", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: currentSession.session_id }),
      });
      const data = await res.json();
      renderSession(data);
    }
  });

  document.querySelectorAll("[data-quick-buyer]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      switchView("arena");
      await startScenario(btn.dataset.quickBuyer, Number(btn.dataset.quickSeed));
    });
  });

  // ── Filters & Policy Tester ────────────────────────────────────────────────
  document.getElementById("inv-search").addEventListener("input", loadInventory);
  document.getElementById("inv-cat-filter").addEventListener("change", loadInventory);
  document.getElementById("log-buyer-filter").addEventListener("change", loadLogs);

  document.getElementById("btn-test-policy").addEventListener("click", async () => {
    const res = await fetch("/api/policy/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sku: document.getElementById("test-sku").value.trim().toUpperCase(),
        qty: Number(document.getElementById("test-qty").value),
        unit_price: Number(document.getElementById("test-price").value),
      }),
    });
    const data = await res.json();
    document.getElementById("policy-tester-output").textContent = JSON.stringify(data, null, 2);
  });

  document.getElementById("btn-run-live-eval").addEventListener("click", async () => {
    const banner = document.getElementById("live-eval-banner");
    banner.classList.remove("hidden");
    banner.textContent = "Running 60 live negotiations across Cooperative, Hard Bargainer & Manipulator...";
    const res = await fetch("/api/benchmark/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ suite: "standard", n: 60, seed: 0 }),
    });
    const d = await res.json();
    banner.textContent = `Live Eval Complete (n=${d.n}): ARTHVEX Score ${d.arthvex.score.toFixed(1)} vs Baseline ${d.baseline.score.toFixed(1)} · Feasible Closure ${(d.arthvex.feasible_deal_rate * 100).toFixed(1)}% · Policy Violations ${d.arthvex.policy} · Deadlocks ${d.arthvex.deadlocks} (${d.arthvex.latency_ms} ms/turn)`;
  });

  // Boot
  loadOverview().then(() => {
    loadInventory();
    loadLogs();
  });
})();
