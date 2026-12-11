# review_agent.py
"""
Portfolio Review — deterministic QA checks for a portfolio JSON.

``review_portfolio_recommendation`` is called automatically by
``build_index_portfolio`` (portfolio_agent.py) and is also exposed as a tool so
the Portfolio agent can check a portfolio the user pastes in.

The previous version attached a cloned calculation sub-agent and told the LLM
to ``transfer_to_agent`` to "Calculation_Agent" — an agent name that did not
exist — to re-verify metrics. That transfer always failed (or looped), so the
QA step is now a pure function and the stand-alone ``review_agent`` below has
no sub-agents.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Union

from google.adk.agents import LlmAgent

from .config import build_model, env_float, env_int, generate_content_config, get_logger
from .market_data import tool_guard

logger = get_logger("review_agent")


def _validate_portfolio_shape(portfolio: Dict[str, Any]) -> List[str]:
    """Ensure minimal expected structure is present and well-typed."""
    issues: List[str] = []
    for k in ["exchange", "recommendation_date", "risk_categories"]:
        if k not in portfolio:
            issues.append(f"Missing top-level key: '{k}'.")
    rc = portfolio.get("risk_categories")
    if not isinstance(rc, dict):
        issues.append("'risk_categories' must be an object/dict.")
        return issues
    for k in ["high_performer_high_risk", "stable_performer_low_mid_risk"]:
        if k not in rc:
            issues.append(f"Missing risk category: '{k}'.")
        elif not isinstance(rc.get(k), list):
            issues.append(f"Risk category '{k}' must be a list.")
        elif not all(isinstance(it, dict) and it.get("symbol") for it in rc[k]):
            issues.append(f"Every holding in '{k}' must be an object with a 'symbol'.")
    return issues


def _beta(item: Dict[str, Any]):
    """Beta as float, or None if missing/non-numeric (e.g. "n/a")."""
    try:
        return None if item.get("beta") is None else float(item["beta"])
    except (TypeError, ValueError):
        return None


@tool_guard
def review_portfolio_recommendation(portfolio_json: Union[str, Dict[str, Any]]) -> Dict[str, Any]:
    """
    Review a portfolio for schema correctness, expected count (2 x PORTFOLIO_BUCKET_SIZE,
    default 20), beta sanity per bucket (BETA_HIGH_MIN / BETA_LOW_MAX), duplicates and
    missing metrics. Accepts a dict or a JSON string.
    Returns {'review_status': Accepted|Warning|Rejected, 'observations': [...]}.
    """
    try:
        portfolio = portfolio_json if isinstance(portfolio_json, dict) else json.loads(portfolio_json)
    except (json.JSONDecodeError, TypeError):
        return {"review_status": "Rejected", "observations": ["Input portfolio is not valid JSON."]}
    if not isinstance(portfolio, dict):
        return {"review_status": "Rejected", "observations": ["Portfolio must be a JSON object."]}

    issues = _validate_portfolio_shape(portfolio)
    if issues:
        return {"review_status": "Rejected",
                "observations": [f"Schema validation failed: {' '.join(issues)}"]}

    rc = portfolio["risk_categories"]
    high = rc.get("high_performer_high_risk", [])
    low = rc.get("stable_performer_low_mid_risk", [])
    status, obs = "Accepted", []

    expected_total = env_int("EXPECTED_COUNT_TOTAL", 2 * env_int("PORTFOLIO_BUCKET_SIZE", 10))
    total = len(high) + len(low)
    if total != expected_total:
        status = "Warning"
        obs.append(f"Portfolio has {total}/{expected_total} holdings — not enough candidates met the "
                   "beta and risk-adjusted-return criteria.")

    hi, lo = env_float("BETA_HIGH_MIN", 1.2), env_float("BETA_LOW_MAX", 1.0)
    for it in high:
        b = _beta(it)
        if b is None or b <= hi:
            status = "Warning"
            obs.append(f"High-risk {it.get('symbol', '?')} beta {b} is not above {hi}.")
    for it in low:
        b = _beta(it)
        if b is None or b >= lo:
            status = "Warning"
            obs.append(f"Low/mid-risk {it.get('symbol', '?')} beta {b} is not below {lo}.")

    syms = [it.get("symbol") for it in high + low]
    dups = sorted({s for s in syms if syms.count(s) > 1})
    if dups:
        status = "Warning"
        obs.append(f"Duplicate holdings: {', '.join(dups)}.")

    relaxed = [it.get("symbol") for it in high + low if (it.get("selection_tier") or 1) > 1]
    if relaxed:
        obs.append(f"{len(relaxed)} holding(s) were selected under relaxed quality filters "
                   f"(missing or weaker fundamentals): {', '.join(relaxed)}.")

    if not obs:
        obs.append("All structural and risk-profile checks passed.")
    return {"review_status": status, "observations": obs}


def make_review_agent(name: str = "Portfolio_Review_Agent", **kw) -> LlmAgent:
    return LlmAgent(
        name=name,
        model=build_model(),
        description="QA agent reviewing a portfolio JSON for completeness and risk-profile integrity.",
        instruction=("Run review_portfolio_recommendation on the portfolio JSON you are given and "
                     "report the status and each observation concisely."),
        tools=[review_portfolio_recommendation],
        generate_content_config=generate_content_config(),
        **kw,
    )


# Back-compat module-level instance (stand-alone; not wired into the router).
review_agent = make_review_agent()
