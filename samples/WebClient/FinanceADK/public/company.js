// company.js — company snapshot cards (Trends, Watchlist, Chat). Data: GET /api/company.
import { term } from "./glossary.js";
import { actionBar } from "./actions.js";

const SYMBOL = { USD: "$", GBP: "£", EUR: "€", JPY: "¥", CHF: "CHF ", CAD: "C$", AUD: "A$" };

/** A price in the listing's currency; London quotes in pence (GBp) show as "541.3p". */
export function money(v, currency, dp = 2) {
  if (v == null || !Number.isFinite(v)) return "—";
  if (currency === "GBp" || currency === "GBX") return `${v.toLocaleString(undefined, { maximumFractionDigits: 1 })}p`;
  const s = SYMBOL[currency] ?? (currency ? `${currency} ` : "");
  return `${s}${v.toLocaleString(undefined, { minimumFractionDigits: dp, maximumFractionDigits: dp })}`;
}

/** 4.92e12 -> "$4.92T" (market cap is quoted in pounds, not pence, for London listings). */
export function bigMoney(v, currency) {
  if (v == null || !Number.isFinite(v)) return "—";
  const c = currency === "GBp" || currency === "GBX" ? "GBP" : currency;
  const units = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]];
  const [d, u] = units.find(([x]) => Math.abs(v) >= x) || [1, ""];
  return `${SYMBOL[c] ?? (c ? `${c} ` : "")}${(v / d).toFixed(v / d >= 100 ? 0 : 2)}${u}`;
}

const pct = (v, dp = 1) => (v == null || !Number.isFinite(v) ? "—" : `${(v * 100).toFixed(dp)}%`);
const num = (v, dp = 1) => (v == null || !Number.isFinite(v) ? "—" : v.toFixed(dp));

function fact(label, key, value) {
  const d = document.createElement("div");
  d.className = "fact";
  const dt = document.createElement("dt");
  dt.append(term(label, key));
  const dd = document.createElement("dd");
  dd.textContent = value;
  d.append(dt, dd);
  return d;
}

/** One company card. */
export function companyCard(c, { actions = {} } = {}) {
  const card = document.createElement("article");
  card.className = "card company-card";
  if (c.error) {
    card.innerHTML = `<header><b></b></header><p class="muted small"></p>`;
    card.querySelector("b").textContent = c.symbol;
    card.querySelector("p").textContent = c.error;
    return card;
  }
  card.innerHTML = `<header><div><b class="sym"></b> <span class="nm"></span><div class="muted small sub"></div></div>
    <div class="px"><span class="price"></span><span class="chg"></span></div></header>
    <dl class="facts"></dl><div class="range"></div><p class="analysts small"></p>`;
  card.querySelector(".sym").textContent = c.symbol;
  card.querySelector(".nm").textContent = c.name || "";
  card.querySelector(".sub").textContent = [c.sector, c.industry, c.exchange, c.type && c.type !== "equity" ? c.type.toUpperCase() : ""]
    .filter(Boolean).join(" · ");
  card.querySelector(".price").textContent = money(c.price, c.currency);
  const chg = card.querySelector(".chg");
  if (c.day_change_percent != null) {
    const up = c.day_change_percent >= 0;
    chg.className = `chg ${up ? "up" : "down"}`;
    chg.textContent = `${up ? "▲" : "▼"} ${Math.abs(c.day_change_percent).toFixed(2)}% today`;
  }
  const facts = card.querySelector(".facts");
  facts.append(
    fact("Market cap", "market_cap", bigMoney(c.market_cap, c.currency)),
    fact("P/E", "pe", c.pe_trailing == null && c.pe_forward == null ? "—"
      : `${num(c.pe_trailing)}${c.pe_forward != null ? ` · fwd ${num(c.pe_forward)}` : ""}`),
    fact("Dividend yield", "dividend_yield", pct(c.dividend_yield, 2)),
    fact("Beta", "beta", num(c.beta, 2)),
    fact("Price/book", "price_to_book", num(c.price_to_book)),
    fact("Next earnings", "earnings", c.next_earnings
      ? new Date(`${c.next_earnings}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—"),
  );
  const range = card.querySelector(".range");
  if (c.week52_low != null && c.week52_high != null) {
    range.innerHTML = `<div class="rl"></div><div class="bar" role="img"><span class="dot"></span></div>
      <div class="ends small muted"><span></span><span></span></div>`;
    range.querySelector(".rl").append(term("52-week range", "week52"));
    const p = Math.max(0, Math.min(1, c.week52_position ?? 0.5));
    range.querySelector(".dot").style.left = `${p * 100}%`;
    range.querySelector(".bar").setAttribute("aria-label",
      `Price ${money(c.price, c.currency)} is ${Math.round(p * 100)}% of the way from the 52-week low to the high`);
    const [lo, hi] = range.querySelectorAll(".ends span");
    lo.textContent = `Low ${money(c.week52_low, c.currency)}`;
    hi.textContent = `High ${money(c.week52_high, c.currency)}`;
  } else range.remove();
  const a = c.analysts || {};
  const an = card.querySelector(".analysts");
  if (a.consensus || a.target_mean != null) {
    an.append(term("Analysts", "analysts"));
    const t = document.createElement("span");
    const bits = [];
    if (a.consensus) bits.push(`${a.consensus[0].toUpperCase()}${a.consensus.slice(1)}${a.count ? ` (${a.count})` : ""}`);
    if (a.target_mean != null) {
      bits.push(`mean target ${money(a.target_mean, c.currency)}${a.upside != null ? ` (${a.upside >= 0 ? "+" : ""}${(a.upside * 100).toFixed(1)}%)` : ""}`);
    }
    t.textContent = `: ${bits.join(" · ")}`;
    an.append(t);
  } else an.remove();
  if (c.summary) {
    const det = document.createElement("details");
    det.className = "about";
    det.innerHTML = "<summary>About</summary><p class=\"small\"></p>";
    det.querySelector("p").textContent = c.summary.length >= 600 ? `${c.summary.replace(/\s+\S*$/, "")}…` : c.summary;
    card.append(det);
  }
  if (actions) card.append(actionBar([c.symbol], actions));   // actions: false for none
  return card;
}

/** Section of cards from an /api/company response. */
export function renderCompanies(data, { order = null, title = "Company snapshot", compact = false, actions = {} } = {}) {
  const sec = document.createElement("section");
  sec.className = `companies${compact ? " compact" : ""}`;
  sec.setAttribute("aria-label", title);
  sec.innerHTML = `<h3></h3><div class="company-grid"></div><p class="muted small company-foot"></p>`;
  sec.querySelector("h3").textContent = title;
  const res = data?.results || {};
  for (const s of (order || Object.keys(res)).filter((x) => res[x])) sec.querySelector(".company-grid").append(companyCard(res[s], { actions }));
  sec.querySelector(".company-foot").textContent =
    "Yahoo Finance data. Analyst figures are the published consensus — a view, not advice." +
    (data?.unavailable?.length ? ` Unavailable: ${data.unavailable.join(", ")}.` : "");
  return sec;
}

/** Placeholder now, the cards when /api/company answers. Symbols that aren't companies (^GSPC) still get a card. */
export function loadCompanies(api, symbols, opts = {}) {
  const box = document.createElement("div");
  box.className = "company-slot";
  const syms = [...new Set(symbols)].slice(0, 8);
  if (!syms.length) return box;
  box.innerHTML = `<p class="muted small">Loading company snapshot…</p>`;
  api(`/api/company?symbols=${encodeURIComponent(syms.join(","))}`)
    .then((d) => box.replaceChildren(renderCompanies(d, { order: syms, ...opts })))
    .catch((e) => {
      box.innerHTML = `<p class="muted small"></p>`;
      box.firstChild.textContent = e.status === 503 ? "Company data is unavailable right now." : `Could not load company data: ${e.message}`;
    });
  return box;
}
