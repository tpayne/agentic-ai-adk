# portfolio_analysis.py
"""
Analyse a portfolio the USER supplies (symbols + weights), with the same statistics, risk
assessment, projections and back-test as the generated portfolios.

It describes the portfolio; it does not tell anyone what to buy or sell. Weights are
normalised to 100%; the back-test holds those weights (rebalanced daily, no costs) over the
look-back, which is a description of the past, not a forecast.
"""
from __future__ import annotations

import math
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Union

import pandas as pd

from .config import env_int, get_logger
from .index_symbols import INDEXES, resolve_index_key
from .market_data import check_period, close_frame, downsample, norm_symbol, tool_guard
from . import portfolio_insights as insights

logger = get_logger("portfolio_analysis")

MAX_HOLDINGS = 30
MAX_HOLDINGS_CHARS = 2000
_SYMBOL_RE = re.compile(r"^\^?[A-Z0-9][A-Z0-9.\-=]{0,14}$")


def parse_holdings(holdings: Union[str, List[Any], Dict[str, Any]]) -> Dict[str, float]:
    """
    Accepts "AAPL 30, MSFT 20, BP.L 10" / "AAPL:30%,MSFT:20", a {symbol: weight} dict, or a list of
    {"symbol", "weight"} dicts / [symbol, weight] pairs / bare symbols (equal weight).
    Returns {SYMBOL: weight} normalised to sum to 1. Raises ValueError with a user-facing message.
    """
    pairs: List[tuple] = []
    if isinstance(holdings, str):
        if len(holdings) > MAX_HOLDINGS_CHARS:
            raise ValueError(f"Holdings text is too long (at most {MAX_HOLDINGS_CHARS} characters).")
        for part in re.split(r"[,;\n]+", holdings):
            part = part.strip()
            if not part:
                continue
            # "SYM 30", "SYM:30%", "SYM=30" — split at the last separator (linear time, no backtracking).
            m = re.fullmatch(r"(\S+?)(?:\s*[:=]\s*|\s+)(-?\d+(?:\.\d+)?)\s*%?", part)
            pairs.append((m.group(1), m.group(2)) if m else (part, None))
    elif isinstance(holdings, dict):
        pairs = list(holdings.items())
    elif isinstance(holdings, (list, tuple)):
        for h in holdings:
            if isinstance(h, dict):
                pairs.append((h.get("symbol"), h.get("weight")))
            elif isinstance(h, (list, tuple)) and len(h) == 2:
                pairs.append((h[0], h[1]))
            else:
                pairs.append((h, None))
    else:
        raise ValueError("Give holdings as 'AAPL 30, MSFT 20' or a list of {symbol, weight}.")

    out: Dict[str, float] = {}
    no_weight = []
    for sym, w in pairs:
        s = norm_symbol(str(sym or "").strip())
        if not _SYMBOL_RE.match(s):
            shown = str(sym).strip()
            raise ValueError(f"'{shown[:24] + '…' if len(shown) > 24 else shown}' is not a valid ticker symbol.")
        if w is None or w == "":
            no_weight.append(s)
            continue
        try:
            w = float(w)
        except (TypeError, ValueError):
            raise ValueError(f"The weight for {s} must be a number.") from None
        if not math.isfinite(w):
            raise ValueError(f"The weight for {s} must be a number.")
        if w < 0:
            raise ValueError("Weights must be positive (short positions aren't supported).")
        out[s] = out.get(s, 0.0) + w
    if no_weight and out:
        raise ValueError("Give a weight for every holding, or for none (equal weights).")
    for s in no_weight:
        out[s] = 1.0
    out = {s: w for s, w in out.items() if w > 0}
    if len(out) < 2:
        raise ValueError("Give at least 2 holdings.")
    if len(out) > MAX_HOLDINGS:
        raise ValueError(f"At most {MAX_HOLDINGS} holdings.")
    total = sum(out.values())
    return {s: w / total for s, w in out.items()}


def _default_benchmark(symbols: List[str]) -> str:
    """FTSE 100 if most holdings are London listings, else the S&P 500."""
    london = sum(s.endswith(".L") for s in symbols)
    return "FTSE100" if london > len(symbols) / 2 else "SP500"


@tool_guard
def analyse_portfolio(holdings: Union[str, List[Any], Dict[str, Any]], benchmark: str = "auto",
                      period: str = "2y", curve_points: int = 120) -> Dict[str, Any]:
    """
    Analyse the user's OWN portfolio: holdings like "AAPL 30, MSFT 20, BP.L 10" (weights in any
    units, normalised to 100%; no weights = equal weight), compared with an index benchmark
    (SP500, NASDAQ100, FTSE100, DOWJONES or 'auto'). Returns per-holding metrics, portfolio vs
    benchmark statistics, a back-test of those weights, risk assessment (VaR, stress tests,
    concentration) and CAPM-based projections. Decimals (0.12 = 12%). Describes, doesn't advise.
    """
    from .portfolio_agent import _perf, _sector, _universe_metrics, METRIC_KEYS, daily_returns, weighted_returns
    from .calculation_agent import get_risk_free_rate

    try:
        weights = parse_holdings(holdings)
    except ValueError as e:
        return {"error": str(e)}
    if (err := check_period(period)):
        return {"error": err}
    syms = list(weights)
    key = _default_benchmark(syms) if (benchmark or "auto").strip().lower() == "auto" else resolve_index_key(benchmark)
    if key is None:
        return {"error": f"Unsupported benchmark '{benchmark}'. Use one of: {', '.join(INDEXES)} or 'auto'."}
    spec = INDEXES[key]
    rfr = get_risk_free_rate("UK" if key == "FTSE100" else "US")
    rf = float(rfr.get("rate_decimal_annual", 0.04))

    close = close_frame(syms + [spec.benchmark], period)
    if spec.benchmark not in close.columns:
        return {"error": f"Could not download the benchmark ({spec.display_name})."}
    metrics, daily = _universe_metrics(close, spec.benchmark, rf)
    missing = [s for s in syms if s not in metrics]
    if len(missing) == len(syms):
        return {"error": "None of the holdings had enough price history for that period "
                         "(check the symbols, e.g. BP.L for London listings)."}
    used = [s for s in syms if s in metrics]
    w = pd.Series({s: weights[s] for s in used})
    dropped_weight = 1.0 - float(w.sum())
    w = w / w.sum()

    R = pd.DataFrame({s: daily[s] for s in used}).sort_index()
    port_r = weighted_returns(R, w)
    bench_r = daily_returns(close[[spec.benchmark]])[spec.benchmark].reindex(port_r.index)
    port_stats, bench_stats = _perf(port_r, bench_r, rf), _perf(bench_r, bench_r, rf)
    start = port_r.index[0] - pd.tseries.offsets.BDay(1)
    eq_p = pd.concat([pd.Series([100.0], index=[start]), 100 * (1 + port_r).cumprod()])
    eq_b = pd.concat([pd.Series([100.0], index=[start]), 100 * (1 + bench_r.fillna(0.0)).cumprod()])
    curve = [{"date": d.strftime("%Y-%m-%d"), "portfolio": round(float(a), 2), "benchmark": round(float(b), 2)}
             for d, a, b in zip(eq_p.index, eq_p.values, eq_b.values)]
    curve = downsample(curve, max(10, min(int(curve_points), 400)))

    n = len(used)
    C = R.corr()
    avg_corr = float((C.values.sum() - n) / (n * (n - 1))) if n > 1 else None
    with ThreadPoolExecutor(max_workers=env_int("PORTFOLIO_FETCH_WORKERS", 6)) as ex:
        sectors = dict(zip(used, ex.map(_sector, used)))
    port_full = {**port_stats, "average_pairwise_correlation": None if avg_corr is None else round(avg_corr, 3)}
    pb = port_stats.get("beta")
    profile_key = "low" if pb is not None and pb < 0.8 else "high" if pb is not None and pb > 1.2 else "medium"
    risk = insights.risk_assessment(port_r=port_r, bench_r=bench_r, weights=w, port=port_full,
                                    bench=bench_stats, sectors=sectors, index_name=spec.display_name,
                                    profile_key=profile_key)
    proj = insights.projections(beta_p=pb, vol_p=port_stats.get("annualized_volatility"),
                                vol_b=bench_stats.get("annualized_volatility"), rf=rf,
                                hist_return_p=port_stats.get("annualized_return"), index_key=key)

    obs: List[str] = []
    if missing:
        obs.append(f"Left out (not enough price history over {period}): {', '.join(missing)} "
                   f"— {dropped_weight:.0%} of the weight; the rest was rescaled to 100%.")
    late = [s for s in used if daily[s].first_valid_index() is not None
            and daily[s].first_valid_index() > port_r.index[0] + pd.Timedelta(days=30)]
    if late:
        obs.append(f"Shorter history: {', '.join(late)} — until each had prices, the other holdings' weights "
                   "were scaled up to 100%.")
    top = w.sort_values(ascending=False)
    if float(top.iloc[0]) > 0.25:
        obs.append(f"{top.index[0]} is {float(top.iloc[0]):.0%} of the portfolio — a large single-stock position.")
    if avg_corr is not None and avg_corr > 0.5:
        obs.append(f"Average pairwise correlation {avg_corr:.2f} is high — the holdings tend to move together.")
    sec_w: Dict[str, float] = {}
    for s in used:
        sec_w[sectors.get(s) or "Unknown"] = sec_w.get(sectors.get(s) or "Unknown", 0.0) + float(w[s])
    big = max(sec_w.items(), key=lambda kv: kv[1])
    if big[0] != "Unknown" and big[1] >= 0.4:
        obs.append(f"{big[1]:.0%} is in one sector ({big[0]}).")
    if not obs:
        obs.append(f"{n} holdings; no single stock above 25%, no sector above 40%.")

    def r2(v, nd=4):
        return None if v is None or pd.isna(v) else round(float(v), nd)

    pr, br = port_stats.get("annualized_return"), bench_stats.get("annualized_return")
    reasons = []
    if pr is not None and br is not None:
        reasons.append({"title": "Return", "text": f"{pr:.1%} a year over {period} vs {br:.1%} for the {spec.display_name} "
                                                   f"(weights held constant, rebalanced daily, no costs)."})
    if pb is not None:
        reasons.append({"title": "Market sensitivity", "text": f"Beta {pb:.2f}: it has moved about {pb * 100:.0f}% as much as the "
                                                               f"{spec.display_name}, so it behaves like a {profile_key}-risk portfolio."})
    if port_stats.get("max_drawdown") is not None:
        reasons.append({"title": "Worst fall", "text": f"The largest peak-to-trough fall was {port_stats['max_drawdown']:.1%} "
                                                       f"(index: {bench_stats.get('max_drawdown', 0):.1%})."})
    if avg_corr is not None:
        reasons.append({"title": "Diversification", "text": f"Average correlation between holdings {avg_corr:.2f} "
                                                             f"({'well' if avg_corr < 0.3 else 'moderately' if avg_corr < 0.5 else 'poorly'} diversified)."})
    rows = [{"symbol": s, "weight": round(float(w[s]), 4), "sector": sectors.get(s),
             **{c: r2(metrics[s].get(c)) for c in METRIC_KEYS}} for s in top.index]
    return {
        "kind": "analysis", "index": key, "display_name": spec.display_name, "benchmark_symbol": spec.benchmark,
        "risk_level": profile_key, "risk_label": "Your portfolio",
        "strategy": f"Your {n} holdings compared with the {spec.display_name} over {period}.",
        "weighting": "your", "period": period,
        "risk_free_rate_decimal": round(rf, 6), "risk_free_source": rfr.get("rate_symbol", "default_0.04"),
        "parameters": {"holdings": {s: round(float(weights[s]), 4) for s in syms}, "benchmark": key, "period": period},
        "why": {"headline": f"Your {n}-stock portfolio behaves like a {profile_key}-risk portfolio "
                            f"relative to the {spec.display_name}.", "reasons": reasons},
        "holdings": rows, "missing": missing,
        "portfolio_stats": port_full, "benchmark_stats": bench_stats,
        "risk_assessment": risk, "projections": proj, "equity_curve": curve,
        "review": {"review_status": "Warning" if missing or len(obs) > 1 else "Accepted", "observations": obs},
        "coverage": {"holdings": len(syms), "analysed": n},
        "notes": ["Back-test holds your current weights over the past period, rebalanced daily, with no costs or taxes — "
                  "a description of the past, not a forecast."],
        "units": "returns/volatility/weights are decimals (0.12 = 12%)",
    }
