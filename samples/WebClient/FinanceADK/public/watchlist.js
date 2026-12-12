// watchlist.js — symbols you follow, saved in this browser, with a one-glance table:
// price, today's move, 52-week position, valuation, next earnings, analyst view and the news tone.
// Data: GET /api/company and GET /api/news (8 symbols per call). Nothing is sent anywhere else.
import { companyCard, money } from "./company.js";
import { renderNews } from "./news.js";
import { term } from "./glossary.js";

const $ = (id) => document.getElementById(id);
const MAX = 24;
const RE = /^\^?[A-Z0-9][A-Z0-9.\-=]{0,14}$/;

export function parseList(raw) {
  try {
    const v = JSON.parse(raw || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string" && RE.test(x)).slice(0, MAX) : [];
  } catch { return []; }
}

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

  function add(raw) {
    const syms = raw.toUpperCase().split(/[\s,;]+/).filter(Boolean);
    const bad = syms.filter((s) => !RE.test(s));
    if (bad.length) { status.textContent = `Not a ticker symbol: ${bad.join(", ")}`; return; }
    const fresh = syms.filter((s) => !list.includes(s));
    if (list.length + fresh.length > MAX) { status.textContent = `The watchlist holds up to ${MAX} symbols.`; return; }
    list.push(...fresh);
    save();
    render();
    load(fresh);
  }

  function remove(s) {
    list = list.filter((x) => x !== s);
    delete data.company[s]; delete data.news[s];
    save(); render();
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
    const card = document.createElement("div");
    card.className = "card table-card";
    card.innerHTML = `<div class="table-scroll"><table class="data wl"><thead><tr></tr></thead><tbody></tbody></table></div>`;
    const head = card.querySelector("thead tr");
    const cols = [["Symbol", "", null], ["Price", "num", null], ["Today", "num", null], ["52-week", "", "week52"],
      ["P/E", "num", "pe"], ["Yield", "num", "dividend_yield"], ["Next earnings", "", "earnings"],
      ["Analysts", "", "analysts"], ["News", "", null], ["", "", null]];
    for (const [h, cls, key] of cols) {
      const th = document.createElement("th");
      th.className = cls;
      th.append(key ? term(h, key) : document.createTextNode(h));
      head.append(th);
    }
    const tb = card.querySelector("tbody");
    for (const s of list) {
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
        r.innerHTML = `<span class="mini-range" role="img"><span></span></span>`;
        r.firstChild.firstChild.style.left = `${c.week52_position * 100}%`;
        r.firstChild.setAttribute("aria-label", `${Math.round(c.week52_position * 100)}% of the way from the 52-week low to the high`);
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
  let loaded = false;
  return {
    /** Called when the view is shown: load once, then on Refresh. */
    shown() { if (!loaded) { loaded = true; load(); } },
  };
}
