"""
symbol_search.py — ticker lookup for the web client's symbol box (no LLM).

* ``search(query)``   — match a ticker or a company name ("Co", "coca cola", "BP.L") to
  Yahoo Finance symbols, best match first.
* ``validate(symbols)`` — is each symbol a real Yahoo Finance symbol, and what is it called?

Both use Yahoo's search endpoint (via ``yfinance.Search``) and cache answers for a few hours.
Yahoo ranks short prefixes poorly ("Co" -> NVIDIA, copper futures), so a small directory of the
supported indices' constituents (ticker + company name, from the same Wikipedia tables the
portfolio builder reads) is searched first: "Co" -> Coca-Cola, Costco, Colgate-Palmolive, ...
It loads in the background on first use and refreshes daily; until then Yahoo answers alone.
A lookup that FAILS (network, Yahoo down) raises ``LookupUnavailable``; it is never reported
as "not found", so a valid ticker is not shown as invalid just because Yahoo was unreachable.
"""
from __future__ import annotations

import io
import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional

import pandas as pd
import yfinance as yf

from finance_agents.index_symbols import FAILURE_CACHE_TTL_SECONDS, INDEXES, _column_key, _fetch_html

logger = logging.getLogger(__name__)

# Securities the trend reports can chart; futures, options, currencies and crypto are left out.
ALLOWED_TYPES = {"EQUITY", "ETF", "INDEX", "MUTUALFUND"}
TYPE_LABELS = {"EQUITY": "Stock", "ETF": "ETF", "INDEX": "Index", "MUTUALFUND": "Fund"}
# Yahoo exchange codes -> readable names (anything else is shown as Yahoo's own exchange name).
EXCHANGES = {
    "NMS": "NASDAQ", "NGM": "NASDAQ", "NCM": "NASDAQ", "NIM": "NASDAQ", "NAS": "NASDAQ",
    "NYQ": "NYSE", "NYS": "NYSE", "PCX": "NYSE Arca", "ASE": "NYSE American", "BTS": "Cboe",
    "SNP": "S&P", "DJI": "Dow Jones", "WCB": "Cboe", "CXI": "Cboe", "FGI": "FTSE",
    "LSE": "London", "IOB": "London IOB", "GER": "Xetra", "FRA": "Frankfurt", "PAR": "Paris",
    "AMS": "Amsterdam", "EBS": "Swiss", "MIL": "Milan", "MCE": "Madrid", "TOR": "Toronto",
    "HKG": "Hong Kong", "JPX": "Tokyo", "ASX": "ASX", "NSI": "NSE India", "BSE": "BSE India",
}

MAX_QUERY_LEN = 60
MAX_RESULTS = 10
MAX_VALIDATE = 8
# Letters, digits, spaces and the punctuation found in tickers and company names.
_QUERY_RE = re.compile(r"^[\w .,&'()\-^=/+]+$", re.UNICODE)
_SYMBOL_RE = re.compile(r"^\^?[A-Z0-9][A-Z0-9.\-=&]{0,19}$")

_TTL_SECONDS = 6 * 3600
_CACHE_MAX = 2000
_cache: Dict[tuple, tuple] = {}
_lock = threading.Lock()


class LookupUnavailable(RuntimeError):
    """Yahoo's search could not be reached or answered with an error."""


def clean_query(query: str) -> str:
    q = " ".join(str(query or "").split())
    if not q:
        raise ValueError("Type a ticker or company name.")
    if len(q) > MAX_QUERY_LEN:
        raise ValueError(f"Search text is limited to {MAX_QUERY_LEN} characters.")
    if not _QUERY_RE.match(q):
        raise ValueError("Search text can contain letters, digits, spaces and . , & ' ( ) - ^ = / +")
    return q


def clean_symbol(symbol: str) -> str:
    s = str(symbol or "").strip().upper()
    if not _SYMBOL_RE.match(s):
        raise ValueError(f"'{symbol}' is not a valid ticker format.")
    return s


def _cached(key: tuple, fn):
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _TTL_SECONDS:
            return hit[1]
    value = fn()   # outside the lock: a slow lookup must not block other lookups
    with _lock:
        if len(_cache) >= _CACHE_MAX:   # drop the oldest tenth
            for k in sorted(_cache, key=lambda k: _cache[k][0])[: _CACHE_MAX // 10]:
                _cache.pop(k, None)
        _cache[key] = (now, value)
    return value


def _yahoo_quotes(query: str) -> List[Dict[str, Any]]:
    try:
        s = yf.Search(query, max_results=MAX_RESULTS, news_count=0, lists_count=0,
                      include_cb=False, recommended=0, timeout=8, raise_errors=True)
        quotes = s.quotes
    except Exception as e:   # network error, HTTP error, Yahoo down, bad JSON
        raise LookupUnavailable(f"Symbol lookup is unavailable right now ({type(e).__name__}).") from e
    return quotes if isinstance(quotes, list) else []


def _row(q: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    sym = str(q.get("symbol") or "").strip().upper()
    qtype = str(q.get("quoteType") or "").upper()
    if not sym or qtype not in ALLOWED_TYPES:
        return None
    name = " ".join(str(q.get("longname") or q.get("shortname") or "").split()) or sym
    exch = str(q.get("exchange") or "")
    return {"symbol": sym, "name": name, "type": TYPE_LABELS.get(qtype, qtype.title()),
            "exchange": EXCHANGES.get(exch, q.get("exchDisp") or exch)}


# ----------------------------------------------------------------------------- index directory
_NAME_COLUMNS = ("security", "company", "name", "constituent", "company name")
_DIR_TTL = 24 * 3600
_directory: Dict[str, Dict[str, Any]] = {}     # SYMBOL -> row
_dir_loaded_at = 0.0
_dir_loading = False
_dir_lock = threading.Lock()


def _directory_rows(html: str, spec) -> List[Dict[str, Any]]:
    """(symbol, company name) pairs from the constituents table of one index page."""
    rows: List[Dict[str, Any]] = []
    for tbl in pd.read_html(io.StringIO(html)):
        keys = {_column_key(c): c for c in tbl.columns}
        sym_col = next((keys[c] for c in spec.columns if c in keys), None)
        name_col = next((keys[c] for c in _NAME_COLUMNS if c in keys), None)
        if sym_col is None or name_col is None or len(tbl) < spec.min_rows * 0.9:
            continue
        for raw_sym, raw_name in zip(tbl[sym_col].astype(str), tbl[name_col].astype(str)):
            sym, name = spec.normalise(raw_sym), " ".join(raw_name.split())
            if sym and _SYMBOL_RE.match(sym) and name and name.lower() != "nan":
                rows.append({"symbol": sym, "name": name, "type": "Stock",
                             "exchange": "London" if sym.endswith(".L") else "US", "index": spec.display_name})
        if rows:
            break
    return rows


def _load_directory() -> None:
    global _dir_loaded_at, _dir_loading
    found: Dict[str, Dict[str, Any]] = {}
    try:
        for spec in INDEXES.values():
            for url in spec.urls:
                try:
                    rows = _directory_rows(_fetch_html(url), spec)
                except Exception as e:   # one page failing must not stop the others
                    logger.info("Symbol directory: %s unavailable (%s)", url, e)
                    continue
                if rows:
                    for r in rows:
                        found.setdefault(r["symbol"], r)
                    break
        with _dir_lock:
            if found:
                _directory.clear()
                _directory.update(found)
            # A failed load (Wikipedia unreachable) is retried after the short failure TTL,
            # not kept for the full day.
            now = time.monotonic()
            _dir_loaded_at = now if found else now - max(0.0, _DIR_TTL - FAILURE_CACHE_TTL_SECONDS)
        logger.info("Symbol directory: %d index constituents", len(found))
    finally:
        with _dir_lock:
            _dir_loading = False


def _directory_snapshot() -> Dict[str, Dict[str, Any]]:
    """The directory as loaded so far; starts a background (re)load when missing or stale."""
    global _dir_loading
    with _dir_lock:
        stale = not _dir_loaded_at or time.monotonic() - _dir_loaded_at > _DIR_TTL
        if stale and not _dir_loading:
            _dir_loading = True
            threading.Thread(target=_load_directory, name="symbol-directory", daemon=True).start()
        return dict(_directory)


def _directory_matches(q: str, directory: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Prefix matches on ticker or company name, best first."""
    qu, ql = q.upper(), q.lower()
    scored = []
    for sym, r in directory.items():
        name = r["name"].lower()
        bare = name[4:] if name.startswith("the ") else name
        sym_pre, name_pre = sym.startswith(qu), bare.startswith(ql)
        if sym == qu:
            score = 0
        elif sym_pre and name_pre:      # "Co" -> COST (Costco), COIN (Coinbase)
            score = 1
        elif name_pre or sym_pre:       # "Co" -> KO (Coca-Cola), COF (Capital One)
            score = 2
        elif any(w.startswith(ql) for w in re.split(r"[\s\-&.,()/]+", bare)):
            score = 3
        else:
            continue
        scored.append((score, len(r["name"]), sym, r))
    return [r for *_, r in sorted(scored, key=lambda t: t[:3])]


def search(query: str, limit: int = 8) -> Dict[str, Any]:
    """Symbols matching a ticker or company name, best first. ``exact`` is the result whose
    symbol is exactly what was typed (so "bp.l" or "AAPL" can be accepted as-is)."""
    q = clean_query(query)
    limit = max(1, min(int(limit), MAX_RESULTS))
    local = _directory_matches(q, _directory_snapshot())
    local_exact = next((r for r in local if r["symbol"] == q.upper()), None)
    if local_exact or len(local) >= limit:
        # The directory answers fully: no Yahoo round trip (and nothing to fail).
        return {"query": q, "results": local[:limit], "exact": local_exact}

    def lookup() -> List[Dict[str, Any]]:
        rows, seen = [], set()
        for quote in _yahoo_quotes(q):
            r = _row(quote)
            if r and r["symbol"] not in seen:
                seen.add(r["symbol"])
                rows.append(r)
        return rows

    try:
        rows = _cached(("search", q.lower()), lookup)
    except LookupUnavailable:
        if local:      # Yahoo down: still offer what the directory has
            return {"query": q, "results": local[:limit], "exact": None, "partial": True}
        raise
    seen = {r["symbol"] for r in local}
    rows = local + [r for r in rows if r["symbol"] not in seen]
    exact = next((r for r in rows if r["symbol"] == q.upper()), None)
    if exact:   # an exact ticker match always comes first
        rows = [exact] + [r for r in rows if r is not exact]
    return {"query": q, "results": rows[:limit], "exact": exact}


def validate_one(symbol: str) -> Dict[str, Any]:
    """{"symbol", "valid", "name", "exchange", "type"} for one symbol (bad format = not valid)."""
    try:
        s = clean_symbol(symbol)
    except ValueError:
        return {"symbol": str(symbol or "").strip().upper(), "valid": False, "name": None,
                "reason": "Not a ticker format"}
    hit = search(s, limit=MAX_RESULTS)["exact"]
    if hit:
        return {**hit, "valid": True}
    return {"symbol": s, "valid": False, "name": None, "reason": "No Yahoo Finance symbol by that name"}


def validate(symbols: List[str]) -> Dict[str, Dict[str, Any]]:
    """Validate up to MAX_VALIDATE symbols. Raises LookupUnavailable if Yahoo can't be asked."""
    if len(symbols) > MAX_VALIDATE:
        raise ValueError(f"Validate at most {MAX_VALIDATE} symbols at a time.")
    out: Dict[str, Dict[str, Any]] = {}
    for sym in symbols:
        r = validate_one(sym)
        out[r["symbol"]] = r
    return out
