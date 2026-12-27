"""Guided, Agent-Driven Turn-by-Turn Self-Assessment Engine for Vendor-Neutral ITSM Maturity.

Allows the ITSM Maturity Consultant Agent to proactively drive an assessment
question-by-question for an SME — either across the full Vendor-Neutral ITSM
Maturity v2.0 framework or a user-selected subset of practices/domains —
persisting each answer incrementally to `itsm_maturity_data.json`, honestly
tracking `"not_known"` and `"not_applicable"` responses without fabrication,
and generating objective ratings (with Fragile Heroics detection) plus Word
(.docx), PowerPoint (.pptx), and Excel (.xlsx) deliverables upon completion
or whenever the SME decides to finish.
"""

from __future__ import annotations

import datetime
import json
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit import paths
from process_toolkit.assessment.ratings import mark_calculated_ratings
from process_toolkit.assessment.guards import flatten_sections, set_other_assessment_aside
from process_toolkit.assessment.interview_rules import (
    SCOPE_KEPT, keeps_scope, ORGANIZATION_NEEDED, STATUSES, Scope, baseline_answer, names_an_organization, normalize_status, organization_from_answer, question_text, read_scope,
    read_turn, repeats_introduction, scope_not_recognized, setup_note, step_answered,
)
from process_toolkit.schema.itsm_maturity_json import (
    ITSM_MATURITY_JSON_FILENAME,
    load_itsm_maturity_template,
    load_master_itsm_maturity_json,
    persist_final_itsm_maturity_json,
)
from .spreadsheet import _set_nested_val
from .update import (
    _parse_metrics_from_text,
    _recalculate_maturities_and_score,
    _snapshot_ratings,
    unused_fields,
    update_itsm_maturity_assessment,
)
from .validation import (
    get_captured_organization_name,
    has_any_captured_assessment_data,
    suggest_itsm_maturity_rating,
)

ITSM_INTERVIEW_STEPS: List[Dict[str, Any]] = [
    {
        "step_id": "org_and_scope",
        "area_key": "organization_and_scope",
        "area_label": "Organization, ITSM Platform & Assessment Scope",
        "always_include": True,
        "question": (
            "To start your ITSM maturity self-assessment: what is your organization name, what "
            "primary ITSM platform/tooling do you use (e.g. ServiceNow, Jira Service Management, "
            "Freshservice, BMC, or custom), and do you want to assess the full framework or only "
            "specific areas?"
        ),
        "why_it_matters": "Anchors report metadata, industry profile weighting, and scope boundaries.",
        "target_fields": [
            "document_metadata.organization_name",
            "document_metadata.scope",
            "executive_summary.primary_itsm_platform",
        ],
        "answer_examples": "e.g., 'Apex Global — Jira Service Management, full ITSM assessment'",
    },
    {
        "step_id": "volume_and_cost",
        "area_key": "executive_summary",
        "area_label": "Ticket Volume & IT Operations Cost Baseline",
        "question": (
            "Roughly how many incidents and service requests do you handle per year, and do you "
            "have an approximate annual IT Operations / Service Desk spend or average cost per ticket?"
        ),
        "why_it_matters": "Establishes the baseline for indicative operational efficiency and shift-left modeling.",
        "target_fields": [
            "executive_summary.annual_ticket_volume",
            "executive_summary.annual_it_ops_spend_estimate",
            "executive_summary.avg_cost_per_ticket",
        ],
        "answer_examples": "e.g., '~85,000 tickets/yr, $9M IT Ops spend' or 'Not known'",
    },
    {
        "step_id": "incident_ops",
        "area_key": "incident_and_event_ops",
        "area_label": "Incident & Major Incident Response",
        "question": (
            "How are P1/Major Incidents handled (bridge command, comms, blameless PIRs), roughly "
            "what is your average P1 Mean Time to Restore (MTTR in minutes), and is monitoring "
            "correlated into incident alerts?"
        ),
        "why_it_matters": "Separates repeatable major-incident governance from heroic individual firefighting.",
        "target_fields": [
            "service_management_domains.incident_and_event_ops.p1_mttr_minutes",
            "service_management_domains.incident_and_event_ops.major_incident_command_maturity",
        ],
        "answer_examples": "e.g., 'P1 MTTR ~95 minutes; informal Teams bridge, PIRs done inconsistently'",
    },
    {
        "step_id": "service_desk_kcs",
        "area_key": "service_desk_and_experience",
        "area_label": "Service Desk, Request Fulfillment & Knowledge (KCS)",
        "question": (
            "What is your Service Desk First-Contact Resolution (FCR %), self-service portal "
            "deflection rate (%), and how are standard service requests and knowledge articles (KCS) "
            "maintained?"
        ),
        "why_it_matters": "Captures shift-left efficiency, request automation, and knowledge health.",
        "target_fields": [
            "service_management_domains.service_desk_and_experience.first_contact_resolution_percentage",
            "service_management_domains.service_desk_and_experience.self_service_deflection_percentage",
            "service_management_domains.service_desk_and_experience.knowledge_kcs_maturity",
        ],
        "answer_examples": "e.g., 'FCR ~62%, deflection ~18%; knowledge articles are stale and rarely updated'",
    },
    {
        "step_id": "change_release",
        "area_key": "change_and_release",
        "area_label": "Change Enablement, CAB & Release Automation",
        "question": (
            "What is your Change Failure Rate (CFR %), what share of changes are pre-approved "
            "standard/automated changes (%), and how does CAB / CI-CD release governance work?"
        ),
        "why_it_matters": "Measures whether change control genuinely reduces risk or acts as a manual bottleneck.",
        "target_fields": [
            "service_management_domains.change_and_release.change_failure_rate_percentage",
            "service_management_domains.change_and_release.standard_automated_change_percentage",
            "service_management_domains.change_and_release.cab_governance_model",
        ],
        "answer_examples": "e.g., 'CFR ~14%, 30% standard changes; weekly manual CAB reviews everything'",
    },
    {
        "step_id": "service_design_orr",
        "area_key": "change_and_release",
        "area_label": "Service Design & Operational Readiness Review (ORR)",
        "question": (
            "Before new or materially changed services go live, do they pass a formal Operational "
            "Readiness Review (ORR) verifying support models, monitoring, runbooks, CMDB entries, "
            "and acceptance criteria?"
        ),
        "why_it_matters": "Prevents unready projects from throwing unstable workloads over the wall to operations.",
        "target_fields": [
            "service_management_domains.change_and_release.service_design_orr_gate",
            "service_management_domains.change_and_release.service_introduction_readiness",
        ],
        "answer_examples": "e.g., 'Informal checklist only — projects frequently bypass operations before launch'",
    },
    {
        "step_id": "cmdb_asset",
        "area_key": "cmdb_and_asset_mgmt",
        "area_label": "CMDB, Dependency Mapping & IT Asset Management",
        "question": (
            "How automated is CMDB discovery and service dependency mapping, roughly what is your "
            "estimated CMDB accuracy (%), and how are hardware/software assets reconciled?"
        ),
        "why_it_matters": "Accurate CI/service topology underpins change risk assessment and incident impact analysis.",
        "target_fields": [
            "service_management_domains.cmdb_and_asset_mgmt.cmdb_accuracy_percentage",
            "service_management_domains.cmdb_and_asset_mgmt.cmdb_discovery_automation",
        ],
        "answer_examples": "e.g., 'CMDB accuracy ~55%; servers discovered, cloud/Kubernetes largely manual'",
    },
    {
        "step_id": "problem_ci",
        "area_key": "problem_and_improvement",
        "area_label": "Problem Management & Continual Improvement",
        "question": (
            "What percentage of incidents are repeat issues, do you run proactive root-cause "
            "analysis with a Known Error Database (KEDB), and is there a tracked continual "
            "improvement backlog?"
        ),
        "why_it_matters": "Eliminating recurring incidents frees engineering capacity and reduces burnout.",
        "target_fields": [
            "service_management_domains.problem_and_improvement.repeat_incident_rate_percentage",
            "service_management_domains.problem_and_improvement.proactive_problem_management",
        ],
        "answer_examples": "e.g., 'Repeat incidents ~24%; reactive RCAs only after P1 outages'",
    },
    {
        "step_id": "sla_xla_resilience",
        "area_key": "service_levels_and_resilience",
        "area_label": "SLAs, Experience (XLAs), Availability & DR Continuity",
        "question": (
            "What is your overall SLA attainment (%), do you measure employee experience (CSAT/XLAs), "
            "and how often are DR/continuity failover tests run for Tier-1 services?"
        ),
        "why_it_matters": "Identifies Fragile Heroics (high SLAs masking weak capability) and resilience gaps.",
        "target_fields": [
            "service_management_domains.service_levels_and_resilience.sla_attainment_percentage",
            "service_management_domains.service_levels_and_resilience.dr_continuity_testing_cadence",
        ],
        "answer_examples": "e.g., 'SLA 93%, basic ticket CSAT; annual DR tabletop for Tier-1 apps'",
    },
    {
        "step_id": "data_reporting",
        "area_key": "service_levels_and_resilience",
        "area_label": "ITSM Data Quality & Executive Reporting",
        "question": (
            "Are ITSM KPI definitions standardized across teams with automated executive dashboards "
            "and data-quality governance, or are reports pulled manually into spreadsheets?"
        ),
        "why_it_matters": "Ensures leadership decisions rest on trustworthy, consistent operational telemetry.",
        "target_fields": [
            "service_management_domains.service_levels_and_resilience.itsm_data_quality_and_governance",
            "service_management_domains.service_levels_and_resilience.executive_reporting_consistency",
        ],
        "answer_examples": "e.g., 'Monthly PowerPoint assembled manually from CSV exports; KPI definitions vary by team'",
    },
    {
        "step_id": "strategy_ownership_grc",
        "area_key": "service_strategy_and_portfolio",
        "area_label": "Service Ownership, Catalog & GRC Governance",
        "question": (
            "Are named Service Owners formally accountable for service KPIs, budgets, and roadmaps, "
            "and how complete are your business service catalog and audit/GRC evidence controls?"
        ),
        "why_it_matters": "Named service ownership is one of the strongest predictors of sustained ITSM maturity.",
        "target_fields": [
            "service_management_domains.service_strategy_and_portfolio.service_ownership_model",
            "service_management_domains.service_strategy_and_portfolio.service_catalog_completeness",
            "service_management_domains.service_strategy_and_portfolio.grc_audit_control_automation",
        ],
        "answer_examples": "e.g., 'Application leads exist but lack formal KPI/budget ownership; audit evidence is manual'",
    },
    {
        "step_id": "supplier_siam_security",
        "area_key": "supplier_and_security_ops",
        "area_label": "Supplier / SIAM & Security Ops Integration (Optional / N/A if unused)",
        "question": (
            "How are external MSPs/vendors integrated into your ITSM workflows (SIAM/eBonding), and "
            "how automated are Joiner-Mover-Leaver access provisioning and SOC-to-ITSM incident handoffs?"
        ),
        "why_it_matters": "Captures multi-vendor handoff friction and security/access operational risk.",
        "target_fields": [
            "service_management_domains.supplier_and_security_ops.siam_multi_vendor_integration",
            "service_management_domains.supplier_and_security_ops.jml_access_provisioning_automation",
        ],
        "answer_examples": "e.g., 'Vendors receive emailed tickets; JML partially automated in Entra ID' or 'N/A'",
    },
    {
        "step_id": "modern_ai_sre_product",
        "area_key": "incident_and_event_ops",
        "area_label": "AI Service Ops, SRE & Product Model Alignment (Optional / N/A if unused)",
        "question": (
            "Are you using AI-assisted triage/knowledge/AIOps, SRE SLOs & error budgets, or a "
            "Product/Platform operating model integrated with ITSM — or are those out of scope?"
        ),
        "why_it_matters": "Benchmarks modern reliability and AI governance maturity when applicable.",
        "target_fields": [
            "service_management_domains.incident_and_event_ops.ai_service_ops_maturity",
            "service_management_domains.service_levels_and_resilience.sre_error_budgets_and_reviews",
            "service_management_domains.problem_and_improvement.product_operating_model_alignment",
        ],
        "answer_examples": "e.g., 'Pilot AI ticket categorization only; no formal error budgets yet' or 'N/A'",
    },
    {
        "step_id": "culture_interviews",
        "area_key": "stakeholder_interviews",
        "area_label": "Culture, Executive Sponsorship & Cross-Team Collaboration",
        "question": (
            "Finally, from a culture perspective: how strong is executive sponsorship for ITSM, how "
            "does the business perceive IT service quality, and how well do Service Desk, Ops, and "
            "Engineering collaborate?"
        ),
        "why_it_matters": "Surfaces cultural adoption barriers that pure process metrics miss.",
        "target_fields": ["stakeholder_interviews"],
        "answer_examples": "e.g., 'CIO sponsors modernization, but Dev teams view Change Control as bureaucracy'",
    },
]

_ITSM_STEP_BY_ID: Dict[str, Dict[str, Any]] = {s["step_id"]: s for s in ITSM_INTERVIEW_STEPS}

_PLATFORM_RE = re.compile(
    r"\b(?:ServiceNow|Jira Service Management|Freshservice|BMC (?:Helix|Remedy)|Zendesk|Ivanti(?: Neurons)?|ManageEngine(?: ServiceDesk Plus)?|TOPdesk|HaloITSM|SysAid|Cherwell)\b",
    re.IGNORECASE,
)

# Words that show which question an answer is about.
_STEP_KEYWORDS: Dict[str, tuple] = {
    "org_and_scope": (),
    "volume_and_cost": ("ticket volume", "tickets", "spend", "budget", "cost per ticket"),
    "incident_ops": ("incident", "p1", "mttr", "war room", "bridge", "commander", "outage", "alert", "monitoring", "pir"),
    "service_desk_kcs": ("service desk", "help desk", "fcr", "first contact", "knowledge", "kcs", "self service", "portal", "deflection", "wiki", "virtual agent"),
    "change_release": ("change", "cab", "cfr", "release", "deployment", "ci cd", "pipeline"),
    "service_design_orr": ("service design", "readiness", "orr", "go live", "handover", "transition"),
    "cmdb_asset": ("cmdb", "configuration item", "discovery", "asset", "dependency map", "service map", "licence", "license"),
    "problem_ci": ("problem management", "problem record", "root cause", "rca", "repeat incident", "known error", "improvement"),
    "sla_xla_resilience": ("sla", "slas", "slo", "xla", "xlas", "availability", "disaster", "dr", "continuity", "failover", "rto", "rpo"),
    "data_reporting": ("report", "dashboard", "data quality", "bi", "metrics"),
    "strategy_ownership_grc": ("service owner", "catalog", "catalogue", "governance", "grc", "audit", "portfolio"),
    "supplier_siam_security": ("supplier", "vendor", "siam", "msp", "msps", "outsource", "third party", "access request", "offboarding"),
    "modern_ai_sre_product": ("aiops", "sre", "error budget", "product team", "product model", "agentic", "chatops"),
    "culture_interviews": ("culture", "sponsor", "sponsorship", "morale", "burnout", "collaboration"),
}


def _step_has_captured_data(step: Dict[str, Any], data: Dict[str, Any]) -> bool:
    sid = step["step_id"]
    exec_sum = data.get("executive_summary") or {}
    domains = data.get("service_management_domains") or {}

    if sid == "org_and_scope":
        return bool(get_captured_organization_name(data))
    if sid == "volume_and_cost":
        return bool(
            exec_sum.get("annual_ticket_volume")
            or (isinstance(exec_sum.get("annual_ticket_volume_count"), (int, float)) and exec_sum["annual_ticket_volume_count"] > 0)
            or exec_sum.get("annual_it_ops_spend_estimate")
        )
    if sid == "culture_interviews":
        return bool(data.get("stakeholder_interviews"))

    # Check any target field for this specific step
    for tf in step.get("target_fields") or []:
        parts = tf.split(".")
        cur: Any = data
        for p in parts:
            cur = cur.get(p) if isinstance(cur, dict) else None
        if cur is not None:
            s = str(cur).strip()
            if s and s.lower() not in ("not assessed", "n/a", "none", "unknown", "tbd"):
                return True
    return False


def _normalize_scope_text(text: str) -> str:
    """Collapses any run of non-alphanumeric characters to a single space so
    punctuation differences (e.g. 'Supplier/SIAM' vs. 'Supplier / SIAM') never
    prevent an otherwise-matching scope term from hitting."""
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _matches_scope(step: Dict[str, Any], scope_terms: List[str]) -> bool:
    if step.get("always_include") or not scope_terms:
        return True
    hay = _normalize_scope_text(f"{step['step_id']} {step['area_key']} {step['area_label']}")
    for term in scope_terms:
        t = _normalize_scope_text(term)
        if t and (t in hay or hay in t):
            return True
    return False


def _read_scope(scope_areas: Optional[List[str]]) -> Scope:
    topics = [s for s in ITSM_INTERVIEW_STEPS if not s.get("always_include")]
    return read_scope(scope_areas, lambda name: any(_matches_scope(s, [name]) for s in topics))


def _available_areas() -> List[str]:
    return [s["area_label"] for s in ITSM_INTERVIEW_STEPS if not s.get("always_include")]


def _save_interview_json_safe(data: Dict[str, Any]) -> str:
    if has_any_captured_assessment_data(data) and get_captured_organization_name(data):
        return persist_final_itsm_maturity_json(data)
    out_path = paths.output_path(ITSM_MATURITY_JSON_FILENAME)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return f"SUCCESS: Saved ITSM Maturity interview draft at {out_path}"


def next_itsm_maturity_assessment_question(
    scope_areas: Optional[List[str]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Determines the single next outstanding Vendor-Neutral ITSM Maturity
    self-assessment question, honoring already-captured fields, user-selected
    scope, 'not_known' items, and 'not_applicable' exclusions."""
    if data is None or not isinstance(data, dict) or not data:
        data = load_master_itsm_maturity_json()
    if not isinstance(data, dict):
        data = load_itsm_maturity_template()

    state = data.get("assessment_interview_state") or {}
    scope = _read_scope(scope_areas)
    if scope.unknown and not scope.areas:
        return scope_not_recognized("ITSM", scope.unknown, _available_areas())
    kept_scope = keeps_scope(state, scope.areas)
    active_scope = list(scope.areas if scope.areas is not None and not kept_scope else state.get("scope_areas") or [])
    unknown_steps = state.get("unknown_steps") or {}
    na_steps = set(state.get("not_applicable_steps") or [])
    notes_by_step = state.get("notes_by_step") or {}

    scoped_steps = [s for s in ITSM_INTERVIEW_STEPS if _matches_scope(s, active_scope)]

    answered: List[str] = []
    unknown: List[str] = []
    not_applicable: List[str] = []
    remaining: List[Dict[str, Any]] = []

    for step in scoped_steps:
        sid = step["step_id"]
        if sid in na_steps:
            not_applicable.append(step["area_label"])
        elif sid in unknown_steps:
            unknown.append(step["area_label"])
        elif _step_has_captured_data(step, data) or sid in notes_by_step:
            answered.append(step["area_label"])
        else:
            remaining.append(step)

    total = len(scoped_steps)
    handled = len(answered) + len(unknown) + len(not_applicable)
    pct = round((handled / total) * 100.0, 1) if total else 100.0
    ready = bool(get_captured_organization_name(data)) and (
        has_any_captured_assessment_data(data) or bool(notes_by_step)
    )

    next_q: Optional[Dict[str, Any]] = None
    if remaining:
        s = remaining[0]
        next_q = {
            "step_id": s["step_id"],
            "area_key": s["area_key"],
            "area_label": s["area_label"],
            "question": s["question"],
            "why_it_matters": s["why_it_matters"],
            "target_fields": s["target_fields"],
            "answer_examples": s["answer_examples"],
            "supports_unknown": True,
            "supports_na": not bool(s.get("always_include")),
            "step_number": handled + 1,
            "total_steps": total,
        }
        next_q["question_text"] = question_text(next_q)

    return {
        "status": "ASK_NEXT" if next_q else "COMPLETE",
        "organization_name": get_captured_organization_name(data) or "",
        "mode": "partial" if active_scope else "full",
        "scope_areas": active_scope,
        **({"unrecognized_scope_areas": scope.unknown} if scope.unknown else {}),
        "progress": {
            "answered_count": len(answered),
            "unknown_count": len(unknown),
            "not_applicable_count": len(not_applicable),
            "remaining_count": len(remaining),
            "total_scoped": total,
            "percent_done": pct,
        },
        **({"question_text": next_q["question_text"]} if next_q else {}),
        "next_question": next_q,
        "answered_areas": answered,
        "unknown_areas": unknown,
        "not_applicable_areas": not_applicable,
        "remaining_areas": [s["area_label"] for s in remaining],
        "open_step_ids": [s["step_id"] for s in remaining],
        "ready_to_finalize": ready,
        **({"scope_note": SCOPE_KEPT} if kept_scope else {}),
        "guidance_hint": (
            "Ask ONLY this one focused question (keeping vendor-neutral ITSM terminology). "
            "Remind the SME lightly they can answer with what they know, say 'Not known' to flag "
            "it honestly without guessing, say 'N/A' to exclude it, or say 'Finish' anytime to "
            "generate ratings and deliverables from what is captured so far."
            if next_q
            else "All scoped questions are resolved. Offer to finalize and generate the objective "
            "ITSM maturity rating (Initial -> Optimizing) plus Word report (.docx), PowerPoint deck "
            "(.pptx), and Excel workbook (.xlsx)."
        ),
    }


def record_itsm_maturity_interview_response(
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    practice_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    scope_areas: Optional[List[str]] = None,
    organization_name: Optional[str] = None,
    finalize_and_generate: bool = False,
) -> Dict[str, Any]:
    """Records a single turn of an agent-driven ITSM Maturity self-assessment
    interview into `itsm_maturity_data.json` and returns the next outstanding
    question (or finalizes and generates objective ratings + Word/PowerPoint/Excel
    deliverables).

    `response_status`: `"start"` | `"answered"` | `"not_known"` | `"not_applicable"` | `"finalize"`.
    """
    data = load_master_itsm_maturity_json()
    if not isinstance(data, dict) or not data:
        data = load_itsm_maturity_template()

    status_norm = normalize_status(response_status)
    if status_norm not in STATUSES:
        return {"status": "ERROR", "message": f"ERROR: Nothing was saved. Unsupported response_status '{response_status}'."}
    scope = _read_scope(scope_areas)
    set_aside = None
    if status_norm == "start" and organization_name and has_any_captured_assessment_data(data) and not (scope.unknown and not scope.areas):
        set_aside = set_other_assessment_aside("itsm_maturity", get_captured_organization_name(data), organization_name, "interview")
        if set_aside:
            data = load_itsm_maturity_template()

    outstanding = next_itsm_maturity_assessment_question(data=data)
    open_step = (outstanding.get("next_question") or {}).get("step_id")
    turn = read_turn(
        status_norm, answer_text, scope_areas if not scope_areas or scope.unknown else scope.areas,
        under_way=bool((data.get("assessment_interview_state") or {}).get("started_at")),
        asking_organization=open_step == "org_and_scope",
        structured=bool(field_updates or practice_updates or dimension_updates or interview_updates),
        has_metrics=bool(_parse_metrics_from_text(answer_text)) if answer_text else False,
    )
    status_norm, answer_text = turn.status, turn.answer
    if status_norm == "answered" and open_step == "volume_and_cost" and step_id in ("", open_step) and not turn.scope_areas and repeats_introduction(answer_text, get_captured_organization_name(data)):
        return {
            **next_itsm_maturity_assessment_question(data=data), "action": "RECORDED", "recorded_step": "org_and_scope", "response_status": status_norm, "recorded_fields": [],
            "message": "The organization and scope were already saved. Now ask next_question; it has not been answered.",
        }
    scope = _read_scope(turn.scope_areas)
    if scope.unknown and not scope.areas:
        return {**scope_not_recognized("ITSM", scope.unknown, _available_areas()), "saved": False}
    field_updates = flatten_sections(field_updates, data)
    problems = unused_fields(field_updates, data)
    if problems:
        return {"status": "ERROR", "message": "ERROR: Nothing was saved. " + "; ".join(problems), "recorded_fields": []}

    notes: Dict[str, str] = {}
    if status_norm in ("answered", "not_known", "not_applicable"):
        asked = step_id or open_step
        about = step_answered(asked, answer_text, status_norm, outstanding.get("open_step_ids") or [], _STEP_KEYWORDS, "volume_and_cost")
        if about != asked:
            labels = {s["step_id"]: s["area_label"] for s in ITSM_INTERVIEW_STEPS}
            notes["routing_note"] = f"The answer was about {labels[about]}, so it was recorded there. {labels.get(asked, asked)} is still open."
        step_id = about or ""
        if step_id == "org_and_scope" and status_norm == "answered" and not (organization_name or get_captured_organization_name(data)):
            named = organization_from_answer(answer_text) if names_an_organization(answer_text) else ""
            if named:
                organization_name = named
            elif not (field_updates or {}).get("document_metadata.organization_name"):
                return dict(ORGANIZATION_NEEDED)
        started = bool((data.get("assessment_interview_state") or {}).get("started_at"))
        notes.update(setup_note(str(organization_name or (field_updates or {}).get("document_metadata.organization_name") or get_captured_organization_name(data) or ""), started))

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    state = data.setdefault("assessment_interview_state", {})
    state.setdefault("started_at", now_iso)
    state["updated_at"] = now_iso
    state.setdefault("unknown_steps", {})
    state.setdefault("not_applicable_steps", [])
    state.setdefault("not_applicable_areas", [])
    state.setdefault("notes_by_step", {})
    if scope.areas is not None:
        state["scope_areas"] = list(scope.areas)
        state["mode"] = "partial" if scope.areas else "full"
    else:
        state.setdefault("scope_areas", [])
        state.setdefault("mode", "partial" if state["scope_areas"] else "full")

    if organization_name and str(organization_name).strip():
        _set_nested_val(data, "document_metadata.organization_name", str(organization_name).strip())

    step = _ITSM_STEP_BY_ID.get(step_id) if step_id else None
    recorded_fields: List[str] = []
    platform = _PLATFORM_RE.search(answer_text or "") if status_norm == "start" or (status_norm == "answered" and step_id == "org_and_scope") else None
    if platform and not (data.get("executive_summary") or {}).get("primary_itsm_platform"):
        _set_nested_val(data, "executive_summary.primary_itsm_platform", platform.group(0))
        recorded_fields.append("executive_summary.primary_itsm_platform")

    if status_norm == "start":
        state["status"] = "in_progress"
        if answer_text:
            for k, v in _parse_metrics_from_text(answer_text).items():
                _set_nested_val(data, k, v)
                recorded_fields.append(k)
        if field_updates:
            for k, v in field_updates.items():
                _set_nested_val(data, k, v)
                recorded_fields.append(k)
        _save_interview_json_safe(data)
        nxt = next_itsm_maturity_assessment_question(data=data)
        return {
            **nxt,
            "action": "STARTED",
            "recorded_step": "start",
            "recorded_fields": recorded_fields,
            **({"annual_spend": (
                "No annual spend is saved. If the user's message states one, save it before you ask the question: call this tool again "
                "with response_status=start and only field_updates={\"executive_summary.annual_it_ops_spend_estimate\": \"<amount>\"}."
            )} if not (data.get("executive_summary") or {}).get("annual_it_ops_spend_estimate") else {}),
            **({"unrecognized_scope_areas": scope.unknown} if scope.unknown else {}),
            **({"previous_assessment_kept": set_aside} if set_aside else {}),
            **({"scope_note": SCOPE_KEPT} if turn.kept_scope else {}),
            **({"message": "The interview's scope was changed. Earlier answers are kept, and this was not an answer to a question."} if turn.rescoped else {}),
        }

    if status_norm == "not_known":
        sid = step_id or open_step or "unspecified"
        step = _ITSM_STEP_BY_ID.get(sid)
        state["unknown_steps"][sid] = {
            "area_label": step["area_label"] if step else sid,
            "note": answer_text.strip() or "SME indicated information is currently not known.",
            "recorded_at": now_iso,
        }
        state["status"] = "in_progress"
        _save_interview_json_safe(data)

    elif status_norm == "not_applicable":
        sid = step_id or open_step or ""
        step = _ITSM_STEP_BY_ID.get(sid)
        if sid and sid not in state["not_applicable_steps"]:
            state["not_applicable_steps"].append(sid)
        if step and step["area_key"] not in state["not_applicable_areas"] and not step.get("always_include"):
            # Only exclude whole domain if no other active step shares it or label explicitly matches
            shared = sum(
                1 for other in ITSM_INTERVIEW_STEPS
                if other["area_key"] == step["area_key"] and other["step_id"] not in state["not_applicable_steps"]
            )
            term = step["area_key"] if shared == 0 else step["area_label"]
            if term not in state["not_applicable_areas"]:
                state["not_applicable_areas"].append(term)
        state["status"] = "in_progress"
        _save_interview_json_safe(data)

    elif status_norm == "answered":
        ratings_before = _snapshot_ratings(data)
        sid = step_id or open_step or ""
        step = _ITSM_STEP_BY_ID.get(sid)
        if answer_text:
            for k, v in _parse_metrics_from_text(answer_text).items():
                _set_nested_val(data, k, v)
                recorded_fields.append(k)
        if sid == "volume_and_cost":
            for k, v in baseline_answer(answer_text).items():
                path = {"spend": "executive_summary.annual_it_ops_spend_estimate", "tickets": "executive_summary.annual_ticket_volume"}.get(k)
                if path and path not in recorded_fields and path not in (field_updates or {}):
                    _set_nested_val(data, path, v)
                    recorded_fields.append(path)
        if field_updates:
            for k, v in field_updates.items():
                _set_nested_val(data, k, v)
                recorded_fields.append(k)
        if step and answer_text.strip():
            state["notes_by_step"][sid] = answer_text.strip()
            if sid == "culture_interviews" and not interview_updates:
                interviews = data.setdefault("stakeholder_interviews", [])
                if isinstance(interviews, list):
                    interviews.append({
                        "role": "SME Self-Assessment Lead",
                        "summary": answer_text.strip(),
                    })
                    recorded_fields.append("stakeholder_interviews")
            elif not recorded_fields and not step.get("always_include") and step["area_key"] not in ("executive_summary", "stakeholder_interviews"):
                dom_obj = data.setdefault("service_management_domains", {}).setdefault(step["area_key"], {})
                if isinstance(dom_obj, dict):
                    dom_obj[f"{sid}_sme_notes"] = answer_text.strip()
                    recorded_fields.append(f"service_management_domains.{step['area_key']}.{sid}_sme_notes")
        if sid in state["unknown_steps"]:
            state["unknown_steps"].pop(sid, None)

        if practice_updates or dimension_updates or findings_to_add or interview_updates:
            from .update import (
                _upsert_itsm_dimensions,
                _upsert_itsm_list_records,
                _upsert_itsm_practices,
                itsm_score_issues,
            )
            score_issues = itsm_score_issues(practice_updates, dimension_updates)
            if score_issues:
                return {
                    "status": "ERROR",
                    "message": f"ERROR: The answer was not saved. {'; '.join(score_issues)}",
                    "recorded_step": sid,
                    "recorded_fields": [],
                }
            if practice_updates:
                recorded_fields.extend(_upsert_itsm_practices(data, practice_updates))
            if dimension_updates:
                recorded_fields.extend(_upsert_itsm_dimensions(data, dimension_updates))
            if findings_to_add:
                recorded_fields.extend(_upsert_itsm_list_records(data, "observations_and_findings", findings_to_add, "FIND"))
            if interview_updates:
                recorded_fields.extend(_upsert_itsm_list_records(data, "stakeholder_interviews", interview_updates, ""))

        _recalculate_maturities_and_score(data, ratings_before, recorded_fields)
        mark_calculated_ratings(data, "service_management_domains", ratings_before, recorded_fields)
        state["status"] = "in_progress"
        save_message = _save_interview_json_safe(data)
        if save_message.startswith("ERROR:"):
            return {
                "status": "ERROR",
                "message": save_message,
                "recorded_step": sid,
                "recorded_fields": [],
            }

    if status_norm == "finalize" or finalize_and_generate:
        if not get_captured_organization_name(data):
            return {
                "status": "ERROR",
                "message": "Cannot finalize ITSM Maturity assessment without an organization name. Ask the SME for document_metadata.organization_name first.",
                **next_itsm_maturity_assessment_question(data=data),
            }
        if not has_any_captured_assessment_data(data) and not (state["notes_by_step"] or findings_to_add):
            return {
                **next_itsm_maturity_assessment_question(data=data),
                "status": "INSUFFICIENT_DATA",
                "message": (
                    "No rating or files were produced, because every area so far is open, not known or N/A. "
                    "Tell the user that, then ask only the next_question."
                ),
            }
        state["status"] = "completed"
        state["completed_at"] = now_iso

        extra_findings: List[Dict[str, Any]] = list(findings_to_add or [])
        if state["unknown_steps"]:
            unk_labels = [v.get("area_label", k) for k, v in state["unknown_steps"].items()]
            extra_findings.append({
                "id": "FIND-UNKNOWN-GAPS",
                "title": "Evidence Gaps Marked 'Not Known' During Guided Self-Assessment",
                "description": (
                    "The following areas were honestly flagged as Not Known during the guided SME interview "
                    "and require follow-up platform/telemetry verification (no values were fabricated): "
                    + "; ".join(unk_labels)
                ),
                "severity": "Medium",
                "confidence": "Low",
            })

        combined_notes = "\n".join(
            f"{k}: {v}" for k, v in (state.get("notes_by_step") or {}).items() if v
        )
        _save_interview_json_safe(data)

        update_res = update_itsm_maturity_assessment(
            update_request="Finalize guided ITSM maturity self-assessment, apply objective ratings, and generate all deliverables",
            findings_to_add=extra_findings or None,
            apply_suggested_ratings=True,
            interview_notes=combined_notes or answer_text or None,
            exclude_areas=state.get("not_applicable_areas") or None,
            regenerate_report=True,
            regenerate_deck=True,
            regenerate_spreadsheet=True,
        )
        rating_summary = suggest_itsm_maturity_rating(
            json_content=load_master_itsm_maturity_json(),
            interview_notes=combined_notes or None,
        )
        return {
            "status": "FINALIZED" if update_res.get("status") == "SUCCESS" else update_res.get("status"),
            "update_result": update_res,
            "suggested_rating": rating_summary,
            "unknown_areas": [v.get("area_label", k) for k, v in state["unknown_steps"].items()],
            "not_applicable_areas": list(state.get("not_applicable_areas") or []),
            "report_result": update_res.get("report_result"),
            "deck_path": update_res.get("deck_path"),
            "spreadsheet_path": update_res.get("spreadsheet_path"),
        }

    nxt = next_itsm_maturity_assessment_question(data=data)
    return {
        **nxt,
        "action": "RECORDED",
        **notes,
        "recorded_step": step_id or (step["step_id"] if step else ""),
        "response_status": status_norm,
        "recorded_fields": recorded_fields,
    }
