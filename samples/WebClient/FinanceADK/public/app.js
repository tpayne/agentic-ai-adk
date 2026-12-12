// app.js — Finance Agent web client (vanilla JS, no build step).
// Talks to finance_api: POST /api/chat/stream returns text/event-stream, which
// is read with fetch() + ReadableStream (EventSource cannot POST).
import { renderMarkdown } from "./markdown.js";
import { lineChart, portfolioCard } from "./charts.js";
import { initTrends } from "./trends.js";
import { initPortfolio, renderRiskPortfolio } from "./portfolio.js";
import { SentHistory, predict, shortName } from "./composer.js";
import { renderNews } from "./news.js";
import { renderCompanies } from "./company.js";
import { initWatchlist } from "./watchlist.js";
import { setActions } from "./actions.js";

const $ = (id) => document.getElementById(id);
const store = {
  get(k, d = "") { try { return localStorage.getItem(`finance.${k}`) ?? d; } catch { return d; } },
  set(k, v) { try { v ? localStorage.setItem(`finance.${k}`, v) : localStorage.removeItem(`finance.${k}`); } catch { /* private mode */ } },
};

const cleanBase = (u) => (u || "").trim().replace(/\/+$/, "");

/** The Finance server's default address (python -m finance_api). */
const DEFAULT_SERVER = "http://127.0.0.1:8080";

/**
 * Where the Finance API lives (same idea as samples/WebClient/ProcessEngineering):
 * - a server saved in Connection settings, if any;
 * - otherwise "" = the server this page was loaded from (the Finance server hosts this
 *   client at /). If that turns out not to be a Finance server (the page was served by
 *   e.g. python3 -m http.server), connect() falls back to DEFAULT_SERVER.
 */
function resolveApiBase() {
  return cleanBase(store.get("base"));
}

/** Where requests go, for messages: the chosen server, or this page's own server. */
const apiLabel = () => state.base || location.origin;

/** API keys are stored per API address, so a key is only ever sent to the API it was saved for. */
const keyFor = (base) => store.get(`key@${base}`);

// One-time migration: a key saved before keys were per-address belongs to the saved address.
if (store.get("key")) {
  const b = cleanBase(store.get("base"));
  if (!keyFor(b)) store.set(`key@${b}`, store.get("key"));
  store.set("key", "");
}

const state = {
  base: resolveApiBase(),
  key: "",                       // set just below, for this API address only
  userId: store.get("user") || (() => { const u = "web_" + Math.random().toString(36).slice(2, 10); store.set("user", u); return u; })(),
  sessionId: store.get("session"),
  model: store.get("model"),     // chosen model ("" = the server's default)
  info: null,
  busy: false,
  abort: null,
  agentDescriptions: {},
};

const TOOL_LABELS = {
  get_last_stock_price: "Latest price", get_aggregated_stock_data: "Price history",
  get_major_index_symbols: "Index constituents", get_risk_free_rate: "Risk-free rate",
  get_historical_market_return: "Market return", calculate_beta_and_volatility: "Beta & volatility",
  calculate_capm_expected_return: "CAPM", compare_key_metrics: "Compare metrics",
  calculate_sharpe_ratio: "Sharpe ratio", calculate_sortino_ratio: "Sortino ratio",
  calculate_treynor_ratio: "Treynor ratio", calculate_jensens_alpha: "Jensen's alpha",
  calculate_correlation_matrix: "Correlation matrix", generate_time_series_chart_data: "Chart data",
  get_technical_indicators: "RSI / MACD / SMA", get_on_balance_volume: "On-balance volume",
  calculate_ebitda: "EBITDA", get_pe_ratio: "P/E ratio", calculate_piotroski_f_score: "Piotroski F-Score",
  calculate_peg_ratio: "PEG ratio", get_daily_returns: "Daily returns",
  build_index_portfolio: "Build & review portfolio", review_portfolio_recommendation: "Portfolio QA review",
  recommend_portfolio: "Risk-level portfolio", get_trend_report: "Trend report",
};
state.key = keyFor(state.base);

const prettyAgent = (n) => (n || "").replace(/_/g, " ").replace(/ Agent$/, "");

// ---------------------------------------------------------------- HTTP
function headers(json = true) {
  const h = {};
  if (json) h["Content-Type"] = "application/json";
  if (state.key) h["X-API-Key"] = state.key;
  return h;
}
async function api(path, opts = {}) {
  const r = await fetch(state.base + path, { ...opts, headers: { ...headers(!!opts.body), ...(opts.headers || {}) } });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* not json */ }
    if (Array.isArray(detail)) {   // FastAPI/pydantic validation errors: [{loc, msg}, ...]
      detail = detail.map((d) => `${(d.loc || []).filter((x) => x !== "body").join(".")}: ${d.msg}`).join("; ");
    }
    const err = new Error(`${r.status} ${detail}`);
    err.status = r.status;
    throw err;
  }
  return r.json();
}

/** Download the executive-summary PowerPoint for a recommend_portfolio result. */
async function downloadReport(r) {
  const p = r.parameters || { index: r.index, risk_level: r.risk_level, period: r.period,
    holdings: Math.min(25, Math.max(5, r.holdings.length)), include_fundamentals: true };
  const res = await fetch(state.base + "/api/portfolio/report.pptx", {
    method: "POST", headers: headers(true), body: JSON.stringify(p),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch { /* not json */ }
    throw new Error(`${res.status} ${detail}`);
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] || "portfolio.pptx";
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** POST and parse a Server-Sent Events stream; calls onEvent(name, data). */
async function streamChat(body, onEvent, signal) {
  const r = await fetch(state.base + "/api/chat/stream", {
    method: "POST", headers: headers(), body: JSON.stringify(body), signal,
  });
  if (!r.ok || !r.body) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* ignore */ }
    throw new Error(`${r.status} ${detail}`);
  }
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value.replace(/\r\n/g, "\n");
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      let name = "message", data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith(":")) continue; // keep-alive ping
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trimStart();
      }
      if (data) {
        try { onEvent(name, JSON.parse(data)); } catch (e) { console.warn("bad SSE payload", e, data); }
      }
    }
  }
}

// ---------------------------------------------------------------- UI helpers
const transcript = $("transcript");
// Follow new output unless the user has scrolled up to read something. The
// decision is based on the user's own scroll position (captured on scroll),
// not measured after content is appended — a tall chart would otherwise
// break auto-follow.
let stick = true;
const jump = $("jump-latest");
// The floating arrow shows whenever the end of the chat is out of view.
const syncJump = () => {
  jump.style.bottom = `${$("composer").offsetHeight + 12}px`;   // just above the composer, however tall
  jump.hidden = transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 120;
};
transcript.addEventListener("scroll", () => {
  stick = transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 120;
  syncJump();
}, { passive: true });
const scroll = (force = false) => {
  if (force) stick = true;
  if (stick) transcript.scrollTop = transcript.scrollHeight;
  syncJump();
};
jump.addEventListener("click", () => {
  stick = true;
  transcript.scrollTo({ top: transcript.scrollHeight, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
});
new ResizeObserver(syncJump).observe(transcript);

/** Copy text to the clipboard; falls back to a hidden textarea where the Clipboard API is
 *  unavailable (pages served over plain http from another machine). */
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;top:-1000px;opacity:0";
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { /* not supported */ }
    ta.remove();
    return ok;
  }
}

/** A "Copy" button for one assistant reply. `getText` is read at click time. */
function copyButton(getText) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "copy-btn";
  const label = '<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8" fill="none" stroke="currentColor" stroke-width="2"/></svg><span>Copy</span>';
  b.innerHTML = label;
  b.title = "Copy this reply (Markdown text)";
  b.addEventListener("click", async () => {
    const ok = await copyText(getText());
    b.querySelector("span").textContent = ok ? "Copied" : "Copy failed";
    b.classList.toggle("ok", ok);
    clearTimeout(b._t);
    b._t = setTimeout(() => { b.innerHTML = label; b.classList.remove("ok"); }, 1600);
  });
  return b;
}

function setStatus(kind, text) {
  $("status").className = `status ${kind}`;
  $("status-text").textContent = text;
}
function setActiveAgent(name) {
  document.querySelectorAll("#agents li").forEach((li) => li.classList.toggle("active", li.dataset.name === name));
}
function setBusy(b) {
  state.busy = b;
  // Screen readers wait while the transcript is busy, then read the finished reply once,
  // instead of re-announcing it on every streamed chunk.
  transcript.setAttribute("aria-busy", b ? "true" : "false");
  $("send").hidden = b;
  $("stop").hidden = !b;
  $("input").disabled = b;
  if (!b) { setActiveAgent(null); $("input").focus(); }
}
function setSessionLabel() {
  $("session-label").textContent = state.sessionId ? `session ${state.sessionId.slice(0, 8)}` : "";
}

function addUser(text) {
  $("empty")?.remove();
  const m = document.createElement("div");
  m.className = "msg user";
  const b = document.createElement("div");
  b.className = "bubble";
  b.textContent = text;
  m.append(b);
  transcript.append(m);
  scroll(true);
}

/** An assistant turn: activity log + one or more message bubbles + attachments. */
function newTurn() {
  $("empty")?.remove();
  const root = document.createElement("div");
  root.className = "msg assistant";
  const meta = document.createElement("div");
  meta.className = "meta";
  const activity = document.createElement("details");
  activity.className = "activity";
  activity.innerHTML = `<summary>Working…</summary><ol class="steps"></ol>`;
  const body = document.createElement("div");
  body.style.display = "flex"; body.style.flexDirection = "column"; body.style.gap = "10px";
  root.append(meta, activity, body);
  transcript.append(root);
  scroll(true);

  const steps = activity.querySelector(".steps");
  const toolSteps = new Map();
  let bubble = null, raw = "", bubbleAgent = null, stepCount = 0;
  const texts = new Map();   // bubble -> its Markdown source, for Copy

  const summary = (txt) => { activity.querySelector("summary").textContent = txt; };
  const addStep = (cls, html) => {
    const li = document.createElement("li");
    li.className = `step ${cls}`;
    li.innerHTML = `<span class="ic"></span><div></div>`;
    li.querySelector("div").innerHTML = html;
    steps.append(li);
    stepCount++;
    scroll();
    return li;
  };
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ensureBubble = (agent) => {
    if (bubble && bubbleAgent === agent) return;
    if (bubble && frame) paint(false);          // finish the previous agent's bubble first
    bubble = document.createElement("div");
    bubble.className = "bubble md";
    bubbleAgent = agent;
    raw = "";
    body.append(bubble);
  };
  // Re-render at most once per frame while streaming (each chunk re-parses the whole reply).
  let frame = 0;
  const paint = (streaming) => {
    if (streaming) {
      if (!frame) frame = requestAnimationFrame(() => { frame = 0; if (bubble) draw(true); });
      return;
    }
    if (frame) { cancelAnimationFrame(frame); frame = 0; }
    draw(false);
  };
  const draw = (streaming) => {
    texts.set(bubble, raw);
    bubble.innerHTML = renderMarkdown(raw);
    bubble.classList.toggle("cursor", streaming);
    scroll();
  };

  return {
    agent(name) {
      setActiveAgent(name);
      meta.innerHTML = `<span class="badge">${esc(prettyAgent(name))}</span>`;
      summary(`${prettyAgent(name)} is working…`);
    },
    transfer(from, to) {
      addStep("transfer", `Routed by <b>${esc(prettyAgent(from))}</b> to <b>${esc(prettyAgent(to))}</b>`);
    },
    toolCall(d) {
      const args = Object.entries(d.args || {}).map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`).join(", ");
      const li = addStep("pending", `<code>${esc(TOOL_LABELS[d.name] || d.name)}</code> <span class="args">${esc(args.slice(0, 300))}</span>`);
      toolSteps.set(d.id || d.name, li);
      summary(`Running ${TOOL_LABELS[d.name] || d.name}…`);
    },
    toolResult(d) {
      const li = toolSteps.get(d.id || d.name) || addStep("pending", `<code>${esc(d.name)}</code>`);
      li.className = `step ${d.ok ? "done" : "fail"}`;
      const det = document.createElement("details");
      det.innerHTML = `<summary>${d.ok ? "result" : "error: " + esc((d.error || "failed").slice(0, 160))}</summary><pre class="md"><code></code></pre>`;
      det.querySelector("code").textContent = JSON.stringify(d.data ?? d.portfolio ?? d.risk_portfolio ?? d.chart ?? d.news ?? d.company ?? { error: d.error }, null, 2);
      li.querySelector("div").append(det);
      if (d.chart?.points?.length) body.append(lineChart(d.chart));
      if (d.portfolio) body.append(portfolioCard(d.portfolio));
      if (d.risk_portfolio) body.append(renderRiskPortfolio(d.risk_portfolio, { compact: true, download: downloadReport }));
      if (d.news) body.append(renderNews(d.news, { compact: true, perSymbol: 5, title: "Recent news" }));
      if (d.company) body.append(renderCompanies(d.company, { compact: true, actions: { ask: false } }));
      scroll();
    },
    delta(agent, text) {
      ensureBubble(agent);
      raw += text;
      paint(true);
    },
    message(agent, text) {
      ensureBubble(agent);
      raw = text;
      paint(false);
      bubble = null; // a later message from the same agent starts a fresh bubble
    },
    error(msg) {
      const a = document.createElement("div");
      a.className = "alert err";
      a.textContent = msg;
      body.append(a);
      scroll();
    },
    done(d) {
      if (bubble) paint(false);
      summary(stepCount ? `${stepCount} step${stepCount === 1 ? "" : "s"}` : "No tools used");
      if (!stepCount) activity.hidden = true;
      const foot = document.createElement("div");
      foot.className = "msg-foot";
      const replyText = () => [...body.querySelectorAll(".bubble.md")]
        .map((b) => texts.get(b) ?? b.innerText).filter((t) => t.trim()).join("\n\n");
      if (replyText()) foot.append(copyButton(replyText));
      if (d) {
        const s = document.createElement("div");
        s.className = "stats";
        s.textContent = (d.model ? `${d.model} · ` : "") +
          `${(d.elapsed_ms / 1000).toFixed(1)}s · ${d.llm_calls} model call${d.llm_calls === 1 ? "" : "s"}` +
          (d.tokens ? ` · ${d.tokens.toLocaleString()} tokens` : "");
        foot.append(s);
      }
      if (foot.childElementCount) root.append(foot);
      scroll();
    },
  };
}

// ---------------------------------------------------------------- actions
async function ensureSession(signal) {
  if (state.sessionId) return state.sessionId;
  const s = await api("/api/sessions", { method: "POST", body: JSON.stringify({ user_id: state.userId }) });
  // The user switched or started a conversation while this was in flight: don't overwrite it.
  if (signal?.aborted) throw new DOMException("Stopped", "AbortError");
  state.sessionId = s.session_id;
  store.set("session", s.session_id);
  setSessionLabel();
  return s.session_id;
}

async function send(text) {
  text = text.trim();
  if (!text || state.busy) return;
  sent.add(text);
  store.set("sent", JSON.stringify(sent.entries));
  addUser(text);
  setBusy(true);
  setStatus("busy", "Thinking");
  const turn = newTurn();
  state.abort = new AbortController();
  let finished = false, lastReply = null;
  try {
    const session_id = await ensureSession(state.abort.signal);
    const body = { message: text, session_id, user_id: state.userId };
    if (state.model) body.model = state.model;
    await streamChat(body, (name, d) => {
      switch (name) {
        case "session":
          if (d.session_id !== state.sessionId) { state.sessionId = d.session_id; store.set("session", d.session_id); setSessionLabel(); }
          recent.record(d.session_id, { role: "user", text });
          break;
        case "agent": turn.agent(d.name); break;
        case "transfer": turn.transfer(d.from, d.to); break;
        case "tool_call": turn.toolCall(d); break;
        case "tool_result": turn.toolResult(d); break;
        case "text_delta": turn.delta(d.agent, d.text); break;
        case "message": turn.message(d.agent, d.text); lastReply = { agent: d.agent, text: d.text }; break;
        case "error": turn.error(d.message || "Unknown error"); break;
        case "done":
          finished = true; turn.done(d);
          if (d.final_text || lastReply) recent.record(state.sessionId, { role: "assistant",
            agent: d.final_agent || lastReply?.agent, text: d.final_text || lastReply.text });
          break;
      }
    }, state.abort.signal);
    if (!finished) turn.done(null);
    setStatus("ok", "Ready");
  } catch (e) {
    if (e.name === "AbortError") { turn.error("Stopped."); turn.done(null); setStatus("ok", "Ready"); }
    else {
      turn.error(`Request failed: ${e.message}`);
      turn.done(null);
      setStatus("err", e.status === 401 ? "API key required" : "Error");
      if (e.status === 404) { state.sessionId = ""; store.set("session", ""); }
    }
  } finally {
    state.abort = null;
    setBusy(false);
  }
}

function renderMessages(messages) {
  for (const m of messages) {
    if (m.role === "user") addUser(m.text);
    else { const t = newTurn(); t.agent(m.agent); t.message(m.agent, m.text); t.done(null); }
  }
  setActiveAgent("");      // history is not a live run: no agent is working
  scroll(true);
}

/** Show the current conversation: the server's copy, or this browser's copy if the server no
 *  longer has it (sessions live in the server's memory, so a restart loses them). */
async function loadHistory() {
  if (!state.sessionId) { renderRecent(); return; }
  const id = state.sessionId;
  try {
    const h = await api(`/api/sessions/${encodeURIComponent(id)}?user_id=${encodeURIComponent(state.userId)}`);
    transcript.innerHTML = "";
    if (h.messages.length) renderMessages(h.messages); else emptyState();
  } catch (e) {
    if (e.status !== 404) throw e;
    state.sessionId = ""; store.set("session", "");          // the next message starts a new conversation
    const saved = recent.get(id);
    transcript.innerHTML = "";
    if (saved?.messages.length) {
      renderMessages(saved.messages);
      const note = document.createElement("div");
      note.className = "history-note";
      note.textContent = "The server no longer has this conversation (it was restarted), so this is the copy saved " +
        "in your browser. The agents won't remember it: your next message starts a new conversation.";
      transcript.append(note);
      scroll(true);
    } else emptyState();
  } finally {
    setSessionLabel();
    renderRecent();
  }
}

function emptyState(title = "Ask about stocks, indices and portfolios") {
  transcript.innerHTML = `<div class="empty" id="empty"><h1></h1><p>Prices, CAPM &amp; beta, Sharpe/Sortino, RSI/MACD, fundamentals, and diversified portfolios from the S&amp;P 500, NASDAQ-100, FTSE 100 and Dow Jones.</p></div>`;
  transcript.querySelector("h1").textContent = title;
}

async function openConversation(id) {
  if (state.busy) state.abort?.abort();
  location.hash = "#chat";
  route();
  $("sidebar").classList.remove("open");
  state.sessionId = id;
  store.set("session", id);
  try { await loadHistory(); } catch (e) { transcript.innerHTML = ""; emptyState("Could not load that conversation"); }
}

// ---------------------------------------------------------------- recent conversations
// The last 10 conversations, kept in this browser (localStorage) per Finance server, with a
// copy of their messages so they can still be read after the server restarts.
const RECENT_MAX = 10, RECENT_MESSAGES = 40, RECENT_TEXT = 4000;
const serverKey = () => state.base || location.origin;
const recent = {
  all() {
    try { const v = JSON.parse(store.get("recent", "[]")); return Array.isArray(v) ? v : []; } catch { return []; }
  },
  mine() { return this.all().filter((c) => c.base === serverKey()).sort((a, b) => b.updated - a.updated); },
  get(id) { return this.all().find((c) => c.id === id && c.base === serverKey()); },
  save(list) {
    list.sort((a, b) => b.updated - a.updated);
    list = list.slice(0, RECENT_MAX);
    // Stay inside the browser's storage quota: drop the oldest conversations until it fits.
    for (;;) {
      try { localStorage.setItem("finance.recent", JSON.stringify(list)); return; }
      catch { if (list.length <= 1) return; list = list.slice(0, -1); }
    }
  },
  record(id, msg) {
    if (!id || !msg?.text) return;
    const list = this.all();
    let c = list.find((x) => x.id === id && x.base === serverKey());
    if (!c) { c = { id, base: serverKey(), title: "", updated: 0, messages: [] }; list.push(c); }
    if (!c.title && msg.role === "user") c.title = msg.text.replace(/\s+/g, " ").trim().slice(0, 90);
    c.messages.push({ role: msg.role, agent: msg.agent || "", text: String(msg.text).slice(0, RECENT_TEXT) });
    c.messages = c.messages.slice(-RECENT_MESSAGES);
    c.updated = Date.now();
    this.save(list);
    renderRecent();
  },
  remove(id) {
    this.save(this.all().filter((c) => !(c.id === id && c.base === serverKey())));
    renderRecent();
  },
};

const ago = (t) => {
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const d = Math.floor(s / 86400);
  return d === 1 ? "yesterday" : d < 7 ? `${d} days ago` : new Date(t).toLocaleDateString();
};

function renderRecent() {
  const list = recent.mine().slice(0, RECENT_MAX);
  const ul = $("recent-list");
  ul.innerHTML = "";
  $("recent").hidden = !list.length;
  for (const c of list) {
    const li = document.createElement("li");
    if (c.id === state.sessionId) li.setAttribute("aria-current", "true");
    const open = document.createElement("button");
    open.type = "button";
    open.className = "recent-open";
    open.innerHTML = `<span class="recent-title"></span><span class="recent-meta"></span>`;
    open.querySelector(".recent-title").textContent = c.title || "Untitled conversation";
    const turns = c.messages.filter((m) => m.role === "user").length;
    open.querySelector(".recent-meta").textContent = `${ago(c.updated)} · ${turns} question${turns === 1 ? "" : "s"}`;
    open.title = c.title;
    open.addEventListener("click", () => openConversation(c.id));
    const del = document.createElement("button");
    del.type = "button";
    del.className = "recent-del";
    del.textContent = "×";
    del.setAttribute("aria-label", `Remove "${c.title || "Untitled conversation"}" from recent conversations`);
    del.title = "Remove from this list";
    del.addEventListener("click", () => {
      recent.remove(c.id);
      if (c.id === state.sessionId) newConversation();
    });
    li.append(open, del);
    ul.append(li);
  }
}

function newConversation() {
  if (state.busy) state.abort?.abort();
  state.sessionId = "";
  store.set("session", "");
  transcript.innerHTML = `<div class="empty" id="empty"><h1>New conversation</h1><p>Pick a sample on the left or ask anything about markets.</p></div>`;
  setSessionLabel();
  renderRecent();          // the previous conversation stays in Recent conversations
  $("input").focus();
}

/** Model picker: shown when the API offers more than one model (FINANCE_MODELS). */
function renderModels(info) {
  const models = info.models || [{ name: info.model, default: true }];
  // "" means the default; a saved name that is now the default (or no longer offered) resets to it.
  if (!models.some((m) => m.name === state.model && !m.default)) { state.model = ""; store.set("model", ""); }
  const sel = $("model-select");
  sel.innerHTML = "";
  for (const m of models) {
    const o = document.createElement("option");
    o.value = m.default ? "" : m.name;
    o.textContent = m.default ? `${m.name} (default)` : m.name;
    sel.append(o);
  }
  sel.value = state.model;
  $("model-pick").hidden = models.length < 2;
  $("model-label").textContent = currentModel();
}

function currentModel() {
  return state.model || state.info?.model || "";
}

/** Each agent's model: the chosen model for all, or the server's per-agent defaults. */
function renderAgentModels() {
  const perAgent = state.info?.agent_models || {};
  const mixed = new Set(Object.values(perAgent)).size > 1;
  for (const li of $("agents").children) {
    const m = state.model || perAgent[li.dataset.name] || "";
    const code = li.querySelector(".agent-model");
    code.textContent = m;
    code.hidden = !(mixed || state.model) || !m;   // only worth showing when models differ
  }
}

// "Try asking" starts collapsed; remember if the user opens it.
$("try-asking").open = store.get("try-open") === "1";
$("try-asking").addEventListener("toggle", () => store.set("try-open", $("try-asking").open ? "1" : ""));

$("model-select").addEventListener("change", (e) => {
  state.model = e.target.value;
  store.set("model", state.model);
  $("model-label").textContent = currentModel();
  renderAgentModels();
});

/** /api/info from the chosen server, or (nothing saved) from this page's server, then the default one. */
async function fetchInfo() {
  if (state.base) return api("/api/info");
  try {
    return await api("/api/info");      // the server that hosted this page
  } catch (e) {
    // Not a Finance server (static host: 404/HTML) or unreachable: try the default address.
    if (e.status === 401 || location.origin === DEFAULT_SERVER) throw e;
    state.base = DEFAULT_SERVER;
    state.key = keyFor(state.base);
    $("cfg-base").value = state.base;
    return api("/api/info");
  }
}

async function connect() {
  setStatus("", "Connecting");
  if (!cleanBase(store.get("base"))) { state.base = ""; state.key = keyFor(""); }   // re-detect each time
  try {
    const info = await fetchInfo();
    state.info = info;
    renderModels(info);
    $("agents").innerHTML = "";
    for (const a of info.agents) {
      const li = document.createElement("li");
      li.dataset.name = a.name;
      li.innerHTML = `<span class="pip"></span><div><div></div><small></small><code class="agent-model"></code></div>`;
      li.querySelector("div > div").textContent = prettyAgent(a.name);
      li.querySelector("small").textContent = (a.description || "").split(/[:.]/)[0];
      $("agents").append(li);
    }
    renderAgentModels();
    $("samples").innerHTML = "";
    for (const p of info.sample_prompts) {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = p;
      b.addEventListener("click", () => { $("sidebar").classList.remove("open"); send(p); });
      li.append(b);
      $("samples").append(li);
    }
    setStatus("ok", "Ready");
    loadMarketOptions();
    await loadHistory();
  } catch (e) {
    $("model-label").textContent = "offline";
    const unreachable = !e.status;   // network/CORS failure: fetch() threw
    setStatus("err", e.status === 401 ? "API key required — open Connection settings"
      : unreachable ? `Cannot reach the Finance server at ${apiLabel()} — is it running? (Connection settings)`
        : `API error (${e.message})`);
    if (e.status === 401 || unreachable) document.querySelector(".settings").open = true;
  }
}

// ---------------------------------------------------------------- views
const trends = initTrends({ api, store });
/** Put a question in the chat box (not sent: the user can edit it first). */
function toChat(prompt) {
  location.hash = "#chat";
  route();                       // show the Chat view now, so the box can be measured
  input.value = prompt;
  autosize();
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
  input.scrollTop = input.scrollHeight;
}
function openTrends(symbols) {
  location.hash = "#trends";
  route();
  trends.show(symbols);
}
const portfolio = initPortfolio({ api, store, download: downloadReport, discuss: toChat });
const watchlist = initWatchlist({ api, store, openTrends });
setActions({ watch: (syms) => watchlist.add(syms), isWatched: (s) => watchlist.has(s), trends: openTrends, ask: toChat });
let optionsLoaded = false;
async function loadMarketOptions() {
  if (optionsLoaded) return;
  try {
    const o = await api("/api/markets/options");
    trends.setOptions(o);
    portfolio.setOptions(o);
    optionsLoaded = true;
  } catch (e) { console.warn("market options unavailable", e); }
}
// ---------------------------------------------------------------- theme
// auto (follow the OS) -> light -> dark -> auto. Stored per browser.
const THEME_ICONS = {
  auto: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 0 0 18z" fill="currentColor"/></svg>',
  light: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  dark: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>',
};
function applyTheme(mode) {
  if (mode === "light" || mode === "dark") document.documentElement.dataset.theme = mode;
  else delete document.documentElement.dataset.theme;
  const label = { auto: "Auto", light: "Light", dark: "Dark" }[mode];
  $("theme").innerHTML = `${THEME_ICONS[mode]}<span>${label}</span>`;
  const desc = `Theme: ${label}${mode === "auto" ? " (follows your system setting)" : ""}. Click to change`;
  $("theme").title = desc;
  $("theme").setAttribute("aria-label", desc);   // announces the current mode
}
let theme = ["light", "dark"].includes(store.get("theme")) ? store.get("theme") : "auto";
applyTheme(theme);
$("theme").addEventListener("click", () => {
  theme = { auto: "light", light: "dark", dark: "auto" }[theme];
  store.set("theme", theme === "auto" ? "" : theme);
  applyTheme(theme);
});

const VIEWS = ["chat", "trends", "portfolio", "watchlist"];
function route() {
  const v = VIEWS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "chat";
  for (const name of VIEWS) {
    $(`view-${name}`).hidden = name !== v;
    if (name === v) $(`tab-${name}`).setAttribute("aria-current", "page");
    else $(`tab-${name}`).removeAttribute("aria-current");
  }
  document.body.dataset.view = v;
  $("sidebar").classList.remove("open");
  if (v === "chat") autosize();
  if (v === "watchlist") watchlist?.shown();
}
window.addEventListener("hashchange", route);
route();

// ---------------------------------------------------------------- wiring
const input = $("input");
// Grow the box with its text. A hidden textarea measures 0, so only size it while visible
// (route() re-runs this when the Chat view is shown).
function autosize() {
  const box = $("input");
  box.style.height = "auto";
  if (box.offsetParent !== null && box.scrollHeight) box.style.height = Math.min(box.scrollHeight + 2, 200) + "px";
}
input.addEventListener("input", autosize);

// ---- Up / Down: messages you've sent (kept in this browser, newest last)
const sent = new SentHistory((() => {
  try { const v = JSON.parse(store.get("sent", "[]")); return Array.isArray(v) ? v : []; } catch { return []; }
})());
let recalling = false;
function setInput(text) {
  recalling = true;
  input.value = text;
  input.setSelectionRange(text.length, text.length);
  input.dispatchEvent(new Event("input"));    // autosize + clear the suggestion
  recalling = false;
}
const onFirstLine = () => !input.value.slice(0, input.selectionStart).includes("\n");
const onLastLine = () => !input.value.slice(input.selectionEnd).includes("\n");

// ---- predictive text: a grey completion after the caret; Tab (or → at the end) accepts it
const ghost = $("input-ghost");
const names = new Set();                       // company names learnt from symbol lookups
let suggestion = "", lookupTimer = 0, lookupSeq = 0;
function showSuggestion() {
  const atEnd = document.activeElement === input && input.selectionStart === input.value.length &&
    input.selectionEnd === input.value.length;
  suggestion = atEnd && !state.busy ? predict(input.value, {
    history: sent.entries, samples: [...document.querySelectorAll("#samples button")].map((b) => b.textContent),
    vocabulary: [...names],
  }) : "";
  ghost.replaceChildren();
  if (suggestion) {
    const typed = document.createElement("span");
    typed.className = "typed";
    typed.textContent = input.value;
    const rest = document.createElement("span");
    rest.className = "rest";
    rest.textContent = suggestion;
    const key = document.createElement("kbd");
    key.textContent = "Tab";
    ghost.append(typed, rest, key);
    ghost.scrollTop = input.scrollTop;
  }
  $("input-hint").textContent = suggestion ? `Suggestion: ${input.value}${suggestion}. Press Tab to accept.` : "";
  if (!suggestion) learnName();
}
/** If the last word looks like the start of a company name, look it up (debounced) so the
 *  next keystroke can complete it — "Coca" -> "Coca-Cola". */
function learnName() {
  clearTimeout(lookupTimer);
  const word = (input.value.match(/([\p{L}][\p{L}\p{N}&'.-]{2,})$/u) || [])[1];
  if (!word || state.busy) return;
  const seq = ++lookupSeq;
  lookupTimer = setTimeout(async () => {
    try {
      const r = await api(`/api/symbols/search?q=${encodeURIComponent(word)}&limit=3`);
      if (seq !== lookupSeq) return;
      let added = false;
      for (const x of r.results || []) {
        const n = shortName(x.name);
        if (n.toLowerCase().startsWith(word.toLowerCase()) && n.length > word.length && !names.has(n)) {
          names.add(n); added = true;
        }
      }
      if (added && input.value.endsWith(word)) showSuggestion();
    } catch { /* lookup unavailable: no name suggestions */ }
  }, 350);
}
function acceptSuggestion() {
  if (!suggestion) return false;
  setInput(input.value + suggestion);
  return true;
}
input.addEventListener("input", () => { if (!recalling) sent.reset(); showSuggestion(); });
input.addEventListener("focus", showSuggestion);
input.addEventListener("blur", () => { suggestion = ""; ghost.replaceChildren(); });
input.addEventListener("scroll", () => { ghost.scrollTop = input.scrollTop; });
document.addEventListener("selectionchange", () => { if (document.activeElement === input) showSuggestion(); });

input.addEventListener("keydown", (e) => {
  if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("composer").requestSubmit(); return; }
  if ((e.key === "Tab" && !e.shiftKey) || (e.key === "ArrowRight" && suggestion)) {
    if (acceptSuggestion()) e.preventDefault();          // no suggestion: Tab moves focus as usual
    return;
  }
  if (e.key === "Escape" && suggestion) { e.preventDefault(); suggestion = ""; ghost.replaceChildren(); return; }
  if (e.key === "ArrowUp" && !e.shiftKey && onFirstLine()) {
    const t = sent.up(input.value);
    if (t != null) { e.preventDefault(); setInput(t); }
  } else if (e.key === "ArrowDown" && !e.shiftKey && onLastLine()) {
    const t = sent.down();
    if (t != null) { e.preventDefault(); setInput(t); }
  }
});
$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = input.value;
  input.value = "";
  autosize();
  send(t);
  showSuggestion();
});
$("stop").addEventListener("click", () => state.abort?.abort());
$("new-chat").addEventListener("click", newConversation);
$("toggle-sidebar").addEventListener("click", () => $("sidebar").classList.toggle("open"));
$("cfg-base").value = state.base;
$("cfg-key").value = state.key;
$("cfg-save").addEventListener("click", () => {
  state.base = cleanBase($("cfg-base").value);              // empty = this page's own server
  store.set("base", state.base);
  state.key = $("cfg-key").value.trim();
  store.set(`key@${state.base}`, state.key);
  $("cfg-base").value = state.base;
  connect();
});

connect();
