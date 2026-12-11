# portfolio_insights.py
"""
Explanations and forward-looking analysis for a risk-level portfolio:

* ``rationale``      — WHY: a headline, portfolio-level reasons and one reason per holding,
                       generated from the same numbers the selection used (no LLM).
* ``risk_assessment``— volatility, beta, drawdown, Value-at-Risk, concentration, sector mix,
                       market stress scenarios and the key risks, each rated Low/Moderate/High.
* ``projections``    — CAPM-based expected return and a log-normal range of outcomes
                       (5th–95th percentile) over 1, 3 and 5 years, vs the index.

Used by recommend_portfolio (so the agent, the web client and the PowerPoint
executive summary all show identical figures). All rates are DECIMALS.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .config import env_float
from .market_data import TRADING_DAYS

Z = {5: -1.6449, 25: -0.6745, 50: 0.0, 75: 0.6745, 95: 1.6449}
CURRENCY = {"FTSE100": "£"}


def _pct(x: Optional[float], dp: int = 1) -> str:
    return "—" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.{dp}f}%"


def _ncdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


# -----------------------------------------------------------------------------
# WHY
# -----------------------------------------------------------------------------
def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def rationale(*, profile, index_name: str, period: str, chosen: List[str], weights: pd.Series,
              frame: pd.DataFrame, eligible_ranked: List[str], R: pd.DataFrame,
              port: Dict[str, Any], bench: Dict[str, Any], coverage: Dict[str, int],
              fundamentals_checked: bool, sectors: Dict[str, Optional[str]],
              weight_cap: float = 0.15, max_avg_corr: float = 0.4) -> Dict[str, Any]:
    """
    Reasons are only stated when the numbers support them: a claim that the data contradicts
    becomes a plainly-worded caveat instead (e.g. beta outside the target range, concentration).
    `eligible_ranked` must be ordered by the profile's ranking metric alone.
    """
    uni = frame
    n = len(chosen)
    med_vol = float(uni["annualized_volatility"].median())
    med_beta = float(uni["beta"].median())
    n_elig = len(eligible_ranked)
    rank = {s: i + 1 for i, s in enumerate(eligible_ranked)}
    corr = R.corr() if n > 1 else None
    rank_metric = profile.rank_by[0][0]
    rank_name = {"sortino_ratio": "Sortino ratio", "sharpe_ratio": "Sharpe ratio",
                 "annualized_return": "annual return"}[rank_metric]
    w = weights.astype(float)
    equal = 1 / n if n else 0.0

    def weight_reason(s: str) -> str:
        wt = float(w[s])
        if profile.weighting == "equal":
            return "equal weight"
        capped = wt >= weight_cap - 1e-4
        rel = "above" if wt > equal * 1.03 else "below" if wt < equal * 0.97 else "about"
        basis = {"inverse_volatility": ("less volatile", "more volatile"),
                 "sharpe": ("higher Sharpe ratio", "lower Sharpe ratio")}[profile.weighting]
        if rel == "about":
            text = "about equal weight"
        else:
            text = (f"{rel} the {_pct(equal)} equal weight: "
                    f"{basis[0] if rel == 'above' else basis[1]} than the average holding")
        return text + (f", capped at {_pct(weight_cap, 0)}" if capped and rel == "above" else "")

    def holding_reason(s: str) -> str:
        m = uni.loc[s]
        b, v, r = float(m["beta"]), float(m["annualized_volatility"]), float(m["annualized_return"])
        parts = []
        if profile.key == "low":
            parts.append(f"Defensive beta {b:.2f}; volatility {_pct(v, 0)} vs {_pct(med_vol, 0)} for the median {index_name} stock")
        elif profile.key == "medium":
            parts.append(f"Market-like beta {b:.2f} with a {_pct(r, 0)} annual return")
        else:
            parts.append(f"High beta {b:.2f} (amplifies market moves) with a {_pct(r, 0)} annual return")
        rv = m.get(rank_metric)
        if s in rank and pd.notna(rv):
            if rank_metric == "annualized_return":   # the return is already stated above
                parts.append(f"#{rank[s]} of {n_elig} eligible by annual return")
            else:
                parts.append(f"{rank_name} {float(rv):.2f} ranks #{rank[s]} of {n_elig} eligible")
        pe, fs = m.get("pe_ratio"), m.get("piotroski_f_score")
        if fundamentals_checked and pd.notna(pe) and pd.notna(fs):
            parts.append(f"P/E {float(pe):.1f}, F-Score {int(fs)}/9")
        if corr is not None:
            c = float(corr.loc[s, [x for x in chosen if x != s]].mean())
            if c < 0.3:
                parts.append(f"low correlation ({c:.2f}) with the other holdings")
        parts.append(f"{_pct(float(w[s]))} weight ({weight_reason(s)})")
        return "; ".join(parts) + "."

    pb, bb = port.get("beta"), bench.get("beta") or 1.0
    ps, bs = port.get("sharpe_ratio"), bench.get("sharpe_ratio")
    reasons: List[Dict[str, str]] = []
    if pb is not None:
        lo, hi = profile.target_beta
        move = f"Portfolio beta {pb:.2f} vs {bb:.2f} for the {index_name}: it tends to move about {pb * 100:.0f}% as much as the index"
        if lo <= pb <= hi:
            fit = {"low": "consistent with a low-risk mandate", "medium": "close to the market, as a medium-risk mandate intends",
                   "high": "deliberately above the market, as a high-risk mandate intends"}[profile.key]
            reasons.append({"title": "Matches the risk appetite", "text": f"{move} — {fit}."})
        else:
            reasons.append({"title": "Outside the target risk range",
                            "text": f"{move}, outside the {lo:.2f}–{min(hi, 3):.2f} target for {profile.key} risk; "
                                    "treat the risk level with caution."})
    if ps is not None and bs is not None:
        better = ps > bs
        reasons.append({"title": "Better return for the risk taken" if better else "Risk-adjusted return",
                        "text": f"Sharpe ratio {ps:.2f} vs {bs:.2f} for the index over {period}"
                                + (" — more return per unit of volatility." if better else
                                   " — below the index over this period; the case rests on the other factors.")})
    pdd, bdd = port.get("max_drawdown"), bench.get("max_drawdown")
    if pdd is not None and bdd is not None:
        reasons.append({"title": "Downside" + (" protection" if pdd > bdd else " exposure"),
                        "text": f"Worst peak-to-trough fall {_pct(pdd)} vs {_pct(bdd)} for the index."})

    eff_n = 1 / float((w ** 2).sum()) if n else 0.0
    avg_c = port.get("average_pairwise_correlation")
    n_sect = len({x for x in (sectors.get(s) for s in chosen) if x})
    facts = (f"{_plural(n, 'holding')}, largest position {_pct(float(w.max()) if n else None)}, "
             f"{eff_n:.1f} effective holdings"
             + (f", average pairwise correlation {avg_c:.2f}" if avg_c is not None else "")
             + (f", {_plural(n_sect, 'sector')}" if n_sect else ""))
    concentrated = n < 5 or eff_n < 5 or (avg_c is not None and avg_c > max_avg_corr + 0.1) or n_sect == 1
    reasons.append({"title": "Concentrated" if concentrated else "Diversified",
                    "text": facts + (" — fewer, more similar holdings than a diversified portfolio would have."
                                     if concentrated else ".")})

    if fundamentals_checked:
        known = [s for s in chosen if pd.notna(uni.loc[s].get("piotroski_f_score"))]
        healthy = sum(1 for s in known if float(uni.loc[s]["piotroski_f_score"]) >= 5)
        if known and healthy * 2 >= len(known):
            reasons.append({"title": "Financially healthy companies",
                            "text": f"{healthy} of the {_plural(len(known), 'holding')} with fundamentals data have a "
                                    "Piotroski F-Score of 5 or more (profitability, leverage and efficiency checks)."})
        elif known:
            reasons.append({"title": "Mixed fundamentals",
                            "text": f"Only {healthy} of the {_plural(len(known), 'holding')} with fundamentals data "
                                    "have a Piotroski F-Score of 5 or more; the selection rests on price behaviour."})

    steps = [f"Screened {coverage['with_sufficient_history']} {index_name} constituents",
             f"{coverage.get('positive_returns', '?')} with positive risk-adjusted returns",
             f"{coverage['in_beta_band']} in the {profile.key}-risk beta band"]
    if profile.max_vol_quantile is not None:
        steps.append(f"{coverage['eligible']} below the volatility cap")
    steps.append(f"{n} chosen by {rank_name}"
                 + (" (healthy fundamentals first)" if fundamentals_checked else "")
                 + " and low correlation")
    reasons.append({"title": "Systematic selection", "text": " → ".join(steps) + "."})
    headline = (f"A {n}-stock {profile.key}-risk portfolio from the {index_name}: "
                f"beta {pb:.2f}, {_pct(port.get('annualized_volatility'))} volatility"
                + (f", Sharpe {ps:.2f} vs {bs:.2f} for the index" if ps is not None and bs is not None else "")
                + f" over the last {period}.") if pb is not None else f"A {n}-stock portfolio from the {index_name}."
    return {"headline": headline, "reasons": reasons,
            "holdings": {s: holding_reason(s) for s in chosen},
            "context": {"median_volatility": round(med_vol, 4), "median_beta": round(med_beta, 3)}}


# -----------------------------------------------------------------------------
# Risk assessment
# -----------------------------------------------------------------------------
def _rate(value: Optional[float], low: float, high: float, higher_is_riskier: bool = True) -> str:
    if value is None:
        return "n/a"
    v = value if higher_is_riskier else -value
    lo, hi = (low, high) if higher_is_riskier else (-low, -high)
    return "Low" if v < lo else "High" if v > hi else "Moderate"


def risk_assessment(*, port_r: pd.Series, bench_r: pd.Series, weights: pd.Series, port: Dict[str, Any],
                    bench: Dict[str, Any], sectors: Dict[str, Optional[str]], index_name: str,
                    profile_key: str) -> Dict[str, Any]:
    r = port_r.dropna()
    w = weights.astype(float)
    var95_d = float(-np.percentile(r, 5)) if len(r) > 20 else None
    tail = r[r <= np.percentile(r, 5)] if len(r) > 20 else pd.Series(dtype=float)
    cvar95_d = float(-tail.mean()) if len(tail) else None
    # Short-horizon VaR assumes zero mean: the in-sample drift is not a forecast.
    sd_m = float(r.std(ddof=1) * math.sqrt(21))
    var95_m = -Z[5] * sd_m
    monthly = (1 + r).resample("ME").prod() - 1
    worst_m = float(monthly.min()) if len(monthly) else None
    eff_n = 1 / float((w ** 2).sum())
    top3 = float(w.sort_values(ascending=False).head(3).sum())
    sec_w: Dict[str, float] = {}
    for s, x in w.items():
        sec_w[sectors.get(s) or "Unclassified"] = sec_w.get(sectors.get(s) or "Unclassified", 0.0) + float(x)
    sec_w = dict(sorted(sec_w.items(), key=lambda kv: -kv[1]))
    known = {k: v for k, v in sec_w.items() if k != "Unclassified"}
    top_sector, top_sector_w = (next(iter(known.items())) if known else (None, None))

    beta = port.get("beta")
    metrics = [
        {"metric": "Volatility (annualised)", "portfolio": port.get("annualized_volatility"),
         "benchmark": bench.get("annualized_volatility"), "format": "pct",
         "rating": _rate(port.get("annualized_volatility"), 0.15, 0.25)},
        {"metric": "Beta vs index", "portfolio": beta, "benchmark": 1.0, "format": "num",
         "rating": _rate(beta, 0.9, 1.2)},
        {"metric": "Maximum drawdown", "portfolio": port.get("max_drawdown"),
         "benchmark": bench.get("max_drawdown"), "format": "pct",
         "rating": _rate(port.get("max_drawdown"), -0.15, -0.30, higher_is_riskier=False)},
        {"metric": "1-day VaR (95%, historical)", "portfolio": var95_d,
         "benchmark": float(-np.percentile(bench_r.dropna(), 5)) if bench_r.dropna().size > 20 else None,
         "format": "pct", "rating": _rate(var95_d, 0.015, 0.025)},
        {"metric": "1-month VaR (95%)", "portfolio": var95_m, "benchmark": None, "format": "pct",
         "rating": _rate(var95_m, 0.06, 0.10)},
        {"metric": "Worst calendar month", "portfolio": worst_m, "benchmark": None, "format": "pct",
         "rating": _rate(worst_m, -0.06, -0.12, higher_is_riskier=False)},
        {"metric": "Largest 3 positions", "portfolio": top3, "benchmark": None, "format": "pct",
         "rating": _rate(top3, 0.35, 0.5)},
        {"metric": "Effective number of holdings", "portfolio": round(eff_n, 1), "benchmark": None,
         "format": "num", "rating": _rate(eff_n, 10, 6, higher_is_riskier=False)},
    ]
    if top_sector:
        metrics.append({"metric": f"Largest sector ({top_sector})", "portfolio": top_sector_w, "benchmark": None,
                        "format": "pct", "rating": _rate(top_sector_w, 0.3, 0.45)})
    score = {"Low": 0, "Moderate": 1, "High": 2}
    rated = [score[m["rating"]] for m in metrics if m["rating"] in score]
    avg = sum(rated) / len(rated) if rated else 1
    overall = "Low" if avg < 0.6 else "High" if avg > 1.3 else "Moderate"
    conc = [m["rating"] for m in metrics if m["metric"].startswith(("Largest", "Effective"))]
    if conc.count("High") >= 2:
        overall = "High"          # concentration risk is not offset by calm price history
    elif "High" in conc and overall == "Low":
        overall = "Moderate"

    stress = [{"market_move": mv, "portfolio_move": round(mv * beta, 4) if beta is not None else None}
              for mv in (-0.10, -0.20, -0.30)]
    key_risks: List[str] = []
    if beta is not None:
        key_risks.append(f"Market risk: with beta {beta:.2f}, a 20% fall in the {index_name} implies roughly "
                         f"{_pct(-0.2 * beta, 0)} for the portfolio (beta-based estimate; real falls can be worse).")
    if top_sector and top_sector_w and top_sector_w >= 0.3:
        key_risks.append(f"Sector concentration: {_pct(top_sector_w, 0)} in {top_sector} — exposed to sector-specific shocks.")
    if top3 >= 0.35:
        key_risks.append(f"Position concentration: the three largest holdings are {_pct(top3, 0)} of the portfolio.")
    if cvar95_d is not None:
        key_risks.append(f"Tail risk: on the worst 5% of days the average loss was {_pct(cvar95_d, 2)} (expected shortfall).")
    if profile_key == "high":
        key_risks.append("High-beta stocks tend to fall furthest in sell-offs and recover unevenly; size the position accordingly.")
    if profile_key == "low":
        key_risks.append("Defensive stocks can lag strongly rising markets; the trade-off is smaller drawdowns.")
    key_risks.append("Model risk: statistics are estimated from past prices; the back-test is in-sample and costs are ignored.")
    for m in metrics:
        if isinstance(m["portfolio"], float):
            m["portfolio"] = round(m["portfolio"], 4)
        if isinstance(m["benchmark"], float):
            m["benchmark"] = round(m["benchmark"], 4)
    return {"overall_rating": overall, "metrics": metrics, "stress_tests": stress,
            "sector_weights": {k: round(v, 4) for k, v in sec_w.items()}, "key_risks": key_risks}


# -----------------------------------------------------------------------------
# Projections
# -----------------------------------------------------------------------------
def projections(*, beta_p: Optional[float], vol_p: Optional[float], vol_b: Optional[float], rf: float,
                hist_return_p: Optional[float], index_key: str, start_value: float = 10_000.0) -> Dict[str, Any]:
    """
    Expected return from CAPM (rf + beta x equity risk premium), NOT from the in-sample
    back-test, plus a log-normal outcome range using each portfolio's historical volatility.
    """
    erp = env_float("EQUITY_RISK_PREMIUM", 0.05)
    if beta_p is None or vol_p is None:
        return {}
    exp_p, exp_b = rf + beta_p * erp, rf + erp
    vol_b = vol_b if vol_b is not None else vol_p

    def outcomes(mu: float, sigma: float, years: int) -> Dict[str, Any]:
        m = math.log(max(1 + mu, 1e-6)) - 0.5 * sigma ** 2   # log drift so the MEAN growth is (1+mu)^t
        loc, scale = m * years, sigma * math.sqrt(years)
        pct = {f"p{k}": round(start_value * math.exp(loc + z * scale), 0) for k, z in Z.items()}
        p_loss = _ncdf(-loc / scale) if scale else (1.0 if loc < 0 else 0.0)
        return {**pct, "probability_of_loss": round(p_loss, 3)}

    horizons = [1, 3, 5]
    table = [{"years": y, "portfolio": outcomes(exp_p, vol_p, y), "benchmark": outcomes(exp_b, vol_b, y)}
             for y in horizons]
    fan = [{"year": y, **{k: v for k, v in outcomes(exp_p, vol_p, y).items() if k != "probability_of_loss"},
            "benchmark_p50": outcomes(exp_b, vol_b, y)["p50"]} if y else
           {"year": 0, "p5": start_value, "p25": start_value, "p50": start_value, "p75": start_value,
            "p95": start_value, "benchmark_p50": start_value} for y in range(0, 6)]
    return {
        "currency": CURRENCY.get(index_key, "$"), "start_value": start_value,
        "expected_return": round(exp_p, 4), "benchmark_expected_return": round(exp_b, 4),
        "historical_return": None if hist_return_p is None else round(hist_return_p, 4),
        "volatility": round(vol_p, 4), "equity_risk_premium": erp, "risk_free_rate": round(rf, 4),
        "horizons": table, "fan": fan,
        "method": (f"Expected return = risk-free {_pct(rf, 2)} + beta {beta_p:.2f} × equity risk premium "
                   f"{_pct(erp, 1)} (CAPM). Outcome ranges assume log-normal returns with the portfolio's "
                   f"historical volatility {_pct(vol_p)}; 5th–95th percentiles shown. The in-sample "
                   f"historical return ({_pct(hist_return_p)}) is deliberately NOT used to project."),
    }
