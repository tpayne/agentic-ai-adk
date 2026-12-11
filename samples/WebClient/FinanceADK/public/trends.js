// trends.js — "Trends" view: indicator trend reports for several symbols/trackers.
// Calls POST /api/trends (pure Python, no LLM) and renders a summary table,
// one multi-series chart per indicator, per-symbol detail tables and a CSV export.
import { fmtUnit, multiLineChart, seriesColor } from "./charts.js";

const $ = (id) => document.getElementById(id);
// Percent indicators that are levels (not changes) are shown without a "+" sign.
const LEVEL_PCT = new Set(["volatility", "drawdown"]);
const unitOf = (ind) => (ind.unit === "percent" && LEVEL_PCT.has(ind.key) ? "pct" : ind.unit);
const TREND_ICON = { up: "▲", down: "▼", flat: "▬", "n/a": "·" };
const REFS = {
  rsi: [{ value: 70, label: "70 overbought" }, { value: 30, label: "30 oversold" }],
  bollinger_pct_b: [{ value: 1, label: "upper band" }, { value: 0, label: "lower band" }],
  beta: [{ value: 1, label: "market" }],
};

/**
 * Put every symbol on ONE period axis: the union of all symbols' periods (labels sort
 * chronologically as strings), last `n` kept. Symbols on different trading calendars
 * (BP.L vs AAPL daily) or with stale data no longer lose periods to the first symbol's axis.
 * Returns {labels, valuesFor(symbol, key) -> (number|null)[], baseIndex} where baseIndex is
 * the first period at which every symbol has a price (the common date for rebasing).
 */
export function alignReport(symbols, n) {
  const labels = [...new Set(symbols.flatMap((s) => s.rows.map((r) => r.period)))].sort().slice(-n);
  const maps = new Map(symbols.map((s) => [s.symbol, new Map(s.rows.map((r) => [r.period, r]))]));
  const valuesFor = (sym, key) => labels.map((l) => maps.get(sym).get(l)?.[key] ?? null);
  let baseIndex = labels.findIndex((_, i) => symbols.every((s) => valuesFor(s.symbol, "price")[i] != null));
  if (baseIndex < 0) baseIndex = 0;
  return { labels, valuesFor, baseIndex };
}

const parseStored = (raw, fallback, ok) => {
  try { const v = JSON.parse(raw); return ok(v) ? v : fallback; } catch { return fallback; }
};

export function initTrends({ api, store }) {
  const st = {
    options: null,
    // Stored settings are validated: a corrupt entry must not stop the whole client loading.
    symbols: parseStored(store.get("trend.symbols"), ["AAPL", "MSFT", "^GSPC"],
      (v) => Array.isArray(v) && v.every((x) => typeof x === "string")).slice(0, 8),
    freq: store.get("trend.freq") || "monthly",
    indicators: parseStored(store.get("trend.indicators"), null,
      (v) => Array.isArray(v) && v.every((x) => typeof x === "string")),
    report: null,
  };
  const chips = $("trend-chips"), input = $("trend-symbol"), status = $("trend-status");
  const save = () => {
    store.set("trend.symbols", JSON.stringify(st.symbols));
    store.set("trend.freq", st.freq);
    store.set("trend.indicators", JSON.stringify(st.indicators));
  };
  const max = () => st.options?.max_symbols || 8;

  function renderChips() {
    chips.querySelectorAll(".chip").forEach((c) => c.remove());
    st.symbols.forEach((s, i) => {
      const c = document.createElement("span");
      c.className = "chip";
      c.innerHTML = `<i></i><span></span><button type="button" aria-label="Remove">×</button>`;
      c.querySelector("i").style.background = seriesColor(i);
      const name = st.options?.trackers.find((t) => t.symbol === s)?.name;
      c.querySelector("span").textContent = name ? `${s} · ${name}` : s;
      c.querySelector("button").addEventListener("click", () => { st.symbols.splice(i, 1); renderChips(); save(); });
      chips.insertBefore(c, input);
    });
    input.disabled = st.symbols.length >= max();
    input.placeholder = input.disabled ? `Maximum ${max()} symbols` : "Add a ticker (AAPL, BP.L, ^GSPC) and press Enter";
    document.querySelectorAll("#trend-trackers button").forEach((b) => {
      b.classList.toggle("on", st.symbols.includes(b.dataset.symbol));
    });
  }
  function addSymbol(raw) {
    for (const part of raw.split(/[\s,;]+/)) {
      const s = part.trim().toUpperCase();
      if (!s || st.symbols.includes(s)) continue;
      if (!/^\^?[A-Z0-9][A-Z0-9.\-=]{0,14}$/.test(s)) { status.textContent = `“${s}” is not a valid ticker.`; continue; }
      if (st.symbols.length >= max()) { status.textContent = `At most ${max()} symbols per report.`; break; }
      st.symbols.push(s);
    }
    renderChips(); save();
  }
  input.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === ",") && input.value.trim()) { e.preventDefault(); addSymbol(input.value); input.value = ""; }
    else if (e.key === "Backspace" && !input.value && st.symbols.length) { st.symbols.pop(); renderChips(); save(); }
  });
  input.addEventListener("blur", () => { if (input.value.trim()) { addSymbol(input.value); input.value = ""; } });

  function renderControls(o) {
    const tr = $("trend-trackers");
    tr.innerHTML = "";
    for (const t of o.trackers) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "qp"; b.dataset.symbol = t.symbol;
      b.textContent = t.name.replace(/ (ETF|Select Sector)$/, "");
      b.title = `${t.symbol} — ${t.name}`;
      b.addEventListener("click", () => {
        const i = st.symbols.indexOf(t.symbol);
        if (i >= 0) st.symbols.splice(i, 1); else addSymbol(t.symbol);
        renderChips(); save();
      });
      tr.append(b);
    }
    const seg = $("trend-freq");
    seg.innerHTML = "";
    for (const f of o.frequencies) {
      const b = document.createElement("button");
      b.type = "button"; b.role = "radio"; b.textContent = f.label; b.dataset.key = f.key;
      b.addEventListener("click", () => { st.freq = f.key; syncFreq(true); save(); });
      seg.append(b);
    }
    syncFreq(false);
    const known = new Set(o.indicators.map((i) => i.key));
    st.indicators = (st.indicators || []).filter((k) => known.has(k));   // drop keys from older versions
    if (!st.indicators.length) st.indicators = [...o.default_indicators];
    const pills = $("trend-indicators");
    pills.innerHTML = "";
    for (const ind of o.indicators) {
      const l = document.createElement("label");
      l.className = "pill"; l.title = ind.description;
      l.innerHTML = `<input type="checkbox"><span></span>`;
      const cb = l.querySelector("input");
      cb.checked = st.indicators.includes(ind.key);
      cb.addEventListener("change", () => {
        st.indicators = o.indicators.map((x) => x.key).filter((k) => k === ind.key ? cb.checked : st.indicators.includes(k));
        save();
      });
      l.querySelector("span").textContent = ind.label;
      pills.append(l);
    }
    renderChips();
  }
  function syncFreq(resetPeriods) {
    const f = st.options.frequencies.find((x) => x.key === st.freq) || st.options.frequencies[2];
    st.freq = f.key;
    document.querySelectorAll("#trend-freq button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.key === f.key)));
    const p = $("trend-periods");
    p.max = f.max_periods; p.min = 2;
    if (resetPeriods || !p.value || +p.value > f.max_periods) p.value = f.default_periods;
    $("trend-periods-hint").textContent = `2–${f.max_periods}`;
  }

  async function run(e) {
    e?.preventDefault();
    if (!st.symbols.length) { status.textContent = "Add at least one symbol or tracker."; return; }
    if (!st.indicators?.length) { status.textContent = "Pick at least one indicator."; return; }
    const btn = $("trend-run");
    btn.disabled = true;
    status.textContent = "Fetching prices and computing indicators…";
    $("trend-results").setAttribute("aria-busy", "true");
    try {
      const r = await api("/api/trends", { method: "POST", body: JSON.stringify({
        symbols: st.symbols, frequency: st.freq, indicators: st.indicators, periods: +$("trend-periods").value || null,
      }) });
      st.report = r;
      renderReport(r);
      status.textContent = r.missing.length ? `No data for: ${r.missing.join(", ")}` : "";
    } catch (err) {
      status.textContent = `Could not build the report: ${err.message}`;
    } finally {
      btn.disabled = false;
      $("trend-results").removeAttribute("aria-busy");
    }
  }
  $("trend-form").addEventListener("submit", run);

  function renderReport(r) {
    const out = $("trend-results");
    out.innerHTML = "";
    const order = st.symbols.filter((s) => r.symbols.some((x) => x.symbol === s));
    const colorOf = (sym) => seriesColor(st.symbols.indexOf(sym));   // colour follows the entity
    const syms = order.map((s) => r.symbols.find((x) => x.symbol === s));
    const partial = syms.some((s) => s.rows.at(-1)?.partial);

    const head = document.createElement("div");
    head.className = "report-head";
    head.innerHTML = `<div><h2></h2><p class="muted"></p></div><button class="btn" type="button">Download CSV</button>`;
    head.querySelector("h2").textContent = `${r.frequency_label} trend report`;
    head.querySelector("p").textContent = `${r.periods} periods · as of ${r.as_of}` +
      (partial ? " · latest period still in progress" : "") + " · percent values in %";
    head.querySelector("button").addEventListener("click", () => downloadCsv(r, syms));
    out.append(head);

    // Summary table: latest value, change over the report, trend and signal.
    const wrap = document.createElement("div");
    wrap.className = "card table-card";
    const t = document.createElement("table");
    t.className = "data";
    const hr = t.createTHead().insertRow();
    hr.insertCell().outerHTML = `<th scope="col">Symbol</th>`;
    for (const ind of r.indicators) {
      const th = document.createElement("th");
      th.scope = "col"; th.className = "num"; th.textContent = ind.label; th.title = ind.description;
      hr.append(th);
    }
    const tb = t.createTBody();
    for (const s of syms) {
      const row = tb.insertRow();
      const c0 = row.insertCell();
      c0.innerHTML = `<span class="sym"><i></i><b></b></span><small></small>`;
      c0.querySelector("i").style.background = colorOf(s.symbol);
      c0.querySelector("b").textContent = s.symbol;
      c0.querySelector("small").textContent = s.name || "";
      for (const ind of r.indicators) {
        const sm = s.summary[ind.key];
        const td = row.insertCell();
        td.className = "num";
        const chg = sm.change == null ? "" :
          ind.unit === "percent" ? `${sm.change > 0 ? "+" : ""}${sm.change.toFixed(2)} pts` :
          ind.unit === "price" && sm.first ? `${sm.change > 0 ? "+" : ""}${((sm.last / sm.first - 1) * 100).toFixed(1)}%` :
          `${sm.change > 0 ? "+" : ""}${fmtUnit(sm.change, ind.unit === "volume" ? "volume" : "ratio")}`;
        td.innerHTML = `<div class="v"></div><div class="d"><span class="tr"></span> <span class="c"></span></div><div class="sig"></div>`;
        td.querySelector(".v").textContent = fmtUnit(sm.last, unitOf(ind));
        const tr = td.querySelector(".tr");
        tr.textContent = TREND_ICON[sm.trend] || "";
        tr.className = `tr ${sm.trend}`;
        tr.title = `trend: ${sm.trend}`;
        td.querySelector(".c").textContent = chg;
        td.querySelector(".sig").textContent = sm.signal || "";
      }
    }
    const sc = document.createElement("div");
    sc.className = "table-scroll";
    sc.append(t);
    wrap.append(sc);
    out.append(wrap);

    // One chart per indicator.
    const grid = document.createElement("div");
    grid.className = "chart-grid";
    const { labels, valuesFor, baseIndex } = alignReport(syms, r.periods);
    for (const ind of r.indicators) {
      const rebase = ind.key === "price" && syms.length > 1;
      const series = syms.map((s) => {
        let values = valuesFor(s.symbol, ind.key);
        if (rebase) {   // every line rebased at the same (first common) period
          const base = values[baseIndex];
          values = values.map((v, i) => (v == null || !base || i < baseIndex ? null : (v / base) * 100));
        }
        return { name: s.symbol, values, color: colorOf(s.symbol) };
      });
      grid.append(multiLineChart({
        title: rebase ? `${ind.label} — rebased to 100 at ${labels[baseIndex]}` : ind.label,
        subtitle: ind.description, labels, series, unit: rebase ? "rebased" : unitOf(ind),
        refs: rebase ? [{ value: 100, label: "start" }] : REFS[ind.key] || [], partialLast: partial,
      }));
    }
    out.append(grid);

    // Full per-symbol tables (the accessible table view of every chart).
    for (const s of syms) {
      const d = document.createElement("details");
      d.className = "card detail";
      d.innerHTML = `<summary></summary><div class="table-scroll"><table class="data"><thead><tr></tr></thead><tbody></tbody></table></div>`;
      d.querySelector("summary").textContent = `${s.symbol}${s.name ? " · " + s.name : ""} — all ${s.rows.length} periods (benchmark ${s.benchmark})`;
      const htr = d.querySelector("thead tr");
      for (const h of ["Period", "End date", ...r.indicators.map((i) => i.label)]) {
        const th = document.createElement("th");
        th.textContent = h;
        if (h !== "Period" && h !== "End date") th.className = "num";
        htr.append(th);
      }
      const body = d.querySelector("tbody");
      for (const row of [...s.rows].reverse()) {
        const tr = body.insertRow();
        tr.insertCell().textContent = row.period + (row.partial ? " *" : "");
        tr.insertCell().textContent = row.end_date;
        for (const ind of r.indicators) {
          const td = tr.insertCell();
          td.className = "num";
          td.textContent = fmtUnit(row[ind.key], unitOf(ind));
        }
      }
      out.append(d);
    }
  }

  function downloadCsv(r, syms) {
    const cols = ["symbol", "period", "end_date", "partial", ...r.indicators.map((i) => i.key)];
    const lines = [cols.join(",")];
    for (const s of syms) for (const row of s.rows) {
      lines.push([s.symbol, row.period, row.end_date, row.partial, ...r.indicators.map((i) => row[i.key] ?? "")]
        .map((v) => (/[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : v)).join(","));
    }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" }));
    a.download = `trends_${r.frequency}_${r.as_of}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  return {
    setOptions(o) { st.options = o; renderControls(o); },
    run,
  };
}
