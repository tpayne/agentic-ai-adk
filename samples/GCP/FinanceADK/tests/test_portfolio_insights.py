"""Tests for the portfolio "why", risk assessment, projections and the executive-summary PowerPoint."""
import io
import math

import numpy as np
import pandas as pd
import pytest
from pptx import Presentation

from finance_agents import portfolio_agent as pa
from finance_agents import portfolio_insights as pi
from finance_agents import report_pptx as rp
from test_portfolio_and_index import R_HIGH, R_LOW, risk_universe  # noqa: F401  (fixture)

SECTORS = {s: ("Utilities" if i % 2 else "Energy") for i, s in enumerate(R_LOW + R_HIGH)}


@pytest.fixture()
def low(risk_universe, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pa, "_sector", lambda s: SECTORS.get(s))
    r = pa.recommend_portfolio("SP500", "low", "2y", 5)
    assert "error" not in r, r
    return r


# ---------------------------------------------------------------- why
def test_why_is_grounded_in_the_numbers(low):
    why, p, b = low["why"], low["portfolio_stats"], low["benchmark_stats"]
    assert f"beta {p['beta']:.2f}" in why["headline"] and "low-risk" in why["headline"]
    titles = [x["title"] for x in why["reasons"]]
    assert titles[0] == "Matches the risk appetite" and "Systematic selection" in titles
    assert f"Sharpe ratio {p['sharpe_ratio']:.2f} vs {b['sharpe_ratio']:.2f}" in " ".join(x["text"] for x in why["reasons"])
    cov = low["coverage"]
    funnel = next(x["text"] for x in why["reasons"] if x["title"] == "Systematic selection")
    assert f"{cov['positive_returns']} with positive risk-adjusted returns → {cov['in_beta_band']} in the low-risk beta band → " \
           f"{cov['eligible']} below the volatility cap → {len(low['holdings'])} chosen" in funnel
    assert "chosen by Sortino ratio (healthy fundamentals first) and low correlation" in funnel
    assert "2 sectors" in " ".join(x["text"] for x in why["reasons"])


def test_every_holding_has_its_own_reason(low):
    for h in low["holdings"]:
        assert h["why"].startswith(f"Defensive beta {h['beta']:.2f}")
        import re
        shown = float(re.search(r"([\d.]+)% weight", h["why"]).group(1))
        assert shown == pytest.approx(h["weight"] * 100, abs=0.051)
        assert "of " in h["why"] and "eligible" in h["why"]          # its rank among the eligible
        assert h["sector"] == SECTORS[h["symbol"]]


def test_high_risk_reason_does_not_repeat_the_return(risk_universe):  # noqa: F811
    r = pa.recommend_portfolio("SP500", "high", "2y", 5, include_fundamentals=False)
    for h in r["holdings"]:
        assert h["why"].count("annual return") == 2 and "by annual return" in h["why"]
        assert h["sector"] is None                                   # no lookups without fundamentals


# ---------------------------------------------------------------- risk
def test_risk_assessment(low):
    ra = low["risk_assessment"]
    assert ra["overall_rating"] in {"Low", "Moderate", "High"}
    m = {x["metric"]: x for x in ra["metrics"]}
    assert m["Beta vs index"]["portfolio"] == low["portfolio_stats"]["beta"]
    assert m["Largest 3 positions"]["portfolio"] == pytest.approx(
        sum(sorted((h["weight"] for h in low["holdings"]), reverse=True)[:3]), abs=1e-3)
    assert m["Effective number of holdings"]["portfolio"] == pytest.approx(
        1 / sum(h["weight"] ** 2 for h in low["holdings"]), abs=0.06)
    assert all(x["rating"] in {"Low", "Moderate", "High", "n/a"} for x in ra["metrics"])
    assert sum(ra["sector_weights"].values()) == pytest.approx(1, abs=1e-3)
    beta = low["portfolio_stats"]["beta"]
    assert [s["portfolio_move"] for s in ra["stress_tests"]] == pytest.approx([-0.1 * beta, -0.2 * beta, -0.3 * beta], abs=1e-3)
    assert any(k.startswith("Model risk") for k in ra["key_risks"])


def test_var_is_the_5th_percentile_loss():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2024-01-01", periods=500)
    r = pd.Series(rng.normal(0.0005, 0.01, 500), index=idx)
    ra = pi.risk_assessment(port_r=r, bench_r=r, weights=pd.Series({"A": 0.5, "B": 0.5}),
                            port={"beta": 1.0, "annualized_volatility": 0.16, "max_drawdown": -0.2},
                            bench={"annualized_volatility": 0.16, "max_drawdown": -0.2}, sectors={},
                            index_name="X", profile_key="medium")
    var = next(m for m in ra["metrics"] if m["metric"].startswith("1-day VaR"))
    assert var["portfolio"] == pytest.approx(-np.percentile(r, 5), abs=1e-4)
    assert ra["sector_weights"] == {"Unclassified": 1.0}
    assert not any(m["metric"].startswith("Largest sector") for m in ra["metrics"])


def test_rating_thresholds():
    assert pi._rate(0.10, 0.15, 0.25) == "Low" and pi._rate(0.2, 0.15, 0.25) == "Moderate"
    assert pi._rate(0.3, 0.15, 0.25) == "High" and pi._rate(None, 0, 1) == "n/a"
    # drawdowns: less negative is less risky
    assert pi._rate(-0.05, -0.15, -0.30, higher_is_riskier=False) == "Low"
    assert pi._rate(-0.40, -0.15, -0.30, higher_is_riskier=False) == "High"


# ---------------------------------------------------------------- projections
def test_projections_use_capm_not_the_backtest(monkeypatch):
    monkeypatch.setenv("EQUITY_RISK_PREMIUM", "0.05")
    pj = pi.projections(beta_p=1.2, vol_p=0.2, vol_b=0.15, rf=0.04, hist_return_p=0.35, index_key="FTSE100")
    assert pj["expected_return"] == pytest.approx(0.04 + 1.2 * 0.05) and pj["currency"] == "£"
    assert pj["benchmark_expected_return"] == pytest.approx(0.09)
    one = pj["horizons"][0]["portfolio"]
    m = math.log(1.10) - 0.5 * 0.2 ** 2
    assert one["p50"] == pytest.approx(10_000 * math.exp(m), abs=1)
    assert one["p5"] < one["p25"] < one["p50"] < one["p75"] < one["p95"]
    five = pj["horizons"][2]["portfolio"]
    assert five["p95"] - five["p5"] > one["p95"] - one["p5"]       # the range widens with time
    assert 0 < five["probability_of_loss"] < one["probability_of_loss"] < 0.5
    assert pj["fan"][0]["p5"] == pj["fan"][0]["p95"] == 10_000 and len(pj["fan"]) == 6
    assert "NOT used" in pj["method"] and "35.0%" in pj["method"]


def test_projections_need_beta_and_volatility():
    assert pi.projections(beta_p=None, vol_p=0.2, vol_b=0.2, rf=0.04, hist_return_p=None, index_key="SP500") == {}


def test_recommendation_carries_projections_and_parameters(low):
    pj = low["projections"]
    assert pj["currency"] == "$" and pj["expected_return"] == pytest.approx(
        low["risk_free_rate_decimal"] + low["portfolio_stats"]["beta"] * pj["equity_risk_premium"], abs=1e-4)
    assert low["parameters"] == {"index": "SP500", "risk_level": "low", "period": "2y", "holdings": 5,
                                 "include_fundamentals": True, "risk_free_rate_percent": None}
    assert low["weight_cap"] == pytest.approx(max(0.15, 1.5 / 5))


# ---------------------------------------------------------------- PowerPoint
def _deck(data: bytes):
    return Presentation(io.BytesIO(data))


def _text(slide):
    out = []
    for sh in slide.shapes:
        if sh.has_text_frame:
            out.append(sh.text_frame.text)
        if getattr(sh, "has_table", False) and sh.has_table:
            out.extend(c.text for row in sh.table.rows for c in row.cells)
    return "\n".join(out)


def test_executive_summary_deck(low):
    prs = _deck(rp.build_executive_summary(low))
    slides = list(prs.slides)
    assert len(slides) == 10
    titles = [_text(s).split("\n")[0] for s in slides[1:]]
    assert titles[:3] == ["The recommendation at a glance", "Why this portfolio", "What we hold, and why"]
    assert any(t.startswith("What $10,000 could become") for t in titles)
    every = "\n".join(_text(s) for s in slides)
    for h in low["holdings"]:
        assert h["symbol"] in every
    assert low["why"]["reasons"][0]["text"] in every
    assert "Not financial advice" in every or "not financial advice" in every
    charts = sum(1 for s in slides for sh in s.shapes if sh.has_chart)
    assert charts >= 6                                   # funnel, weights, sectors, back-test, stress, projections
    assert all(s.has_notes_slide and s.notes_slide.notes_text_frame.text.strip() for s in slides)
    w, h = prs.slide_width, prs.slide_height
    for s in slides:                                     # nothing placed off the slide
        for sh in s.shapes:
            assert sh.left >= 0 and sh.top >= 0 and sh.left + sh.width <= w + 10 and sh.top + sh.height <= h + 10


def test_deck_pages_long_holding_lists_and_handles_missing_sectors(low):
    many = dict(low)
    many["holdings"] = [dict(low["holdings"][i % len(low["holdings"])], symbol=f"S{i}") for i in range(20)]
    many["risk_assessment"] = dict(low["risk_assessment"], sector_weights={"Unclassified": 1.0})
    prs = _deck(rp.build_executive_summary(many))
    titles = [_text(s) for s in prs.slides]
    assert sum("What we hold, and why" in t for t in titles) == 2
    assert any("Sector data was not fetched" in t for t in titles)


def test_deck_rejects_non_results_and_names_files_safely(low):
    with pytest.raises(ValueError):
        rp.build_executive_summary({"error": "x"})
    name = rp.report_filename({"index": "../FTSE100", "risk_level": "low"})
    assert name.startswith("portfolio____ftse100_low_") and name.endswith(".pptx") and "/" not in name


# ---------------------------------------------------------------- the "why" never contradicts the data
class _P:  # minimal RiskProfile stand-in
    def __init__(self, key="low", weighting="inverse_volatility", target=(0, 0.95), vq=0.5,
                 rank_by=(("sortino_ratio", False),)):
        self.key, self.weighting, self.target_beta, self.max_vol_quantile, self.rank_by = key, weighting, target, vq, rank_by


def _why(weights, *, profile=None, port=None, frame=None, R=None, sectors=None, ranked=None, fund=False, **kw):
    syms = list(weights)
    frame = frame if frame is not None else pd.DataFrame(
        {"beta": 0.6, "annualized_volatility": 0.2, "annualized_return": 0.1, "sortino_ratio": 1.0,
         "pe_ratio": np.nan, "piotroski_f_score": np.nan}, index=syms)
    rng = np.random.default_rng(0)
    R = R if R is not None else pd.DataFrame(rng.normal(0, 0.01, (200, len(syms))), columns=syms)
    return pi.rationale(profile=profile or _P(), index_name="X", period="2y", chosen=syms,
                        weights=pd.Series(weights), frame=frame, eligible_ranked=ranked or syms, R=R,
                        port=port or {"beta": 0.6, "sharpe_ratio": 1.0, "max_drawdown": -0.1,
                                      "average_pairwise_correlation": 0.1},
                        bench={"beta": 1.0, "sharpe_ratio": 0.5, "max_drawdown": -0.2},
                        coverage={"with_sufficient_history": 50, "positive_returns": 30, "in_beta_band": 10,
                                  "eligible": 8, "fundamentals_checked": 0},
                        fundamentals_checked=fund, sectors=sectors or {}, **kw)


def test_weight_reason_compares_with_equal_weight():
    w = {"A": 0.30, "B": 0.20, "C": 0.20, "D": 0.15, "E": 0.15}      # equal weight = 20%
    h = _why(w)["holdings"]
    assert "above the 20.0% equal weight: less volatile" in h["A"]
    assert "about equal weight" in h["B"]
    assert "below the 20.0% equal weight: more volatile" in h["D"]
    hs = _why(w, profile=_P("high", "sharpe", (1.1, 9.9), None, (("annualized_return", False),)))["holdings"]
    assert "lower Sharpe ratio than the average holding" in hs["E"] and "higher Sharpe" in hs["A"]
    assert "capped at 30%" in _why(w, weight_cap=0.30)["holdings"]["A"]


def test_rank_is_on_the_stated_metric():
    f = pd.DataFrame({"beta": 0.6, "annualized_volatility": 0.2, "annualized_return": 0.1,
                      "sortino_ratio": [2.0, 1.0, 0.5], "pe_ratio": np.nan, "piotroski_f_score": np.nan},
                     index=["HI", "MID", "LO"])
    h = _why({"MID": 0.4, "HI": 0.3, "LO": 0.3}, frame=f, ranked=["HI", "MID", "LO"])["holdings"]
    assert "Sortino ratio 2.00 ranks #1 of 3" in h["HI"] and "Sortino ratio 1.00 ranks #2 of 3" in h["MID"]


def test_out_of_band_beta_is_a_caveat_not_a_match():
    r = _why({"A": 0.5, "B": 0.5}, port={"beta": 1.3, "sharpe_ratio": 1.0, "max_drawdown": -0.1})
    titles = [x["title"] for x in r["reasons"]]
    assert "Matches the risk appetite" not in titles and "Outside the target risk range" in titles


def test_concentration_is_not_called_diversified():
    one = _why({"A": 1.0}, sectors={"A": "Energy"})["reasons"]
    d = next(x for x in one if x["title"] in ("Diversified", "Concentrated"))
    assert d["title"] == "Concentrated" and d["text"].startswith("1 holding,") and "1 sector" in d["text"]
    many = {s: 0.1 for s in "ABCDEFGHIJ"}
    hi_corr = _why(many, port={"beta": 0.6, "sharpe_ratio": 1, "max_drawdown": -0.1, "average_pairwise_correlation": 0.8})
    assert any(x["title"] == "Concentrated" for x in hi_corr["reasons"])
    ok = _why(many, sectors={s: ("Energy" if s < "F" else "Tech") for s in many})
    assert any(x["title"] == "Diversified" and "2 sectors" in x["text"] for x in ok["reasons"])


def test_fundamentals_claim_only_when_true():
    syms = list("ABCD")
    f = pd.DataFrame({"beta": 0.6, "annualized_volatility": 0.2, "annualized_return": 0.1, "sortino_ratio": 1.0,
                      "pe_ratio": 10.0, "piotroski_f_score": [3, 2, 4, 8]}, index=syms)
    titles = [x["title"] for x in _why({s: 0.25 for s in syms}, frame=f, fund=True)["reasons"]]
    assert "Mixed fundamentals" in titles and "Financially healthy companies" not in titles
    f["piotroski_f_score"] = [np.nan, np.nan, 6, 7]                  # unknowns don't count against
    r = _why({s: 0.25 for s in syms}, frame=f, fund=True)["reasons"]
    assert any(x["title"] == "Financially healthy companies" and "2 of the 2 holdings" in x["text"] for x in r)


def test_high_profile_funnel_has_no_volatility_step():
    r = _why({"A": 0.5, "B": 0.5}, profile=_P("high", "sharpe", (0, 9.9), None, (("annualized_return", False),)))
    funnel = next(x["text"] for x in r["reasons"] if x["title"] == "Systematic selection")
    assert "volatility cap" not in funnel and "chosen by annual return" in funnel


def test_concentration_raises_the_overall_rating():
    rng = np.random.default_rng(3)
    calm = pd.Series(rng.normal(0, 0.003, 400), index=pd.bdate_range("2024-01-01", periods=400))
    ra = pi.risk_assessment(port_r=calm, bench_r=calm, weights=pd.Series({"A": 1.0}),
                            port={"beta": 0.3, "annualized_volatility": 0.05, "max_drawdown": -0.03},
                            bench={"annualized_volatility": 0.05, "max_drawdown": -0.03}, sectors={"A": "Energy"},
                            index_name="X", profile_key="low")
    assert ra["overall_rating"] == "High"


def test_monthly_var_ignores_in_sample_drift():
    idx = pd.bdate_range("2024-01-01", periods=500)
    up = pd.Series(np.random.default_rng(2).normal(0.004, 0.01, 500), index=idx)   # +100%/yr drift
    ra = pi.risk_assessment(port_r=up, bench_r=up, weights=pd.Series({"A": .5, "B": .5}),
                            port={"beta": 1, "annualized_volatility": .16, "max_drawdown": -.1},
                            bench={"annualized_volatility": .16, "max_drawdown": -.1}, sectors={},
                            index_name="X", profile_key="medium")
    m = next(x for x in ra["metrics"] if x["metric"] == "1-month VaR (95%)")
    assert m["portfolio"] == pytest.approx(1.6449 * up.std() * math.sqrt(21), abs=1e-3) and m["portfolio"] > 0.05


def test_projection_edge_cases():
    pj = pi.projections(beta_p=-30, vol_p=0.0, vol_b=0.0, rf=0.0, hist_return_p=None, index_key="SP500")
    assert pj["horizons"][0]["portfolio"]["probability_of_loss"] == 1.0         # no crash on mu <= -100%


def test_deck_date_axis_and_cap(low):
    from lxml import etree
    prs = _deck(rp.build_executive_summary(low))
    chart = next(sh.chart for s in prs.slides for sh in s.shapes if sh.has_chart and sh.name == "Back-test chart")
    ax = chart._chartSpace.find(".//{http://schemas.openxmlformats.org/drawingml/2006/chart}dateAx")
    tags = [etree.QName(e).localname for e in ax]
    assert tags.index("lblOffset") < tags.index("baseTimeUnit") < tags.index("majorUnit") < tags.index("majorTimeUnit")
    days = (pd.Timestamp(low["equity_curve"][-1]["date"]) - pd.Timestamp(low["equity_curve"][0]["date"])).days
    unit = int(ax.find("{http://schemas.openxmlformats.org/drawingml/2006/chart}majorUnit").get("val"))
    assert 4 <= days / 30.4 / unit <= 9                                      # about six labels
    every = "\n".join(_text(s) for s in prs.slides)
    assert f"capped at {low['weight_cap'] * 100:.0f}%" in every
