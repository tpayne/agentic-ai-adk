"""Unit tests for the trend-report engine (finance_agents.trends) with fake market data."""
import importlib

import numpy as np
import pandas as pd
import pytest

from fakes import FakeMarket, SymbolSpec

md = importlib.import_module("finance_agents.market_data")
tr = importlib.import_module("finance_agents.trends")


@pytest.fixture()
def market(monkeypatch):
    m = FakeMarket({
        "^GSPC": SymbolSpec(), "^FTSE": SymbolSpec(),
        "^IRX": SymbolSpec(constant=4.0),
        "HIBETA": SymbolSpec(beta=1.5, noise=0.002, volume=2_000_000),
        "FLAT": SymbolSpec(constant=50.0, volume=10),
        "BP.L": SymbolSpec(beta=0.8, noise=0.002),
    })
    monkeypatch.setattr(md.yf, "download", m)
    monkeypatch.setattr(md.time, "sleep", lambda s: None)
    return m


# ---------------------------------------------------------------- validation
def test_frequency_aliases():
    assert tr.resolve_frequency("3 months") == "quarterly"
    assert tr.resolve_frequency("6mo") == "semiannual"
    assert tr.resolve_frequency("Weekly") == "weekly"
    assert tr.resolve_frequency("half-yearly") == "semiannual"
    assert tr.resolve_frequency("hourly") is None


@pytest.mark.parametrize("args, msg", [
    (([], "monthly", None, None), "at least one"),
    ((["AA PL"], "monthly", None, None), "Symbols may only"),
    (([f"S{i}" for i in range(9)], "monthly", None, None), "At most 8"),
    ((["AAPL"], "hourly", None, None), "frequency must be"),
    ((["AAPL"], "monthly", ["price", "astrology"], None), "Unknown indicator"),
    ((["AAPL"], "semiannual", None, 21), "between 2 and 20"),
    ((["AAPL"], "daily", None, 1), "between 2 and 250"),
])
def test_validation_errors(args, msg):
    with pytest.raises(ValueError, match=msg):
        tr.validate_request(*args)


def test_validation_normalises_and_dedupes():
    syms, fk, inds, n = tr.validate_request(["aapl", " AAPL ", "^gspc"], "Monthly", None, None)
    assert syms == ["AAPL", "^GSPC"] and fk == "monthly" and inds == tr.DEFAULT_INDICATORS and n == 24


# ---------------------------------------------------------------- period labels
def test_period_labels():
    idx = pd.DatetimeIndex(["2026-01-02", "2026-04-15", "2026-07-01", "2026-12-31"])
    assert list(tr.period_labels(idx, "daily")) == ["2026-01-02", "2026-04-15", "2026-07-01", "2026-12-31"]
    assert list(tr.period_labels(idx, "weekly"))[0] == "2026-W01"
    assert list(tr.period_labels(idx, "monthly")) == ["2026-01", "2026-04", "2026-07", "2026-12"]
    assert list(tr.period_labels(idx, "quarterly")) == ["2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"]
    assert list(tr.period_labels(idx, "semiannual")) == ["2026-H1", "2026-H1", "2026-H2", "2026-H2"]


# ---------------------------------------------------------------- report
@pytest.mark.parametrize("freq", list(tr.FREQUENCIES))
def test_report_has_requested_periods_for_every_frequency(market, freq):
    n = 6
    r = tr.trend_report(["HIBETA"], freq, list(tr.INDICATORS), n)
    rows = r["symbols"][0]["rows"]
    assert len(rows) == n and r["frequency"] == freq
    assert len({x["period"] for x in rows}) == n                    # one row per period
    assert [x["end_date"] for x in rows] == sorted(x["end_date"] for x in rows)
    # Enough warm-up history: even the 200-day SMA is defined in the first period.
    assert rows[0]["price_vs_sma200"] is not None


def test_one_batched_download_with_benchmark_and_tbill(market):
    tr.trend_report(["HIBETA", "BP.L"], "monthly", ["price", "beta"], 4)
    assert len(market.calls) == 1
    assert set(market.calls[0]["tickers"]) == {"HIBETA", "BP.L", "^GSPC", "^FTSE", "^IRX"}


def test_indicator_values(market):
    r = tr.trend_report(["HIBETA", "FLAT"], "monthly", list(tr.INDICATORS), 6)
    hb, flat = r["symbols"]
    # Returns are consistent with period-end prices.
    p = [x["price"] for x in hb["rows"]]
    for prev, cur, row in zip(p, p[1:], hb["rows"][1:]):
        assert row["return"] == pytest.approx((cur / prev - 1) * 100, abs=1e-3)
    assert hb["rows"][-1]["cumulative_return"] == pytest.approx(
        np.prod([1 + x["return"] / 100 for x in hb["rows"]]) * 100 - 100, abs=1e-2)
    # Beta is estimated from the synthetic market model (true beta 1.5).
    assert hb["summary"]["beta"]["last"] == pytest.approx(1.5, abs=0.1)
    assert hb["summary"]["beta"]["signal"] == "aggressive"
    assert all(0 <= x["rsi"] <= 100 for x in hb["rows"])
    assert hb["rows"][-1]["volume"] == pytest.approx(2_000_000)
    # A constant price: no volatility, no momentum, no drawdown.
    last = flat["rows"][-1]
    assert last["volatility"] == 0 and last["macd_histogram"] == 0 and last["drawdown"] == 0
    assert last["return"] == 0 and last["price_vs_sma50"] == 0 and last["rsi"] == 50
    assert r["risk_free_rate_decimal"] == pytest.approx(0.04)


def test_macd_is_scale_free(market, monkeypatch):
    """MACD is reported as % of price, so the same path at 10x the price gives the same values."""
    market.specs["TEN"] = SymbolSpec(beta=1.5, noise=0.002, start=1000.0)
    market.specs["ONE"] = SymbolSpec(beta=1.5, noise=0.002, start=100.0)
    monkeypatch.setattr(market, "close_path", lambda sym, n, _orig=market.close_path: _orig("HIBETA", n) * (
        10 if sym == "TEN" else 1) if sym in ("TEN", "ONE") else _orig(sym, n))
    r = tr.trend_report(["TEN", "ONE"], "weekly", ["macd_histogram"], 5)
    a, b = ([x["macd_histogram"] for x in s["rows"]] for s in r["symbols"])
    assert a == pytest.approx(b, abs=1e-3)


def test_partial_flag_and_ftse_benchmark(market):
    r = tr.trend_report(["BP.L"], "monthly", ["price"], 3)
    s = r["symbols"][0]
    assert s["benchmark"] == "^FTSE"
    today = pd.Timestamp.today().normalize()
    assert s["rows"][-1]["partial"] is (today <= tr.period_last_business_day(today, "monthly"))
    assert s["rows"][0]["partial"] is False
    d = tr.trend_report(["BP.L"], "daily", ["price"], 3)["symbols"][0]["rows"]
    assert d[-1]["partial"] is (d[-1]["end_date"] == today.strftime("%Y-%m-%d"))  # today's bar may be intraday
    assert not any(x["partial"] for x in d[:-1])


def test_period_last_business_day():
    f = tr.period_last_business_day
    ts = pd.Timestamp
    assert f(ts("2026-12-09"), "weekly") == ts("2026-12-11")          # Wed -> Fri
    assert f(ts("2026-12-12"), "weekly") == ts("2026-12-11")          # Sat: the week has closed
    assert f(ts("2026-05-10"), "monthly") == ts("2026-05-29")         # May 31 2026 is a Sunday
    assert f(ts("2026-02-03"), "quarterly") == ts("2026-03-31")
    assert f(ts("2026-08-01"), "semiannual") == ts("2026-12-31")


def test_rsi_flat_series_is_neutral_not_overbought():
    flat = tr._rsi(pd.Series([10.0] * 30))
    assert flat.iloc[-1] == 50 and tr._signal("rsi", float(flat.iloc[-1])) == "neutral"
    assert tr._rsi(pd.Series(range(30), dtype=float)).iloc[-1] == 100


def test_daily_download_covers_warmup_in_trading_days(market):
    tr.trend_report(["HIBETA"], "daily", ["drawdown"], 250)
    start = pd.Timestamp(market.calls[0]["start"])
    trading_days = len(pd.bdate_range(start, pd.Timestamp.today()))
    assert trading_days >= 250 + tr.WARMUP_TRADING_DAYS


def test_missing_symbols_are_reported(market):
    market.missing.add("GHOST")
    r = tr.trend_report(["HIBETA", "GHOST"], "weekly", ["price"], 4)
    assert r["missing"] == ["GHOST"] and [s["symbol"] for s in r["symbols"]] == ["HIBETA"]
    with pytest.raises(tr.NoDataError):
        tr.trend_report(["GHOST"], "weekly", ["price"], 4)


def test_tracker_names_and_explicit_benchmark(market):
    r = tr.trend_report(["^GSPC", "HIBETA"], "monthly", ["beta"], 3, benchmark="^FTSE")
    g, h = r["symbols"]
    assert g["name"] == "S&P 500" and h["name"] is None
    assert g["benchmark"] == h["benchmark"] == "^FTSE"
    with pytest.raises(ValueError):
        tr.trend_report(["HIBETA"], "monthly", ["beta"], 3, benchmark="bad symbol!")


@pytest.mark.parametrize("values, expected", [
    ([1, 2, 3, 4, 5], "up"), ([5, 4, 3, 2, 1], "down"), ([3, 3, 3, 3], "flat"),
    ([1, 5, 1, 5, 1, 5], "flat"), ([1, None], "n/a"),
])
def test_trend_direction(values, expected):
    assert tr._trend(values) == expected


def test_signals():
    assert tr._signal("rsi", 75) == "overbought" and tr._signal("rsi", 25) == "oversold"
    assert tr._signal("macd_histogram", -0.1) == "bearish"
    assert tr._signal("bollinger_pct_b", 1.2) == "above upper band"
    assert tr._signal("drawdown", -25) == "bear-market territory"
    assert tr._signal("price", 10) is None and tr._signal("rsi", None) is None


def test_agent_tool_is_compact_and_never_raises(market):
    r = tr.get_trend_report(["HIBETA"], "daily", None, 40)
    assert len(r["symbols"][0]["rows"]) == 6 and r["periods"] == 40
    assert "error" in tr.get_trend_report(["HIBETA"], "fortnightly")
    assert "error" in tr.get_trend_report([], "daily")


def test_options_shape():
    o = tr.options()
    assert [f["key"] for f in o["frequencies"]] == ["daily", "weekly", "monthly", "quarterly", "semiannual"]
    assert {"price", "rsi", "beta"} <= {i["key"] for i in o["indicators"]}
    assert o["max_symbols"] == 8 and any(t["symbol"] == "^GSPC" for t in o["trackers"])


# ---------------------------------------------------------------- Buy / Hold / Avoid verdict
def _series(daily_drift, n=400, wiggle=0.004, start=100.0):
    idx = pd.bdate_range("2024-01-01", periods=n)
    i = np.arange(n)
    return pd.Series(start * np.exp(daily_drift * i) * (1 + wiggle * np.sin(i / 3)), index=idx)


def _panel(close, bench=None):
    return tr.daily_panel(close, None, bench, (1.04) ** (1 / 252) - 1)


def test_verdict_buy_for_steady_outperformer():
    mkt = _series(0.0002)
    v = tr.verdict(_panel(_series(0.002), mkt), mkt, "^GSPC")
    assert v["call"] == "buy" and v["label"] == "Buy" and v["score"] >= 3
    assert v["points"] and all(p["effect"] >= 0 for p in v["points"][:2])     # evidence for the call first
    assert any("beating the market" in p["text"] for p in v["points"])


def test_verdict_avoid_for_steady_decliner():
    mkt = _series(0.0005)
    v = tr.verdict(_panel(_series(-0.002), mkt), mkt, "^GSPC")
    assert v["call"] == "avoid" and v["score"] <= -2
    assert v["points"][0]["effect"] == -1
    assert any("bear-market" in p["text"] for p in v["points"]) or v["score"] <= -4


def test_verdict_hold_when_signals_are_mixed():
    # long uptrend, then a recent dip: above the 200-day, below the 50-day, momentum negative
    up = _series(0.0015, n=360)
    dip = up.iloc[-1] * np.exp(-0.004 * np.arange(1, 16))
    close = pd.concat([up, pd.Series(dip, index=pd.bdate_range(up.index[-1] + pd.offsets.BDay(), periods=15))])
    v = tr.verdict(_panel(close, close * 0 + 100), close * 0 + 100, "^GSPC")
    assert v["call"] == "hold" and {p["effect"] for p in v["points"]} >= {1, -1}


def test_verdict_needs_enough_history_and_flags_indices_and_volatility():
    short = tr.verdict(_panel(_series(0.001, n=30)), None, None)
    assert short["call"] == "insufficient" and short["score"] is None
    idx = pd.bdate_range("2024-01-01", periods=400)
    zigzag = pd.Series(100 * (1 + 0.05 * np.sin(np.arange(400))), index=idx)     # ~80% a year
    noisy = tr.verdict(_panel(zigzag), None, None, is_index=True)
    assert any("volatile" in c for c in noisy["caveats"]) and any("tracker fund" in c for c in noisy["caveats"])
    assert len(noisy["points"]) <= 4


def test_report_carries_verdict_whatever_indicators_are_chosen(market):
    r = tr.trend_report(["HIBETA", "^GSPC"], "weekly", ["price"], 4)
    for s in r["symbols"]:
        assert s["verdict"]["call"] in {"buy", "hold", "avoid", "insufficient"}
    assert "Avoid" in r["verdict_rules"] and any("not financial advice" in n for n in r["notes"])
    idx = next(s for s in r["symbols"] if s["symbol"] == "^GSPC")["verdict"]
    assert any("tracker fund" in c for c in idx["caveats"])
