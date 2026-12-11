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
from typing import Any, Dict, List, Optional, Union

import numpy as np
import pandas as pd

from google.adk.agents import LlmAgent

from .config import build_model, env_float, env_int, generate_content_config, get_logger
from .index_symbols import INDEXES, get_index_constituents, resolve_index_key
from .market_data import (TRADING_DAYS, check_period, close_frame, json_safe, tool_guard)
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

    def pick(pool: List[str], existing: List[str]) -> List[str]:
        chosen: List[str] = []
        for s in pool:
            if len(chosen) >= k:
                break
            if s in existing:
                continue
            base = [x for x in chosen + existing if C is not None and x in C.index]
            if C is not None and s in C.index and base and float(C.loc[s, base].mean()) > max_avg:
                continue
            chosen.append(s)
        for s in pool:  # deterministic back-fill by rank
            if len(chosen) >= k:
                break
            if s not in chosen and s not in existing:
                chosen.append(s)
        return chosen

    high_final = pick(high_pool, [])
    low_final = pick(low_pool, high_final)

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
def _universe_metrics(close: pd.DataFrame, bench: str, rf: float) -> tuple[Dict[str, Dict[str, float]], Dict[str, pd.Series]]:
    rets = close.pct_change()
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


def _fundamentals(symbol: str) -> Dict[str, Optional[float]]:
    # Imported lazily to avoid a circular import at module load.
    from .calculation_agent import calculate_piotroski_f_score, get_pe_ratio

    pe = get_pe_ratio(symbol)
    fs = calculate_piotroski_f_score(symbol)
    return {"pe_ratio": pe.get("price_to_earnings_ratio"), "piotroski_f_score": fs.get("piotroski_f_score")}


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


PORTFOLIO_INSTRUCTION = """
You are a Senior Portfolio Manager. You build diversified portfolios from a major index
(S&P 500, NASDAQ-100, FTSE 100, Dow Jones 30).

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

For single-stock questions use review_portfolio_recommendation only if the user pastes
a portfolio JSON to check. Never invent metrics.
""".strip()


def make_portfolio_agent(name: str = "Portfolio_Agent", **kw) -> LlmAgent:
    return LlmAgent(
        name=name,
        model=build_model(),
        description=("Builds and QA-reviews diversified portfolios / stock recommendations "
                     "from an index (S&P 500, NASDAQ-100, FTSE 100, Dow Jones)."),
        instruction=PORTFOLIO_INSTRUCTION,
        tools=[build_index_portfolio, review_portfolio_recommendation],
        generate_content_config=generate_content_config(),
        **kw,
    )
