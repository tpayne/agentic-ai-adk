# company.py
"""
Company snapshot: the "at a glance" profile most stock tools lead with: name, sector, size,
valuation, dividend, 52-week range, next earnings date and the analysts' consensus.

Source: Yahoo Finance via yfinance (``Ticker.info`` and ``Ticker.calendar``). Fields Yahoo
doesn't have for a symbol (common for ETFs, indices and smaller listings) come back as null.
Cached for SNAPSHOT_CACHE_SECONDS (default 1 hour).
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import yfinance as yf

from .config import env_int, get_logger
from .market_data import norm_symbol, ticker_info, tool_guard

logger = get_logger("company")

MAX_SYMBOLS = 8
_cache: Dict[str, tuple] = {}
_lock = threading.Lock()


class SnapshotUnavailable(RuntimeError):
    """Yahoo couldn't be reached for any requested symbol."""


def _num(info: Dict[str, Any], *keys: str) -> Optional[float]:
    for k in keys:
        v = info.get(k)
        if isinstance(v, (int, float)) and v == v:      # not NaN
            return float(v)
    return None


def _next_earnings(symbol: str) -> Optional[str]:
    try:
        cal = yf.Ticker(symbol).calendar or {}
    except Exception:                                    # optional: never fatal
        return None
    dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
    today = date.today()
    for d in dates or []:
        d = d.date() if isinstance(d, datetime) else d
        if isinstance(d, date) and d >= today:
            return d.isoformat()
    return None


def _snapshot(symbol: str) -> Dict[str, Any]:
    info = ticker_info(symbol)
    if not info or not (info.get("shortName") or info.get("longName") or info.get("quoteType")):
        return {"symbol": symbol, "error": "No company data for this symbol."}
    price = _num(info, "currentPrice", "regularMarketPrice", "previousClose")
    lo, hi = _num(info, "fiftyTwoWeekLow"), _num(info, "fiftyTwoWeekHigh")
    target = _num(info, "targetMeanPrice")
    # yfinance 1.x reports dividendYield in percent (0.32 = 0.32%); the trailing yield is a decimal.
    dy = _num(info, "dividendYield")
    dy = dy / 100 if dy is not None else _num(info, "trailingAnnualDividendYield")
    rec = info.get("recommendationKey")
    return {
        "symbol": symbol,
        "name": info.get("longName") or info.get("shortName"),
        "type": (info.get("quoteType") or "").lower() or None,
        "exchange": info.get("fullExchangeName") or info.get("exchange"),
        "currency": info.get("currency"),
        "sector": info.get("sector"), "industry": info.get("industry"),
        "country": info.get("country"), "website": info.get("website"),
        "employees": info.get("fullTimeEmployees"),
        "summary": (info.get("longBusinessSummary") or "")[:600] or None,
        "price": price,
        "day_change_percent": _num(info, "regularMarketChangePercent"),
        "market_cap": _num(info, "marketCap", "totalAssets"),
        "pe_trailing": _num(info, "trailingPE"), "pe_forward": _num(info, "forwardPE"),
        "price_to_book": _num(info, "priceToBook"),
        "dividend_yield": dy,
        "beta": _num(info, "beta", "beta3Year"),
        "week52_low": lo, "week52_high": hi,
        "week52_position": round((price - lo) / (hi - lo), 3) if None not in (price, lo, hi) and hi > lo else None,
        "next_earnings": _next_earnings(symbol) if (info.get("quoteType") or "").upper() == "EQUITY" else None,
        "analysts": {
            "count": info.get("numberOfAnalystOpinions"),
            "consensus": rec.replace("_", " ") if isinstance(rec, str) and rec != "none" else None,
            "target_mean": target,
            "target_low": _num(info, "targetLowPrice"), "target_high": _num(info, "targetHighPrice"),
            "upside": round(target / price - 1, 4) if target and price else None,
        },
    }


def snapshot(symbol: str) -> Dict[str, Any]:
    sym = norm_symbol(symbol)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(sym)
        if hit and now - hit[0] < env_int("SNAPSHOT_CACHE_SECONDS", 3600):
            return hit[1]
    data = _snapshot(sym)
    if "error" in data:                  # Yahoo often answers a blip with empty info: retry next time
        return data
    with _lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[sym] = (now, data)
    return data


def snapshots(symbols: List[str]) -> Dict[str, Any]:
    """{"results": {SYMBOL: snapshot}} for up to 8 symbols (validated like the news endpoint)."""
    from .news import validate_symbols

    syms = validate_symbols(symbols)                     # ValueError on bad input
    results, failed = {}, []
    with ThreadPoolExecutor(max_workers=min(4, len(syms))) as pool:
        for s, fut in [(s, pool.submit(snapshot, s)) for s in syms]:
            try:
                results[s] = fut.result()
            except Exception as e:
                logger.warning("Snapshot failed for %s: %s", s, e)
                failed.append(s)
    if not results:
        raise SnapshotUnavailable("Company data is unavailable right now.")
    return {"results": results, "unavailable": failed,
            "note": "Yahoo Finance data; analyst figures are the published consensus, not advice."}


@tool_guard
def get_company_snapshot(symbols: List[str]) -> Dict[str, Any]:
    """
    Company profile for 1-8 symbols: name, sector/industry, market cap, price, P/E (trailing and
    forward), price-to-book, dividend yield (decimal), beta, 52-week low/high and where the price
    sits in that range (0 = at the low, 1 = at the high), next earnings date, and the analyst
    consensus (count, rating, mean/low/high price target, implied upside as a decimal).
    """
    return snapshots(symbols)
