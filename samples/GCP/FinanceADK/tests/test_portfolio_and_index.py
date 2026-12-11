"""Unit tests for build_index_portfolio (end-to-end with fake data) and the index scraper internals."""
import importlib
import json

import pytest
import requests

from fakes import FakeMarket, FakeTicker, SymbolSpec

md = importlib.import_module("finance_agents.market_data")
pa = importlib.import_module("finance_agents.portfolio_agent")
ix = importlib.import_module("finance_agents.index_symbols")


# ---------------------------------------------------------------- build_index_portfolio
HIGH = [f"H{i}" for i in range(6)]
LOW = [f"L{i}" for i in range(6)]
LOSERS = ["NEG1", "NEG2"]


@pytest.fixture()
def universe(monkeypatch):
    specs = {"^DJI": SymbolSpec(), "^IRX": SymbolSpec(constant=4.0)}
    specs.update({s: SymbolSpec(beta=1.6 + i * 0.05, drift=0.004, noise=0.004) for i, s in enumerate(HIGH)})
    specs.update({s: SymbolSpec(beta=0.4 + i * 0.05, drift=0.0012, noise=0.004) for i, s in enumerate(LOW)})
    specs.update({s: SymbolSpec(beta=1.4, drift=-0.003, noise=0.004) for s in LOSERS})
    m = FakeMarket(specs, market_symbol="^DJI")
    monkeypatch.setattr(md.yf, "download", m)
    monkeypatch.setattr(md.time, "sleep", lambda s: None)
    monkeypatch.setattr(md.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(pa, "get_index_constituents", lambda key: {
        "index_name": "DOWJONES", "benchmark_symbol": "^DJI", "symbols": HIGH + LOW + LOSERS,
        "source": "test"})
    fetched = []

    def fundamentals(sym):
        fetched.append(sym)
        return {"pe_ratio": 15.0, "piotroski_f_score": 8}
    monkeypatch.setattr(pa, "_fundamentals", fundamentals)
    monkeypatch.setenv("PORTFOLIO_BUCKET_SIZE", "4")
    monkeypatch.setenv("PORTFOLIO_MIN_OBSERVATIONS", "100")
    monkeypatch.delenv("RISK_FREE_RATE_OVERRIDE", raising=False)
    m.fetched = fetched
    return m


def test_build_portfolio_end_to_end(universe):
    r = pa.build_index_portfolio("Dow Jones", "2y")
    assert "error" not in r, r
    rc = r["portfolio"]["risk_categories"]
    hi = {x["symbol"] for x in rc["high_performer_high_risk"]}
    lo = {x["symbol"] for x in rc["stable_performer_low_mid_risk"]}
    assert len(hi) == 4 and hi <= set(HIGH)
    assert len(lo) == 4 and lo <= set(LOW)
    assert not (hi | lo) & set(LOSERS)                   # negative risk-adjusted returns excluded
    assert r["review"]["review_status"] == "Accepted", r["review"]
    assert r["coverage"] == {"constituents": 14, "analysed": 14, "with_sufficient_history": 14,
                             "fundamentals_checked": len(universe.fetched)}
    assert set(universe.fetched) <= set(LOW)             # fundamentals only for the low-beta short-list
    assert r["risk_free_source"] == "^IRX" and r["risk_free_rate_decimal"] == pytest.approx(0.04)
    # Compact output: no raw return series go back to the model.
    blob = json.dumps(r)
    assert "daily" not in blob and len(blob) < 10_000


def test_one_batched_download_for_the_whole_universe(universe):
    pa.build_index_portfolio("DOWJONES", "1y", include_fundamentals=False)
    batched = [c for c in universe.calls if isinstance(c["tickers"], list) and len(c["tickers"]) > 2]
    assert len(batched) == 1 and "^DJI" in batched[0]["tickers"]
    assert universe.fetched == []


def test_user_risk_free_rate_in_percent(universe):
    r = pa.build_index_portfolio("DOWJONES", "1y", include_fundamentals=False, risk_free_rate_percent=5)
    assert r["risk_free_rate_decimal"] == pytest.approx(0.05) and r["risk_free_source"] == "user"


def test_build_portfolio_errors(universe, monkeypatch):
    assert "Unsupported index" in pa.build_index_portfolio("Nikkei", "1y")["error"]
    assert "Invalid period" in pa.build_index_portfolio("DOWJONES", "a while")["error"]
    universe.missing.add("^DJI")
    assert "benchmark" in pa.build_index_portfolio("DOWJONES", "1y")["error"]


def test_short_history_symbols_are_skipped(universe, monkeypatch):
    monkeypatch.setenv("PORTFOLIO_MIN_OBSERVATIONS", "10000")
    assert "sufficient price history" in pa.build_index_portfolio("DOWJONES", "1y")["error"]


def test_portfolio_agent_tools():
    agent = pa.make_portfolio_agent("P_test")
    names = {t.__name__ for t in agent.tools}
    assert names == {"build_index_portfolio", "review_portfolio_recommendation"}


# ---------------------------------------------------------------- index scraper internals
class _Resp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _table(col, syms):
    rows = "".join(f"<tr><td>{s}</td></tr>" for s in syms)
    return f"<table><tr><th>{col}</th></tr>{rows}</table>"


def test_fetch_retries_on_429(monkeypatch):
    seq = [_Resp(429), _Resp(503), _Resp(200, "ok")]
    monkeypatch.setattr(ix._session, "get", lambda url, timeout: seq.pop(0))
    monkeypatch.setattr(ix.time, "sleep", lambda s: None)
    assert ix._fetch_html("u") == "ok"


def test_fetch_gives_up(monkeypatch):
    monkeypatch.setattr(ix._session, "get", lambda url, timeout: _Resp(500))
    monkeypatch.setattr(ix.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="failed"):
        ix._fetch_html("u")


def test_second_source_used_when_first_has_too_few_rows(monkeypatch):
    pages = {
        ix.INDEXES["NASDAQ100"].urls[0]: _table("Ticker", ["AAPL", "MSFT"]),          # too small
        ix.INDEXES["NASDAQ100"].urls[1]: _table("Ticker", [f"T{i}" for i in range(100)]),
    }
    monkeypatch.setattr(ix, "_fetch_html", lambda url: pages[url])
    r = ix.get_index_constituents("NASDAQ100", use_cache=False)
    assert r["count"] == 100 and r["source"] == f"wikipedia:{ix.INDEXES['NASDAQ100'].urls[1]}"


def test_successful_scrape_is_cached(monkeypatch):
    calls = []

    def fetch(url):
        calls.append(url)
        return _table("Symbol", [f"D{i}" for i in range(30)])
    monkeypatch.setattr(ix, "_fetch_html", fetch)
    monkeypatch.setattr(ix, "_cache", {})
    a = ix.get_index_constituents("DJIA")
    b = ix.get_index_constituents("dow")
    assert a["symbols"] == b["symbols"] and len(calls) == 1


def test_multilevel_headers_and_invalid_tickers():
    html = """<table><thead><tr><th colspan=2>Constituents</th></tr>
              <tr><th>Company</th><th>Ticker[3]</th></tr></thead>
              <tr><td>A</td><td>AAA</td></tr><tr><td>B</td><td>not a ticker!</td></tr>
              <tr><td>C</td><td>CCC</td></tr></table>"""
    assert ix.extract_symbols_from_html(html, ix.INDEXES["DOWJONES"]) == ["AAA", "CCC"]


def test_correlation_aligns_by_date_not_position():
    import numpy as np
    import pandas as pd
    idx = pd.bdate_range("2024-01-01", periods=200)
    a = pd.Series(np.random.default_rng(1).normal(0, 0.01, 200), index=idx)
    b = a.drop(idx[100])  # same returns, but one suspended day mid-series
    C = pa._correlation_matrix({"A": a, "B": b}, ["A", "B"], min_len=10)
    assert C.loc["A", "B"] == pytest.approx(1.0)
    # Positional alignment (the old behaviour) shifts half of B by a day.
    legacy = pa._correlation_matrix({"A": a.tolist(), "B": b.tolist()}, ["A", "B"], min_len=10)
    assert legacy.loc["A", "B"] < 0.8


def test_fetch_does_not_retry_permanent_4xx(monkeypatch):
    calls = []
    monkeypatch.setattr(ix._session, "get", lambda url, timeout: calls.append(url) or _Resp(404))
    monkeypatch.setattr(ix.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="404"):
        ix._fetch_html("u")
    assert len(calls) == 1


def test_failed_scrape_serves_snapshot_from_cache(monkeypatch):
    calls = []

    def fail(url):
        calls.append(url)
        raise RuntimeError("blocked")
    monkeypatch.setattr(ix, "_fetch_html", fail)
    monkeypatch.setattr(ix, "_cache", {})
    a = ix.get_index_constituents("DOWJONES")
    n = len(calls)
    b = ix.get_index_constituents("DOWJONES")
    assert a["source"].startswith("static_snapshot") and b["symbols"] == a["symbols"]
    assert len(calls) == n  # second call served from the failure cache, no new fetches
    monkeypatch.setattr(ix, "FAILURE_CACHE_TTL_SECONDS", 0)
    ix.get_index_constituents("DOWJONES")
    assert len(calls) > n   # ...and retried once that short TTL expires
