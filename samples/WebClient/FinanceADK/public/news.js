// news.js — "Recent news" cards shared by the Trends, Portfolio and Chat views.
// Data: GET /api/news (Yahoo Finance + BBC / Sky business RSS). Each headline links to the source,
// with a concise summary and an arrow: ▲ green = likely positive for the share price,
// ▼ red = likely negative, ▬ grey = neutral. Sentiment is rule-based from the wording.

const ARROW = { positive: "▲", negative: "▼", neutral: "▬" };
const WORD = { positive: "Positive", negative: "Negative", neutral: "Neutral" };

/** "3h ago", "2 days ago", "5 Nov" */
export function ago(iso, now = Date.now()) {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "";
  const m = Math.max(0, Math.round((now - t) / 60000));
  if (m < 60) return `${m || 1} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.round(h / 24);
  if (d < 14) return `${d} day${d === 1 ? "" : "s"} ago`;
  return new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: d > 300 ? "numeric" : undefined });
}

/** Only http(s) links are rendered as links. */
export function safeUrl(u) {
  try { const p = new URL(u); return p.protocol === "http:" || p.protocol === "https:" ? p.href : null; } catch { return null; }
}

function item(n) {
  const li = document.createElement("li");
  const label = n.sentiment?.label || "neutral";
  li.className = `news-item ${label}`;
  li.innerHTML = `<span class="arrow" role="img"></span><div><a target="_blank" rel="noopener noreferrer"></a>
    <p class="news-sum"></p><small class="news-meta"></small></div>`;
  const arrow = li.querySelector(".arrow");
  arrow.textContent = ARROW[label] || "▬";
  arrow.setAttribute("aria-label", `${WORD[label]} for the share price`);
  arrow.title = `${WORD[label]} for the share price (rule-based from the wording)`;
  const a = li.querySelector("a");
  a.textContent = n.title;
  const url = safeUrl(n.url);
  if (url) a.href = url; else a.removeAttribute("target");
  const sum = li.querySelector(".news-sum");
  if (n.summary) sum.textContent = n.summary; else sum.remove();
  li.querySelector(".news-meta").textContent =
    [n.publisher, ago(n.published), n.kind === "video" ? "video" : ""].filter(Boolean).join(" · ");
  return li;
}

/**
 * Build the news section from an /api/news response.
 * opts.order: symbols in display order; opts.colorOf(symbol) -> chart colour dot (optional);
 * opts.perSymbol: headlines shown per symbol; opts.title.
 */
export function renderNews(data, { order = null, colorOf = null, perSymbol = 4, title = "Recent news", compact = false } = {}) {
  const sec = document.createElement("section");
  sec.className = `news${compact ? " compact" : ""}`;
  sec.setAttribute("aria-label", title);
  sec.innerHTML = `<h3></h3><div class="news-grid"></div><p class="muted small news-foot"></p>`;
  sec.querySelector("h3").textContent = title;
  const grid = sec.querySelector(".news-grid");
  const results = data?.results || {};
  const syms = (order || Object.keys(results)).filter((s) => results[s]);
  const sources = new Set();
  for (const s of syms) {
    const r = results[s];
    (r.sources || []).forEach((x) => sources.add(x));
    const card = document.createElement("article");
    card.className = "card news-card";
    card.innerHTML = `<header><span class="sym"><i></i><b></b></span><small class="nm"></small><span class="tally"></span></header><ul></ul>`;
    const dot = card.querySelector("i");
    if (colorOf) dot.style.background = colorOf(s); else dot.remove();
    card.querySelector("b").textContent = s;
    card.querySelector(".nm").textContent = r.name && r.name !== s ? r.name : "";
    const c = r.counts || {};
    const tally = card.querySelector(".tally");
    if (r.items?.length) {
      tally.innerHTML = `<span class="pos">▲ ${c.positive || 0}</span><span class="neg">▼ ${c.negative || 0}</span>`;
      tally.setAttribute("aria-label", `${c.positive || 0} positive, ${c.negative || 0} negative, ${c.neutral || 0} neutral headlines`);
    }
    const ul = card.querySelector("ul");
    for (const n of (r.items || []).slice(0, perSymbol)) ul.append(item(n));
    if (!r.items?.length) {
      const li = document.createElement("li");
      li.className = "news-none muted";
      li.textContent = `No recent headlines found that mention ${r.name || s}.`;
      ul.append(li);
    }
    grid.append(card);
  }
  const missing = data?.unavailable || [];
  sec.querySelector(".news-foot").textContent =
    (sources.size ? `Sources: ${[...sources].join(", ")}. ` : "") +
    "▲ / ▼ is rule-based from the headline wording — a quick guide, not a forecast or financial advice." +
    (missing.length ? ` News unavailable for: ${missing.join(", ")}.` : "");
  return sec;
}

/** Placeholder now, then the news section when /api/news answers (never blocks the caller). */
export function loadNews(api, symbols, { limit = 4, ...opts } = {}) {
  const box = document.createElement("div");
  box.className = "news-slot";
  const syms = [...new Set(symbols)].slice(0, 8);
  if (!syms.length) return box;
  box.innerHTML = `<p class="muted small news-loading">Loading recent news…</p>`;
  api(`/api/news?symbols=${encodeURIComponent(syms.join(","))}&limit=${limit}`)
    .then((d) => box.replaceChildren(renderNews(d, { order: syms, perSymbol: limit, ...opts })))
    .catch((e) => {
      box.innerHTML = `<p class="muted small"></p>`;
      box.firstChild.textContent = e.status === 503 ? "News is unavailable right now." : `Could not load news: ${e.message}`;
    });
  return box;
}
