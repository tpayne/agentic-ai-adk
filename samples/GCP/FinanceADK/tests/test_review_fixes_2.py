"""Regression tests for the second review round: input parsing speed, mixed exchange calendars,
late listings, naive news timestamps, session eviction while busy, and uncached empty snapshots."""
import asyncio
import time

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from finance_agents import company, news
from finance_agents.portfolio_agent import _universe_metrics, daily_returns, weighted_returns
from finance_agents.portfolio_analysis import parse_holdings
from finance_api import server


def test_holdings_parsing_is_linear_and_bounded():
    t = time.perf_counter()
    with pytest.raises(ValueError):
        parse_holdings("AAPL" + " " * 1990 + "x")
    assert time.perf_counter() - t < 0.1                       # was ~seconds (regex backtracking)
    with pytest.raises(ValueError, match="too long"):
        parse_holdings("AAPL 1, " * 400)
    assert parse_holdings("AAPL 30, MSFT:20%, BP.L=10") == pytest.approx({"AAPL": 0.5, "MSFT": 1 / 3, "BP.L": 1 / 6})


@pytest.mark.parametrize("w", [float("inf"), float("nan")])
def test_non_finite_weights_are_rejected(w):
    with pytest.raises(ValueError, match="must be a number"):
        parse_holdings({"AAPL": w, "MSFT": 1})


def test_analyse_endpoint_limits_holdings_size():
    from finance_agents.agent import root_agent
    with TestClient(server.create_app(agent=root_agent, webclient_dir="")) as c:
        assert c.post("/api/portfolio/analyse", json={"holdings": "A 1," * 1000}).status_code == 422
        r = c.post("/api/portfolio/analyse", json={"holdings": ["AAPL"]})     # bare symbols are accepted
        assert r.status_code == 400 and "at least 2" in r.json()["detail"]


def _prices(seed, n=300, mu=0.0005, sd=0.011):
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.cumprod(1 + rng.normal(mu, sd, n)), pd.bdate_range("2024-01-01", periods=n))


def test_holidays_on_another_calendar_keep_the_full_return():
    uk, bench = _prices(1), _prices(2)
    gappy = uk.copy()
    gappy.iloc[list(range(20, 280, 30))] = np.nan             # London holidays the US index trades on
    _, daily = _universe_metrics(pd.DataFrame({"UK": gappy, "^GSPC": bench}), "^GSPC", 0.04)
    assert float((1 + daily["UK"]).prod() - 1) == pytest.approx(float(uk.iloc[-1] / uk.iloc[0] - 1))


def test_late_listing_is_not_counted_as_cash():
    a, b = _prices(3), _prices(4)
    b.iloc[:150] = np.nan
    R = daily_returns(pd.DataFrame({"A": a, "B": b})).iloc[1:]
    r = weighted_returns(R, pd.Series({"A": 0.5, "B": 0.5}))
    assert np.allclose(r.iloc[:148], R["A"].iloc[:148])         # 100% A until B has prices
    both = R.dropna()
    assert np.allclose(r.loc[both.index], both.mean(axis=1))


def test_naive_yahoo_timestamp_is_treated_as_utc():
    item = news._parse_item({"content": {"title": "Apple rises", "pubDate": "2026-12-01T10:00:00",
                                         "canonicalUrl": {"url": "https://finance.yahoo.com/x.html"}}})
    assert item["published"] == "2026-12-01T10:00:00Z"


def test_busy_session_is_kept_and_tracked(monkeypatch):
    monkeypatch.setenv("MAX_SESSIONS", "1")
    from finance_agents.agent import root_agent
    with TestClient(server.create_app(agent=root_agent, webclient_dir="")) as c:
        first = c.post("/api/sessions", json={}).json()["session_id"]
        lock = asyncio.Lock()
        c.app.state.session_locks[("web_user", first)] = lock
        c.portal.call(lock.acquire)                              # mid-turn
        second = c.post("/api/sessions", json={}).json()["session_id"]
        assert c.get(f"/api/sessions/{first}").status_code == 200     # not deleted while busy
        assert ("web_user", first) in c.app.state.recent_sessions   # still tracked, so evicted later
        assert c.get(f"/api/sessions/{second}").status_code == 200


def test_empty_snapshot_is_not_cached(monkeypatch):
    answers = iter([{}, {"shortName": "Apple Inc.", "quoteType": "EQUITY", "currency": "USD"}])
    monkeypatch.setattr(company, "ticker_info", lambda s: next(answers))
    monkeypatch.setattr(company, "_next_earnings", lambda s: None)
    company._cache.clear()
    try:
        assert "error" in company.snapshot("AAPL")
        assert company.snapshot("AAPL")["name"] == "Apple Inc."   # retried, not an hour of "no data"
    finally:
        company._cache.clear()
