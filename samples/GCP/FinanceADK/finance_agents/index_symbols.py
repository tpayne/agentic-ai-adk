# index_symbols.py
"""
Index constituent lookup (S&P 500, NASDAQ-100, FTSE 100, Dow Jones 30).

Why this module exists — the previous Wikipedia scraper failed most of the time:

* ``pd.read_html(r.text)``: pandas >= 2.1 deprecated, and pandas 3.x removed,
  support for passing literal HTML; the string is now treated as a *file path*
  and raises ``OSError: File name too long``. Every scrape failed.
* The Nasdaq-100 and DJIA articles no longer contain the constituents table;
  the lists moved to dedicated "List of … companies" pages.
* Column headers carry footnote markers (``ISIN[35]``) and multi-level headers,
  so exact column-name matching was brittle.
* Tickers were not converted to Yahoo Finance format (``BRK.B`` -> ``BRK-B``,
  FTSE ``BT.A`` -> ``BT-A.L``), so yfinance lookups for those symbols failed.
* A fake browser User-Agent was used; Wikimedia's policy asks for a
  descriptive UA and increasingly rate-limits/blocks spoofed browser UAs.
* The wrong table could be picked (e.g. "recent changes" instead of the list).

This implementation:
* parses via ``io.StringIO`` with a descriptive User-Agent;
* tries an ordered list of source pages per index;
* matches columns by normalised name (footnotes stripped, case-insensitive);
* picks the largest plausible table and validates the row count;
* normalises tickers to Yahoo format and validates them with a regex;
* caches successful results in-process (default 12h);
* falls back to a dated static snapshot so the agent always gets an answer,
  and reports which source was used.
"""
from __future__ import annotations

import io
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import pandas as pd
import requests

from .config import get_logger

logger = get_logger("index_symbols")

# Descriptive UA per https://meta.wikimedia.org/wiki/User-Agent_policy
USER_AGENT = os.getenv(
    "WIKIPEDIA_USER_AGENT",
    "FinanceADKSample/2.0 (educational ADK demo; python-requests)",
)
HTTP_TIMEOUT = float(os.getenv("WIKIPEDIA_TIMEOUT", "15"))
CACHE_TTL_SECONDS = int(os.getenv("INDEX_CACHE_TTL_SECONDS", str(12 * 3600)))
# After a failed scrape the snapshot is served for this long before retrying,
# so an outage/block doesn't make every request wait out the retries again.
FAILURE_CACHE_TTL_SECONDS = int(os.getenv("INDEX_FAILURE_CACHE_TTL_SECONDS", "900"))

_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-]{0,9}(\.L)?$")
_FOOTNOTE_RE = re.compile(r"\[[^\]]*\]")


@dataclass(frozen=True)
class IndexSpec:
    key: str
    display_name: str
    urls: Tuple[str, ...]
    columns: Tuple[str, ...]
    min_rows: int
    max_rows: int
    normalise: Callable[[str], str]
    benchmark: str  # Yahoo symbol for the index itself (used for beta etc.)
    aliases: Tuple[str, ...] = field(default_factory=tuple)


def _clean(raw: str) -> str:
    s = _FOOTNOTE_RE.sub("", str(raw)).strip().upper()
    s = s.replace(" ", "").replace(" ", "")
    return s


def _us_ticker(raw: str) -> str:
    # Yahoo uses '-' for share classes: BRK.B -> BRK-B, BF.B -> BF-B
    return _clean(raw).rstrip(".").replace(".", "-").replace("/", "-")


def _lse_ticker(raw: str) -> str:
    # LSE EPICs: 'BP.' -> 'BP.L', 'BT.A' -> 'BT-A.L', 'RR.' -> 'RR.L'
    s = _clean(raw)
    if s.endswith(".L"):
        s = s[:-2]
    s = s.rstrip(".").replace(".", "-")
    return f"{s}.L" if s else ""


def _column_key(col) -> str:
    if isinstance(col, tuple):  # multi-level header: use the most specific part
        col = col[-1]
    return _FOOTNOTE_RE.sub("", str(col)).strip().lower()


INDEXES: Dict[str, IndexSpec] = {
    "SP500": IndexSpec(
        key="SP500",
        display_name="S&P 500",
        urls=("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",),
        columns=("symbol", "ticker", "ticker symbol"),
        min_rows=480,
        max_rows=520,
        normalise=_us_ticker,
        benchmark="^GSPC",
        aliases=("S&P500", "SANDP500", "SPX", "GSPC", "S&P"),
    ),
    "NASDAQ100": IndexSpec(
        key="NASDAQ100",
        display_name="NASDAQ-100",
        urls=(
            "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies",
            "https://en.wikipedia.org/wiki/Nasdaq-100",
        ),
        columns=("ticker", "symbol"),
        min_rows=95,
        max_rows=110,
        normalise=_us_ticker,
        benchmark="^NDX",
        aliases=("NDX", "NASDAQ", "NAS100"),
    ),
    "FTSE100": IndexSpec(
        key="FTSE100",
        display_name="FTSE 100",
        urls=(
            "https://en.wikipedia.org/wiki/FTSE_100_Index",
            "https://en.wikipedia.org/wiki/List_of_FTSE_100_companies",
        ),
        columns=("ticker", "epic", "tidm", "code"),
        min_rows=95,
        max_rows=105,
        normalise=_lse_ticker,
        benchmark="^FTSE",
        aliases=("FTSE", "UKX", "FOOTSIE", "LSE"),
    ),
    "DOWJONES": IndexSpec(
        key="DOWJONES",
        display_name="Dow Jones Industrial Average",
        urls=(
            "https://en.wikipedia.org/wiki/List_of_Dow_Jones_Industrial_Average_companies",
            "https://en.wikipedia.org/wiki/Dow_Jones_Industrial_Average",
        ),
        columns=("symbol", "ticker"),
        min_rows=30,
        max_rows=30,
        normalise=_us_ticker,
        benchmark="^DJI",
        aliases=("DOW", "DJIA", "DOW30", "DOWJONESINDUSTRIALAVERAGE", "DJI"),
    ),
}


def resolve_index_key(index_name: str) -> Optional[str]:
    """Map free-text index names ('S&P 500', 'ftse-100', 'Dow') to a key."""
    if not index_name:
        return None
    k = re.sub(r"[\s\-_^]", "", index_name.upper())
    if k in INDEXES:
        return k
    for spec in INDEXES.values():
        if k in spec.aliases or k == spec.benchmark.lstrip("^"):
            return spec.key
    return None


# -----------------------------------------------------------------------------
# Scraping
# -----------------------------------------------------------------------------
_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html"})


class _PermanentHTTPError(Exception):
    """A 4xx (other than 429) — retrying won't help."""


def _fetch_html(url: str) -> str:
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            r = _session.get(url, timeout=HTTP_TIMEOUT)
            if 400 <= r.status_code < 500 and r.status_code != 429:
                raise _PermanentHTTPError(f"HTTP {r.status_code}")
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}", response=r)
            return r.text
        except _PermanentHTTPError as e:
            raise RuntimeError(f"GET {url} failed: {e}") from e
        except Exception as e:  # network blips / throttling / 5xx
            last_exc = e
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed: {last_exc}")


def extract_symbols_from_html(html: str, spec: IndexSpec) -> List[str]:
    """
    Parse every table on the page and return the normalised symbols from the
    largest table that has a ticker-like column and a plausible row count.
    Exposed for unit tests (works on saved HTML fixtures).
    """
    tables = pd.read_html(io.StringIO(html))  # StringIO: required by pandas>=3
    best: List[str] = []
    for tbl in tables:
        keys = {_column_key(c): c for c in tbl.columns}
        col = next((keys[c] for c in spec.columns if c in keys), None)
        if col is None:
            continue
        syms: List[str] = []
        for raw in tbl[col].dropna().astype(str):
            s = spec.normalise(raw)
            if s and _TICKER_RE.match(s) and s not in syms:
                syms.append(s)
        if len(syms) > len(best):
            best = syms
    return best


def _scrape(spec: IndexSpec) -> Tuple[List[str], str]:
    errors: List[str] = []
    for url in spec.urls:
        try:
            syms = extract_symbols_from_html(_fetch_html(url), spec)
        except Exception as e:
            errors.append(f"{url}: {e}")
            continue
        if spec.min_rows <= len(syms) <= spec.max_rows:
            return syms, url
        errors.append(f"{url}: {len(syms)} symbols (expected {spec.min_rows}-{spec.max_rows})")
    raise RuntimeError("; ".join(errors) or "no source URLs")


_cache: Dict[str, Tuple[float, List[str], str]] = {}
_lock = threading.Lock()


def get_index_constituents(index_name: str, use_cache: bool = True) -> Dict[str, object]:
    """
    Return ``{'index_name','display_name','benchmark_symbol','symbols','count','source', ...}``.
    Never raises; on failure falls back to the static snapshot and says so.
    """
    key = resolve_index_key(index_name)
    if key is None:
        return {
            "index_name": index_name,
            "symbols": [],
            "error": (
                f"Index '{index_name}' not recognised. Supported: "
                + ", ".join(f"{s.key} ({s.display_name})" for s in INDEXES.values())
            ),
        }
    spec = INDEXES[key]
    now = time.time()
    with _lock:
        hit = _cache.get(key)
    ttl = FAILURE_CACHE_TTL_SECONDS if hit and hit[2].startswith("static_snapshot") else CACHE_TTL_SECONDS
    if use_cache and hit and now - hit[0] < ttl:
        syms, source = hit[1], hit[2]
    else:
        try:
            syms, url = _scrape(spec)
            source = f"wikipedia:{url}"
            with _lock:
                _cache[key] = (now, syms, source)
        except Exception as e:
            logger.warning("Live constituents for %s unavailable (%s); using snapshot.", key, e)
            syms = list(FALLBACK_SYMBOLS[key])
            source = f"static_snapshot:{FALLBACK_SNAPSHOT_DATE}"
            with _lock:
                _cache[key] = (now, syms, source)
    return {
        "index_name": key,
        "display_name": spec.display_name,
        "benchmark_symbol": spec.benchmark,
        "symbols": list(syms),
        "count": len(syms),
        "source": source,
        **(
            {"note": "Live scrape failed; static snapshot may differ from current membership."}
            if source.startswith("static_snapshot")
            else {}
        ),
    }


# -----------------------------------------------------------------------------
# Static fallback snapshots (Yahoo Finance format).
# Regenerate with:  python -m finance_agents.index_symbols --refresh
# -----------------------------------------------------------------------------
FALLBACK_SNAPSHOT_DATE = "2026-12-10"

FALLBACK_SYMBOLS: Dict[str, List[str]] = {
    "SP500": [  # 503 symbols
    'A', 'AAPL', 'ABBV', 'ABNB', 'ABT', 'ACGL', 'ACN', 'ADBE', 'ADI', 'ADM', 'ADP',
    'ADSK', 'AEE', 'AEP', 'AFL', 'AIG', 'AIZ', 'AJG', 'AKAM', 'ALB', 'ALGN', 'ALL',
    'ALLE', 'AMAT', 'AMCR', 'AMD', 'AME', 'AMGN', 'AMP', 'AMT', 'AMZN', 'ANET', 'AON',
    'AOS', 'APA', 'APD', 'APH', 'APO', 'APP', 'APTV', 'ARE', 'ARES', 'ATO', 'AVGO',
    'AVY', 'AWK', 'AXON', 'AXP', 'AZO', 'BA', 'BAC', 'BALL', 'BAX', 'BBY', 'BDX', 'BE',
    'BEN', 'BF-B', 'BG', 'BIIB', 'BKNG', 'BKR', 'BLK', 'BMY', 'BNY', 'BR', 'BRK-B',
    'BRO', 'BSX', 'BX', 'BXP', 'C', 'CAH', 'CARR', 'CASY', 'CAT', 'CB', 'CBOE', 'CBRE',
    'CCI', 'CCL', 'CDNS', 'CDW', 'CEG', 'CF', 'CFG', 'CHD', 'CHRW', 'CHTR', 'CI',
    'CIEN', 'CINF', 'CL', 'CLX', 'CMCSA', 'CME', 'CMG', 'CMI', 'CMS', 'CNC', 'CNP',
    'COF', 'COHR', 'COIN', 'COO', 'COP', 'COR', 'COST', 'CPAY', 'CPRT', 'CPT', 'CRH',
    'CRL', 'CRM', 'CRWD', 'CSCO', 'CSGP', 'CSX', 'CTAS', 'CTSH', 'CVNA', 'CVS', 'CVX',
    'D', 'DAL', 'DASH', 'DD', 'DDOG', 'DE', 'DECK', 'DELL', 'DG', 'DGX', 'DHI', 'DHR',
    'DIS', 'DLR', 'DLTR', 'DOC', 'DOV', 'DOW', 'DPZ', 'DRI', 'DTE', 'DUK', 'DVA', 'DVN',
    'DXCM', 'EBAY', 'ECHO', 'ECL', 'ED', 'EFX', 'EG', 'EIX', 'EL', 'ELV', 'EME', 'EMR',
    'EOG', 'EQIX', 'EQT', 'ERIE', 'ES', 'ESS', 'ETN', 'ETR', 'EVRG', 'EW', 'EXC', 'EXE',
    'EXPD', 'EXPE', 'EXR', 'F', 'FANG', 'FAST', 'FCX', 'FDS', 'FDX', 'FDXF', 'FE',
    'FERG', 'FFIV', 'FICO', 'FIS', 'FISV', 'FITB', 'FIX', 'FLEX', 'FOX', 'FOXA', 'FRT',
    'FSLR', 'FTNT', 'FTV', 'GD', 'GDDY', 'GE', 'GEHC', 'GEN', 'GEV', 'GILD', 'GIS',
    'GL', 'GLW', 'GM', 'GNRC', 'GOOG', 'GOOGL', 'GPC', 'GPN', 'GRMN', 'GS', 'GWW',
    'HAL', 'HAS', 'HBAN', 'HCA', 'HD', 'HIG', 'HII', 'HLT', 'HON', 'HONA', 'HOOD',
    'HPE', 'HPQ', 'HRL', 'HSIC', 'HST', 'HSY', 'HUBB', 'HUM', 'HWM', 'IBKR', 'IBM',
    'ICE', 'IDXX', 'IEX', 'IFF', 'ILMN', 'INCY', 'INTC', 'INTU', 'INVH', 'IP', 'IQV',
    'IR', 'IRM', 'ISRG', 'IT', 'ITW', 'IVZ', 'J', 'JBHT', 'JBL', 'JCI', 'JKHY', 'JNJ',
    'JPM', 'KDP', 'KEY', 'KEYS', 'KHC', 'KIM', 'KKR', 'KLAC', 'KMB', 'KMI', 'KO', 'KR',
    'L', 'LDOS', 'LEN', 'LH', 'LHX', 'LII', 'LIN', 'LITE', 'LLY', 'LMT', 'LNT', 'LOW',
    'LRCX', 'LULU', 'LUV', 'LVS', 'LYB', 'LYV', 'MA', 'MAA', 'MAR', 'MAS', 'MCD',
    'MCHP', 'MCK', 'MCO', 'MDLZ', 'MDT', 'MET', 'META', 'MGM', 'MKC', 'MLM', 'MMM',
    'MNST', 'MO', 'MOS', 'MPC', 'MPWR', 'MRK', 'MRNA', 'MRSH', 'MRVL', 'MS', 'MSCI',
    'MSFT', 'MSI', 'MTB', 'MTD', 'MU', 'NCLH', 'NDAQ', 'NDSN', 'NEE', 'NEM', 'NFLX',
    'NI', 'NKE', 'NOC', 'NOW', 'NRG', 'NSC', 'NTAP', 'NTRS', 'NUE', 'NVDA', 'NVR',
    'NWS', 'NWSA', 'NXPI', 'O', 'ODFL', 'OKE', 'OKTA', 'OMC', 'ON', 'ORCL', 'ORLY',
    'OTIS', 'OXY', 'P', 'PANW', 'PAYX', 'PCAR', 'PCG', 'PEG', 'PEP', 'PFE', 'PFG', 'PG',
    'PGR', 'PH', 'PHM', 'PKG', 'PLD', 'PLTR', 'PM', 'PNC', 'PNR', 'PNW', 'PODD', 'PPG',
    'PPL', 'PRU', 'PSA', 'PSX', 'PTC', 'PWR', 'PYPL', 'Q', 'QCOM', 'RCL', 'RDDT', 'REG',
    'REGN', 'RF', 'RJF', 'RKT', 'RL', 'RMD', 'ROK', 'ROL', 'ROP', 'ROST', 'RSG', 'RTX',
    'RVTY', 'SBAC', 'SBUX', 'SCHW', 'SHW', 'SJM', 'SKYD', 'SLB', 'SMCI', 'SN', 'SNA',
    'SNDK', 'SNPS', 'SO', 'SOLV', 'SPG', 'SPGI', 'SRE', 'STE', 'STLD', 'STT', 'STX',
    'STZ', 'SW', 'SWK', 'SWKS', 'SYF', 'SYK', 'SYY', 'T', 'TDG', 'TDY', 'TEL', 'TER',
    'TFC', 'TGT', 'TJX', 'TKO', 'TMO', 'TMUS', 'TPL', 'TPR', 'TRGP', 'TRMB', 'TROW',
    'TRV', 'TSCO', 'TSLA', 'TSN', 'TT', 'TTWO', 'TWLO', 'TXN', 'TXT', 'TYL', 'UAL',
    'UBER', 'UDR', 'UHS', 'ULTA', 'UNH', 'UNP', 'UPS', 'URI', 'USB', 'V', 'VEEV',
    'VICI', 'VLO', 'VLTO', 'VMC', 'VMRK', 'VRSK', 'VRSN', 'VRT', 'VRTX', 'VST', 'VTR',
    'VTRS', 'VYLR', 'VZ', 'WAB', 'WAT', 'WDAY', 'WDC', 'WEC', 'WELL', 'WFC', 'WM',
    'WMB', 'WMT', 'WRB', 'WSM', 'WST', 'WTW', 'WY', 'WYNN', 'XEL', 'XOM', 'XYL', 'XYZ',
    'YUM', 'ZBH', 'ZBRA', 'ZTS',
    ],
    "NASDAQ100": [  # 101 symbols
    'AAPL', 'ABNB', 'ADBE', 'ADI', 'ADP', 'ADSK', 'AEP', 'ALAB', 'ALNY', 'AMAT', 'AMD',
    'AMGN', 'AMZN', 'APP', 'ARM', 'ASML', 'AVGO', 'AXON', 'BKNG', 'BKR', 'CCEP', 'CDNS',
    'CEG', 'CMCSA', 'COST', 'CPRT', 'CRWD', 'CRWV', 'CSCO', 'CSX', 'CTAS', 'DASH',
    'DDOG', 'DXCM', 'EXC', 'FANG', 'FAST', 'FER', 'FTNT', 'GEHC', 'GILD', 'GOOG',
    'GOOGL', 'HON', 'HONA', 'IDXX', 'INTC', 'INTU', 'ISRG', 'KDP', 'KLAC', 'LIN',
    'LITE', 'LRCX', 'MAR', 'MCHP', 'MDLZ', 'MELI', 'META', 'MNST', 'MPWR', 'MRNA',
    'MRVL', 'MSFT', 'MSTR', 'MU', 'NBIS', 'NFLX', 'NVDA', 'NXPI', 'ODFL', 'ORLY',
    'PANW', 'PAYX', 'PCAR', 'PDD', 'PEP', 'PLTR', 'PYPL', 'QCOM', 'REGN', 'RKLB', 'ROP',
    'ROST', 'SBUX', 'SHOP', 'SNDK', 'SNPS', 'SPCX', 'STX', 'TER', 'TMUS', 'TRI', 'TSLA',
    'TTWO', 'TXN', 'VRTX', 'WDAY', 'WDC', 'WMT', 'XEL',
    ],
    "FTSE100": [  # 100 symbols
    'AAF.L', 'AAL.L', 'ABDN.L', 'ABF.L', 'ADM.L', 'ALW.L', 'ANTO.L', 'AUTO.L', 'AV.L',
    'AZN.L', 'BA.L', 'BAB.L', 'BARC.L', 'BATS.L', 'BBOX.L', 'BBY.L', 'BGEO.L', 'BLND.L',
    'BNZL.L', 'BP.L', 'BRBY.L', 'BT-A.L', 'BTRW.L', 'CCC.L', 'CCEP.L', 'CCH.L', 'CNA.L',
    'CPG.L', 'CRDA.L', 'CTEC.L', 'DCC.L', 'DGE.L', 'DPLM.L', 'EDV.L', 'EXPN.L', 'EZJ.L',
    'FCIT.L', 'FRES.L', 'GAW.L', 'GLEN.L', 'GSK.L', 'HLMA.L', 'HLN.L', 'HSBA.L',
    'HSX.L', 'HWDN.L', 'IAG.L', 'ICG.L', 'IGG.L', 'IHG.L', 'III.L', 'IMB.L', 'IMI.L',
    'INF.L', 'INVP.L', 'ITH.L', 'ITRK.L', 'JD.L', 'KGF.L', 'LAND.L', 'LGEN.L', 'LLOY.L',
    'LMP.L', 'LSEG.L', 'MKS.L', 'MNG.L', 'MRO.L', 'MTLN.L', 'NG.L', 'NWG.L', 'NXT.L',
    'PCT.L', 'PRU.L', 'PSH.L', 'PSON.L', 'REL.L', 'RIO.L', 'RKT.L', 'RR.L', 'RTO.L',
    'SBRY.L', 'SDLF.L', 'SGE.L', 'SGRO.L', 'SHEL.L', 'SMIN.L', 'SMT.L', 'SN.L', 'SPX.L',
    'SSE.L', 'STAN.L', 'STJ.L', 'SVT.L', 'TSCO.L', 'ULVR.L', 'UU.L', 'VOD.L', 'WEIR.L',
    'WPP.L', 'WTB.L',
    ],
    "DOWJONES": [  # 30 symbols
    'AAPL', 'AMGN', 'AMZN', 'AXP', 'BA', 'CAT', 'CRM', 'CSCO', 'CVX', 'DIS', 'GOOGL',
    'GS', 'HD', 'HON', 'IBM', 'JNJ', 'JPM', 'KO', 'MCD', 'MMM', 'MRK', 'MSFT', 'NKE',
    'NVDA', 'PG', 'SHW', 'TRV', 'UNH', 'V', 'WMT',
    ],
}


def _refresh_snapshot_source() -> str:  # pragma: no cover - maintenance helper
    import textwrap

    lines = []
    for key, spec in INDEXES.items():
        syms = sorted(_scrape(spec)[0])
        body = textwrap.fill(", ".join(repr(s) for s in syms), width=88,
                             initial_indent="    ", subsequent_indent="    ")
        lines.append(f'    "{key}": [  # {len(syms)} symbols\n{body},\n    ],')
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    import json
    import sys

    if "--refresh" in sys.argv:
        print(f'FALLBACK_SNAPSHOT_DATE = "{time.strftime("%Y-%m-%d")}"\n')
        print("FALLBACK_SYMBOLS: Dict[str, List[str]] = {\n" + _refresh_snapshot_source() + "\n}")
    else:
        for k in INDEXES:
            r = get_index_constituents(k)
            print(json.dumps({x: r[x] for x in r if x != "symbols"}), r["symbols"][:8])
