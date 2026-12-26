"""Parameterized JSON persistence, structural validation, and gap diagnosis for C2M2 and NIST CSF 2.0."""

from __future__ import annotations

import copy
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit import paths
from process_toolkit.schema.template_loader import load_template_file, validate_against_schema

from .areas import convert_former_items, find_item
from .field_names import unused_content, use_standard_field_names
from .practice_evaluation import response_issues
from .spec import CYBER_DIMENSION_KEYS, CyberFrameworkSpec

logger = logging.getLogger("ProcessArchitect.CyberMaturityJson")


def build_default_template(spec: CyberFrameworkSpec) -> Dict[str, Any]:
    """Constructs a fresh empty template dict tailored to `spec`."""
    if spec.template_builder is not None:
        return copy.deepcopy(spec.template_builder())

    domains_block: Dict[str, Any] = {}
    for d in spec.domains:
        domains_block[d.key] = {
            "maturity": "",
            "findings": "",
            "recommendations": "",
        }
    for k, (d_key, _) in spec.kpi_domain_map.items():
        if d_key in domains_block:
            domains_block[d_key][k] = ""

    return {
        "schema_version": "1.0.0",
        "assessment_type": spec.schema_type,
        "framework_version": spec.framework_version,
        "standard_reference": spec.standard_reference,
        "benchmark_metadata": dict(spec.benchmark_metadata),
        "assessment_metadata": {
            "assessor": "",
            "assessment_date": "",
            "scope": "",
            "tool_version": "1.0.0",
        },
        "scopes": [],
        spec.weights_key: {},
        spec.items_key: [],
        **({spec.responses_key: []} if spec.sub_practices else {}),
        "dimension_assessments": [],
        "operational_kpis": {},
        "assessment_confidence": {
            "overall_confidence_pct": None,
            "overall_confidence_label": "",
            "by_area": [],
        },
        "stakeholder_interviews": [],
        "top_risks": [],
        "questionnaire_responses": [],
        "maturity_history": [],
        "document_metadata": {
            "document_id": "",
            "organization_name": "",
            "title": "",
            "version": "1.0",
            "status": "draft",
            "assessor": "",
            "assessment_date": "",
            "recipient_name": "",
            "recipient_title": "",
            "industry_sector": "",
            "security_platforms": [],
            "scope": "",
        },
        "executive_summary": {
            "overall_maturity": "",
            "maturity_score": None,
            "target_maturity_score": None,
            "future_maturity_score": None,
            "industry_benchmark_score": None,
            "overall_confidence_pct": None,
            "annual_security_spend_estimate": "",
            "annual_security_spend_usd": None,
            "annual_cyber_risk_exposure_estimate": "",
            "annual_cyber_risk_exposure_usd": None,
            "annual_security_incidents": "",
            "annual_security_incidents_count": None,
            "currency": "",
            "estimated_risk_reduction_percentage": "",
            "estimated_risk_reduction_pct_min": None,
            "estimated_risk_reduction_pct_max": None,
            "estimated_annual_savings_usd_min": None,
            "estimated_annual_savings_usd_expected": None,
            "estimated_annual_savings_usd_max": None,
            "security_team_fte_count": "",
            "primary_security_platforms": "",
            "key_strengths": [],
            "critical_gaps": [],
            "executive_takeaway": "",
            "top_10_priority_actions": [],
        },
        spec.domains_key: domains_block,
        "maturity_matrix": [],
        "observations_and_findings": [],
        "actionable_recommendations": [],
        "roadmap": {
            "phase_1_quick_wins": [],
            "phase_2_foundations": [],
            "phase_3_scale_and_culture": [],
        },
        "adoption_playbook": {},
        "glossary_and_references": [],
    }


def load_template(spec: CyberFrameworkSpec) -> Dict[str, Any]:
    return load_template_file(spec.template_filename, build_default_template(spec))


def load_master_json(spec: CyberFrameworkSpec) -> Dict[str, Any]:
    path = paths.output_path(spec.json_filename)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and data.get("document_metadata"):
                    return fill_empty_sections(spec, data)
        except Exception as e:
            logger.warning("Could not read existing %s: %s -- falling back to template.", path, e)
    return load_template(spec)


def fill_empty_sections(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Any]:
    """Replaces null sections with empty ones and brings field and item names up to date, in-place.

    An extractor writes null for "nothing found".
    """
    for key, default in build_default_template(spec).items():
        if key in data and data[key] is None and isinstance(default, (dict, list)):
            data[key] = type(default)()
    domains = data.get(spec.domains_key)
    if isinstance(domains, dict):
        for key in [k for k, v in domains.items() if v is None]:
            del domains[key]
    return convert_former_items(spec, use_standard_field_names(spec, data))


def extract_valid_json(text: str) -> Optional[Dict[str, Any]]:
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.DOTALL | re.IGNORECASE)
    if m:
        s = m.group(1)
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(s[start : end + 1])
                return obj if isinstance(obj, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def validate_json(spec: CyberFrameworkSpec, json_content: Any) -> Dict[str, Any]:
    """Validates structural essentials and strict score ranges of a cybersecurity assessment JSON."""
    from .validation import (
        get_captured_organization_name,
        has_any_captured_assessment_data,
    )

    try:
        json_content = literal_restore_content(spec, json_content)
    except ValueError as exc:
        return {"valid": False, "issues": [str(exc)]}
    if isinstance(json_content, str):
        try:
            json_content = json.loads(json_content)
        except json.JSONDecodeError as e:
            return {"valid": False, "issues": [f"Invalid JSON syntax: {e}"]}

    if not isinstance(json_content, dict):
        return {"valid": False, "issues": ["Root JSON must be a dictionary/object"]}

    json_content = use_standard_field_names(spec, copy.deepcopy(json_content))
    issues: List[str] = []
    issues.extend(f"{i['location']}: {i['issue']}" for i in validate_against_schema(json_content, spec.schema_filename))

    if not get_captured_organization_name(json_content):
        issues.append("Missing required critical field: document_metadata.organization_name")

    if not has_any_captured_assessment_data(spec, json_content):
        issues.append(
            f"Missing required assessment data: at least one captured assessment section "
            f"({spec.domains_key}, {spec.items_key}, dimension_assessments, "
            "executive_summary, observations_and_findings, actionable_recommendations, or roadmap) must be provided"
        )

    exec_sum = json_content.get("executive_summary")
    if isinstance(exec_sum, dict):
        mat = exec_sum.get("overall_maturity")
        if mat and mat not in spec.maturity_levels:
            issues.append(
                f"executive_summary.overall_maturity must be one of {list(spec.maturity_levels)}, got '{mat}'"
            )
        for score_key in ("maturity_score", "target_maturity_score", "future_maturity_score", "industry_benchmark_score"):
            sv = exec_sum.get(score_key)
            if sv is not None:
                if (
                    not isinstance(sv, (int, float))
                    or isinstance(sv, bool)
                    or not (spec.score_min <= float(sv) <= spec.score_max)
                ):
                    issues.append(
                        f"executive_summary.{score_key} must be a number between {spec.score_min:g} and {spec.score_max:g} ({spec.scale_label}), got {sv!r}"
                    )

    valid_levels = {lvl.lower() for lvl in spec.maturity_levels}
    domains = json_content.get(spec.domains_key)
    if isinstance(domains, dict):
        for dk, dv in domains.items():
            if isinstance(dv, dict):
                mat = dv.get("maturity")
                if isinstance(mat, str) and mat.strip() and mat.strip().lower() not in valid_levels:
                    issues.append(
                        f"{spec.domains_key}.{dk}.maturity must be one of {', '.join(spec.maturity_levels)}, got {mat!r}"
                    )

    items = json_content.get(spec.items_key)
    for row in items if isinstance(items, list) else []:
        if not isinstance(row, dict):
            continue
        label = row.get(spec.item_name_field) or row.get("name") or row.get("id") or "item"
        for score_key in ("current_score", "target_score", "industry_benchmark"):
            sv = row.get(score_key)
            if sv is None:
                continue
            if (
                not isinstance(sv, (int, float))
                or isinstance(sv, bool)
                or not (spec.score_min <= float(sv) <= spec.score_max)
            ):
                issues.append(
                    f"{spec.items_key} '{label}': {score_key} is {sv!r}, which is not a score from {spec.scale_range_hint}"
                )
        for dim_block in ("current_dimensions", "target_dimensions"):
            db = row.get(dim_block)
            if isinstance(db, dict):
                for dk in ("governance", "process", "people", "automation", "metrics"):
                    dv = db.get(dk)
                    if dv is not None and (
                        not isinstance(dv, (int, float)) or isinstance(dv, bool) or not (0.0 <= float(dv) <= 4.0)
                    ):
                        issues.append(
                            f"{spec.items_key} '{label}': {dim_block}.{dk} is {dv!r}, which must be from 0 to 4"
                        )

    dims = json_content.get("dimension_assessments")
    for row in dims if isinstance(dims, list) else []:
        if not isinstance(row, dict):
            continue
        label = row.get(spec.item_name_field) or row.get("practice") or row.get("category") or "dimension row"
        for dk in ("governance", "process", "people", "automation", "metrics"):
            for suffix in ("_current", "_target"):
                dv = row.get(f"{dk}{suffix}")
                if dv is not None and (
                    not isinstance(dv, (int, float)) or isinstance(dv, bool) or not (0.0 <= float(dv) <= 4.0)
                ):
                    issues.append(
                        f"dimension_assessments '{label}': {dk}{suffix} is {dv!r}, which must be from 0 to 4"
                    )

    issues.extend(response_issues(spec, json_content))

    recs = json_content.get("actionable_recommendations")
    if recs is not None and not isinstance(recs, list):
        issues.append("'actionable_recommendations' must be a list of recommendations")

    return {"valid": len(issues) == 0, "issues": issues, "warnings": unused_content(spec, json_content)}


def _get_nested(data: Dict[str, Any], dotted_path: str) -> Any:
    cur: Any = data
    for part in dotted_path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _domain_ratings_table(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> str:
    """Score and level of every domain, ready to show. Agents that work them out themselves have quoted one objective's score."""
    from .charts import resolve_profile
    from .validation import normalize_captured_domains

    evidence = normalize_captured_domains(spec, data)
    state = data.get("guided_interview_state") if isinstance(data.get("guided_interview_state"), dict) else {}
    declined = {st["step_id"]: label for label, key in (("Not known", "not_known_steps"), ("N/A", "not_applicable_steps")) for st in spec.interview_steps if st["step_id"] in (state.get(key) or [])}

    def _why_unrated(key: str) -> str:
        if key in evidence:
            return "Evidence only"
        # Several questions can be about one area; it is not known or N/A only when all of them are.
        labels = {declined.get(st["step_id"]) for st in spec.interview_steps if st.get("area_key") == key}
        return labels.pop() or "-" if len(labels) == 1 else "-"

    profile = resolve_profile(spec, data)
    rows = [
        f"| {d['display_name']} | {d['current_score']:.2f} | {spec.level_title(d['current_maturity'])} |" if d.get("assessed") else f"| {d['display_name']} | Not rated | {_why_unrated(d['key'])} |"
        for d in profile["domains"]
    ]
    overall = profile.get("overall_current")
    if overall is not None and any(d.get("assessed") for d in profile["domains"]):
        rows.insert(0, f"| **Overall** | **{overall:.2f}** | **{spec.level_title(profile['overall_current_maturity'])}** |")
    return "\n".join([f"| {spec.group_label_singular} | Score | Level |", "| :--- | :--- | :--- |", *rows])


def _kpi_table(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> str:
    """The saved measurements, with a claimed value only where one is saved. Agents have called an updated value "claimed"."""
    kpis = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    rows = []
    for field, meta in spec.operational_kpis().items():
        value = str(kpis.get(field) if kpis.get(field) is not None else "").strip()
        if not value:
            continue
        both = re.match(r"(.+?)\s*\(Claimed\)\s*vs\s*(.+?)\s*\((Observed[^)]*)\)", value)
        saved, claimed = (f"{both.group(2)} ({both.group(3)})", both.group(1)) if both else (value, "-")
        if meta.get("unit") == "%":
            saved, claimed = (f"{v}%" if re.fullmatch(r"\d+(?:\.\d+)?", v) else v for v in (saved, claimed))
        rows.append(f"| {meta['label']} | {saved} | {claimed} |")
    return "\n".join(["| Measurement | Saved value | Claimed instead |", "| :--- | :--- | :--- |", *rows]) if rows else ""


def chart_blocks(spec: CyberFrameworkSpec, has_ratings: bool, has_dimensions: bool, has_score: bool = False) -> Dict[str, str]:
    """Chat blocks that draw the saved assessment, ready to paste. Agents that write their own have retyped and rounded scores."""
    views = [*(["gauge", "heatmap"] if has_ratings else ["gauge"] if has_score else []), *(["radar"] if has_dimensions else [])]
    titles = {"gauge": "Overall Maturity", "heatmap": "Maturity Heatmap", "radar": "5-Dimension Radar"}
    return {
        view: "```diagram\n" + json.dumps({"type": "artifact", "artifact": spec.schema_type, "title": f"{spec.short_name} {titles[view]}", "view": view}) + "\n```"
        for view in views
    }


def diagnose_missing_fields(
    spec: CyberFrameworkSpec,
    json_content: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Inspects current cybersecurity assessment JSON and returns completion %,
    missing areas, and guided discovery interview questions."""
    from .areas import resolve_areas
    from .interview import interview_overview
    from .practice_evaluation import captured_responses
    from .validation import has_captured_value

    if not json_content:
        json_content = load_master_json(spec)
    if not isinstance(json_content, dict):
        json_content = load_template(spec)

    # A domain is covered when any of its items is rated or answered, even if its own fields are blank.
    covered = {
        item.domain_key for r in json_content.get(spec.items_key) or []
        if isinstance(r, dict) and r.get("assessed") is not False and has_captured_value(r.get("current_score"))
        for item in [find_item(spec, r.get("id") or r.get(spec.item_name_field))] if item
    }
    covered |= {spec.practice_by_id[p.item_id].domain_key for p in spec.sub_practices if p.id in captured_responses(spec, json_content)}

    # A guided interview about three categories is not incomplete because nobody asked about the others.
    interview = interview_overview(spec, json_content)
    in_scope: Optional[set] = None
    if interview and interview["scope"] != ["full framework"]:
        domains, items, _ = resolve_areas(spec, interview["scope"])
        in_scope = (domains | {spec.practice_by_id[i].domain_key for i in items}) or None

    missing_areas: List[str] = []
    guided_questions: List[Dict[str, Any]] = []
    completed = total = 0

    for area_name, q_text, target_fields in spec.diagnostic_checks:
        about = {tf.split(".")[1] for tf in target_fields if tf.startswith(f"{spec.domains_key}.")}
        if in_scope is not None and about and not about & in_scope:
            continue
        total += 1
        is_done = any(
            has_captured_value(_get_nested(json_content, tf)) or (tf.startswith(f"{spec.domains_key}.") and tf.split(".")[1] in covered)
            for tf in target_fields
        )
        if is_done:
            completed += 1
        else:
            missing_areas.append(area_name)
            guided_questions.append({
                "domain": area_name,
                "question": q_text,
                "target_fields": list(target_fields),
            })

    if interview and interview["complete"]:
        guided_questions = []  # nothing is left to ask in the agreed scope
    rated_items = [
        {"id": item.id, "name": item.name, "score": r["current_score"], "level": spec.level_title(spec.score_to_level_fn(float(r["current_score"])))}
        for r in json_content.get(spec.items_key) or []
        if isinstance(r, dict) and r.get("assessed") is not False and isinstance(r.get("current_score"), (int, float))
        for item in [find_item(spec, r.get("id") or r.get(spec.item_name_field))] if item
    ]
    has_dimensions = any(
        isinstance(r, dict) and any(
            has_captured_value((r.get("current_dimensions") or {}).get(k)) or has_captured_value(r.get(f"{k}_current")) for k in CYBER_DIMENSION_KEYS
        ) for r in json_content.get("dimension_assessments") or []
    )
    if in_scope is not None:
        # In an interview about chosen areas, an area is dealt with once it is answered, not known or N/A.
        missing_areas = [*interview["not_known"], *interview["remaining_areas"]]
        total, completed = interview["total_topics"], interview["total_topics"] - len(interview["remaining_areas"])
    # An interview can rate a domain without rating any of its items: there is a score to show, but no heatmap.
    has_score = isinstance((json_content.get("executive_summary") or {}).get("maturity_score"), (int, float))
    kpi_table = _kpi_table(spec, json_content)
    completion_pct = round((completed / total) * 100.0, 1) if total else 0.0
    return {
        "completion_percentage": completion_pct,
        "completed_areas": completed,
        "total_areas": total,
        "missing_areas": missing_areas,
        "guided_questions": guided_questions,
        "rated_items": rated_items,
        "domain_ratings_table": _domain_ratings_table(spec, json_content),
        **({
            "kpi_table": kpi_table,
            "kpi_note": "Show kpi_table as it is. Only a value in its last column was claimed; never call a saved value claimed. A claimed value is a reporting gap, not Paper Compliance.",
        } if kpi_table else {}),
        "chart_views_with_data": [*(["gauge", "heatmap"] if rated_items else ["gauge"] if has_score else []), *(["radar"] if has_dimensions else [])],
        "chart_blocks": chart_blocks(spec, bool(rated_items), has_dimensions, has_score),
        **({"guided_interview": interview} if interview else {}),
    }


def literal_restore_content(spec: CyberFrameworkSpec, json_content: Any) -> Any:
    """The saved assessment in the file that {"literal_json_path": ...} names, or json_content itself when it names none."""
    content = extract_valid_json(json_content) if isinstance(json_content, str) and "literal_json_path" in json_content else json_content
    path = content.get("literal_json_path") if isinstance(content, dict) else None
    if not path:
        return json_content
    try:
        with open(str(path), "r", encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError) as exc:
        raise ValueError(f"could not read {path}: {exc}") from exc
    if not isinstance(saved, dict) or not (saved.get("assessment_type") == spec.schema_type or spec.domains_key in saved):
        raise ValueError(f"{path} is not a saved {spec.display_name} assessment")
    return saved


def persist_authored_json(spec: CyberFrameworkSpec, json_content: Any) -> str:
    """persist_final_json for JSON an agent wrote: scores that the intake facts of a new assessment do not support are left out."""
    from .source_facts import (
        add_client_measurements, align_scores_with_evidence, clear_levels_of_unassessed_areas, drop_invented_dimensions, drop_invented_responses,
        drop_unsupported_scores, restore_workbook_ratings,
    )

    try:
        restored = literal_restore_content(spec, json_content)
    except ValueError as exc:
        return f"ERROR: Nothing was saved: {exc}"
    if restored is not json_content:
        return persist_final_json(spec, restored)
    data = extract_valid_json(json_content) if isinstance(json_content, str) else json_content
    if not isinstance(data, dict):
        return persist_final_json(spec, json_content)
    data = use_standard_field_names(spec, copy.deepcopy(data))
    from_workbook = restore_workbook_ratings(spec, data)
    unassessed = clear_levels_of_unassessed_areas(spec, data)
    no_responses = drop_invented_responses(spec, data)
    data, dropped = drop_unsupported_scores(spec, data)
    no_dimensions = drop_invented_dimensions(spec, data)
    added = add_client_measurements(spec, data)
    lowered = align_scores_with_evidence(spec, data)
    message = persist_final_json(spec, data)
    if from_workbook and message.startswith("SUCCESS"):
        message += (
            ". KEPT the ratings and measurements of the imported workbooks and telemetry instead of the ones you sent. "
            "Do not send others, and word the findings to match the saved ones"
        )
    if no_responses and message.startswith("SUCCESS"):
        message += f". NOT SAVED: the answers for {', '.join(no_responses)}, because the client did not give them. Never work out an answer from a measurement"
    if unassessed and message.startswith("SUCCESS"):
        message += f". LEFT UNRATED, because the findings say they were not assessed: {', '.join(unassessed)}"
    if added and message.startswith("SUCCESS"):
        message += f". ADDED the client's own figures that you left out: {', '.join(added)}. Keep them"
    if no_dimensions and message.startswith("SUCCESS"):
        message += ". NOT SAVED: the 5-Dimension scores, because the client stated none. Do not add them again, and show no radar chart"
    if lowered and message.startswith("SUCCESS"):
        message += f". LOWERED to what the client's own measurements suggest: {', '.join(lowered)}. Keep these scores, and word the findings to match"
    if dropped and message.startswith("SUCCESS"):
        message += (
            f". NOT SAVED: the scores for {', '.join(dropped)}, because the client gave no fact about them. "
            "They stay unrated: do not add them again, and report them as unrated for lack of evidence"
        )
    return message


def persist_final_json(spec: CyberFrameworkSpec, json_content: Any) -> str:
    """Validates, enforces consistency gate, and persists master JSON into active output dir."""
    if isinstance(json_content, str):
        parsed = extract_valid_json(json_content)
        if parsed is None:
            return f"ERROR: Could not parse valid JSON object for {spec.display_name} assessment."
        json_content = parsed

    if not isinstance(json_content, dict):
        return f"ERROR: {spec.display_name} JSON payload must be a JSON object."

    fill_empty_sections(spec, json_content)
    json_content.setdefault("schema_version", "1.0.0")
    json_content.setdefault("assessment_type", spec.schema_type)
    json_content.setdefault("framework_version", spec.framework_version)
    json_content.setdefault("standard_reference", spec.standard_reference)

    val = validate_json(spec, json_content)
    if not val["valid"]:
        return f"ERROR: {spec.display_name} JSON validation failed: {'; '.join(val['issues'])}"

    from .validation import CyberMaturityConsistencyError, enforce_consistency_gate

    try:
        gate = enforce_consistency_gate(
            spec,
            json_content,
            artifact_label=f"{spec.display_name} JSON",
            strict=True,
            auto_sync=True,
        )
        json_content = gate["data"]
    except CyberMaturityConsistencyError as exc:
        return f"ERROR: {exc}"

    out_path = paths.output_path(spec.json_filename)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(json_content, f, indent=2, ensure_ascii=False)
    logger.info("Persisted validated %s JSON to %s", spec.display_name, out_path)
    message = f"SUCCESS: Persisted validated {spec.display_name} assessment to {out_path}"
    if val["warnings"]:
        message += f". WARNING, not shown in any report: {'; '.join(val['warnings'])}"
    return message
