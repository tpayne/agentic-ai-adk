// app.js — Finance Agent web client (vanilla JS, no build step).
// Talks to finance_api: POST /api/chat/stream returns text/event-stream, which
// is read with fetch() + ReadableStream (EventSource cannot POST).
import { renderMarkdown } from "./markdown.js";
import { lineChart, portfolioCard } from "./charts.js";

const $ = (id) => document.getElementById(id);
const store = {
  get(k, d = "") { try { return localStorage.getItem(`finance.${k}`) ?? d; } catch { return d; } },
  set(k, v) { try { v ? localStorage.setItem(`finance.${k}`, v) : localStorage.removeItem(`finance.${k}`); } catch { /* private mode */ } },
};

const state = {
  base: store.get("base").replace(/\/+$/, ""),
  key: store.get("key"),
  userId: store.get("user") || (() => { const u = "web_" + Math.random().toString(36).slice(2, 10); store.set("user", u); return u; })(),
  sessionId: store.get("session"),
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
};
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
    const err = new Error(`${r.status} ${detail}`);
    err.status = r.status;
    throw err;
  }
  return r.json();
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
transcript.addEventListener("scroll", () => {
  stick = transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 120;
}, { passive: true });
const scroll = (force = false) => {
  if (force) stick = true;
  if (stick) transcript.scrollTop = transcript.scrollHeight;
};

function setStatus(kind, text) {
  $("status").className = `status ${kind}`;
  $("status-text").textContent = text;
}
function setActiveAgent(name) {
  document.querySelectorAll("#agents li").forEach((li) => li.classList.toggle("active", li.dataset.name === name));
}
function setBusy(b) {
  state.busy = b;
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
    bubble = document.createElement("div");
    bubble.className = "bubble md";
    bubbleAgent = agent;
    raw = "";
    body.append(bubble);
  };
  const paint = (streaming) => {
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
      const li = addStep("pending", `<code>${esc(TOOL_LABELS[d.name] || d.name)}</code> <span class="args">${esc(args).slice(0, 300)}</span>`);
      toolSteps.set(d.id || d.name, li);
      summary(`Running ${TOOL_LABELS[d.name] || d.name}…`);
    },
    toolResult(d) {
      const li = toolSteps.get(d.id || d.name) || addStep("pending", `<code>${esc(d.name)}</code>`);
      li.className = `step ${d.ok ? "done" : "fail"}`;
      const det = document.createElement("details");
      det.innerHTML = `<summary>${d.ok ? "result" : "error: " + esc(d.error || "failed").slice(0, 160)}</summary><pre class="md"><code></code></pre>`;
      det.querySelector("code").textContent = JSON.stringify(d.data ?? d.portfolio ?? d.chart ?? { error: d.error }, null, 2);
      li.querySelector("div").append(det);
      if (d.chart?.points?.length) body.append(lineChart(d.chart));
      if (d.portfolio) body.append(portfolioCard(d.portfolio));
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
      if (d) {
        const s = document.createElement("div");
        s.className = "stats";
        s.textContent = `${(d.elapsed_ms / 1000).toFixed(1)}s · ${d.llm_calls} model call${d.llm_calls === 1 ? "" : "s"}` +
          (d.tokens ? ` · ${d.tokens.toLocaleString()} tokens` : "");
        root.append(s);
      }
    },
  };
}

// ---------------------------------------------------------------- actions
async function ensureSession() {
  if (state.sessionId) return state.sessionId;
  const s = await api("/api/sessions", { method: "POST", body: JSON.stringify({ user_id: state.userId }) });
  state.sessionId = s.session_id;
  store.set("session", s.session_id);
  setSessionLabel();
  return s.session_id;
}

async function send(text) {
  text = text.trim();
  if (!text || state.busy) return;
  addUser(text);
  setBusy(true);
  setStatus("busy", "Thinking");
  const turn = newTurn();
  state.abort = new AbortController();
  let finished = false;
  try {
    const session_id = await ensureSession();
    await streamChat({ message: text, session_id, user_id: state.userId }, (name, d) => {
      switch (name) {
        case "session":
          if (d.session_id !== state.sessionId) { state.sessionId = d.session_id; store.set("session", d.session_id); setSessionLabel(); }
          break;
        case "agent": turn.agent(d.name); break;
        case "transfer": turn.transfer(d.from, d.to); break;
        case "tool_call": turn.toolCall(d); break;
        case "tool_result": turn.toolResult(d); break;
        case "text_delta": turn.delta(d.agent, d.text); break;
        case "message": turn.message(d.agent, d.text); break;
        case "error": turn.error(d.message || "Unknown error"); break;
        case "done": finished = true; turn.done(d); break;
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

async function loadHistory() {
  if (!state.sessionId) return;
  try {
    const h = await api(`/api/sessions/${encodeURIComponent(state.sessionId)}?user_id=${encodeURIComponent(state.userId)}`);
    for (const m of h.messages) {
      if (m.role === "user") addUser(m.text);
      else { const t = newTurn(); t.agent(m.agent); t.message(m.agent, m.text); t.done(null); }
    }
    scroll(true);
  } catch (e) {
    if (e.status === 404) { state.sessionId = ""; store.set("session", ""); } // server restarted (in-memory sessions)
  }
  setSessionLabel();
}

function newConversation() {
  if (state.busy) state.abort?.abort();
  state.sessionId = "";
  store.set("session", "");
  transcript.innerHTML = `<div class="empty" id="empty"><h1>New conversation</h1><p>Pick a sample on the left or ask anything about markets.</p></div>`;
  setSessionLabel();
  $("input").focus();
}

async function connect() {
  setStatus("", "Connecting");
  try {
    const info = await api("/api/info");
    $("model-label").textContent = info.model;
    $("agents").innerHTML = "";
    for (const a of info.agents) {
      const li = document.createElement("li");
      li.dataset.name = a.name;
      li.innerHTML = `<span class="pip"></span><div><div></div><small></small></div>`;
      li.querySelector("div > div").textContent = prettyAgent(a.name);
      li.querySelector("small").textContent = (a.description || "").split(/[:.]/)[0];
      $("agents").append(li);
    }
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
    await loadHistory();
  } catch (e) {
    $("model-label").textContent = "offline";
    setStatus("err", e.status === 401 ? "API key required — open Connection settings" : `Cannot reach API (${e.message})`);
    if (e.status === 401) document.querySelector(".settings").open = true;
  }
}

// ---------------------------------------------------------------- wiring
const input = $("input");
const autosize = () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 200) + "px"; };
input.addEventListener("input", autosize);
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("composer").requestSubmit(); }
});
$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = input.value;
  input.value = "";
  autosize();
  send(t);
});
$("stop").addEventListener("click", () => state.abort?.abort());
$("new-chat").addEventListener("click", newConversation);
$("toggle-sidebar").addEventListener("click", () => $("sidebar").classList.toggle("open"));
$("cfg-base").value = state.base;
$("cfg-key").value = state.key;
$("cfg-save").addEventListener("click", () => {
  state.base = $("cfg-base").value.trim().replace(/\/+$/, "");
  state.key = $("cfg-key").value.trim();
  store.set("base", state.base);
  store.set("key", state.key);
  connect();
});

connect();
