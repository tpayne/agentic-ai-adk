# market_data.py
"""
Low-level helpers shared by the tool modules.

Fixes for issues seen with yfinance >= 0.2.48 / 1.x:
* ``yf.download('MSFT')`` now returns MultiIndex columns ``(Price, Ticker)``
  even for a single symbol, so ``df['Close']`` is a DataFrame. Code that did
  ``float(row['Close'])`` or ``df['SMA'] = df['Close'].rolling(...)`` crashed
  ("float() argument must be ... not 'Series'"). ``close_series`` /
  ``ohlcv_frame`` always return flat, single-symbol data.
* Yahoo throttles aggressively (YFRateLimitError / "Too Many Requests").
  ``download`` retries with backoff.
* Tool results containing NaN/inf/numpy scalars are not valid JSON and break
  the function-response round trip to the LLM. ``json_safe`` cleans them and
  ``tool_guard`` applies that to every tool and converts exceptions into
  ``{'error': ...}`` dicts so one bad symbol never aborts an agent run.
"""
from __future__ import annotations

import functools
import math
import re
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd
import yfinance as yf

from .config import env_int, get_logger

logger = get_logger("market_data")

TRADING_DAYS = 252
VALID_PERIODS = {"1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"}
VALID_INTERVALS = {"1m", "2m", "5m", "15m", "30m", "60m", "90m", "1h", "1d", "5d", "1wk", "1mo", "3mo"}

MAX_CHART_POINTS = env_int("MAX_CHART_POINTS", 260)
MAX_OHLCV_ROWS = env_int("MAX_OHLCV_ROWS", 260)
MAX_COMPARE_SYMBOLS = env_int("MAX_COMPARE_SYMBOLS", 25)


# -----------------------------------------------------------------------------
# JSON safety & tool guard
# -----------------------------------------------------------------------------
def json_safe(obj: Any) -> Any:
    """Recursively convert numpy/pandas values and NaN/inf to JSON-safe types."""
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [json_safe(v) for v in obj]
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(obj, (pd.Timestamp,)):
        return obj.isoformat()
    return obj


def tool_guard(fn: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
    """Wrap a tool so it always returns a JSON-safe dict and never raises."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return json_safe(fn(*args, **kwargs))
        except Exception as e:  # pragma: no cover - defensive
            logger.exception("Tool %s failed", fn.__name__)
            # The message is relayed to HTTP clients (SSE tool_result), so it must
            # not include exception text; the full traceback is in the server log.
            return {"error": f"{fn.__name__} failed because of an internal error ({type(e).__name__}). "
                             "Try again or rephrase."}

    return wrapper


# -----------------------------------------------------------------------------
# Units
# -----------------------------------------------------------------------------
def percent_to_decimal(rate_percent: float) -> float:
    """
    Convert a rate given in PERCENT (4.5 = 4.5%, 0.5 = 0.5%) to a decimal.

    Tool parameters that take a rate are named ``*_percent`` so the unit is part
    of the contract the model sees. (An earlier version guessed the unit from
    the magnitude, which misread any rate below 1% — e.g. 0.5% became 50%.)
    """
    return float(rate_percent) / 100.0


def norm_symbol(symbol: str) -> str:
    return str(symbol).strip().upper()


_CUSTOM_PERIOD_RE = re.compile(r"^(\d{1,3})(d|wk|mo|y)$")


def period_kwargs(period: str) -> Dict[str, Any]:
    """
    Map a period to yf.download kwargs. Yahoo only accepts a fixed set
    (1y, 2y, 5y…); LLMs naturally produce '3y', '18mo', '4y' from prompts like
    "over the last 3 years", which previously failed. Those are converted to
    an explicit start date.
    """
    p = str(period).strip().lower()
    if p in VALID_PERIODS:
        return {"period": p}
    m = _CUSTOM_PERIOD_RE.match(p)
    if not m:
        raise ValueError(f"Invalid period '{period}'")
    n, unit = int(m.group(1)), m.group(2)
    offset = {"d": pd.DateOffset(days=n), "wk": pd.DateOffset(weeks=n),
              "mo": pd.DateOffset(months=n), "y": pd.DateOffset(years=n)}[unit]
    return {"start": (pd.Timestamp.today().normalize() - offset).strftime("%Y-%m-%d")}


def check_period(period: str) -> Optional[str]:
    try:
        period_kwargs(period)
        return None
    except ValueError:
        return (f"Invalid period '{period}'. Use e.g. 1mo, 3mo, 6mo, ytd, 1y, 2y, 3y, 5y, 10y, max "
                "(any N d/wk/mo/y works).")


# -----------------------------------------------------------------------------
# Downloads
# -----------------------------------------------------------------------------
def _is_rate_limit(e: Exception) -> bool:
    name = type(e).__name__
    return "RateLimit" in name or "Too Many Requests" in str(e) or "429" in str(e)


def download(symbols: Iterable[str] | str, period: str = "1y", interval: str = "1d",
             auto_adjust: bool = True, attempts: int = 3, **kw) -> pd.DataFrame:
    """yf.download with retry/backoff on throttling. Always multi-level columns."""
    syms = [symbols] if isinstance(symbols, str) else list(symbols)
    last: Exception | None = None
    for i in range(attempts):
        try:
            df = yf.download(
                syms, interval=interval, **period_kwargs(period), auto_adjust=auto_adjust,
                progress=False, group_by="column", multi_level_index=True,
                threads=True, **kw,
            )
            return df if df is not None else pd.DataFrame()
        except Exception as e:
            last = e
            if not _is_rate_limit(e) or i == attempts - 1:
                raise
            time.sleep(2 ** (i + 1))
    raise last  # pragma: no cover


def field_frame(df: pd.DataFrame, field: str) -> pd.DataFrame:
    """Return a symbols-as-columns frame for one OHLCV field."""
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        if field not in df.columns.get_level_values(0):
            return pd.DataFrame()
        out = df[field]
    else:
        out = df[[field]] if field in df.columns else pd.DataFrame()
    if isinstance(out, pd.Series):
        out = out.to_frame()
    return out.astype(float)


def close_frame(symbols: List[str], period: str, interval: str = "1d") -> pd.DataFrame:
    df = download(symbols, period=period, interval=interval)
    return field_frame(df, "Close").dropna(axis=1, how="all")


def close_series(symbol: str, period: str, interval: str = "1d") -> pd.Series:
    """Flat Close series for one symbol (empty Series if unavailable)."""
    sym = norm_symbol(symbol)
    c = close_frame([sym], period, interval)
    if c.empty:
        return pd.Series(dtype=float, name=sym)
    s = c[sym] if sym in c.columns else c.iloc[:, 0]
    return s.dropna().rename(sym)


def ohlcv_frame(symbol: str, period: str, interval: str = "1d") -> pd.DataFrame:
    """Flat Open/High/Low/Close/Volume frame for one symbol."""
    sym = norm_symbol(symbol)
    df = download([sym], period=period, interval=interval)
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        lvl1 = df.columns.get_level_values(1)
        df = df.xs(sym if sym in lvl1 else lvl1[0], axis=1, level=1)
    cols = [c for c in ["Open", "High", "Low", "Close", "Volume"] if c in df.columns]
    return df[cols].dropna(how="all")


def ticker_info(symbol: str) -> Dict[str, Any]:
    for i in range(3):
        try:
            return yf.Ticker(norm_symbol(symbol)).info or {}
        except Exception as e:
            if not _is_rate_limit(e) or i == 2:
                raise
            time.sleep(2 ** (i + 1))
    return {}


def downsample(points: List[Dict[str, Any]], max_points: int) -> List[Dict[str, Any]]:
    """Evenly thin a time series, always keeping the last point."""
    n = len(points)
    if n <= max_points or max_points < 2:
        return points
    step = (n - 1) / (max_points - 1)
    idx = sorted({round(i * step) for i in range(max_points)} | {n - 1})
    return [points[i] for i in idx]


def annualised_stats(px: pd.Series) -> Dict[str, float]:
    """CAGR, annualised vol (log returns) for a price series."""
    px = px.dropna()
    if len(px) < 2:
        return {}
    tr = px.iloc[-1] / px.iloc[0] - 1
    if isinstance(px.index, pd.DatetimeIndex):
        years = (px.index[-1] - px.index[0]).days / 365.25
    else:
        years = len(px) / TRADING_DAYS
    cagr = (1 + tr) ** (1 / years) - 1 if years > 0 and tr > -1 else float("nan")
    lr = np.log(px / px.shift(1)).dropna()
    vol = float(lr.std(ddof=1) * np.sqrt(TRADING_DAYS)) if len(lr) > 1 else float("nan")
    return {"total_return": float(tr), "annualized_return": float(cagr), "annualized_volatility": vol}
