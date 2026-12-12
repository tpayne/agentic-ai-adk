# calculation_agent.py
"""
Financial Calculation Agent — market data, risk/return metrics and fundamentals.

Changes vs the previous version (see README "What was fixed"):
* All tools go through ``market_data`` helpers that flatten yfinance's
  MultiIndex columns (technical indicators, OBV, chart data and Sharpe were
  crashing or silently returning wrong values on yfinance >= 0.2.48).
* Index constituents come from ``index_symbols`` (working Wikipedia scraper
  with ticker normalisation, caching and a dated fallback snapshot).
* Risk-free rate parameters are explicitly in PERCENT (``risk_free_rate_percent``);
  results are decimals. The old tools mixed units without saying so.
* Piotroski F-Score / EBITDA use the current yfinance statement row names
  ('Operating Cash Flow', 'EBIT', 'Ordinary Shares Number'); the old names
  no longer exist so two of nine Piotroski checks always failed.
* Large outputs are capped (chart points, OHLCV rows, daily returns, compare
  symbols) to keep tool responses inside model context/token limits.
* Every tool returns JSON-safe data (no NaN) and never raises.
* The global ``requests_cache.install_cache`` monkey-patch was removed: it
  patched *every* ``requests`` call in the process (including the server).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import yfinance as yf

from google.adk.agents import LlmAgent

from .config import agent_model_name, build_model, generate_content_config, get_logger
from .index_symbols import get_index_constituents
from .trends import get_trend_report
from .market_data import (
    MAX_CHART_POINTS, MAX_COMPARE_SYMBOLS, MAX_OHLCV_ROWS, TRADING_DAYS,
    annualised_stats, check_period, close_frame, close_series, downsample,
    norm_symbol, ohlcv_frame, percent_to_decimal, ticker_info, tool_guard,
)

logger = get_logger("calculation_agent")


# -----------------------------------------------------------------------------
# Market data
# -----------------------------------------------------------------------------
@tool_guard
def get_last_stock_price(symbol: str) -> Dict[str, Any]:
    """Return the latest price, currency and timestamp (Unix seconds) for a Yahoo symbol (e.g. 'AAPL', 'BP.L', '^FTSE')."""
    sym = norm_symbol(symbol)
    info = ticker_info(sym)
    price = info.get("regularMarketPrice") or info.get("currentPrice")
    ts = info.get("regularMarketTime") or 0
    if price is None:
        px = close_series(sym, "5d")
        if px.empty:
            return {"symbol": sym, "error": f"No price available for {sym}. Check the symbol (London listings need '.L')."}
        return {"symbol": sym, "price": float(px.iloc[-1]), "as_of": str(px.index[-1].date()),
                "currency": info.get("currency"), "source": "last_close"}
    return {"symbol": sym, "price": float(price), "timestamp": int(ts),
            "currency": info.get("currency"), "name": info.get("shortName")}


@tool_guard
def get_aggregated_stock_data(symbol: str, interval: str, start_date: str, end_date: str) -> Dict[str, Any]:
    """
    Return OHLCV records between start_date and end_date (YYYY-MM-DD) at the given
    interval ('1d', '1wk', '1mo'). Long ranges are thinned to keep output small.
    """
    sym = norm_symbol(symbol)
    hist = yf.Ticker(sym).history(start=start_date, end=end_date, interval=interval)
    if hist is None or hist.empty:
        return {"symbol": sym, "error": "No data for that range/interval."}
    rows = [{
        "date": idx.strftime("%Y-%m-%d %H:%M"),
        "open": round(float(r["Open"]), 4), "high": round(float(r["High"]), 4),
        "low": round(float(r["Low"]), 4), "close": round(float(r["Close"]), 4),
        "volume": int(r["Volume"]) if pd.notna(r["Volume"]) else None,
    } for idx, r in hist.iterrows()]
    thinned = downsample(rows, MAX_OHLCV_ROWS)
    out = {"symbol": sym, "interval": interval, "rows": len(rows), "data": thinned}
    if len(thinned) < len(rows):
        out["note"] = f"{len(rows)} rows thinned to {len(thinned)}; use a coarser interval for full detail."
    return out


@tool_guard
def get_major_index_symbols(index_name: str) -> Dict[str, Any]:
    """
    Retrieve the constituent symbols (Yahoo format) of a major index.
    Supported: SP500 (S&P 500), NASDAQ100, FTSE100 (symbols end in '.L'), DOWJONES (DJIA).
    Also returns 'benchmark_symbol' to use as the market index for beta/CAPM.
    """
    return get_index_constituents(index_name)


@tool_guard
def get_risk_free_rate(exchange_or_country: str) -> Dict[str, Any]:
    """
    Return the annualised risk-free rate as a decimal ('rate_decimal_annual', 0.042) and
    as a percent ('rate_percent_annual', 4.2 — pass this to *_percent parameters).
    US uses the 13-week T-bill (^IRX) with the 10-year (^TNX) as a fallback.
    For non-US markets there is no reliable free Yahoo proxy; the US rate is
    returned with a note — set RISK_FREE_RATE_OVERRIDE (a decimal, e.g. 0.045) to override.
    """
    import os

    override = os.getenv("RISK_FREE_RATE_OVERRIDE")
    if override:
        rf = float(override)
        return {"rate_decimal_annual": round(rf, 6), "rate_percent_annual": round(rf * 100, 4),
                "rate_symbol": "override", "note": "Provided via RISK_FREE_RATE_OVERRIDE."}
    region = (exchange_or_country or "US").upper().strip()
    us = region in {"US", "USA", "NASDAQ", "NYSE", "SP500", "DOW", "DOWJONES", "NASDAQ100", "UNITED STATES"}
    for sym in ("^IRX", "^TNX"):
        px = close_series(sym, "1mo")
        if not px.empty:
            out = {"rate_decimal_annual": round(float(px.iloc[-1]) / 100.0, 6),
                   "rate_percent_annual": round(float(px.iloc[-1]), 4), "rate_symbol": sym,
                   "as_of": str(px.index[-1].date())}
            if not us:
                out["note"] = (f"US Treasury proxy used for '{exchange_or_country}'. "
                               "Supply a local rate (e.g. UK Bank Rate) if precision matters.")
            return out
    return {"error": "Could not fetch a Treasury yield proxy (^IRX/^TNX)."}


@tool_guard
def get_historical_market_return(index_symbol: str, period: str) -> Dict[str, Any]:
    """Return the annualised (CAGR) nominal return of an index/symbol over period, as a DECIMAL."""
    if (err := check_period(period)):
        return {"error": err}
    px = close_series(index_symbol, period)
    if len(px) < 20:
        return {"error": f"Insufficient data for {index_symbol} over {period}."}
    st = annualised_stats(px)
    return {"index_symbol": norm_symbol(index_symbol), "period": period,
            "annualized_market_return_decimal": round(st["annualized_return"], 6),
            "annualized_volatility_decimal": round(st["annualized_volatility"], 6),
            "note": "Nominal CAGR; subtract expected inflation for a real return."}


# -----------------------------------------------------------------------------
# Risk / return
# -----------------------------------------------------------------------------
@tool_guard
def calculate_beta_and_volatility(stock_symbol: str, market_index_symbol: str, period: str) -> Dict[str, Any]:
    """
    CAPM beta of stock vs market index (e.g. '^GSPC', '^FTSE', '^NDX') from aligned daily
    log returns, plus annualised return (CAGR) and volatility for both. All DECIMALS.
    """
    if (err := check_period(period)):
        return {"error": err}
    s, m = norm_symbol(stock_symbol), norm_symbol(market_index_symbol)
    data = close_frame([s, m], period).dropna()
    if s not in data.columns or m not in data.columns or len(data) < 20:
        return {"error": f"Insufficient overlapping data for {s}/{m} over {period}."}
    rs = np.log(data[s] / data[s].shift(1)).dropna()
    rm = np.log(data[m] / data[m].shift(1)).dropna()
    cov = np.cov(rs, rm, ddof=1)
    beta = cov[0, 1] / cov[1, 1]
    corr = float(np.corrcoef(rs, rm)[0, 1])
    ss, ms = annualised_stats(data[s]), annualised_stats(data[m])
    return {
        "stock_symbol": s, "market_index_symbol": m, "period": period, "observations": len(rs),
        "beta": round(float(beta), 4), "correlation_with_market": round(corr, 4),
        "stock_annualized_return": round(ss["annualized_return"], 6),
        "stock_annualized_volatility": round(ss["annualized_volatility"], 6),
        "market_annualized_return": round(ms["annualized_return"], 6),
        "market_annualized_volatility": round(ms["annualized_volatility"], 6),
        "units": "decimals (0.12 = 12%)",
    }


@tool_guard
def compare_key_metrics(symbols: List[str], period: str) -> Dict[str, Any]:
    """Compare total return, annualised return and volatility (PERCENT) across up to 25 symbols."""
    if (err := check_period(period)):
        return {"error": err}
    syms = [norm_symbol(s) for s in symbols][:MAX_COMPARE_SYMBOLS]
    data = close_frame(syms, period)
    if data.empty:
        return {"error": f"No data over {period}."}
    out: Dict[str, Any] = {}
    for sym in syms:
        if sym not in data.columns:
            out[sym] = {"error": "No data"}
            continue
        px = data[sym].dropna()
        if len(px) < 20:
            out[sym] = {"error": f"Only {len(px)} days"}
            continue
        st = annualised_stats(px)
        out[sym] = {"total_return_percent": round(st["total_return"] * 100, 2),
                    "annualized_return_percent": round(st["annualized_return"] * 100, 2),
                    "annualized_volatility_percent": round(st["annualized_volatility"] * 100, 2),
                    "return_to_volatility": round(st["annualized_return"] / st["annualized_volatility"], 3)
                    if st["annualized_volatility"] else None}
    res = {"comparison_period": period, "results": out}
    if len(symbols) > MAX_COMPARE_SYMBOLS:
        res["note"] = f"Only the first {MAX_COMPARE_SYMBOLS} symbols were compared."
    return res


# Return periods per year for each supported sampling interval (for annualising).
PERIODS_PER_YEAR = {"1d": TRADING_DAYS, "5d": 52, "1wk": 52, "1mo": 12, "3mo": 4}


@tool_guard
def calculate_sharpe_ratio(symbol: str, risk_free_rate_percent: float, period: str = "5y",
                           interval: str = "1d") -> Dict[str, Any]:
    """
    Annualised Sharpe = (annualised mean simple return - Rf) / annualised std dev.
    risk_free_rate_percent is in percent (4.5 = 4.5%). interval: '1d' (default), '1wk' or '1mo';
    returns are annualised with the matching number of periods per year.
    """
    if (err := check_period(period)):
        return {"error": err}
    if interval not in PERIODS_PER_YEAR:
        return {"error": f"Unsupported interval '{interval}'. Use one of: {', '.join(PERIODS_PER_YEAR)}."}
    trading_days = PERIODS_PER_YEAR[interval]
    rf = percent_to_decimal(risk_free_rate_percent)
    px = close_series(symbol, period, interval)
    if px.size < 20:
        return {"symbol": norm_symbol(symbol), "error": "Insufficient prices"}
    # Simple (arithmetic) returns, as in the Sortino, Trends and Portfolio figures: a mean of log
    # returns is lower by about sigma^2/2, which understates Sharpe badly for volatile stocks.
    r = px.pct_change().dropna()
    mu = float(r.mean()) * trading_days
    sigma = float(r.std(ddof=1)) * np.sqrt(trading_days)
    if not sigma or np.isnan(sigma):
        return {"symbol": norm_symbol(symbol), "error": "Zero/NaN volatility"}
    return {"symbol": norm_symbol(symbol), "period": period, "interval": interval,
            "risk_free_rate_decimal": rf, "sharpe_ratio": round((mu - rf) / sigma, 4),
            "annualized_return": round(mu, 6), "annualized_volatility": round(sigma, 6)}


@tool_guard
def calculate_sortino_ratio(symbol: str, risk_free_rate_percent: float, period: str = "5y") -> Dict[str, Any]:
    """
    Annualised Sortino = (annualised mean return - Rf) / annualised downside deviation.
    risk_free_rate_percent is in percent (4.2 = 4.2%).
    """
    if (err := check_period(period)):
        return {"error": err}
    rf = percent_to_decimal(risk_free_rate_percent)
    px = close_series(symbol, period)
    if px.size < 20:
        return {"symbol": norm_symbol(symbol), "error": "Insufficient prices"}
    r = px.pct_change().dropna()
    mar_d = (1 + rf) ** (1 / TRADING_DAYS) - 1
    dd = np.minimum(0.0, r - mar_d)
    dd_var = float(np.mean(np.square(dd)))
    if dd_var <= 0:
        return {"symbol": norm_symbol(symbol), "error": "No downside variance"}
    dstd = np.sqrt(dd_var) * np.sqrt(TRADING_DAYS)
    mean_ann = float(r.mean()) * TRADING_DAYS
    return {"symbol": norm_symbol(symbol), "period": period, "risk_free_rate_decimal": rf,
            "sortino_ratio": round((mean_ann - rf) / dstd, 4),
            "annualized_return": round(mean_ann, 6), "annualized_downside_volatility": round(float(dstd), 6)}


@tool_guard
def calculate_correlation_matrix(symbols: List[str], period: str = "5y") -> Dict[str, Any]:
    """Correlation matrix of daily log returns across 2–25 symbols."""
    if (err := check_period(period)):
        return {"error": err}
    syms = [norm_symbol(s) for s in symbols][:MAX_COMPARE_SYMBOLS]
    if len(syms) < 2:
        return {"error": "Requires at least two symbols"}
    data = close_frame(syms, period)
    if data.shape[1] < 2:
        return {"error": "Less than two symbols with data"}
    lr = np.log(data / data.shift(1)).dropna(how="all")
    cm = lr.corr().round(4)
    return {"period": period, "symbols": list(cm.columns),
            "correlation_matrix": {r: cm.loc[r].to_dict() for r in cm.index}}


@tool_guard
def calculate_treynor_ratio(symbol: str, risk_free_rate_percent: float, annualized_return: float, beta: float) -> Dict[str, Any]:
    """
    Treynor = (annualized_return - Rf) / beta.
    annualized_return is a DECIMAL (0.22 = 22%); risk_free_rate_percent is in percent (4.0 = 4%).
    """
    rf = percent_to_decimal(risk_free_rate_percent)
    ar, b = float(annualized_return), float(beta)
    if abs(b) < 1e-9:
        return {"symbol": symbol, "error": "Beta too close to zero"}
    return {"symbol": norm_symbol(symbol), "treynor_ratio": round((ar - rf) / b, 6),
            "annualized_return": ar, "beta": b, "risk_free_rate_decimal": rf}


@tool_guard
def calculate_jensens_alpha(symbol: str, risk_free_rate_percent: float, annualized_return: float,
                            beta: float, market_return: float) -> Dict[str, Any]:
    """
    Jensen's alpha = actual return - [Rf + beta * (market_return - Rf)].
    annualized_return and market_return are DECIMALS; risk_free_rate_percent is in percent.
    """
    rf = percent_to_decimal(risk_free_rate_percent)
    ar, mr, b = float(annualized_return), float(market_return), float(beta)
    exp = rf + b * (mr - rf)
    return {"symbol": norm_symbol(symbol), "jensens_alpha": round(ar - exp, 6),
            "expected_return_capm": round(exp, 6),
            "inputs": {"risk_free_rate_decimal": rf, "annualized_return": ar, "beta": b, "market_return": mr}}


@tool_guard
def calculate_capm_expected_return(stock_symbol: str, market_index_symbol: str, period: str = "5y",
                                   risk_free_rate_percent: Optional[float] = None) -> Dict[str, Any]:
    """
    One-shot CAPM: beta (vs market_index_symbol), market CAGR and risk-free rate →
    E(R) = Rf + beta * (Rm - Rf), plus Jensen's alpha vs the stock's actual CAGR.
    risk_free_rate_percent optional (4.5 = 4.5%); fetched automatically if omitted.
    """
    b = calculate_beta_and_volatility(stock_symbol, market_index_symbol, period)
    if "error" in b:
        return b
    if risk_free_rate_percent is None:
        rfr = get_risk_free_rate("US" if not market_index_symbol.upper().endswith(("FTSE", ".L")) else "UK")
        if "error" in rfr:
            return rfr
        rf, rf_src = rfr["rate_decimal_annual"], rfr.get("rate_symbol")
    else:
        rf, rf_src = percent_to_decimal(risk_free_rate_percent), "user"
    rm, beta = b["market_annualized_return"], b["beta"]
    exp = rf + beta * (rm - rf)
    return {"stock_symbol": b["stock_symbol"], "market_index_symbol": b["market_index_symbol"], "period": period,
            "beta": beta, "risk_free_rate_decimal": rf, "risk_free_source": rf_src,
            "market_return_decimal": rm, "market_risk_premium": round(rm - rf, 6),
            "capm_expected_return": round(exp, 6),
            "actual_annualized_return": b["stock_annualized_return"],
            "jensens_alpha": round(b["stock_annualized_return"] - exp, 6),
            "units": "decimals (0.12 = 12%)"}


# -----------------------------------------------------------------------------
# Technicals
# -----------------------------------------------------------------------------
@tool_guard
def generate_time_series_chart_data(symbol: str, period: str, metric: str) -> Dict[str, Any]:
    """Time-series points for charting one metric (Close/Open/High/Low/Volume). Thinned to ~260 points."""
    metric = metric.capitalize()
    if metric not in ["Close", "Open", "High", "Low", "Volume"]:
        return {"error": f"Invalid metric '{metric}'."}
    if (err := check_period(period)):
        return {"error": err}
    df = ohlcv_frame(symbol, period)
    if df.empty or metric not in df.columns:
        return {"error": f"No {metric} data for {symbol} over {period}"}
    s = df[metric].dropna()
    pts = [{"date": idx.strftime("%Y-%m-%d"), "value": int(v) if metric == "Volume" else round(float(v), 4)}
           for idx, v in s.items()]
    return {"symbol": norm_symbol(symbol), "metric": metric, "period": period,
            "title": f"{norm_symbol(symbol)} {metric} over {period}",
            "data_points": downsample(pts, MAX_CHART_POINTS), "total_points": len(pts)}


@tool_guard
def get_technical_indicators(symbol: str, period: str, short_window: int = 12, long_window: int = 26,
                             signal_window: int = 9, ma_window: int = 20) -> Dict[str, Any]:
    """Latest SMA(ma_window), MACD line/signal/histogram and RSI(14, Wilder) for a symbol."""
    if (err := check_period(period)):
        return {"error": err}
    close = close_series(symbol, period).ffill()
    if len(close) < max(long_window + signal_window, ma_window, 15):
        return {"error": f"Not enough data for {symbol} over {period} (need a longer period)."}
    sma = close.rolling(ma_window).mean()
    ema_s = close.ewm(span=short_window, adjust=False).mean()
    ema_l = close.ewm(span=long_window, adjust=False).mean()
    macd = ema_s - ema_l
    signal = macd.ewm(span=signal_window, adjust=False).mean()
    from .trends import _rsi                     # one RSI: 50 for a flat series, 100 only with gains
    rsi = _rsi(close, 14)
    last_rsi = float(rsi.iloc[-1]) if pd.notna(rsi.iloc[-1]) else 50.0
    return {
        "symbol": norm_symbol(symbol), "period": period, "as_of": str(close.index[-1].date()),
        "latest_close_price": round(float(close.iloc[-1]), 2),
        f"latest_sma_{ma_window}": round(float(sma.iloc[-1]), 2),
        "price_vs_sma": "above" if close.iloc[-1] > sma.iloc[-1] else "below",
        "latest_rsi_14": round(last_rsi, 2),
        "latest_macd_line": round(float(macd.iloc[-1]), 4),
        "latest_macd_signal": round(float(signal.iloc[-1]), 4),
        "latest_macd_histogram": round(float(macd.iloc[-1] - signal.iloc[-1]), 4),
        "note": "RSI>70 overbought, <30 oversold; positive MACD histogram = bullish momentum.",
    }


@tool_guard
def get_on_balance_volume(symbol: str, period: str) -> Dict[str, Any]:
    """On-Balance Volume: latest value plus its 20-day trend vs price trend."""
    if (err := check_period(period)):
        return {"error": err}
    df = ohlcv_frame(symbol, period)[["Close", "Volume"]].dropna()
    if len(df) < 2:
        return {"error": f"Insufficient data for OBV ({symbol})"}
    direction = np.sign(df["Close"].diff()).fillna(0)
    obv = (df["Volume"].astype(np.int64) * direction).cumsum()
    lb = min(20, len(df) - 1)
    return {"symbol": norm_symbol(symbol), "period": period, "as_of": str(df.index[-1].date()),
            "latest_on_balance_volume": int(obv.iloc[-1]),
            "obv_change_last_20d": int(obv.iloc[-1] - obv.iloc[-1 - lb]),
            "price_change_last_20d_percent": round(float(df["Close"].iloc[-1] / df["Close"].iloc[-1 - lb] - 1) * 100, 2),
            "note": "Rising price with falling OBV suggests weak conviction (divergence)."}


# -----------------------------------------------------------------------------
# Fundamentals
# -----------------------------------------------------------------------------
def _row(df: Optional[pd.DataFrame], names: List[str], col: int) -> float:
    """First available statement row among `names` for column `col` (NaN if absent)."""
    if df is None or df.empty or col >= df.shape[1]:
        return np.nan
    for n in names:
        if n in df.index:
            v = df.iloc[df.index.get_loc(n), col]
            if isinstance(v, pd.Series):
                v = v.iloc[0]
            if pd.notna(v):
                return float(v)
    return np.nan


@tool_guard
def calculate_ebitda(symbol: str) -> Dict[str, Any]:
    """EBITDA: Yahoo 'ebitda' field, else statement EBITDA, else EBIT + D&A, else NI + interest + tax + D&A."""
    t = yf.Ticker(norm_symbol(symbol))
    e = (t.info or {}).get("ebitda")
    if e:
        return {"symbol": norm_symbol(symbol), "ebitda": float(e), "source": "info"}
    fin = t.financials
    if fin is None or fin.empty:
        return {"error": f"No financials for {symbol}"}
    v = _row(fin, ["EBITDA", "Normalized EBITDA"], 0)
    if pd.notna(v):
        return {"symbol": norm_symbol(symbol), "ebitda": v, "source": "income_statement"}
    ebit = _row(fin, ["EBIT", "Operating Income"], 0)
    da = _row(fin, ["Reconciled Depreciation", "Depreciation And Amortization"], 0)
    if pd.notna(ebit) and pd.notna(da):
        return {"symbol": norm_symbol(symbol), "ebitda": ebit + da, "source": "ebit_plus_da"}
    ni, ie = _row(fin, ["Net Income"], 0), _row(fin, ["Interest Expense"], 0)
    tax = _row(fin, ["Tax Provision"], 0)
    if any(pd.isna(x) for x in (ni, tax, da)):
        return {"error": "Missing components for EBITDA add-back"}
    return {"symbol": norm_symbol(symbol), "ebitda": ni + (0 if pd.isna(ie) else ie) + tax + da,
            "source": "net_income_addback"}


@tool_guard
def get_pe_ratio(symbol: str) -> Dict[str, Any]:
    """Trailing (and forward, if available) P/E ratio."""
    info = ticker_info(symbol)
    pe, fpe = info.get("trailingPE"), info.get("forwardPE")
    if pe and pe > 0:
        return {"symbol": norm_symbol(symbol), "price_to_earnings_ratio": float(pe),
                "forward_pe": float(fpe) if fpe else None, "note": "Trailing P/E"}
    return {"symbol": norm_symbol(symbol), "error": "P/E missing or non-positive (loss-making?)",
            "forward_pe": float(fpe) if fpe else None}


@tool_guard
def calculate_piotroski_f_score(symbol: str) -> Dict[str, Any]:
    """Piotroski F-Score (0–9) from the latest two annual statements, with per-criterion breakdown."""
    t = yf.Ticker(norm_symbol(symbol))
    inc, bs, cf = t.financials, t.balance_sheet, t.cashflow
    if any(x is None or x.empty or x.shape[1] < 2 for x in (inc, bs, cf)):
        return {"symbol": norm_symbol(symbol), "error": "Missing/insufficient annual statements"}

    def g(df, names, c):
        return _row(df, names, c)

    ni = [g(inc, ["Net Income", "Net Income Common Stockholders"], c) for c in (0, 1)]
    ta = [g(bs, ["Total Assets"], c) for c in (0, 1)]
    cfo = g(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities",
                 "Total Cash From Operating Activities"], 0)
    ltd = [g(bs, ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"], c) for c in (0, 1)]
    ca = [g(bs, ["Current Assets", "Total Current Assets"], c) for c in (0, 1)]
    cl = [g(bs, ["Current Liabilities", "Total Current Liabilities"], c) for c in (0, 1)]
    sh = [g(bs, ["Ordinary Shares Number", "Share Issued"], c) for c in (0, 1)]
    gp = [g(inc, ["Gross Profit"], c) for c in (0, 1)]
    rev = [g(inc, ["Total Revenue", "Operating Revenue"], c) for c in (0, 1)]

    def div(a, b):
        return a / b if pd.notna(a) and pd.notna(b) and b != 0 else np.nan

    roa = [div(ni[i], ta[i]) for i in (0, 1)]
    cr = [div(ca[i], cl[i]) for i in (0, 1)]
    gm = [div(gp[i], rev[i]) for i in (0, 1)]
    at = [div(rev[i], ta[i]) for i in (0, 1)]

    def ok(cond, *vals):
        return bool(all(pd.notna(v) for v in vals) and cond())

    d = {
        "P1_ROA_Positive": ok(lambda: roa[0] > 0, roa[0]),
        "P2_CFO_Positive": ok(lambda: cfo > 0, cfo),
        "P3_ROA_Improvement": ok(lambda: roa[0] > roa[1], *roa),
        "P4_Accruals_CFO_gt_NetIncome": ok(lambda: cfo > ni[0], cfo, ni[0]),
        # No long-term debt in either year counts as "not increased"
        "L1_Leverage_Not_Increased": ok(lambda: ltd[0] <= ltd[1], *ltd) or (pd.isna(ltd[0]) and pd.isna(ltd[1])),
        "L2_Current_Ratio_Improvement": ok(lambda: cr[0] > cr[1], *cr),
        "L3_No_New_Shares": ok(lambda: sh[0] <= sh[1], *sh),
        "O1_Gross_Margin_Improvement": ok(lambda: gm[0] > gm[1], *gm),
        "O2_Asset_Turnover_Improvement": ok(lambda: at[0] > at[1], *at),
    }
    missing = [k for k, v in {"ROA": roa[0], "CFO": cfo, "current_ratio": cr[0], "gross_margin": gm[0],
                              "shares": sh[0]}.items() if pd.isna(v)]
    out = {"symbol": norm_symbol(symbol), "piotroski_f_score": int(sum(d.values())), "breakdown": d,
           "fiscal_years": [str(c.date()) if hasattr(c, "date") else str(c) for c in inc.columns[:2]]}
    if missing:
        out["warning"] = f"Inputs unavailable (scored as fail): {', '.join(missing)}"
    return out


@tool_guard
def calculate_peg_ratio(symbol: str) -> Dict[str, Any]:
    """PEG = P/E ÷ EPS growth (%). Uses Yahoo 'trailingPegRatio' when present, else computes it."""
    info = ticker_info(symbol)
    pe = info.get("trailingPE")
    yahoo_peg = info.get("trailingPegRatio") or info.get("pegRatio")
    growth = next((float(info[k]) for k in ("earningsGrowth", "earningsQuarterlyGrowth")
                   if info.get(k) is not None), None)
    out: Dict[str, Any] = {"symbol": norm_symbol(symbol), "pe_ratio": pe,
                           "yahoo_peg_ratio": float(yahoo_peg) if yahoo_peg else None}
    if pe and growth and 0 < growth <= 3.0:
        out.update({"annual_eps_growth_percent": round(growth * 100, 2),
                    "peg_ratio": round(float(pe) / (growth * 100), 4),
                    "note": "PEG ≈ 1 fairly valued; < 1 potentially undervalued relative to growth."})
    elif not yahoo_peg:
        out["error"] = "Missing/implausible inputs (P/E or positive EPS growth)."
    return out


@tool_guard
def get_daily_returns(symbols: List[str], period: str = "1y", max_points: int = 60) -> Dict[str, Any]:
    """
    Aligned daily arithmetic returns (DECIMALS) for symbols, limited to the most recent
    max_points days (default 60) to stay within token limits. For portfolio
    construction use build_index_portfolio instead, which keeps the data server-side.
    """
    if (err := check_period(period)):
        return {"error": err}
    syms = [norm_symbol(s) for s in symbols][:MAX_COMPARE_SYMBOLS]
    close = close_frame(syms, period)
    if close.empty or len(close) < 2:
        return {"error": "Insufficient price data to compute returns."}
    ret = close.ffill().pct_change().dropna(how="all").tail(max(2, min(int(max_points), 260)))
    return {"period": period, "days": len(ret),
            "daily_returns": {c: [round(float(x), 6) for x in ret[c].fillna(0.0)] for c in ret.columns}}


# -----------------------------------------------------------------------------
# Agent
# -----------------------------------------------------------------------------
@tool_guard
def get_stock_news(symbols: List[str], limit: int = 5) -> Dict[str, Any]:
    """
    Recent news headlines (up to ~6 months) for 1-8 stocks or trackers, from Yahoo Finance and the
    BBC / Sky News business feeds. Each item has title, url, publisher, published (UTC), a concise
    summary and sentiment.label ('positive' = likely good for the share price, 'negative' = likely
    bad, 'neutral') — rule-based from the wording, a quick guide only.
    """
    from . import news as news_mod
    return news_mod.get_news(symbols, limit)


from .company import get_company_snapshot  # noqa: E402


CALCULATION_TOOLS = [
    get_trend_report,
    get_last_stock_price, get_aggregated_stock_data, get_major_index_symbols,
    get_risk_free_rate, get_historical_market_return,
    calculate_beta_and_volatility, calculate_capm_expected_return, compare_key_metrics,
    calculate_sharpe_ratio, calculate_sortino_ratio, calculate_treynor_ratio,
    calculate_jensens_alpha, calculate_correlation_matrix,
    generate_time_series_chart_data, get_technical_indicators, get_on_balance_volume,
    calculate_ebitda, get_pe_ratio, calculate_piotroski_f_score, calculate_peg_ratio,
    get_daily_returns, get_stock_news, get_company_snapshot,
]

CALCULATION_INSTRUCTION = """
You are a specialist financial analyst. Answer questions about individual stocks,
indices and small sets of symbols using ONLY the tools provided — never invent numbers.

Symbols & indices
- Use Yahoo Finance symbols. London listings end in '.L' (BP -> 'BP.L', Barclays -> 'BARC.L').
- Market index symbols: S&P 500 '^GSPC', NASDAQ-100 '^NDX', FTSE 100 '^FTSE', Dow '^DJI'.
- If the user names a company, map it to its ticker yourself; if genuinely ambiguous, ask.
- get_major_index_symbols returns constituents and the benchmark symbol for an index.

Units
- Tools return returns/volatility as DECIMALS (0.12 = 12%) unless the key says _percent.
- Risk-free rates are passed in PERCENT via risk_free_rate_percent (4.5 means 4.5%, 0.5 means
  0.5%). annualized_return / market_return arguments are DECIMALS, as the tools return them.
- If no risk-free rate is given, call get_risk_free_rate first and pass its rate_percent_annual.
- For how indicators have trended over days/weeks/months/quarters/half-years for one or more
  symbols or trackers (^GSPC, SPY…), call get_trend_report once with all the symbols.
- For CAPM questions prefer calculate_capm_expected_return (one call).
- For a company overview / profile / "tell me about X" / market cap, dividend yield, 52-week
  range, next earnings date or analyst targets, call get_company_snapshot once with all the
  symbols. The client shows a snapshot card, so summarise in 2-4 bullets; quote analyst targets
  as "the analyst consensus", never as your own recommendation.
- For news, headlines, "what's happening with X" or "why did X move", call get_stock_news once
  with all the symbols. The client shows the headlines as linked cards with ▲/▼ arrows, so do NOT
  repeat every headline: give a 2–4 bullet digest (overall tone, the main stories) and mention that
  sentiment is rule-based from the wording. Never invent headlines or links.

Efficiency (rate limits matter)
- Call independent tools in parallel in a single step where possible.
- Do not call the same tool twice with identical arguments.
- For more than 25 symbols, or "build/recommend a portfolio", say that the Portfolio
  specialist handles it — do not attempt it yourself.

Answer format
- Lead with the direct answer, then a compact markdown table of the key figures,
  then 1–3 bullets of interpretation. Show percentages to 2 dp.
- When a tool returns an error, say so plainly and suggest a fix (e.g. a different period).
- End with: "_Educational demo — not financial advice._"
""".strip()


def make_calculation_agent(name: str = "Financial_Calculation_Agent", model: str | None = None,
                           **kw) -> LlmAgent:
    """
    Factory so several parents can each own a fresh instance (ADK allows one parent per agent).
    ``model`` overrides the configured model (FINANCE_MODEL_CALCULATION / FINANCE_MODEL).
    """
    return LlmAgent(
        name=name,
        model=build_model(agent_model_name("calculation", model)),
        description=("Single-stock and small-basket analysis: prices, history, charts, index "
                     "constituents, beta/CAPM, Sharpe/Sortino/Treynor/Jensen, correlation, "
                     "RSI/MACD/SMA/OBV, P/E, PEG, EBITDA, Piotroski F-Score, company snapshots, recent news headlines."),
        instruction=CALCULATION_INSTRUCTION,
        tools=list(CALCULATION_TOOLS),
        generate_content_config=generate_content_config(),
        **kw,
    )


# Back-compat module-level instance (unparented; the router builds its own).
calculation_agent = make_calculation_agent()
