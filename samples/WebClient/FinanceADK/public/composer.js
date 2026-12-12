// composer.js — chat box helpers: sent-message history (Up / Down) and predictive text.
// Pure logic (no DOM) so it can be unit-tested under Node; app.js wires it to the textarea.

/** Messages you have sent, newest last, shell-style navigation with the unsent draft kept. */
export class SentHistory {
  constructor(entries = [], max = 100) {
    this.max = max;
    this.entries = entries.filter((e) => typeof e === "string" && e.trim()).slice(-max);
    this.reset();
  }
  /** Record a sent message (a repeat moves to the end instead of appearing twice). */
  add(text) {
    const t = String(text || "").trim();
    if (!t) return;
    this.entries = this.entries.filter((e) => e !== t);
    this.entries.push(t);
    if (this.entries.length > this.max) this.entries = this.entries.slice(-this.max);
    this.reset();
  }
  /** Leave history mode: the next Up starts again from the newest message. */
  reset() { this.pos = this.entries.length; this.draft = null; }
  get browsing() { return this.pos < this.entries.length; }
  /** Older message, or null at the oldest. `current` is saved as the draft when leaving it. */
  up(current) {
    if (!this.entries.length || this.pos === 0) return null;
    if (!this.browsing) this.draft = current;
    this.pos -= 1;
    return this.entries[this.pos];
  }
  /** Newer message; past the newest it returns the saved draft. Null when not browsing. */
  down() {
    if (!this.browsing) return null;
    this.pos += 1;
    if (this.pos < this.entries.length) return this.entries[this.pos];
    const d = this.draft ?? "";
    this.draft = null;
    return d;
  }
}

/** Questions people commonly start, offered as whole-sentence completions. */
export const STARTERS = [
  "What is the current stock price of ",
  "What is the Sharpe ratio for ",
  "What is the Sortino ratio for ",
  "What is the beta of ",
  "What is the CAPM expected return for ",
  "What are the RSI and MACD values for ",
  "What is the Piotroski F-Score for ",
  "What is the correlation between ",
  "What can you do?",
  "Compare the risk and return of ",
  "Calculate the annualized volatility of ",
  "Calculate the maximum drawdown of ",
  "Chart the closing price of ",
  "Show the fundamentals for ",
  "Build a diversified portfolio from the S&P 500",
  "Build a diversified portfolio from the FTSE 100",
  "Recommend a low-risk portfolio from the FTSE 100",
  "Recommend a medium-risk portfolio from the S&P 500",
  "Recommend a high-risk portfolio from the NASDAQ-100",
  "Is it a good time to buy ",
  "How has the S&P 500 performed over the last year?",
  "How has the FTSE 100 performed over the last year?",
];

/** Words and terms completed as you type them. */
export const VOCABULARY = [
  "Sharpe ratio", "Sortino ratio", "Treynor ratio", "Jensen's alpha", "CAPM", "beta", "alpha",
  "volatility", "annualized", "annualised", "drawdown", "correlation", "covariance", "Piotroski",
  "F-Score", "fundamentals", "dividend yield", "P/E ratio", "earnings", "market cap",
  "moving average", "Bollinger Bands", "MACD", "RSI", "momentum", "risk-free rate",
  "portfolio", "diversified", "diversification", "recommendation", "low-risk", "medium-risk",
  "high-risk", "benchmark", "performance", "return", "returns", "compared", "compare",
  "S&P 500", "NASDAQ-100", "FTSE 100", "FTSE 250", "Dow Jones", "Russell 2000",
  "Treasury", "index", "indices", "stock", "stocks", "price", "prices", "closing price",
  "over the last year", "over the last 5 years", "over the last 3 years", "over the last 6 months",
];

const lower = (s) => s.toLocaleLowerCase();

/**
 * The text to show after what the user typed, or "".
 *  1. Whole sentence: the newest sent message, then a sample/starter, that begins with the text
 *     (from 3 characters).
 *  2. Otherwise the word being typed: the first vocabulary term or name that begins with the last
 *     word(s) (from 2 characters). Multi-word terms match on the last 1–3 words ("Bollinger B").
 * Only offered when the text doesn't end in a space — except for a sentence match.
 */
export function predict(text, { history = [], samples = [], vocabulary = [] } = {}) {
  if (!text || text.length > 400 || text.includes("\n")) return "";
  const t = lower(text);
  if (text.trim().length >= 3) {
    const sentences = [...[...history].reverse(), ...samples, ...STARTERS];
    for (const s of sentences) {
      if (s.length > text.length && lower(s).startsWith(t)) return s.slice(text.length);
    }
  }
  if (/\s$/.test(text)) return "";
  const words = text.split(/\s+/);
  for (let n = Math.min(3, words.length); n >= 1; n--) {
    const tail = words.slice(-n).join(" ");
    if (tail.replace(/[^\p{L}\p{N}]/gu, "").length < 2) continue;
    const lt = lower(tail);
    // Learnt names shortest first: "Coca" -> "Coca-Cola" before "Coca-Cola HBC" (type on for that).
    for (const v of [...[...vocabulary].sort((x, y) => x.length - y.length), ...VOCABULARY]) {
      if (v.length > tail.length && lower(v).startsWith(lt)) return v.slice(tail.length);
    }
  }
  return "";
}

/** "Coca-Cola Company (The)" -> "Coca-Cola"; "Apple Inc." -> "Apple": a name people type. */
export function shortName(name) {
  return String(name || "")
    .replace(/\s*\(.*?\)\s*/g, " ")
    .trim()
    .replace(/[,.]?\s+(Inc|Incorporated|Corp|Corporation|Company|Co|plc|PLC|Ltd|Limited|Group|Holdings|N\.V|S\.A|AG|SE)\.?$/i, "")
    .replace(/[,.]?\s+(Inc|Corp|Company|plc|Group|Holdings)\.?$/i, "")
    .trim();
}
