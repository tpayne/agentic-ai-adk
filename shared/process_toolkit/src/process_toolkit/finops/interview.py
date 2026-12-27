"""Guided, Agent-Driven Turn-by-Turn Self-Assessment Engine for FinOps.

Allows the FinOps Consultant Agent to proactively drive an assessment
question-by-question for an SME — either across the full FinOps Foundation
framework or a user-selected subset of domains — persisting each answer
incrementally to `finops_data.json`, honestly tracking `"not_known"` and
`"not_applicable"` responses without fabrication, and generating objective
ratings plus Word (.docx), PowerPoint (.pptx), and Excel (.xlsx) deliverables
upon completion or whenever the SME decides to finish.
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
from process_toolkit.schema.finops_json import (
    FINOPS_JSON_FILENAME,
    load_finops_template,
    load_master_finops_json,
    persist_final_finops_json,
)
from .capability_fields import FinOpsCapabilityError
from .spreadsheet import _set_nested_val
from .update import (
    _parse_metrics_from_text,
    _recalculate_maturities_and_score,
    _snapshot_ratings,
    unused_fields,
    update_finops_assessment,
)
from .validation import (
    get_captured_organization_name,
    has_any_captured_assessment_data,
    suggest_finops_maturity_rating,
)

# Ordered question bank covering Organization/Scope + Executive Spend Baseline + all 9 FinOps domains
FINOPS_INTERVIEW_STEPS: List[Dict[str, Any]] = [
    {
        "step_id": "org_and_scope",
        "area_key": "organization_and_scope",
        "area_label": "Organization, Cloud Footprint & Assessment Scope",
        "always_include": True,
        "question": (
            "To start your FinOps self-assessment: what is your organization name, which cloud "
            "providers are in scope (e.g. Azure, AWS, GCP, SaaS/AI), and would you like to assess "
            "the full FinOps framework or focus on specific areas?"
        ),
        "why_it_matters": "Anchors the baseline report title, provider-specific recommendations, and scope boundaries.",
        "target_fields": [
            "document_metadata.organization_name",
            "document_metadata.scope",
            "document_metadata.industry_sector",
        ],
        "answer_examples": "e.g., 'Contoso Retail — Azure & AWS production + dev subscriptions, full assessment'",
    },
    {
        "step_id": "spend_baseline",
        "area_key": "executive_summary",
        "area_label": "Annual Cloud Spend & FinOps Objectives",
        "question": (
            "Roughly what is your annual cloud spend (e.g. $2M/yr, $15M/yr), and are there any "
            "immediate FinOps goals or pain points (such as surprise bills, low RI/SP coverage, or "
            "untagged spend)?"
        ),
        "why_it_matters": "Calibrates indicative savings models and prioritizes high-value optimization levers.",
        "target_fields": [
            "executive_summary.annual_cloud_spend_estimate",
            "executive_summary.executive_takeaway",
        ],
        "answer_examples": "e.g., 'Around $8M/year on Azure; struggling with unallocated shared platform costs' or 'Not known'",
    },
    {
        "step_id": "cost_allocation",
        "area_key": "cost_allocation_and_metadata",
        "area_label": "Cost Allocation, Tagging & Showback/Chargeback",
        "question": (
            "Roughly what percentage of your cloud spend is accurately allocated to teams, products, "
            "or cost centers via tags/accounts, how do you split shared services (like networking or "
            "Kubernetes), and do you run showback or chargeback?"
        ),
        "why_it_matters": "Visibility and ownership are the foundation for every downstream FinOps optimization.",
        "target_fields": [
            "domains.cost_allocation_and_metadata.allocation_percentage",
            "domains.cost_allocation_and_metadata.tagging_enforcement",
            "domains.cost_allocation_and_metadata.shared_cost_strategy",
        ],
        "answer_examples": "e.g., '~72% allocated; shared services split manually in Excel; monthly showback only'",
    },
    {
        "step_id": "budgeting_forecasting",
        "area_key": "budgeting_and_forecasting",
        "area_label": "Budgeting, Forecasting & Anomaly Management",
        "question": (
            "How accurately do you forecast cloud spend (typical budget variance %), how often are "
            "forecasts refreshed, and how are sudden cost spikes/anomalies detected and acted on?"
        ),
        "why_it_matters": "Measures financial predictability and prevents surprise overruns before month-end.",
        "target_fields": [
            "domains.budgeting_and_forecasting.historical_variance_percentage",
            "domains.budgeting_and_forecasting.forecasting_cadence",
            "domains.budgeting_and_forecasting.anomaly_detection_maturity",
        ],
        "answer_examples": "e.g., 'Variance ~18%; quarterly spreadsheet forecasts; email alerts only for anomalies'",
    },
    {
        "step_id": "rate_optimization",
        "area_key": "rate_optimization",
        "area_label": "Rate Optimization (RIs, Savings Plans, CUDs & Discounts)",
        "question": (
            "What percentage of your eligible compute/database spend is covered by Reservations, "
            "Savings Plans, or CUDs, what is your commitment utilization (%), and who owns buying "
            "and managing those commitments?"
        ),
        "why_it_matters": "Commitment portfolio management is often the highest-leverage commercial savings lever.",
        "target_fields": [
            "domains.rate_optimization.commitment_coverage_percentage",
            "domains.rate_optimization.commitment_utilization_percentage",
            "domains.rate_optimization.commitment_ownership",
        ],
        "answer_examples": "e.g., '48% coverage, ~92% utilization; Finance buys 1-yr RIs ad-hoc once a year'",
    },
    {
        "step_id": "workload_optimization",
        "area_key": "workload_optimization",
        "area_label": "Workload Rightsizing, Idle Cleanup & Non-Prod Scheduling",
        "question": (
            "How do you handle idle/orphaned resources, VM/container rightsizing, and turning off "
            "non-production environments outside business hours (automated policies vs. manual reviews)?"
        ),
        "why_it_matters": "Usage reduction shrinks the compute baseline before locking in multi-year commitments.",
        "target_fields": [
            "domains.workload_optimization.rightsizing_automation",
            "domains.workload_optimization.idle_resource_management",
            "domains.workload_optimization.non_prod_scheduling",
        ],
        "answer_examples": "e.g., 'Azure Advisor reviewed quarterly manually; dev/test stays on 24/7'",
    },
    {
        "step_id": "unit_economics",
        "area_key": "unit_economics_and_kpis",
        "area_label": "Unit Economics & Business Value KPIs",
        "question": (
            "Do you track cloud unit economics (such as cost per active user, cost per transaction, "
            "or cloud COGS per product) alongside business growth metrics?"
        ),
        "why_it_matters": "Connects cloud spend to revenue and product margin instead of treating cloud solely as overhead.",
        "target_fields": [
            "domains.unit_economics_and_kpis.unit_cost_metrics",
            "domains.unit_economics_and_kpis.business_value_reporting",
        ],
        "answer_examples": "e.g., 'Not tracked yet — we only look at raw monthly bill' or 'Cost per order tracked monthly'",
    },
    {
        "step_id": "network_and_transfer",
        "area_key": "network_and_data_transfer",
        "area_label": "Network, Egress & Data Transfer Costs",
        "question": (
            "Do you monitor cloud network egress, cross-AZ/cross-region transfer, and NAT Gateway / "
            "ExpressRoute costs — and roughly what share of spend is network/data transfer?"
        ),
        "why_it_matters": "Unmonitored cross-AZ and egress fees frequently represent 5–15% of hidden cloud spend.",
        "target_fields": [
            "domains.network_and_data_transfer.egress_spend_percentage",
            "domains.network_and_data_transfer.architecture_cost_visibility",
        ],
        "answer_examples": "e.g., 'Egress is ~9% of spend; no visibility into cross-AZ traffic yet' or 'Not known'",
    },
    {
        "step_id": "governance_and_culture",
        "area_key": "organizational_governance_and_culture",
        "area_label": "FinOps Governance, Operating Model & Engineering Culture",
        "question": (
            "How is FinOps organized across Engineering, Finance, and Product (dedicated team vs. "
            "part-time champions), do engineers regularly review their own cloud costs, and are cost "
            "guardrails embedded in CI/CD or architecture reviews?"
        ),
        "why_it_matters": "Sustainable FinOps depends on cross-functional accountability and engineering adoption.",
        "target_fields": [
            "domains.organizational_governance_and_culture.operating_model",
            "domains.organizational_governance_and_culture.engineering_adoption",
            "domains.organizational_governance_and_culture.policy_guardrails",
        ],
        "answer_examples": "e.g., '1 part-time FinOps lead in Finance; engineers rarely log into Cost Management'",
    },
    {
        "step_id": "ai_and_data",
        "area_key": "ai_and_data_platforms",
        "area_label": "AI, Data Platforms & Modern Workloads (Optional / N/A if unused)",
        "question": (
            "Are AI/ML, LLM token usage, GPUs, or data platforms (Snowflake, Databricks, Fabric, "
            "BigQuery) a meaningful part of your cloud spend — and if so, how are those costs governed?"
        ),
        "why_it_matters": "AI and data platforms grow rapidly and need dedicated token/warehouse cost controls.",
        "target_fields": [
            "domains.ai_and_data_platforms.ai_workload_visibility",
            "domains.ai_and_data_platforms.data_platform_optimization",
        ],
        "answer_examples": "e.g., 'Databricks is 20% of spend with no cluster auto-termination' or 'N/A — not using AI/data platforms yet'",
    },
    {
        "step_id": "sustainability",
        "area_key": "sustainability",
        "area_label": "Cloud Sustainability & Carbon Reporting (Optional / N/A if out of scope)",
        "question": (
            "Do you currently measure or optimize cloud carbon emissions / sustainability metrics "
            "(e.g. cloud carbon dashboards or region/workload efficiency), or is Sustainability out of scope?"
        ),
        "why_it_matters": "Captures ESG reporting readiness when in scope, or cleanly excludes it when N/A.",
        "target_fields": [
            "domains.sustainability.carbon_tracking_maturity",
        ],
        "answer_examples": "e.g., 'Using Azure Emissions Impact Dashboard quarterly' or 'N/A — out of scope for this assessment'",
    },
]

_FINOPS_STEP_BY_ID: Dict[str, Dict[str, Any]] = {s["step_id"]: s for s in FINOPS_INTERVIEW_STEPS}

# Words that show which question an answer is about.
_STEP_KEYWORDS: Dict[str, tuple] = {
    "org_and_scope": (),
    "spend_baseline": ("annual spend", "cloud spend", "monthly spend", "cloud bill", "savings goal"),
    "cost_allocation": ("tag", "tagging", "allocation", "showback", "chargeback", "cost center", "unallocated"),
    "budgeting_forecasting": ("budget", "forecast", "anomaly", "variance"),
    "rate_optimization": ("commitment", "reserved instance", "ri", "ris", "savings plan", "cud", "cuds", "enterprise discount"),
    "workload_optimization": ("rightsize", "rightsizing", "idle", "orphan", "non prod", "schedule", "spot", "autoscaling"),
    "unit_economics": ("unit economics", "unit cost", "cost per", "business value"),
    "network_and_transfer": ("network", "egress", "data transfer", "nat gateway", "cdn", "private endpoint"),
    "governance_and_culture": ("governance", "culture", "operating model", "finops team", "accountability", "policy"),
    "ai_and_data": ("ai", "gpu", "llm", "token", "databricks", "snowflake", "data platform", "machine learning"),
    "sustainability": ("carbon", "sustainability", "emissions"),
}


def _step_has_captured_data(step: Dict[str, Any], data: Dict[str, Any]) -> bool:
    sid = step["step_id"]
    doc_meta = data.get("document_metadata") or {}
    exec_sum = data.get("executive_summary") or {}
    domains = data.get("domains") or {}

    if sid == "org_and_scope":
        return bool(get_captured_organization_name(data))
    if sid == "spend_baseline":
        return bool(
            exec_sum.get("annual_cloud_spend_estimate")
            or (isinstance(exec_sum.get("annual_cloud_spend_usd"), (int, float)) and exec_sum["annual_cloud_spend_usd"] > 0)
        )
    area_key = step["area_key"]
    dom_obj = domains.get(area_key)
    if not isinstance(dom_obj, dict):
        return False
    for k, v in dom_obj.items():
        if v is None:
            continue
        s = str(v).strip()
        if s and s.lower() not in ("not assessed", "n/a", "none", "unknown", "tbd"):
            return True
    return False


def _normalize_scope_text(text: str) -> str:
    """Collapses any run of non-alphanumeric characters to a single space so
    punctuation differences (e.g. 'Rate/Cost' vs. 'Rate / Cost', 'AI&Data' vs.
    'AI & Data') never prevent an otherwise-matching scope term from hitting."""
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
    topics = [s for s in FINOPS_INTERVIEW_STEPS if not s.get("always_include")]
    return read_scope(scope_areas, lambda name: any(_matches_scope(s, [name]) for s in topics))


def _available_areas() -> List[str]:
    return [s["area_label"] for s in FINOPS_INTERVIEW_STEPS if not s.get("always_include")]


def _save_interview_json_safe(data: Dict[str, Any]) -> str:
    """Persists full validated JSON once assessment data exists, or saves a clean
    interview draft JSON while only organization/interview state has been captured."""
    if has_any_captured_assessment_data(data) and get_captured_organization_name(data):
        return persist_final_finops_json(data)
    out_path = paths.output_path(FINOPS_JSON_FILENAME)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return f"SUCCESS: Saved FinOps interview draft at {out_path}"


def next_finops_assessment_question(
    scope_areas: Optional[List[str]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Determines the single next outstanding FinOps self-assessment question,
    honoring already-captured fields, user-selected scope, 'not_known' items,
    and 'not_applicable' exclusions."""
    if data is None or not isinstance(data, dict) or not data:
        data = load_master_finops_json()
    if not isinstance(data, dict):
        data = load_finops_template()

    state = data.get("assessment_interview_state") or {}
    scope = _read_scope(scope_areas)
    if scope.unknown and not scope.areas:
        return scope_not_recognized("FinOps", scope.unknown, _available_areas())
    kept_scope = keeps_scope(state, scope.areas)
    active_scope = list(scope.areas if scope.areas is not None and not kept_scope else state.get("scope_areas") or [])
    unknown_steps = state.get("unknown_steps") or {}
    na_steps = set(state.get("not_applicable_steps") or [])
    notes_by_step = state.get("notes_by_step") or {}

    scoped_steps = [s for s in FINOPS_INTERVIEW_STEPS if _matches_scope(s, active_scope)]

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
            "Ask ONLY this one focused question (or confirm scope if just starting). "
            "Remind the user lightly they can answer with what they know, say 'Not known' to flag "
            "it honestly without guessing, say 'N/A' to exclude it, or say 'Finish' anytime to "
            "generate ratings and deliverables from what is captured so far."
            if next_q
            else "All scoped questions are resolved. Offer to finalize and generate the objective "
            "Crawl/Walk/Run rating plus Word report (.docx), PowerPoint deck (.pptx), and Excel workbook (.xlsx)."
        ),
    }


def record_finops_interview_response(
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    capability_updates: Optional[List[Dict[str, Any]]] = None,
    lens_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    scope_areas: Optional[List[str]] = None,
    organization_name: Optional[str] = None,
    finalize_and_generate: bool = False,
) -> Dict[str, Any]:
    """Records a single turn of an agent-driven FinOps self-assessment interview
    into `finops_data.json` and returns the next outstanding question (or finalizes
    and generates objective ratings + Word/PowerPoint/Excel deliverables).

    `response_status`:
      - `"start"`: initializes/resumes guided mode (with optional `organization_name` & `scope_areas`).
      - `"answered"`: records the SME's answer into `finops_data.json` and advances to the next question.
      - `"not_known"`: honestly marks the area as unknown/unverified (no fabrication!) and advances.
      - `"not_applicable"`: marks the area N/A/out-of-scope so it is skipped and excluded on finalize.
      - `"finalize"`: computes objective ratings and generates Word, PowerPoint, and Excel deliverables.
    """
    data = load_master_finops_json()
    if not isinstance(data, dict) or not data:
        data = load_finops_template()

    status_norm = normalize_status(response_status)
    if status_norm not in STATUSES:
        return {"status": "ERROR", "message": f"ERROR: Nothing was saved. Unsupported response_status '{response_status}'."}
    scope = _read_scope(scope_areas)
    set_aside = None
    if status_norm == "start" and organization_name and has_any_captured_assessment_data(data) and not (scope.unknown and not scope.areas):
        set_aside = set_other_assessment_aside("finops", get_captured_organization_name(data), organization_name, "interview")
        if set_aside:
            data = load_finops_template()

    outstanding = next_finops_assessment_question(data=data)
    open_step = (outstanding.get("next_question") or {}).get("step_id")
    turn = read_turn(
        status_norm, answer_text, scope_areas if not scope_areas or scope.unknown else scope.areas,
        under_way=bool((data.get("assessment_interview_state") or {}).get("started_at")),
        asking_organization=open_step == "org_and_scope",
        structured=bool(field_updates or capability_updates or lens_updates),
        has_metrics=bool(_parse_metrics_from_text(answer_text)) if answer_text else False,
    )
    status_norm, answer_text = turn.status, turn.answer
    if status_norm == "answered" and open_step == "spend_baseline" and step_id in ("", open_step) and not turn.scope_areas and repeats_introduction(answer_text, get_captured_organization_name(data)):
        return {
            **next_finops_assessment_question(data=data), "action": "RECORDED", "recorded_step": "org_and_scope", "response_status": status_norm, "recorded_fields": [],
            "message": "The organization and scope were already saved. Now ask next_question; it has not been answered.",
        }
    scope = _read_scope(turn.scope_areas)
    if scope.unknown and not scope.areas:
        return {**scope_not_recognized("FinOps", scope.unknown, _available_areas()), "saved": False}
    field_updates = flatten_sections(field_updates, data)
    problems = unused_fields(field_updates, data)
    if problems:
        return {"status": "ERROR", "message": "ERROR: Nothing was saved. " + "; ".join(problems), "recorded_fields": []}

    notes: Dict[str, str] = {}
    if status_norm in ("answered", "not_known", "not_applicable"):
        asked = step_id or open_step
        about = step_answered(asked, answer_text, status_norm, outstanding.get("open_step_ids") or [], _STEP_KEYWORDS, "spend_baseline")
        if about != asked:
            labels = {s["step_id"]: s["area_label"] for s in FINOPS_INTERVIEW_STEPS}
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

    step = _FINOPS_STEP_BY_ID.get(step_id) if step_id else None
    recorded_fields: List[str] = []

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
        nxt = next_finops_assessment_question(data=data)
        return {
            **nxt,
            "action": "STARTED",
            "recorded_step": "start",
            "recorded_fields": recorded_fields,
            **({"annual_spend": (
                "No annual spend is saved. If the user's message states one, save it before you ask the question: call this tool again "
                "with response_status=start and only field_updates={\"executive_summary.annual_cloud_spend_estimate\": \"<amount>\"}."
            )} if not (data.get("executive_summary") or {}).get("annual_cloud_spend_estimate") else {}),
            **({"unrecognized_scope_areas": scope.unknown} if scope.unknown else {}),
            **({"previous_assessment_kept": set_aside} if set_aside else {}),
            **({"scope_note": SCOPE_KEPT} if turn.kept_scope else {}),
            **({"message": "The interview's scope was changed. Earlier answers are kept, and this was not an answer to a question."} if turn.rescoped else {}),
        }

    if status_norm == "not_known":
        sid = step_id or open_step or "unspecified"
        step = _FINOPS_STEP_BY_ID.get(sid)
        state["unknown_steps"][sid] = {
            "area_label": step["area_label"] if step else sid,
            "note": answer_text.strip() or "SME indicated information is currently not known.",
            "recorded_at": now_iso,
        }
        state["status"] = "in_progress"
        _save_interview_json_safe(data)

    elif status_norm == "not_applicable":
        sid = step_id or open_step or ""
        step = _FINOPS_STEP_BY_ID.get(sid)
        if sid and sid not in state["not_applicable_steps"]:
            state["not_applicable_steps"].append(sid)
        if step and step["area_key"] not in state["not_applicable_areas"] and not step.get("always_include"):
            state["not_applicable_areas"].append(step["area_key"])
        state["status"] = "in_progress"
        _save_interview_json_safe(data)

    elif status_norm == "answered":
        ratings_before = _snapshot_ratings(data)
        sid = step_id or open_step or ""
        step = _FINOPS_STEP_BY_ID.get(sid)
        if answer_text:
            for k, v in _parse_metrics_from_text(answer_text).items():
                _set_nested_val(data, k, v)
                recorded_fields.append(k)
        if sid == "spend_baseline":
            for k, v in baseline_answer(answer_text).items():
                path = {"spend": "executive_summary.annual_cloud_spend_estimate"}.get(k)
                if path and path not in recorded_fields and path not in (field_updates or {}):
                    _set_nested_val(data, path, v)
                    recorded_fields.append(path)
        if field_updates:
            for k, v in field_updates.items():
                _set_nested_val(data, k, v)
                recorded_fields.append(k)
        # If SME provided qualitative text for a domain step without explicit field_updates, record it cleanly
        if step and answer_text.strip():
            state["notes_by_step"][sid] = answer_text.strip()
            if not recorded_fields and not step.get("always_include") and step["area_key"] != "executive_summary":
                dom_obj = data.setdefault("domains", {}).setdefault(step["area_key"], {})
                if isinstance(dom_obj, dict):
                    dom_obj["sme_interview_notes"] = answer_text.strip()
                    recorded_fields.append(f"domains.{step['area_key']}.sme_interview_notes")
        # Clear any prior unknown flag for this step if the SME now answered it
        if sid in state["unknown_steps"]:
            state["unknown_steps"].pop(sid, None)

        if capability_updates or lens_updates or findings_to_add:
            from .update import (
                _upsert_finops_capabilities,
                _upsert_finops_lens_assessments,
                _upsert_finops_list_records,
            )
            if capability_updates:
                try:
                    recorded_fields.extend(_upsert_finops_capabilities(data, capability_updates))
                except FinOpsCapabilityError as e:
                    return {
                        "status": "ERROR",
                        "message": f"ERROR: The answer was not saved. {e}",
                        "recorded_step": sid,
                        "recorded_fields": [],
                    }
            if lens_updates:
                recorded_fields.extend(_upsert_finops_lens_assessments(data, lens_updates))
            if findings_to_add:
                recorded_fields.extend(_upsert_finops_list_records(data, "observations_and_findings", findings_to_add, "FIND"))

        _recalculate_maturities_and_score(data, ratings_before, recorded_fields)
        mark_calculated_ratings(data, "domains", ratings_before, recorded_fields)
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
                "message": "Cannot finalize FinOps assessment without an organization name. Ask the SME for document_metadata.organization_name first.",
                **next_finops_assessment_question(data=data),
            }
        if not has_any_captured_assessment_data(data) and not (state["notes_by_step"] or findings_to_add):
            return {
                **next_finops_assessment_question(data=data),
                "status": "INSUFFICIENT_DATA",
                "message": (
                    "No rating or files were produced, because every area so far is open, not known or N/A. "
                    "Tell the user that, then ask only the next_question."
                ),
            }
        state["status"] = "completed"
        state["completed_at"] = now_iso

        # Build honest findings for any areas marked 'Not Known' so the final deliverables flag verification gaps
        extra_findings: List[Dict[str, Any]] = list(findings_to_add or [])
        if state["unknown_steps"]:
            unk_labels = [v.get("area_label", k) for k, v in state["unknown_steps"].items()]
            extra_findings.append({
                "id": "FIND-UNKNOWN-GAPS",
                "title": "Evidence Gaps Marked 'Not Known' During Guided Self-Assessment",
                "description": (
                    "The following areas were honestly flagged as Not Known during the guided SME interview "
                    "and require follow-up telemetry/billing verification (no values were fabricated): "
                    + "; ".join(unk_labels)
                ),
                "severity": "Medium",
                "confidence": "Low",
            })

        combined_notes = "\n".join(
            f"{k}: {v}" for k, v in (state.get("notes_by_step") or {}).items() if v
        )
        _save_interview_json_safe(data)

        update_res = update_finops_assessment(
            update_request="Finalize guided FinOps self-assessment, apply objective ratings, and generate all deliverables",
            findings_to_add=extra_findings or None,
            apply_suggested_ratings=True,
            interview_notes=combined_notes or answer_text or None,
            exclude_areas=state.get("not_applicable_areas") or None,
            regenerate_report=True,
            regenerate_deck=True,
            regenerate_spreadsheet=True,
        )
        rating_summary = suggest_finops_maturity_rating(
            json_content=load_master_finops_json(),
            interview_notes=combined_notes or None,
        )
        return {
            "status": "FINALIZED" if update_res.get("status") == "SUCCESS" else update_res.get("status"),
            "update_result": update_res,
            "suggested_rating": rating_summary,
            "unknown_areas": [v.get("area_label", k) for k, v in state["unknown_steps"].items()],
            "not_applicable_areas": list(state.get("not_applicable_areas") or []),
            "report_path": update_res.get("report_path"),
            "deck_path": update_res.get("deck_path"),
            "spreadsheet_path": update_res.get("spreadsheet_path"),
        }

    nxt = next_finops_assessment_question(data=data)
    return {
        **nxt,
        "action": "RECORDED",
        **notes,
        "recorded_step": step_id or (step["step_id"] if step else ""),
        "response_status": status_norm,
        "recorded_fields": recorded_fields,
    }
