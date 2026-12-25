"""NIST CSF 2.0 Lockstep Deterministic Update & Recalculation API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from process_toolkit.cyber_maturity.update import update_assessment as _update
from .taxonomy import NIST_CSF_SPEC


def update_nist_csf_assessment(
    update_request: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    category_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    recommendations_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    apply_suggested_ratings: bool = False,
    interview_notes: str = "",
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
    filter_uncovered: bool = False,
    regenerate_report: bool = True,
    regenerate_deck: bool = True,
    regenerate_spreadsheet: bool = True,
) -> Dict[str, Any]:
    return _update(
        NIST_CSF_SPEC,
        update_request=update_request,
        field_updates=field_updates,
        item_updates=category_updates,
        dimension_updates=dimension_updates,
        findings_to_add=findings_to_add,
        recommendations_to_add=recommendations_to_add,
        interview_updates=interview_updates,
        apply_suggested_ratings=apply_suggested_ratings,
        interview_notes=interview_notes,
        exclude_areas=exclude_areas,
        include_areas=include_areas,
        filter_uncovered=filter_uncovered,
        regenerate_report=regenerate_report,
        regenerate_deck=regenerate_deck,
        regenerate_spreadsheet=regenerate_spreadsheet,
    )
