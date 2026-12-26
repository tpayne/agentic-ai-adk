"""Accepts the field names a model tends to write in place of the assessment's own.

An assessment saved as `risk_name` or `mfa_coverage_pct` is valid JSON, but every report, deck and
workbook reads `title` and `mfa_coverage_percentage`, so the content would silently go missing.
A field is only filled when it is empty; what was captured under its proper name always wins.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .areas import find_domain, find_item, former_item, norm
from .spec import CyberFrameworkSpec

_AREA = ("function", "csf_function", "target_function", "target_domain", "c2m2_domain", "area")

_RISK_FIELDS: Dict[str, Sequence[str]] = {
    "id": ("risk_id",),
    "title": ("risk_name", "risk_title", "risk", "name"),
    "domain": _AREA,
    "severity": ("risk_level", "risk_rating", "rating", "criticality"),
    "impact": ("business_impact", "exposure"),
    "mitigation": ("mitigation_plan", "mitigation_strategy", "treatment", "risk_response"),
}
_FINDING_FIELDS: Dict[str, Sequence[str]] = {
    "id": ("finding_id",),
    "title": ("finding_title", "finding", "observation", "name"),
    "domain": _AREA,
    "severity": ("risk_level", "criticality", "priority"),
    "description": ("details", "detail"),
    "business_impact": ("impact",),
    "evidence_sources": ("evidence", "sources"),
}
_RECOMMENDATION_FIELDS: Dict[str, Sequence[str]] = {
    "id": ("recommendation_id", "rec_id"),
    "title": ("recommendation_title", "recommendation", "name", "action", "description"),
    "domain": _AREA,
    "finding_id": ("related_finding", "related_finding_id", "linked_finding"),
    "priority": ("priority_level",),
    "effort": ("estimated_effort", "effort_level", "effort_estimate"),
    "horizon": ("timeframe", "timeline", "time_horizon", "target_date"),
    "owner": ("responsible_party", "responsible", "accountable", "owner_role"),
    "success_measure": ("success_metric", "success_metrics", "success_criteria"),
    "operational_impact": ("expected_impact", "expected_outcome", "impact"),
    "action_plan": ("action_steps", "implementation_steps", "steps", "actions"),
    "benefit_expected_usd": ("expected_benefit_usd",),
}
_INTERVIEW_FIELDS: Dict[str, Sequence[str]] = {
    "role": ("interviewee_role", "interviewee", "stakeholder", "title"),
    "key_insights": ("insights", "key_points", "key_takeaways", "summary", "notes"),
}
_MATRIX_FIELDS: Dict[str, Sequence[str]] = {
    "domain": _AREA,
    "current_level": ("current_maturity", "current_tier", "current_mil", "current"),
    "target_level": ("target_maturity", "target_tier", "target_mil", "target"),
    "gap_summary": ("gap", "gap_description"),
}
_ITEM_FIELDS: Dict[str, Sequence[str]] = {
    "id": ("category_id", "practice_id", "objective_id", "item_id"),
    "domain": _AREA,
    "current_score": ("maturity_score", "current_maturity_score", "tier_score", "mil_score", "score"),
    "target_score": ("target_maturity_score", "target_tier_score"),
    "current_maturity": ("implementation_tier", "current_implementation_tier", "current_tier", "current_mil", "maturity_level", "maturity", "tier", "mil"),
    "target_maturity": ("target_implementation_tier", "target_tier", "target_mil", "target_level"),
    "current_situation": ("findings", "finding", "current_state", "observations", "description", "notes"),
    "recommendation": ("recommendations",),
}
_RESPONSE_FIELDS: Dict[str, Sequence[str]] = {
    "id": ("practice_id", "subcategory_id", "practice", "subcategory"),
    "response": ("implementation", "implementation_status", "status", "answer"),
    "notes": ("evidence", "comments", "note"),
}
_ITEM_NAMES = ("category_name", "practice_name", "objective_name", "category", "practice", "objective", "name")

_SECTIONS = {
    "top_risks": _RISK_FIELDS,
    "observations_and_findings": _FINDING_FIELDS,
    "actionable_recommendations": _RECOMMENDATION_FIELDS,
    "stakeholder_interviews": _INTERVIEW_FIELDS,
    "maturity_matrix": _MATRIX_FIELDS,
}

# Each KPI is recognized by one of its word groups; a name that also has a word from _NOT_A_RESULT is left alone.
_KPI_WORDS: Dict[str, Tuple[Set[str], ...]] = {
    "critical_vuln_patch_sla_percentage": ({"patch"}, {"patching"}, {"vuln", "sla"}, {"vulnerability", "sla"}),
    "mttd_hours": ({"mttd"}, {"time", "detect"}),
    "mttr_containment_hours": ({"mttr"}, {"mttc"}, {"time", "contain"}),
    "mfa_coverage_percentage": ({"mfa"},),
    "edr_siem_asset_coverage_percentage": ({"edr"}, {"siem"}),
    "privileged_access_pam_percentage": ({"pam"}, {"privileged", "access"}),
    "phishing_simulation_click_rate_percentage": ({"phishing", "click"}, {"phish", "click"}),
    "backup_recovery_test_success_percentage": ({"backup"}, {"recovery", "success"}, {"recovery", "pass"}),
    "third_party_tier1_assessed_percentage": ({"vendors", "assessed"}, {"vendor", "assessed"}, {"suppliers", "assessed"}, {"party", "assessed"}, {"parties", "assessed"}),
    "asset_inventory_completeness_percentage": ({"asset", "inventory"},),
}
_NOT_A_RESULT = {"target", "goal", "benchmark", "previous", "prior", "baseline", "gap", "count", "minutes", "mins", "days", "usd", "cost"}


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _rename(row: Dict[str, Any], fields: Dict[str, Sequence[str]]) -> None:
    for field, aliases in fields.items():
        if not _empty(row.get(field)):
            continue
        for alias in aliases:
            if not _empty(row.get(alias)):
                row[field] = row.pop(alias)
                break


def _text(value: Any) -> Any:
    """A list of sentences as one text; anything else unchanged."""
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return " ".join(v.strip() for v in value)
    return value


def _number(value: Any) -> Any:
    if isinstance(value, str) and re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", value):
        return float(value)
    return value


def maturity_level(spec: CyberFrameworkSpec, value: Any) -> Any:
    """The scale's own label for wordings such as "Tier 2 - Risk Informed", "MIL-2" or 2; anything else unchanged."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return value
    text = re.sub(r"[^a-z0-9]", "", str(value).lower())
    for level in spec.maturity_levels:
        name = level.lower().replace(" ", "")
        if text == name[-1] or re.match(rf"{name}(?!\d)", text):
            return level
    return value


def _rename_kpis(spec: CyberFrameworkSpec, kpis: Dict[str, Any]) -> None:
    known = spec.operational_kpis()
    candidates: Dict[str, List[str]] = {}
    for key in kpis:
        words = set(norm(key.replace("_", " ")).split())
        if key in known or words & _NOT_A_RESULT:
            continue
        hits = [k for k in known if any(group <= words for group in _KPI_WORDS.get(k, ()))]
        if len(hits) == 1:
            candidates.setdefault(hits[0], []).append(key)
    for field, keys in candidates.items():
        # Two values for one KPI, such as workforce and privileged MFA, are not ours to choose between.
        if len(keys) == 1 and _empty(kpis.get(field)):
            kpis[field] = kpis.pop(keys[0])


def _lift_nested_responses(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> None:
    """Moves individual responses written inside a domain to the top-level list; other rows stay and are reported as unused."""
    domains = data.get(spec.domains_key)
    known = {p.id.lower() for p in spec.sub_practices}
    for block in domains.values() if isinstance(domains, dict) else ():
        rows = block.get(spec.responses_key) if isinstance(block, dict) else None
        if not isinstance(rows, list):
            continue
        usable = [r for r in rows if isinstance(r, dict) and str(r.get("id") or "").strip().lower() in known]
        if usable and isinstance(data.get(spec.responses_key) or [], list):
            top = data[spec.responses_key] = list(data.get(spec.responses_key) or [])
            have = {str(r.get("id") or "").strip().lower() for r in top if isinstance(r, dict)}
            top.extend(r for r in usable if str(r["id"]).strip().lower() not in have)
        rest = [r for r in rows if r not in usable]
        if rest:
            block[spec.responses_key] = rest
        else:
            block.pop(spec.responses_key)


def use_standard_field_names(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Any]:
    """Moves values saved under other field names to the names everything else reads, in-place."""
    for section, fields in _SECTIONS.items():
        rows = data.get(section)
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, dict):
                continue
            _rename(row, fields)
            if isinstance(row.get("id"), str) and "," in row["id"]:
                row["id"] = row["id"].split(",")[0].strip()  # e.g. "FIND-05,severity:High"
            if isinstance(row.get("title"), str) and row["title"].endswith(".") and not row["title"].endswith(".."):
                row["title"] = row["title"][:-1]  # titles are joined into sentences

    if spec.sub_practices:
        # Each framework has its own name for the individual responses, and models mix them up.
        _rename(data, {spec.responses_key: ("practice_responses", "subcategory_responses", "practice_assessment_responses", "subcategory_assessments")})
        rows = data.get(spec.responses_key)
        for row in rows if isinstance(rows, list) else ():
            if isinstance(row, dict):
                _rename(row, _RESPONSE_FIELDS)

        _lift_nested_responses(spec, data)

    risks = data.get("top_risks")
    for row in risks if isinstance(risks, list) else ():
        if isinstance(row, dict) and _empty(row.get("mitigation")) and not _empty(row.get("mitigation_status")):
            row["mitigation"] = f"Mitigation status: {row.pop('mitigation_status')}"

    name_field = spec.item_name_field
    rows = data.get(spec.items_key)
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict):
            continue
        _rename(row, _ITEM_FIELDS)
        _rename(row, {name_field: tuple(n for n in _ITEM_NAMES if n != name_field)})
        for field in ("current_situation", "recommendation"):
            if field in row:
                row[field] = _text(row[field])
        for field in ("current_score", "target_score"):
            if field in row:
                row[field] = _number(row[field])
        for field in ("current_maturity", "target_maturity"):
            if field in row:
                row[field] = maturity_level(spec, row[field])
        # Names from an earlier item list are converted separately, and need their old ID for it.
        if not former_item(spec, row.get(name_field)) and (_empty(row.get("id")) or _empty(row.get(name_field))):
            item = find_item(spec, row.get("id")) or find_item(spec, row.get(name_field))
            if item:
                row["id"], row[name_field] = item.id, item.name

    domains = data.get(spec.domains_key)
    if isinstance(domains, dict):
        for key in list(domains):
            d_key = find_domain(spec, key)
            if d_key and d_key != key and _empty(domains.get(d_key)):
                domains[d_key] = domains.pop(key)
        for block in domains.values():
            if isinstance(block, dict):
                _rename(block, {"maturity": ("current_maturity", "implementation_tier", "maturity_level", "tier", "mil")})
                if "maturity" in block:
                    block["maturity"] = maturity_level(spec, block["maturity"])
    summary = data.get("executive_summary")
    if isinstance(summary, dict):
        if "overall_maturity" in summary:
            summary["overall_maturity"] = maturity_level(spec, summary["overall_maturity"])
    elif isinstance(summary, str):
        data["executive_summary"] = {"executive_takeaway": summary}
    kpis = data.get("operational_kpis")
    if isinstance(kpis, dict):
        for key, value in kpis.items():
            if isinstance(value, dict) and "value" in value:
                kpis[key] = value["value"]
        _rename_kpis(spec, kpis)
        # A KPI is kept in two places. With only one filled in, its area looks unassessed and a scope filter would drop it.
        for field, (d_key, _) in spec.kpi_domain_map.items():
            block = domains.get(d_key) if isinstance(domains, dict) else None
            if isinstance(block, dict):
                if _empty(block.get(field)) and not _empty(kpis.get(field)):
                    block[field] = kpis[field]
                elif _empty(kpis.get(field)) and not _empty(block.get(field)):
                    kpis[field] = block[field]
    return data


def _shown(name: Any) -> str:
    return f"'{name}'" if name else "a row without a name"


def unused_content(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> List[str]:
    """What was captured but cannot appear in the report, deck or workbook, worded so an author can fix it."""
    out: List[str] = []
    rows = data.get(spec.items_key)
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or row.get("assessed") is False:
            continue
        label = row.get("id") or row.get(spec.item_name_field)
        if not (find_item(spec, row.get("id")) or find_item(spec, row.get(spec.item_name_field)) or former_item(spec, row.get(spec.item_name_field))):
            out.append(f"{spec.items_key}: {_shown(label)} is not one of the {len(spec.practices)} {spec.items_text}, so it is not used")
    domains = data.get(spec.domains_key)
    nested = [
        str(r.get("id") or "a row without an ID") for b in (domains.values() if isinstance(domains, dict) else ()) if isinstance(b, dict)
        for r in (b.get(spec.responses_key) if isinstance(b.get(spec.responses_key), list) else ()) if isinstance(r, dict)
    ]
    if nested and spec.sub_practices:
        out.append(
            f"{spec.domains_key}: responses for {', '.join(dict.fromkeys(nested))} are not used, because a response needs a "
            f"{spec.sub_practice_label.lower()} ID such as {spec.sub_practices[0].id}; rate a whole {spec.item_text} in {spec.items_key}"
        )
    rows = data.get("dimension_assessments")
    unusable = 0
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict) and not _dimension_scores(spec, row):
            unusable += 1
    if unusable:
        out.append(
            f"dimension_assessments: {unusable} row(s) have no usable scores; each row needs 'domain' and "
            "'current_dimensions' with governance, process, people, automation and metrics from 0 to 4"
        )
    kpis = data.get("operational_kpis")
    if isinstance(kpis, dict):
        known = spec.operational_kpis()
        extra = sorted(k for k, v in kpis.items() if k not in known and not _empty(v))
        if extra:
            out.append(f"operational_kpis: {', '.join(extra)} not recognized; the KPI names are {', '.join(known)}")
    for section in ("top_risks", "observations_and_findings", "actionable_recommendations"):
        rows = data.get(section)
        untitled = [r for r in rows if isinstance(r, dict) and any(not _empty(v) for v in r.values()) and _empty(r.get("title"))] if isinstance(rows, list) else []
        if untitled:
            out.append(f"{section}: {len(untitled)} row(s) have no 'title'")
    return out


def _dimension_scores(spec: CyberFrameworkSpec, row: Dict[str, Any]) -> Optional[float]:
    from .validation import extract_dimension_scores_0_to_20

    return spec.derive_score_from_dimensions(extract_dimension_scores_0_to_20(row, spec.item_name_field)["current"])
