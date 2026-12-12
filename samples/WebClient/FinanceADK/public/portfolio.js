// portfolio.js — "Portfolio" view: risk-profile portfolio recommendation for an index.
// Calls POST /api/portfolio/recommend (pure Python, no LLM). renderRiskPortfolio()
// is also used by the chat view when the Portfolio agent calls recommend_portfolio.
import { multiLineChart, seriesColor } from "./charts.js";
import { loadNews } from "./news.js";
import { term } from "./glossary.js";
import { actionBar } from "./actions.js";

/** "+ watchlist" / "Open in Trends" for a result's holdings, largest first. */
function holdingsActions(r) {
  const syms = [...r.holdings].sort((a, b) => b.weight - a.weight).map((h) => h.symbol);
  return actionBar(syms, { ask: false, watchLabel: "Add holdings to watchlist",
    trendsLabel: syms.length > 8 ? "Open the largest 8 in Trends" : "Open in Trends" });
}

const TILE_TERMS = { "Annual return": "annual_return", Volatility: "volatility", "Sharpe ratio": "sharpe",
  Beta: "beta", "Max drawdown": "max_drawdown" };

const $ = (id) => document.getElementById(id);
const pct = (v, dp = 1) => (v == null ? "—" : `${(v * 100).toFixed(dp)}%`);
const num = (v, dp = 2) => (v == null ? "—" : v.toFixed(dp));

/** Chat prompt about THIS portfolio (its holdings and numbers), not a request to build a new one. */
export function discussPrompt(r) {
  const p = r.portfolio_stats || {};
  const holdings = r.holdings.map((h) => `${h.symbol} ${(h.weight * 100).toFixed(1)}%`).join(", ");
  const stats = [p.beta != null && `beta ${p.beta.toFixed(2)}`, p.annualized_volatility != null && `volatility ${pct(p.annualized_volatility)}`,
    p.sharpe_ratio != null && `Sharpe ${p.sharpe_ratio.toFixed(2)}`].filter(Boolean).join(", ");
  return `I have this ${r.risk_level}-risk ${r.display_name} portfolio (${r.period} look-back${stats ? `; ${stats}` : ""}): ` +
    `${holdings}. What are its main risks, and which holdings contribute most to them?`;
}

/** Full result card (header, stat tiles, back-test chart, holdings, checks). */
/** Chat prompt for an analysed (user-supplied) portfolio. */
export function analysePrompt(r) {
  const h = r.holdings.map((x) => `${x.symbol} ${(x.weight * 100).toFixed(1)}`).join(", ");
  return `Analyse my portfolio ${h} against the ${r.display_name} over ${r.period}. What are its main risks?`;
}

export function renderRiskPortfolio(r, { compact = false, download = null } = {}) {
  const root = document.createElement("div");
  root.className = "risk-portfolio";
  const status = r.review?.review_status || "—";
  const head = document.createElement("div");
  head.className = "report-head";
  head.innerHTML = `<div><h2></h2><p class="muted"></p></div><span class="review"></span>`;
  head.querySelector("h2").textContent = r.kind === "analysis" ? `Your portfolio vs the ${r.display_name}`
    : `${r.display_name} · ${r.risk_label}`;
  head.querySelector("p").textContent = r.strategy;
  const badge = head.querySelector(".review");
  badge.classList.add(status);
  badge.textContent = `QA: ${status}`;
  root.append(head);

  // Why this portfolio (generated from the selection's own numbers).
  if (r.why) {
    const why = document.createElement("div");
    why.className = "card why";
    why.innerHTML = `<h3></h3><p class="headline"></p><ol class="reasons"></ol>`;
    why.querySelector("h3").textContent = r.kind === "analysis" ? "At a glance" : "Why this portfolio";
    why.querySelector(".headline").textContent = r.why.headline;
    for (const x of r.why.reasons || []) {
      const li = document.createElement("li");
      li.innerHTML = `<b></b> <span></span>`;
      li.querySelector("b").textContent = x.title + ".";
      li.querySelector("span").textContent = x.text;
      why.querySelector(".reasons").append(li);
    }
    if (download) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn download";
      btn.textContent = "Download executive summary (PowerPoint)";
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        const label = btn.textContent;
        btn.textContent = "Building presentation…";
        try { await download(r); btn.textContent = label; } catch (err) { btn.textContent = `Download failed: ${err.message}`; }
        finally { btn.disabled = false; setTimeout(() => { btn.textContent = label; }, 4000); }
      });
      why.append(btn);
    }
    root.append(why);
  }

  // Stat tiles: portfolio vs benchmark (same metric, same unit, side by side).
  const p = r.portfolio_stats || {}, b = r.benchmark_stats || {};
  const tiles = document.createElement("div");
  tiles.className = "tiles";
  const tile = (label, pv, bv, f, betterHigh) => {
    const t = document.createElement("div");
    t.className = "tile";
    t.innerHTML = `<div class="tl"></div><div class="tv"></div><div class="tb"></div>`;
    t.querySelector(".tl").append(term(label, TILE_TERMS[label]));
    t.querySelector(".tv").textContent = f(pv);
    let cmp = "";
    if (pv != null && bv != null && betterHigh != null && pv !== bv) {
      cmp = (pv > bv) === betterHigh ? " · better" : " · worse";
    }
    t.querySelector(".tb").textContent = `${r.display_name}: ${f(bv)}${cmp}`;
    return t;
  };
  tiles.append(
    tile("Annual return", p.annualized_return, b.annualized_return, pct, true),
    tile("Volatility", p.annualized_volatility, b.annualized_volatility, pct, false),
    tile("Sharpe ratio", p.sharpe_ratio, b.sharpe_ratio, num, true),
    tile("Beta", p.beta, b.beta, num, null),
    tile("Max drawdown", p.max_drawdown, b.max_drawdown, pct, true),
  );
  root.append(tiles);

  // Back-test chart.
  const curve = r.equity_curve || [];
  if (curve.length > 1) {
    root.append(multiLineChart({
      title: `Back-test: growth of 100 over ${r.period}`,
      subtitle: r.kind === "analysis"
        ? "Your weights held over the period, rebalanced daily, no costs — the past, not a forecast."
        : "In-sample — the holdings were chosen using this same period, so this flatters the portfolio.",
      labels: curve.map((c) => c.date),
      series: [
        { name: "Portfolio", values: curve.map((c) => c.portfolio), color: seriesColor(0) },
        { name: r.display_name, values: curve.map((c) => c.benchmark), color: seriesColor(1) },
      ],
      unit: "rebased", refs: [{ value: 100, label: "start" }], wide: !compact,
    }));
  }

  // Holdings table with inline weight bars.
  const card = document.createElement("div");
  card.className = "card table-card";
  const maxW = Math.max(...r.holdings.map((h) => h.weight));
  const cols = [["Symbol", ""], ["Weight", "num"], ["Beta", "num"], ["Ann. return", "num"], ["Volatility", "num"],
    ["Sharpe", "num"], ["Sortino", "num"], ["P/E", "num"], ["F-Score", "num"]];
  card.innerHTML = `<h3></h3><div class="table-scroll"><table class="data"><thead><tr></tr></thead><tbody></tbody></table></div>`;
  card.querySelector("h3").textContent = r.kind === "analysis" ? `${r.holdings.length} holdings · your weights`
    : `${r.holdings.length} holdings · ${r.weighting.replace(/_/g, " ")} weighting`;
  const tr = card.querySelector("thead tr");
  for (const [h, c] of cols) { const th = document.createElement("th"); th.textContent = h; th.className = c; tr.append(th); }
  const tb = card.querySelector("tbody");
  for (const h of r.holdings) {
    const row = tb.insertRow();
    row.insertCell().innerHTML = `<b></b><div class="muted small"></div>`;
    row.cells[0].querySelector("b").textContent = h.symbol;
    row.cells[0].querySelector("div").textContent = h.sector || "";
    const wc = row.insertCell();
    wc.className = "num weight";
    wc.innerHTML = `<span class="wbar"><span></span></span><span class="wv"></span>`;
    wc.querySelector(".wbar span").style.width = `${(h.weight / maxW) * 100}%`;
    wc.querySelector(".wv").textContent = pct(h.weight, 1);
    for (const [v, f] of [[h.beta, num], [h.annualized_return, pct], [h.annualized_volatility, pct], [h.sharpe_ratio, num],
      [h.sortino_ratio, num], [h.pe_ratio, (x) => num(x, 1)], [h.piotroski_f_score, (x) => (x == null ? "—" : String(Math.round(x)))]]) {
      const td = row.insertCell();
      td.className = "num";
      td.textContent = f(v);
    }
    if (h.why) {   // the reason gets its own full-width line under the holding
      row.classList.add("has-why");
      const wr = tb.insertRow();
      wr.className = "why-row";
      const w = wr.insertCell();
      w.colSpan = cols.length;
      w.innerHTML = `<span class="why-text"></span>`;
      w.firstChild.textContent = h.why;
    }
  }
  root.append(card);

  if (r.risk_assessment) root.append(renderRisk(r.risk_assessment, r.display_name));
  if (r.projections?.horizons) root.append(...renderProjections(r.projections, r.display_name, compact));

  // Checks and caveats.
  const notes = document.createElement("div");
  notes.className = "card notes";
  notes.innerHTML = `<h3>Checks</h3><ul class="obs"></ul><p class="muted small"></p>`;
  for (const o of r.review?.observations || []) {
    const li = document.createElement("li");
    li.textContent = o;
    notes.querySelector(".obs").append(li);
  }
  const c = r.coverage || {};
  notes.querySelector("p").textContent = (r.kind === "analysis"
    ? `${c.analysed ?? "?"} of ${c.holdings ?? "?"} holdings analysed · risk-free ${pct(r.risk_free_rate_decimal, 2)} (${r.risk_free_source}). `
    : `${c.with_sufficient_history ?? "?"} of ${c.constituents ?? "?"} constituents analysed · ${c.in_beta_band ?? "?"} in the beta band · ` +
      `${c.eligible ?? "?"} eligible · fundamentals checked for ${c.fundamentals_checked ?? 0} · risk-free ${pct(r.risk_free_rate_decimal, 2)} (${r.risk_free_source}). `) +
    (r.notes || []).join(" ") + " Educational demo — not financial advice.";
  root.append(notes);
  if (compact) root.classList.add("compact");
  return root;
}

function renderRisk(ra, indexName) {
  const card = document.createElement("div");
  card.className = "card risk";
  card.innerHTML = `<div class="risk-head"><h3>Risk assessment</h3><span class="rating"></span></div>
    <div class="table-scroll"><table class="data"><thead><tr><th>Measure</th><th class="num">Portfolio</th>
    <th class="num"></th><th class="num">Rating</th></tr></thead><tbody></tbody></table></div>
    <h4>Key risks</h4><ul class="obs"></ul>`;
  const badge = card.querySelector(".rating");
  badge.textContent = `Overall: ${ra.overall_rating}`;
  badge.classList.add(`r-${ra.overall_rating}`);
  card.querySelectorAll("th")[2].textContent = indexName;
  const tb = card.querySelector("tbody");
  for (const m of ra.metrics) {
    const f = m.format === "pct" ? (v) => pct(v, 1) : (v) => num(v, /holdings/.test(m.metric) ? 1 : 2);
    const row = tb.insertRow();
    row.insertCell().textContent = m.metric;
    for (const v of [m.portfolio, m.benchmark]) { const td = row.insertCell(); td.className = "num"; td.textContent = v == null ? "—" : f(v); }
    const rt = row.insertCell();
    rt.className = `num rating-cell r-${m.rating}`;
    rt.textContent = m.rating;
  }
  const st = (ra.stress_tests || []).map((s) => `market ${pct(s.market_move, 0)} → portfolio ${pct(s.portfolio_move, 0)}`).join(" · ");
  for (const k of [...ra.key_risks, ...(st ? [`Beta-implied stress test: ${st}.`] : [])]) {
    const li = document.createElement("li");
    li.textContent = k;
    card.querySelector(".obs").append(li);
  }
  return card;
}

function renderProjections(pj, indexName, compact) {
  const cur = pj.currency || "$";
  const money = (v) => (v == null ? "—" : `${cur}${Math.round(v).toLocaleString()}`);
  const fan = pj.fan || [];
  const chart = multiLineChart({
    title: `What ${money(pj.start_value)} could become`,
    subtitle: `Expected return ${pct(pj.expected_return)} a year (CAPM); range is the 5th–95th percentile. Illustrative, not a forecast.`,
    labels: fan.map((f) => (f.year ? `Year ${f.year}` : "Today")),
    series: [
      { name: "Good case", values: fan.map((f) => f.p95), color: seriesColor(0), dash: true },
      { name: "Median", values: fan.map((f) => f.p50), color: seriesColor(0) },
      { name: "Poor case", values: fan.map((f) => f.p5), color: seriesColor(0), dash: true },
      { name: `${indexName} median`, values: fan.map((f) => f.benchmark_p50), color: seriesColor(1) },
    ],
    unit: "money", wide: !compact,
  });
  chart.classList.add("projection-chart");
  const card = document.createElement("div");
  card.className = "card table-card projection-table";
  card.innerHTML = `<h3>Projected outcomes</h3><div class="table-scroll"><table class="data"><thead><tr><th>After</th>
    <th class="num">Median</th><th class="num">Range (5th–95th)</th><th class="num">Chance of loss</th>
    <th class="num"></th></tr></thead><tbody></tbody></table></div><p class="muted small"></p>`;
  card.querySelectorAll("th")[4].textContent = `${indexName} median`;
  for (const h of pj.horizons) {
    const row = card.querySelector("tbody").insertRow();
    const p = h.portfolio;
    [`${h.years} year${h.years > 1 ? "s" : ""}`, money(p.p50), `${money(p.p5)} – ${money(p.p95)}`,
      pct(p.probability_of_loss, 0), money(h.benchmark.p50)].forEach((v, i) => {
      const td = row.insertCell();
      if (i) td.className = "num";
      td.textContent = v;
    });
  }
  card.querySelector("p").textContent = pj.method;
  return [chart, card];
}

export function initPortfolio({ api, store, discuss, download }) {
  const st = { level: store.get("pf.level") || "medium", busy: false, last: null };
  const status = $("pf-status");

  function setOptions(o) {
    const sel = $("pf-index");
    sel.innerHTML = "";
    for (const i of o.indices) sel.add(new Option(i.label, i.key));
    sel.value = store.get("pf.index") || "FTSE100";
    const per = $("pf-period");
    per.innerHTML = "";
    for (const p of o.portfolio_periods) per.add(new Option(p.replace("y", " year" + (p === "1y" ? "" : "s")), p));
    per.value = store.get("pf.period") || "2y";
    const bench = $("pa-bench");
    bench.innerHTML = "";
    bench.add(new Option("Auto (FTSE 100 if mostly .L, else S&P 500)", "auto"));
    for (const i of o.indices) bench.add(new Option(i.label, i.key));
    bench.value = store.get("pa.bench") || "auto";
    const pp = $("pa-period");
    pp.innerHTML = "";
    for (const p of o.portfolio_periods) pp.add(new Option(p.replace("y", " year" + (p === "1y" ? "" : "s")), p));
    pp.value = store.get("pa.period") || "2y";
    const box = $("pf-risk");
    box.innerHTML = "";
    for (const r of o.risk_levels) {
      const l = document.createElement("label");
      l.className = `risk-opt ${r.key}`;
      l.innerHTML = `<input type="radio" name="pf-risk"><span class="rk"></span><span class="rl"></span><span class="rd"></span>`;
      const inp = l.querySelector("input");
      inp.value = r.key;
      inp.checked = r.key === st.level;
      inp.addEventListener("change", () => { st.level = r.key; store.set("pf.level", r.key); });
      const [title, sub] = r.label.split(" · ");
      l.querySelector(".rk").textContent = title;
      l.querySelector(".rl").textContent = sub || "";
      l.querySelector(".rd").textContent = r.description;
      box.append(l);
    }
  }

  async function run(e) {
    e?.preventDefault();
    if (st.busy) return;
    st.busy = true;
    const btn = $("pf-run");
    btn.disabled = true;
    const started = Date.now();
    const tick = () => { status.textContent = `Downloading ${$("pf-index").selectedOptions[0]?.text} prices and scoring every constituent… ${Math.round((Date.now() - started) / 1000)}s`; };
    tick();
    const timer = setInterval(tick, 1000);
    store.set("pf.index", $("pf-index").value);
    store.set("pf.period", $("pf-period").value);
    try {
      const r = await api("/api/portfolio/recommend", { method: "POST", body: JSON.stringify({
        index: $("pf-index").value, risk_level: st.level, period: $("pf-period").value,
        holdings: +$("pf-holdings").value || 12, include_fundamentals: $("pf-fund").checked,
      }) });
      st.last = r;
      const out = $("pf-results");
      out.innerHTML = "";
      out.append(renderRiskPortfolio(r, { download }));
      const ask = document.createElement("button");
      ask.type = "button"; ask.className = "btn discuss";
      ask.textContent = "Discuss this portfolio in chat";
      ask.addEventListener("click", () => discuss(discussPrompt(r)));
      // Next to the PowerPoint download at the top (where the eye is), not at the foot of a long report.
      const actions = out.querySelector(".card.why .btn.download");
      if (actions) { actions.after(ask); ask.classList.add("inline"); } else out.append(ask);
      out.querySelector(".card.why")?.append(holdingsActions(r));
      // News for the largest holdings (up to 8), loaded after the portfolio is on screen.
      const top = [...r.holdings].sort((a, b) => b.weight - a.weight).slice(0, 8).map((h) => h.symbol);
      out.append(loadNews(api, top, { limit: 3, title: "Recent news on the largest holdings" }));
      status.textContent = `Built in ${((Date.now() - started) / 1000).toFixed(0)}s${r.cached ? " (cached)" : ""}.`;
    } catch (err) {
      status.textContent = `Could not build the portfolio: ${err.message}`;
    } finally {
      clearInterval(timer);
      st.busy = false;
      btn.disabled = false;
    }
  }
  $("pf-form").addEventListener("submit", run);

  // ---- Analyse my holdings
  $("pa-holdings").value = store.get("pa.holdings") || "";
  async function analyse(e) {
    e?.preventDefault();
    if (st.busy) return;
    const text = $("pa-holdings").value.trim();
    const pst = $("pa-status");
    if (!text) { pst.textContent = "Enter at least two holdings, e.g. AAPL 40, MSFT 30, KO 30."; return; }
    st.busy = true;
    const btn = $("pa-run");
    btn.disabled = true;
    const started = Date.now();
    const tick = () => { pst.textContent = `Downloading prices and analysing… ${Math.round((Date.now() - started) / 1000)}s`; };
    tick();
    const timer = setInterval(tick, 1000);
    store.set("pa.holdings", text); store.set("pa.bench", $("pa-bench").value); store.set("pa.period", $("pa-period").value);
    try {
      const r = await api("/api/portfolio/analyse", { method: "POST", body: JSON.stringify({
        holdings: text, benchmark: $("pa-bench").value, period: $("pa-period").value }) });
      const out = $("pf-results");
      out.innerHTML = "";
      out.append(renderRiskPortfolio(r));
      const ask = document.createElement("button");
      ask.type = "button"; ask.className = "btn discuss inline";
      ask.textContent = "Discuss this portfolio in chat";
      ask.addEventListener("click", () => discuss(analysePrompt(r)));
      out.querySelector(".card.why")?.append(ask, holdingsActions(r));
      out.append(loadNews(api, [...r.holdings].sort((a, b) => b.weight - a.weight).slice(0, 8).map((h) => h.symbol), { limit: 3, title: "Recent news on your largest holdings" }));
      pst.textContent = `Analysed in ${((Date.now() - started) / 1000).toFixed(0)}s.`;
    } catch (err) {
      pst.textContent = `Could not analyse the portfolio: ${err.message}`;
    } finally {
      clearInterval(timer);
      st.busy = false;
      btn.disabled = false;
    }
  }
  $("pa-form").addEventListener("submit", analyse);

  // ---- Mode tabs (arrow keys move between them)
  const tabs = [$("pf-mode-build"), $("pf-mode-analyse")];
  function mode(i, focus = false) {
    tabs.forEach((t, j) => { t.setAttribute("aria-selected", String(i === j)); t.tabIndex = i === j ? 0 : -1; });
    $("pf-form").hidden = i !== 0;
    $("pa-form").hidden = i !== 1;
    store.set("pf.mode", i ? "analyse" : "build");
    if (focus) tabs[i].focus();
  }
  tabs.forEach((t, i) => {
    t.addEventListener("click", () => mode(i));
    t.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); mode(1 - i, true); }
    });
  });
  mode(store.get("pf.mode") === "analyse" ? 1 : 0);
  return { setOptions, run };
}
