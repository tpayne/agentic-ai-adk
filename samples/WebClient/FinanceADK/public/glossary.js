// glossary.js — plain-English "what does this mean?" pop-ups for the metrics the app shows.
// term(label, key) returns the label followed by a small ⓘ button; clicking it (or Enter / Space)
// opens a short explanation, Esc or a click elsewhere closes it.

export const GLOSSARY = {
  annual_return: ["Annual return", "The average yearly growth over the period, compounded (CAGR). Past returns don't predict future ones."],
  volatility: ["Volatility", "How much the price swings: the annualised standard deviation of daily returns. ~15–20% is typical for a broad index; single stocks are often 25–40%+."],
  sharpe: ["Sharpe ratio", "Return above the risk-free rate per unit of volatility: (return − risk-free) ÷ volatility. Above 1 is good, above 2 very good; below 0 means cash did better."],
  sortino: ["Sortino ratio", "Like Sharpe, but only counts downside swings as risk, so upside volatility isn't penalised. Higher is better."],
  beta: ["Beta", "How much it moves with the market. 1 = in line with the index, 1.5 = about 50% bigger moves, 0.5 = about half. Below 0 = tends to move the other way."],
  max_drawdown: ["Max drawdown", "The largest fall from a peak to a later low over the period: the worst loss a buyer at the top would have seen."],
  var: ["Value at Risk (VaR)", "A daily loss threshold: a 95% VaR of 2% means that on 19 days out of 20 the loss was smaller than 2%."],
  cvar: ["Expected shortfall (CVaR)", "The average loss on the worst 5% of days: how bad the bad days were, not just how often they happened."],
  correlation: ["Correlation", "How closely two holdings move together, from −1 (opposite) to +1 (in lockstep). Lower average correlation = better diversification."],
  pe: ["P/E ratio", "Price ÷ earnings per share: what investors pay for each 1 of profit. Trailing uses the last 12 months, forward uses analysts' estimates. Compare within a sector."],
  price_to_book: ["Price-to-book", "Share price ÷ book value (assets minus liabilities) per share. Below 1 can mean cheap or troubled; banks and insurers are often judged on it."],
  dividend_yield: ["Dividend yield", "Yearly dividends as a percentage of the share price. A very high yield can signal that the market expects a cut."],
  market_cap: ["Market cap", "Share price × number of shares: what the whole company is worth on the stock market."],
  week52: ["52-week range", "The lowest and highest price over the last year, and where today's price sits between them."],
  analysts: ["Analyst consensus", "The average rating and 12-month price target published by the analysts who cover the stock. Targets are often wrong; it's a view, not advice."],
  rsi: ["RSI", "Relative Strength Index (0–100): the balance of recent gains vs losses. Above 70 is called overbought, below 30 oversold."],
  macd: ["MACD", "The gap between a fast (12-day) and slow (26-day) moving average. Above its signal line = upward momentum."],
  capm: ["CAPM expected return", "Risk-free rate + beta × equity risk premium (5% here): the return the market 'should' pay for that level of market risk. Not a forecast."],
  earnings: ["Next earnings", "The next scheduled results announcement. Prices often move sharply around it."],
};

let open = null;

function close() {
  if (!open) return;
  open.btn.setAttribute("aria-expanded", "false");
  open.pop.remove();
  open = null;
}

if (typeof document !== "undefined") {          // (modules are also loaded by Node tests)
  document.addEventListener("click", (e) => { if (open && !open.pop.contains(e.target) && e.target !== open.btn) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && open) { const b = open.btn; close(); b.focus(); } });
  // Close when the page scrolls inside a container (the pop-up is positioned on the page).
  document.addEventListener("scroll", close, true);
}

let n = 0;
/** label + ⓘ button explaining GLOSSARY[key]. Unknown key -> just the label. */
export function term(label, key) {
  const wrap = document.createElement("span");
  wrap.className = "term";
  wrap.append(document.createTextNode(label));
  const g = GLOSSARY[key];
  if (!g) return wrap;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "info-btn";
  btn.textContent = "i";
  btn.setAttribute("aria-label", `What is ${g[0]}?`);
  btn.setAttribute("aria-expanded", "false");
  const id = `gloss-${++n}`;
  btn.setAttribute("aria-controls", id);
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const was = open?.btn === btn;
    close();
    if (was) return;
    const pop = document.createElement("div");
    pop.className = "gloss-pop";
    pop.id = id;
    pop.setAttribute("role", "note");
    pop.tabIndex = -1;              // focus moves into the pop-up so screen readers read it
    pop.innerHTML = "<b></b><p></p>";
    pop.querySelector("b").textContent = g[0];
    pop.querySelector("p").textContent = g[1];
    document.body.append(pop);
    const r = btn.getBoundingClientRect();
    const w = Math.min(300, window.innerWidth - 16);
    pop.style.width = `${w}px`;
    pop.style.left = `${Math.max(8, Math.min(r.left + r.width / 2 - w / 2, window.innerWidth - w - 8)) + window.scrollX}px`;
    const below = r.bottom + 8 + pop.offsetHeight < window.innerHeight;
    pop.style.top = `${(below ? r.bottom + 6 : r.top - pop.offsetHeight - 6) + window.scrollY}px`;
    btn.setAttribute("aria-expanded", "true");
    open = { btn, pop };
    pop.focus({ preventScroll: true });
    pop.addEventListener("focusout", (ev) => { if (open?.pop === pop && ev.relatedTarget !== btn && !pop.contains(ev.relatedTarget)) close(); });
  });
  wrap.append(btn);
  return wrap;
}

