"""Guided, Agent-Driven Turn-by-Turn Self-Assessment Engine for Cybersecurity Maturity
Assessments (C2M2 v2.1 & NIST CSF 2.0).

Drives a structured SME self-assessment one question at a time across the full framework or a
user-selected subset of domains/functions, persisting every turn to master JSON, honestly
recording `"not_known"` and `"not_applicable"` without fabrication, enforcing strict score
ranges, supporting cross-session resume, and regenerating Word/PowerPoint/Excel on finalize.
"""

from __future__ import annotations

import datetime
import json
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit import paths

from .json_store import load_master_json, load_template, persist_final_json
from .spec import CyberFrameworkSpec
from .spreadsheet import get_nested_val, set_nested_val
from .update import (
    parse_metrics_from_text,
    recalculate_maturities_and_score,
    snapshot_cyber_ratings,
    update_assessment,
)
from .validation import (
    get_captured_organization_name,
    has_any_captured_assessment_data,
    has_captured_value,
    suggest_rating,
)


def _normalize_scope_text(text: str) -> str:
    """Collapses non-alphanumeric runs to single spaces so punctuation differences never break matching."""
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _resolve_active_steps(spec: CyberFrameworkSpec, scope_areas: Optional[List[str]]) -> List[Dict[str, Any]]:
    steps = list(spec.interview_steps)
    if not scope_areas:
        return steps
    norm_terms = [_normalize_scope_text(t) for t in scope_areas if _normalize_scope_text(t)]
    if not norm_terms:
        return steps
    selected: List[Dict[str, Any]] = []
    for st in steps:
        if st.get("always_include"):
            selected.append(st)
            continue
        haystack = _normalize_scope_text(
            f"{st.get('step_id', '')} {st.get('area_key', '')} {st.get('area_label', '')} {' '.join(st.get('keywords') or ())}"
        )
        if any(term in haystack or haystack in term for term in norm_terms):
            selected.append(st)
    return selected if len(selected) > 1 else steps


def _step_has_captured_data(spec: CyberFrameworkSpec, step: Dict[str, Any], data: Dict[str, Any]) -> bool:
    sid = step["step_id"]
    if sid == "org_and_scope":
        return bool(get_captured_organization_name(data))
    if sid == "culture_interviews":
        return bool(data.get("stakeholder_interviews"))
    for tf in step.get("target_fields") or ():
        val = get_nested_val(data, tf)
        if has_captured_value(val):
            return True
    return False


def _save_raw_interview_state(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> None:
    """Persists incremental guided-interview state even before full assessment validation passes."""
    out_path = paths.output_path(spec.json_filename)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def next_assessment_question(
    spec: CyberFrameworkSpec,
    scope_areas: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Returns the single next outstanding guided-interview question for `spec`."""
    data = load_master_json(spec)
    state = data.get("guided_interview_state") if isinstance(data.get("guided_interview_state"), dict) else {}
    effective_scope = scope_areas if scope_areas else state.get("scope_areas")
    active_steps = _resolve_active_steps(spec, effective_scope)

    answered_ids = set(state.get("answered_steps") or [])
    not_known_ids = set(state.get("not_known_steps") or [])
    na_ids = set(state.get("not_applicable_steps") or [])

    resolved_count = 0
    next_step: Optional[Dict[str, Any]] = None
    remaining: List[str] = []

    for st in active_steps:
        sid = st["step_id"]
        is_done = (
            sid in answered_ids
            or sid in not_known_ids
            or sid in na_ids
            or _step_has_captured_data(spec, st, data)
        )
        if is_done:
            resolved_count += 1
        else:
            remaining.append(st["area_label"])
            if next_step is None:
                next_step = st

    total = len(active_steps)
    if next_step is None:
        return {
            "status": "COMPLETE",
            "framework": spec.display_name,
            "completed_steps": resolved_count,
            "total_steps": total,
            "progress_pct": 100.0,
            "not_known_steps": sorted(not_known_ids),
            "not_applicable_steps": sorted(na_ids),
            "message": f"All {total} scoped {spec.short_name} interview topics have been addressed. Ready to finalize.",
            "next_question": None,
        }

    return {
        "status": "QUESTION_READY",
        "framework": spec.display_name,
        "completed_steps": resolved_count,
        "total_steps": total,
        "progress_pct": round((resolved_count / total) * 100.0, 1) if total else 0.0,
        "remaining_areas": remaining,
        "not_known_steps": sorted(not_known_ids),
        "not_applicable_steps": sorted(na_ids),
        "next_question": {
            "step_id": next_step["step_id"],
            "area_key": next_step["area_key"],
            "area_label": next_step["area_label"],
            "question": next_step["question"],
            "why_it_matters": next_step.get("why_it_matters", ""),
            "target_fields": list(next_step.get("target_fields") or ()),
            "answer_examples": next_step.get("answer_examples", ""),
        },
    }


def record_interview_response(
    spec: CyberFrameworkSpec,
    *,
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    item_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    scope_areas: Optional[List[str]] = None,
    organization_name: str = "",
    finalize_and_generate: bool = False,
) -> Dict[str, Any]:
    """Records one guided interview turn and returns the next question — or finalizes
    objective ratings and regenerates Word/PowerPoint/Excel deliverables."""
    status_norm = str(response_status or "answered").strip().lower()
    if status_norm not in ("start", "answered", "not_known", "not_applicable", "finalize"):
        return {"status": "ERROR", "error": f"Unsupported response_status '{response_status}'."}

    data = load_master_json(spec)
    if not isinstance(data, dict):
        data = load_template(spec)

    state = data.setdefault("guided_interview_state", {
        "scope_areas": [],
        "answered_steps": [],
        "not_known_steps": [],
        "not_applicable_steps": [],
        "notes_log": [],
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })

    if scope_areas:
        state["scope_areas"] = list(scope_areas)
    if organization_name and organization_name.strip():
        set_nested_val(data, "document_metadata.organization_name", organization_name.strip())

    # 1. Start mode
    if status_norm == "start":
        if answer_text:
            inferred = parse_metrics_from_text(spec, answer_text)
            for p, v in inferred.items():
                set_nested_val(data, p, v)
        if field_updates:
            for p, v in field_updates.items():
                set_nested_val(data, p, v)
        _save_raw_interview_state(spec, data)
        nxt = next_assessment_question(spec, scope_areas=state.get("scope_areas") or None)
        return {**nxt, "action_status": "STARTED", "organization_name": get_captured_organization_name(data)}

    # 2. Finalize mode
    if status_norm == "finalize" or finalize_and_generate:
        if not has_any_captured_assessment_data(spec, data) and not (field_updates or item_updates or dimension_updates):
            return {
                "status": "INSUFFICIENT_DATA",
                "error": f"Cannot finalize {spec.display_name} guided interview: no assessment answers have been captured yet.",
            }
        all_notes = "\n".join(str(x.get("text") or "") for x in (state.get("notes_log") or []) if isinstance(x, dict))
        if answer_text:
            all_notes = (all_notes + "\n" + answer_text).strip()
        suggested = suggest_rating(spec, json_content=data, interview_notes=all_notes)
        na_step_ids = set(state.get("not_applicable_steps") or [])
        exclude_na: List[str] = []
        for st in spec.interview_steps:
            if st["step_id"] in na_step_ids:
                ak = str(st.get("area_key") or "").strip()
                if ak == "govern_supply_chain":
                    exclude_na.append("GV.SC")
                elif ak and ak not in ("org_scope", "culture_sponsorship"):
                    exclude_na.append(ak)
                else:
                    exclude_na.append(st["area_label"])
        _save_raw_interview_state(spec, data)
        upd_res = update_assessment(
            spec,
            update_request=answer_text,
            field_updates=field_updates,
            item_updates=item_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            interview_updates=interview_updates,
            apply_suggested_ratings=True,
            interview_notes=all_notes,
            exclude_areas=exclude_na or None,
            regenerate_report=True,
            regenerate_deck=True,
            regenerate_spreadsheet=True,
        )
        if upd_res.get("status") != "SUCCESS":
            return {"status": "ERROR", "error": upd_res.get("error", "Finalize save failed.")}
        return {
            "status": "FINALIZED",
            "framework": spec.display_name,
            "organization_name": get_captured_organization_name(data),
            "suggested_rating": suggested,
            "not_known_steps": state.get("not_known_steps") or [],
            "not_applicable_steps": state.get("not_applicable_steps") or [],
            "regenerated_artifacts": upd_res.get("regenerated_artifacts") or {},
            "maturity_score": upd_res.get("maturity_score"),
            "overall_maturity": upd_res.get("overall_maturity"),
        }

    # Resolve current step_id if omitted
    step_by_id = {st["step_id"]: st for st in spec.interview_steps}
    if not step_id:
        nxt_probe = next_assessment_question(spec, scope_areas=state.get("scope_areas") or None)
        nq = nxt_probe.get("next_question")
        if nq:
            step_id = nq["step_id"]
    step = step_by_id.get(step_id)

    # 3. Not known — honestly record gap, never fabricate
    if status_norm == "not_known":
        if step_id and step_id not in state["not_known_steps"]:
            state["not_known_steps"].append(step_id)
        if answer_text:
            state["notes_log"].append({"step_id": step_id, "status": "not_known", "text": answer_text})
        _save_raw_interview_state(spec, data)
        nxt = next_assessment_question(spec, scope_areas=state.get("scope_areas") or None)
        return {
            **nxt,
            "action_status": "RECORDED_NOT_KNOWN",
            "recorded_step_id": step_id,
            "message": f"Recorded '{step['area_label'] if step else step_id}' as Not Known (gap flagged, zero fabrication).",
        }

    # 4. Not applicable — exclude from scope
    if status_norm == "not_applicable":
        if step_id and step_id not in state["not_applicable_steps"]:
            state["not_applicable_steps"].append(step_id)
        if answer_text:
            state["notes_log"].append({"step_id": step_id, "status": "not_applicable", "text": answer_text})
        _save_raw_interview_state(spec, data)
        nxt = next_assessment_question(spec, scope_areas=state.get("scope_areas") or None)
        return {
            **nxt,
            "action_status": "RECORDED_NOT_APPLICABLE",
            "recorded_step_id": step_id,
            "message": f"Marked '{step['area_label'] if step else step_id}' as N/A (excluded from scoring).",
        }

    # 5. Answered — validate & save via update_assessment if scores/structured updates present
    if item_updates or dimension_updates or findings_to_add or interview_updates:
        _save_raw_interview_state(spec, data)
        chk = update_assessment(
            spec,
            update_request=answer_text,
            field_updates=field_updates,
            item_updates=item_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            interview_updates=interview_updates,
            regenerate_report=False,
            regenerate_deck=False,
            regenerate_spreadsheet=False,
        )
        if chk.get("status") != "SUCCESS":
            return {
                "status": "ERROR",
                "error": chk.get("error", "Failed to save interview response."),
                "recorded_step_id": step_id,
                "saved": False,
            }
        data = load_master_json(spec)
        state = data.setdefault("guided_interview_state", state)
    else:
        before = snapshot_cyber_ratings(spec, data)
        updated_fields: List[str] = []
        if answer_text:
            inferred = parse_metrics_from_text(spec, answer_text)
            for p, v in inferred.items():
                set_nested_val(data, p, v)
                updated_fields.append(p)
            if step and step.get("target_fields"):
                primary_tf = step["target_fields"][0]
                if not has_captured_value(get_nested_val(data, primary_tf)):
                    if primary_tf == "stakeholder_interviews":
                        data.setdefault("stakeholder_interviews", []).append({
                            "id": "SI-01",
                            "topic": "Culture & Executive Sponsorship",
                            "notes": answer_text.strip(),
                        })
                    else:
                        set_nested_val(data, primary_tf, answer_text.strip())
                    updated_fields.append(primary_tf)
        if field_updates:
            from .update import _validate_field_updates
            field_errs = _validate_field_updates(spec, field_updates)
            if field_errs:
                return {
                    "status": "ERROR",
                    "error": "; ".join(field_errs),
                    "recorded_step_id": step_id,
                    "saved": False,
                }
            for p, v in field_updates.items():
                set_nested_val(data, p, v)
                updated_fields.append(p)
        recalculate_maturities_and_score(spec, data, before=before, updated_fields=updated_fields)

    if step_id and step_id not in state["answered_steps"]:
        state["answered_steps"].append(step_id)
    if answer_text:
        state["notes_log"].append({"step_id": step_id, "status": "answered", "text": answer_text})

    # Validate before persisting to disk
    from .json_store import validate_json
    val_check = validate_json(spec, data)
    if not val_check.get("valid"):
        return {
            "status": "ERROR",
            "error": "; ".join(str(i) for i in (val_check.get("issues") or ["Validation failed"])),
            "recorded_step_id": step_id,
            "saved": False,
        }

    if get_captured_organization_name(data) and has_any_captured_assessment_data(spec, data):
        persist_res = persist_final_json(spec, data)
        if isinstance(persist_res, str) and not persist_res.startswith("SUCCESS"):
            return {
                "status": "ERROR",
                "error": persist_res,
                "recorded_step_id": step_id,
                "saved": False,
            }
    else:
        _save_raw_interview_state(spec, data)

    nxt = next_assessment_question(spec, scope_areas=state.get("scope_areas") or None)
    return {
        **nxt,
        "action_status": "RECORDED_ANSWER",
        "recorded_step_id": step_id,
        "saved": True,
    }
