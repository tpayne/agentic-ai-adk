// trends.js — "Trends" view: indicator trend reports for several symbols/trackers.
// Calls POST /api/trends (pure Python, no LLM) and renders a summary table,
// one multi-series chart per indicator, per-symbol detail tables and a CSV export.
import { fmtUnit, multiLineChart, seriesColor } from "./charts.js";
import { loadNews } from "./news.js";
import { loadCompanies } from "./company.js";
import { actionBar } from "./actions.js";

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

  // ------------------------------------------------------------ symbol box
  // Typing searches tickers AND company names (GET /api/symbols/search); chips are checked
  // with GET /api/symbols/validate: green = a real symbol (hover for the company name),
  // red = not found. If the lookup itself is unavailable, chips stay neutral (never red).
  const suggest = $("trend-suggest"), live = $("trend-suggest-status");
  const info = new Map();   // SYMBOL -> {valid: true|false|null, name, exchange, type}
  const box = { results: [], exact: null, active: -1, seq: 0, timer: 0, query: "" };
  const TICKER_RE = /^\^?[A-Z0-9][A-Z0-9.\-=&]{0,19}$/;
  const describe = (r) => [r.type, r.exchange || r.index].filter(Boolean).join(" · ");

  function chipTitle(sym) {
    const i = info.get(sym);
    if (!i || i.valid === null) return `${sym} (not checked yet)`;
    if (i.valid === false) return `${sym}: not found on Yahoo Finance — remove it or check the spelling`;
    return [i.name, describe(i)].filter(Boolean).join(" — ");
  }

  function renderChips() {
    chips.querySelectorAll(".chip").forEach((c) => c.remove());
    st.symbols.forEach((s, i) => {
      const c = document.createElement("span");
      const v = info.get(s)?.valid;
      c.className = `chip ${v === true ? "valid" : v === false ? "invalid" : "unchecked"}`;
      c.innerHTML = `<i></i><span class="sym" aria-hidden="true"></span><span class="sr-only"></span><b class="mark" aria-hidden="true"></b><button type="button">×</button>`;
      c.querySelector("i").style.background = seriesColor(i);
      const tracker = st.options?.trackers.find((t) => t.symbol === s)?.name;
      c.querySelector(".sym").textContent = tracker ? `${s} · ${tracker}` : s;
      c.querySelector(".mark").textContent = v === true ? "✓" : v === false ? "!" : "";
      const title = chipTitle(s);
      c.title = title;                                   // hover text: the company name
      c.querySelector(".sr-only").textContent = title.includes(s) ? title : `${s}: ${title}`;   // read by screen readers
      c.querySelector("button").setAttribute("aria-label", `Remove ${s}`);
      c.querySelector("button").addEventListener("click", () => { st.symbols.splice(i, 1); renderChips(); save(); });
      chips.insertBefore(c, input);
    });
    input.disabled = st.symbols.length >= max();
    input.placeholder = input.disabled ? `Maximum ${max()} symbols` : "Ticker or company, e.g. BP.L or Coca";
    document.querySelectorAll("#trend-trackers button").forEach((b) => {
      b.classList.toggle("on", st.symbols.includes(b.dataset.symbol));
    });
  }

  /** Check chips whose validity isn't known yet (up to 8 per call). */
  async function validateChips() {
    const todo = st.symbols.filter((s) => !info.has(s));
    if (!todo.length) return;
    todo.forEach((s) => info.set(s, { valid: null }));
    renderChips();
    try {
      const r = await api(`/api/symbols/validate?symbols=${encodeURIComponent(todo.join(","))}`);
      for (const s of todo) {
        const x = r.results?.[s];
        info.set(s, x ? { valid: !!x.valid, name: x.name, exchange: x.exchange, type: x.type } : { valid: null });
      }
    } catch {
      todo.forEach((s) => info.delete(s));   // lookup unavailable: neutral, re-checked later
    }
    renderChips();
  }

  function addSymbol(sym, meta) {
    const s = sym.trim().toUpperCase();
    if (!s || st.symbols.includes(s)) return false;
    if (st.symbols.length >= max()) { status.textContent = `At most ${max()} symbols per report.`; return false; }
    if (meta) info.set(s, { valid: true, name: meta.name, exchange: meta.exchange, type: meta.type });
    st.symbols.push(s);
    status.textContent = "";
    renderChips(); save();
    validateChips();
    return true;
  }

  // ---- dropdown
  function closeSuggest() {
    suggest.hidden = true;
    suggest.innerHTML = "";
    box.active = -1;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
  function setActive(i) {
    const items = suggest.querySelectorAll("li");
    if (!items.length) return;
    box.active = (i + items.length) % items.length;
    items.forEach((li, k) => li.setAttribute("aria-selected", String(k === box.active)));
    input.setAttribute("aria-activedescendant", items[box.active].id);
    items[box.active].scrollIntoView({ block: "nearest" });
  }
  function openSuggest(results) {
    suggest.innerHTML = "";
    results.forEach((r, k) => {
      const li = document.createElement("li");
      li.id = `trend-opt-${k}`;
      li.role = "option";
      li.setAttribute("aria-selected", "false");
      li.innerHTML = `<b></b><span class="nm"></span><small></small>`;
      li.querySelector("b").textContent = r.symbol;
      li.querySelector(".nm").textContent = r.name;
      li.querySelector("small").textContent = describe(r);
      if (st.symbols.includes(r.symbol)) { li.classList.add("taken"); li.title = "Already in this report"; }
      // mousedown, not click: the input's blur would otherwise close the list first
      li.addEventListener("mousedown", (e) => { e.preventDefault(); pick(r); });
      suggest.append(li);
    });
    suggest.hidden = !results.length;
    input.setAttribute("aria-expanded", String(!!results.length));
    if (results.length) setActive(0);
  }
  function pick(r) {
    if (addSymbol(r.symbol, r)) { input.value = ""; setTyping(""); closeSuggest(); }
    input.focus();
  }

  /** Colour the typed text: green = exactly a ticker, red = nothing matches. */
  function setTyping(state) {
    input.classList.toggle("typing-valid", state === "valid");
    input.classList.toggle("typing-invalid", state === "invalid");
  }

  async function lookup(text) {
    const seq = ++box.seq;
    try {
      const r = await api(`/api/symbols/search?q=${encodeURIComponent(text)}&limit=8`);
      if (seq !== box.seq || input.value.trim() !== text) return null;   // a newer keystroke won
      box.results = r.results || [];
      box.exact = r.exact || null;
      box.query = text;
      setTyping(box.exact ? "valid" : box.results.length ? "" : "invalid");
      openSuggest(box.results);
      live.textContent = box.results.length
        ? `${box.results.length} match${box.results.length === 1 ? "" : "es"}${box.exact ? `, ${box.exact.symbol} is ${box.exact.name}` : ""}`
        : `No symbol or company matches “${text}”`;
      return r;
    } catch (err) {
      if (seq !== box.seq) return null;
      box.results = []; box.exact = null; box.query = "";
      setTyping("");
      closeSuggest();
      if (err.status === 400) live.textContent = err.message;
      return { unavailable: err.status !== 400, error: err };
    }
  }

  input.addEventListener("input", () => {
    clearTimeout(box.timer);
    const text = input.value.trim();
    box.seq++;                       // cancels any lookup still in flight
    box.exact = null; box.results = []; box.query = "";
    if (!text) { setTyping(""); closeSuggest(); live.textContent = ""; return; }
    box.timer = setTimeout(() => lookup(text), 220);
  });

  /** Enter: the highlighted option; else an exact ticker; else a single match (a company name
   *  becomes its ticker); several matches keep the list open to choose from. */
  async function commit() {
    const text = input.value.trim();
    if (!text) return;
    if (!suggest.hidden && box.active >= 0 && box.query === text) return pick(box.results[box.active]);
    // Several tickers pasted at once ("AAPL, MSFT; BP.L"): check them together.
    const parts = text.split(/[,;]+/).map((p) => p.trim().toUpperCase()).filter(Boolean);
    if (parts.length > 1) {
      if (!parts.every((p) => TICKER_RE.test(p))) { status.textContent = "Separate tickers with commas; type one company name at a time."; return; }
      parts.forEach((p) => addSymbol(p));
      input.value = ""; setTyping(""); closeSuggest();
      return;
    }
    clearTimeout(box.timer);
    const r = box.query === text ? { results: box.results, exact: box.exact } : await lookup(text);
    if (!r) return;
    if (r.unavailable) {             // lookup down: accept a ticker-shaped entry unchecked
      if (TICKER_RE.test(text.toUpperCase())) { addSymbol(text); input.value = ""; setTyping(""); }
      else status.textContent = "Symbol lookup is unavailable right now — type the ticker itself.";
      return;
    }
    if (r.exact) return pick(r.exact);
    if (r.results.length === 1) return pick(r.results[0]);
    if (r.results.length > 1) {
      openSuggest(r.results);
      status.textContent = `Several matches for “${text}” — pick one from the list.`;
      return;
    }
    status.textContent = `No symbol or company matches “${text}”.`;
    setTyping("invalid");
  }

  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (suggest.hidden) { if (box.results.length) openSuggest(box.results); else return; }
      e.preventDefault();
      setActive(box.active + (e.key === "ArrowDown" ? 1 : -1));
    } else if (e.key === "Enter") {
      if (input.value.trim()) { e.preventDefault(); commit(); }
    } else if (e.key === "Escape") {
      if (!suggest.hidden) { e.preventDefault(); closeSuggest(); }
    } else if (e.key === "Tab" && !suggest.hidden && box.active >= 0) {
      e.preventDefault(); pick(box.results[box.active]);
    } else if (e.key === "Backspace" && !input.value && st.symbols.length) {
      st.symbols.pop(); renderChips(); save();
    }
  });
  input.addEventListener("blur", () => setTimeout(closeSuggest, 120));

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
        if (i >= 0) st.symbols.splice(i, 1); else addSymbol(t.symbol, { name: t.name, type: "Tracker" });
        renderChips(); save();
      });
      tr.append(b);
    }
    const seg = $("trend-freq");
    seg.innerHTML = "";
    // Radio group keyboard pattern: one tab stop, arrows / Home / End move and select.
    seg.onkeydown = (e) => {
      const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
      const btns = [...seg.querySelectorAll("button")];
      const i = btns.findIndex((b) => b.dataset.key === st.freq);
      let j = null;
      if (e.key in keys) j = (i + keys[e.key] + btns.length) % btns.length;
      else if (e.key === "Home") j = 0;
      else if (e.key === "End") j = btns.length - 1;
      if (j === null) return;
      e.preventDefault();
      st.freq = btns[j].dataset.key; syncFreq(true); save();
      btns[j].focus();
    };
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
    for (const t of o.trackers) info.set(t.symbol, { valid: true, name: t.name, type: "Tracker" });
    renderChips();
    validateChips();
  }
  function syncFreq(resetPeriods) {
    const f = st.options.frequencies.find((x) => x.key === st.freq) || st.options.frequencies[2];
    st.freq = f.key;
    document.querySelectorAll("#trend-freq button").forEach((b) => {
      const on = b.dataset.key === f.key;
      b.setAttribute("aria-checked", String(on));
      b.tabIndex = on ? 0 : -1;
    });
    const p = $("trend-periods");
    p.max = f.max_periods; p.min = 2;
    if (resetPeriods || !p.value || +p.value > f.max_periods) p.value = f.default_periods;
    $("trend-periods-hint").textContent = `2–${f.max_periods}`;
  }

  async function run(e) {
    e?.preventDefault();
    if (!st.symbols.length) { status.textContent = "Add at least one symbol or tracker."; return; }
    const bad = st.symbols.filter((s) => info.get(s)?.valid === false);
    if (bad.length) { status.textContent = `Not found on Yahoo Finance: ${bad.join(", ")} — remove the red symbols first.`; return; }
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

  /** One compact Buy / Hold / Avoid card per symbol: the call, a one-line headline and the key
   *  points (▲ for, ▼ against). Status colours always come with an icon and a word. */
  function renderVerdicts(syms, colorOf, rules) {
    const sec = document.createElement("section");
    sec.className = "verdicts";
    sec.setAttribute("aria-label", "Buy, hold or avoid");
    sec.innerHTML = `<h3>Buy, hold or avoid?</h3><div class="verdict-grid"></div>
      <p class="muted small">Rule-based technical signals from the latest prices — not financial advice. <span class="rules"></span></p>`;
    sec.querySelector(".rules").textContent = rules || "";
    const grid = sec.querySelector(".verdict-grid");
    const ICON = { buy: "▲", hold: "▬", avoid: "▼", insufficient: "·" };
    for (const s of syms) {
      const v = s.verdict;
      if (!v) continue;
      const c = document.createElement("article");
      c.className = `card verdict ${v.call}`;
      c.innerHTML = `<header><span class="sym"><i></i><b></b></span><span class="badge"><span aria-hidden="true"></span> </span></header>
        <small class="nm"></small><p class="vh"></p><ul></ul>`;
      c.querySelector("i").style.background = colorOf(s.symbol);
      c.querySelector(".sym b").textContent = s.symbol;
      c.querySelector(".nm").textContent = s.name || info.get(s.symbol)?.name || "";
      const badge = c.querySelector(".badge");
      badge.querySelector("span").textContent = ICON[v.call] || "";
      badge.append(v.label);
      if (v.score != null) badge.title = `Score ${v.score > 0 ? "+" : ""}${v.score} from ${v.signals} signals`;
      c.querySelector(".vh").textContent = v.headline;
      const ul = c.querySelector("ul");
      for (const p of v.points) {
        const li = document.createElement("li");
        li.className = p.effect > 0 ? "pro" : p.effect < 0 ? "con" : "neutral";
        li.innerHTML = `<span aria-hidden="true"></span><span class="sr-only"></span>`;
        li.firstChild.textContent = p.effect > 0 ? "▲" : p.effect < 0 ? "▼" : "•";
        li.lastChild.textContent = p.effect > 0 ? "For: " : p.effect < 0 ? "Against: " : "";
        li.append(p.text);
        ul.append(li);
      }
      for (const cv of v.caveats || []) {
        const li = document.createElement("li");
        li.className = "caveat";
        li.innerHTML = `<span aria-hidden="true">!</span>`;
        li.append(cv);
        ul.append(li);
      }
      c.append(actionBar([s.symbol], { trends: false,
        prompt: `Trends rates ${s.symbol} "${v.label}". Explain what is behind that, and what the signals can't tell me.` }));
      grid.append(c);
    }
    return sec;
  }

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
    if (syms.some((x) => x.verdict)) out.append(renderVerdicts(syms, colorOf, r.verdict_rules));
    // Headlines load on their own so the report never waits for the news feeds.
    out.append(loadCompanies(api, order, { title: "Company snapshot", actions: { trends: false } }));
    out.append(loadNews(api, order, { colorOf, limit: 3, title: "Recent news" }));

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
    /** Replace the symbols (e.g. from the Watchlist) and run the report. */
    show(symbols) {
      st.symbols = [...new Set(symbols)].slice(0, max());
      renderChips(); save();
      if (st.options) run();
    },
  };
}
