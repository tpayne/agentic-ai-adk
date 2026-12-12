// watchlist.js — symbols you follow, saved in this browser, with a one-glance table:
// price, today's move, 52-week position, valuation, next earnings, analyst view and the news tone.
// Data: GET /api/company and GET /api/news (8 symbols per call). Nothing is sent anywhere else.
import { companyCard, money } from "./company.js";
import { renderNews } from "./news.js";
import { term } from "./glossary.js";
import { watchlistChanged } from "./actions.js";

const $ = (id) => document.getElementById(id);
const MAX = 24;
const RE = /^\^?[A-Z0-9][A-Z0-9.\-=]{0,14}$/;

export function parseList(raw) {
  try {
    const v = JSON.parse(raw || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string" && RE.test(x)).slice(0, MAX) : [];
  } catch { return []; }
}

/** Value a column sorts by (null = no data, always listed last). */
export const SORTS = {
  symbol: (s) => s,
  price: (s, c) => c.price,
  today: (s, c) => c.day_change_percent,
  week52: (s, c) => c.week52_position,
  pe: (s, c) => c.pe_trailing,
  yield: (s, c) => c.dividend_yield,
  earnings: (s, c) => c.next_earnings,
  analysts: (s, c) => c.analysts?.upside,
  news: (s, c, n) => (n?.counts ? n.counts.positive - n.counts.negative : null),
};

/** The list in display order: by `sort` ({key, dir: 1 | -1}) or, without one, as added. */
export function sortList(list, sort, company = {}, news = {}) {
  const get = SORTS[sort?.key];
  if (!get) return [...list];
  const v = (s) => get(s, company[s] || {}, news[s]);
  return [...list].sort((a, b) => {
    const x = v(a), y = v(b);
    if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1;
    return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
  });
}

/**
 * Price moves since the last visit. `seen` is {day, prices} saved at the first load of a day; when a
 * new day starts it becomes the baseline. Returns {seen, base, moves: [{symbol, change}]}, biggest first.
 */
export function sinceLastVisit(seen, base, prices, today) {
  if (!seen || seen.day !== today) { base = seen || null; seen = { day: today, prices: {} }; }
  for (const [s, p] of Object.entries(prices)) if (p != null && seen.prices[s] == null) seen.prices[s] = p;
  const moves = [];
  for (const [s, p] of Object.entries(prices)) {
    const was = base?.prices?.[s];
    if (p != null && was) moves.push({ symbol: s, change: p / was - 1 });
  }
  moves.sort((a, b) => Math.abs(b.change) - Math.abs(a.change));
  return { seen, base, moves };
}

const readJSON = (raw) => { try { return JSON.parse(raw || "null"); } catch { return null; } };

/** Split into the API's 8-symbol batches. */
export function batches(list, n = 8) {
  const out = [];
  for (let i = 0; i < list.length; i += n) out.push(list.slice(i, i + n));
  return out;
}

export function initWatchlist({ api, store, openTrends }) {
  let list = parseList(store.get("watchlist"));
  const data = { company: {}, news: {} };
  const status = $("wl-status");
  const save = () => store.set("watchlist", JSON.stringify(list));
  let sort = readJSON(store.get("wl.sort"));
  let loaded = false;

  /** Add symbols (a string like "AAPL MSFT" or an array). Returns {error} if they can't be added. */
  function add(raw) {
    const syms = (Array.isArray(raw) ? raw : raw.split(/[\s,;]+/)).map((s) => String(s).toUpperCase()).filter(Boolean);
    const fail = (error) => { status.textContent = error; return { error }; };
    const bad = syms.filter((s) => !RE.test(s));
    if (bad.length) return fail(`Not a ticker symbol: ${bad.join(", ")}`);
    const fresh = [...new Set(syms)].filter((s) => !list.includes(s));
    if (list.length + fresh.length > MAX) return fail(`The watchlist holds up to ${MAX} symbols.`);
    list.push(...fresh);
    save();
    render();
    if (loaded) load(fresh);           // otherwise everything loads when the view is first shown
    watchlistChanged();
    return {};
  }

  function remove(s) {
    list = list.filter((x) => x !== s);
    delete data.company[s]; delete data.news[s];
    save(); render();
    watchlistChanged();
  }

  async function load(syms = list) {
    if (!syms.length) { render(); return; }
    status.textContent = `Loading ${syms.length} symbol${syms.length === 1 ? "" : "s"}…`;
    const jobs = [];
    for (const b of batches(syms)) {
      const q = encodeURIComponent(b.join(","));
      jobs.push(api(`/api/company?symbols=${q}`).then((d) => Object.assign(data.company, d.results)).catch(() => {}));
      jobs.push(api(`/api/news?symbols=${q}&limit=5`).then((d) => Object.assign(data.news, d.results)).catch(() => {}));
    }
    await Promise.all(jobs);
    noteMoves();
    const missing = syms.filter((s) => !data.company[s]);
    status.textContent = missing.length ? `No data for ${missing.join(", ")} right now.` :
      `Updated ${new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}.`;
    render();
  }

  function render() {
    const out = $("wl-results");
    out.innerHTML = "";
    $("wl-actions").hidden = !list.length;
    if (!list.length) {
      out.innerHTML = `<div class="card wl-empty"><p>Your watchlist is empty. Add symbols above — e.g. <button type="button" class="linkish" data-add="AAPL MSFT KO">AAPL, MSFT, KO</button> or <button type="button" class="linkish" data-add="BP.L SHEL.L HSBA.L">BP.L, SHEL.L, HSBA.L</button>.</p><p class="muted small">It's saved in this browser only.</p></div>`;
      out.querySelectorAll("[data-add]").forEach((b) => b.addEventListener("click", () => add(b.dataset.add)));
      return;
    }
    if (moves.length) out.append(movesCard());
    const card = document.createElement("div");
    card.className = "card table-card";
    card.innerHTML = `<div class="table-scroll"><table class="data wl"><thead><tr></tr></thead><tbody></tbody></table></div>`;
    const head = card.querySelector("thead tr");
    // [heading, class, glossary key, sort key, first click sorts descending?]
    const cols = [["Symbol", "", null, "symbol", false], ["Price", "num", null, "price", true],
      ["Today", "num", null, "today", true], ["52-week", "", "week52", "week52", true],
      ["P/E", "num", "pe", "pe", false], ["Yield", "num", "dividend_yield", "yield", true],
      ["Next earnings", "", "earnings", "earnings", false], ["Analysts", "", "analysts", "analysts", true],
      ["News", "", null, "news", true], ["", "", null, null, false]];
    for (const [h, cls, gloss, key, desc] of cols) {
      const th = document.createElement("th");
      th.className = cls;
      if (key) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "sort";
        const on = sort?.key === key;
        b.textContent = h;
        const arrow = document.createElement("span");
        arrow.setAttribute("aria-hidden", "true");
        arrow.textContent = on ? (sort.dir > 0 ? " ↑" : " ↓") : "";
        b.append(arrow);
        th.setAttribute("aria-sort", on ? (sort.dir > 0 ? "ascending" : "descending") : "none");
        b.addEventListener("click", () => {
          sort = on ? { key, dir: -sort.dir } : { key, dir: desc ? -1 : 1 };
          store.set("wl.sort", JSON.stringify(sort));
          render();
          $("wl-results").querySelector(`th[aria-sort]:not([aria-sort="none"]) button`)?.focus();
        });
        th.append(b);
        if (gloss) th.append(term("", gloss).querySelector(".info-btn") || "");
      } else th.textContent = h;
      head.append(th);
    }
    if (sort) {
      const reset = document.createElement("button");
      reset.type = "button";
      reset.className = "linkish small wl-unsort";
      reset.textContent = "Back to your order";
      reset.addEventListener("click", () => { sort = null; store.set("wl.sort", ""); render(); });
      card.prepend(reset);
    }
    const tb = card.querySelector("tbody");
    for (const s of sortList(list, sort, data.company, data.news)) {
      const c = data.company[s] || {}, n = data.news[s];
      const row = tb.insertRow();
      const name = row.insertCell();
      name.innerHTML = `<button type="button" class="linkish sym"></button><div class="muted small"></div>`;
      name.querySelector("button").textContent = s;
      name.querySelector("button").setAttribute("aria-label", `Show details for ${s}`);
      name.querySelector("button").addEventListener("click", () => detail(s));
      name.querySelector("div").textContent = c.name || (c.error ? "no data" : "");
      const cell = (text, cls = "num") => { const td = row.insertCell(); td.className = cls; td.textContent = text; return td; };
      cell(money(c.price, c.currency));
      const ch = cell(c.day_change_percent == null ? "—" : `${c.day_change_percent >= 0 ? "▲" : "▼"} ${Math.abs(c.day_change_percent).toFixed(2)}%`);
      if (c.day_change_percent != null) ch.classList.add(c.day_change_percent >= 0 ? "up" : "down");
      const r = row.insertCell();
      if (c.week52_position != null) {
        const pos = Math.max(0, Math.min(1, c.week52_position));   // price can sit just outside the range
        r.innerHTML = `<span class="mini-range" role="img"><span></span></span>`;
        r.firstChild.firstChild.style.left = `${pos * 100}%`;
        r.firstChild.setAttribute("aria-label", `${Math.round(pos * 100)}% of the way from the 52-week low to the high`);
        r.title = `${money(c.week52_low, c.currency)} – ${money(c.week52_high, c.currency)}`;
      } else r.textContent = "—";
      cell(c.pe_trailing == null ? "—" : c.pe_trailing.toFixed(1));
      cell(c.dividend_yield == null ? "—" : `${(c.dividend_yield * 100).toFixed(2)}%`);
      cell(c.next_earnings ? new Date(`${c.next_earnings}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "—", "");
      const a = c.analysts || {};
      cell(a.consensus ? `${a.consensus}${a.upside != null ? ` · ${a.upside >= 0 ? "+" : ""}${(a.upside * 100).toFixed(0)}%` : ""}` : "—", "");
      const nc = row.insertCell();
      if (n?.counts) {
        nc.innerHTML = `<span class="pos">▲ ${n.counts.positive}</span> <span class="neg">▼ ${n.counts.negative}</span>`;
        nc.setAttribute("aria-label", `${n.counts.positive} positive and ${n.counts.negative} negative recent headlines`);
      } else nc.textContent = "—";
      const act = row.insertCell();
      act.className = "wl-act";
      act.innerHTML = `<button type="button" class="btn small">Trends</button><button type="button" class="wl-remove" title="Remove">×</button>`;
      act.firstChild.setAttribute("aria-label", `Open ${s} in Trends`);
      act.firstChild.addEventListener("click", () => openTrends([s]));
      act.lastChild.setAttribute("aria-label", `Remove ${s} from the watchlist`);
      act.lastChild.addEventListener("click", () => remove(s));
    }
    out.append(card);
    const d = document.createElement("div");
    d.id = "wl-detail";
    out.append(d);
  }

  // "Since your last visit": prices at the first load of each day; the previous day's are the baseline.
  let moves = [], baseDay = null;
  function noteMoves() {
    const prices = Object.fromEntries(list.map((s) => [s, data.company[s]?.price ?? null]));
    const r = sinceLastVisit(readJSON(store.get("wl.seen")), readJSON(store.get("wl.base")), prices,
      new Date().toISOString().slice(0, 10));
    store.set("wl.seen", JSON.stringify(r.seen));
    store.set("wl.base", r.base ? JSON.stringify(r.base) : "");
    moves = r.moves.filter((m) => Math.abs(m.change) >= 0.0005 && list.includes(m.symbol));
    baseDay = r.base?.day || null;
  }
  function movesCard() {
    const box = document.createElement("div");
    box.className = "card wl-moves";
    const when = new Date(`${baseDay}T00:00:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    box.innerHTML = `<b></b> <span class="wl-move-list"></span>`;
    box.querySelector("b").textContent = `Since your last visit (${when}):`;
    const ul = box.querySelector(".wl-move-list");
    for (const m of moves.slice(0, 8)) {
      const sp = document.createElement("span");
      sp.className = m.change >= 0 ? "up" : "down";
      sp.textContent = `${m.change >= 0 ? "▲" : "▼"} ${m.symbol} ${Math.abs(m.change * 100).toFixed(1)}%`;
      ul.append(sp);
    }
    if (moves.length > 8) ul.append(` and ${moves.length - 8} more`);
    return box;
  }

  function detail(s) {
    const d = $("wl-detail");
    d.innerHTML = "";
    const h = document.createElement("h3");
    h.textContent = s;
    h.className = "wl-detail-h";
    d.append(h);
    if (data.company[s]) d.append(companyCard(data.company[s]));
    if (data.news[s]) d.append(renderNews({ results: { [s]: data.news[s] } }, { perSymbol: 5, title: "Recent news" }));
    d.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  $("wl-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const inp = $("wl-symbol");
    if (inp.value.trim()) add(inp.value.trim());
    inp.value = "";
  });
  $("wl-refresh").addEventListener("click", () => load());
  $("wl-trends").addEventListener("click", () => openTrends(list.slice(0, 8)));
  render();
  return {
    /** Called when the view is shown: load once, then on Refresh. */
    shown() { if (!loaded) { loaded = true; load(); } },
    add,
    has: (s) => list.includes(s),
  };
}
