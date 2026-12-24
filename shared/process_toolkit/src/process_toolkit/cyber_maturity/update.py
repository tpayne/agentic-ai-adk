"""Lockstep Deterministic Update & Recalculation Engine for Cybersecurity Maturity
Assessments (C2M2 v2.1 & NIST CSF 2.0).

Guarantees:
- Strictly refuses scores outside the framework's scale (0-3 MIL for C2M2, 1-4 Tier for NIST CSF 2.0)
  and 5-Dimension scores outside 0-4 — saving nothing and reporting the offending item & range.
- Blank dimension values never overwrite already-captured dimension scores.
- Preserves unrelated domain/function ratings via `snapshot_ratings` / `domains_to_rerate`.
- Supports natural-language KPI updates, weight presets, scope filtering, structured updates,
  and lockstep Word (.docx), PowerPoint (.pptx), and Excel (.xlsx) regeneration.
"""

from __future__ import annotations

import copy
import datetime
import logging
import math
import re
from typing import Any, Dict, Iterable, List, Optional

from process_toolkit.assessment.ratings import RatingSnapshot, domains_to_rerate, snapshot_ratings
from process_toolkit.assessment.text_metrics import find_metric, find_money, metric_clauses, next_record_id

from .json_store import load_master_json, persist_final_json
from .simulation import parse_incident_count, parse_money_to_usd
from .spec import CYBER_DIMENSION_KEYS, CyberFrameworkSpec
from .spreadsheet import (
    build_item_maps,
    eval_choice_maturity_level,
    eval_numeric_maturity_level,
    export_spreadsheet,
    get_nested_val,
    set_nested_val,
)
from .validation import (
    get_captured_organization_name,
    parse_numeric_kpi,
    prune_uncovered_areas,
    suggest_rating,
    synchronize_derived_scores,
)
from .weights import (
    apply_weight_updates,
    canonical_practice_lookup,
    compute_weighted_average,
    format_domain_weights_note,
    parse_weight_updates_from_text,
    resolve_weights,
)

logger = logging.getLogger("ProcessArchitect.CyberMaturityUpdate")


def _domain_field_scores(spec: CyberFrameworkSpec, data: Dict[str, Any], domain_key: str) -> List[float]:
    prefix = f"{spec.domains_key}.{domain_key}."
    id_to_item, _ = build_item_maps(spec)
    scores: List[float] = []
    for item in id_to_item.values():
        target = str(item.get("target_field") or "")
        if not target.startswith(prefix):
            continue
        if item.get("measurement_class") == "operational_kpi":
            continue
        ans = get_nested_val(data, target)
        if ans is None or not str(ans).strip():
            continue
        lvl: Optional[str] = None
        if item.get("choices"):
            lvl = eval_choice_maturity_level(spec, item, str(ans))
        elif item.get("numeric_thresholds"):
            lvl = eval_numeric_maturity_level(spec, item, parse_numeric_kpi(ans))
        if lvl in spec.maturity_score_map:
            scores.append(spec.maturity_score_map[lvl])
    return scores


def snapshot_cyber_ratings(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, RatingSnapshot]:
    return snapshot_ratings(data, spec.domains_key, lambda d, k: _domain_field_scores(spec, d, k))


def recalculate_maturities_and_score(
    spec: CyberFrameworkSpec,
    data: Dict[str, Any],
    before: Optional[Dict[str, RatingSnapshot]] = None,
    updated_fields: Iterable[str] = (),
) -> None:
    """Recalculates domain/function maturities & overall weighted score while preserving
    assessor-stated ratings on domains unaffected by the update."""
    domains = data.setdefault(spec.domains_key, {})
    continuous: Dict[str, float] = {}
    scores = {k: _domain_field_scores(spec, data, k) for k, v in domains.items() if isinstance(v, dict)}
    rerate = domains_to_rerate(
        data, spec.domains_key, scores, spec.maturity_score_map, before, updated_fields
    )
    for d_key, d_scores in scores.items():
        if not d_scores:
            continue
        mean_sc = sum(d_scores) / len(d_scores)
        level = spec.score_to_level_fn(mean_sc)
        if d_key in rerate:
            domains[d_key]["maturity"] = level
        if domains[d_key].get("maturity") == level:
            continuous[d_key] = mean_sc

    resolved_w = resolve_weights(spec, data)
    sc_weights = resolved_w["scorecard_area_weights"]
    weighted_pairs: List[tuple] = []
    for d_key, d_val in domains.items():
        if isinstance(d_val, dict):
            if d_key in continuous:
                weighted_pairs.append((continuous[d_key], spec.domain_effective_weight(d_key, sc_weights)))
            else:
                mat = d_val.get("maturity")
                if mat in spec.maturity_score_map:
                    weighted_pairs.append((spec.maturity_score_map[mat], spec.domain_effective_weight(d_key, sc_weights)))

    exec_sum = data.setdefault("executive_summary", {})
    avg_score: Optional[float] = None
    if data.get(spec.items_key) or data.get("dimension_assessments"):
        try:
            prof = synchronize_derived_scores(spec, data)
            if isinstance(prof.get("overall_current"), (int, float)):
                avg_score = float(prof["overall_current"])
        except Exception:
            avg_score = None
    if avg_score is None:
        avg_score = compute_weighted_average(weighted_pairs)
        if avg_score is not None:
            exec_sum["maturity_score"] = avg_score
            exec_sum["overall_maturity"] = spec.score_to_level_fn(avg_score)


def _validate_numeric_in_range(val: Any, lo: float, hi: float, label: str, field_name: str, range_desc: str) -> Optional[str]:
    if val is None or (isinstance(val, str) and not val.strip()):
        return None
    if isinstance(val, bool):
        return f"Invalid score for '{label}' ({field_name}={val!r}): expected a number from {range_desc}."
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return f"Invalid score for '{label}' ({field_name}={val!r}): expected a number from {range_desc}."
    if not math.isfinite(fv) or not (lo <= fv <= hi):
        return f"Score out of range for '{label}' ({field_name}={fv:g}): must be from {range_desc}."
    return None


def parse_metrics_from_text(spec: CyberFrameworkSpec, text: str) -> Dict[str, Any]:
    inferred: Dict[str, Any] = {}
    if not text:
        return inferred
    mt = metric_clauses(text)

    def _set_kpi(kpi_field: str, label_re: str, unit: str = "%") -> None:
        val = find_metric(label_re, mt, unit=unit)
        if val is not None:
            formatted = f"{val}%" if unit == "%" else f"{val} hrs"
            inferred[f"operational_kpis.{kpi_field}"] = formatted
            d_key, _ = spec.kpi_domain_map.get(kpi_field, ("", ""))
            if d_key:
                inferred[f"{spec.domains_key}.{d_key}.{kpi_field}"] = formatted

    _set_kpi("critical_vuln_patch_sla_percentage", r"critical\s+vuln(?:erability)?\s+(?:patch|remediation)?\s*sla|patch\s+sla")
    _set_kpi("mfa_coverage_percentage", r"mfa\s+coverage|phishing[\s-]resistant\s+mfa|\bmfa\b")
    _set_kpi("edr_siem_asset_coverage_percentage", r"edr\s*/?\s*siem\s+coverage|edr\s+coverage|siem\s+coverage|endpoint\s+telemetry")
    _set_kpi("privileged_access_pam_percentage", r"pam\s+coverage|privileged\s+access\s+(?:pam|vaulted)")
    _set_kpi("phishing_simulation_click_rate_percentage", r"phishing\s+(?:simulation\s+)?click\s+rate")
    _set_kpi("backup_recovery_test_success_percentage", r"backup\s+recovery\s+(?:test\s+)?(?:pass|success)|immutable\s+backup")
    _set_kpi("third_party_tier1_assessed_percentage", r"third[\s-]party\s+(?:tier[\s-]?1\s+)?assessed|vendor\s+assessment\s+coverage")
    _set_kpi("asset_inventory_completeness_percentage", r"asset\s+inventory\s+(?:completeness|coverage)")
    _set_kpi("mttd_hours", r"\bmttd\b|mean\s+time\s+to\s+detect", unit=r"(?:hours?|hrs?|h)\b")
    _set_kpi("mttr_containment_hours", r"\bmttr\b|mean\s+time\s+to\s+contain", unit=r"(?:hours?|hrs?|h)\b")

    spend = find_money(r"annual\s+(?:cyber)?security\s+spend|security\s+budget", mt)
    if spend:
        inferred["executive_summary.annual_security_spend_estimate"] = spend
    ale = find_money(r"cyber\s+risk\s+exposure|annualized\s+loss\s+expectancy|\bale\b", mt)
    if ale:
        inferred["executive_summary.annual_cyber_risk_exposure_estimate"] = ale

    m = re.search(r"(?:organization name|company name|legal name)[\s:to]+([A-Za-z0-9\s,\.\-&]+?)(?:\.|$|\n|,)", text, re.IGNORECASE)
    if m and len(m.group(1).strip()) > 2:
        inferred["document_metadata.organization_name"] = m.group(1).strip()

    return inferred


def _parse_scope_filters_from_text(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"filter_uncovered": False, "exclude_areas": [], "include_areas": []}
    if not text:
        return out
    tl = text.lower()
    if re.search(
        r"\b(?:filter\s+out|remove|omit|drop|exclude|hide|prune|strip)\b[^.\n]{0,40}\b(?:uncovered|unassessed|missing|empty|not\s+assessed|not\s+covered|blank)\b"
        r"|\bonly\s+(?:include|show|keep)\s+(?:covered|assessed|captured)\b",
        tl,
    ):
        out["filter_uncovered"] = True
    return out


def _validate_field_updates(spec: CyberFrameworkSpec, field_updates: Optional[Dict[str, Any]]) -> List[str]:
    """Pre-validates dotted field_updates for scale ranges and maturity level enums."""
    errs: List[str] = []
    if not isinstance(field_updates, dict):
        return errs
    valid_levels = {lvl.lower() for lvl in spec.maturity_levels}
    for path, val in field_updates.items():
        if val is None or (isinstance(val, str) and not val.strip()):
            continue
        leaf = path.split(".")[-1]
        if leaf in ("maturity_score", "target_maturity_score", "future_maturity_score", "industry_benchmark_score", "current_score", "target_score"):
            err = _validate_numeric_in_range(val, spec.score_min, spec.score_max, path, leaf, spec.scale_range_hint)
            if err:
                errs.append(err)
        elif leaf in ("overall_maturity", "maturity") and isinstance(val, str):
            if val.strip().lower() not in valid_levels:
                errs.append(f"{path}: '{val}' is not a valid {spec.short_name} maturity level ({', '.join(spec.maturity_levels)}).")
    return errs


def update_assessment(
    spec: CyberFrameworkSpec,
    update_request: str = "",
    *,
    field_updates: Optional[Dict[str, Any]] = None,
    item_updates: Optional[List[Dict[str, Any]]] = None,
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
    """Applies validated updates to the saved cybersecurity assessment and regenerates
    Word (.docx), PowerPoint (.pptx), and Excel (.xlsx) in lockstep."""
    original = load_master_json(spec)
    data = copy.deepcopy(original)
    before = snapshot_cyber_ratings(spec, data)

    # 1. Pre-validate all numeric scores BEFORE mutating/persisting anything
    validation_errors: List[str] = _validate_field_updates(spec, field_updates)
    for row in (item_updates or []):
        if not isinstance(row, dict):
            continue
        label = str(row.get(spec.item_name_field) or row.get("practice") or row.get("category") or row.get("name") or row.get("id") or "item")
        for sk in ("current_score", "target_score", "industry_benchmark"):
            if sk in row and row[sk] is not None:
                err = _validate_numeric_in_range(row[sk], spec.score_min, spec.score_max, label, sk, spec.scale_range_hint)
                if err:
                    validation_errors.append(err)
        for dim_block in ("current_dimensions", "target_dimensions"):
            db = row.get(dim_block)
            if isinstance(db, dict):
                for dk in CYBER_DIMENSION_KEYS:
                    if dk in db and db[dk] is not None and str(db[dk]).strip() != "":
                        err = _validate_numeric_in_range(db[dk], 0.0, 4.0, label, f"{dim_block}.{dk}", "0 to 4")
                        if err:
                            validation_errors.append(err)

    for row in (dimension_updates or []):
        if not isinstance(row, dict):
            continue
        label = str(row.get(spec.item_name_field) or row.get("practice") or row.get("category") or "dimension row")
        for dk in CYBER_DIMENSION_KEYS:
            for key_name in (f"{dk}_current", f"{dk}_target", dk):
                if key_name in row and row[key_name] is not None and str(row[key_name]).strip() != "":
                    err = _validate_numeric_in_range(row[key_name], 0.0, 4.0, label, key_name, "0 to 4")
                    if err:
                        validation_errors.append(err)
        for dim_block in ("current_dimensions", "target_dimensions"):
            db = row.get(dim_block)
            if isinstance(db, dict):
                for dk in CYBER_DIMENSION_KEYS:
                    if dk in db and db[dk] is not None and str(db[dk]).strip() != "":
                        err = _validate_numeric_in_range(db[dk], 0.0, 4.0, label, f"{dim_block}.{dk}", "0 to 4")
                        if err:
                            validation_errors.append(err)

    if validation_errors:
        return {
            "status": "ERROR",
            "error": "; ".join(validation_errors),
            "validation_errors": validation_errors,
            "saved": False,
        }

    updated_fields: List[str] = []

    # 2. Natural-language KPI & weight extraction
    if update_request:
        inferred = parse_metrics_from_text(spec, update_request)
        for path, val in inferred.items():
            set_nested_val(data, path, val)
            updated_fields.append(path)

        w_upd = parse_weight_updates_from_text(spec, update_request)
        if w_upd["preset"] or w_upd["domain_updates"] or w_upd["practice_updates"] or w_upd["scorecard_updates"]:
            apply_weight_updates(
                spec,
                data,
                preset=w_upd["preset"],
                domain_updates=w_upd["domain_updates"],
                practice_updates=w_upd["practice_updates"],
                scorecard_updates=w_upd["scorecard_updates"],
            )
            updated_fields.append(spec.weights_key)

        sf = _parse_scope_filters_from_text(update_request)
        if sf["filter_uncovered"]:
            filter_uncovered = True

    # 3. Structured field_updates
    if isinstance(field_updates, dict):
        for path, val in field_updates.items():
            set_nested_val(data, path, val)
            updated_fields.append(path)

    # 4. Practice / Category score updates
    if item_updates:
        items_list = data.setdefault(spec.items_key, [])
        for upd in item_updates:
            if not isinstance(upd, dict):
                continue
            raw_name = str(upd.get(spec.item_name_field) or upd.get("practice") or upd.get("category") or upd.get("name") or upd.get("id") or "").strip()
            canon_name = canonical_practice_lookup(spec, raw_name) or raw_name
            p_spec = spec.practice_by_name_lower.get(canon_name.lower())
            target_row = None
            for existing in items_list:
                if not isinstance(existing, dict):
                    continue
                ex_name = str(existing.get(spec.item_name_field) or existing.get("name") or "").strip().lower()
                ex_id = str(existing.get("id") or "").strip().lower()
                if ex_name == canon_name.lower() or (p_spec and ex_id == p_spec.id.lower()):
                    target_row = existing
                    break
            if target_row is None:
                target_row = {
                    "id": p_spec.id if p_spec else str(upd.get("id") or ""),
                    spec.item_name_field: canon_name,
                    "name": canon_name,
                    "domain": spec.domain_display_names.get(p_spec.domain_key, "") if p_spec else str(upd.get("domain") or ""),
                    "assessed": True,
                }
                items_list.append(target_row)
            if "assessed" in upd:
                target_row["assessed"] = bool(upd["assessed"])
            else:
                target_row["assessed"] = True
            has_explicit_cur_score = False
            for sk in ("current_score", "target_score", "industry_benchmark"):
                if sk in upd and upd[sk] is not None and str(upd[sk]).strip() != "":
                    fv = round(float(upd[sk]), 2)
                    target_row[sk] = fv
                    if sk == "current_score":
                        target_row["current_maturity"] = spec.score_to_level_fn(fv)
                        has_explicit_cur_score = True
            for tk in ("evidence_quality", "evidence_confidence", "confidence", "notes", "evidence", "current_situation"):
                if upd.get(tk):
                    target_row[tk] = upd[tk]
            has_cur_dims_upd = False
            for dim_block in ("current_dimensions", "target_dimensions"):
                if isinstance(upd.get(dim_block), dict):
                    dst_b = target_row.setdefault(dim_block, {})
                    for dk in CYBER_DIMENSION_KEYS:
                        dv = upd[dim_block].get(dk)
                        if dv is not None and str(dv).strip() != "":
                            dst_b[dk] = float(dv)
                            if dim_block == "current_dimensions":
                                has_cur_dims_upd = True
            if has_cur_dims_upd and not has_explicit_cur_score:
                derived = spec.derive_score_from_dimensions(target_row.get("current_dimensions") or {})
                if derived is not None:
                    target_row["current_score"] = derived
                    target_row["current_maturity"] = spec.score_to_level_fn(derived)
                    target_row.pop("score_source", None)
            elif has_explicit_cur_score and not has_cur_dims_upd:
                target_row["score_source"] = "explicit"
            updated_fields.append(f"{spec.items_key}.{canon_name}")

    # 5. 5-Dimension updates (blank values NEVER overwrite captured ones)
    if dimension_updates:
        dims_list = data.setdefault("dimension_assessments", [])
        for upd in dimension_updates:
            if not isinstance(upd, dict):
                continue
            raw_name = str(upd.get(spec.item_name_field) or upd.get("practice") or upd.get("category") or "").strip()
            canon_name = canonical_practice_lookup(spec, raw_name) or raw_name
            tg = str(upd.get("target_group") or "Enterprise-Wide").strip()
            target_row = None
            for existing in dims_list:
                if not isinstance(existing, dict):
                    continue
                ex_name = str(existing.get(spec.item_name_field) or existing.get("practice") or existing.get("category") or "").strip().lower()
                if ex_name == canon_name.lower() and str(existing.get("target_group") or "Enterprise-Wide").strip().lower() == tg.lower():
                    target_row = existing
                    break
            if target_row is None:
                target_row = {
                    spec.item_name_field: canon_name,
                    "target_group": tg,
                    "date": datetime.date.today().isoformat(),
                }
                dims_list.append(target_row)
            c_in = upd.get("current_dimensions") if isinstance(upd.get("current_dimensions"), dict) else {}
            t_in = upd.get("target_dimensions") if isinstance(upd.get("target_dimensions"), dict) else {}
            for dk in CYBER_DIMENSION_KEYS:
                cv = upd.get(f"{dk}_current", c_in.get(dk, upd.get(dk)))
                if cv is not None and str(cv).strip() != "":
                    target_row[f"{dk}_current"] = float(cv)
                tv = upd.get(f"{dk}_target", t_in.get(dk))
                if tv is not None and str(tv).strip() != "":
                    target_row[f"{dk}_target"] = float(tv)
            if upd.get("notes"):
                target_row["notes"] = str(upd["notes"]).strip()
            updated_fields.append(f"dimension_assessments.{canon_name}")

    # 6. Findings, Recommendations, Stakeholder Interviews
    if findings_to_add:
        f_list = data.setdefault("observations_and_findings", [])
        for f in findings_to_add:
            if not isinstance(f, dict):
                continue
            rec = dict(f)
            if not rec.get("id"):
                rec["id"] = next_record_id(f_list, "FIND")
            f_list.append(rec)
            updated_fields.append("observations_and_findings")

    if recommendations_to_add:
        r_list = data.setdefault("actionable_recommendations", [])
        for r in recommendations_to_add:
            if not isinstance(r, dict):
                continue
            rec = dict(r)
            if not rec.get("id"):
                rec["id"] = next_record_id(r_list, "REC")
            r_list.append(rec)
            updated_fields.append("actionable_recommendations")

    if interview_updates:
        si_list = data.setdefault("stakeholder_interviews", [])
        for si in interview_updates:
            if isinstance(si, dict):
                rec = dict(si)
                if not rec.get("id"):
                    rec["id"] = next_record_id(si_list, "SI")
                si_list.append(rec)
                updated_fields.append("stakeholder_interviews")

    # 7. Apply objective suggested ratings if requested
    if apply_suggested_ratings:
        sugg = suggest_rating(spec, json_content=data, interview_notes=interview_notes)
        if sugg.get("status") == "SUCCESS":
            domains_block = data.setdefault(spec.domains_key, {})
            for ar in sugg.get("area_ratings") or []:
                dk = ar.get("domain_key")
                if dk and dk != "overall":
                    dom = domains_block.setdefault(dk, {})
                    dom["maturity"] = ar["suggested_level"]
                    updated_fields.append(f"{spec.domains_key}.{dk}.maturity")

    # 8. Scope filtering
    pruned = {"removed_domains": [], "removed_items": []}
    if filter_uncovered or exclude_areas or include_areas:
        pruned = prune_uncovered_areas(
            spec,
            data,
            filter_uncovered=filter_uncovered,
            exclude_areas=exclude_areas,
            include_areas=include_areas,
        )

    # 9. Sync typed executive numbers
    es = data.setdefault("executive_summary", {})
    if es.get("annual_security_spend_estimate"):
        usd = parse_money_to_usd(es["annual_security_spend_estimate"])
        if usd is not None:
            es["annual_security_spend_usd"] = usd
    if es.get("annual_cyber_risk_exposure_estimate"):
        usd = parse_money_to_usd(es["annual_cyber_risk_exposure_estimate"])
        if usd is not None:
            es["annual_cyber_risk_exposure_usd"] = usd
    if es.get("annual_security_incidents"):
        cnt = parse_incident_count(es["annual_security_incidents"])
        if cnt is not None:
            es["annual_security_incidents_count"] = cnt

    # 10. Recalculate & persist
    recalculate_maturities_and_score(spec, data, before=before, updated_fields=updated_fields)
    persist_msg = persist_final_json(spec, data)
    if not persist_msg.startswith("SUCCESS"):
        return {
            "status": "ERROR",
            "error": persist_msg,
            "saved": False,
        }

    # 11. Lockstep deliverable regeneration
    regenerated: Dict[str, str] = {}
    org_name = get_captured_organization_name(data) or spec.short_name
    if regenerate_report:
        try:
            from process_toolkit.docgen.generation import create_standard_doc_from_file
            regenerated["docx"] = create_standard_doc_from_file(org_name, schema_type=spec.schema_type)
        except Exception as e:
            regenerated["docx_error"] = str(e)
    if regenerate_deck:
        try:
            from process_toolkit.docgen.presentation import create_executive_deck
            regenerated["pptx"] = create_executive_deck(org_name, schema_type=spec.schema_type)
        except Exception as e:
            regenerated["pptx_error"] = str(e)
    if regenerate_spreadsheet:
        try:
            xl = export_spreadsheet(spec, data=data, blank_template=False)
            if xl.get("status") == "SUCCESS":
                regenerated["xlsx"] = xl["file_path"]
        except Exception as e:
            regenerated["xlsx_error"] = str(e)

    resolved_w = resolve_weights(spec, data)
    return {
        "status": "SUCCESS",
        "saved": True,
        "persist_message": persist_msg,
        "updated_fields": updated_fields,
        "maturity_score": (data.get("executive_summary") or {}).get("maturity_score"),
        "overall_maturity": (data.get("executive_summary") or {}).get("overall_maturity"),
        "weights_summary": format_domain_weights_note(spec, resolved_w),
        "pruned": pruned,
        "regenerated_artifacts": regenerated,
    }
