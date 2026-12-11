"""Unit tests for every calculation tool, using the deterministic fake yfinance in fakes.py."""
import importlib

import pandas as pd
import pytest

from fakes import STRONG_STATEMENTS, WEAK_STATEMENTS, FakeMarket, FakeTicker, SymbolSpec

calc = importlib.import_module("finance_agents.calculation_agent")
md = importlib.import_module("finance_agents.market_data")


@pytest.fixture()
def market(monkeypatch):
    m = FakeMarket({
        "^GSPC": SymbolSpec(),
        "HIBETA": SymbolSpec(beta=1.5, noise=0.002),
        "LOBETA": SymbolSpec(beta=0.5, noise=0.002),
        "UP": SymbolSpec(beta=0.0, drift=0.01, noise=0.0),   # strictly rising prices
        "^IRX": SymbolSpec(constant=4.2),
        "^TNX": SymbolSpec(constant=4.5),
    })
    monkeypatch.setattr(md.yf, "download", m)
    monkeypatch.setattr(md.time, "sleep", lambda s: None)
    FakeTicker.registry = {}
    monkeypatch.setattr(calc.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(md.yf, "Ticker", FakeTicker)
    monkeypatch.delenv("RISK_FREE_RATE_OVERRIDE", raising=False)
    return m


# ---------------------------------------------------------------- market_data helpers
def test_close_series_flattens_single_symbol_multiindex(market):
    s = md.close_series("hibeta", "1y")
    assert isinstance(s, pd.Series) and s.name == "HIBETA" and len(s) == 252
    assert market.calls[-1]["tickers"] == ["HIBETA"]


def test_ohlcv_frame_has_flat_columns(market):
    df = md.ohlcv_frame("HIBETA", "3mo")
    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert not isinstance(df.columns, pd.MultiIndex)


def test_custom_period_becomes_start_date(market):
    md.close_series("HIBETA", "3y")
    call = market.calls[-1]
    assert call["period"] is None and call["start"] is not None


def test_download_retries_on_rate_limit(market):
    market.fail_times = 2
    assert not md.close_series("HIBETA", "1mo").empty
    assert len(market.calls) == 3


def test_download_gives_up_after_attempts(market):
    market.fail_times = 5
    with pytest.raises(Exception, match="Too Many Requests"):
        md.download(["HIBETA"], "1mo")


def test_missing_symbol_gives_empty_series(market):
    market.missing.add("NOPE")
    assert md.close_series("NOPE", "1y").empty


def test_tool_guard_turns_exceptions_into_errors():
    @md.tool_guard
    def boom(x: int):
        """doc"""
        raise ValueError("secret detail /srv/key")
    r = boom(1)
    assert r["error"].startswith("boom failed") and "ValueError" in r["error"]
    assert "secret" not in r["error"]   # relayed to HTTP clients via SSE: no exception text
    assert boom.__doc__ == "doc"  # signature/docstring preserved for ADK schema generation


def test_annualised_stats_on_known_series():
    idx = pd.date_range("2020-01-01", periods=2, freq="365D")
    st = md.annualised_stats(pd.Series([100.0, 110.0], index=idx))
    assert st["total_return"] == pytest.approx(0.10)
    assert st["annualized_return"] == pytest.approx(0.10, rel=1e-3)


# ---------------------------------------------------------------- prices / data
def test_last_price_from_info(market):
    FakeTicker.registry["BP.L"] = {"info": {"regularMarketPrice": 570.1, "regularMarketTime": 5,
                                            "currency": "GBp", "shortName": "BP"}}
    r = calc.get_last_stock_price("bp.l")
    assert r == {"symbol": "BP.L", "price": 570.1, "timestamp": 5, "currency": "GBp", "name": "BP"}


def test_last_price_falls_back_to_last_close(market):
    r = calc.get_last_stock_price("HIBETA")
    assert r["source"] == "last_close" and r["price"] > 0


def test_last_price_unknown_symbol(market):
    market.missing.add("ZZZ")
    assert "No price available" in calc.get_last_stock_price("ZZZ")["error"]


def test_aggregated_data_is_thinned(market, monkeypatch):
    idx = pd.bdate_range("2020-01-01", periods=600)
    FakeTicker.registry["AAA"] = {"history": pd.DataFrame(
        {"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": 1.0, "Volume": 10}, index=idx)}
    r = calc.get_aggregated_stock_data("AAA", "1d", "2020-01-01", "2023-01-01")
    assert r["rows"] == 600 and len(r["data"]) <= md.MAX_OHLCV_ROWS + 1 and "note" in r


def test_aggregated_data_empty(market):
    assert "error" in calc.get_aggregated_stock_data("AAA", "1d", "2020-01-01", "2020-01-02")


def test_major_index_symbols_delegates(monkeypatch):
    monkeypatch.setattr(calc, "get_index_constituents", lambda n: {"index_name": "X", "symbols": ["A"]})
    assert calc.get_major_index_symbols("x") == {"index_name": "X", "symbols": ["A"]}


# ---------------------------------------------------------------- rates
def test_risk_free_rate_us_uses_irx(market):
    r = calc.get_risk_free_rate("US")
    assert r["rate_symbol"] == "^IRX" and r["rate_decimal_annual"] == pytest.approx(0.042)
    assert r["rate_percent_annual"] == pytest.approx(4.2)
    assert "note" not in r


def test_risk_free_rate_non_us_has_note(market):
    assert "US Treasury proxy" in calc.get_risk_free_rate("UK")["note"]


def test_risk_free_rate_falls_back_to_tnx(market):
    market.missing.add("^IRX")
    assert calc.get_risk_free_rate("US")["rate_symbol"] == "^TNX"


def test_risk_free_rate_override_is_decimal(market, monkeypatch):
    monkeypatch.setenv("RISK_FREE_RATE_OVERRIDE", "0.05")
    r = calc.get_risk_free_rate("US")
    assert r["rate_decimal_annual"] == pytest.approx(0.05) and r["rate_percent_annual"] == pytest.approx(5.0)


def test_historical_market_return(market):
    r = calc.get_historical_market_return("^GSPC", "5y")
    assert r["index_symbol"] == "^GSPC" and -1 < r["annualized_market_return_decimal"] < 1


def test_historical_market_return_bad_period(market):
    assert "Invalid period" in calc.get_historical_market_return("^GSPC", "forever")["error"]


# ---------------------------------------------------------------- risk/return
@pytest.mark.parametrize("sym,expected", [("HIBETA", 1.5), ("LOBETA", 0.5)])
def test_beta_recovers_known_value(market, sym, expected):
    r = calc.calculate_beta_and_volatility(sym, "^GSPC", "2y")
    assert r["beta"] == pytest.approx(expected, abs=0.05)
    assert r["correlation_with_market"] > 0.9
    assert r["observations"] == 503


def test_beta_insufficient_data(market):
    market.missing.add("NEW")
    assert "Insufficient" in calc.calculate_beta_and_volatility("NEW", "^GSPC", "1y")["error"]


def test_capm_formula_with_explicit_rate(market):
    r = calc.calculate_capm_expected_return("HIBETA", "^GSPC", "5y", risk_free_rate_percent=4.0)
    rf, b, rm = r["risk_free_rate_decimal"], r["beta"], r["market_return_decimal"]
    assert rf == pytest.approx(0.04) and r["risk_free_source"] == "user"
    assert r["capm_expected_return"] == pytest.approx(rf + b * (rm - rf), abs=1e-5)
    assert r["jensens_alpha"] == pytest.approx(r["actual_annualized_return"] - r["capm_expected_return"], abs=1e-5)


def test_capm_fetches_rate_when_missing(market):
    assert calc.calculate_capm_expected_return("HIBETA", "^GSPC", "1y")["risk_free_source"] == "^IRX"


def test_sharpe_rate_is_percent_even_below_one(market):
    low = calc.calculate_sharpe_ratio("HIBETA", risk_free_rate_percent=0.5, period="5y")
    assert low["risk_free_rate_decimal"] == pytest.approx(0.005)
    a = calc.calculate_sharpe_ratio("HIBETA", 4.5, "5y")
    assert a["sharpe_ratio"] == pytest.approx((a["annualized_return"] - 0.045) / a["annualized_volatility"], abs=1e-3)


def test_sharpe_zero_volatility(market):
    assert "volatility" in calc.calculate_sharpe_ratio("^IRX", 4.0, "1y")["error"]


def test_sortino_accepts_custom_period(market):
    r = calc.calculate_sortino_ratio("HIBETA", 4.2, "3y")
    assert "sortino_ratio" in r and r["risk_free_rate_decimal"] == pytest.approx(0.042)


def test_sortino_no_downside(market):
    assert "No downside" in calc.calculate_sortino_ratio("UP", 0.0, "1y")["error"]


def test_treynor_and_jensen_maths():
    t = calc.calculate_treynor_ratio("GOOGL", 4.0, 0.22, 1.05)
    assert t["treynor_ratio"] == pytest.approx((0.22 - 0.04) / 1.05, abs=1e-6)
    assert "Beta too close" in calc.calculate_treynor_ratio("X", 4.0, 0.2, 0.0)["error"]
    j = calc.calculate_jensens_alpha("NVDA", 4.5, 0.65, 1.5, 0.10)
    assert j["expected_return_capm"] == pytest.approx(0.045 + 1.5 * (0.10 - 0.045))
    assert j["jensens_alpha"] == pytest.approx(0.65 - j["expected_return_capm"])


def test_compare_key_metrics_caps_and_reports_missing(market):
    market.missing.add("GONE")
    syms = ["HIBETA", "GONE"] + [f"S{i}" for i in range(30)]
    r = calc.compare_key_metrics(syms, "1y")
    assert len(r["results"]) == md.MAX_COMPARE_SYMBOLS and "note" in r
    assert r["results"]["GONE"] == {"error": "No data"}
    assert {"total_return_percent", "annualized_volatility_percent"} <= set(r["results"]["HIBETA"])


def test_correlation_matrix(market):
    r = calc.calculate_correlation_matrix(["HIBETA", "LOBETA", "^GSPC"], "1y")
    cm = r["correlation_matrix"]
    assert cm["HIBETA"]["HIBETA"] == 1.0
    assert cm["HIBETA"]["LOBETA"] == cm["LOBETA"]["HIBETA"]
    assert "at least two" in calc.calculate_correlation_matrix(["HIBETA"], "1y")["error"]


# ---------------------------------------------------------------- technicals
def test_technical_indicators_on_rising_prices(market):
    r = calc.get_technical_indicators("UP", "6mo")
    assert r["latest_rsi_14"] == 100.0           # no down days
    assert r["price_vs_sma"] == "above"
    assert r["latest_macd_line"] > 0 and r["latest_macd_histogram"] >= 0
    assert "latest_sma_20" in r


def test_technical_indicators_need_enough_data(market):
    assert "Not enough data" in calc.get_technical_indicators("UP", "5d")["error"]


def test_obv_on_rising_prices(market):
    r = calc.get_on_balance_volume("UP", "3mo")
    assert r["latest_on_balance_volume"] == 62 * 1_000_000  # every day after the first is an up day
    assert r["obv_change_last_20d"] == 20 * 1_000_000


def test_chart_data_downsampled(market):
    r = calc.generate_time_series_chart_data("HIBETA", "5y", "close")
    assert r["metric"] == "Close" and r["total_points"] == 1260
    assert len(r["data_points"]) <= md.MAX_CHART_POINTS + 1
    # the most recent point is always kept when thinning
    assert r["data_points"][-1]["date"] == md.ohlcv_frame("HIBETA", "5y").index[-1].strftime("%Y-%m-%d")
    assert "Invalid metric" in calc.generate_time_series_chart_data("HIBETA", "1y", "Price")["error"]


def test_chart_volume_is_int(market):
    r = calc.generate_time_series_chart_data("HIBETA", "1mo", "Volume")
    assert all(isinstance(p["value"], int) for p in r["data_points"])


def test_daily_returns_capped(market):
    r = calc.get_daily_returns(["HIBETA", "LOBETA"], "1y", max_points=30)
    assert r["days"] == 30 and len(r["daily_returns"]["HIBETA"]) == 30


# ---------------------------------------------------------------- fundamentals
def test_piotroski_perfect_score(market):
    FakeTicker.registry["GOOD"] = STRONG_STATEMENTS
    r = calc.calculate_piotroski_f_score("GOOD")
    assert r["piotroski_f_score"] == 9, r["breakdown"]
    assert "warning" not in r and len(r["fiscal_years"]) == 2


def test_piotroski_weak_company(market):
    FakeTicker.registry["WEAK"] = WEAK_STATEMENTS
    r = calc.calculate_piotroski_f_score("WEAK")
    assert r["piotroski_f_score"] <= 2


def test_piotroski_missing_statements(market):
    assert "insufficient" in calc.calculate_piotroski_f_score("NONE")["error"]


def test_ebitda_paths(market):
    FakeTicker.registry["A"] = {"info": {"ebitda": 5e9}}
    assert calc.calculate_ebitda("A") == {"symbol": "A", "ebitda": 5e9, "source": "info"}
    FakeTicker.registry["B"] = STRONG_STATEMENTS
    r = calc.calculate_ebitda("B")
    assert r["source"] == "ebit_plus_da" and r["ebitda"] == 250
    assert "error" in calc.calculate_ebitda("C")


def test_pe_ratio(market):
    FakeTicker.registry["P"] = {"info": {"trailingPE": 23.0, "forwardPE": 18.0}}
    FakeTicker.registry["L"] = {"info": {"trailingPE": -4.0}}
    assert calc.get_pe_ratio("P")["price_to_earnings_ratio"] == 23.0
    assert "error" in calc.get_pe_ratio("L")


def test_peg_ratio(market):
    FakeTicker.registry["G"] = {"info": {"trailingPE": 30.0, "earningsGrowth": 0.15}}
    r = calc.calculate_peg_ratio("G")
    assert r["peg_ratio"] == pytest.approx(2.0) and r["annual_eps_growth_percent"] == 15.0
    FakeTicker.registry["N"] = {"info": {"trailingPE": 30.0}}
    assert "error" in calc.calculate_peg_ratio("N")


# ---------------------------------------------------------------- agent wiring
def test_every_tool_has_a_docstring_and_is_json_safe_wrapped():
    for fn in calc.CALCULATION_TOOLS:
        assert fn.__doc__ and fn.__doc__.strip(), fn.__name__
        assert hasattr(fn, "__wrapped__"), f"{fn.__name__} is not wrapped by tool_guard"


def test_factory_creates_independent_instances():
    a = calc.make_calculation_agent("A1")
    b = calc.make_calculation_agent("B1", disallow_transfer_to_parent=True)
    assert a is not b and b.disallow_transfer_to_parent and not a.disallow_transfer_to_parent
    assert len(a.tools) == len(calc.CALCULATION_TOOLS)


def test_sharpe_annualises_per_interval(market):
    d = calc.calculate_sharpe_ratio("HIBETA", 4.0, "5y", interval="1d")
    w = calc.calculate_sharpe_ratio("HIBETA", 4.0, "5y", interval="1wk")
    # The fake market returns daily-spaced bars for any interval, so the per-bar
    # statistics are identical: only the annualisation factor differs.
    assert w["annualized_volatility"] == pytest.approx(d["annualized_volatility"] * (52 / 252) ** 0.5, rel=1e-4)
    assert "Unsupported interval" in calc.calculate_sharpe_ratio("HIBETA", 4.0, "1y", interval="5m")["error"]
