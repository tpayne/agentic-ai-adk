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
import os
import re
from typing import Any, Dict, Iterable, List, Optional

from process_toolkit import paths
from process_toolkit.assessment.guards import flatten_sections
from process_toolkit.assessment.quoted_figures import mark_replaced_figures
from process_toolkit.assessment.ratings import RatingSnapshot, domains_to_rerate, snapshot_ratings
from process_toolkit.assessment.text_metrics import find_metric, find_money, leading_value, metric_clauses, next_record_id
from process_toolkit.filenames import safe_filename_component

from .areas import find_domain, find_item, norm
from .json_store import diagnose_missing_fields, load_master_json, load_template, persist_final_json
from .parsing import TIME_UNIT, kpi_range_issue, parse_incident_count, parse_money_to_usd, parse_numeric_kpi, to_hours
from .practice_evaluation import (
    apply_practice_ratings,
    item_scores_from_text,
    overridden_scores,
    response_issues,
    responses_from_text,
    set_response,
    unknown_ids_in_text,
)
from .spec import CYBER_DIMENSION_KEYS, CYBER_OPERATIONAL_KPI_BENCHMARKS, CyberFrameworkSpec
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
    has_captured_value,
    prune_uncovered_areas,
    suggest_rating,
    synchronize_derived_scores,
)
from .weights import (
    apply_weight_updates,
    compute_weighted_average,
    format_domain_weights_note,
    parse_weight_updates_from_text,
    preset_key,
    resolve_weights,
)

logger = logging.getLogger("ProcessArchitect.CyberMaturityUpdate")


def _domain_field_scores(spec: CyberFrameworkSpec, data: Dict[str, Any], domain_key: str) -> List[float]:
    prefix = f"{spec.domains_key}.{domain_key}."
    id_to_item, _ = build_item_maps(spec)
    # An answer that already rates its own item must not also set the domain rating its siblings inherit.
    rated = {
        p.id for r in (data.get(spec.items_key) or []) if isinstance(r, dict) and r.get("current_score") is not None
        for p in [find_item(spec, r.get("id") or r.get(spec.item_name_field))] if p
    }
    scores: List[float] = []
    for item in id_to_item.values():
        target = str(item.get("target_field") or "")
        if not target.startswith(prefix) or item.get("item_id") in rated:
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
    apply_practice_ratings(spec, data)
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
                stated = spec.domain_rating_score(d_val)
                if stated is not None:
                    weighted_pairs.append((stated, spec.domain_effective_weight(d_key, sc_weights)))

    exec_sum = data.setdefault("executive_summary", {})
    avg_score: Optional[float] = None
    if data.get(spec.items_key) or data.get("dimension_assessments"):
        try:
            prof = synchronize_derived_scores(spec, data)
            if isinstance(prof.get("overall_current"), (int, float)):
                avg_score = float(prof["overall_current"])
        except Exception as e:
            logger.warning("Could not derive the %s score from its items: %s", spec.display_name, e)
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


_TYPED_FIELDS = (
    ("annual_security_spend_estimate", "annual_security_spend_usd", parse_money_to_usd),
    ("annual_cyber_risk_exposure_estimate", "annual_cyber_risk_exposure_usd", parse_money_to_usd),
    ("annual_security_incidents", "annual_security_incidents_count", parse_incident_count),
)


def sync_typed_executive_fields(data: Dict[str, Any], changed: Iterable[str] = ()) -> None:
    """Keeps each executive figure's text and number in step: whichever `changed` wins, and a gap is filled."""
    es = data.get("executive_summary")
    if not isinstance(es, dict):
        es = data["executive_summary"] = {}
    changed = set(changed)
    for text_key, num_key, parse in _TYPED_FIELDS:
        text_changed = f"executive_summary.{text_key}" in changed
        if f"executive_summary.{num_key}" in changed and not text_changed:
            num = es.get(num_key)
            if isinstance(num, (int, float)) and not isinstance(num, bool):
                es[text_key] = f"${num:,.0f}" if num_key.endswith("_usd") else f"{num:,.0f}"
        elif es.get(text_key) and (text_changed or es.get(num_key) is None):
            num = parse(es[text_key])
            if num is not None:
                es[num_key] = num
            elif text_changed:
                es[num_key] = None  # the old number belonged to the text that was replaced


def set_kpi_value(spec: CyberFrameworkSpec, data: Dict[str, Any], field: str, value: Any) -> None:
    """Writes an operational KPI to both places it is kept, so neither copy goes stale."""
    set_nested_val(data, f"operational_kpis.{field}", value)
    d_key, _ = spec.kpi_domain_map.get(field, ("", ""))
    if d_key:
        set_nested_val(data, f"{spec.domains_key}.{d_key}.{field}", value)


def set_field(spec: CyberFrameworkSpec, data: Dict[str, Any], path: str, value: Any) -> None:
    """Sets one dotted field, applying what the field means: KPIs, presets and level names."""
    leaf = path.split(".")[-1]
    if path.startswith(f"{spec.responses_key}."):
        given = value if isinstance(value, dict) else {"response": value}
        notes = str(given.get("notes") or "") if "notes" in given else None
        set_response(spec, data, path.split(".", 1)[1], given.get("response"), notes)
    elif leaf in CYBER_OPERATIONAL_KPI_BENCHMARKS and path.split(".")[0] in ("operational_kpis", spec.domains_key):
        set_kpi_value(spec, data, leaf, value)
    elif path == f"{spec.weights_key}.preset" and value:
        apply_weight_updates(spec, data, preset=str(value))
    else:
        if (leaf == "maturity" or leaf.endswith("_maturity")) and isinstance(value, str):
            value = next((lvl for lvl in spec.maturity_levels if lvl.lower() == value.strip().lower()), value)
        set_nested_val(data, path, value)


_PRESET_FIELDS = {"preset", "weights", "weighting", "weight_preset", "weights_preset", "weighting_preset", "weighting_profile", "weight_profile"}
_SCORE_FIELDS = {"": "current_score", "score": "current_score", "rating": "current_score", "tier": "current_score", "mil": "current_score"}
_LIST_INPUTS = {
    "dimension_assessments": "dimension_updates",
    "observations_and_findings": "findings_to_add",
    "actionable_recommendations": "recommendations_to_add",
    "stakeholder_interviews": "interview_updates",
}


def _plain_item_row(spec: CyberFrameworkSpec, row: Any) -> Any:
    """An item row under its usual names: {"category": "PR.AT", "score": 2} and {"PR.AT": 2} both rate PR.AT."""
    if not isinstance(row, dict):
        return row
    if len(row) == 1:
        (key, value), = row.items()
        if find_item(spec, key) and not isinstance(value, (dict, list)):
            return {"id": find_item(spec, key).id, "current_score": value}
    out = dict(row)
    for alias in ("category_id", "practice_id", "objective_id", "item_id", "objective", "category", "practice"):
        item = find_item(spec, out.get(alias)) if isinstance(out.get(alias), str) else None
        if item and not find_item(spec, out.get("id")):
            out["id"] = item.id
    for alias in ("score", "rating", "tier", "mil", "maturity_score"):
        if out.get("current_score") in (None, "") and isinstance(out.get(alias), (int, float, str)):
            number = re.fullmatch(r"\s*(?:tier|mil)?\s*(\d+(?:\.\d+)?)\s*", str(out[alias]), re.IGNORECASE)
            if number:
                out["current_score"] = float(number.group(1))
    return out


def _leading_id(ids: Iterable[str], path: str) -> tuple:
    """The ID a path starts with, and what follows it. IDs contain dots themselves, e.g. "PR.AT.current_score"."""
    for i in sorted(ids, key=len, reverse=True):
        if path.lower() == i.lower() or path.lower().startswith(f"{i.lower()}."):
            return i, path[len(i) + 1:]
    return "", path


def sort_field_updates(spec: CyberFrameworkSpec, data: Dict[str, Any], field_updates: Optional[Dict[str, Any]]) -> tuple:
    """Splits field updates into (fields, rows by input name, problems).

    A path into a list becomes a row for that list, so setting one rating can never replace the others. A path that
    nothing reads is a problem, because saving it would look like success and change nothing.
    """
    fields: Dict[str, Any] = {}
    rows: Dict[str, List[Dict[str, Any]]] = {}
    problems: List[str] = []
    item_ids = [p.id for p in spec.practices]
    sub_ids = [p.id for p in spec.sub_practices]
    known = {*load_template(spec), *(data or {})}

    def _item_row(item_id: str, field: str, value: Any) -> None:
        row = dict(value) if isinstance(value, dict) else {_SCORE_FIELDS.get(field, field): value}
        rows.setdefault("item_updates", []).append({**row, "id": item_id})

    for raw, value in (flatten_sections(field_updates, {k: v for k, v in (data or {}).items() if k not in (spec.weights_key, spec.responses_key)}) or {}).items():
        path = re.sub(r"^\$?\.", "", str(raw).strip().strip("\"'`").strip())
        root, _, rest = path.partition(".")
        sub_id, sub_rest = _leading_id(sub_ids, rest if root == spec.responses_key else path)
        item_id, item_rest = _leading_id(item_ids, rest if root == spec.items_key or (root not in known and rest) else path)
        if not item_id:
            item_id, item_rest = _leading_id(item_ids, path)
        if isinstance(value, str) and (
            path in _PRESET_FIELDS or path in (spec.weights_key, f"{spec.weights_key}_preset") or (root == spec.weights_key and rest in _PRESET_FIELDS)
        ):
            fields[f"{spec.weights_key}.preset"] = value
        elif root == spec.responses_key and not rest and isinstance(value, (list, dict)):
            given = value.items() if isinstance(value, dict) else ((r.get("id"), r) for r in value if isinstance(r, dict))
            fields.update({f"{spec.responses_key}.{i}": r for i, r in given})
        elif sub_id and sub_rest in ("", "response"):
            fields[f"{spec.responses_key}.{sub_id}"] = value
        elif root == spec.items_key and not rest and isinstance(value, (list, dict)):
            if isinstance(value, dict):
                for ref, row in value.items():
                    _item_row(str(ref), "", row)
            else:
                rows.setdefault("item_updates", []).extend(r for r in value if isinstance(r, dict))
        elif item_id and "." not in item_rest:
            _item_row(item_id, item_rest, value)
        elif root == spec.items_key:
            named = find_item(spec, rest.rpartition(".")[0]) or find_item(spec, rest)
            if named:
                _item_row(named.id, "" if find_item(spec, rest) else rest.rpartition(".")[2], value)
            else:
                problems.append(f"{path}: name the {spec.item_text} by its ID, e.g. {spec.items_key}.{item_ids[0]}.current_score.")
        elif path in _LIST_INPUTS and isinstance(value, list):
            rows.setdefault(_LIST_INPUTS[path], []).extend(r for r in value if isinstance(r, dict))
        elif path in CYBER_OPERATIONAL_KPI_BENCHMARKS:
            fields[f"operational_kpis.{path}"] = value
        elif root not in known:
            problems.append(f"{path}: the assessment has no field with this name, so nothing would use it.")
        elif rest and isinstance((data or {}).get(root), list) and root != spec.responses_key:
            problems.append(f"{path}: {root} is a list. Send the whole row, with its ID, as a structured update instead.")
        else:
            fields[path] = value
    return fields, rows, problems


def rate_answered_items(spec: CyberFrameworkSpec, data: Dict[str, Any], field_updates: Dict[str, Any]) -> None:
    """Rates each item whose own question is answered by one of these fields."""
    asked = {q["target_field"]: q for q in build_item_maps(spec)[0].values() if q.get("item_id") and q.get("target_field")}
    rows = data.setdefault(spec.items_key, [])
    for path, value in field_updates.items():
        level = eval_choice_maturity_level(spec, asked[path], str(value)) if path in asked and value is not None else None
        if level not in spec.maturity_score_map:
            continue
        item = spec.practice_by_id[asked[path]["item_id"]]
        row = next((r for r in rows if isinstance(r, dict) and find_item(spec, r.get("id") or _row_name(spec, r)) == item), None)
        if row is None:
            row = {"id": item.id, spec.item_name_field: item.name, "name": item.name, "domain": spec.domain_display_names.get(item.domain_key, "")}
            rows.append(row)
        row.update({"assessed": True, "current_score": spec.maturity_score_map[level], "current_maturity": level, "score_source": "explicit"})


def sync_item_dimensions(spec: CyberFrameworkSpec, data: Dict[str, Any], item_id: str) -> None:
    """Carries newly recorded diagnostic rows into an item that keeps its own dimensions or score."""
    row = next(
        (r for r in data.get(spec.items_key) or []
         if isinstance(r, dict) and getattr(find_item(spec, r.get("id") or r.get(spec.item_name_field)), "id", None) == item_id),
        None,
    )
    if row is None:
        return
    rows = [
        r for r in data.get("dimension_assessments") or []
        if isinstance(r, dict) and getattr(find_item(spec, r.get(spec.item_name_field)), "id", None) == item_id
    ]
    for suffix, block, score_key, level_key in (
        ("current", "current_dimensions", "current_score", "current_maturity"),
        ("target", "target_dimensions", "target_score", "target_maturity"),
    ):
        means = {}
        for dk in CYBER_DIMENSION_KEYS:
            vals = [float(r[f"{dk}_{suffix}"]) for r in rows if isinstance(r.get(f"{dk}_{suffix}"), (int, float))]
            if vals:
                means[dk] = round(sum(vals) / len(vals), 2)
        if not means:
            continue
        row[block] = {**(row.get(block) if isinstance(row.get(block), dict) else {}), **means}
        score = spec.derive_score_from_dimensions(row[block])
        row[score_key], row[level_key] = score, spec.score_to_level_fn(score)
        if suffix == "current":
            row["assessed"] = True
            row.pop("score_source", None)


def set_dimension(row: Dict[str, Any], when: str, key: str, value: float) -> None:
    """Sets one dimension of a diagnostic row, in the nested form too when the row uses it."""
    row[f"{key}_{when}"] = value
    if isinstance(row.get(f"{when}_dimensions"), dict):
        row[f"{when}_dimensions"][key] = value


def dimension_row_area(spec: CyberFrameworkSpec, row: Dict[str, Any]) -> Optional[str]:
    """The item ID or domain key a diagnostic row is about."""
    item = find_item(spec, row.get(spec.item_name_field) or row.get("practice") or row.get("category"))
    if item:
        return item.id
    return find_domain(spec, row.get("domain_key") or row.get("domain") or row.get("function") or row.get(spec.item_name_field))


def find_dimension_row(spec: CyberFrameworkSpec, rows: List[Any], area: Optional[str], target_group: str) -> Optional[Dict[str, Any]]:
    for row in rows:
        if isinstance(row, dict) and dimension_row_area(spec, row) == area and norm(row.get("target_group") or "Enterprise-Wide") == norm(target_group):
            return row
    return None


def upsert_record(rows: List[Any], rec: Dict[str, Any], prefix: str) -> Dict[str, Any]:
    """Adds `rec`, or updates the row it names. An ID already used by a different title gets a new ID."""
    rec = {k: v for k, v in rec.items() if v is not None}
    rid = str(rec.get("id") or "").strip()
    same_id = next((r for r in rows if isinstance(r, dict) and rid and str(r.get("id") or "").strip().lower() == rid.lower()), None)
    if same_id is not None:
        if not rec.get("title") or not same_id.get("title") or norm(rec["title"]) == norm(same_id["title"]):
            same_id.update({k: v for k, v in rec.items() if k != "id" and has_captured_value(v)})
            return same_id
        rid = ""
    rec["id"] = rid or next_record_id(rows, prefix)
    rows.append(rec)
    return rec


def _stated_hours(label_re: str, text: str) -> Optional[str]:
    """The current duration stated for a metric, as "N hrs" whatever unit it was given in."""
    ahead = leading_value(label_re, text, unit=TIME_UNIT)
    if ahead:
        return f"{to_hours(float(ahead.group(1)), re.search(TIME_UNIT, ahead.group(0)[ahead.end(1) - ahead.start():], re.IGNORECASE).group(0)):g} hrs"
    val = find_metric(label_re, text, unit=TIME_UNIT)
    if val is None:
        return None
    m = re.search(rf"\b(?:{label_re})[^;]*?(?<![\d.]){re.escape(val)}\s*({TIME_UNIT})", text, re.IGNORECASE)
    return f"{to_hours(float(val), m.group(1) if m else None):g} hrs"


def parse_metrics_from_text(spec: CyberFrameworkSpec, text: str) -> Dict[str, Any]:
    inferred: Dict[str, Any] = {}
    if not text:
        return inferred
    inferred.update({f"{spec.responses_key}.{i}": r for i, r in responses_from_text(spec, text).items()})
    # "MFA coverage: 68%" says the same as "MFA coverage 68%".
    mt = metric_clauses(re.sub(r"(?<=[A-Za-z)%])\s*[:=]\s*(?=[~<>$€£]?\s?\d)", " ", text))

    def _set_kpi(kpi_field: str, label_re: str, unit: str = "%") -> None:
        if unit == "%":
            ahead = leading_value(label_re, mt)
            val = ahead.group(1) if ahead else find_metric(label_re, mt)
        else:
            val = _stated_hours(label_re, mt)
        if val is not None:
            formatted = f"{val}%" if unit == "%" else val
            inferred[f"operational_kpis.{kpi_field}"] = formatted
            d_key, _ = spec.kpi_domain_map.get(kpi_field, ("", ""))
            if d_key:
                inferred[f"{spec.domains_key}.{d_key}.{kpi_field}"] = formatted

    _set_kpi("critical_vuln_patch_sla_percentage", r"critical\s+vuln(?:erability)?\s+(?:\d+[\s-]?days?\s+)?(?:patch|remediation)?\s*sla|patch\s+sla")
    _set_kpi("mfa_coverage_percentage", r"mfa\s+coverage|phishing[\s-]resistant\s+mfa|\bmfa\b")
    _set_kpi("edr_siem_asset_coverage_percentage", r"edr\s*/?\s*siem\s+(?:asset\s+)?coverage|edr\s+coverage|siem\s+(?:log(?:\s+source)?\s+)?coverage|log\s+source\s+coverage|endpoint\s+telemetry")
    _set_kpi("privileged_access_pam_percentage", r"pam\s+coverage|privileged\s+access\s+(?:pam|vaulted)")
    _set_kpi("phishing_simulation_click_rate_percentage", r"phishing\s+(?:simulation\s+)?click\s+rate")
    _set_kpi("backup_recovery_test_success_percentage", r"(?:verified\s+)?backup\s+(?:recovery|restore)\s+(?:test\s+)?(?:pass|success|rate|verification)|immutable\s+backup")
    _set_kpi("third_party_tier1_assessed_percentage", r"third[\s-]party\s+(?:tier[\s-]?1\s+)?assessed|vendor\s+assessment\s+coverage")
    _set_kpi("asset_inventory_completeness_percentage", r"asset\s+inventory\s+(?:completeness|coverage)")
    _set_kpi("mttd_hours", r"\bmttd\b|mean\s+time\s+to\s+detect", unit="hrs")
    _set_kpi("mttr_containment_hours", r"\bmttr\b|mean\s+time\s+to\s+contain", unit="hrs")

    spend = find_money(r"(?:cyber[\s-]*)?security\s+(?:program\s+)?(?:spend(?:ing)?|budget)", mt)
    if spend:
        inferred["executive_summary.annual_security_spend_estimate"] = spend
    ale = find_money(r"cyber\s+risk\s+exposure|annualized\s+loss\s+expectancy|\bale\b", mt)
    if ale:
        inferred["executive_summary.annual_cyber_risk_exposure_estimate"] = ale

    m = re.search(r"(?:organization name|company name|legal name)[\s:to]+([A-Za-z0-9\s,\.\-&]+?)(?:\.|$|\n|,)", text, re.IGNORECASE)
    if m and len(m.group(1).strip()) > 2:
        inferred["document_metadata.organization_name"] = m.group(1).strip()

    return inferred


def _parse_scope_filters_from_text(spec: CyberFrameworkSpec, text: str) -> Dict[str, Any]:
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

    # Only names of real areas are taken: "remove the shared admin accounts" is not a scope change.
    for key, verbs in (
        ("exclude_areas", r"exclude|omit|remove|drop|filter\s+out|hide"),
        ("include_areas", r"only\s+(?:include|keep|show|assess)|scope\s+(?:only\s+)?to|limit\s+(?:the\s+)?(?:assessment|scope)\s+to"),
    ):
        for m in re.finditer(rf"\b(?:{verbs})\s+([^.;\n]+(?:\.[A-Z]{{2}}[^.;\n]*)*)", text, re.IGNORECASE):
            clause = re.sub(r"\bonly\b|\b(?:from|in|of)\s+(?:the\s+|this\s+|our\s+)?(?:report|spreadsheet|workbook|deck|presentation|assessment|scope|deliverables?)\b.*$", "", m.group(1), flags=re.IGNORECASE)
            out[key].extend(_scope_terms(spec, clause))
    return out


def _scope_terms(spec: CyberFrameworkSpec, clause: str) -> List[str]:
    """Area names in "WORKFORCE and Third-Party Risk". A name may itself contain "," or "and"."""
    def known(term: str) -> bool:
        return bool(find_domain(spec, term) or norm(term) in _known_item_names(spec))

    parts = [p.strip("\"'") for p in re.split(r"(\s*,\s*and\s+|\s*,\s*|\s+(?:and|plus|&)\s+)", clause.strip())]
    words = parts[::2]  # the separators in between are kept to rebuild a name that spans them
    terms: List[str] = []
    i = 0
    while i < len(words):
        for j in range(len(words), i, -1):
            joined = "".join(parts[2 * i:2 * j - 1]).strip()
            if known(joined):
                terms.append(joined)
                i = j
                break
        else:
            i += 1
    return terms


def _known_item_names(spec: CyberFrameworkSpec) -> set:
    return {norm(n) for p in spec.practices for n in (p.id, p.name, p.short_name, *p.aliases)}


def _validate_field_updates(spec: CyberFrameworkSpec, field_updates: Optional[Dict[str, Any]]) -> List[str]:
    """Pre-validates dotted field_updates for scale ranges and maturity level enums."""
    errs: List[str] = []
    if not isinstance(field_updates, dict):
        return errs
    valid_levels = {lvl.lower() for lvl in spec.maturity_levels}
    for path, val in field_updates.items():
        if path.startswith(f"{spec.responses_key}."):
            given = val.get("response") if isinstance(val, dict) else val
            errs.extend(response_issues(spec, {spec.responses_key: [{"id": path.split(".", 1)[1], "response": given}]}))
            continue
        if val is None or (isinstance(val, str) and not val.strip()):
            continue
        leaf = path.split(".")[-1]
        if leaf in ("maturity_score", "target_maturity_score", "future_maturity_score", "industry_benchmark_score", "current_score", "target_score"):
            err = _validate_numeric_in_range(val, spec.score_min, spec.score_max, path, leaf, spec.scale_range_hint)
            if err:
                errs.append(err)
        elif path == f"{spec.weights_key}.preset":
            if preset_key(spec, val) is None:
                errs.append(f"{path}: {val!r} is not a weighting preset ({', '.join(spec.weighting_presets)}).")
        elif leaf in CYBER_OPERATIONAL_KPI_BENCHMARKS and kpi_range_issue(leaf, val):
            errs.append(f"{path}: {kpi_range_issue(leaf, val)}.")
        elif leaf in ("overall_maturity", "maturity") and isinstance(val, str):
            if val.strip().lower() not in valid_levels:
                errs.append(f"{path}: '{val}' is not a valid {spec.short_name} maturity level ({', '.join(spec.maturity_levels)}).")
    return errs


def _row_name(spec: CyberFrameworkSpec, row: Dict[str, Any]) -> str:
    keys = (spec.item_name_field, "practice", "category", "name", "id")
    return next((str(row[k]).strip() for k in keys if row.get(k)), "")


def _rating_rows(spec: CyberFrameworkSpec, data: Dict[str, Any], ids: Iterable[str]) -> List[Dict[str, Any]]:
    ids = set(ids)
    return [
        {"id": r["id"], "score": r["current_score"], "level": spec.level_title(spec.score_to_level_fn(r["current_score"]))}
        for r in data.get(spec.items_key) or []
        if isinstance(r, dict) and r.get("id") in ids and isinstance(r.get("current_score"), (int, float))
    ]


def _ratings(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Any]:
    return {str(r.get("id")): (r.get("current_score"), r.get("target_score"), r.get("notes"), r.get("current_situation"), r.get("evidence"))
            for r in data.get(spec.items_key) or [] if isinstance(r, dict)}


_FILE_NAMES = {"docx": "Word report", "pptx": "slide deck", "xlsx": "Excel workbook"}
_FILE_WORDS = {
    "docx": r"\bword\b|\bdocx\b|\breport\b",
    "pptx": r"\bdeck\b|\bpower\s?point\b|\bpptx?\b|\bpresentation\b|\bslides?\b",
    "xlsx": r"\bexcel\b|\bworkbook\b|\bspreadsheet\b|\bxlsx\b",
}


def _files_asked_for(request: str) -> set:
    """The kinds of file a request asks to rebuild by name, such as "regenerate the Word report and Excel workbook"."""
    asked: set = set()
    for part in re.findall(r"\b(?:re-?generat|re-?build|re-?creat|re-?export|refresh)\w*\b([^.;\n]*)", request or "", re.IGNORECASE):
        asked |= {kind for kind, words in _FILE_WORDS.items() if re.search(words, part, re.IGNORECASE)}
    return asked


def _saved_file(spec: CyberFrameworkSpec, org_name: str, kind: str) -> str:
    """Where this assessment's file of that kind is kept."""
    if kind == "xlsx":
        return paths.output_path(spec.xlsx_filename)
    if kind == "pptx":
        safe_org = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in org_name).strip("_")
        return paths.output_path(f"{safe_org}_{spec.short_name.replace(' ', '_')}_Executive_Deck.pptx")
    ending = "C2M2_Maturity_Assessment" if spec.schema_type == "c2m2" else "NIST_CSF_2_0_Assessment"
    return paths.output_path(f"{safe_filename_component(org_name)}_{ending}.docx")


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
    parse_scope: bool = True,
    regenerate_report: bool = True,
    regenerate_deck: bool = True,
    regenerate_spreadsheet: bool = True,
) -> Dict[str, Any]:
    """Applies validated updates to the saved cybersecurity assessment and regenerates
    Word (.docx), PowerPoint (.pptx), and Excel (.xlsx) in lockstep.

    `parse_scope=False` stops an interview answer that says "exclude" from changing the scope."""
    original = load_master_json(spec)
    data = copy.deepcopy(original)
    before = snapshot_cyber_ratings(spec, data)

    given_fields, given_rows, field_problems = sort_field_updates(spec, data, field_updates)
    field_updates = given_fields if isinstance(field_updates, dict) else None
    item_updates = [*(item_updates or []), *given_rows.get("item_updates", [])]
    item_updates = [_plain_item_row(spec, row) for row in item_updates]
    dimension_updates = [*(dimension_updates or []), *given_rows.get("dimension_updates", [])]
    findings_to_add = [*(findings_to_add or []), *given_rows.get("findings_to_add", [])]
    recommendations_to_add = [*(recommendations_to_add or []), *given_rows.get("recommendations_to_add", [])]
    interview_updates = [*(interview_updates or []), *given_rows.get("interview_updates", [])]
    logger.info(
        "%s update: request=%r, fields=%s, items=%s, dimensions=%d, exclude=%s, include=%s, filter_uncovered=%s",
        spec.short_name, (update_request or "")[:200], sorted(field_updates or {}),
        [_row_name(spec, u) or u.get("id") for u in item_updates if isinstance(u, dict)], len(dimension_updates),
        exclude_areas or [], include_areas or [], filter_uncovered,
    )

    # A score written in the request counts like a structured one, unless that item is already in the structured updates.
    structured = {i.id for u in item_updates or [] if isinstance(u, dict) for i in [find_item(spec, _row_name(spec, u)) or find_item(spec, u.get("id"))] if i}
    item_updates = [*(item_updates or []), *(
        {"id": i, "current_score": score} for i, score in item_scores_from_text(spec, update_request).items() if i not in structured
    )]

    # 1. Pre-validate all numeric scores BEFORE mutating/persisting anything
    validation_errors: List[str] = [*field_problems, *_validate_field_updates(spec, field_updates)]
    for row in (item_updates or []):
        if not isinstance(row, dict):
            continue
        label = _row_name(spec, row) or "item"
        if find_item(spec, label) is None and find_item(spec, row.get("id")) is None:
            validation_errors.append(f"'{label}' is not one {spec.short_name} {spec.item_text}: give its ID or full name.")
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
        label = _row_name(spec, row) or str(row.get("domain_key") or row.get("domain") or row.get("function") or "dimension row")
        if find_item(spec, label) is None and find_domain(spec, label) is None:
            validation_errors.append(
                f"'{label}' is not one {spec.short_name} {spec.item_text} or {spec.group_label_singular.lower()}: give its ID or full name."
            )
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
        logger.info("%s update refused: %s", spec.short_name, "; ".join(validation_errors))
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
            set_field(spec, data, path, val)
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

        sf = _parse_scope_filters_from_text(spec, update_request if parse_scope else "")
        filter_uncovered = filter_uncovered or sf["filter_uncovered"]
        exclude_areas = [*(exclude_areas or []), *sf["exclude_areas"]]
        include_areas = [*(include_areas or []), *sf["include_areas"]]

    # 3. Structured field_updates. An answer to a question about one item rates that item.
    if isinstance(field_updates, dict):
        for path, val in field_updates.items():
            set_field(spec, data, path, val)
            updated_fields.append(path)
        rate_answered_items(spec, data, field_updates)

    # 4. Practice / Category score updates
    if item_updates:
        items_list = data.setdefault(spec.items_key, [])
        for upd in item_updates:
            if not isinstance(upd, dict):
                continue
            p_spec = find_item(spec, _row_name(spec, upd)) or find_item(spec, upd.get("id"))
            canon_name = p_spec.name
            target_row = next(
                (r for r in items_list if isinstance(r, dict)
                 and (find_item(spec, r.get("id")) or find_item(spec, _row_name(spec, r))) == p_spec),
                None,
            )
            if target_row is None:
                target_row = {
                    "id": p_spec.id,
                    spec.item_name_field: canon_name,
                    "name": canon_name,
                    "domain": spec.domain_display_names.get(p_spec.domain_key, ""),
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
            name = _row_name(spec, upd)
            p_spec = find_item(spec, name)
            d_key = None if p_spec else find_domain(spec, name or upd.get("domain_key") or upd.get("domain") or upd.get("function"))
            tg = str(upd.get("target_group") or "Enterprise-Wide").strip()
            target_row = find_dimension_row(spec, dims_list, p_spec.id if p_spec else d_key, tg)
            if target_row is None:
                target_row = {
                    **({spec.item_name_field: p_spec.name} if p_spec else {"domain": spec.domain_display_names[d_key], "domain_key": d_key}),
                    "target_group": tg,
                    "date": datetime.date.today().isoformat(),
                }
                dims_list.append(target_row)
            canon_name = p_spec.name if p_spec else spec.domain_display_names[d_key]
            c_in = upd.get("current_dimensions") if isinstance(upd.get("current_dimensions"), dict) else {}
            t_in = upd.get("target_dimensions") if isinstance(upd.get("target_dimensions"), dict) else {}
            for dk in CYBER_DIMENSION_KEYS:
                cv = upd.get(f"{dk}_current", c_in.get(dk, upd.get(dk)))
                if cv is not None and str(cv).strip() != "":
                    set_dimension(target_row, "current", dk, float(cv))
                tv = upd.get(f"{dk}_target", t_in.get(dk))
                if tv is not None and str(tv).strip() != "":
                    set_dimension(target_row, "target", dk, float(tv))
            if upd.get("notes"):
                target_row["notes"] = str(upd["notes"]).strip()
            if p_spec:
                sync_item_dimensions(spec, data, p_spec.id)
            updated_fields.append(f"dimension_assessments.{canon_name}")

    # 6. Findings, Recommendations, Stakeholder Interviews
    if findings_to_add:
        f_list = data.setdefault("observations_and_findings", [])
        for f in findings_to_add:
            if not isinstance(f, dict):
                continue
            upsert_record(f_list, f, "FIND")
            updated_fields.append("observations_and_findings")

    if recommendations_to_add:
        r_list = data.setdefault("actionable_recommendations", [])
        for r in recommendations_to_add:
            if not isinstance(r, dict):
                continue
            upsert_record(r_list, r, "REC")
            updated_fields.append("actionable_recommendations")

    if interview_updates:
        si_list = data.setdefault("stakeholder_interviews", [])
        for si in interview_updates:
            if isinstance(si, dict):
                upsert_record(si_list, si, "SI")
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
                    dom["suggested_score"] = ar["suggested_score"]
                    updated_fields.append(f"{spec.domains_key}.{dk}.maturity")

    # 8. Scope filtering
    pruned = {"removed_domains": [], "removed_items": [], "unresolved_areas": []}
    if filter_uncovered or exclude_areas or include_areas:
        pruned = prune_uncovered_areas(
            spec,
            data,
            filter_uncovered=filter_uncovered,
            exclude_areas=exclude_areas,
            include_areas=include_areas,
        )

    stated = {
        item.id: float(u["current_score"]) for u in (item_updates or []) if isinstance(u, dict) and u.get("current_score") not in (None, "")
        for item in [find_item(spec, _row_name(spec, u)) or find_item(spec, u.get("id"))] if item
    }
    for u in dimension_updates or []:
        item = find_item(spec, _row_name(spec, u)) if isinstance(u, dict) else None
        row = next((r for r in data.get(spec.items_key) or [] if item and isinstance(r, dict) and r.get("id") == item.id), {})
        derived = spec.derive_score_from_dimensions(row.get("current_dimensions") or {})
        if item and derived is not None:
            stated.setdefault(item.id, derived)
    warnings = overridden_scores(spec, data, stated)
    not_used = bool(warnings)
    if update_request:
        unknown = unknown_ids_in_text(spec, update_request)
        if unknown and data == original and not apply_suggested_ratings:
            return {"status": "ERROR", "error": " ".join(unknown), "validation_errors": unknown, "saved": False}
        warnings += unknown
        if data == original and not warnings:
            files_only = bool(re.search(r"\b(?:re-?generat|re-?build|re-?creat|re-?export|refresh)", update_request, re.IGNORECASE))
            if not (updated_fields or filter_uncovered or exclude_areas or include_areas or files_only):
                first = spec.practices[0].id
                logger.info("%s update: no value recognized", spec.short_name)
                return {
                    "status": "NOT_APPLIED",
                    "saved": False,
                    "message": (
                        "No value was recognized in this request, so nothing changed. Call this tool again now with the value as a structured update, "
                        f"for example field_updates={{\"{spec.items_key}.{first}.current_score\": 2.0}}. Do not ask the user to rephrase it."
                    ),
                    "pruned": pruned,
                    "warnings": ["Nothing changed: no value was recognized in this request."],
                }
            warnings.append(
                "Nothing changed: the saved assessment already has these values." if updated_fields else
                "No rating or value changed; the files were rebuilt from the saved assessment." if files_only else
                "Nothing was removed: no area matched this scope filter."
            )

    # 9. Sync typed executive numbers
    sync_typed_executive_fields(data, updated_fields)
    text_note = mark_replaced_figures(original, data, ("operational_kpis", spec.domains_key, "executive_summary"))

    # 10. Recalculate & persist
    recalculate_maturities_and_score(spec, data, before=before, updated_fields=updated_fields)
    if not_used and _ratings(spec, data) == _ratings(spec, original) and all(f.startswith(f"{spec.items_key}.") for f in updated_fields):
        logger.info("%s update not applied: %s", spec.short_name, " ".join(warnings))
        # Called a success, this gets reported to the user as "the score is now 2.0".
        return {
            "status": "NOT_APPLIED",
            "saved": False,
            "message": "The score was not applied and the rating has not changed. " + " ".join(warnings)
            + ("" if (data.get("guided_interview_state") or {}).get("started_at") else " No guided interview is in progress: do not call the next-question tool or ask an interview question."),
            "item_ratings": _rating_rows(spec, data, set(stated)),
            "maturity_score": (data.get("executive_summary") or {}).get("maturity_score"),
            "overall_maturity": (data.get("executive_summary") or {}).get("overall_maturity"),
            "warnings": warnings,
        }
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
    # Other files are left alone when the request names some, unless they exist: those would then show old ratings.
    asked = _files_asked_for(update_request)
    also: List[str] = []

    def _wanted(kind: str, flag: bool) -> bool:
        if not flag or not asked or kind in asked:
            return flag
        if data == original or not os.path.exists(_saved_file(spec, org_name, kind)):
            return False
        also.append(kind)
        return True

    if _wanted("docx", regenerate_report):
        try:
            from process_toolkit.docgen.generation import create_standard_doc_from_file
            regenerated["docx"] = create_standard_doc_from_file(org_name, schema_type=spec.schema_type)
        except Exception as e:
            regenerated["docx_error"] = str(e)
    if _wanted("pptx", regenerate_deck):
        try:
            from process_toolkit.docgen.presentation import create_executive_deck
            regenerated["pptx"] = create_executive_deck(org_name, schema_type=spec.schema_type)
        except Exception as e:
            regenerated["pptx_error"] = str(e)
    if _wanted("xlsx", regenerate_spreadsheet):
        try:
            xl = export_spreadsheet(spec, data=data, blank_template=False)
            if xl.get("status") == "SUCCESS":
                regenerated["xlsx"] = xl["file_path"]
        except Exception as e:
            regenerated["xlsx_error"] = str(e)

    touched = {*stated, *(p.item_id for p in spec.sub_practices if f"{spec.responses_key}.{p.id}" in updated_fields)}
    item_ratings = _rating_rows(spec, data, touched)

    resolved_w = resolve_weights(spec, data)
    diagnosis = diagnose_missing_fields(spec, data)
    return {
        "status": "SUCCESS",
        "saved": True,
        "persist_message": persist_msg,
        "updated_fields": updated_fields,
        "maturity_score": (data.get("executive_summary") or {}).get("maturity_score"),
        "overall_maturity": (data.get("executive_summary") or {}).get("overall_maturity"),
        "item_ratings": item_ratings,
        "weights_summary": format_domain_weights_note(spec, resolved_w),
        "pruned": pruned,
        "warnings": warnings,
        **({"text_note": text_note} if text_note else {}),
        "regenerated_artifacts": regenerated,
        **({"files_note": (
            f"The user did not ask for the {' and '.join(_FILE_NAMES[k] for k in also)}. Say that it was rebuilt too, because the existing one would no longer match the saved assessment."
        )} if also else {}),
        "chart_blocks": diagnosis["chart_blocks"],
        "domain_ratings_table": diagnosis["domain_ratings_table"],
    }
