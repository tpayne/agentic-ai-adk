"""Vendor-Neutral IT Service Management (ITSM) Maturity Assessment JSON persistence,
structural validation, and guided discovery gap diagnosis.

Framework & Trademark Notice:
    Independent, MIT-licensed open-source utility structured around vendor-neutral
    IT Service Management (ITSM) best practices (informed by general industry
    service-management principles and ISO/IEC 20000-1 concepts). ITIL(R) is a
    registered trademark of PeopleCert / AXELOS Limited; ISO(R) is a registered
    trademark of the International Organization for Standardization. Not affiliated
    with, endorsed by, sponsored by, or certified by PeopleCert, AXELOS Limited, or ISO.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit.assessment.guards import issue_text, restored_content
from process_toolkit.assessment.views import coverage_table, rating_in_words
from process_toolkit import paths
from process_toolkit.itsm_maturity.taxonomy import (
    ITSM_MATURITY_FRAMEWORK_VERSION,
    ITSM_MATURITY_STANDARD_REF,
    MATURITY_LEVELS,
)
from process_toolkit.schema.template_loader import load_template_file, validate_against_schema

logger = logging.getLogger("ProcessArchitect.ItsmMaturityJson")

ITSM_MATURITY_JSON_FILENAME = "itsm_maturity_data.json"

ITSM_MATURITY_TEMPLATE: Dict[str, Any] = {
    "schema_version": "2.0.0",
    "assessment_type": "itsm_maturity",
    "framework_version": ITSM_MATURITY_FRAMEWORK_VERSION,
    "standard_reference": ITSM_MATURITY_STANDARD_REF,
    "assessment_metadata": {
        "assessor": "",
        "assessment_date": "",
        "scope": "",
        "tool_version": "2.0.0",
    },
    "scopes": [],
    "practice_weights": {},
    "practice_assessments": [],
    "dimension_assessments": [],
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
        "itsm_platforms": [],
        "scope": "",
    },
    "executive_summary": {
        "overall_maturity": "",
        "maturity_score": None,
        "target_maturity_score": None,
        "industry_benchmark_score": None,
        "annual_ticket_volume": "",
        "annual_ticket_volume_count": None,
        "annual_it_ops_spend_estimate": "",
        "annual_it_ops_spend_usd": None,
        "currency": "",
        "avg_cost_per_ticket": "",
        "avg_cost_per_ticket_usd": None,
        "estimated_efficiency_gain_percentage": "",
        "estimated_efficiency_pct_min": None,
        "estimated_efficiency_pct_max": None,
        "estimated_annual_savings_usd_min": None,
        "estimated_annual_savings_usd_max": None,
        "service_desk_fte_count": "",
        "primary_itsm_platform": "",
        "key_strengths": [],
        "critical_gaps": [],
        "executive_takeaway": "",
        "top_10_priority_actions": [],
    },
    "service_management_domains": {
        "service_strategy_and_portfolio": {
            "service_portfolio_governance": "",
            "service_catalog_completeness": "",
            "service_owner_accountability": "",
            "service_financial_transparency": "",
            "grc_audit_control_automation": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "service_desk_and_experience": {
            "omnichannel_intake_maturity": "",
            "first_contact_resolution_percentage": "",
            "self_service_deflection_percentage": "",
            "request_automation_percentage": "",
            "knowledge_kcs_maturity": "",
            "customer_satisfaction_csat": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "incident_and_event_ops": {
            "p1_mttr_minutes": "",
            "major_incident_command_maturity": "",
            "incident_classification_and_routing": "",
            "monitoring_event_correlation_aiops": "",
            "post_incident_review_completion": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "problem_and_improvement": {
            "proactive_problem_management": "",
            "repeat_incident_rate_percentage": "",
            "kedb_adoption_and_linkage": "",
            "continual_improvement_register": "",
            "ocm_adoption_enablement": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "change_and_release": {
            "change_failure_rate_percentage": "",
            "standard_automated_change_percentage": "",
            "cab_risk_governance_model": "",
            "cicd_change_integration": "",
            "release_deployment_automation": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "cmdb_and_asset_mgmt": {
            "cmdb_discovery_automation": "",
            "cmdb_accuracy_percentage": "",
            "service_dependency_mapping": "",
            "itam_ham_sam_reconciliation": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "service_levels_and_resilience": {
            "sla_attainment_percentage": "",
            "xla_experience_measurement": "",
            "availability_slo_management": "",
            "capacity_forecasting_maturity": "",
            "dr_continuity_testing_cadence": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "supplier_and_security_ops": {
            "siam_multi_vendor_integration": "",
            "vendor_ola_uc_governance": "",
            "soc_itsm_security_integration": "",
            "jml_access_provisioning_automation": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
    },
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

TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")
ITSM_MATURITY_TEMPLATE_FILE = os.path.join(TEMPLATE_DIR, "itsm_maturity_template.json")


def load_itsm_maturity_template() -> Dict[str, Any]:
    """Returns a fresh deep copy of the ITSM Maturity assessment template JSON."""
    return load_template_file("itsm_maturity_template.json", ITSM_MATURITY_TEMPLATE)


def load_master_itsm_maturity_json() -> Dict[str, Any]:
    """Loads `itsm_maturity_data.json` from output_dir if present; otherwise returns template."""
    path = paths.output_path(ITSM_MATURITY_JSON_FILENAME)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and data.get("document_metadata"):
                    return data
        except Exception as e:
            logger.warning("Could not read existing %s: %s -- falling back to template.", path, e)
    return load_itsm_maturity_template()


def load_full_itsm_maturity_context() -> Dict[str, Any]:
    """Alias for load_master_itsm_maturity_json used by consultant and reviewer agents."""
    return load_master_itsm_maturity_json()


def _restored(json_content: Any) -> Any:
    return restored_content(
        json_content, lambda saved: saved.get("assessment_type") == "itsm_maturity" or "service_management_domains" in saved, "ITSM maturity",
    )


def validate_itsm_maturity_json(json_content: Any) -> Dict[str, Any]:
    """Validates structural essentials of an ITSM Maturity Assessment JSON document."""
    from process_toolkit.itsm_maturity.validation import (
        get_captured_organization_name,
        has_any_captured_assessment_data,
    )

    try:
        json_content = _restored(json_content)
    except ValueError as exc:
        return {"valid": False, "issues": [str(exc)]}
    if isinstance(json_content, str):
        try:
            json_content = json.loads(json_content)
        except json.JSONDecodeError as e:
            return {"valid": False, "issues": [f"Invalid JSON syntax: {e}"]}

    if not isinstance(json_content, dict):
        return {"valid": False, "issues": ["Root JSON must be a dictionary/object"]}

    issues: List[str] = []

    schema_issues = validate_against_schema(json_content, "itsm_maturity_schema.json")
    issues.extend(schema_issues)

    if not get_captured_organization_name(json_content):
        issues.append("Missing required critical field: document_metadata.organization_name")

    if not has_any_captured_assessment_data(json_content):
        issues.append(
            "Missing required assessment data: at least one captured assessment section "
            "(service_management_domains, practice_assessments, dimension_assessments, "
            "executive_summary, observations_and_findings, actionable_recommendations, or roadmap) must be provided"
        )

    exec_sum = json_content.get("executive_summary")
    if isinstance(exec_sum, dict):
        mat = exec_sum.get("overall_maturity")
        if mat and mat not in MATURITY_LEVELS:
            issues.append(
                f"executive_summary.overall_maturity must be one of {list(MATURITY_LEVELS)}, got '{mat}'"
            )
        for score_key in ("maturity_score", "target_maturity_score", "industry_benchmark_score"):
            sv = exec_sum.get(score_key)
            if sv is not None:
                if not isinstance(sv, (int, float)) or isinstance(sv, bool) or not (0.0 <= float(sv) <= 5.0):
                    issues.append(f"executive_summary.{score_key} must be a number between 0.0 and 5.0")

    practices = json_content.get("practice_assessments")
    for row in practices if isinstance(practices, list) else []:
        for score_key in ("current_score", "target_score", "industry_benchmark") if isinstance(row, dict) else ():
            sv = row.get(score_key)
            if isinstance(sv, (int, float)) and not (0.0 <= float(sv) <= 5.0):
                issues.append(
                    f"practice_assessments '{row.get('practice') or row.get('id')}': {score_key} is {sv}, "
                    "which is not a score from 1 to 5"
                )

    recs = json_content.get("actionable_recommendations")
    if recs is not None and not isinstance(recs, list):
        issues.append("'actionable_recommendations' must be a list of recommendations")

    return {"valid": len(issues) == 0, "issues": issues}


def _saved_views(data: Dict[str, Any]) -> Dict[str, Any]:
    from process_toolkit.itsm_maturity.update import _saved_views as views

    return views(data)


def diagnose_itsm_maturity_missing_fields(
    json_content: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Inspects current ITSM maturity assessment JSON and returns completion %,
    missing areas, and guided discovery interview questions."""
    if json_content is None:
        json_content = load_master_itsm_maturity_json()
    if not isinstance(json_content, dict):
        json_content = load_itsm_maturity_template()

    doc_meta = json_content.get("document_metadata") or {}
    exec_sum = json_content.get("executive_summary") or {}
    domains = json_content.get("service_management_domains") or {}

    checks = [
        ("Organization & Scope", bool(doc_meta.get("organization_name")),
         "What is the organization name, primary ITSM platform (e.g. ServiceNow, Jira Service Management, BMC, Freshservice), and assessment scope?",
         ["document_metadata.organization_name", "document_metadata.scope", "executive_summary.primary_itsm_platform"]),
        ("Operational Volume & Cost Baseline",
         bool(exec_sum.get("annual_ticket_volume") or (isinstance(exec_sum.get("annual_ticket_volume_count"), (int, float)) and exec_sum["annual_ticket_volume_count"] > 0)),
         "What is the approximate annual incident & request ticket volume, Service Desk FTE headcount, and estimated average cost per ticket or annual IT operations spend?",
         ["executive_summary.annual_ticket_volume", "executive_summary.annual_it_ops_spend_estimate", "executive_summary.avg_cost_per_ticket"]),
        ("Incident & Major Incident Ops",
         bool((domains.get("incident_and_event_ops") or {}).get("p1_mttr_minutes") or (domains.get("incident_and_event_ops") or {}).get("major_incident_command_maturity")),
         "What is your average P1/Major Incident Mean Time to Restore (MTTR), how are major incident bridges run, and how correlated are monitoring/AIOps alerts?",
         ["service_management_domains.incident_and_event_ops.p1_mttr_minutes", "service_management_domains.incident_and_event_ops.major_incident_command_maturity"]),
        ("Service Desk, Self-Service & Knowledge",
         bool((domains.get("service_desk_and_experience") or {}).get("first_contact_resolution_percentage") or (domains.get("service_desk_and_experience") or {}).get("self_service_deflection_percentage")),
         "What is your Service Desk First-Contact Resolution (FCR %), self-service deflection rate, automated request fulfillment rate, and Knowledge (KCS) maturity?",
         ["service_management_domains.service_desk_and_experience.first_contact_resolution_percentage", "service_management_domains.service_desk_and_experience.self_service_deflection_percentage"]),
        ("Problem Management & Continual Improvement",
         bool((domains.get("problem_and_improvement") or {}).get("proactive_problem_management") or (domains.get("problem_and_improvement") or {}).get("repeat_incident_rate_percentage")),
         "What percentage of incidents are repeat issues, how mature is proactive root-cause analysis / KEDB linkage, and do you maintain a funded continual improvement register?",
         ["service_management_domains.problem_and_improvement.proactive_problem_management", "service_management_domains.problem_and_improvement.repeat_incident_rate_percentage"]),
        ("Change Management & Release",
         bool((domains.get("change_and_release") or {}).get("change_failure_rate_percentage") or (domains.get("change_and_release") or {}).get("standard_automated_change_percentage")),
         "What is your Change Failure Rate (CFR %), percentage of pre-approved/automated standard changes, CAB governance model, and CI/CD pipeline integration?",
         ["service_management_domains.change_and_release.change_failure_rate_percentage", "service_management_domains.change_and_release.standard_automated_change_percentage"]),
        ("CMDB & IT Asset Management",
         bool((domains.get("cmdb_and_asset_mgmt") or {}).get("cmdb_accuracy_percentage") or (domains.get("cmdb_and_asset_mgmt") or {}).get("cmdb_discovery_automation")),
         "How automated is CMDB discovery and service dependency mapping, what is estimated CMDB CI accuracy (%), and how are hardware/software assets reconciled?",
         ["service_management_domains.cmdb_and_asset_mgmt.cmdb_accuracy_percentage", "service_management_domains.cmdb_and_asset_mgmt.cmdb_discovery_automation"]),
        ("SLAs/XLAs, Availability & Continuity",
         bool((domains.get("service_levels_and_resilience") or {}).get("sla_attainment_percentage") or (domains.get("service_levels_and_resilience") or {}).get("dr_continuity_testing_cadence")),
         "What is overall SLA attainment (%), do you measure end-user experience (XLAs/CSAT), and how frequently are DR failover tests executed for Tier-1 services?",
         ["service_management_domains.service_levels_and_resilience.sla_attainment_percentage", "service_management_domains.service_levels_and_resilience.dr_continuity_testing_cadence"]),
        ("Service Strategy, Catalog & GRC",
         bool((domains.get("service_strategy_and_portfolio") or {}).get("service_catalog_completeness") or (domains.get("service_strategy_and_portfolio") or {}).get("grc_audit_control_automation")),
         "Is there an owner-accountable business service catalog, transparent unit service costing, and automated GRC/audit control evidence?",
         ["service_management_domains.service_strategy_and_portfolio.service_catalog_completeness", "service_management_domains.service_strategy_and_portfolio.grc_audit_control_automation"]),
        ("Supplier / SIAM & Security Ops",
         bool((domains.get("supplier_and_security_ops") or {}).get("siam_multi_vendor_integration") or (domains.get("supplier_and_security_ops") or {}).get("jml_access_provisioning_automation")),
         "How are third-party MSPs/vendors integrated into ITSM (SIAM/eBonding), and how automated are Joiner-Mover-Leaver access and SOC-to-ITSM incident handoffs?",
         ["service_management_domains.supplier_and_security_ops.siam_multi_vendor_integration", "service_management_domains.supplier_and_security_ops.jml_access_provisioning_automation"]),
        ("Service Design & Introduction (ORR)",
         bool((domains.get("change_and_release") or {}).get("service_design_orr_gate") or (domains.get("change_and_release") or {}).get("service_introduction_readiness")),
         "Do new or modified services pass a formal Operational Readiness Review (ORR) verifying support models, CMDB, monitoring, knowledge, and acceptance criteria before go-live?",
         ["service_management_domains.change_and_release.service_design_orr_gate", "service_management_domains.change_and_release.service_introduction_readiness"]),
        ("Service Ownership & Accountability",
         bool((domains.get("service_strategy_and_portfolio") or {}).get("service_ownership_model") or (domains.get("service_strategy_and_portfolio") or {}).get("service_owner_accountability")),
         "Are named Service Owners formally accountable for service KPIs, operating budget, roadmap prioritization, and business stakeholder reviews?",
         ["service_management_domains.service_strategy_and_portfolio.service_ownership_model", "service_management_domains.service_strategy_and_portfolio.service_owner_accountability"]),
        ("ITSM Data & Reporting Management",
         bool((domains.get("service_levels_and_resilience") or {}).get("itsm_data_quality_and_governance") or (domains.get("service_levels_and_resilience") or {}).get("executive_reporting_consistency")),
         "Are ITSM KPI definitions standardized with formal data quality controls, data ownership, and consistent executive dashboards?",
         ["service_management_domains.service_levels_and_resilience.itsm_data_quality_and_governance", "service_management_domains.service_levels_and_resilience.executive_reporting_consistency"]),
        ("AI, SRE & Modern Operating Model",
         bool((domains.get("incident_and_event_ops") or {}).get("ai_service_ops_maturity") or (domains.get("service_levels_and_resilience") or {}).get("sre_error_budgets_and_reviews") or (domains.get("problem_and_improvement") or {}).get("product_operating_model_alignment")),
         "How mature are AI-assisted triage/knowledge governance, SRE error budgets/SLOs, and ITSM alignment with Product/Platform operating models?",
         ["service_management_domains.incident_and_event_ops.ai_service_ops_maturity", "service_management_domains.service_levels_and_resilience.sre_error_budgets_and_reviews", "service_management_domains.problem_and_improvement.product_operating_model_alignment"]),
        ("Stakeholder & Cultural Interviews",
         bool(json_content.get("stakeholder_interviews")),
         "Have stakeholder interviews assessed executive sponsorship, business perception, service owner engagement, cross-team collaboration, and cultural adoption?",
         ["stakeholder_interviews"]),
    ]

    missing_areas: List[str] = []
    guided_questions: List[Dict[str, Any]] = []
    completed = 0
    for area_name, is_done, q_text, target_fields in checks:
        if is_done:
            completed += 1
        else:
            missing_areas.append(area_name)
            guided_questions.append({
                "domain": area_name,
                "question": q_text,
                "target_fields": target_fields,
            })

    completion_pct = round((completed / len(checks)) * 100.0, 1) if checks else 0.0
    return {
        "completion_percentage": completion_pct,
        "completed_areas": completed,
        "total_areas": len(checks),
        "missing_areas": missing_areas,
        "guided_questions": guided_questions,
        "coverage_table": coverage_table([(name, done) for name, done, _, _ in checks]),
        **_saved_views(json_content),
    }


def extract_valid_json(text: str) -> Optional[Dict[str, Any]]:
    """Extracts a JSON object from raw LLM output (handling markdown code fences)."""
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
                obj = json.loads(s[start:end + 1])
                return obj if isinstance(obj, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def persist_authored_itsm_maturity_json(json_content: Any) -> str:
    """persist_final_itsm_maturity_json for JSON an agent wrote: ratings of a new assessment are tied to its intake facts."""
    from process_toolkit.assessment.intake_facts import areas_follow_rows, authored_message, ground_new_assessment, recommendations_from_roadmap, tidy_authored_areas
    from process_toolkit.itsm_maturity.source_facts import ITSM
    from process_toolkit.itsm_maturity.taxonomy import MATURITY_LEVELS, align_practice_ids
    from process_toolkit.itsm_maturity.validation import _ITSM_DOMAIN_KEY_LABELS, score_to_maturity_level

    data = extract_valid_json(json_content) if isinstance(json_content, str) else json_content
    if not isinstance(data, dict) or data.get("literal_json_path"):
        return persist_final_itsm_maturity_json(json_content)
    data = copy.deepcopy(data)
    align_practice_ids(data)
    tidy_authored_areas(data, "service_management_domains", tuple(_ITSM_DOMAIN_KEY_LABELS), score_to_maturity_level, MATURITY_LEVELS)
    changes = ground_new_assessment(ITSM, data)
    areas_follow_rows(ITSM, data)
    recommendations_from_roadmap(data)
    message = persist_final_itsm_maturity_json(data)
    if not message.startswith("SUCCESS"):
        logger.warning("An authored assessment was not saved: %s", message[:600])
    return authored_message(message, changes)


def persist_final_itsm_maturity_json(json_content: Any) -> str:
    """Validates and persists `itsm_maturity_data.json` into the active output directory."""
    from process_toolkit.itsm_maturity.taxonomy import align_practice_ids
    from process_toolkit.itsm_maturity.validation import mirror_operational_kpis

    sent = json_content
    try:
        json_content = _restored(json_content)
    except ValueError as exc:
        return f"ERROR: Nothing was saved: {exc}"
    restored = copy.deepcopy(json_content) if json_content is not sent else None
    if isinstance(json_content, str):
        parsed = extract_valid_json(json_content)
        if parsed is None:
            return "ERROR: Could not parse valid JSON object for ITSM maturity assessment."
        json_content = parsed

    if not isinstance(json_content, dict):
        return "ERROR: ITSM maturity JSON payload must be a JSON object."

    json_content.setdefault("schema_version", "2.0.0")
    json_content.setdefault("assessment_type", "itsm_maturity")
    json_content.setdefault("framework_version", ITSM_MATURITY_FRAMEWORK_VERSION)
    json_content.setdefault("standard_reference", ITSM_MATURITY_STANDARD_REF)

    renumbered = align_practice_ids(json_content)
    if renumbered:
        logger.info("ITSM practices renumbered by name: %s", "; ".join(renumbered))
    mirror_operational_kpis(json_content)
    val = validate_itsm_maturity_json(json_content)
    if not val["valid"]:
        return f"ERROR: ITSM maturity JSON validation failed: {'; '.join(map(issue_text, val['issues']))}"

    # Release Hardening #1 & #2: Enforce consistency gate & pure 5-dimension derived practice scores on persist
    from process_toolkit.itsm_maturity.validation import (
        ItsmMaturityConsistencyError,
        enforce_itsm_maturity_consistency_gate,
    )
    try:
        gate = enforce_itsm_maturity_consistency_gate(
            json_content,
            artifact_label="ITSM maturity JSON",
            strict=True,
            auto_sync=True,
        )
        # A restore passes the same checks, but the file is saved as it is.
        json_content = gate["data"] if restored is None else restored
    except ItsmMaturityConsistencyError as exc:
        return f"ERROR: {exc}"

    out_path = paths.output_path(ITSM_MATURITY_JSON_FILENAME)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(json_content, f, indent=2, ensure_ascii=False)
    logger.info("Persisted validated ITSM maturity JSON to %s", out_path)
    rating = rating_in_words(json_content, 5)
    return f"SUCCESS: Persisted validated ITSM maturity assessment to {out_path}{'.' + rating if rating else ''}"
