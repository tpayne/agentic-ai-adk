"""Tables and charts ready to show in a chat. Agents that typed their own changed figures or invented a target."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Tuple


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _chart(chart: Dict[str, Any]) -> str:
    return "```chart\n" + json.dumps(chart) + "\n```"


def coverage_table(areas: List[Tuple[str, bool]]) -> str:
    """Which areas hold information. Agents charted made-up values such as "Partial" for this."""
    return "\n".join(["| Area | Information saved |", "| :--- | :--- |", *(f"| {name} | {'Yes' if done else 'Not yet'} |" for name, done in areas)])


def saved_rating_views(
    short_name: str, scale: str, maximum: float, profile: Dict[str, Any], rows_key: str = "", dimensions: Optional[Dict[str, Any]] = None,
    area_of: Optional[Callable[[Dict[str, Any]], str]] = None,
) -> Dict[str, Any]:
    """The ratings table, gauge, heatmap and radar of a saved FinOps or ITSM assessment, under the names C2M2 and NIST CSF 2.0 use."""
    domains = profile.get("domains") or []
    rated = [d for d in domains if d.get("assessed") and _is_number(d.get("current_score"))]
    overall = profile.get("overall_current")
    if not rated or not _is_number(overall):
        return {"domain_ratings_table": "", "chart_blocks": {}, "rated_items": []}
    level = profile.get("overall_current_maturity") or ""
    rows = [f"| **Overall** | **{overall:.2f}** | **{level}** |"]
    rows += [f"| {d.get('title')} | {d['current_score']:.2f} | {d.get('current_maturity') or ''} |" if d in rated else f"| {d.get('title')} | Not rated | - |" for d in domains]
    gauge: Dict[str, Any] = {
        "type": "gauge", "title": f"{short_name} Maturity", "value": overall, "min": 1, "max": maximum, "scale": scale, "unit": f" / {maximum:g}", "label": level,
    }
    if _is_number(profile.get("overall_target")):
        gauge["target"] = profile["overall_target"]
    charts = {"gauge": _chart(gauge)}
    items = [i for d in domains for i in d.get(rows_key) or []] if rows_key else []
    scored = [i for i in items if i.get("assessed") and _is_number(i.get("current_score"))]
    unrated = [i.get("name") for i in items if i not in scored]
    if area_of:
        # Items without a rating of their own carry the level of their area: one row says that, a row each would look like as many findings.
        scored = list({(area_of(i) or i.get("name")): {**i, "name": area_of(i) or i.get("name")} for i in scored}.values())
    if scored:
        both = all(_is_number(i.get("target_score")) for i in scored)
        values = [[i["current_score"], *([i["target_score"]] if both else [])] for i in scored]
        # Without these the web client uses the ITSM report's colors, which showed a FinOps Walk in green.
        bands = {"thresholds": {"low": 2.3, "high": 3.8}, "legendLabels": ["Crawl", "Walk", "Run"]} if scale == "finops" else {}
        charts["heatmap"] = _chart({
            "type": "heatmap", "title": f"{short_name} Maturity Heatmap (rated only)", "colorScale": "rag", "rows": [str(i["name"]) for i in scored][:24],
            "columns": ["Current", *(["Target"] if both else [])], "values": values[:24], **bands,
        })
    dimensions = {k: v for k, v in (dimensions or {}).items() if _is_number(v)}
    if len(dimensions) >= 3:
        charts["radar"] = _chart({
            "type": "radar", "title": f"{short_name} 5-{'Lens' if scale == 'finops' else 'Dimension'} Profile", "axes": list(dimensions), "max": 4,
            "series": [{"name": "Current", "values": list(dimensions.values())}],
        })
    return {
        "domain_ratings_table": "\n".join([f"| Domain | Score (1-{maximum:g}) | Level |", "| :--- | :--- | :--- |", *rows]),
        "chart_blocks": charts,
        **({"unrated_items": unrated} if unrated else {}),
        "rated_items": [{"id": d.get("number"), "name": d.get("title"), "score": d["current_score"], "level": d.get("current_maturity") or ""} for d in rated],
    }


def rating_in_words(data: Dict[str, Any], maximum: float) -> str:
    """The saved overall rating with its scale. Agents have reported a score out of 5 as one out of 4."""
    summary = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    score = summary.get("maturity_score")
    return f" Overall rating: {score:g} out of {maximum:g} ({summary.get('overall_maturity') or 'unrated'})." if _is_number(score) else ""


def suggested_rating_views(short_name: str, scale: str, maximum: float, level: Callable[[float], str], result: Dict[str, Any]) -> Dict[str, str]:
    """The comparison table and gauge of a FinOps or ITSM suggested rating."""
    suggested = result.get("overall_suggested_score")
    if not _is_number(suggested):
        return {}

    def _cell(score: Any, label: Any = None) -> str:
        return f"{score:.2f} ({label or level(score)})" if _is_number(score) else str(label or "Not rated")

    own = result.get("subjective_overall_score")
    rows: List[str] = [
        f"| **Overall** | {_cell(suggested, result.get('overall_suggested_rating'))} | {_cell(own, result.get('subjective_overall_rating'))} "
        f"| {result.get('overall_verdict') or 'n/a'} | {result.get('overall_confidence') or 'n/a'} |"
    ]
    rows += [
        f"| {r.get('area_label')} | {_cell(r.get('suggested_score'), r.get('suggested_rating'))} | {_cell(r.get('subjective_score'), r.get('subjective_rating'))} "
        f"| {r.get('verdict') or 'n/a'} | {r.get('confidence') or 'n/a'} |"
        for r in result.get("domain_ratings") or []
    ]
    gauge: Dict[str, Any] = {
        "type": "gauge", "title": f"Suggested {short_name} Rating", "value": suggested, "min": 1, "max": maximum, "scale": scale,
        "unit": f" / {maximum:g}", "label": result.get("overall_suggested_rating") or level(suggested), "subtitle": "Based on the evidence provided",
    }
    if _is_number(own):
        gauge.update(target=own, targetLabel="Self-rating", subtitle="Marker: current self-rating")
    return {
        "comparison_table": "\n".join(["| Area | Evidence suggests | Self-rating | Verdict | Confidence |", "| :--- | :--- | :--- | :--- | :--- |", *rows]),
        "chart_block": "```chart\n" + json.dumps(gauge) + "\n```",
        "chart_note": "Copy chart_block as it is, and write no other chart.",
    }
