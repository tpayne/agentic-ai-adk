# portfolio_agent.py
"""
Portfolio Agent — builds and QA-reviews an index portfolio in ONE tool call.

Why: the previous design asked the LLM to (1) fetch metrics for every index
constituent tool-call-by-tool-call, (2) pass *all* metrics and *all daily
returns* (≈ 100 symbols × 1,260 days) back as arguments to
``generate_recommended_portfolio`` and then (3) bounce the JSON between three
agents for review. That reliably hit model token limits, free-tier RPM limits
and ``max_llm_calls``, and the multi-hop transfers referenced agent names that
did not exist (``Calculation_Agent``), so the flow rarely completed.

``build_index_portfolio`` does the heavy lifting in Python:
  constituents → one batched price download → per-symbol risk/return metrics →
  fundamentals for a short-list only → diversified selection →
  deterministic QA review → compact JSON for the LLM to explain.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union

import numpy as np
import pandas as pd

from google.adk.agents import LlmAgent

from .config import agent_model_name, build_model, env_float, env_int, generate_content_config, get_logger
from .index_symbols import INDEXES, get_index_constituents, resolve_index_key
from .market_data import (TRADING_DAYS, check_period, close_frame, downsample, json_safe, tool_guard)
from . import portfolio_insights as insights
from .review_agent import review_portfolio_recommendation

logger = get_logger("portfolio_agent")

METRIC_KEYS = ["beta", "annualized_return", "annualized_volatility", "sharpe_ratio",
               "sortino_ratio", "treynor_ratio", "pe_ratio", "piotroski_f_score"]


def _bucket_size() -> int:
    return env_int("PORTFOLIO_BUCKET_SIZE", 10)


# -----------------------------------------------------------------------------
# Selection logic (pure function; unit-tested)
# -----------------------------------------------------------------------------
def _correlation_matrix(returns: Dict[str, Union[pd.Series, List[float]]], symbols: List[str],
                        min_len: int) -> Optional[pd.DataFrame]:
    """
    Absolute return-correlation matrix for `symbols`, or None if there is too little data.

    Date-indexed pd.Series (what build_index_portfolio passes) are aligned by
    DATE, so a symbol with a trading gap (e.g. an LSE suspension) is not shifted
    a day against the others. Plain lists (the legacy contract) can only be
    aligned by position on their common trailing window.
    """
    if len(symbols) < 2:
        return None
    if all(isinstance(returns[s], pd.Series) for s in symbols):
        R = pd.DataFrame({s: returns[s] for s in symbols})
        if R.dropna().shape[0] <= min_len:
            return None
        return R.corr(min_periods=min_len + 1).abs()
    n = min(len(returns[s]) for s in symbols)
    if n <= min_len:
        return None
    return pd.DataFrame({s: list(returns[s])[-n:] for s in symbols}).corr().abs()


def _diversified_pick(pool: List[str], C: Optional[pd.DataFrame], k: int, max_avg: float,
                      existing: List[str] = ()) -> List[str]:
    """
    Walk `pool` (best first) adding symbols whose average absolute correlation with
    those already chosen (plus `existing`) stays <= max_avg; then back-fill by rank.
    """
    chosen: List[str] = []
    for s in pool:
        if len(chosen) >= k:
            break
        if s in existing:
            continue
        base = [x for x in chosen + list(existing) if C is not None and x in C.index]
        if C is not None and s in C.index and base and float(C.loc[s, base].mean()) > max_avg:
            continue
        chosen.append(s)
    for s in pool:  # deterministic back-fill by rank
        if len(chosen) >= k:
            break
        if s not in chosen and s not in existing:
            chosen.append(s)
    return chosen


def generate_recommended_portfolio(
    exchange_name: str,
    stock_data_results: Dict[str, Any],
    stock_daily_returns: Dict[str, Union[pd.Series, List[float]]],
) -> Dict[str, Any]:
    """
    Compile a portfolio split into two buckets (default 10 each, PORTFOLIO_BUCKET_SIZE):
      - 'high_performer_high_risk'      : beta > BETA_HIGH_MIN (1.2)
      - 'stable_performer_low_mid_risk' : beta < BETA_LOW_MAX (1.0)

    Beta limits are never relaxed (the QA review enforces them). Quality filters
    are applied in tiers so a bucket is not left short just because fundamentals
    were missing for some symbols:
      high: tier1 = sortino & treynor above median; tier2 = any positive risk-adjusted metrics
      low : tier1 = sortino top quartile, P/E < 30, F-Score >= 7;
            tier2 = P/E < 30 or unknown, F-Score >= 5 or unknown; tier3 = positive metrics only
    Within the ranked pool, symbols are added greedily while their average absolute
    return correlation with already-chosen names stays <= MAX_AVG_CORR (0.4),
    then the bucket is back-filled by rank.
    """
    k = _bucket_size()
    hi = env_float("BETA_HIGH_MIN", 1.2)
    lo = env_float("BETA_LOW_MAX", 1.0)
    max_avg = env_float("MAX_AVG_CORR", 0.4)
    min_len = env_int("MIN_RETURNS_LENGTH", 10)

    df = pd.DataFrame.from_dict(stock_data_results, orient="index")
    for col in METRIC_KEYS:
        if col not in df.columns:
            df[col] = np.nan
    df = df[METRIC_KEYS].apply(pd.to_numeric, errors="coerce")
    df["sortino_ratio"] = df["sortino_ratio"].fillna(df["sharpe_ratio"])
    df["treynor_ratio"] = df["treynor_ratio"].fillna(df["sortino_ratio"])
    df = df.dropna(subset=["beta", "sharpe_ratio", "annualized_return"])
    pos = df[(df["sharpe_ratio"] > 0) & (df["sortino_ratio"] > 0) & (df["treynor_ratio"] > 0)]

    rank_hi = ["sortino_ratio", "treynor_ratio", "annualized_return"]
    rank_lo = ["sortino_ratio", "piotroski_f_score", "annualized_return"]

    hp = pos[pos["beta"] > hi]
    high_tiers = [
        hp[(hp["sortino_ratio"] > pos["sortino_ratio"].median()) &
           (hp["treynor_ratio"] > pos["treynor_ratio"].median())],
        hp,
    ]
    lp = pos[pos["beta"] < lo]
    pe_ok = lp["pe_ratio"].isna() | (lp["pe_ratio"] < 30)
    f_ok = lp["piotroski_f_score"].isna() | (lp["piotroski_f_score"] >= 5)
    low_tiers = [
        lp[(lp["sortino_ratio"] > pos["sortino_ratio"].quantile(0.75)) &
           (lp["pe_ratio"] < 30) & (lp["piotroski_f_score"] >= 7)],
        lp[pe_ok & f_ok],
        lp,
    ]

    def ordered(tiers, by):
        seen: List[str] = []
        for t in tiers:
            for s in t.sort_values(by=by, ascending=False, na_position="last").index:
                if s not in seen:
                    seen.append(s)
        return seen

    high_pool, low_pool = ordered(high_tiers, rank_hi), ordered(low_tiers, rank_lo)

    cand = [s for s in high_pool[: 3 * k] + low_pool[: 3 * k] if s in stock_daily_returns]
    C = _correlation_matrix(stock_daily_returns, cand, min_len)

    high_final = _diversified_pick(high_pool, C, k, max_avg)
    low_final = _diversified_pick(low_pool, C, k, max_avg, high_final)

    def tier_of(s, tiers):
        return next((i + 1 for i, t in enumerate(tiers) if s in t.index), None)

    def pack(symbols, tiers):
        out = []
        for s in symbols:
            row = {"symbol": s, **{c: (None if pd.isna(df.loc[s, c]) else round(float(df.loc[s, c]), 4))
                                   for c in METRIC_KEYS}}
            row["selection_tier"] = tier_of(s, tiers)
            out.append(row)
        return out

    portfolio = {
        "high_performer_high_risk": pack(high_final, high_tiers),
        "stable_performer_low_mid_risk": pack(low_final, low_tiers),
    }
    return json_safe({
        "exchange": exchange_name,
        "recommendation_date": pd.Timestamp.now().strftime("%Y-%m-%d"),
        "total_recommendations": len(high_final) + len(low_final),
        "risk_categories": portfolio,
        "selection_parameters": {"bucket_size": k, "beta_high_min": hi, "beta_low_max": lo,
                                 "max_avg_abs_correlation": max_avg,
                                 "correlation_filter_applied": C is not None},
    })


# -----------------------------------------------------------------------------
# Metrics for a universe (batched)
# -----------------------------------------------------------------------------
def daily_returns(close: pd.DataFrame) -> pd.DataFrame:
    """Simple daily returns of a price frame that may mix exchange calendars.

    A symbol has no price on its own market's holidays. Carrying the last price forward means the
    move across the holiday lands on the next trading day instead of being lost: pandas 3's
    pct_change no longer pads, so a single gap would otherwise wipe out the returns either side.
    Before a symbol's first price its returns stay NaN.
    """
    return close.ffill().pct_change()


def weighted_returns(R: pd.DataFrame, w: pd.Series) -> pd.Series:
    """Daily return of fixed weights, rebalanced daily. On days when some holdings have no history
    yet (listed later), the weights of those that do are scaled up to 100% rather than the missing
    ones counting as cash."""
    W = R.notna().mul(w.reindex(R.columns).values, axis=1)
    total = W.sum(axis=1)
    return (R.fillna(0.0) * W).sum(axis=1).div(total.where(total > 0)).dropna()


def _universe_metrics(close: pd.DataFrame, bench: str, rf: float) -> tuple[Dict[str, Dict[str, float]], Dict[str, pd.Series]]:
    rets = daily_returns(close)
    m = rets[bench]
    mu_d = (1 + rf) ** (1 / TRADING_DAYS) - 1
    metrics: Dict[str, Dict[str, float]] = {}
    daily: Dict[str, pd.Series] = {}
    min_obs = env_int("PORTFOLIO_MIN_OBSERVATIONS", 120)
    for s in close.columns:
        if s == bench:
            continue
        pair = pd.concat([rets[s], m], axis=1, keys=["s", "m"]).dropna()
        px = close[s].dropna()
        if len(pair) < min_obs or len(px) < min_obs:
            continue
        var_m = pair["m"].var(ddof=1)
        beta = pair["s"].cov(pair["m"]) / var_m if var_m else np.nan
        years = (px.index[-1] - px.index[0]).days / 365.25
        cagr = (px.iloc[-1] / px.iloc[0]) ** (1 / years) - 1 if years > 0 else np.nan
        r = pair["s"]
        vol = r.std(ddof=1) * np.sqrt(TRADING_DAYS)
        sharpe = (r.mean() * TRADING_DAYS - rf) / vol if vol else np.nan
        dd = np.sqrt(np.mean(np.square(np.minimum(0.0, r - mu_d)))) * np.sqrt(TRADING_DAYS)
        sortino = (r.mean() * TRADING_DAYS - rf) / dd if dd else np.nan
        treynor = (cagr - rf) / beta if beta and beta > 0 else np.nan
        metrics[s] = {"beta": beta, "annualized_return": cagr, "annualized_volatility": vol,
                      "sharpe_ratio": sharpe, "sortino_ratio": sortino, "treynor_ratio": treynor}
        daily[s] = r  # keep the date index so correlations align by date
    return metrics, daily


def _sector(symbol: str) -> Optional[str]:
    from .market_data import ticker_info
    try:
        return ticker_info(symbol).get("sector") or None
    except Exception:  # sector is optional colour, never fatal
        return None


def _fundamentals(symbol: str) -> Dict[str, Optional[float]]:
    # Imported lazily to avoid a circular import at module load.
    from .calculation_agent import calculate_piotroski_f_score, get_pe_ratio

    pe = get_pe_ratio(symbol)
    fs = calculate_piotroski_f_score(symbol)
    return {"pe_ratio": pe.get("price_to_earnings_ratio"), "piotroski_f_score": fs.get("piotroski_f_score")}


def _load_universe(index_name: str, period: str, risk_free_rate_percent: Optional[float]) -> Dict[str, Any]:
    """Constituents -> one batched download -> per-symbol metrics. Returns {'error'} on failure."""
    from .calculation_agent import get_risk_free_rate
    from .market_data import percent_to_decimal

    if (err := check_period(period)):
        return {"error": err}
    key = resolve_index_key(index_name)
    if key is None:
        return {"error": f"Unsupported index '{index_name}'. Supported: {', '.join(INDEXES)}."}
    cons = get_index_constituents(key)
    symbols: List[str] = cons.get("symbols", [])
    if not symbols:
        return {"error": cons.get("error", "No constituents available.")}
    limit = env_int("PORTFOLIO_MAX_SYMBOLS", 520)
    universe = symbols[:limit]
    bench = cons["benchmark_symbol"]

    if risk_free_rate_percent is None:
        rfr = get_risk_free_rate("UK" if key == "FTSE100" else "US")
        rf = float(rfr.get("rate_decimal_annual", 0.04))
        rf_source = rfr.get("rate_symbol", "default_0.04")
    else:
        rf, rf_source = percent_to_decimal(risk_free_rate_percent), "user"

    close = close_frame(universe + [bench], period)
    if bench not in close.columns:
        return {"error": f"Could not download benchmark {bench}."}
    metrics, daily = _universe_metrics(close, bench, rf)
    if not metrics:
        return {"error": "No constituents had sufficient price history for the period."}
    return {"key": key, "symbols": symbols, "universe": universe, "bench": bench, "rf": rf,
            "rf_source": rf_source, "cons": cons, "metrics": metrics, "daily": daily,
            "bench_returns": daily_returns(close[[bench]])[bench].dropna()}


@tool_guard
def build_index_portfolio(index_name: str, period: str = "2y", include_fundamentals: bool = True,
                          risk_free_rate_percent: Optional[float] = None) -> Dict[str, Any]:
    """
    Build and QA-review a diversified 20-stock portfolio (10 high-beta high performers +
    10 low/mid-beta stable performers) from a major index, entirely server-side.

    index_name: SP500, NASDAQ100, FTSE100 or DOWJONES (free text like 'S&P 500' works).
    period: look-back for metrics, e.g. '1y', '2y' (default), '3y', '5y'.
    include_fundamentals: fetch P/E and Piotroski F-Score for the low-risk short-list (slower).
    risk_free_rate_percent: optional, in percent (4.5 = 4.5%); fetched automatically if omitted.
    Returns the portfolio, the QA review result and data-coverage statistics.
    """
    u = _load_universe(index_name, period, risk_free_rate_percent)
    if "error" in u:
        return {"error": u["error"]}
    key, symbols, universe, bench, rf, rf_source, cons = (
        u["key"], u["symbols"], u["universe"], u["bench"], u["rf"], u["rf_source"], u["cons"])
    metrics, daily = u["metrics"], u["daily"]

    fundamentals_checked = 0
    if include_fundamentals:
        hi, lo = env_float("BETA_HIGH_MIN", 1.2), env_float("BETA_LOW_MAX", 1.0)
        n = env_int("PORTFOLIO_FUNDAMENTALS_SHORTLIST", 20)
        mdf = pd.DataFrame.from_dict(metrics, orient="index")
        short = (mdf[(mdf["beta"] < lo) & (mdf["sortino_ratio"] > 0)]
                 .sort_values("sortino_ratio", ascending=False).index[:n].tolist())
        with ThreadPoolExecutor(max_workers=env_int("PORTFOLIO_FETCH_WORKERS", 6)) as ex:
            for s, f in zip(short, ex.map(_fundamentals, short)):
                metrics[s].update(f)
        fundamentals_checked = len(short)

    portfolio = generate_recommended_portfolio(INDEXES[key].display_name, metrics, daily)
    review = review_portfolio_recommendation(portfolio)
    return {
        "index": key, "display_name": INDEXES[key].display_name, "benchmark_symbol": bench,
        "period": period, "risk_free_rate_decimal": round(rf, 6), "risk_free_source": rf_source,
        "constituents_source": cons.get("source"),
        "coverage": {"constituents": len(symbols), "analysed": len(universe),
                     "with_sufficient_history": len(metrics), "fundamentals_checked": fundamentals_checked},
        "portfolio": portfolio,
        "review": {"review_status": review["review_status"], "observations": review["observations"]},
        "units": "returns/volatility are decimals (0.12 = 12%)",
    }


# -----------------------------------------------------------------------------
# Risk-profile recommendations (single weighted portfolio)
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class RiskProfile:
    key: str
    label: str
    summary: str
    beta_min: Optional[float]
    beta_max: Optional[float]
    rank_by: tuple            # (column, ascending) pairs, best first
    weighting: str            # inverse_volatility | equal | sharpe
    max_vol_quantile: Optional[float]   # cap volatility at this universe quantile
    target_beta: tuple        # (min, max) acceptable portfolio beta for the QA check


RISK_PROFILES: Dict[str, RiskProfile] = {p.key: p for p in [
    RiskProfile("low", "Low risk · stable return",
                "Defensive, low-beta and low-volatility stocks with consistent risk-adjusted returns; "
                "weighted towards the least volatile.",
                None, 0.9, (("sortino_ratio", False), ("annualized_volatility", True)),
                "inverse_volatility", 0.5, (0.0, 0.95)),
    RiskProfile("medium", "Medium risk · higher return",
                "Market-like beta with the best Sharpe ratios; equally weighted.",
                0.8, 1.2, (("sharpe_ratio", False), ("annualized_return", False)),
                "equal", 0.8, (0.75, 1.25)),
    RiskProfile("high", "High risk · greater return",
                "High-beta stocks with the strongest returns (positive risk-adjusted); "
                "weighted towards higher Sharpe ratios.",
                1.2, None, (("annualized_return", False), ("sortino_ratio", False)),
                "sharpe", None, (1.1, 9.9)),
]}


def resolve_risk_level(level: str) -> Optional[str]:
    k = str(level or "").strip().lower()
    k = {"lo": "low", "conservative": "low", "defensive": "low", "stable": "low",
         "med": "medium", "moderate": "medium", "balanced": "medium",
         "hi": "high", "aggressive": "high", "growth": "high"}.get(k, k)
    return k if k in RISK_PROFILES else None


def _cap_weights(w: pd.Series, cap: float) -> pd.Series:
    """Normalise to 1 and redistribute anything above `cap` pro-rata to the rest."""
    w = w.clip(lower=0)
    w = w / w.sum() if w.sum() > 0 else pd.Series(1 / len(w), index=w.index)
    if cap * len(w) < 1:          # cap infeasible for this many holdings
        return w
    for _ in range(50):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = float((w[over] - cap).sum())
        w[over] = cap
        under = ~over
        w[under] += excess * w[under] / w[under].sum()
    return w


def _weights(df: pd.DataFrame, scheme: str, cap: float) -> pd.Series:
    if scheme == "inverse_volatility":
        raw = 1 / df["annualized_volatility"].clip(lower=1e-6)
    elif scheme == "sharpe":
        raw = df["sharpe_ratio"].clip(lower=0.05)
    else:
        raw = pd.Series(1.0, index=df.index)
    return _cap_weights(raw.astype(float), cap)


def _perf(r: pd.Series, bench: pd.Series, rf: float) -> Dict[str, Optional[float]]:
    r = r.dropna()
    if len(r) < 2:
        return {}
    # Start the equity curve at 1.0 (the money invested before the first return), so a fall on
    # day one counts as a drawdown; the first return's date is one period after the start.
    eq = pd.concat([pd.Series([1.0]), (1 + r).cumprod().reset_index(drop=True)], ignore_index=True)
    span = (r.index[-1] - r.index[0]).days * len(r) / (len(r) - 1)
    years = max(span / 365.25, 1e-9)
    cagr = float(eq.iloc[-1] ** (1 / years) - 1)
    vol = float(r.std(ddof=1) * np.sqrt(TRADING_DAYS))
    pair = pd.concat([r, bench], axis=1, keys=["p", "b"]).dropna()
    beta = float(pair["p"].cov(pair["b"]) / pair["b"].var()) if len(pair) > 2 and pair["b"].var() else None
    mdd = float((eq / eq.cummax() - 1).min())
    return {"annualized_return": round(cagr, 4), "annualized_volatility": round(vol, 4),
            "sharpe_ratio": round((float(r.mean()) * TRADING_DAYS - rf) / vol, 3) if vol else None,
            "beta": None if beta is None else round(beta, 3), "max_drawdown": round(mdd, 4),
            "total_return": round(float(eq.iloc[-1] - 1), 4)}


def select_risk_portfolio(metrics: Dict[str, Dict[str, float]], daily: Dict[str, pd.Series],
                          profile: RiskProfile, holdings: int) -> Dict[str, Any]:
    """Pure selection step (unit-tested): filter -> rank -> diversify -> weight."""
    max_avg = env_float("MAX_AVG_CORR", 0.4)
    min_len = env_int("MIN_RETURNS_LENGTH", 10)
    cap = env_float("PORTFOLIO_MAX_WEIGHT", 0.15)

    df = pd.DataFrame.from_dict(metrics, orient="index")
    for col in METRIC_KEYS:
        if col not in df.columns:
            df[col] = np.nan
    df = df[METRIC_KEYS].apply(pd.to_numeric, errors="coerce").dropna(
        subset=["beta", "sharpe_ratio", "annualized_return", "annualized_volatility"])
    universe_n = len(df)
    q = df[(df["sharpe_ratio"] > 0) & (df["annualized_return"] > 0)]
    positive = len(q)
    if profile.beta_min is not None:
        q = q[q["beta"] >= profile.beta_min]
    if profile.beta_max is not None:
        q = q[q["beta"] <= profile.beta_max]
    in_band = len(q)
    if profile.max_vol_quantile is not None and len(df):
        q = q[q["annualized_volatility"] <= df["annualized_volatility"].quantile(profile.max_vol_quantile)]

    # Fundamentals (where fetched) are a preference tier, never a hard filter.
    good_fund = (q["pe_ratio"].isna() | (q["pe_ratio"].between(0, 35))) & \
                (q["piotroski_f_score"].isna() | (q["piotroski_f_score"] >= 5))
    cols = [c for c, _ in profile.rank_by]
    asc = [a for _, a in profile.rank_by]
    pool = (q[good_fund].sort_values(cols, ascending=asc).index.tolist() +
            q[~good_fund].sort_values(cols, ascending=asc).index.tolist())
    by_metric = q.sort_values(cols, ascending=asc).index.tolist()   # rank on the stated metric alone

    cand = [s for s in pool[: 3 * holdings] if s in daily]
    C = _correlation_matrix(daily, cand, min_len)
    chosen = _diversified_pick(pool, C, holdings, max_avg)
    # With few holdings a 15% cap is infeasible; allow up to 1.5x equal weight instead.
    eff_cap = max(cap, 1.5 / len(chosen)) if chosen else cap
    w = _weights(df.loc[chosen], profile.weighting, eff_cap) if chosen else pd.Series(dtype=float)
    return {"chosen": chosen, "weights": w, "frame": df, "eligible": len(q), "in_beta_band": in_band,
            "positive": positive, "universe": universe_n, "correlation": C, "ranked": by_metric,
            "fundamentals_preferred": int(good_fund.sum()), "weight_cap": eff_cap}


@tool_guard
def recommend_portfolio(index_name: str, risk_level: str = "medium", period: str = "2y",
                        holdings: int = 12, include_fundamentals: bool = True,
                        risk_free_rate_percent: Optional[float] = None,
                        curve_points: int = 60) -> Dict[str, Any]:
    """
    Recommend ONE weighted portfolio from an index for a risk appetite.

    index_name: SP500, NASDAQ100, FTSE100 or DOWJONES (free text like 'S&P 500' works).
    risk_level: 'low' (low risk / stable return), 'medium' (medium risk / higher return)
      or 'high' (higher risk / greater return).
    period: look-back used for the metrics and the back-test, e.g. '1y', '2y' (default), '3y', '5y'.
    holdings: number of stocks, 5-25 (default 12).
    Returns holdings with weights and metrics, portfolio vs benchmark statistics, a
    back-test equity curve and QA checks. Returns/volatility/weights are decimals.
    """
    key = resolve_risk_level(risk_level)
    if key is None:
        return {"error": "risk_level must be 'low', 'medium' or 'high'."}
    try:
        holdings = int(holdings)
    except (TypeError, ValueError):
        return {"error": "holdings must be a whole number."}
    if not 5 <= holdings <= 25:
        return {"error": "holdings must be between 5 and 25."}
    profile = RISK_PROFILES[key]
    u = _load_universe(index_name, period, risk_free_rate_percent)
    if "error" in u:
        return {"error": u["error"]}
    metrics, daily, rf = u["metrics"], u["daily"], u["rf"]

    fundamentals_checked = 0
    if include_fundamentals:
        pre = select_risk_portfolio(metrics, daily, profile, min(2 * holdings, 40))["chosen"]
        with ThreadPoolExecutor(max_workers=env_int("PORTFOLIO_FETCH_WORKERS", 6)) as ex:
            for s, f in zip(pre, ex.map(_fundamentals, pre)):
                metrics[s].update(f)
        fundamentals_checked = len(pre)

    sel = select_risk_portfolio(metrics, daily, profile, holdings)
    chosen, w, df = sel["chosen"], sel["weights"], sel["frame"]
    if not chosen:
        return {"error": f"No {INDEXES[u['key']].display_name} constituents met the {key}-risk criteria "
                         f"over {period}. Try a longer period or another risk level."}

    R = pd.DataFrame({s: daily[s] for s in chosen}).sort_index()
    port_r = weighted_returns(R, w)
    bench_r = u["bench_returns"].reindex(port_r.index)
    port_stats, bench_stats = _perf(port_r, bench_r, rf), _perf(bench_r, bench_r, rf)
    start = port_r.index[0] - pd.tseries.offsets.BDay(1)   # both curves begin at 100 the day before
    eq_p = pd.concat([pd.Series([100.0], index=[start]), 100 * (1 + port_r).cumprod()])
    eq_b = pd.concat([pd.Series([100.0], index=[start]), 100 * (1 + bench_r.fillna(0.0)).cumprod()])
    curve = [{"date": d.strftime("%Y-%m-%d"), "portfolio": round(float(a), 2), "benchmark": round(float(b), 2)}
             for d, a, b in zip(eq_p.index, eq_p.values, eq_b.values)]
    curve = downsample(curve, max(10, min(int(curve_points), 400)))

    C = R.corr()
    n = len(chosen)
    avg_corr = float((C.values.sum() - n) / (n * (n - 1))) if n > 1 else None

    obs: List[str] = []
    status = "Accepted"
    if n < holdings:
        status = "Warning"
        obs.append(f"Only {n} of the requested {holdings} holdings met the {key}-risk criteria "
                   f"({sel['positive']} constituents had positive risk-adjusted returns, {sel['in_beta_band']} of "
                   f"those were in the beta band and {sel['eligible']} passed all filters).")
    pb = port_stats.get("beta")
    lo, hi = profile.target_beta
    if pb is not None and not lo <= pb <= hi:
        status = "Warning"
        obs.append(f"Portfolio beta {pb:.2f} is outside the {key}-risk target range {lo:.2f}–{hi:.2f}.")
    if avg_corr is not None and avg_corr > env_float("MAX_AVG_CORR", 0.4) + 0.1:
        status = "Warning"
        obs.append(f"Average pairwise correlation {avg_corr:.2f} is high — limited diversification.")
    if float(w.max()) > env_float("PORTFOLIO_MAX_WEIGHT", 0.15) + 1e-6:
        obs.append(f"Largest weight is {float(w.max()):.0%}: with only {n} holdings the "
                   f"{env_float('PORTFOLIO_MAX_WEIGHT', 0.15):.0%} per-stock cap was relaxed to 1.5x equal weight.")
    if not obs:
        obs.append(f"{n} holdings, beta {pb:.2f}, average pairwise correlation {avg_corr:.2f}." if pb is not None
                   and avg_corr is not None else f"{n} holdings.")

    def num(s, c, nd=4):
        v = df.loc[s, c]
        return None if pd.isna(v) else round(float(v), nd)

    sectors: Dict[str, Optional[str]] = {}
    if include_fundamentals:
        with ThreadPoolExecutor(max_workers=env_int("PORTFOLIO_FETCH_WORKERS", 6)) as ex:
            sectors = dict(zip(chosen, ex.map(_sector, chosen)))
    coverage = {"constituents": len(u["symbols"]), "with_sufficient_history": len(metrics),
                "positive_returns": sel["positive"], "in_beta_band": sel["in_beta_band"],
                "eligible": sel["eligible"], "fundamentals_checked": fundamentals_checked}
    port_full = {**port_stats, "average_pairwise_correlation": None if avg_corr is None else round(avg_corr, 3)}
    name = INDEXES[u["key"]].display_name
    why = insights.rationale(profile=profile, index_name=name, period=period, chosen=chosen, weights=w,
                             frame=df, eligible_ranked=sel["ranked"], R=R, port=port_full, bench=bench_stats,
                             coverage=coverage, fundamentals_checked=fundamentals_checked > 0, sectors=sectors,
                             weight_cap=sel["weight_cap"], max_avg_corr=env_float("MAX_AVG_CORR", 0.4))
    risk = insights.risk_assessment(port_r=port_r, bench_r=bench_r, weights=w, port=port_full,
                                    bench=bench_stats, sectors=sectors, index_name=name, profile_key=key)
    proj = insights.projections(beta_p=port_stats.get("beta"), vol_p=port_stats.get("annualized_volatility"),
                                vol_b=bench_stats.get("annualized_volatility"), rf=rf,
                                hist_return_p=port_stats.get("annualized_return"), index_key=u["key"])

    rows = [{"symbol": s, "weight": round(float(w[s]), 4), "sector": sectors.get(s),
             **{c: num(s, c) for c in METRIC_KEYS}, "why": why["holdings"][s]}
            for s in sorted(chosen, key=lambda x: -float(w[x]))]
    return {
        "index": u["key"], "display_name": INDEXES[u["key"]].display_name, "benchmark_symbol": u["bench"],
        "risk_level": key, "risk_label": profile.label, "strategy": profile.summary,
        "weighting": profile.weighting, "period": period,
        "risk_free_rate_decimal": round(rf, 6), "risk_free_source": u["rf_source"],
        "constituents_source": u["cons"].get("source"),
        "parameters": {"index": u["key"], "risk_level": key, "period": period, "holdings": holdings,
                       "include_fundamentals": include_fundamentals,
                       "risk_free_rate_percent": risk_free_rate_percent},
        "weight_cap": round(float(sel["weight_cap"]), 4),
        "coverage": coverage,
        "why": {"headline": why["headline"], "reasons": why["reasons"]},
        "holdings": rows,
        "portfolio_stats": port_full,
        "benchmark_stats": bench_stats,
        "risk_assessment": risk,
        "projections": proj,
        "equity_curve": curve,
        "review": {"review_status": status, "observations": obs},
        "notes": ["Back-test is in-sample: holdings were chosen using the same period, so past "
                  "performance overstates what to expect.",
                  "Daily-rebalanced to the target weights; no costs or taxes."],
        "units": "returns/volatility/weights are decimals (0.12 = 12%)",
    }


PORTFOLIO_INSTRUCTION = """
You are a Senior Portfolio Manager. You build diversified portfolios from a major index
(S&P 500, NASDAQ-100, FTSE 100, Dow Jones 30).

If the user states a risk appetite (low / conservative, medium / balanced, high / aggressive)
or asks for "a portfolio for <risk>", call recommend_portfolio ONCE with that risk_level and
present: the why.headline; "Why this portfolio" as bullets from why.reasons; a holdings table
(Symbol, Weight %, Beta, Ann. Return %, Volatility %, Sharpe) with each holding's short "why";
portfolio vs benchmark (return, volatility, Sharpe, beta, max drawdown); the overall risk rating
and top key_risks; the projected range from projections (CAPM expected return and the 5th–95th
percentile value of the start amount after 1 and 5 years); and the in-sample back-test caveat.
Mention that an executive-summary PowerPoint can be downloaded from the portfolio card.
Use only the tool's numbers and wording; never invent reasons. Otherwise use build_index_portfolio:

Process (keep it to as few model/tool calls as possible):
1. Call build_index_portfolio ONCE with the requested index and look-back period
   (default '2y'). It fetches data, selects stocks, and runs the QA review for you.
   If the user did not name an index, ask which one (offer the four supported).
2. If the review_status is 'Warning', explain each observation briefly. Only re-run with a
   different period if the user asks.
3. Present:
   - A one-paragraph summary (index, period, risk-free rate, coverage, review status).
   - Table 1 "High performers / higher risk": Symbol, Beta, Ann. Return %, Volatility %, Sharpe, Sortino.
   - Table 2 "Stable / low–mid risk": Symbol, Beta, Ann. Return %, Volatility %, Sharpe, P/E, F-Score.
   Convert decimals to percentages (2 dp). Show '—' for missing values.
   - 2–4 bullets on diversification and the main risks.
4. End with: "_Educational demo — not financial advice._"

If the user gives THEIR OWN holdings (symbols with weights, e.g. "AAPL 40, MSFT 30, KO 30", or
just symbols for equal weights) and asks to analyse / review / stress-test them, call
analyse_portfolio ONCE (benchmark 'auto' unless they name an index). The client draws the full
result, so present briefly: the why.headline, portfolio vs benchmark (return, volatility, Sharpe,
beta, max drawdown), the overall risk rating and the top 2-3 key_risks and observations, and any
symbols left out. Describe; do not tell the user to buy or sell anything.

For single-stock questions use review_portfolio_recommendation only if the user pastes
a portfolio JSON to check. Never invent metrics.
""".strip()


from .portfolio_analysis import analyse_portfolio  # noqa: E402  (uses this module's helpers lazily)


def make_portfolio_agent(name: str = "Portfolio_Agent", model: str | None = None, **kw) -> LlmAgent:
    """``model`` overrides the configured model (FINANCE_MODEL_PORTFOLIO / FINANCE_MODEL)."""
    return LlmAgent(
        name=name,
        model=build_model(agent_model_name("portfolio", model)),
        description=("Builds and QA-reviews diversified portfolios / stock recommendations "
                     "from an index (S&P 500, NASDAQ-100, FTSE 100, Dow Jones), and analyses "
                     "your own holdings."),
        instruction=PORTFOLIO_INSTRUCTION,
        tools=[build_index_portfolio, recommend_portfolio, analyse_portfolio, review_portfolio_recommendation],
        generate_content_config=generate_content_config(),
        **kw,
    )
