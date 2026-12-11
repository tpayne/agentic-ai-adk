"""Offline unit tests: index parsing, unit handling, portfolio selection and review."""
import math

import numpy as np
import pandas as pd
import pytest

from finance_agents import index_symbols as ix
from finance_agents.market_data import downsample, json_safe, percent_to_decimal, period_kwargs
from finance_agents.portfolio_agent import generate_recommended_portfolio
from finance_agents.review_agent import review_portfolio_recommendation

SP_HTML = """
<html><body>
<table><tr><th>Date</th><th>Ticker</th></tr><tr><td>2024</td><td>OLD</td></tr></table>
<table>
 <tr><th>Symbol[1]</th><th>Security</th></tr>
 %s
</table></body></html>
""" % "\n".join(f"<tr><td>S{i}</td><td>Co {i}</td></tr>" for i in range(497)) \
    .replace("<td>S0</td>", "<td>BRK.B</td>").replace("<td>S1</td>", "<td>BF.B[a]</td>")

FTSE_HTML = """
<table><tr><th>Company</th><th>Ticker</th><th>ISIN[35]</th></tr>
<tr><td>BT</td><td>BT.A</td><td>x</td></tr>
<tr><td>BP</td><td>BP.</td><td>x</td></tr>
<tr><td>Shell</td><td>SHEL</td><td>x</td></tr>
<tr><td>Shell dup</td><td>SHEL</td><td>x</td></tr>
</table>
"""


def test_extract_largest_table_and_normalise_us():
    syms = ix.extract_symbols_from_html(SP_HTML, ix.INDEXES["SP500"])
    assert len(syms) == 497
    assert syms[0] == "BRK-B" and syms[1] == "BF-B"
    assert "OLD" not in syms  # the small 'changes' table must not win


def test_extract_ftse_normalises_lse_and_dedupes():
    syms = ix.extract_symbols_from_html(FTSE_HTML, ix.INDEXES["FTSE100"])
    assert syms == ["BT-A.L", "BP.L", "SHEL.L"]


@pytest.mark.parametrize("name,key", [
    ("S&P 500", "SP500"), ("sp500", "SP500"), ("^GSPC", "SP500"), ("ftse-100", "FTSE100"),
    ("FTSE", "FTSE100"), ("Dow", "DOWJONES"), ("DJIA", "DOWJONES"), ("nasdaq 100", "NASDAQ100"),
])
def test_resolve_aliases(name, key):
    assert ix.resolve_index_key(name) == key


def test_unknown_index_returns_error():
    r = ix.get_index_constituents("Nikkei 225")
    assert r["symbols"] == [] and "not recognised" in r["error"]


def test_scrape_failure_falls_back_to_snapshot(monkeypatch):
    monkeypatch.setattr(ix, "_cache", {})
    monkeypatch.setattr(ix, "_fetch_html", lambda url: (_ for _ in ()).throw(RuntimeError("blocked")))
    r = ix.get_index_constituents("DOWJONES", use_cache=False)
    assert r["count"] == 30 and r["source"].startswith("static_snapshot")
    assert r["benchmark_symbol"] == "^DJI" and "note" in r


def test_snapshot_sizes_are_sane():
    assert 480 <= len(ix.FALLBACK_SYMBOLS["SP500"]) <= 520
    assert len(ix.FALLBACK_SYMBOLS["FTSE100"]) >= 95
    assert all(s.endswith(".L") for s in ix.FALLBACK_SYMBOLS["FTSE100"])


def test_percent_to_decimal_handles_sub_one_percent_rates():
    assert percent_to_decimal(4.5) == pytest.approx(0.045)
    assert percent_to_decimal(0.5) == pytest.approx(0.005)  # was misread as 50% by the old heuristic


def test_period_kwargs():
    assert period_kwargs("5y") == {"period": "5y"}
    assert "start" in period_kwargs("3y")
    with pytest.raises(ValueError):
        period_kwargs("three years")


def test_json_safe_and_downsample():
    out = json_safe({"a": np.float64("nan"), "b": np.int64(3), "c": [np.inf, np.bool_(True)]})
    assert out == {"a": None, "b": 3, "c": [None, True]}
    pts = [{"i": i} for i in range(1000)]
    d = downsample(pts, 100)
    assert len(d) <= 101 and d[-1]["i"] == 999 and d[0]["i"] == 0


def _universe(n_high=15, n_low=15, seed=1):
    rng = np.random.default_rng(seed)
    metrics, daily = {}, {}
    for i in range(n_high):
        metrics[f"H{i}"] = dict(beta=1.3 + i * 0.02, annualized_return=0.2 + i / 100, annualized_volatility=0.3,
                                sharpe_ratio=0.5 + i / 50, sortino_ratio=0.7 + i / 50, treynor_ratio=0.1 + i / 100)
        daily[f"H{i}"] = rng.normal(0, 0.01, 300).tolist()
    for i in range(n_low):
        metrics[f"L{i}"] = dict(beta=0.5 + i * 0.02, annualized_return=0.1 + i / 200, annualized_volatility=0.15,
                                sharpe_ratio=0.4 + i / 50, sortino_ratio=0.6 + i / 40, treynor_ratio=0.1,
                                pe_ratio=15 if i % 2 else None, piotroski_f_score=8 if i % 3 else None)
        daily[f"L{i}"] = rng.normal(0, 0.01, 300).tolist()
    metrics["NEG"] = dict(beta=1.5, annualized_return=-0.2, annualized_volatility=0.4,
                          sharpe_ratio=-0.5, sortino_ratio=-0.6, treynor_ratio=-0.1)
    return metrics, daily


def test_portfolio_selection_fills_both_buckets_and_passes_review():
    metrics, daily = _universe()
    p = generate_recommended_portfolio("Test", metrics, daily)
    hi = p["risk_categories"]["high_performer_high_risk"]
    lo = p["risk_categories"]["stable_performer_low_mid_risk"]
    assert len(hi) == 10 and len(lo) == 10
    assert all(x["beta"] > 1.2 for x in hi) and all(x["beta"] < 1.0 for x in lo)
    assert "NEG" not in {x["symbol"] for x in hi + lo}
    assert not any(isinstance(v, float) and math.isnan(v) for x in hi + lo for v in x.values())
    r = review_portfolio_recommendation(p)
    assert r["review_status"] == "Accepted", r


def test_portfolio_short_universe_is_flagged_not_padded():
    metrics, daily = _universe(n_high=3, n_low=12)
    p = generate_recommended_portfolio("Test", metrics, daily)
    assert len(p["risk_categories"]["high_performer_high_risk"]) == 3
    r = review_portfolio_recommendation(p)
    assert r["review_status"] == "Warning"
    assert any("13/20" in o for o in r["observations"])


def test_review_rejects_bad_input():
    assert review_portfolio_recommendation("not json")["review_status"] == "Rejected"
    assert review_portfolio_recommendation({"exchange": "x"})["review_status"] == "Rejected"
