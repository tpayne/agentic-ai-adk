"""Tables and charts ready to show in a chat. Agents that typed their own changed figures or invented a target."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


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
        gauge.update(target=own, subtitle="Marker: current self-rating")
    return {
        "comparison_table": "\n".join(["| Area | Evidence suggests | Self-rating | Verdict | Confidence |", "| :--- | :--- | :--- | :--- | :--- |", *rows]),
        "chart_block": "```chart\n" + json.dumps(gauge) + "\n```",
        "chart_note": "Copy chart_block as it is, and write no other chart.",
    }
