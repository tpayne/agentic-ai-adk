# trends.py
"""
Trend reports: technical/risk indicators for several symbols, bucketed into
daily, weekly, monthly, quarterly (3-month) or half-yearly (6-month) periods.

Everything is computed from ONE batched daily download (plus the benchmark and
the ^IRX T-bill yield for the risk-free rate). Indicators are first calculated
on the daily series, then each period reports:

* level indicators (price, RSI, MACD, %B, distance from moving averages,
  rolling beta / Sharpe, drawdown) — the value on the period's last trading day;
* ``return`` — the period's return (close-to-close from the previous period end);
* ``volatility`` — annualised std of the daily returns inside the period
  (trailing 21 days for the daily report, where one day has no spread);
* ``volume`` — average daily volume in the period.

Percent-type values are returned in PERCENT (3.2 = 3.2%) — see INDICATORS[].unit.
Used by the web client's Trends view (``POST /api/trends``) and, in compact
form, by the calculation agent (``get_trend_report``).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .config import env_int, get_logger
from .market_data import TRADING_DAYS, download, field_frame, json_safe, norm_symbol, tool_guard

logger = get_logger("trends")


class NoDataError(LookupError):
    """None of the requested symbols returned prices (message is user-safe)."""


@dataclass(frozen=True)
class Frequency:
    key: str
    label: str
    default_periods: int
    max_periods: int
    calendar_days: float  # approximate calendar length of one period


FREQUENCIES: Dict[str, Frequency] = {f.key: f for f in [
    Frequency("daily", "Daily", 30, 250, 365 / 252),   # trading days -> calendar days
    Frequency("weekly", "Weekly", 26, 156, 7),
    Frequency("monthly", "Monthly", 24, 120, 31),
    Frequency("quarterly", "3 months", 12, 40, 92),
    Frequency("semiannual", "6 months", 10, 20, 183),
]}
FREQUENCY_ALIASES = {"day": "daily", "d": "daily", "1d": "daily", "week": "weekly", "w": "weekly", "1wk": "weekly",
                     "month": "monthly", "m": "monthly", "1mo": "monthly", "3m": "quarterly", "3mo": "quarterly",
                     "quarter": "quarterly", "q": "quarterly", "6m": "semiannual", "6mo": "semiannual",
                     "half": "semiannual", "halfyear": "semiannual", "h": "semiannual"}

# key -> (label, unit, description). Units: price | percent | index | ratio | volume
INDICATORS: Dict[str, tuple[str, str, str]] = {
    "price": ("Close price", "price", "Closing price at period end."),
    "return": ("Period return", "percent", "Return over the period (close to close)."),
    "cumulative_return": ("Cumulative return", "percent", "Return since the start of the report."),
    "volatility": ("Volatility (ann.)", "percent", "Annualised standard deviation of daily returns."),
    "rsi": ("RSI (14)", "index", "Wilder RSI: >70 overbought, <30 oversold."),
    "macd_histogram": ("MACD histogram", "percent",
                       "MACD(12,26) minus signal(9), as % of price: >0 bullish momentum."),
    "price_vs_sma50": ("vs 50-day SMA", "percent", "Close relative to its 50-day simple moving average."),
    "price_vs_sma200": ("vs 200-day SMA", "percent", "Close relative to its 200-day simple moving average."),
    "bollinger_pct_b": ("Bollinger %B", "ratio", "Position in the 20-day ±2σ band: >1 above, <0 below."),
    "drawdown": ("Drawdown from 52w high", "percent", "Close relative to the highest close of the last 252 days."),
    "beta": ("Beta (63d)", "ratio", "Rolling 3-month beta against the benchmark."),
    "sharpe": ("Sharpe (63d, ann.)", "ratio", "Rolling 3-month annualised Sharpe ratio (excess over T-bills)."),
    "volume": ("Avg daily volume", "volume", "Average daily traded volume in the period."),
}
DEFAULT_INDICATORS = ["price", "return", "rsi", "macd_histogram", "volatility"]

# Collective trackers offered as quick picks (indices and broad / sector ETFs).
TRACKERS: List[Dict[str, str]] = [
    {"symbol": "^GSPC", "name": "S&P 500", "kind": "index"},
    {"symbol": "^NDX", "name": "NASDAQ-100", "kind": "index"},
    {"symbol": "^DJI", "name": "Dow Jones 30", "kind": "index"},
    {"symbol": "^RUT", "name": "Russell 2000", "kind": "index"},
    {"symbol": "^FTSE", "name": "FTSE 100", "kind": "index"},
    {"symbol": "^FTMC", "name": "FTSE 250", "kind": "index"},
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "kind": "etf"},
    {"symbol": "QQQ", "name": "Invesco QQQ (NASDAQ-100)", "kind": "etf"},
    {"symbol": "IWM", "name": "iShares Russell 2000 ETF", "kind": "etf"},
    {"symbol": "VTI", "name": "Vanguard Total Stock Market", "kind": "etf"},
    {"symbol": "ISF.L", "name": "iShares Core FTSE 100", "kind": "etf"},
    {"symbol": "XLK", "name": "Technology Select Sector", "kind": "etf"},
    {"symbol": "XLF", "name": "Financial Select Sector", "kind": "etf"},
    {"symbol": "XLE", "name": "Energy Select Sector", "kind": "etf"},
    {"symbol": "XLV", "name": "Health Care Select Sector", "kind": "etf"},
    {"symbol": "GLD", "name": "SPDR Gold Shares", "kind": "etf"},
]
TRACKER_NAMES = {t["symbol"]: t["name"] for t in TRACKERS}

_SYMBOL_RE = re.compile(r"^\^?[A-Z0-9][A-Z0-9.\-=]{0,14}$")
WARMUP_TRADING_DAYS = 260  # SMA200 / 52-week high need ~1 trading year before the first period
ROLL = 63                  # ~3 months for rolling beta / Sharpe


def max_symbols() -> int:
    # Charts use a fixed 8-hue categorical palette: more series than that are unreadable.
    return min(env_int("TRENDS_MAX_SYMBOLS", 8), 8)


def default_benchmark(symbol: str) -> str:
    return "^FTSE" if symbol.endswith(".L") or symbol in ("^FTSE", "^FTMC", "^FTAS") else "^GSPC"


def resolve_frequency(freq: str) -> Optional[str]:
    k = str(freq or "").strip().lower().replace("-", "").replace(" ", "").replace("_", "")
    k = {"3months": "quarterly", "6months": "semiannual", "halfyearly": "semiannual",
         "quarterly": "quarterly", "semiannual": "semiannual", "semiannually": "semiannual"}.get(k, k)
    return k if k in FREQUENCIES else FREQUENCY_ALIASES.get(k)


def validate_request(symbols: List[str], frequency: str, indicators: Optional[List[str]],
                     periods: Optional[int]) -> tuple[List[str], str, List[str], int]:
    """Normalise and validate inputs. Raises ValueError with a user-safe message."""
    if not isinstance(symbols, list) or not symbols:
        raise ValueError("Provide at least one symbol.")
    syms: List[str] = []
    for s in symbols:
        n = norm_symbol(str(s))
        if not _SYMBOL_RE.match(n):
            raise ValueError("Symbols may only contain letters, digits, '.', '-', '=' and a leading '^'.")
        if n not in syms:
            syms.append(n)
    if len(syms) > max_symbols():
        raise ValueError(f"At most {max_symbols()} symbols per report.")
    fk = resolve_frequency(frequency)
    if fk is None:
        raise ValueError(f"frequency must be one of: {', '.join(FREQUENCIES)}.")
    inds = list(dict.fromkeys(indicators or DEFAULT_INDICATORS))
    bad = [i for i in inds if i not in INDICATORS]
    if bad:
        raise ValueError(f"Unknown indicator(s). Supported: {', '.join(INDICATORS)}.")
    f = FREQUENCIES[fk]
    n = f.default_periods if periods is None else int(periods)
    if not 2 <= n <= f.max_periods:
        raise ValueError(f"periods must be between 2 and {f.max_periods} for {f.label.lower()} reports.")
    return syms, fk, inds, n


def validate_benchmark(benchmark: str) -> str:
    b = norm_symbol(benchmark)
    if not _SYMBOL_RE.match(b):
        raise ValueError("Invalid benchmark symbol.")
    return b


# -----------------------------------------------------------------------------
# Period keys
# -----------------------------------------------------------------------------
def period_labels(index: pd.DatetimeIndex, freq: str) -> pd.Index:
    """Stable, human-readable period label for every date."""
    if freq == "daily":
        return pd.Index(index.strftime("%Y-%m-%d"))
    if freq == "weekly":
        iso = index.isocalendar()
        return pd.Index([f"{y}-W{w:02d}" for y, w in zip(iso["year"], iso["week"])])
    if freq == "monthly":
        return pd.Index(index.strftime("%Y-%m"))
    if freq == "quarterly":
        return pd.Index([f"{d.year}-Q{(d.month - 1) // 3 + 1}" for d in index])
    if freq == "semiannual":
        return pd.Index([f"{d.year}-H{1 if d.month <= 6 else 2}" for d in index])
    raise ValueError(freq)


def period_last_business_day(day: pd.Timestamp, freq: str) -> pd.Timestamp:
    """Last weekday of the period containing `day` (exchange holidays ignored)."""
    day = pd.Timestamp(day).normalize()
    if freq == "daily":
        return day
    if freq == "weekly":
        return day + pd.Timedelta(days=4 - day.weekday()) if day.weekday() <= 4 else day - pd.Timedelta(days=day.weekday() - 4)
    months = {"monthly": 1, "quarterly": 3, "semiannual": 6}[freq]
    end_month = ((day.month - 1) // months + 1) * months
    end = pd.Timestamp(year=day.year, month=end_month, day=1) + pd.offsets.MonthEnd(0)
    while end.weekday() > 4:
        end -= pd.Timedelta(days=1)
    return end


def _download_span_months(freq: Frequency, periods: int) -> int:
    days = periods * freq.calendar_days + WARMUP_TRADING_DAYS * 365 / TRADING_DAYS + 45
    return min(999, math.ceil(days / 30.4))


# -----------------------------------------------------------------------------
# Daily indicator panel for one symbol
# -----------------------------------------------------------------------------
def _rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - 100 / (1 + rs)
    # No losses: 100 if there were gains, 50 (neutral) for a perfectly flat series.
    return rsi.where(loss != 0, np.where(gain > 0, 100.0, 50.0))


def daily_panel(close: pd.Series, volume: Optional[pd.Series], bench: Optional[pd.Series],
                rf_daily: float) -> pd.DataFrame:
    """All indicators on the daily grid (percent units where INDICATORS says percent)."""
    c = close.dropna()
    r = c.pct_change()
    out = pd.DataFrame(index=c.index)
    out["price"] = c
    out["_ret"] = r
    out["rsi"] = _rsi(c)
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    # As % of price so symbols at very different price levels (AAPL vs ^GSPC) compare.
    out["macd_histogram"] = (macd - macd.ewm(span=9, adjust=False).mean()) / c * 100
    out["price_vs_sma50"] = (c / c.rolling(50).mean() - 1) * 100
    out["price_vs_sma200"] = (c / c.rolling(200).mean() - 1) * 100
    m20, s20 = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    out["bollinger_pct_b"] = (c - (m20 - 2 * s20)) / (4 * s20).replace(0, np.nan)
    out["drawdown"] = (c / c.rolling(252, min_periods=1).max() - 1) * 100
    out["_vol21"] = r.rolling(21).std(ddof=1) * np.sqrt(TRADING_DAYS) * 100
    ex = r - rf_daily
    out["sharpe"] = ex.rolling(ROLL).mean() / r.rolling(ROLL).std(ddof=1) * np.sqrt(TRADING_DAYS)
    if bench is not None and not bench.dropna().empty:
        rb = bench.reindex(c.index).ffill().pct_change()
        out["beta"] = r.rolling(ROLL).cov(rb) / rb.rolling(ROLL).var()
    else:
        out["beta"] = np.nan
    out["volume"] = volume.reindex(c.index) if volume is not None else np.nan
    return out


def aggregate(panel: pd.DataFrame, freq: str, periods: int) -> pd.DataFrame:
    """Bucket a daily panel into the last `periods` periods."""
    labels = period_labels(panel.index, freq)
    g = panel.groupby(labels, sort=False)
    last = g.last()
    out = last.drop(columns=["_ret", "_vol21"])
    out["end_date"] = pd.Series(panel.index, index=labels).groupby(level=0, sort=False).last().dt.strftime("%Y-%m-%d")
    prev_close = last["price"].shift(1)
    out["return"] = (last["price"] / prev_close - 1) * 100
    if freq == "daily":
        out["volatility"] = last["_vol21"]
    else:
        out["volatility"] = g["_ret"].std(ddof=1) * np.sqrt(TRADING_DAYS) * 100
    out["volume"] = g["volume"].mean()
    out = out.iloc[-periods:].copy()
    base = prev_close.reindex(out.index).iloc[0]
    out["cumulative_return"] = (out["price"] / base - 1) * 100 if pd.notna(base) else np.nan
    return out


# -----------------------------------------------------------------------------
# Summary / signals
# -----------------------------------------------------------------------------
def _trend(values: List[Optional[float]]) -> str:
    """'up' / 'down' / 'flat' from a least-squares fit: the fitted move must be >= 25% of the
    series range AND the line must explain >= 20% of the variance (R²)."""
    v = np.array([np.nan if x is None else x for x in values], dtype=float)
    ok = ~np.isnan(v)
    if ok.sum() < 3:
        return "n/a"
    x = np.arange(len(v))[ok]
    y = v[ok]
    rng = float(y.max() - y.min())
    if rng == 0:
        return "flat"
    slope, icpt = np.polyfit(x, y, 1)
    fitted_change = float(slope) * (x[-1] - x[0])
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float(((y - (slope * x + icpt)) ** 2).sum()) / ss_tot if ss_tot else 0.0
    # Small net move, or a line that explains little of the movement (oscillation) -> flat.
    if abs(fitted_change) < 0.25 * rng or r2 < 0.2:
        return "flat"
    return "up" if fitted_change > 0 else "down"


def _signal(ind: str, last: Optional[float]) -> Optional[str]:
    if last is None:
        return None
    if ind == "rsi":
        return "overbought" if last > 70 else "oversold" if last < 30 else "neutral"
    if ind == "macd_histogram":
        return "bullish" if last > 0 else "bearish"
    if ind in ("price_vs_sma50", "price_vs_sma200"):
        return "above average" if last > 0 else "below average"
    if ind == "bollinger_pct_b":
        return "above upper band" if last > 1 else "below lower band" if last < 0 else "inside bands"
    if ind == "beta":
        return "aggressive" if last > 1.2 else "defensive" if last < 0.8 else "market-like"
    if ind == "drawdown":
        return "near high" if last > -5 else "correction" if last > -20 else "bear-market territory"
    return None


# -----------------------------------------------------------------------------
# Buy / Hold / Avoid verdict — rule-based, from the latest daily data (not the AI model)
# -----------------------------------------------------------------------------
VERDICT_RULES = (
    "Seven signals, each +1 / 0 / −1, from the latest daily data: long-term trend (vs 200-day "
    "average), medium-term trend (vs 50-day average), momentum (MACD), RSI (overbought counts "
    "against), 6-month return vs the benchmark, 3-month risk-adjusted return (Sharpe) and distance "
    "from the 52-week high. Score ≥ +3 → Buy, ≤ −2 → Avoid, otherwise Hold.")
RELATIVE_DAYS = 126   # ~6 months for relative strength


def _last(series: pd.Series) -> Optional[float]:
    s = series.dropna()
    return float(s.iloc[-1]) if len(s) else None


def verdict(panel: pd.DataFrame, bench_close: Optional[pd.Series], bench_symbol: Optional[str],
            *, is_index: bool = False) -> Dict[str, Any]:
    """A short, data-driven Buy / Hold / Avoid call for one symbol, with its key reasons.

    Uses the latest values of the daily panel (independent of which indicators the report shows),
    so the call is the same whatever the frequency. Each reason carries its effect (+1/0/−1).
    """
    pts: List[Dict[str, Any]] = []

    def add(effect: int, text: str) -> None:
        pts.append({"effect": effect, "text": text})

    sma200, sma50 = _last(panel["price_vs_sma200"]), _last(panel["price_vs_sma50"])
    if sma200 is not None:
        add(1 if sma200 > 0 else -1,
            f"{'Above' if sma200 > 0 else 'Below'} its 200-day average ({sma200:+.1f}%): "
            f"long-term trend {'up' if sma200 > 0 else 'down'}")
    if sma50 is not None:
        add(1 if sma50 > 0 else -1,
            f"{'Above' if sma50 > 0 else 'Below'} its 50-day average ({sma50:+.1f}%)")
    macd = _last(panel["macd_histogram"])
    if macd is not None:
        add(1 if macd > 0 else -1, f"Momentum (MACD) {'positive' if macd > 0 else 'negative'}")
    rsi = _last(panel["rsi"])
    if rsi is not None:
        if rsi > 70:
            add(-1, f"RSI {rsi:.0f}: overbought — risk of a pull-back")
        elif rsi < 30:
            add(0, f"RSI {rsi:.0f}: oversold — may rebound, but often for a reason")
        else:
            add(0, f"RSI {rsi:.0f}: neither overbought nor oversold")
    price = panel["price"].dropna()
    rel = None
    if bench_close is not None and bench_symbol and len(price) > RELATIVE_DAYS:
        b = bench_close.reindex(price.index).ffill().dropna()
        if len(b) > RELATIVE_DAYS:
            own = float(price.iloc[-1] / price.iloc[-1 - RELATIVE_DAYS] - 1) * 100
            mkt = float(b.iloc[-1] / b.iloc[-1 - RELATIVE_DAYS] - 1) * 100
            rel = own - mkt
            if abs(rel) < 2:
                add(0, f"6-month return {own:+.1f}%, in line with {bench_symbol} ({mkt:+.1f}%)")
            else:
                add(1 if rel > 0 else -1,
                    f"6-month return {own:+.1f}% vs {bench_symbol} {mkt:+.1f}%: "
                    f"{'beating' if rel > 0 else 'lagging'} the market")
    sharpe = _last(panel["sharpe"])
    if sharpe is not None:
        add(1 if sharpe > 1 else -1 if sharpe < 0 else 0,
            f"3-month Sharpe {sharpe:.2f}: "
            + ("strong return for its risk" if sharpe > 1 else
               "losing money after risk-free rate" if sharpe < 0 else "modest return for its risk"))
    dd = _last(panel["drawdown"])
    if dd is not None and dd <= -20:
        add(-1, f"{dd:.0f}% below its 52-week high: bear-market territory")

    caveats: List[str] = []
    vol = _last(panel["_vol21"])
    if vol is not None and vol > 40:
        caveats.append(f"Very volatile ({vol:.0f}% a year): expect large swings either way.")
    if is_index:
        caveats.append("An index can't be bought directly — use a tracker fund that follows it.")
    if len(pts) < 4:
        return {"call": "insufficient", "label": "Not enough data", "score": None, "signals": len(pts),
                "headline": "Too little price history for a reliable call.",
                "points": pts, "caveats": caveats}

    score = sum(p["effect"] for p in pts)
    call = "buy" if score >= 3 else "avoid" if score <= -2 else "hold"
    label = {"buy": "Buy", "hold": "Hold", "avoid": "Avoid"}[call]
    pos = sum(p["effect"] > 0 for p in pts)
    neg = sum(p["effect"] < 0 for p in pts)
    headline = {
        "buy": f"{pos} of {len(pts)} signals positive: trend, momentum and returns point up.",
        "hold": f"Mixed: {pos} positive and {neg} negative signals — no clear edge either way.",
        "avoid": f"{neg} of {len(pts)} signals negative: the trend is against it for now.",
    }[call]
    # Key points only: the strongest evidence for the call first, at most four.
    sign = 1 if call == "buy" else -1 if call == "avoid" else 0
    ordered = sorted(pts, key=lambda p: (0 if (sign and p["effect"] == sign) else
                                         1 if p["effect"] != 0 else 2))
    return {"call": call, "label": label, "score": score, "signals": len(pts),
            "headline": headline, "points": ordered[:4], "caveats": caveats}


def _clean(v: Any, nd: int = 4) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else round(f, nd)


# -----------------------------------------------------------------------------
# Public entry point
# -----------------------------------------------------------------------------
def trend_report(symbols: List[str], frequency: str = "monthly", indicators: Optional[List[str]] = None,
                 periods: Optional[int] = None, benchmark: Optional[str] = None) -> Dict[str, Any]:
    """Build a trend report. Raises ValueError for invalid input (message is user-safe)."""
    syms, fk, inds, n = validate_request(symbols, frequency, indicators, periods)
    f = FREQUENCIES[fk]
    if benchmark:
        b = validate_benchmark(benchmark)
        bench_for = {s: b for s in syms}
    else:
        bench_for = {s: default_benchmark(s) for s in syms}
    need = list(dict.fromkeys(syms + list(bench_for.values()) + ["^IRX"]))
    raw = download(need, period=f"{_download_span_months(f, n)}mo")
    close, volume = field_frame(raw, "Close"), field_frame(raw, "Volume")

    rf = 0.04
    if "^IRX" in close.columns and close["^IRX"].dropna().size:
        rf = float(close["^IRX"].dropna().iloc[-1]) / 100
    rf_daily = (1 + rf) ** (1 / TRADING_DAYS) - 1

    today = pd.Timestamp.today().normalize()
    today_label = period_labels(pd.DatetimeIndex([today]), fk)[0]
    open_period = today <= period_last_business_day(today, fk)
    results, missing = [], []
    for s in syms:
        if s not in close.columns or close[s].dropna().size < 30:
            missing.append(s)
            continue
        b = bench_for[s]
        panel = daily_panel(close[s], volume[s] if s in volume.columns else None,
                            close[b] if b in close.columns and b != s else
                            (close[s] if b == s else None), rf_daily)
        agg = aggregate(panel, fk, n)
        call = verdict(panel, close[b] if b in close.columns and b != s else None,
                       b if b != s else None, is_index=s.startswith("^"))
        rows = []
        for label, row in agg.iterrows():
            rec = {"period": label, "end_date": row["end_date"],
                   "partial": bool(open_period and label == today_label)}
            for ind in inds:
                rec[ind] = _clean(row.get(ind), 0 if ind == "volume" else 4)
            rows.append(rec)
        summary = {}
        for ind in inds:
            vals = [r[ind] for r in rows]
            present = [v for v in vals if v is not None]
            first, last = (present[0], present[-1]) if present else (None, None)
            summary[ind] = {
                "first": first, "last": last,
                "change": _clean(last - first) if present else None,
                "min": min(present) if present else None, "max": max(present) if present else None,
                "trend": _trend(vals), "signal": _signal(ind, last),
            }
        results.append({"symbol": s, "name": TRACKER_NAMES.get(s), "benchmark": b, "rows": rows,
                        "summary": summary, "verdict": call})
    if not results:
        raise NoDataError("No price data was returned for the requested symbols.")
    as_of = max(r["rows"][-1]["end_date"] for r in results)
    return json_safe({
        "frequency": fk, "frequency_label": f.label, "periods": n, "as_of": as_of,
        "risk_free_rate_decimal": round(rf, 6),
        "indicators": [{"key": k, "label": INDICATORS[k][0], "unit": INDICATORS[k][1],
                        "description": INDICATORS[k][2]} for k in inds],
        "symbols": results, "missing": missing, "verdict_rules": VERDICT_RULES,
        "notes": ["Percent-unit values are in percent (3.2 = 3.2%).",
                  "Verdicts are rule-based technical signals for education, not financial advice.",
                  "The latest period may be incomplete (partial=true) until it closes; a daily "
                  "row for today may be an intraday price while the market is open."],
    })


def options() -> Dict[str, Any]:
    return {
        "frequencies": [{"key": f.key, "label": f.label, "default_periods": f.default_periods,
                         "max_periods": f.max_periods} for f in FREQUENCIES.values()],
        "indicators": [{"key": k, "label": v[0], "unit": v[1], "description": v[2]} for k, v in INDICATORS.items()],
        "default_indicators": DEFAULT_INDICATORS,
        "trackers": TRACKERS,
        "max_symbols": max_symbols(),
    }


@tool_guard
def get_trend_report(symbols: List[str], frequency: str = "monthly", indicators: Optional[List[str]] = None,
                     periods: Optional[int] = None) -> Dict[str, Any]:
    """
    Trend report for up to 8 symbols or trackers (e.g. AAPL, ^GSPC, SPY, ISF.L).
    frequency: daily, weekly, monthly, quarterly (3 months) or semiannual (6 months).
    indicators: any of price, return, cumulative_return, volatility, rsi, macd_histogram,
      price_vs_sma50, price_vs_sma200, bollinger_pct_b, drawdown, beta, sharpe, volume
      (default: price, return, rsi, macd_histogram, volatility).
    periods: how many periods to report (default depends on frequency).
    Returns per-symbol summaries (first/last/change/trend/signal) and the last 6 periods.
    Percent-unit values are in percent.
    """
    try:
        r = trend_report(symbols, frequency, indicators, periods)
    except (ValueError, NoDataError) as e:   # validation / no-data messages are ours
        return {"error": str(e)}
    for s in r["symbols"]:  # keep the model's context small
        s["rows"] = s["rows"][-6:]
    return r
