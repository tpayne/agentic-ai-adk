// actions.js — "+ Watchlist", "Trends" and "Ask in chat" buttons for cards, so every view leads on
// to the others. app.js registers what each button does once all the views exist.
const hooks = {};
const painters = new Set();          // every "+ Watchlist" button on screen, repainted on a change

/** Call after the watchlist changes, so every "+ Watchlist" button shows the new state. */
export function watchlistChanged() {
  for (const p of painters) if (p.btn.isConnected) p.paint(); else painters.delete(p);
}

/** { watch(symbols) -> {error?}, isWatched(symbol), trends(symbols), ask(prompt) } */
export function setActions(h) { Object.assign(hooks, h); }

export function overviewPrompt(symbol) {
  return `Give me an overview of ${symbol}: recent performance, valuation, risks and the latest news.`;
}

/**
 * Row of buttons acting on `symbols`. Options turn buttons off (watch / trends / ask = false) or
 * relabel them; `prompt` is the chat question (default: an overview of the one symbol).
 */
export function actionBar(symbols, { watch = true, trends = true, ask = true, watchLabel, trendsLabel, prompt } = {}) {
  const syms = [...new Set(symbols)].filter(Boolean);
  const bar = document.createElement("div");
  bar.className = "card-actions";
  if (!syms.length) return bar;
  const one = syms.length === 1 ? syms[0] : null;
  const named = one || "these symbols";
  const button = (text, label, fn) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn small";
    b.textContent = text;
    if (label) b.setAttribute("aria-label", label);
    b.addEventListener("click", () => fn(b));
    bar.append(b);
    return b;
  };
  let note = null;
  if (watch && hooks.watch) {
    note = document.createElement("span");
    note.className = "muted small";
    note.setAttribute("role", "status");
    const paint = (b) => {
      const all = syms.every((s) => hooks.isWatched?.(s));
      b.textContent = all ? "✓ On watchlist" : watchLabel || "+ Watchlist";
      b.disabled = all;
      b.setAttribute("aria-label", all ? `${one ? `${one} is` : "All of these are"} on your watchlist`
        : `Add ${one || syms.join(", ")} to your watchlist`);
    };
    const b = button("", null, () => {
      const r = hooks.watch(syms) || {};
      note.textContent = r.error || "";
      watchlistChanged();
    });
    paint(b);
    painters.add({ btn: b, paint: () => paint(b) });
  }
  if (trends && hooks.trends) {
    const list = syms.slice(0, 8);
    button(trendsLabel || "Trends", `Open ${one || list.join(", ")} in Trends`, () => hooks.trends(list));
  }
  if (ask && hooks.ask) {
    button("Ask in chat", `Ask the assistant about ${named}`, () => hooks.ask(prompt || overviewPrompt(one || syms.join(", "))));
  }
  if (note) bar.append(note);
  return bar;
}
