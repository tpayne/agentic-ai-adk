"""Lockstep Deterministic Update & Recalculation Engine for Vendor-Neutral
IT Service Management (ITSM) Maturity Assessments.

Mirrors `finops/update.py`:
- Applies natural-language metric/weight updates and structured `field_updates`.
- Evaluates EVERY scored choice + numeric question across all 8 domains using
  the exact Excel formula evaluators from `spreadsheet.py` (preserving observed-vs-claimed
  discrepancy parsing).
- Keeps typed `executive_summary` numeric fields synchronized with display strings.
- Regenerates Word report and Excel workbook in lockstep when requested.
"""

from __future__ import annotations

import copy
import datetime
import logging
import os
import re
from typing import Any, Dict, Iterable, List, Optional

from process_toolkit import paths
from process_toolkit.assessment.guards import files_note, flatten_sections, is_preset_field, unused_field_problems
from process_toolkit.assessment.quoted_figures import mark_replaced_figures
from process_toolkit.assessment.views import saved_rating_views
from process_toolkit.assessment.ratings import RatingSnapshot, domains_to_rerate, mark_calculated_ratings, snapshot_ratings
from process_toolkit.assessment.text_metrics import find_metric_either_way, find_money, metric_clauses, next_record_id
from process_toolkit.schema.itsm_maturity_json import (
    load_itsm_maturity_template,
    load_master_itsm_maturity_json,
    persist_final_itsm_maturity_json,
)

from .spreadsheet import (
    ID_TO_ITEM,
    ID_TO_TARGET_FIELD,
    _eval_choice_maturity_formula,
    _eval_numeric_maturity_formula,
    _extract_clean_number,
    _get_nested_val,
    _set_nested_val,
    export_itsm_maturity_spreadsheet,
    parse_money_to_usd,
    parse_pct_range,
    parse_ticket_count,
)
from .taxonomy import (
    DOMAIN_DISPLAY_NAMES,
    MATURITY_SCORE_MAP,
    PRACTICE_ALIASES,
    domain_effective_weight,
    score_to_maturity_level,
)
from .validation import get_captured_organization_name, prune_uncovered_itsm_maturity_areas
from .weights import (
    DEFAULT_PRACTICE_WEIGHTS,
    DEFAULT_SCORECARD_AREA_WEIGHTS,
    WEIGHTING_PRESETS,
    apply_weight_updates,
    compute_weighted_average,
    format_domain_weights_note,
    resolve_preset_name,
    resolve_weights,
)

logger = logging.getLogger("ProcessArchitect.ItsmMaturityUpdate")


def _extract_observed_metric_number(val: Any) -> Optional[float]:
    """Prefers observed/empirical telemetry figures in strings like
    '75% (Claimed) vs 61.5% (Observed in Ticket CSV)'."""
    if isinstance(val, str):
        text = val.strip()
        if re.search(r"\b(?:observed|actual|telemetry|csv|empirical)\b", text, re.IGNORECASE):
            m_before = re.search(
                r"(\d+(?:\.\d+)?)\s*%?\s*\(\s*(?:observed|actual|telemetry|csv|empirical)",
                text,
                re.IGNORECASE,
            )
            if m_before:
                return float(m_before.group(1))
            m_after = re.search(
                r"\b(?:observed|actual|telemetry|csv|empirical)[^0-9]{0,20}(\d+(?:\.\d+)?)",
                text,
                re.IGNORECASE,
            )
            if m_after:
                return float(m_after.group(1))
    return _extract_clean_number(val)


def _domain_field_scores(data: Dict[str, Any], domain_key: str) -> List[float]:
    """Scores Capability Maturity questions mapped to `service_management_domains.<domain_key>`
    strictly separating Capability Maturity (choice/practice governance questions) from
    Operational Performance KPIs (numeric outcomes like FCR, MTTR, CFR, SLA)."""
    prefix = f"service_management_domains.{domain_key}."
    seen_ids: set = set()
    cap_scores: List[float] = []
    for item in ID_TO_ITEM.values():
        iid = item.get("id")
        if iid in seen_ids:
            continue
        seen_ids.add(iid)
        target = item.get("target_field", "")
        if not target.startswith(prefix):
            continue
        # Only Capability Maturity items drive Capability Maturity scores (Item 1 separation)
        if item.get("measurement_class") == "operational_kpi":
            continue
        answer = _get_nested_val(data, target)
        if answer is None or not str(answer).strip():
            continue
        ans_str = str(answer).strip()
        mat: Optional[str] = None
        if item.get("choices"):
            mat = _eval_choice_maturity_formula(item, ans_str)
        elif "{row}" in str(item.get("maturity_formula") or ""):
            num = _extract_observed_metric_number(ans_str)
            mat = _eval_numeric_maturity_formula(item, num)
        if mat in MATURITY_SCORE_MAP:
            cap_scores.append(MATURITY_SCORE_MAP[mat])
    return cap_scores


def _snapshot_ratings(data: Dict[str, Any]) -> Dict[str, RatingSnapshot]:
    return snapshot_ratings(data, "service_management_domains", _domain_field_scores)


def _recalculate_maturities_and_score(
    data: Dict[str, Any],
    before: Optional[Dict[str, RatingSnapshot]] = None,
    updated_fields: Iterable[str] = (),
) -> None:
    """Recalculates domain maturities via multi-question averaging and
    updates `executive_summary.maturity_score` and `overall_maturity` using
    continuous domain averages (matching Excel Scorecard K10:K17 exactly).

    Every domain is re-rated unless `before` (from `_snapshot_ratings`) is given, in which
    case only those the update affected are; see `domains_to_rerate`."""
    domains = data.setdefault("service_management_domains", {})
    continuous_domain_scores: Dict[str, float] = {}
    scores = {k: _domain_field_scores(data, k) for k, v in domains.items() if isinstance(v, dict)}
    rerate = domains_to_rerate(
        data, "service_management_domains", scores, MATURITY_SCORE_MAP, before, updated_fields
    )
    for d_key, d_scores in scores.items():
        if not d_scores:
            continue
        mean_score = sum(d_scores) / len(d_scores)
        level = score_to_maturity_level(mean_score)
        if d_key in rerate:
            domains[d_key]["maturity"] = level
        # A kept rating that differs from the calculated one counts at its own value below.
        if domains[d_key].get("maturity") == level:
            continuous_domain_scores[d_key] = mean_score

    resolved_w = resolve_weights(data)
    sc_weights = resolved_w["scorecard_area_weights"]
    weighted_pairs: List[tuple] = []
    for d_key, d_val in domains.items():
        if isinstance(d_val, dict):
            if d_key in continuous_domain_scores:
                weighted_pairs.append((continuous_domain_scores[d_key], domain_effective_weight(d_key, sc_weights)))
            else:
                mat = d_val.get("maturity")
                if mat in MATURITY_SCORE_MAP:
                    weighted_pairs.append((MATURITY_SCORE_MAP[mat], domain_effective_weight(d_key, sc_weights)))

    exec_sum = data.setdefault("executive_summary", {})
    avg_score: Optional[float] = None
    # Single-source alignment: when practice_assessments or dimension_assessments exist,
    # synchronize executive_summary directly from resolve_itsm_maturity_profile (mirrors FinOps).
    if data.get("practice_assessments") or data.get("dimension_assessments"):
        try:
            from .validation import synchronize_itsm_maturity_derived_scores
            prof = synchronize_itsm_maturity_derived_scores(data)
            if isinstance(prof.get("overall_current"), (int, float)):
                avg_score = float(prof["overall_current"])
        except Exception:
            avg_score = None
    if avg_score is None:
        avg_score = compute_weighted_average(weighted_pairs)
        if avg_score is not None:
            exec_sum["maturity_score"] = avg_score
            exec_sum["overall_maturity"] = score_to_maturity_level(avg_score)


def _parse_weight_updates_from_text(text: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "preset": None,
        "domain_updates": {},
        "practice_updates": {},
        "scorecard_updates": {},
    }
    if not text or not re.search(r"weight|preset|equal|unweighted", text, re.IGNORECASE):
        return result

    tl = text.lower()
    if re.search(r"regulated\s+bank|banking\s+weight|financial\s+services\s+weight", tl):
        result["preset"] = "regulated_banking"
    elif re.search(r"public\s+sector|government\s+weight", tl):
        result["preset"] = "public_sector"
    elif re.search(r"healthcare|clinical\s+weight|hospital\s+weight", tl):
        result["preset"] = "healthcare"
    elif re.search(r"saas|digital[\s-]native", tl):
        result["preset"] = "saas_digital_native"
    elif re.search(r"high[\s-]velocity|devops\s+weight|sre\s+weight", tl):
        result["preset"] = "high_velocity_devops"
    elif re.search(r"equal\s+weight|unweighted", tl):
        result["preset"] = "equal"
    elif re.search(r"default\s+weight|reset\s+.*weight", tl):
        result["preset"] = "enterprise_default"

    for dom_key, disp in DOMAIN_DISPLAY_NAMES.items():
        pat = rf"(?:weight\s+(?:of\s+|for\s+)?)?{re.escape(disp)}[\s\w]*?(?:weight|at|to|=|:)\s*(?:to\s+|at\s+)?(\d+(?:\.\d+)?)\s*%"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            result["domain_updates"][dom_key] = float(m.group(1))

    for p_name in DEFAULT_PRACTICE_WEIGHTS:
        pat = rf"(?:weight\s+(?:of\s+|for\s+)?)?{re.escape(p_name)}(?:\s+weight)?\s*(?:to|at|=|:|is)\s*(\d+(?:\.\d+)?)\s*%"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            result["practice_updates"][p_name] = float(m.group(1))

    for alias, canon in PRACTICE_ALIASES.items():
        if canon in result["practice_updates"]:
            continue
        pat = rf"(?:weight\s+(?:of\s+|for\s+)?)?{re.escape(alias)}(?:\s+weight)?\s*(?:to|at|=|:|is)\s*(\d+(?:\.\d+)?)\s*%"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            result["practice_updates"][canon] = float(m.group(1))

    for smm_id in DEFAULT_SCORECARD_AREA_WEIGHTS:
        pat = rf"{re.escape(smm_id)}(?:\s+weight)?\s*(?:to|at|=|:|is)\s*(\d+(?:\.\d+)?)\s*%"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            result["scorecard_updates"][smm_id] = float(m.group(1))

    return result


def _parse_metrics_from_text(text: str) -> Dict[str, Any]:
    inferred: Dict[str, Any] = {}
    if not text:
        return inferred

    metric_text = metric_clauses(text)

    def _set_metric(path: str, label: str, unit: str = "%") -> None:
        value = find_metric_either_way(label, metric_text, unit=unit)
        if value is not None:
            inferred[f"service_management_domains.{path}"] = f"{value}%" if unit == "%" else value

    _set_metric("service_desk_and_experience.first_contact_resolution_percentage", r"fcr|first[\s-]contact\s+resolution")
    _set_metric("service_desk_and_experience.self_service_deflection_percentage", r"self[\s-]service\s+deflection|deflection")
    _set_metric(
        "incident_and_event_ops.p1_mttr_minutes",
        r"p1\s+mttr|major\s+incident\s+mttr|mttr",
        unit=r"(?:minutes?|mins?|m)\b",
    )
    _set_metric("change_and_release.change_failure_rate_percentage", r"cfr|change\s+failure\s+rate")
    _set_metric("change_and_release.standard_automated_change_percentage", r"standard\s+(?:automated\s+)?change")
    _set_metric("cmdb_and_asset_mgmt.cmdb_accuracy_percentage", r"cmdb\s+(?:accuracy|health)")
    _set_metric("service_levels_and_resilience.sla_attainment_percentage", r"sla\s+attainment|sla\s+compliance")
    _set_metric("problem_and_improvement.repeat_incident_rate_percentage", r"repeat\s+incident")

    spend = find_money(r"annual\s+(?:it\s+)?ops\s+spend|it\s+operations\s+spend|annual\s+spend", metric_text)
    if spend:
        inferred["executive_summary.annual_it_ops_spend_estimate"] = spend

    m = re.search(r"(?:organization name|company name|legal name)[\s:to]+([A-Za-z0-9\s,\.\-&]+?)(?:\.|$|\n|,)", text, re.IGNORECASE)
    if m:
        org = m.group(1).strip()
        if len(org) > 2:
            inferred["document_metadata.organization_name"] = org

    return inferred


# "Drop CFR to 8%" and "remove the finding about CAB" use the same verbs as "drop CMDB", but
# neither asks for an area of the assessment to be deleted.
_NOT_A_SCOPE_AREA_RE = re.compile(
    r"\d\s*%|\b(?:to|by|from|below|under)\s+\$?\d"
    r"|\b(?:findings?|recommendations?|risks|actions|roadmap)\b"
    r"|\b(?:mttr|fcr|cfr|rates?|percentage|deflection|accuracy|attainment|spend|costs?|volume)\b"
    r"|^(?:update|set|add|increase|decrease|raise|lower|reduce|improve|apply|record|save|regenerate|change\s+the)\b",
    re.IGNORECASE,
)


def _parse_scope_filters_from_text(text: str) -> Dict[str, Any]:
    """Detects natural-language requests to filter out uncovered/unassessed areas,
    exclude specific domains/practices, or scope the assessment to specific areas."""
    out: Dict[str, Any] = {
        "filter_uncovered": False,
        "exclude_areas": [],
        "include_areas": [],
    }
    if not text:
        return out

    tl = text.lower()
    if re.search(
        r"\b(?:filter\s+out|remove|omit|drop|exclude|hide|prune|strip)\b[^.\n]{0,40}\b(?:uncovered|unassessed|missing|empty|not\s+assessed|not\s+covered|blank)\b"
        r"|\bonly\s+(?:include|show|keep)\s+(?:covered|assessed|captured)\b",
        tl,
    ):
        out["filter_uncovered"] = True

    def _split_terms(raw_clause: str) -> List[str]:
        # Strip trailing filler like "from the report/assessment/assets/deliverables"
        cleaned = re.sub(
            r"\b(?:from|in|of)\s+(?:the\s+)?(?:generated\s+)?(?:report|spreadsheet|workbook|deck|presentation|assets?|deliverables?|assessment|outputs?).*$",
            "",
            raw_clause,
            flags=re.IGNORECASE,
        ).strip(" .;,")
        parts = re.split(r"\s*(?:,|/|&|\band\b|\bplus\b)\s*", cleaned, flags=re.IGNORECASE)
        skip_generic = {
            "uncovered", "unassessed", "missing", "empty", "blank", "areas", "domains",
            "practices", "items", "sections", "uncovered areas", "unassessed areas",
            "missing areas", "missing items", "not covered", "not assessed",
        }
        terms = []
        for p in parts:
            t = p.strip(" .;,\"'")
            if t and len(t) >= 2 and t.lower() not in skip_generic and not _NOT_A_SCOPE_AREA_RE.search(t):
                terms.append(t)
        return terms

    # Explicit exclusions: "exclude CMDB and SIAM", "filter out Problem Management, Asset Management"
    for m in re.finditer(
        r"\b(?:exclude|omit|remove|drop|filter\s+out|hide)\s+([^.;\n]+)",
        text,
        flags=re.IGNORECASE,
    ):
        out["exclude_areas"].extend(_split_terms(m.group(1)))

    # Explicit inclusions: "only include Incident and Change", "scope to Service Desk and Change only"
    for m in re.finditer(
        r"\b(?:only\s+(?:include|keep|show)|scope\s+(?:only\s+)?to|limit\s+(?:the\s+assessment\s+)?to)\s+([^.;\n]+)",
        text,
        flags=re.IGNORECASE,
    ):
        clause = re.sub(r"\bonly\b", "", m.group(1), flags=re.IGNORECASE)
        out["include_areas"].extend(_split_terms(clause))

    return out


_ITSM_DIMENSION_KEYS = ("governance", "process", "people", "automation", "metrics")


def _score_in_range(val: Any, low: float, high: float) -> Optional[float]:
    """``val`` as a number from ``low`` to ``high``, or None if it is not one."""
    if isinstance(val, bool):
        return None
    try:
        number = float(val)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def itsm_score_issues(
    practice_updates: Optional[List[Dict[str, Any]]],
    dimension_updates: Optional[List[Dict[str, Any]]],
) -> List[str]:
    """Every score in the updates that is not on its scale (practices 1-5, dimensions 0-4).

    Callers refuse the update on any issue. These used to be pulled into range, which
    saved a 9 as a top rating and "high" as 0."""
    issues: List[str] = []

    def check(name: str, field: str, val: Any, low: int, high: int) -> None:
        if val is not None and val != "" and _score_in_range(val, low, high) is None:
            issues.append(f"{name}: {field} is '{val}', which is not a score from {low} to {high}")

    for upd in practice_updates or []:
        if isinstance(upd, dict):
            name = str(upd.get("practice") or upd.get("name") or upd.get("id") or "Practice")
            for field in ("current_score", "target_score", "industry_benchmark"):
                check(name, field, upd.get(field), 1, 5)
    for upd in dimension_updates or []:
        if isinstance(upd, dict):
            name = str(upd.get("practice") or upd.get("name") or "Practice")
            for prefix, block in (
                ("", upd), ("current ", upd.get("current_dimensions")), ("target ", upd.get("target_dimensions")),
            ):
                for dk in _ITSM_DIMENSION_KEYS if isinstance(block, dict) else ():
                    check(name, prefix + dk, block.get(dk), 0, 4)
    return issues


def _dim_int(val: Any) -> int:
    """A checked 0-4 dimension score as a whole number; 0 when none was captured."""
    number = _score_in_range(val, 0, 4)
    return int(round(number)) if number is not None else 0


def _canon_itsm_practice(raw_name: str) -> str:
    clean = str(raw_name or "").strip()
    if not clean:
        return ""
    for alias, canon in PRACTICE_ALIASES.items():
        if alias.lower() == clean.lower():
            return canon
    for canon in DEFAULT_PRACTICE_WEIGHTS:
        if canon.lower() == clean.lower():
            return canon
    return clean


def _upsert_itsm_practices(
    data: Dict[str, Any],
    practice_updates: List[Dict[str, Any]],
) -> List[str]:
    """Upserts practice rows in `data['practice_assessments']` by id or practice name."""
    practices = data.setdefault("practice_assessments", [])
    if not isinstance(practices, list):
        practices = []
        data["practice_assessments"] = practices
    applied: List[str] = []

    for upd in practice_updates:
        if not isinstance(upd, dict):
            continue
        upd_id = str(upd.get("id") or "").strip()
        upd_name = _canon_itsm_practice(upd.get("practice") or upd.get("name") or "")
        if not upd_id and not upd_name:
            continue

        target_row = None
        for row in practices:
            if not isinstance(row, dict):
                continue
            r_id = str(row.get("id") or "").strip()
            r_name = _canon_itsm_practice(row.get("practice") or row.get("name") or "")
            if (upd_id and r_id and r_id.lower() == upd_id.lower()) or (
                upd_name and r_name and r_name.lower() == upd_name.lower()
            ):
                target_row = row
                break

        if target_row is None:
            target_row = {
                "id": upd_id or next_record_id(practices, "P"),
                "practice": upd_name or upd_id,
                "assessed": True,
            }
            practices.append(target_row)

        for k, v in upd.items():
            if k == "name":
                target_row["practice"] = _canon_itsm_practice(v)
            elif k in ("current_score", "target_score", "industry_benchmark") and v is not None:
                number = _score_in_range(v, 1, 5)
                target_row[k] = round(number, 2) if number is not None else v
                if k == "current_score":
                    target_row["assessed"] = True
            else:
                target_row[k] = v

        applied.append(f"practice_assessments.{target_row.get('practice') or target_row.get('id')}")
    return applied


def _upsert_itsm_dimensions(
    data: Dict[str, Any],
    dimension_updates: List[Dict[str, Any]],
) -> List[str]:
    """Upserts 5-Dimension rows in `data['dimension_assessments']` and calculates
    0-20 totals. Callers check the 0-4 scores first with itsm_score_issues()."""
    rows = data.setdefault("dimension_assessments", [])
    if not isinstance(rows, list):
        rows = []
        data["dimension_assessments"] = rows
    applied: List[str] = []

    for upd in dimension_updates:
        if not isinstance(upd, dict):
            continue
        p_name = _canon_itsm_practice(upd.get("practice") or upd.get("name") or "")
        if not p_name:
            continue
        group = str(upd.get("target_group") or upd.get("stakeholder_group") or "ITSM Process Owners / CoE").strip()

        target_row = None
        for row in rows:
            if not isinstance(row, dict):
                continue
            r_p = _canon_itsm_practice(row.get("practice") or "").lower()
            r_g = str(row.get("target_group") or "").strip().lower()
            if r_p == p_name.lower() and r_g == group.lower():
                target_row = row
                break

        if target_row is None:
            target_row = {
                "practice": p_name,
                "target_group": group,
                "current_dimensions": {k: 0 for k in _ITSM_DIMENSION_KEYS},
                "target_dimensions": {k: 3 for k in _ITSM_DIMENSION_KEYS},
            }
            rows.append(target_row)

        cur_src = upd.get("current_dimensions") if isinstance(upd.get("current_dimensions"), dict) else {}
        tgt_src = upd.get("target_dimensions") if isinstance(upd.get("target_dimensions"), dict) else {}

        cur_block = target_row.setdefault("current_dimensions", {k: 0 for k in _ITSM_DIMENSION_KEYS})
        for dk in _ITSM_DIMENSION_KEYS:
            if cur_src.get(dk) not in (None, ""):
                cur_block[dk] = _dim_int(cur_src[dk])
            elif upd.get(dk) not in (None, ""):
                cur_block[dk] = _dim_int(upd[dk])
            elif dk not in cur_block:
                cur_block[dk] = 0
        cur_block["total"] = sum(_dim_int(cur_block.get(dk, 0)) for dk in _ITSM_DIMENSION_KEYS)

        if tgt_src or isinstance(target_row.get("target_dimensions"), dict):
            tgt_block = target_row.setdefault("target_dimensions", {k: 3 for k in _ITSM_DIMENSION_KEYS})
            for dk in _ITSM_DIMENSION_KEYS:
                if tgt_src.get(dk) not in (None, ""):
                    tgt_block[dk] = _dim_int(tgt_src[dk])
                elif dk not in tgt_block:
                    tgt_block[dk] = 3
            tgt_block["total"] = sum(_dim_int(tgt_block.get(dk, 0)) for dk in _ITSM_DIMENSION_KEYS)

        if upd.get("notes"):
            target_row["notes"] = str(upd["notes"])
        if upd.get("evidence_source"):
            target_row["evidence_source"] = str(upd["evidence_source"])

        applied.append(f"dimension_assessments.{p_name}({group})")
    return applied


def _upsert_itsm_list_records(
    data: Dict[str, Any],
    list_key: str,
    records: List[Dict[str, Any]],
    id_prefix: str,
    title_keys: tuple = ("title", "finding", "recommendation", "role", "stakeholder_role"),
) -> List[str]:
    """Upserts findings, recommendations, or stakeholder interviews without duplicates."""
    existing = data.setdefault(list_key, [])
    if not isinstance(existing, list):
        existing = []
        data[list_key] = existing
    applied: List[str] = []

    def _pick_title(d: Dict[str, Any]) -> str:
        for tk in title_keys:
            if d.get(tk):
                return str(d[tk]).strip()
        return ""

    for rec in records:
        if not isinstance(rec, dict):
            continue
        rec_id = str(rec.get("id") or "").strip()
        rec_title = _pick_title(rec)
        if not rec_id and not rec_title:
            continue

        matched = None
        for item in existing:
            if not isinstance(item, dict):
                continue
            i_id = str(item.get("id") or "").strip()
            i_title = _pick_title(item)
            if (rec_id and i_id and i_id.lower() == rec_id.lower()) or (
                rec_title and i_title and i_title.lower() == rec_title.lower()
            ):
                matched = item
                break

        if matched is None:
            new_item = dict(rec)
            if id_prefix and not new_item.get("id"):
                new_item["id"] = next_record_id(existing, id_prefix)
            existing.append(new_item)
            applied.append(f"{list_key}.{new_item.get('id') or rec_title}")
        else:
            matched.update(rec)
            applied.append(f"{list_key}.{matched.get('id') or rec_title}")
    return applied


def _saved_views(data: Dict[str, Any]) -> Dict[str, Any]:
    from ..docgen.itsm_maturity_charts import resolve_itsm_maturity_profile

    from .taxonomy import ITSM_PRACTICES
    from .validation import _ITSM_DOMAIN_KEY_LABELS, summarize_itsm_dimension_bottlenecks

    _AREA_BY_ID = {p.id: p.domain_data_key for p in ITSM_PRACTICES}

    dimensions = summarize_itsm_dimension_bottlenecks(data).get("dimensions") or {}
    return saved_rating_views(
        "ITSM", "itsm", 5, resolve_itsm_maturity_profile(data), "practices", {name: d.get("current_avg") for name, d in dimensions.items()},
        lambda p: f"{_ITSM_DOMAIN_KEY_LABELS[_AREA_BY_ID[p['id']]]} (area level)" if p.get("scoring_basis") == "Wider service area" else "",
    )


def _resolve_preset(name: str) -> str:
    key = str(name).strip().lower().replace("-", "_").replace(" ", "_")
    canonical = resolve_preset_name(key)
    if not canonical:
        raise ValueError(f"Unknown weighting preset {name!r}. Choose one of: {', '.join(WEIGHTING_PRESETS)}.")
    return canonical


def unused_fields(field_updates: Optional[Dict[str, Any]], data: Dict[str, Any]) -> List[str]:
    """Problems with field updates that nothing in the assessment reads."""
    paths_ = [ID_TO_TARGET_FIELD.get(p, p) for p in field_updates or {} if not is_preset_field(str(p), "practice_weights")]
    return unused_field_problems(paths_, load_itsm_maturity_template(), data, "service_management_domains", ID_TO_TARGET_FIELD.values())


def update_itsm_maturity_assessment(
    update_request: str,
    field_updates: Optional[Dict[str, Any]] = None,
    regenerate_report: bool = True,
    regenerate_spreadsheet: bool = True,
    spreadsheet_output_path: Optional[str] = None,
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
    filter_uncovered: bool = False,
    regenerate_deck: Optional[bool] = None,
    practice_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    recommendations_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    apply_suggested_ratings: bool = False,
    interview_notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Updates the saved `itsm_maturity_data.json` baseline from chat interactions or structured
    updates (telemetry, practice assessments, 5-Dimension scores, findings, recommendations,
    interviews, objective suggested ratings, industry profiles, or scope filters), recalculates
    derived maturities, and regenerates Word report (.docx), PowerPoint deck (.pptx), and Excel
    workbook (.xlsx) in lockstep."""
    data = load_master_itsm_maturity_json()
    before = copy.deepcopy(data)
    ratings_before = _snapshot_ratings(data)
    field_updates = flatten_sections(field_updates, {k: v for k, v in data.items() if k != "practice_weights"})
    all_updates: Dict[str, Any] = {}
    weight_preset: Optional[str] = None
    weight_practice: Dict[str, float] = {}
    weight_domain: Dict[str, float] = {}
    weight_sc: Dict[str, float] = {}
    weight_rationale: Optional[str] = None

    if field_updates and isinstance(field_updates, dict):
        for k, v in field_updates.items():
            if isinstance(v, str) and is_preset_field(k, "practice_weights"):
                weight_preset = str(v)
            elif k == "practice_weights.rationale":
                weight_rationale = str(v)
            elif k.startswith("practice_weights.practice_weights."):
                weight_practice[k[len("practice_weights.practice_weights."):]] = float(_extract_clean_number(v) or 0.0)
            elif k.startswith("practice_weights.domain_weights."):
                weight_domain[k[len("practice_weights.domain_weights."):]] = float(_extract_clean_number(v) or 0.0)
            elif k.startswith("practice_weights.scorecard_area_weights."):
                weight_sc[k[len("practice_weights.scorecard_area_weights."):]] = float(_extract_clean_number(v) or 0.0)
            else:
                all_updates[k] = v

    nl_w = _parse_weight_updates_from_text(update_request)
    if nl_w["preset"] and not weight_preset:
        weight_preset = nl_w["preset"]
    for dk, dv in nl_w["domain_updates"].items():
        weight_domain.setdefault(dk, dv)
    for pk, pv in nl_w["practice_updates"].items():
        weight_practice.setdefault(pk, pv)
    for sk, sv in nl_w["scorecard_updates"].items():
        weight_sc.setdefault(sk, sv)

    for k, v in _parse_metrics_from_text(update_request).items():
        all_updates.setdefault(k, v)

    nl_scope = _parse_scope_filters_from_text(update_request)
    eff_filter_uncovered = bool(filter_uncovered or nl_scope["filter_uncovered"])
    eff_exclude = list(exclude_areas or []) + [x for x in nl_scope["exclude_areas"] if x not in (exclude_areas or [])]
    eff_include = list(include_areas or []) + [x for x in nl_scope["include_areas"] if x not in (include_areas or [])]
    has_scope_filter = bool(eff_filter_uncovered or eff_exclude or eff_include)

    has_weight_changes = bool(weight_preset or weight_practice or weight_domain or weight_sc or weight_rationale)
    has_structured_updates = bool(
        practice_updates
        or dimension_updates
        or findings_to_add
        or recommendations_to_add
        or interview_updates
        or apply_suggested_ratings
    )
    if not all_updates and not has_weight_changes and not has_scope_filter and not has_structured_updates:
        return {
            "status": "NOOP",
            "message": "No ITSM maturity updates specified or detected.",
            "updated_fields": [],
            "json_updated": False,
        }

    # Check if we have an organization name either in baseline or in incoming updates
    if not get_captured_organization_name(data) and "document_metadata.organization_name" not in all_updates:
        return {
            "status": "ERROR",
            "message": "Cannot update uninitialized ITSM maturity assessment: document_metadata.organization_name must be provided first.",
            "updated_fields": [],
            "json_updated": False,
        }

    score_issues = itsm_score_issues(practice_updates, dimension_updates)
    if score_issues:
        return {
            "status": "ERROR",
            "message": f"ERROR: Nothing was saved. {'; '.join(score_issues)}",
            "updated_fields": [],
            "json_updated": False,
        }

    problems = unused_fields(field_updates, data)
    if weight_preset:
        try:
            weight_preset = _resolve_preset(weight_preset)
        except ValueError as e:
            problems.append(str(e))
    if problems:
        return {
            "status": "ERROR",
            "message": "ERROR: Nothing was saved. " + "; ".join(problems),
            "updated_fields": [],
            "json_updated": False,
        }

    applied_keys: List[str] = []
    for path, val in all_updates.items():
        resolved_path = ID_TO_TARGET_FIELD.get(path, path)
        _set_nested_val(data, resolved_path, val)
        applied_keys.append(resolved_path)

    if practice_updates:
        applied_keys.extend(_upsert_itsm_practices(data, practice_updates))

    if dimension_updates:
        applied_keys.extend(_upsert_itsm_dimensions(data, dimension_updates))

    if findings_to_add:
        applied_keys.extend(_upsert_itsm_list_records(data, "observations_and_findings", findings_to_add, "FIND"))

    if recommendations_to_add:
        applied_keys.extend(_upsert_itsm_list_records(data, "actionable_recommendations", recommendations_to_add, "REC"))

    if interview_updates:
        applied_keys.extend(_upsert_itsm_list_records(data, "stakeholder_interviews", interview_updates, ""))

    suggested_summary: Optional[Dict[str, Any]] = None
    if apply_suggested_ratings:
        from .validation import suggest_itsm_maturity_rating

        suggested_summary = suggest_itsm_maturity_rating(
            json_content=data,
            interview_notes=interview_notes or update_request,
        )
        if suggested_summary.get("has_data"):
            domains_blk = data.setdefault("service_management_domains", {})
            for dr in suggested_summary.get("domain_ratings") or []:
                area_key = dr.get("area_key")
                if area_key:
                    dom_obj = domains_blk.setdefault(area_key, {})
                    if isinstance(dom_obj, dict):
                        dom_obj["maturity"] = dr.get("suggested_rating")
                        if dr.get("confidence"):
                            dom_obj["evidence_confidence"] = dr["confidence"]
                        applied_keys.append(f"service_management_domains.{area_key}.maturity")

    # Mirror updated structured KPIs between `service_management_domains.<dom>.<kpi>` and `operational_kpis.<kpi>`
    from .taxonomy import OPERATIONAL_KPI_BENCHMARKS
    kpis_blk = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else None
    doms_blk = data.get("service_management_domains") if isinstance(data.get("service_management_domains"), dict) else None
    for ap in list(applied_keys):
        if ap.startswith("service_management_domains.") and ap.count(".") == 2:
            _, d_k, f_k = ap.split(".")
            if f_k in OPERATIONAL_KPI_BENCHMARKS and isinstance(kpis_blk, dict):
                kpis_blk[f_k] = (doms_blk or {}).get(d_k, {}).get(f_k)
        elif ap.startswith("operational_kpis.") and ap.count(".") == 1:
            _, f_k = ap.split(".")
            spec = OPERATIONAL_KPI_BENCHMARKS.get(f_k)
            if spec and isinstance(doms_blk, dict) and isinstance(doms_blk.get(spec["domain_data_key"]), dict):
                doms_blk[spec["domain_data_key"]][f_k] = (kpis_blk or {}).get(f_k)

    scope_filter_summary: Optional[Dict[str, Any]] = None
    if has_scope_filter:
        data, scope_filter_summary = prune_uncovered_itsm_maturity_areas(
            data,
            exclude_areas=eff_exclude or None,
            include_areas=eff_include or None,
            drop_unassessed_practices=True,
        )
        applied_keys.append("scope_filter")

    # Sync typed executive_summary fields
    es = data.setdefault("executive_summary", {})
    if "executive_summary.annual_it_ops_spend_estimate" in applied_keys and "executive_summary.annual_it_ops_spend_usd" not in applied_keys:
        es["annual_it_ops_spend_usd"] = parse_money_to_usd(es.get("annual_it_ops_spend_estimate"))
        if es["annual_it_ops_spend_usd"] is not None and not es.get("currency"):
            es["currency"] = "USD"
    if "executive_summary.annual_ticket_volume" in applied_keys and "executive_summary.annual_ticket_volume_count" not in applied_keys:
        es["annual_ticket_volume_count"] = parse_ticket_count(es.get("annual_ticket_volume"))
    if "executive_summary.avg_cost_per_ticket" in applied_keys and "executive_summary.avg_cost_per_ticket_usd" not in applied_keys:
        es["avg_cost_per_ticket_usd"] = parse_money_to_usd(es.get("avg_cost_per_ticket"))
    if "executive_summary.estimated_efficiency_gain_percentage" in applied_keys:
        p_min, p_max = parse_pct_range(es.get("estimated_efficiency_gain_percentage"))
        if "executive_summary.estimated_efficiency_pct_min" not in applied_keys:
            es["estimated_efficiency_pct_min"] = p_min
        if "executive_summary.estimated_efficiency_pct_max" not in applied_keys:
            es["estimated_efficiency_pct_max"] = p_max

    text_note = mark_replaced_figures(before, data, ("operational_kpis", "service_management_domains", "executive_summary"))

    if has_weight_changes:
        apply_weight_updates(
            data,
            preset=weight_preset,
            practice_updates=weight_practice or None,
            domain_updates=weight_domain or None,
            scorecard_updates=weight_sc or None,
            rationale=weight_rationale,
        )
        applied_keys.append("practice_weights")

    _recalculate_maturities_and_score(data, ratings_before, applied_keys)
    mark_calculated_ratings(data, "service_management_domains", ratings_before, applied_keys)
    resolved_w = resolve_weights(data)

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    data.setdefault("document_metadata", {}).setdefault("revisions", []).append({
        "timestamp": now_iso,
        "request": update_request,
        "updated_fields": applied_keys,
    })

    persist_msg = persist_final_itsm_maturity_json(data)
    if persist_msg.startswith("ERROR:"):
        return {
            "status": "ERROR",
            "message": persist_msg,
            "updated_fields": applied_keys,
            "json_updated": False,
        }

    org = get_captured_organization_name(data) or "ITSM_Maturity"
    report_msg = None
    if regenerate_report:
        try:
            from process_toolkit.docgen.generation import create_standard_doc_from_file

            report_msg = create_standard_doc_from_file(process_name=org, schema_type="itsm_maturity")
        except Exception as e:
            report_msg = f"ERROR: Report regeneration failed: {e}"

    effective_regenerate_deck = regenerate_report if regenerate_deck is None else bool(regenerate_deck)
    deck_path = None
    if effective_regenerate_deck:
        try:
            from process_toolkit.docgen.presentation import create_executive_deck

            deck_path = create_executive_deck(process_name=org, schema_type="itsm_maturity")
        except Exception as e:
            deck_path = f"ERROR: Deck regeneration failed: {e}"

    xlsx_path = None
    if regenerate_spreadsheet:
        try:
            xlsx_path = export_itsm_maturity_spreadsheet(output_path=spreadsheet_output_path, data=data)
        except Exception as e:
            logger.warning("Spreadsheet regeneration failed: %s", e)

    return {
        "status": "SUCCESS",
        "json_updated": True,
        "updated_fields": applied_keys,
        "overall_maturity": data.get("executive_summary", {}).get("overall_maturity"),
        "maturity_score": data.get("executive_summary", {}).get("maturity_score"),
        "weights_note": format_domain_weights_note(resolved_w),
        "scope_filter_summary": scope_filter_summary,
        "suggested_rating_summary": suggested_summary,
        "report_result": report_msg,
        "deck_path": deck_path,
        "spreadsheet_path": xlsx_path,
        "rating_scale": "1 to 5",
        **({"text_note": text_note} if text_note else {}),
        "files_note": files_note(
            {"docx": regenerate_report, "pptx": effective_regenerate_deck, "xlsx": regenerate_spreadsheet},
            {"docx": report_msg, "pptx": deck_path, "xlsx": xlsx_path},
            lambda kind: any(f.lower().endswith(f".{kind}") and "itsm" in f.lower() for f in os.listdir(paths.output_path(""))),
        ),
        **_saved_views(data),
    }
