"""
Recent news headlines for stocks and trackers, with a concise summary and a price-sentiment call.

Sources
* Yahoo Finance news via yfinance (``Ticker.get_news``) — per-symbol: title, publisher, link,
  publish time and Yahoo's own one- or two-sentence summary. Yahoo returns only its latest ~100
  articles per symbol, so for heavily covered companies it spans days, for smaller ones weeks.
* RSS feeds — by default BBC News Business and Sky News Business (``NEWS_RSS_FEEDS`` to change:
  comma-separated ``Name|URL`` pairs, or ``none``). These are general business feeds, so only
  items that mention the company are kept. Each carries a headline, link and one-line description.
Items older than ``NEWS_WINDOW_DAYS`` (default 183, ~6 months) are dropped; duplicates across
sources (same headline) are merged.

Relevance: an article is kept only if the company's name or ticker appears in its title (strong)
or summary (weak) — Yahoo's per-symbol feed also carries market-wide and competitor stories.

Sentiment is rule-based (no AI model): a finance word list scored on the title (double weight) and
summary — "beats estimates", "upgrade", "record high" count up; "misses", "downgrade", "lawsuit",
"plunges" count down, with simple negation ("not", "no", "fails to"). Positive -> up (▲ green),
negative -> down (▼ red), otherwise neutral. It reads the wording, not the economics: "oil falls"
is scored as negative even for an airline, so treat it as a quick guide.
"""
from __future__ import annotations

import html
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime

import requests
import yfinance as yf

from .config import env_int

logger = logging.getLogger(__name__)

MAX_SYMBOLS = 8
MAX_ITEMS = 10
FETCH_COUNT = 100                     # Yahoo's maximum per request
SUMMARY_CHARS = 240


def window_days() -> int:
    return max(1, min(env_int("NEWS_WINDOW_DAYS", 183), 366))


def cache_seconds() -> int:
    return max(0, env_int("NEWS_CACHE_SECONDS", 1800))


DEFAULT_FEEDS = ("BBC News|https://feeds.bbci.co.uk/news/business/rss.xml,"
                 "Sky News|https://feeds.skynews.com/feeds/rss/business.xml")
FEED_MAX_BYTES = 2_000_000
USER_AGENT = "FinanceADK-sample/2.0 (news reader; +https://github.com/tpayne/agentic-ai-adk)"


def rss_feeds() -> List[tuple]:
    """[(name, url)] from NEWS_RSS_FEEDS ("Name|URL,Name|URL", or "none")."""
    import os
    raw = os.getenv("NEWS_RSS_FEEDS", DEFAULT_FEEDS).strip()
    if raw.lower() in ("", "none", "off"):
        return []
    out = []
    for part in raw.split(","):
        name, _, url = part.strip().rpartition("|")
        url = url.strip()
        if _safe_url(url):
            out.append((name.strip() or urlparse(url).netloc, url))
    return out


class NewsUnavailable(RuntimeError):
    """Yahoo's news feed could not be reached (network / throttling)."""


# ----------------------------------------------------------------------------- sentiment
# Phrases are matched before single words; each match is removed so it isn't counted twice.
_POS_PHRASES = [
    "beats estimates", "beat estimates", "tops estimates", "above estimates", "better than expected",
    "better-than-expected", "record high", "all-time high", "raises guidance", "raised guidance",
    "raises outlook", "raises forecast", "lifts guidance", "price target raised", "raises price target",
    "buy rating", "strong buy", "upgraded to", "share buyback", "stock buyback", "dividend increase",
    "raises dividend", "hikes dividend", "wins contract", "record revenue", "record profit",
    "profit rises", "profit jumps", "revenue rises", "sales rise", "approval from", "fda approval",
    "share buybacks", "buying opportunity", "top spot", "market cap hits", "biggest revenue",
]
_NEG_PHRASES = [
    "misses estimates", "missed estimates", "below estimates", "worse than expected",
    "worse-than-expected", "cuts guidance", "cut guidance", "lowers guidance", "lowers outlook",
    "cuts forecast", "profit warning", "price target cut", "cuts price target", "lowers price target",
    "sell rating", "downgraded to", "dividend cut", "cuts dividend", "suspends dividend",
    "profit falls", "profit drops", "revenue falls", "sales fall", "job cuts", "class action",
    "52-week low", "under investigation", "files for bankruptcy", "insiders sold", "insider selling",
    "data breach", "value trap", "cyber attack", "cyber-attack",
]
_POS_WORDS = {
    "beat", "beats", "surge", "surges", "surged", "soar", "soars", "soared", "jump", "jumps",
    "jumped", "rally", "rallies", "rallied", "gain", "gains", "gained", "rise", "rises", "rising",
    "climb", "climbs", "climbed", "rebound", "rebounds", "upgrade", "upgrades", "upgraded",
    "outperform", "outperforms", "bullish", "strong", "stronger", "growth", "boost", "boosts",
    "record", "profit", "profitable", "wins", "win", "approval", "approved", "expands", "expansion",
    "partnership", "breakthrough", "buyback", "buybacks", "upbeat", "optimistic", "tops",
    "accelerates", "higher", "overweight", "best", "milestone", "soaring", "outperformed",
}
_NEG_WORDS = {
    "miss", "misses", "missed", "plunge", "plunges", "plunged", "slump", "slumps", "slumped",
    "fall", "falls", "fell", "drop", "drops", "dropped", "tumble", "tumbles", "tumbled", "sink",
    "sinks", "sank", "slide", "slides", "slid", "decline", "declines", "declined", "downgrade",
    "downgrades", "downgraded", "underperform", "bearish", "weak", "weaker", "lawsuit", "sued",
    "probe", "investigation", "fine", "fined", "penalty", "recall", "recalls", "layoffs", "lay",
    "loss", "losses", "warning", "warns", "cut", "cuts", "delay", "delays", "delayed", "halt",
    "halts", "fraud", "bankruptcy", "default", "selloff", "sell-off", "crash", "crashes", "slowdown",
    "lower", "underweight", "worst", "concerns", "risk", "risks", "antitrust", "strike", "tariffs",
    "stumbles", "stumble", "breach", "hack", "hacked", "outage", "slashes", "plummets", "plummet",
}
_NEGATORS = {"not", "no", "never", "without", "fails", "failed", "despite"}


def _score_text(text: str) -> int:
    t = " " + re.sub(r"[^\w\s'&-]", " ", text.lower()) + " "
    score = 0
    for ph in _POS_PHRASES:
        while f" {ph} " in t:
            score += 2
            t = t.replace(f" {ph} ", " ", 1)
    for ph in _NEG_PHRASES:
        while f" {ph} " in t:
            score -= 2
            t = t.replace(f" {ph} ", " ", 1)
    words = t.split()
    for i, w in enumerate(words):
        s = 1 if w in _POS_WORDS else -1 if w in _NEG_WORDS else 0
        if s and any(x in _NEGATORS for x in words[max(0, i - 2):i]):
            s = -s
        score += s
    return score


def sentiment(title: str, summary: str = "") -> Dict[str, Any]:
    """{'label': 'positive'|'negative'|'neutral', 'score': int} — title counts double."""
    score = 2 * _score_text(title or "") + _score_text(summary or "")
    label = "positive" if score >= 2 else "negative" if score <= -2 else "neutral"
    return {"label": label, "score": score}


# ----------------------------------------------------------------------------- relevance
_SUFFIX = re.compile(r"[,.]?\s+(Inc|Incorporated|Corp|Corporation|Company|Co|plc|PLC|Ltd|Limited|"
                     r"Group|Holdings|N\.V|S\.A|AG|SE|Class [A-C])\.?$", re.I)


def short_name(name: str) -> str:
    """'Coca-Cola Company (The)' -> 'Coca-Cola'; 'Apple Inc.' -> 'Apple'."""
    n = re.sub(r"\s*\(.*?\)\s*", " ", name or "").strip()
    for _ in range(2):
        n = _SUFFIX.sub("", n).strip()
    return n


def _patterns(symbol: str, name: Optional[str]) -> List[re.Pattern]:
    pats = []
    root = re.sub(r"\.[A-Z]+$", "", symbol.lstrip("^")).replace("-", ".")
    if len(root) >= 2 and not symbol.startswith("^"):
        pats.append(re.compile(rf"(?<![\w$]){re.escape(root)}(?!\w)"))            # AAPL, BARC
    if name:
        n = short_name(name)
        if n:
            flags = 0 if len(n) <= 3 else re.I                                     # "BP" exact case
            pats.append(re.compile(rf"(?<!\w){re.escape(n)}(?!\w)", flags))
            first = n.split()[0]
            if len(first) >= 5 and first.lower() not in {"united", "american", "general", "national",
                                                          "international", "first", "global"}:
                pats.append(re.compile(rf"(?<!\w){re.escape(first)}(?!\w)", re.I))  # "Barratt Redrow" -> Barratt
    return pats


# "<Bank>'s $288 target says X…", "<Bank> sees 120% upside in Y", "<Bank> initiates coverage of Z":
# a broker's view of ANOTHER company. Matched right after the name, these don't count as news about it.
_ANALYST_VERBS = (r"(?:['’]s?\s+)?(?:analysts?\s+|strategists?\s+)?(?:\$[\d.,]+\s+(?:price\s+)?target|"
                  r"price\s+target|target|sees|says|initiates|initiated|starts|started|upgrades|downgrades|"
                  r"raises|cuts|lifts|lowers|keeps|kept|maintains|reiterates|rates|names|picks|likes|backs|lists|bets|"
                  r"prefers|favou?rs|recommends|tips|sets\s+\$|upgrade|downgrade|upgraded|downgraded|"
                  r"(?:\S+\s+){1,2}(?:upgraded|downgraded|initiated|reiterated)|"
                  r"is\s+bullish|is\s+bearish)\b")


def _broker_note(text: str, pats: List[re.Pattern]) -> bool:
    for p in pats:
        for m in p.finditer(text or ""):
            if re.match(_ANALYST_VERBS, text[m.end():].lstrip(), re.I) or \
               re.match(r"['’]s?\s", text[m.end():]) and re.match(_ANALYST_VERBS, text[m.end():], re.I):
                return True
    return False


def relevance(title: str, summary: str, pats: List[re.Pattern]) -> int:
    if _broker_note(title, pats):
        return 0
    if any(p.search(title or "") for p in pats):
        return 2
    if any(p.search(summary or "") for p in pats):
        return 1
    return 0


# ----------------------------------------------------------------------------- items
def concise(summary: str, limit: int = SUMMARY_CHARS) -> str:
    """First sentence(s) of Yahoo's summary, at most ``limit`` characters."""
    s = re.sub(r"\s+", " ", html.unescape(summary or "")).strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if end >= 40:
        return cut[:end + 1]
    return cut[:cut.rfind(" ")].rstrip(",;:") + "…"


def _safe_url(u: Any) -> Optional[str]:
    if not isinstance(u, str):
        return None
    p = urlparse(u)
    return u if p.scheme in ("http", "https") and p.netloc else None


def _parse_item(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    c = raw.get("content") if isinstance(raw.get("content"), dict) else raw
    title = html.unescape(c.get("title") or "").strip()
    url = _safe_url((c.get("clickThroughUrl") or {}).get("url")) or _safe_url((c.get("canonicalUrl") or {}).get("url"))
    when = c.get("pubDate") or c.get("displayTime")
    if not title or not url or not when:
        return None
    try:
        published = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    except ValueError:
        return None
    if published.tzinfo is None:                 # no offset given: Yahoo times are UTC
        published = published.replace(tzinfo=timezone.utc)
    return {"title": title, "url": url, "publisher": (c.get("provider") or {}).get("displayName") or "",
            "published": published.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "_dt": published, "summary": concise(c.get("summary") or c.get("description") or ""),
            "kind": "video" if c.get("contentType") == "VIDEO" else "article"}


def _fetch(symbol: str) -> List[Dict[str, Any]]:
    try:
        raw = yf.Ticker(symbol).get_news(count=FETCH_COUNT, tab="news") or []
    except Exception as e:                       # network, throttling, parsing
        raise NewsUnavailable(str(e)) from e
    return [x for x in (_parse_item(r) for r in raw if isinstance(r, dict)) if x]


def _parse_rss(xml: bytes, source: str) -> List[Dict[str, Any]]:
    """RSS 2.0 <item>s -> news items. ElementTree does not fetch external entities."""
    root = ET.fromstring(xml)
    out = []
    for it in root.iter("item"):
        title = html.unescape(it.findtext("title") or "").strip()
        url = _safe_url((it.findtext("link") or "").strip())
        when = it.findtext("pubDate")
        if not title or not url or not when:
            continue
        try:
            dt = parsedate_to_datetime(when.strip())
        except (TypeError, ValueError):
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
        out.append({"title": title, "url": url, "publisher": source,
                    "published": dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "_dt": dt, "summary": concise(desc), "kind": "article"})
    return out


def _fetch_feed(name: str, url: str) -> List[Dict[str, Any]]:
    with requests.get(url, timeout=10, headers={"User-Agent": USER_AGENT}, stream=True) as r:
        r.raise_for_status()
        body = r.raw.read(FEED_MAX_BYTES + 1, decode_content=True)
    if len(body) > FEED_MAX_BYTES:
        raise ValueError("feed too large")
    return _parse_rss(body, name)


_cache: Dict[str, tuple] = {}
_lock = threading.Lock()


def _cached(key: str, loader) -> List[Dict[str, Any]]:
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < cache_seconds():
            return hit[1]
    items = loader()
    with _lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[key] = (now, items)
    return items


def _cached_fetch(symbol: str) -> List[Dict[str, Any]]:
    return _cached(f"yahoo:{symbol}", lambda: _fetch(symbol))


FEED_RETRY_SECONDS = 300
_feed_failed: Dict[str, float] = {}


def _feed_items() -> tuple[List[Dict[str, Any]], List[str]]:
    """Items from every configured RSS feed (each cached); feeds that fail are skipped and named,
    and not retried for FEED_RETRY_SECONDS so a blocked feed doesn't slow every request."""
    items, failed = [], []
    for name, url in rss_feeds():
        with _lock:
            down_since = _feed_failed.get(url)
        if down_since is not None and time.monotonic() - down_since < FEED_RETRY_SECONDS:
            failed.append(name)
            continue
        try:
            items.extend(_cached(f"rss:{url}", lambda n=name, u=url: _fetch_feed(n, u)))
            with _lock:
                _feed_failed.pop(url, None)
        except Exception as e:
            logger.warning("News feed %s failed: %s", name, e)
            with _lock:
                _feed_failed[url] = time.monotonic()
            failed.append(name)
    return items, failed


def _name_for(symbol: str) -> Optional[str]:
    from .trends import TRACKER_NAMES
    if symbol in TRACKER_NAMES:
        return TRACKER_NAMES[symbol]
    try:
        from . import symbol_search
        hit = symbol_search.search(symbol, limit=1).get("exact")
        return hit.get("name") if hit else None
    except Exception:                             # lookup down: ticker-only matching
        return None


def news_for(symbol: str, limit: int = 5, name: Optional[str] = None,
             feeds: Optional[tuple] = None) -> Dict[str, Any]:
    """Recent relevant headlines for one symbol, best first (title mentions, then newest)."""
    name = name or _name_for(symbol)
    try:
        yahoo, yahoo_ok = _cached_fetch(symbol), True
    except NewsUnavailable:
        yahoo, yahoo_ok = [], False
    feed, feeds_failed = feeds if feeds is not None else _feed_items()
    if not yahoo_ok and not feed:
        raise NewsUnavailable("No news source could be reached.")
    items = yahoo + feed
    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days())
    pats = _patterns(symbol, name)
    feed_ids = _IdSet(feed)
    seen, kept = set(), []
    for it in items:
        if it["_dt"] < cutoff:
            continue
        key = re.sub(r"\W+", " ", it["title"].lower()).strip()
        if key in seen:
            continue
        seen.add(key)
        from_feed = it in feed_ids
        rel = relevance(it["title"], it["summary"], pats) if pats else (0 if from_feed else 1)
        if symbol.startswith("^") and not from_feed:
            rel = max(rel, 1)                   # an index's own Yahoo feed is about its market
        if rel:
            kept.append((rel, it))
    kept.sort(key=lambda x: (x[0], x[1]["_dt"]), reverse=True)
    out = []
    for rel, it in kept[:limit]:
        item = {k: v for k, v in it.items() if not k.startswith("_")}
        item["sentiment"] = sentiment(it["title"], it["summary"])
        item["relevance"] = "headline" if rel == 2 else "mentioned"
        out.append(item)
    out.sort(key=lambda x: x["published"], reverse=True)
    counts = {k: sum(1 for x in out if x["sentiment"]["label"] == k) for k in ("positive", "negative", "neutral")}
    oldest = min((it["_dt"] for it in yahoo), default=None)
    sources = (["Yahoo Finance"] if yahoo_ok else []) + [n for n, _ in rss_feeds() if n not in feeds_failed]
    return {"symbol": symbol, "name": short_name(name) if name else None, "items": out, "counts": counts,
            "articles_scanned": len(items), "sources": sources,
            "sources_unavailable": ([] if yahoo_ok else ["Yahoo Finance"]) + feeds_failed,
            "yahoo_since": oldest.strftime("%Y-%m-%d") if oldest else None}


class _IdSet:
    """Membership by object identity (items are dicts, so `in` on a list would compare values)."""
    def __init__(self, items):
        self._ids = {id(x) for x in items}

    def __contains__(self, item):
        return id(item) in self._ids


def validate_symbols(symbols: List[str]) -> List[str]:
    from .trends import _SYMBOL_RE
    out = []
    for s in symbols:
        s = str(s).strip().upper()
        if not s:
            continue
        if not _SYMBOL_RE.match(s):
            raise ValueError(f"'{s}' is not a valid ticker symbol.")
        if s not in out:
            out.append(s)
    if not out:
        raise ValueError("Give at least one symbol.")
    if len(out) > MAX_SYMBOLS:
        raise ValueError(f"At most {MAX_SYMBOLS} symbols per request.")
    return out


def get_news(symbols: List[str], limit: int = 5) -> Dict[str, Any]:
    """News for several symbols. Raises ValueError (bad input) or NewsUnavailable (every fetch failed)."""
    syms = validate_symbols(symbols)
    limit = max(1, min(int(limit or 5), MAX_ITEMS))
    results, failed = {}, []
    feeds = _feed_items()                           # fetched once per request, shared by every symbol
    with ThreadPoolExecutor(max_workers=min(4, len(syms))) as pool:
        futures = {s: pool.submit(news_for, s, limit, None, feeds) for s in syms}
        for s in syms:
            try:
                results[s] = futures[s].result()
            except NewsUnavailable as e:
                logger.warning("News fetch failed for %s: %s", s, e)
                failed.append(s)
    if not results:
        raise NewsUnavailable("Yahoo Finance news is unavailable right now.")
    return {"results": results, "unavailable": failed, "window_days": window_days(),
            "notes": ["Sentiment is rule-based from the headline and summary wording — a quick guide, "
                      "not a forecast or financial advice.",
                      "Yahoo returns its latest ~100 articles per symbol and the BBC / Sky feeds their "
                      "latest few dozen business stories, so busy stocks may only have days or weeks of "
                      f"news, even though the window is up to {window_days()} days."]}
