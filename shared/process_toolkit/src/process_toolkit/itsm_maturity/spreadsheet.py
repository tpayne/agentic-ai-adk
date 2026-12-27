"""Vendor-Neutral IT Service Management (ITSM) Maturity Questionnaire Spreadsheet Engine.

Exports and imports a multi-tab Excel workbook (.xlsx) aligned with the 4 Domains,
24 Practices, 5 Orthogonal Dimensions, and 8 Scorecard Areas defined in `taxonomy.py`.

Framework & Trademark Notice:
    Independent, MIT-licensed open-source utility structured around vendor-neutral
    IT Service Management (ITSM) best practices. ITIL(R) is a registered trademark of
    PeopleCert / AXELOS Limited; ISO(R) is a registered trademark of ISO. Not affiliated
    with, endorsed by, sponsored by, or certified by PeopleCert, AXELOS Limited, or ISO.
"""

from __future__ import annotations

import logging
import math
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from process_toolkit import paths
from process_toolkit.itsm_maturity.taxonomy import (
    ASSESSMENT_EFFORT_TIERS,
    DEFAULT_ASSESSMENT_ASSUMPTIONS_AND_LIMITATIONS,
    DEFAULT_SCORING_METHODOLOGY,
    EVIDENCE_QUALITY_LEVELS,
    FRAGILE_HEROICS_RULES,
    ITSM_DIMENSIONS,
    ITSM_DIMENSION_DEFINITIONS,
    ITSM_DOMAINS,
    ITSM_MATURITY_FRAMEWORK_VERSION,
    ITSM_MATURITY_STANDARD_REF,
    ITSM_PRACTICES,
    ITSM_SCORECARD_AREAS,
    ITSM_TARGET_GROUPS,
    MATURITY_OBSERVABLE_EVIDENCE,
    MATURITY_SCORE_MAP,
    NA_HANDLING_GUIDANCE,
    OPERATIONAL_KPI_BENCHMARKS,
    PRACTICE_WEIGHTING_GUIDANCE,
    SCORECARD_AREA_BY_ID,
    SCORING_INPUT_ROLES,
    TRADEMARK_NOTICE_FOOTER,
    TRADEMARK_NOTICE_FULL,
    TRADEMARK_NOTICE_SHORT,
    build_rubric_practices_table,
    domain_effective_weight,
    score_to_maturity_level,
)
from process_toolkit.itsm_maturity.validation import (
    compute_assessment_confidence,
    correlate_capability_vs_performance,
    detect_fragile_heroics,
    evaluate_operational_kpis,
    has_captured_dimension_assessments,
    has_captured_stakeholder_interviews,
    has_captured_value,
    normalize_captured_domains,
    resolve_assumptions_and_limitations,
    resolve_benchmark_metadata,
    validate_itsm_maturity_critical_data,
)
from process_toolkit.itsm_maturity.weights import (
    DEFAULT_PRACTICE_WEIGHTS,
    DEFAULT_SCORECARD_AREA_WEIGHTS,
    DOMAIN_DISPLAY_NAMES,
    DOMAIN_TO_PRACTICES,
    WEIGHTING_PRESETS,
    apply_weight_updates,
    canonical_practice_lookup,
    compute_weighted_average,
    resolve_weights,
)
from process_toolkit.assessment.guards import merged_value, other_organization_in_workbook, set_other_assessment_aside, with_both_percent_signs
from process_toolkit.schema.itsm_maturity_json import (
    load_itsm_maturity_template,
    load_master_itsm_maturity_json,
    persist_final_itsm_maturity_json,
    validate_itsm_maturity_json,
)

logger = logging.getLogger("ProcessArchitect.ItsmMaturitySpreadsheet")

ITSM_MATURITY_XLSX_FILENAME = "itsm_maturity_questionnaire.xlsx"


# ==============================================================================
# EXCEL FORMULA GENERATORS (UNIVERSAL NON-ARRAY SYNTAX)
# ==============================================================================


def _normalized_formula(row: int, value_col: str = "G", *, is_percent: bool = False) -> str:
    """Extracts a clean numeric value from `value_col` for numeric/metric rows.

    When `is_percent=True`, native Excel percentage decimals in (0, 1] (e.g. `0.68`
    for `68%`) are normalized to the 0-100 scale expected by percentage thresholds.
    """
    v = f"{value_col}{row}"
    str_parse = (
        f'IFERROR(VALUE(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(LEFT(TRIM({v}),SEARCH(" ",TRIM({v})&" ")-1),"%",""),"$",""),",","")), '
        f'IFERROR(VALUE(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(TRIM({v}),"%",""),"$",""),",","")), {v}))'
    )
    if is_percent:
        return f'=IF({v}="","", IF(AND(ISNUMBER({v}),{v}>0,{v}<=1),{v}*100, {str_parse}))'
    return f'=IF({v}="","", {str_parse})'


def _higher_formula(dev_t: float, def_t: float, mgt_t: float, opt_t: float, norm_col: str = "I") -> str:
    """5-level maturity formula where higher numeric values = higher maturity."""
    c = f"{norm_col}{{row}}"
    return (
        f'=IF(OR({c}="",NOT(ISNUMBER({c}))),"", '
        f'IF({c}>={opt_t},"Optimizing",'
        f'IF({c}>={mgt_t},"Managed",'
        f'IF({c}>={def_t},"Defined",'
        f'IF({c}>={dev_t},"Developing","Initial")))))'
    )


def _lower_formula(opt_t: float, mgt_t: float, def_t: float, dev_t: float, norm_col: str = "I") -> str:
    """5-level maturity formula where lower numeric values = higher maturity (e.g. MTTR, CFR)."""
    c = f"{norm_col}{{row}}"
    return (
        f'=IF(OR({c}="",NOT(ISNUMBER({c}))),"", '
        f'IF({c}<={opt_t},"Optimizing",'
        f'IF({c}<={mgt_t},"Managed",'
        f'IF({c}<={def_t},"Defined",'
        f'IF({c}<={dev_t},"Developing","Initial")))))'
    )


def _choice_formula(
    opt_choice: str,
    mgt_choice: str,
    def_choice: str,
    dev_choice: str,
    *,
    init_choice: Optional[str] = None,
    na_choice: Optional[str] = None,
    norm_col: str = "I",
) -> str:
    """5-level maturity formula for canonical dropdown choices (with optional N/A branch).

    When `init_choice` is supplied, unmatched free-text returns `""` (not assessed)
    instead of silently grading as `"Initial"`, maintaining parity with Python evaluation.
    """
    c = f"{norm_col}{{row}}"
    if init_choice:
        inner = (
            f'IF({c}="{opt_choice}","Optimizing",'
            f'IF({c}="{mgt_choice}","Managed",'
            f'IF({c}="{def_choice}","Defined",'
            f'IF({c}="{dev_choice}","Developing",'
            f'IF({c}="{init_choice}","Initial","")))))'
        )
    else:
        inner = (
            f'IF({c}="{opt_choice}","Optimizing",'
            f'IF({c}="{mgt_choice}","Managed",'
            f'IF({c}="{def_choice}","Defined",'
            f'IF({c}="{dev_choice}","Developing","Initial"))))'
        )
    if na_choice:
        inner = f'IF({c}="{na_choice}","N/A",{inner})'
    return f'=IF({c}="","",{inner})'


def _kpi_higher_formula(warn_t: float, target_t: float, lead_t: float, norm_col: str = "I") -> str:
    """Operational Performance KPI tier formula (strictly separated from Capability Maturity)."""
    c = f"{norm_col}{{row}}"
    return (
        f'=IF(OR({c}="",NOT(ISNUMBER({c}))),"", '
        f'IF({c}>={lead_t},"Leading",'
        f'IF({c}>={target_t},"On Target",'
        f'IF({c}>={warn_t},"Below Target","Critical Gap"))))'
    )


def _kpi_lower_formula(lead_t: float, target_t: float, warn_t: float, norm_col: str = "I") -> str:
    """Operational Performance KPI tier formula where lower values = stronger performance (e.g. MTTR, CFR)."""
    c = f"{norm_col}{{row}}"
    return (
        f'=IF(OR({c}="",NOT(ISNUMBER({c}))),"", '
        f'IF({c}<={lead_t},"Leading",'
        f'IF({c}<={target_t},"On Target",'
        f'IF({c}<={warn_t},"Below Target","Critical Gap"))))'
    )


def _apply_maturity_conditional_formatting(ws: Any, cell_range: str) -> None:
    rules = [
        ("Optimizing", "DCFCE7", "166534"),
        ("Managed", "DBEAFE", "1E40AF"),
        ("Defined", "FEF3C7", "92400E"),
        ("Developing", "FFEDD5", "9A3412"),
        ("Initial", "FEE2E2", "991B1B"),
        ("Leading", "DCFCE7", "166534"),
        ("On Target", "DBEAFE", "1E40AF"),
        ("Below Target", "FFEDD5", "9A3412"),
        ("Critical Gap", "FEE2E2", "991B1B"),
        ("N/A", "F1F5F9", "64748B"),
    ]
    for label, bg, fg in rules:
        ws.conditional_formatting.add(
            cell_range,
            CellIsRule(
                operator="equal",
                formula=[f'"{label}"'],
                fill=PatternFill(start_color=bg, end_color=bg, fill_type="solid"),
                font=Font(name="Arial", size=9, bold=True, color=fg),
            ),
        )


# ==============================================================================
# QUESTIONNAIRE DEFINITIONS (OVERVIEW + 4 CANONICAL SERVICE MANAGEMENT DOMAINS)
# All inline dropdowns strictly <255 chars and comma-free.
# ==============================================================================

QUESTIONNAIRE_TABS: List[Dict[str, Any]] = [
    {
        "tab_id": "overview",
        "title": "Overview & Scope",
        "has_practice_column": False,
        "tab_color": "0F172A",
        "banner": "SERVICE MANAGEMENT MATURITY ASSESSMENT OVERVIEW & BASELINE SCOPE",
        "phase": "Intake",
        "domain": "Overview & Scope",
        "items": [
            {
                "id": "OV-01",
                "topic": "Organization Legal Name",
                "question": "What is the official name of the organization or business unit being assessed?",
                "description": "Identifies the legal entity or enterprise division covered by this IT Service Management maturity assessment.",
                "metric_type": "Text [Organization Name]",
                "guidance": "Required critical metadata for all generated reports and executive scorecards.",
                "target_field": "document_metadata.organization_name",
                "maturity_formula": '="N/A"',
                "scope": "Enterprise",
                "evidence_example": "Assessment Charter / Statement of Work",
            },
            {
                "id": "OV-02",
                "topic": "Assessment Lead / Assessor",
                "question": "Who is leading this service management discovery and maturity assessment?",
                "description": "Records the primary consultant, ITSM practice owner, or internal CoE lead accountable for evidence validation.",
                "metric_type": "Text [Name / Role]",
                "guidance": "Name and role/credentials of the lead assessor.",
                "target_field": "document_metadata.assessor",
                "maturity_formula": '="N/A"',
                "scope": "Enterprise",
                "evidence_example": "Engagement Kickoff Deck",
            },
            {
                "id": "OV-03",
                "topic": "Assessment Boundary & Scope",
                "question": "Which business units, geographies, IT platforms, and service providers are in scope?",
                "description": "Defines clear boundaries so maturity scores and operational savings models apply to the exact target environment.",
                "metric_type": "Text [Scope Summary]",
                "guidance": "Specify global vs. regional IT, internal teams vs. MSPs, and production environments.",
                "target_field": "document_metadata.scope",
                "maturity_formula": '="N/A"',
                "scope": "Enterprise",
                "evidence_example": "IT Operating Model Scope Diagram",
            },
            {
                "id": "OV-04",
                "topic": "Primary ITSM Platform(s)",
                "question": "Which primary ITSM tooling platforms are currently deployed (e.g., Enterprise ITSM Platform / Jira Service Management / BMC / Freshservice / Ivanti / ServiceNow)?",
                "description": "Captures the core ticketing, workflow, and CMDB platform landscape (recommendations remain vendor-neutral unless a specific platform is explicitly declared).",
                "metric_type": "Text [Platform Name(s)]",
                "guidance": "List primary ITSM platform plus any secondary engineering trackers (e.g., Enterprise ITSM Platform + Agile Issue Tracker).",
                "target_field": "executive_summary.primary_itsm_platform",
                "maturity_formula": '="N/A"',
                "scope": "Platform & Tooling",
                "evidence_example": "Enterprise Tooling Inventory / ITSM License Summary",
            },
            {
                "id": "OV-05",
                "topic": "Annual Ticket Volume (Incidents & Requests)",
                "question": "What is the total annual volume of incidents and service requests handled across the in-scope IT organization?",
                "description": "Establishes operational workload scale used to quantify self-service deflection and shift-left automation ROI.",
                "metric_type": "Count [e.g. 180,000 tickets/yr]",
                "guidance": "Trailing 12-month combined Incident + Service Request volume.",
                "target_field": "executive_summary.annual_ticket_volume",
                "maturity_formula": '="N/A"',
                "scope": "Service Operations",
                "evidence_example": "ITSM Platform 12-Month Ticket Volume Export",
            },
            {
                "id": "OV-06",
                "topic": "Annual IT Service Operations Spend Estimate",
                "question": "What is the approximate annual operating budget for in-scope IT service delivery (Service Desk + L2/L3 support + ITSM tooling/MSP)?",
                "description": "Provides the financial baseline for calculating the efficiency estimate.",
                "metric_type": "Currency [e.g. $8,500,000]",
                "guidance": "Include labor, managed service contracts, and ITSM platform licensing.",
                "target_field": "executive_summary.annual_it_ops_spend_estimate",
                "maturity_formula": '="N/A"',
                "scope": "Financial Baseline",
                "evidence_example": "Annual IT Operations Budget / General Ledger Summary",
            },
            {
                "id": "OV-07",
                "topic": "Average Fully-Loaded Cost per Ticket",
                "question": "What is the estimated average fully-loaded cost to resolve a single L1/L2 ticket?",
                "description": "Benchmarks unit support cost against industry ranges ($15-$35 L1, $45-$85 escalated L2/L3) to size automation gains.",
                "metric_type": "Currency [e.g. $28]",
                "guidance": "Total Service Desk cost divided by annual resolved ticket volume (industry avg ~$22-$32).",
                "target_field": "executive_summary.avg_cost_per_ticket",
                "maturity_formula": '="N/A"',
                "scope": "Financial Baseline",
                "evidence_example": "Service Desk Unit Costing Model / Benchmarking Report",
            },
            {
                "id": "OV-08",
                "topic": "Target Efficiency & Cost-Avoidance Opportunity (%)",
                "question": "What is the estimated 12-month operational efficiency or cost-avoidance opportunity range (%)?",
                "description": "Captures the target labor/downtime efficiency range modeled across ticket deflection, automation, and CFR reduction.",
                "metric_type": "Percentage Range [e.g. 18% - 25%]",
                "guidance": "Typical enterprise ITSM modernization yields 15%-28% operational capacity recapture over 12 months.",
                "target_field": "executive_summary.estimated_efficiency_gain_percentage",
                "maturity_formula": '="N/A"',
                "scope": "Financial Baseline",
                "evidence_example": "ITSM Business Case / Modernization ROI Model",
            },
            {
                "id": "OV-09",
                "topic": "Dedicated Service Desk & ITSM FTE Count",
                "question": "How many FTEs (internal + MSP) staff the Service Desk and core ITSM practice governance roles?",
                "description": "Calibrates ticket-per-agent workload ratios and organizational change capacity.",
                "metric_type": "Count [e.g. 42 FTEs]",
                "guidance": "Include L1 analysts, Major Incident Managers, Change Managers, and ITSM platform admins.",
                "target_field": "executive_summary.service_desk_fte_count",
                "maturity_formula": '="N/A"',
                "scope": "Operating Model",
                "evidence_example": "IT Organization Chart / MSP Staffing Roster",
            },
        ],
    },
    {
        "tab_id": "strategy_governance",
        "title": "Strategy & Governance",
        "has_practice_column": True,
        "tab_color": "1E3A8A",
        "banner": "DOMAIN 1: SERVICE STRATEGY, CATALOG, FINANCIALS & GOVERNANCE (GRC)",
        "phase": "Strategize",
        "domain": "Service Strategy, Governance & Value",
        "items": [
            {
                "id": "SG-14",
                "practice": "Service Strategy & Portfolio Governance",
                "topic": "Service Portfolio Lifecycle & Executive Alignment",
                "question": "How formally are IT services governed across their full lifecycle (pipeline, active catalog, retirement) in alignment with business strategy?",
                "description": "Evaluates whether IT services are managed as value-bearing products with executive steering rather than ad-hoc technical projects.",
                "metric_type": "Choice: [Outcome-Driven Portfolio Steering / Managed Lifecycle Reviews / Defined Portfolio Register / Informal Project List / No Service Portfolio]",
                "guidance": "Initial: None | Defined: Portfolio register maintained | Optimizing: Outcome-driven executive portfolio steering.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_portfolio_governance",
                "choices": [
                    "Outcome-Driven Portfolio Steering",
                    "Managed Lifecycle Reviews",
                    "Defined Portfolio Register",
                    "Informal Project List",
                    "No Service Portfolio",
                ],
                "maturity_formula": _choice_formula(
                    "Outcome-Driven Portfolio Steering",
                    "Managed Lifecycle Reviews",
                    "Defined Portfolio Register",
                    "Informal Project List",
                ),
                "scope": "Strategy & Governance",
                "evidence_example": "IT Service Portfolio Register & Quarterly CIO Steering Pack",
            },
            {
                "id": "SG-07",
                "practice": "Service Catalog & Demand Management",
                "topic": "Business Service Catalog Completeness (%)",
                "question": "What percentage of active production IT services are published in an authoritative, business-facing service catalog with clear SLAs and request forms?",
                "description": "Measures visibility and self-service accessibility of enterprise IT offerings for end users and business stakeholders.",
                "metric_type": "Percentage (%) [e.g. 78%]",
                "guidance": "Initial: <30% | Developing: 30%-59% | Defined: 60%-79% | Managed: 80%-94% | Optimizing: >=95%.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_catalog_completeness",
                "maturity_formula": _higher_formula(30, 60, 80, 95, norm_col="I"),
                "scope": "Service Catalog",
                "evidence_example": "ITSM Service Portal Catalog Audit vs. Production Application List",
            },
            {
                "id": "SG-08",
                "practice": "Service Catalog & Demand Management",
                "topic": "Named Business & Technical Service Owner Accountability",
                "question": "Do all critical business services have named, accountable Service Owners responsible for end-to-end quality, cost, and roadmap?",
                "description": "Checks whether clear single-threaded ownership exists for every critical service rather than diffused shared responsibility.",
                "metric_type": "Choice: [100% Named Owners with KPI Accountability / Named Owners for All Tier-1 & Tier-2 / Named Owners for Tier-1 Only / Informal Technical Leads / No Defined Owners]",
                "guidance": "Initial: No defined owners | Defined: Tier-1 services covered | Optimizing: 100% owners with KPI accountability.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_owner_accountability",
                "choices": [
                    "100% Named Owners with KPI Accountability",
                    "Named Owners for All Tier-1 & Tier-2",
                    "Named Owners for Tier-1 Only",
                    "Informal Technical Leads",
                    "No Defined Owners",
                ],
                "maturity_formula": _choice_formula(
                    "100% Named Owners with KPI Accountability",
                    "Named Owners for All Tier-1 & Tier-2",
                    "Named Owners for Tier-1 Only",
                    "Informal Technical Leads",
                ),
                "scope": "Strategy & Governance",
                "evidence_example": "Service Ownership RACI & CMDB Business Service Table",
            },
            {
                "id": "SG-10",
                "practice": "Service Financial & Value Management",
                "topic": "Service Unit Costing & Showback / Chargeback",
                "question": "How transparently are total service delivery costs (infrastructure, labor, licensing, MSP) modeled and shown back to consuming business units?",
                "description": "Assesses whether IT finance can articulate true unit cost per service/user to inform investment trade-offs.",
                "metric_type": "Choice: [Automated Unit Service Costing & Chargeback / Regular Service TCO Showback / Annual Service Budgeting / Central IT Cost Pool Only / No Service Cost Visibility]",
                "guidance": "Initial: None | Defined: Annual service budgets | Optimizing: Automated unit costing & BU chargeback.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_financial_transparency",
                "choices": [
                    "Automated Unit Service Costing & Chargeback",
                    "Regular Service TCO Showback",
                    "Annual Service Budgeting",
                    "Central IT Cost Pool Only",
                    "No Service Cost Visibility",
                ],
                "maturity_formula": _choice_formula(
                    "Automated Unit Service Costing & Chargeback",
                    "Regular Service TCO Showback",
                    "Annual Service Budgeting",
                    "Central IT Cost Pool Only",
                ),
                "scope": "Service Financials",
                "evidence_example": "ITFM / TBM Service Cost Model & BU Showback Statements",
            },
            {
                "id": "SG-01",
                "practice": "Governance, Risk & Compliance (GRC)",
                "topic": "Audit Control Enforcement & Evidence Automation",
                "question": "How are IT general controls (change approvals, segregation of duties, access reviews, incident trails) enforced and evidenced for audits (SOX / ISO 20000 / SOC 2)?",
                "description": "Evaluates whether compliance is built into automated ITSM workflows rather than assembled via stressful manual screenshot collection.",
                "metric_type": "Choice: [Continuous Automated GRC Controls & Evidence / Enforced Workflow Gates with Dashboards / Standard Policies with Periodic Audits / Manual Pre-Audit Evidence Scramble / Ad-Hoc Controls]",
                "guidance": "Initial: Ad-hoc | Defined: Standard policies with periodic audits | Optimizing: Continuous automated GRC controls.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.grc_audit_control_automation",
                "choices": [
                    "Continuous Automated GRC Controls & Evidence",
                    "Enforced Workflow Gates with Dashboards",
                    "Standard Policies with Periodic Audits",
                    "Manual Pre-Audit Evidence Scramble",
                    "Ad-Hoc Controls",
                ],
                "maturity_formula": _choice_formula(
                    "Continuous Automated GRC Controls & Evidence",
                    "Enforced Workflow Gates with Dashboards",
                    "Standard Policies with Periodic Audits",
                    "Manual Pre-Audit Evidence Scramble",
                ),
                "scope": "GRC & Audit",
                "evidence_example": "ITSM Automated Control Dashboard / External Audit Report",
            },
            {
                "id": "SG-03",
                "practice": "Product Operating Model, Workforce & Continual Improvement",
                "topic": "Continual Improvement Register & Governance",
                "question": "Is there a formal, prioritized Continual Improvement Register (CIR) linking operational pain points to funded improvement sprints?",
                "description": "Measures whether improvement ideas actually receive backlog capacity and ROI tracking instead of stalling in slide decks.",
                "metric_type": "Choice: [Funded Improvement Backlog Linked to Business OKRs / Active Quarterly Improvement Register with Owners / Documented Improvement Log / Occasional Post-Outage Fixes / No Formal Improvement Process]",
                "guidance": "Initial: None | Defined: Documented log | Optimizing: Funded improvement backlog linked to business OKRs.",
                "target_field": "service_management_domains.problem_and_improvement.continual_improvement_register",
                "choices": [
                    "Funded Improvement Backlog Linked to Business OKRs",
                    "Active Quarterly Improvement Register with Owners",
                    "Documented Improvement Log",
                    "Occasional Post-Outage Fixes",
                    "No Formal Improvement Process",
                ],
                "maturity_formula": _choice_formula(
                    "Funded Improvement Backlog Linked to Business OKRs",
                    "Active Quarterly Improvement Register with Owners",
                    "Documented Improvement Log",
                    "Occasional Post-Outage Fixes",
                ),
                "scope": "Continual Improvement",
                "evidence_example": "Continual Improvement Register & Sprint Closure Metrics",
            },
            {
                "id": "SG-04",
                "practice": "Product Operating Model, Workforce & Continual Improvement",
                "topic": "Organizational Change Management (OCM) & Practitioner Enablement",
                "question": "How structured are ITSM role training, champion networks, and organizational change management when introducing new workflows or tooling?",
                "description": "Assesses human adoption readiness—preventing expensive ITSM platform rollouts from failing due to poor training or low adoption.",
                "metric_type": "Choice: [Embedded Champion Network & Continuous Enablement / Structured Role Training & Adoption Tracking / Standard Onboarding Docs Only / Informal Peer Shadowing / No Formal Enablement]",
                "guidance": "Initial: None | Defined: Standard onboarding docs | Optimizing: Embedded champions & continuous enablement.",
                "target_field": "service_management_domains.problem_and_improvement.ocm_adoption_enablement",
                "choices": [
                    "Embedded Champion Network & Continuous Enablement",
                    "Structured Role Training & Adoption Tracking",
                    "Standard Onboarding Docs Only",
                    "Informal Peer Shadowing",
                    "No Formal Enablement",
                ],
                "maturity_formula": _choice_formula(
                    "Embedded Champion Network & Continuous Enablement",
                    "Structured Role Training & Adoption Tracking",
                    "Standard Onboarding Docs Only",
                    "Informal Peer Shadowing",
                ),
                "scope": "Operating Model & OCM",
                "evidence_example": "ITSM Training Curriculum, Adoption Survey & Champion Charter",
            },
            {
                "id": "SG-12",
                "practice": "Service Ownership & Accountability",
                "topic": "End-to-End Service Ownership (KPI, Budget, Roadmap & Business Engagement)",
                "question": "Do named Service Owners hold formal authority over service KPIs, operating budget, service roadmap prioritization, and regular business stakeholder engagement?",
                "description": "Distinguishes true empowered Service Ownership from nominal technical custodianship — one of the strongest predictors of ITSM maturity.",
                "metric_type": "Choice: [Empowered Owners Controlling KPIs + Budget + Roadmap / Named Owners with KPI & Roadmap Authority / Named Owners with KPI Tracking Only / Technical Leads Without Formal Authority / No Service Ownership Model]",
                "guidance": "Initial: None | Defined: KPI tracking only | Optimizing: Empowered owners controlling KPIs, budget, roadmap & business engagement.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_ownership_model",
                "choices": [
                    "Empowered Owners Controlling KPIs + Budget + Roadmap",
                    "Named Owners with KPI & Roadmap Authority",
                    "Named Owners with KPI Tracking Only",
                    "Technical Leads Without Formal Authority",
                    "No Service Ownership Model",
                ],
                "scope": "Service Ownership",
                "evidence_example": "Service Owner Charter, Service P&L/Budget Sign-off & Quarterly Business Reviews",
            },
            {
                "id": "SG-05",
                "practice": "Product Operating Model, Workforce & Continual Improvement",
                "topic": "Product & Platform Operating Model Alignment with ITSM",
                "question": "How cleanly are Product teams, Platform engineering teams, and Shared Services integrated with enterprise ITSM workflows and accountability?",
                "description": "Evaluates whether modern product-aligned engineering teams operate cohesively with ITSM rather than bypassing service governance.",
                "metric_type": "Choice: [Unified Product + Platform + ITSM Value Streams / Federated Product Teams with Shared Guardrails / Partial Integration on Tier-1 Products / Siloed Product Teams Bypassing ITSM / Project-Only Silos]",
                "guidance": "Initial: Project silos | Defined: Partial integration | Optimizing: Unified Product + Platform + ITSM value streams.",
                "target_field": "service_management_domains.problem_and_improvement.product_operating_model_alignment",
                "choices": [
                    "Unified Product + Platform + ITSM Value Streams",
                    "Federated Product Teams with Shared Guardrails",
                    "Partial Integration on Tier-1 Products",
                    "Siloed Product Teams Bypassing ITSM",
                    "Project-Only Silos",
                ],
                "scope": "Operating Model",
                "evidence_example": "IT Operating Model Blueprint & Product-to-ITSM RACI",
            },
            {
                "id": "SG-06",
                "practice": "Product Operating Model, Workforce & Continual Improvement",
                "topic": "Workforce Role Clarity, Skills Development & Succession Planning",
                "question": "How systematically are ITSM role clarity, practitioner skill development, training effectiveness, and succession planning governed across support and ops teams?",
                "description": "Identifies key-person risk, skill gaps in modern SRE/automation/AI workflows, and capability sustainability.",
                "metric_type": "Choice: [Skills Matrix + Continuous Upskilling + Active Succession / Structured Role Paths & Annual Training Metrics / Documented Role Descriptions & Ad-Hoc Training / Key-Person Dependencies & Informal Learning / No Workforce Planning]",
                "guidance": "Initial: None | Defined: Documented roles | Optimizing: Skills matrix + continuous upskilling + active succession.",
                "target_field": "service_management_domains.problem_and_improvement.workforce_skills_and_succession",
                "choices": [
                    "Skills Matrix + Continuous Upskilling + Active Succession",
                    "Structured Role Paths & Annual Training Metrics",
                    "Documented Role Descriptions & Ad-Hoc Training",
                    "Key-Person Dependencies & Informal Learning",
                    "No Workforce Planning",
                ],
                "scope": "Workforce & Skills",
                "evidence_example": "ITSM Competency Matrix, Training Completion & Succession Roster",
            },
            {
                "id": "SG-15",
                "practice": "Service Strategy & Portfolio Governance",
                "topic": "Portfolio Outcome Reviews & Investment Steering",
                "question": "How regularly is the IT service portfolio reviewed with business leadership to retire legacy services, rebalance investments, and track business outcomes?",
                "description": "Measures Metrics & Governance depth for Service Strategy beyond simply maintaining a static register.",
                "metric_type": "Choice: [Continuous Outcome-Based Portfolio Steering / Quarterly Business-IT Portfolio Reviews / Annual IT Budget Portfolio Review / Ad-Hoc Project-Driven Additions / No Portfolio Review Cadence]",
                "guidance": "Initial: None | Defined: Annual review | Optimizing: Continuous outcome-based portfolio steering.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_portfolio_outcome_tracking",
                "choices": [
                    "Continuous Outcome-Based Portfolio Steering",
                    "Quarterly Business-IT Portfolio Reviews",
                    "Annual IT Budget Portfolio Review",
                    "Ad-Hoc Project-Driven Additions",
                    "No Portfolio Review Cadence",
                ],
                "scope": "Strategy & Portfolio",
                "evidence_example": "Quarterly Service Portfolio Steering Minutes & Retirement Log",
            },
            {
                "id": "SG-13",
                "practice": "Service Ownership & Accountability",
                "topic": "Service Owner Cadence, Business Engagement & KPI Ownership",
                "question": "How consistently do named Service Owners lead recurring business-stakeholder reviews covering service health, roadmap trade-offs, and improvement actions?",
                "description": "Evaluates People & Metrics adoption of Service Ownership in day-to-day operations rather than nominal org-chart assignment.",
                "metric_type": "Choice: [Monthly Business-Co-Chaired Outcome & Roadmap Reviews / Quarterly Structured Service Owner Reviews / Semi-Annual Operational Check-Ins / Reactive Escalation Meetings Only / No Service Owner Engagement Cadence]",
                "guidance": "Initial: None | Defined: Semi-annual check-ins | Optimizing: Monthly business-co-chaired outcome reviews.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_owner_business_reviews",
                "choices": [
                    "Monthly Business-Co-Chaired Outcome & Roadmap Reviews",
                    "Quarterly Structured Service Owner Reviews",
                    "Semi-Annual Operational Check-Ins",
                    "Reactive Escalation Meetings Only",
                    "No Service Owner Engagement Cadence",
                ],
                "scope": "Service Ownership",
                "evidence_example": "Service Owner QBR Packs & Stakeholder Action Trackers",
            },
            {
                "id": "SG-09",
                "practice": "Service Catalog & Demand Management",
                "topic": "Catalog Currency, Lifecycle Governance & Demand Forecasting",
                "question": "How is the Service Catalog kept accurate, retired when offerings obsolete, and linked to forward demand forecasting?",
                "description": "Assesses Process & Automation rigor behind Service Catalog governance beyond simple coverage percentage.",
                "metric_type": "Choice: [Automated Lifecycle + Predictive Demand Forecasting / Quarterly Catalog Governance & Usage Analytics / Annual Manual Catalog Refresh / Static Outdated Catalog Items / No Catalog Governance]",
                "guidance": "Initial: None | Defined: Annual refresh | Optimizing: Automated lifecycle + predictive demand forecasting.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_catalog_governance_demand",
                "choices": [
                    "Automated Lifecycle + Predictive Demand Forecasting",
                    "Quarterly Catalog Governance & Usage Analytics",
                    "Annual Manual Catalog Refresh",
                    "Static Outdated Catalog Items",
                    "No Catalog Governance",
                ],
                "scope": "Service Catalog",
                "evidence_example": "Catalog Governance Policy, Consumption Analytics & Demand Forecast",
            },
            {
                "id": "SG-11",
                "practice": "Service Financial & Value Management",
                "topic": "Unit Economics, Cost-per-Ticket & Value Realization Tracking",
                "question": "Are unit service economics (cost per ticket, cost per service user, automation ROI) tracked and used to prioritize service investments?",
                "description": "Evaluates Metrics & Governance maturity for Service Financials beyond basic high-level budgeting.",
                "metric_type": "Choice: [Live Unit Economics & Value-Realization Dashboards / Quarterly Cost-per-Ticket & Service ROI Reviews / Annual Manual Cost Allocation Exercise / Ad-Hoc Spend Estimates Only / No Unit Cost Tracking]",
                "guidance": "Initial: None | Defined: Annual allocation | Optimizing: Live unit economics & value-realization dashboards.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.service_value_realization_tracking",
                "choices": [
                    "Live Unit Economics & Value-Realization Dashboards",
                    "Quarterly Cost-per-Ticket & Service ROI Reviews",
                    "Annual Manual Cost Allocation Exercise",
                    "Ad-Hoc Spend Estimates Only",
                    "No Unit Cost Tracking",
                ],
                "scope": "Service Financials",
                "evidence_example": "Service Unit Economics Scorecard & Automation ROI Ledger",
            },
            {
                "id": "SG-02",
                "practice": "Governance, Risk & Compliance (GRC)",
                "topic": "Segregation of Duties, Policy Compliance & Exception Tracking",
                "question": "How rigorously are Segregation of Duties (SoD), ITSM policy compliance exceptions, and control remediation tracked across workflows?",
                "description": "Complements audit evidence automation by measuring Governance & Process enforcement of compliance exceptions.",
                "metric_type": "Choice: [Automated SoD Enforcement + Zero-Drift Policy Remediation / Formal Exception Register with Monthly Risk Reviews / Periodic Manual SoD & Policy Spot-Checks / Informal Waivers Without Expiry Tracking / No SoD or Policy Exception Controls]",
                "guidance": "Initial: None | Defined: Periodic spot-checks | Optimizing: Automated SoD enforcement + zero-drift remediation.",
                "target_field": "service_management_domains.service_strategy_and_portfolio.grc_policy_compliance_rate",
                "choices": [
                    "Automated SoD Enforcement + Zero-Drift Policy Remediation",
                    "Formal Exception Register with Monthly Risk Reviews",
                    "Periodic Manual SoD & Policy Spot-Checks",
                    "Informal Waivers Without Expiry Tracking",
                    "No SoD or Policy Exception Controls",
                ],
                "scope": "GRC & Audit",
                "evidence_example": "SoD Matrix, GRC Exception Register & Internal Audit Findings",
            },
        ],
    },
    {
        "tab_id": "service_operations",
        "title": "Service Ops & Response",
        "has_practice_column": True,
        "tab_color": "0284C7",
        "banner": "DOMAIN 2: SERVICE OPERATIONS, SERVICE DESK, INCIDENT, PROBLEM & AIOPS",
        "phase": "Operate",
        "domain": "Service Operations & Incident Response",
        "items": [
            {
                "id": "SO-16",
                "practice": "Service Desk & Omnichannel Experience",
                "topic": "Service Desk First-Contact Resolution (FCR %)",
                "question": "What percentage of incoming L1 Service Desk incidents and inquiries are resolved on first contact without escalation?",
                "description": "Core measure of Service Desk effectiveness and shift-left maturity—higher FCR directly reduces L2/L3 engineering interruptions and user wait times.",
                "metric_type": "Percentage (%) [e.g. 68%]",
                "guidance": "Initial: <50% | Developing: 50%-64% | Defined: 65%-74% | Managed: 75%-84% | Optimizing: >=85%.",
                "target_field": "service_management_domains.service_desk_and_experience.first_contact_resolution_percentage",
                "maturity_formula": _higher_formula(50, 65, 75, 85, norm_col="I"),
                "scope": "Service Desk",
                "evidence_example": "ITSM 90-Day First-Contact Resolution (FCR) Report",
            },
            {
                "id": "SO-17",
                "practice": "Service Desk & Omnichannel Experience",
                "topic": "Omnichannel Intake & AI Virtual Agent Experience",
                "question": "How unified and modern are Service Desk intake channels (self-service portal, Slack/Teams chat, mobile, voice, AI virtual agent)?",
                "description": "Evaluates whether employees get frictionless, context-aware support across modern channels rather than phone/email queues.",
                "metric_type": "Choice: [AI Virtual Agent + Unified Omnichannel Context / Integrated Portal + Chat + Phone / Self-Service Portal + Phone/Email / Email & Phone Dominant / Ad-Hoc Unstructured Intake]",
                "guidance": "Initial: Ad-hoc | Defined: Portal + phone/email | Optimizing: AI virtual agent + unified omnichannel context.",
                "target_field": "service_management_domains.service_desk_and_experience.omnichannel_intake_maturity",
                "choices": [
                    "AI Virtual Agent + Unified Omnichannel Context",
                    "Integrated Portal + Chat + Phone",
                    "Self-Service Portal + Phone/Email",
                    "Email & Phone Dominant",
                    "Ad-Hoc Unstructured Intake",
                ],
                "maturity_formula": _choice_formula(
                    "AI Virtual Agent + Unified Omnichannel Context",
                    "Integrated Portal + Chat + Phone",
                    "Self-Service Portal + Phone/Email",
                    "Email & Phone Dominant",
                ),
                "scope": "Service Desk",
                "evidence_example": "Channel Mix Breakdown Report (Portal vs. Chat vs. Phone vs. Email)",
            },
            {
                "id": "SO-18",
                "practice": "Service Desk & Omnichannel Experience",
                "topic": "End-User Service Desk CSAT (%)",
                "question": "What is the trailing 90-day Customer Satisfaction (CSAT %) score across resolved Service Desk tickets?",
                "description": "Captures direct employee/user sentiment on support speed, communication quality, and resolution effectiveness.",
                "metric_type": "Percentage (%) [e.g. 84%]",
                "guidance": "Initial: <70% | Developing: 70%-79% | Defined: 80%-87% | Managed: 88%-93% | Optimizing: >=94%.",
                "target_field": "service_management_domains.service_desk_and_experience.customer_satisfaction_csat",
                "maturity_formula": _higher_formula(70, 80, 88, 94, norm_col="I"),
                "scope": "Service Desk",
                "evidence_example": "Post-Ticket CSAT Survey Dashboard (90-day rolling)",
            },
            {
                "id": "SO-12",
                "practice": "Request Fulfillment & Workflow Automation",
                "topic": "Self-Service Ticket Deflection Rate (%)",
                "question": "What percentage of total user support demand is resolved via self-service portal, knowledge articles, or virtual agent without human analyst touch?",
                "description": "Measures how effectively self-service reduces manual L1 ticket inflow and lets users resolve routine issues instantly.",
                "metric_type": "Percentage (%) [e.g. 26%]",
                "guidance": "Initial: <10% | Developing: 10%-19% | Defined: 20%-34% | Managed: 35%-49% | Optimizing: >=50%.",
                "target_field": "service_management_domains.service_desk_and_experience.self_service_deflection_percentage",
                "maturity_formula": _higher_formula(10, 20, 35, 50, norm_col="I"),
                "scope": "Self-Service & Automation",
                "evidence_example": "Portal Search / Virtual Agent Deflection Analytics Report",
            },
            {
                "id": "SO-13",
                "practice": "Request Fulfillment & Workflow Automation",
                "topic": "Zero-Touch Automated Request Fulfillment (%)",
                "question": "What percentage of standard service requests (access, software install, password reset, VM/cloud requests) are fulfilled automatically end-to-end?",
                "description": "Quantifies workflow orchestration maturity—eliminating swivel-chair manual provisioning delays.",
                "metric_type": "Percentage (%) [e.g. 38%]",
                "guidance": "Initial: <15% | Developing: 15%-34% | Defined: 35%-54% | Managed: 55%-74% | Optimizing: >=75%.",
                "target_field": "service_management_domains.service_desk_and_experience.request_automation_percentage",
                "maturity_formula": _higher_formula(15, 35, 55, 75, norm_col="I"),
                "scope": "Self-Service & Automation",
                "evidence_example": "ITSM Flow Designer / Orchestration Execution Metrics",
            },
            {
                "id": "SO-03",
                "practice": "Incident Management & Major Incident Response",
                "topic": "Priority-1 (P1) Major Incident Mean Time to Restore (MTTR Minutes)",
                "question": "What is the trailing 12-month average Mean Time to Restore (MTTR in minutes) for Priority-1 (critical business outage) incidents?",
                "description": "Primary operational resilience metric measuring how quickly critical production outages are mitigated and restored.",
                "metric_type": "Minutes [e.g. 95]",
                "guidance": "Initial: >240m | Developing: 121-240m | Defined: 61-120m | Managed: 31-60m | Optimizing: <=30m.",
                "target_field": "service_management_domains.incident_and_event_ops.p1_mttr_minutes",
                "maturity_formula": _lower_formula(30, 60, 120, 240, norm_col="I"),
                "scope": "Incident Operations",
                "evidence_example": "12-Month P1/Major Incident MTTR & Outage Log",
            },
            {
                "id": "SO-04",
                "practice": "Incident Management & Major Incident Response",
                "topic": "Major Incident Command & Stakeholder Comms Protocol",
                "question": "How structured is Major Incident Management (dedicated Incident Commander, automated war-room/swarm spin-up, executive status comms)?",
                "description": "Evaluates crisis coordination maturity during high-severity outages to minimize confusion and business disruption.",
                "metric_type": "Choice: [Automated Swarm + Dedicated MIM + Live Status Page / Dedicated MIM Role with Playbooks & Comms SLAs / Documented Escalation Bridge Process / Informal Ad-Hoc Escalation Calls / No Major Incident Process]",
                "guidance": "Initial: None | Defined: Documented bridge | Optimizing: Automated swarm + dedicated MIM + live status page.",
                "target_field": "service_management_domains.incident_and_event_ops.major_incident_command_maturity",
                "choices": [
                    "Automated Swarm + Dedicated MIM + Live Status Page",
                    "Dedicated MIM Role with Playbooks & Comms SLAs",
                    "Documented Escalation Bridge Process",
                    "Informal Ad-Hoc Escalation Calls",
                    "No Major Incident Process",
                ],
                "maturity_formula": _choice_formula(
                    "Automated Swarm + Dedicated MIM + Live Status Page",
                    "Dedicated MIM Role with Playbooks & Comms SLAs",
                    "Documented Escalation Bridge Process",
                    "Informal Ad-Hoc Escalation Calls",
                ),
                "scope": "Incident Operations",
                "evidence_example": "Major Incident Runbook & Recent P1 Timeline / Comms Audit",
            },
            {
                "id": "SO-05",
                "practice": "Incident Management & Major Incident Response",
                "topic": "Incident Classification, Priority Matrix & Auto-Routing",
                "question": "How accurately are incidents categorized, prioritized (Impact × Urgency), and routed to the right resolver group without bounce/reassignment?",
                "description": "Measures triage precision—high ticket hop counts waste hours and delay service restoration.",
                "metric_type": "Choice: [AI Predictive Classification & Auto-Routing (<5% Hops) / Automated CI-Based Routing (<10% Hops) / Standard Impact/Urgency Matrix & Manual Routing / Inconsistent Categorization & Frequent Bounces / Unclassified Free-Text Tickets]",
                "guidance": "Initial: Free-text | Defined: Impact/Urgency matrix | Optimizing: AI predictive classification (<5% hops).",
                "target_field": "service_management_domains.incident_and_event_ops.incident_classification_and_routing",
                "choices": [
                    "AI Predictive Classification & Auto-Routing (<5% Hops)",
                    "Automated CI-Based Routing (<10% Hops)",
                    "Standard Impact/Urgency Matrix & Manual Routing",
                    "Inconsistent Categorization & Frequent Bounces",
                    "Unclassified Free-Text Tickets",
                ],
                "maturity_formula": _choice_formula(
                    "AI Predictive Classification & Auto-Routing (<5% Hops)",
                    "Automated CI-Based Routing (<10% Hops)",
                    "Standard Impact/Urgency Matrix & Manual Routing",
                    "Inconsistent Categorization & Frequent Bounces",
                ),
                "scope": "Incident Operations",
                "evidence_example": "Reassignment / Hop-Count Report & Incident Taxonomy",
            },
            {
                "id": "SO-06",
                "practice": "Incident Management & Major Incident Response",
                "topic": "Blameless Post-Incident Review (PIR) Completion",
                "question": "Are blameless Post-Incident Reviews completed within SLA for all P1/P2 outages with tracked preventive action items?",
                "description": "Checks whether major outages generate lasting engineering and process improvements rather than repeat incidents.",
                "metric_type": "Choice: [100% Blameless PIRs with Tracked Action Closure / PIRs for All P1s with Follow-Up Reviews / PIRs Written Periodically Without Tracking / Blame-Focused Post-Mortems / No Post-Incident Reviews]",
                "guidance": "Initial: None | Defined: Periodic PIRs | Optimizing: 100% blameless PIRs with tracked action closure.",
                "target_field": "service_management_domains.incident_and_event_ops.post_incident_review_completion",
                "choices": [
                    "100% Blameless PIRs with Tracked Action Closure",
                    "PIRs for All P1s with Follow-Up Reviews",
                    "PIRs Written Periodically Without Tracking",
                    "Blame-Focused Post-Mortems",
                    "No Post-Incident Reviews",
                ],
                "maturity_formula": _choice_formula(
                    "100% Blameless PIRs with Tracked Action Closure",
                    "PIRs for All P1s with Follow-Up Reviews",
                    "PIRs Written Periodically Without Tracking",
                    "Blame-Focused Post-Mortems",
                ),
                "scope": "Incident Operations",
                "evidence_example": "PIR Repository & Preventive Action Closure Rate Report",
            },
            {
                "id": "SO-07",
                "practice": "Monitoring, Event Management & AIOps",
                "topic": "Event Correlation, Noise Suppression & Automated Remediation",
                "question": "How effectively are infrastructure/APM alerts correlated into actionable incidents with noise suppression and automated self-healing?",
                "description": "Assesses observability-to-ITSM integration to prevent alert fatigue and detect outages before end users call the Service Desk.",
                "metric_type": "Choice: [AIOps Predictive Correlation & Self-Healing Runbooks / Centralized Event Correlation (>60% Noise Cut) / Basic Alert-to-Ticket Auto-Creation / High Alert Noise via Manual Emails / Reactive User-Reported Outages Only]",
                "guidance": "Initial: User-reported only | Defined: Basic alert-to-ticket | Optimizing: AIOps correlation & self-healing.",
                "target_field": "service_management_domains.incident_and_event_ops.monitoring_event_correlation_aiops",
                "choices": [
                    "AIOps Predictive Correlation & Self-Healing Runbooks",
                    "Centralized Event Correlation (>60% Noise Cut)",
                    "Basic Alert-to-Ticket Auto-Creation",
                    "High Alert Noise via Manual Emails",
                    "Reactive User-Reported Outages Only",
                ],
                "maturity_formula": _choice_formula(
                    "AIOps Predictive Correlation & Self-Healing Runbooks",
                    "Centralized Event Correlation (>60% Noise Cut)",
                    "Basic Alert-to-Ticket Auto-Creation",
                    "High Alert Noise via Manual Emails",
                ),
                "scope": "Observability & AIOps",
                "evidence_example": "AIOps Alert Compression Dashboard / Event Management Architecture",
            },
            {
                "id": "SO-09",
                "practice": "Problem Management & Root-Cause Elimination",
                "topic": "Proactive Problem Management & Trend Analysis",
                "question": "How proactively does Problem Management analyze incident trends to eliminate recurring defects before they trigger major outages?",
                "description": "Distinguishes mature root-cause elimination from reactive firefighting that repeatedly applies temporary workarounds.",
                "metric_type": "Choice: [Proactive Trend Analytics & Automated Problem Triggers / Scheduled Monthly Trend Reviews + P1 RCA / Reactive RCA on Major Incidents Only / Ad-Hoc Root Cause Investigation / No Formal Problem Practice]",
                "guidance": "Initial: None | Defined: Reactive RCA on major incidents | Optimizing: Proactive trend analytics & automated triggers.",
                "target_field": "service_management_domains.problem_and_improvement.proactive_problem_management",
                "choices": [
                    "Proactive Trend Analytics & Automated Problem Triggers",
                    "Scheduled Monthly Trend Reviews + P1 RCA",
                    "Reactive RCA on Major Incidents Only",
                    "Ad-Hoc Root Cause Investigation",
                    "No Formal Problem Practice",
                ],
                "maturity_formula": _choice_formula(
                    "Proactive Trend Analytics & Automated Problem Triggers",
                    "Scheduled Monthly Trend Reviews + P1 RCA",
                    "Reactive RCA on Major Incidents Only",
                    "Ad-Hoc Root Cause Investigation",
                ),
                "scope": "Problem Management",
                "evidence_example": "Problem Trend Analysis Pack & Problem-to-Change Closure Report",
            },
            {
                "id": "SO-10",
                "practice": "Problem Management & Root-Cause Elimination",
                "topic": "Repeat / Recurring Incident Rate (%)",
                "question": "What percentage of monthly incident volume is driven by recurring / repeat issues with previously observed symptoms?",
                "description": "Empirical outcome measure of Problem Management effectiveness—high repeat rates signal unresolved chronic defects.",
                "metric_type": "Percentage (%) [e.g. 22%]",
                "guidance": "Initial: >35% | Developing: 26%-35% | Defined: 16%-25% | Managed: 9%-15% | Optimizing: <=8%.",
                "target_field": "service_management_domains.problem_and_improvement.repeat_incident_rate_percentage",
                "maturity_formula": _lower_formula(8, 15, 25, 35, norm_col="I"),
                "scope": "Problem Management",
                "evidence_example": "Parent-Child Incident Linking & Repeat Category Trend Report",
            },
            {
                "id": "SO-11",
                "practice": "Problem Management & Root-Cause Elimination",
                "topic": "Known Error Database (KEDB) Maintenance & Linkage",
                "question": "Is a curated Known Error Database (KEDB) actively maintained and surfaced directly inside Incident Management for L1/L2 agents?",
                "description": "Checks whether proven workarounds are instantly accessible during triage to slash resolution times while permanent fixes are built.",
                "metric_type": "Choice: [Live KEDB Auto-Suggested in Incident & Self-Service / Curated KEDB Linked to Incident Records / Static KEDB Maintained Periodically / Scattered Workarounds in Team Wikis / No Known Error Database]",
                "guidance": "Initial: None | Defined: Static KEDB | Optimizing: Live KEDB auto-suggested in Incident & Self-Service.",
                "target_field": "service_management_domains.problem_and_improvement.kedb_adoption_and_linkage",
                "choices": [
                    "Live KEDB Auto-Suggested in Incident & Self-Service",
                    "Curated KEDB Linked to Incident Records",
                    "Static KEDB Maintained Periodically",
                    "Scattered Workarounds in Team Wikis",
                    "No Known Error Database",
                ],
                "maturity_formula": _choice_formula(
                    "Live KEDB Auto-Suggested in Incident & Self-Service",
                    "Curated KEDB Linked to Incident Records",
                    "Static KEDB Maintained Periodically",
                    "Scattered Workarounds in Team Wikis",
                ),
                "scope": "Problem & Knowledge",
                "evidence_example": "KEDB Article Attachment Rate & Workaround Reuse Metrics",
            },
            {
                "id": "SO-14",
                "practice": "Request Fulfillment & Workflow Automation",
                "topic": "Request Portfolio Governance & Approval Models",
                "question": "How structured is the enterprise service request portfolio (pre-approved standard requests, risk-tiered approval rules, and elimination of redundant manual sign-offs)?",
                "description": "Evaluates whether routine requests are standardized and pre-approved rather than bottlenecked by manual email approvals.",
                "metric_type": "Choice: [Governed Request Portfolio + Policy-Driven Auto-Approvals / Standardized Top-50 Requests with Delegated Approvals / Cataloged Requests with Manual Manager Approvals / Unstructured Free-Text Generic Requests / Ad-Hoc Email Requests]",
                "guidance": "Initial: Ad-hoc email | Defined: Cataloged with manual approvals | Optimizing: Governed portfolio + policy-driven auto-approvals.",
                "target_field": "service_management_domains.service_desk_and_experience.request_portfolio_and_approvals",
                "choices": [
                    "Governed Request Portfolio + Policy-Driven Auto-Approvals",
                    "Standardized Top-50 Requests with Delegated Approvals",
                    "Cataloged Requests with Manual Manager Approvals",
                    "Unstructured Free-Text Generic Requests",
                    "Ad-Hoc Email Requests",
                ],
                "scope": "Request Management",
                "evidence_example": "Service Request Catalog Inventory & Approval Bottleneck Report",
            },
            {
                "id": "SO-15",
                "practice": "Request Fulfillment & Workflow Automation",
                "topic": "Request Fulfillment Cycle-Time SLAs & End-to-End Orchestration",
                "question": "Are end-to-end request fulfillment times tracked against SLAs with automated workflow orchestration across IT, HR, and cloud provisioning systems?",
                "description": "Measures delivery speed and automation depth across high-volume employee and infrastructure service requests.",
                "metric_type": "Choice: [Zero-Touch Orchestration & Real-Time Fulfillment SLAs / Automated Core Workflows with Tracked Fulfillment SLAs / Manual Task Routing with Basic SLA Reporting / Manual Multi-Team Handoffs Without SLAs / Untracked Request Fulfillment]",
                "guidance": "Initial: Untracked | Defined: Manual task routing + basic SLAs | Optimizing: Zero-touch orchestration & real-time SLAs.",
                "target_field": "service_management_domains.service_desk_and_experience.request_fulfillment_time_sla",
                "choices": [
                    "Zero-Touch Orchestration & Real-Time Fulfillment SLAs",
                    "Automated Core Workflows with Tracked Fulfillment SLAs",
                    "Manual Task Routing with Basic SLA Reporting",
                    "Manual Multi-Team Handoffs Without SLAs",
                    "Untracked Request Fulfillment",
                ],
                "scope": "Request Management",
                "evidence_example": "Request Fulfillment Cycle-Time Dashboard & Orchestration Runbooks",
            },
            {
                "id": "SO-01",
                "practice": "AI & Automation Maturity in Service Operations",
                "topic": "AI-Assisted Triage, Knowledge Generation & Virtual Agents",
                "question": "How mature is the adoption of AI in service operations (AI-assisted categorization/routing, AI knowledge drafting, conversational virtual agents, and AIOps remediation)?",
                "description": "Evaluates practical, measurable 2026+ AI deployment across Tier-0/Tier-1 support and operations workflows.",
                "metric_type": "Choice: [Production AI Triage + KB Gen + Virtual Agent + AIOps / Production AI Triage & Virtual Agent on Core Queues / Pilot AI Summarization or Search Assistants / Isolated Experiments Without Production Integration / No AI Adoption in ITSM]",
                "guidance": "Initial: None | Defined: Pilot assistants | Optimizing: Production AI triage, KB generation, virtual agent & AIOps.",
                "target_field": "service_management_domains.incident_and_event_ops.ai_service_ops_maturity",
                "choices": [
                    "Production AI Triage + KB Gen + Virtual Agent + AIOps",
                    "Production AI Triage & Virtual Agent on Core Queues",
                    "Pilot AI Summarization or Search Assistants",
                    "Isolated Experiments Without Production Integration",
                    "No AI Adoption in ITSM",
                ],
                "scope": "AI & Automation",
                "evidence_example": "ITSM AI Architecture, Virtual Agent Resolution Metrics & AIOps Logs",
            },
            {
                "id": "SO-02",
                "practice": "AI & Automation Maturity in Service Operations",
                "topic": "Governance of AI in ITSM (Accuracy, Privacy & Human-in-the-Loop)",
                "question": "Are formal AI governance guardrails enforced for ITSM AI workflows (data/PII protection, human-in-the-loop approval for actions, accuracy/drift monitoring, and audit trails)?",
                "description": "Ensures AI-assisted ticketing, knowledge, and automated remediation operate safely without hallucination or compliance exposure.",
                "metric_type": "Choice: [Continuous AI Audit + PII Guardrails + Drift SLAs / Formal AI Policy + Human-in-the-Loop Reviews / Basic Acceptable-Use Policy for AI Tools / Informal Unmonitored AI Usage / No AI Governance]",
                "guidance": "Initial: None | Defined: Basic policy | Optimizing: Continuous AI audit + PII guardrails + drift SLAs.",
                "target_field": "service_management_domains.incident_and_event_ops.ai_governance_and_guardrails",
                "choices": [
                    "Continuous AI Audit + PII Guardrails + Drift SLAs",
                    "Formal AI Policy + Human-in-the-Loop Reviews",
                    "Basic Acceptable-Use Policy for AI Tools",
                    "Informal Unmonitored AI Usage",
                    "No AI Governance",
                ],
                "scope": "AI & Automation",
                "evidence_example": "AI Governance Policy, Prompt/Action Audit Logs & Accuracy Eval Reports",
            },
            {
                "id": "SO-19",
                "practice": "Service Desk & Omnichannel Experience",
                "topic": "Tier-1 Triage Quality, Skills-Based Routing & QA Coaching",
                "question": "How mature are Tier-1 ticket triage standards, skills-based routing, quality assurance (QA) call/ticket coaching, and shift-left escalation hygiene?",
                "description": "Evaluates People & Process depth of Service Desk operations beyond intake channel availability.",
                "metric_type": "Choice: [AI-Assisted Skills Routing + Continuous QA Coaching & Shift-Left KPIs / Standardized Triage Playbooks + Monthly QA Audits / Basic Ticket Categorization Guidelines / High Reassignment Bounces & Informal Triage / Ad-Hoc Unstructured Support Triage]",
                "guidance": "Initial: Ad-hoc | Defined: Basic guidelines | Optimizing: AI-assisted skills routing + continuous QA coaching.",
                "target_field": "service_management_domains.service_desk_and_experience.service_desk_triage_routing_maturity",
                "choices": [
                    "AI-Assisted Skills Routing + Continuous QA Coaching & Shift-Left KPIs",
                    "Standardized Triage Playbooks + Monthly QA Audits",
                    "Basic Ticket Categorization Guidelines",
                    "High Reassignment Bounces & Informal Triage",
                    "Ad-Hoc Unstructured Support Triage",
                ],
                "scope": "Service Desk",
                "evidence_example": "Service Desk QA Calibration Scores & Ticket Hop/Bounce Report",
            },
            {
                "id": "SO-08",
                "practice": "Monitoring, Event Management & AIOps",
                "topic": "Alert Threshold Governance, Auto-Ticketing & Self-Healing",
                "question": "Are monitoring thresholds governed with alert-to-CI enrichment, automated incident deduplication, and self-healing remediation playbooks?",
                "description": "Evaluates Automation & Governance depth of Event Management beyond basic noise reduction.",
                "metric_type": "Choice: [Closed-Loop Self-Healing Runbooks + CMDB-Enriched Event Routing / Automated Alert-to-Incident Deduplication & Threshold Reviews / Rules-Based Auto-Ticketing with Periodic Tuning / Noisy Static Thresholds & Manual Ticket Creation / Unmonitored Infrastructure Blind Spots]",
                "guidance": "Initial: Blind spots | Defined: Rules-based auto-ticketing | Optimizing: Closed-loop self-healing + CMDB-enriched routing.",
                "target_field": "service_management_domains.incident_and_event_ops.event_auto_remediation_maturity",
                "choices": [
                    "Closed-Loop Self-Healing Runbooks + CMDB-Enriched Event Routing",
                    "Automated Alert-to-Incident Deduplication & Threshold Reviews",
                    "Rules-Based Auto-Ticketing with Periodic Tuning",
                    "Noisy Static Thresholds & Manual Ticket Creation",
                    "Unmonitored Infrastructure Blind Spots",
                ],
                "scope": "Monitoring & AIOps",
                "evidence_example": "Event Correlation Architecture & Automated Remediation Execution Logs",
            },
        ],
    },
    {
        "tab_id": "transition_change_cmdb",
        "title": "Transition, Change & CMDB",
        "has_practice_column": True,
        "tab_color": "0D9488",
        "banner": "DOMAIN 3: CHANGE MANAGEMENT, RELEASE, CMDB, ITAM & KNOWLEDGE (KCS)",
        "phase": "Transition",
        "domain": "Service Transition, Change & Configuration",
        "items": [
            {
                "id": "TC-01",
                "practice": "Change Management & Risk Governance",
                "topic": "Change Failure Rate (CFR %)",
                "question": "What percentage of production changes result in an incident, unplanned outage, rollback, or emergency hotfix?",
                "description": "Key stability metric linking Change Management and engineering quality—high CFR signals weak testing, poor impact visibility, or rushed releases.",
                "metric_type": "Percentage (%) [e.g. 9.5%]",
                "guidance": "Initial: >20% | Developing: 13%-20% | Defined: 7%-12% | Managed: 3.1%-6.9% | Optimizing: <=3%.",
                "target_field": "service_management_domains.change_and_release.change_failure_rate_percentage",
                "maturity_formula": _lower_formula(3, 6.9, 12, 20, norm_col="I"),
                "scope": "Change & DevOps",
                "evidence_example": "12-Month Change Failure & Rollback Audit Report",
            },
            {
                "id": "TC-02",
                "practice": "Change Management & Risk Governance",
                "topic": "Pre-Approved Standard / Automated Change Share (%)",
                "question": "What percentage of production changes execute as pre-approved Standard or automated low-risk changes without waiting for manual CAB meetings?",
                "description": "Measures change velocity and risk-proportional governance—eliminating weekly CAB bottlenecks for low-risk routine deployments.",
                "metric_type": "Percentage (%) [e.g. 42%]",
                "guidance": "Initial: <20% | Developing: 20%-39% | Defined: 40%-59% | Managed: 60%-79% | Optimizing: >=80%.",
                "target_field": "service_management_domains.change_and_release.standard_automated_change_percentage",
                "maturity_formula": _higher_formula(20, 40, 60, 80, norm_col="I"),
                "scope": "Change & DevOps",
                "evidence_example": "ITSM Change Type Mix Report (Standard vs. Normal vs. Emergency)",
            },
            {
                "id": "TC-03",
                "practice": "Change Management & Risk Governance",
                "topic": "CAB & Risk-Based Change Governance Model",
                "question": "How is change risk assessed and approved across Normal, Standard, and Emergency changes?",
                "description": "Evaluates whether governance focuses human CAB scrutiny strictly on genuinely high-risk changes rather than rubber-stamping every ticket.",
                "metric_type": "Choice: [Automated Risk Scoring & Policy-as-Code Gates / Delegated Peer Approval + High-Risk CAB Only / Risk-Tiered CAB with Standard Templates / Weekly Manual CAB for Most Changes / Informal Uncontrolled Changes]",
                "guidance": "Initial: Uncontrolled | Defined: Risk-tiered CAB | Optimizing: Automated risk scoring & policy-as-code gates.",
                "target_field": "service_management_domains.change_and_release.cab_risk_governance_model",
                "choices": [
                    "Automated Risk Scoring & Policy-as-Code Gates",
                    "Delegated Peer Approval + High-Risk CAB Only",
                    "Risk-Tiered CAB with Standard Templates",
                    "Weekly Manual CAB for Most Changes",
                    "Informal Uncontrolled Changes",
                ],
                "maturity_formula": _choice_formula(
                    "Automated Risk Scoring & Policy-as-Code Gates",
                    "Delegated Peer Approval + High-Risk CAB Only",
                    "Risk-Tiered CAB with Standard Templates",
                    "Weekly Manual CAB for Most Changes",
                ),
                "scope": "Change Governance",
                "evidence_example": "Change Management Policy & CAB Charter / Risk Calculator Config",
            },
            {
                "id": "TC-09",
                "practice": "Release & Deployment Management",
                "topic": "CI/CD Pipeline & Automated Change Record Integration",
                "question": "Are engineering CI/CD pipelines (GitHub Actions, GitLab, Azure DevOps, Jenkins) integrated with ITSM to auto-create and auto-close change records with test evidence?",
                "description": "Checks whether DevOps and ITSM operate as one automated audit trail rather than forcing developers to copy-paste tickets manually.",
                "metric_type": "Choice: [Bi-Directional CI/CD Change Gates & Auto-Audit / Automated Change Creation for Core Pipelines / Partial API Hooks on Select Apps / Manual Ticket Entry by Engineers / Disconnected Engineering & ITSM]",
                "guidance": "Initial: Disconnected | Defined: Partial API hooks | Optimizing: Bi-directional CI/CD change gates & auto-audit.",
                "target_field": "service_management_domains.change_and_release.cicd_change_integration",
                "choices": [
                    "Bi-Directional CI/CD Change Gates & Auto-Audit",
                    "Automated Change Creation for Core Pipelines",
                    "Partial API Hooks on Select Apps",
                    "Manual Ticket Entry by Engineers",
                    "Disconnected Engineering & ITSM",
                ],
                "maturity_formula": _choice_formula(
                    "Bi-Directional CI/CD Change Gates & Auto-Audit",
                    "Automated Change Creation for Core Pipelines",
                    "Partial API Hooks on Select Apps",
                    "Manual Ticket Entry by Engineers",
                ),
                "scope": "Change & DevOps",
                "evidence_example": "CI/CD-to-ITSM DevOps Change Velocity Configuration",
            },
            {
                "id": "TC-10",
                "practice": "Release & Deployment Management",
                "topic": "Release Automation, Canary Rollout & Tested Rollbacks",
                "question": "How automated and repeatable are production releases, including progressive delivery (blue-green/canary) and verified rollback procedures?",
                "description": "Assesses release reliability and blast-radius control when deploying application or infrastructure updates.",
                "metric_type": "Choice: [Automated Canary/Blue-Green + Verified Rollbacks / Automated CI/CD Pipelines with Tested Rollbacks / Scripted Releases with Standard Runbooks / Semi-Manual Weekend Release Windows / Manual Error-Prone Deployments]",
                "guidance": "Initial: Manual deployments | Defined: Scripted runbooks | Optimizing: Automated canary/blue-green + verified rollbacks.",
                "target_field": "service_management_domains.change_and_release.release_deployment_automation",
                "choices": [
                    "Automated Canary/Blue-Green + Verified Rollbacks",
                    "Automated CI/CD Pipelines with Tested Rollbacks",
                    "Scripted Releases with Standard Runbooks",
                    "Semi-Manual Weekend Release Windows",
                    "Manual Error-Prone Deployments",
                ],
                "maturity_formula": _choice_formula(
                    "Automated Canary/Blue-Green + Verified Rollbacks",
                    "Automated CI/CD Pipelines with Tested Rollbacks",
                    "Scripted Releases with Standard Runbooks",
                    "Semi-Manual Weekend Release Windows",
                ),
                "scope": "Release Management",
                "evidence_example": "Release Pipeline Architecture & Rollback Drill Logs",
            },
            {
                "id": "TC-11",
                "practice": "Service Configuration, CMDB & Service Data Model",
                "topic": "CMDB Auto-Discovery & Reconciliation Maturity",
                "question": "How is the Configuration Management Database (CMDB) populated and reconciled across on-premises and multi-cloud infrastructure?",
                "description": "Evaluates whether configuration data stays fresh via automated discovery rather than decaying in stale spreadsheets.",
                "metric_type": "Choice: [Continuous Multi-Cloud & On-Prem Auto-Discovery / Scheduled Automated Discovery + Reconciliation / Hybrid Discovery + Manual CI Updates / Primarily Manual CMDB Maintenance / Spreadsheets / No Centralized CMDB]",
                "guidance": "Initial: Spreadsheets/None | Defined: Hybrid discovery | Optimizing: Continuous multi-cloud & on-prem auto-discovery.",
                "target_field": "service_management_domains.cmdb_and_asset_mgmt.cmdb_discovery_automation",
                "choices": [
                    "Continuous Multi-Cloud & On-Prem Auto-Discovery",
                    "Scheduled Automated Discovery + Reconciliation",
                    "Hybrid Discovery + Manual CI Updates",
                    "Primarily Manual CMDB Maintenance",
                    "Spreadsheets / No Centralized CMDB",
                ],
                "maturity_formula": _choice_formula(
                    "Continuous Multi-Cloud & On-Prem Auto-Discovery",
                    "Scheduled Automated Discovery + Reconciliation",
                    "Hybrid Discovery + Manual CI Updates",
                    "Primarily Manual CMDB Maintenance",
                ),
                "scope": "CMDB & Configuration",
                "evidence_example": "CMDB Discovery Schedule & Identification/Reconciliation Rules",
            },
            {
                "id": "TC-12",
                "practice": "Service Configuration, CMDB & Service Data Model",
                "topic": "CMDB Configuration Item (CI) Accuracy & Health Score (%)",
                "question": "What is the measured CMDB data health/accuracy score (completeness, correctness, and zero-duplicate compliance) for in-scope production CIs?",
                "description": "Measures trustworthiness of the CMDB for automated incident routing, change collision detection, and audit reporting.",
                "metric_type": "Percentage (%) [e.g. 74%]",
                "guidance": "Initial: <50% | Developing: 50%-69% | Defined: 70%-84% | Managed: 85%-94% | Optimizing: >=95%.",
                "target_field": "service_management_domains.cmdb_and_asset_mgmt.cmdb_accuracy_percentage",
                "maturity_formula": _higher_formula(50, 70, 85, 95, norm_col="I"),
                "scope": "CMDB & Configuration",
                "evidence_example": "CMDB Health Dashboard (Completeness, Compliance, Correctness)",
            },
            {
                "id": "TC-13",
                "practice": "Service Configuration, CMDB & Service Data Model",
                "topic": "Business Service Dependency Mapping & Service Data Model",
                "question": "Are business services dynamically mapped down to underlying applications, databases, and cloud/network dependencies?",
                "description": "Checks whether teams can instantly determine business impact when a server, database, or cloud component fails or changes.",
                "metric_type": "Choice: [Automated Dynamic Service Mapping Across All Tiers / Automated Mapping for Tier-1 Business Services / Manual Dependency Maps for Critical Apps / Flat CI Lists Without Dependencies / No Service Mapping]",
                "guidance": "Initial: None | Defined: Manual maps for critical apps | Optimizing: Automated dynamic mapping across all tiers.",
                "target_field": "service_management_domains.cmdb_and_asset_mgmt.service_dependency_mapping",
                "choices": [
                    "Automated Dynamic Service Mapping Across All Tiers",
                    "Automated Mapping for Tier-1 Business Services",
                    "Manual Dependency Maps for Critical Apps",
                    "Flat CI Lists Without Dependencies",
                    "No Service Mapping",
                ],
                "maturity_formula": _choice_formula(
                    "Automated Dynamic Service Mapping Across All Tiers",
                    "Automated Mapping for Tier-1 Business Services",
                    "Manual Dependency Maps for Critical Apps",
                    "Flat CI Lists Without Dependencies",
                ),
                "scope": "CMDB & Configuration",
                "evidence_example": "Service Dependency Map Screenshots & Service Data Model Review",
            },
            {
                "id": "TC-05",
                "practice": "IT Asset Management (ITAM / HAM / SAM)",
                "topic": "Hardware & Software Asset Lifecycle & License Compliance",
                "question": "How mature is IT Asset Management (HAM/SAM) for tracking asset lifecycles, software entitlements, and reclaiming unused licenses?",
                "description": "Evaluates financial and vendor-audit risk exposure across hardware refresh cycles and enterprise software licensing.",
                "metric_type": "Choice: [Continuous SAM/HAM Lifecycle & Auto-Reclamation / Integrated ITAM with Quarterly True-Up Controls / Periodic Annual License Audits / Manual Procurement Spreadsheets / No Formal ITAM Tracking]",
                "guidance": "Initial: None | Defined: Annual audits | Optimizing: Continuous SAM/HAM lifecycle & auto-reclamation.",
                "target_field": "service_management_domains.cmdb_and_asset_mgmt.itam_ham_sam_reconciliation",
                "choices": [
                    "Continuous SAM/HAM Lifecycle & Auto-Reclamation",
                    "Integrated ITAM with Quarterly True-Up Controls",
                    "Periodic Annual License Audits",
                    "Manual Procurement Spreadsheets",
                    "No Formal ITAM Tracking",
                ],
                "maturity_formula": _choice_formula(
                    "Continuous SAM/HAM Lifecycle & Auto-Reclamation",
                    "Integrated ITAM with Quarterly True-Up Controls",
                    "Periodic Annual License Audits",
                    "Manual Procurement Spreadsheets",
                ),
                "scope": "IT Asset Management",
                "evidence_example": "SAM License Compliance Position & Hardware Asset Reconciliation Report",
            },
            {
                "id": "TC-07",
                "practice": "Knowledge Management & Shift-Left Deflection",
                "topic": "Knowledge-Centered Service (KCS) & Article Governance",
                "question": "How embedded is knowledge capture, curation, and reuse (e.g. KCS workflow) across Service Desk and engineering resolution workflows?",
                "description": "Measures whether resolved issues systematically build a trusted, searchable knowledge base that lowers future support cost.",
                "metric_type": "Choice: [Embedded KCS Workflow + AI Search & Auto-Curation / Active Knowledge Base with Attach-Rate KPIs / Curated Internal Knowledge Base / Outdated Siloed Team Wikis / No Centralized Knowledge Base]",
                "guidance": "Initial: None | Defined: Curated internal KB | Optimizing: Embedded KCS workflow + AI search & auto-curation.",
                "target_field": "service_management_domains.service_desk_and_experience.knowledge_kcs_maturity",
                "choices": [
                    "Embedded KCS Workflow + AI Search & Auto-Curation",
                    "Active Knowledge Base with Attach-Rate KPIs",
                    "Curated Internal Knowledge Base",
                    "Outdated Siloed Team Wikis",
                    "No Centralized Knowledge Base",
                ],
                "maturity_formula": _choice_formula(
                    "Embedded KCS Workflow + AI Search & Auto-Curation",
                    "Active Knowledge Base with Attach-Rate KPIs",
                    "Curated Internal Knowledge Base",
                    "Outdated Siloed Team Wikis",
                ),
                "scope": "Knowledge & Shift-Left",
                "evidence_example": "KB Attach Rate, Search Success Rate & Article Freshness Report",
            },
            {
                "id": "TC-14",
                "practice": "Service Design & Service Introduction (ORR)",
                "topic": "Operational Readiness Reviews (ORR) & Production Acceptance Criteria",
                "question": "Must new or materially modified services pass a formal Operational Readiness Review (ORR) with defined production acceptance criteria before go-live?",
                "description": "Prevents unready projects from transitioning into production without supportability, runbooks, or agreed operational ownership.",
                "metric_type": "Choice: [Automated Enforced ORR Gates Across All Releases / Mandatory ORR Sign-off for All Tier-1 & Tier-2 Launches / Standard ORR Checklist Applied to Major Projects / Informal Pre-Go-Live Handovers Only / No Operational Readiness Process]",
                "guidance": "Initial: None | Defined: ORR checklist on major projects | Optimizing: Automated enforced ORR gates across all releases.",
                "target_field": "service_management_domains.change_and_release.service_design_orr_gate",
                "choices": [
                    "Automated Enforced ORR Gates Across All Releases",
                    "Mandatory ORR Sign-off for All Tier-1 & Tier-2 Launches",
                    "Standard ORR Checklist Applied to Major Projects",
                    "Informal Pre-Go-Live Handovers Only",
                    "No Operational Readiness Process",
                ],
                "scope": "Service Design & ORR",
                "evidence_example": "ORR Gate Checklist, Go-Live Acceptance Sign-off & Release Readiness Logs",
            },
            {
                "id": "TC-15",
                "practice": "Service Design & Service Introduction (ORR)",
                "topic": "Service Introduction Readiness (Support Model, Knowledge, Monitoring, CMDB & SLA)",
                "question": "Before production launch, are support models (L1/L2/L3), knowledge articles, monitoring/alerting, CMDB service entries, and SLAs verified complete?",
                "description": "Verifies that Day-2 operational foundations are built during service design rather than retrofitted after the first major outage.",
                "metric_type": "Choice: [100% Automated Readiness Verification (Support+CMDB+Mon+KB+SLA) / Verified Support + Monitoring + CMDB + KB + SLA for Tier-1 / Partial Readiness Check (Support & Monitoring Only) / Post-Launch Reactive Documentation Only / No Pre-Launch Readiness Verification]",
                "guidance": "Initial: None | Defined: Partial readiness check | Optimizing: 100% automated readiness verification across all 5 pillars.",
                "target_field": "service_management_domains.change_and_release.service_introduction_readiness",
                "choices": [
                    "100% Automated Readiness Verification (Support+CMDB+Mon+KB+SLA)",
                    "Verified Support + Monitoring + CMDB + KB + SLA for Tier-1",
                    "Partial Readiness Check (Support & Monitoring Only)",
                    "Post-Launch Reactive Documentation Only",
                    "No Pre-Launch Readiness Verification",
                ],
                "scope": "Service Design & ORR",
                "evidence_example": "Service Transition Readiness Package & Day-2 Support Handover Pack",
            },
            {
                "id": "TC-04",
                "practice": "Change Management & Risk Governance",
                "topic": "Emergency Change Controls, Conflict Detection & Post-Implementation Reviews",
                "question": "How systematically are emergency changes governed, schedule/CI conflicts detected before execution, and Post-Implementation Reviews (PIRs) enforced on failed changes?",
                "description": "Evaluates Process & Metrics rigor of Change Management alongside CAB/risk governance.",
                "metric_type": "Choice: [Automated CI Conflict Detection + 100% Failed-Change PIR & Retroactive ECAB / Formal ECAB Protocol + Automated Freeze Windows + PIR Tracking / Documented Emergency Path with Periodic PIR Reviews / Frequent Unreviewed Emergency Bypasses / No Emergency Change or PIR Controls]",
                "guidance": "Initial: None | Defined: Documented emergency path | Optimizing: Automated CI conflict detection + 100% failed-change PIR.",
                "target_field": "service_management_domains.change_and_release.change_pir_and_emergency_controls",
                "choices": [
                    "Automated CI Conflict Detection + 100% Failed-Change PIR & Retroactive ECAB",
                    "Formal ECAB Protocol + Automated Freeze Windows + PIR Tracking",
                    "Documented Emergency Path with Periodic PIR Reviews",
                    "Frequent Unreviewed Emergency Bypasses",
                    "No Emergency Change or PIR Controls",
                ],
                "scope": "Change Governance",
                "evidence_example": "Emergency Change Audit Log & Failed-Change PIR Closure Metrics",
            },
            {
                "id": "TC-06",
                "practice": "IT Asset Management (ITAM / HAM / SAM)",
                "topic": "Automated Asset Lifecycle, CMDB Reconciliation & License Reclamation",
                "question": "Are hardware/software assets tracked end-to-end from procurement to disposal with automated CMDB reconciliation and inactive SaaS license reclamation?",
                "description": "Measures Automation & Governance depth of ITAM beyond periodic manual true-ups.",
                "metric_type": "Choice: [End-to-End Automated ITAM + 90-Day SaaS Reclamation + Live True-Up / Integrated Asset-to-CMDB Sync + Quarterly License Optimization / Standardized Asset Register with Manual Lifecycle Updates / Siloed Procurement Spreadsheets Without Reclamation / No Asset Lifecycle Governance]",
                "guidance": "Initial: None | Defined: Standardized register | Optimizing: Automated ITAM + 90-day SaaS reclamation.",
                "target_field": "service_management_domains.cmdb_and_asset_mgmt.itam_lifecycle_reclamation_maturity",
                "choices": [
                    "End-to-End Automated ITAM + 90-Day SaaS Reclamation + Live True-Up",
                    "Integrated Asset-to-CMDB Sync + Quarterly License Optimization",
                    "Standardized Asset Register with Manual Lifecycle Updates",
                    "Siloed Procurement Spreadsheets Without Reclamation",
                    "No Asset Lifecycle Governance",
                ],
                "scope": "IT Asset Mgmt",
                "evidence_example": "SAM Optimization Dashboard & Automated SaaS Reclamation Log",
            },
            {
                "id": "TC-08",
                "practice": "Knowledge Management & Shift-Left Deflection",
                "topic": "Knowledge Governance, Article Attach-Rate & Staleness Hygiene",
                "question": "Are knowledge ownership, mandatory link-on-resolve attach-rate metrics, content quality reviews, and automated staleness archiving enforced?",
                "description": "Evaluates Governance & Metrics rigor behind Knowledge Management beyond wiki consolidation.",
                "metric_type": "Choice: [Automated Staleness Checks + >70% Attach Rate + KCS Coaching KPIs / Named Knowledge Owners + Quarterly Content Quality Reviews / Documented KB Review Policy with Partial Adherence / Unowned Outdated Articles Without Attach Tracking / No Knowledge Governance]",
                "guidance": "Initial: None | Defined: Documented policy | Optimizing: Automated staleness checks + >70% attach rate.",
                "target_field": "service_management_domains.service_desk_and_experience.kcs_governance_and_attach_rate",
                "choices": [
                    "Automated Staleness Checks + >70% Attach Rate + KCS Coaching KPIs",
                    "Named Knowledge Owners + Quarterly Content Quality Reviews",
                    "Documented KB Review Policy with Partial Adherence",
                    "Unowned Outdated Articles Without Attach Tracking",
                    "No Knowledge Governance",
                ],
                "scope": "Knowledge & KCS",
                "evidence_example": "Knowledge Attach-Rate Report, KCS AQI Scores & Archive Policy",
            },
        ],
    },
    {
        "tab_id": "assurance_resilience",
        "title": "Assurance & Resilience",
        "has_practice_column": True,
        "tab_color": "7C3AED",
        "banner": "DOMAIN 4: SLA/XLA, AVAILABILITY, CONTINUITY (DR), SIAM & SECURITY OPS",
        "phase": "Assure",
        "domain": "Service Assurance, Resilience & Ecosystem",
        "items": [
            {
                "id": "AR-10",
                "practice": "Service Level & Experience Management (SLA / XLA / DEX)",
                "topic": "Overall Incident & Request SLA Attainment (%)",
                "question": "What percentage of in-scope incidents and service requests met their contractual response and resolution SLA targets over the last 90 days?",
                "description": "Baseline service reliability KPI measuring commitment delivery against agreed response and resolution windows.",
                "metric_type": "Percentage (%) [e.g. 91%]",
                "guidance": "Initial: <75% | Developing: 75%-84% | Defined: 85%-91% | Managed: 92%-96% | Optimizing: >=97%.",
                "target_field": "service_management_domains.service_levels_and_resilience.sla_attainment_percentage",
                "maturity_formula": _higher_formula(75, 85, 92, 97, norm_col="I"),
                "scope": "Service Levels",
                "evidence_example": "90-Day SLA Attainment & Breach Trend Report",
            },
            {
                "id": "AR-11",
                "practice": "Service Level & Experience Management (SLA / XLA / DEX)",
                "topic": "Experience Level Agreements (XLAs) & Outcome Telemetry",
                "question": "Does the organization complement technical SLAs with Experience Level Agreements (XLAs) measuring real user productivity and digital experience (DEX)?",
                "description": "Eliminates 'watermelon SLAs' (green on paper, red for users) by tracking actual end-user digital experience and lost productivity.",
                "metric_type": "Choice: [Live XLA + DEX Telemetry Driving Governance / Formal XLAs Tracked Alongside SLAs / Periodic CSAT & Annual User Surveys / Technical SLAs Only (No Experience KPIs) / No Formal SLA or XLA Tracking]",
                "guidance": "Initial: None | Defined: Periodic CSAT | Optimizing: Live XLA + DEX telemetry driving governance.",
                "target_field": "service_management_domains.service_levels_and_resilience.xla_experience_measurement",
                "choices": [
                    "Live XLA + DEX Telemetry Driving Governance",
                    "Formal XLAs Tracked Alongside SLAs",
                    "Periodic CSAT & Annual User Surveys",
                    "Technical SLAs Only (No Experience KPIs)",
                    "No Formal SLA or XLA Tracking",
                ],
                "maturity_formula": _choice_formula(
                    "Live XLA + DEX Telemetry Driving Governance",
                    "Formal XLAs Tracked Alongside SLAs",
                    "Periodic CSAT & Annual User Surveys",
                    "Technical SLAs Only (No Experience KPIs)",
                ),
                "scope": "Experience Management",
                "evidence_example": "XLA Scorecard / Digital Employee Experience (DEX) Dashboard",
            },
            {
                "id": "AR-05",
                "practice": "SRE, Availability, Capacity & Reliability Engineering",
                "topic": "Service Availability & SLO Error-Budget Engineering",
                "question": "How systematically are service availability targets, single points of failure, and SLO error budgets monitored and governed?",
                "description": "Assesses whether reliability is engineered proactively with measurable uptime SLOs rather than tracked only after outages occur.",
                "metric_type": "Choice: [SLO Error Budgets Governing Release Velocity / Proactive Availability SLOs & Monthly Reviews / Basic Uptime Reporting on Core Systems / Reactive Outage Tracking Only / No Availability Measurement]",
                "guidance": "Initial: None | Defined: Basic uptime reporting | Optimizing: SLO error budgets governing release velocity.",
                "target_field": "service_management_domains.service_levels_and_resilience.availability_slo_management",
                "choices": [
                    "SLO Error Budgets Governing Release Velocity",
                    "Proactive Availability SLOs & Monthly Reviews",
                    "Basic Uptime Reporting on Core Systems",
                    "Reactive Outage Tracking Only",
                    "No Availability Measurement",
                ],
                "maturity_formula": _choice_formula(
                    "SLO Error Budgets Governing Release Velocity",
                    "Proactive Availability SLOs & Monthly Reviews",
                    "Basic Uptime Reporting on Core Systems",
                    "Reactive Outage Tracking Only",
                ),
                "scope": "Availability & SRE",
                "evidence_example": "Service Availability Dashboard & SLO Error-Budget Policy",
            },
            {
                "id": "AR-06",
                "practice": "SRE, Availability, Capacity & Reliability Engineering",
                "topic": "Proactive Capacity & Demand Forecasting",
                "question": "How is infrastructure and service capacity forecasted ahead of seasonal peaks, product launches, and business growth?",
                "description": "Measures whether capacity risks are modeled ahead of demand spikes instead of causing emergency performance incidents.",
                "metric_type": "Choice: [Automated Predictive Capacity & Autoscaling / Quarterly Business-Driver Capacity Modeling / Periodic Utilization Threshold Reviews / Reactive Scaling After Bottlenecks / No Capacity Planning]",
                "guidance": "Initial: None | Defined: Periodic threshold reviews | Optimizing: Automated predictive capacity & autoscaling.",
                "target_field": "service_management_domains.service_levels_and_resilience.capacity_forecasting_maturity",
                "choices": [
                    "Automated Predictive Capacity & Autoscaling",
                    "Quarterly Business-Driver Capacity Modeling",
                    "Periodic Utilization Threshold Reviews",
                    "Reactive Scaling After Bottlenecks",
                    "No Capacity Planning",
                ],
                "maturity_formula": _choice_formula(
                    "Automated Predictive Capacity & Autoscaling",
                    "Quarterly Business-Driver Capacity Modeling",
                    "Periodic Utilization Threshold Reviews",
                    "Reactive Scaling After Bottlenecks",
                ),
                "scope": "Capacity & Performance",
                "evidence_example": "Quarterly Capacity Plan & Load/Stress Test Summary",
            },
            {
                "id": "AR-08",
                "practice": "Service Continuity & Disaster Recovery",
                "topic": "Disaster Recovery (DR) & Continuity Failover Testing Cadence",
                "question": "How frequently are Disaster Recovery (DR) and cyber-recovery failover tests executed and validated against RTO/RPO targets for Tier-1 services?",
                "description": "Validates real operational recoverability—untested DR documentation routinely fails during real regional or ransomware events.",
                "metric_type": "Choice: [Semi-Annual Live Failover & Chaos Drills / Annual Live Failover Validation (RTO/RPO Met) / Annual Tabletop Exercise or Partial Test / Documented DR Plans Rarely Tested / No Tested DR Plans]",
                "guidance": "Initial: None | Defined: Annual tabletop/partial test | Optimizing: Semi-annual live failover & chaos drills.",
                "target_field": "service_management_domains.service_levels_and_resilience.dr_continuity_testing_cadence",
                "choices": [
                    "Semi-Annual Live Failover & Chaos Drills",
                    "Annual Live Failover Validation (RTO/RPO Met)",
                    "Annual Tabletop Exercise or Partial Test",
                    "Documented DR Plans Rarely Tested",
                    "No Tested DR Plans",
                ],
                "maturity_formula": _choice_formula(
                    "Semi-Annual Live Failover & Chaos Drills",
                    "Annual Live Failover Validation (RTO/RPO Met)",
                    "Annual Tabletop Exercise or Partial Test",
                    "Documented DR Plans Rarely Tested",
                ),
                "scope": "Continuity & DR",
                "evidence_example": "DR Failover Test Evidence Report & RTO/RPO Sign-Off",
            },
            {
                "id": "AR-13",
                "practice": "Supplier, SIAM & Vendor Ecosystem Management",
                "topic": "Multi-Vendor SIAM & Tooling Integration (eBonding)",
                "question": "How seamlessly are external Managed Service Providers (MSPs) and SaaS suppliers integrated into end-to-end service workflows (SIAM / ticket eBonding)?",
                "description": "Evaluates whether multi-vendor handoffs operate as one unified service desk rather than slow email escalations and blame shifting.",
                "metric_type": "Choice: [Unified SIAM Governance & Automated eBonding / Shared ITSM Platform with End-to-End OLAs / Defined Escalation Interfaces per Vendor / Manual Email Handoffs & Siloed Portals / Uncoordinated Vendor Support / Not Applicable (No External MSPs)]",
                "guidance": "Initial: Uncoordinated | Defined: Defined escalation interfaces | Optimizing: Unified SIAM & automated eBonding (or Not Applicable).",
                "target_field": "service_management_domains.supplier_and_security_ops.siam_multi_vendor_integration",
                "choices": [
                    "Unified SIAM Governance & Automated eBonding",
                    "Shared ITSM Platform with End-to-End OLAs",
                    "Defined Escalation Interfaces per Vendor",
                    "Manual Email Handoffs & Siloed Portals",
                    "Uncoordinated Vendor Support",
                    "Not Applicable (No External MSPs)",
                ],
                "maturity_formula": _choice_formula(
                    "Unified SIAM Governance & Automated eBonding",
                    "Shared ITSM Platform with End-to-End OLAs",
                    "Defined Escalation Interfaces per Vendor",
                    "Manual Email Handoffs & Siloed Portals",
                    na_choice="Not Applicable (No External MSPs)",
                ),
                "scope": "Supplier & SIAM",
                "evidence_example": "SIAM Operating Model & Vendor eBonding Integration Spec",
            },
            {
                "id": "AR-14",
                "practice": "Supplier, SIAM & Vendor Ecosystem Management",
                "topic": "Supplier Underpinning Contracts (UCs) & QBR Governance",
                "question": "Are vendor Underpinning Contracts (UCs) aligned with internal business SLAs and reviewed through structured Quarterly Business Reviews (QBRs)?",
                "description": "Checks whether supplier performance, service credits, and continuous improvement commitments are actively governed.",
                "metric_type": "Choice: [Outcome-Linked UCs with Live Scorecards & QBRs / Aligned UCs with Formal Quarterly QBRs / Standard Vendor Contracts Reviewed Annually / Reactive Vendor Escalations Only / No Formal Vendor Governance / Not Applicable (No External MSPs)]",
                "guidance": "Initial: None | Defined: Annual review | Optimizing: Outcome-linked UCs with live scorecards & QBRs.",
                "target_field": "service_management_domains.supplier_and_security_ops.vendor_ola_uc_governance",
                "choices": [
                    "Outcome-Linked UCs with Live Scorecards & QBRs",
                    "Aligned UCs with Formal Quarterly QBRs",
                    "Standard Vendor Contracts Reviewed Annually",
                    "Reactive Vendor Escalations Only",
                    "No Formal Vendor Governance",
                    "Not Applicable (No External MSPs)",
                ],
                "maturity_formula": _choice_formula(
                    "Outcome-Linked UCs with Live Scorecards & QBRs",
                    "Aligned UCs with Formal Quarterly QBRs",
                    "Standard Vendor Contracts Reviewed Annually",
                    "Reactive Vendor Escalations Only",
                    na_choice="Not Applicable (No External MSPs)",
                ),
                "scope": "Supplier & SIAM",
                "evidence_example": "Vendor QBR Scorecard Deck & SLA-to-UC Alignment Matrix",
            },
            {
                "id": "AR-03",
                "practice": "Information Security & Access Operations",
                "topic": "SOC-to-ITSM Security Incident & Vulnerability Integration",
                "question": "How tightly are Security Operations (SOC/SIEM) and vulnerability remediation workflows integrated into ITSM incident and change queues?",
                "description": "Measures handoff speed between security detection and IT remediation so critical CVEs and incidents close within SLA.",
                "metric_type": "Choice: [Automated SOAR-to-ITSM Playbooks & CVE SLAs / Bi-Directional SecOps Ticketing & Priority SLAs / Documented SOC-to-ITSM Handoff Procedure / Manual Email Escalations from Security / Disconnected Security & IT Ops]",
                "guidance": "Initial: Disconnected | Defined: Documented handoff | Optimizing: Automated SOAR-to-ITSM playbooks & CVE SLAs.",
                "target_field": "service_management_domains.supplier_and_security_ops.soc_itsm_security_integration",
                "choices": [
                    "Automated SOAR-to-ITSM Playbooks & CVE SLAs",
                    "Bi-Directional SecOps Ticketing & Priority SLAs",
                    "Documented SOC-to-ITSM Handoff Procedure",
                    "Manual Email Escalations from Security",
                    "Disconnected Security & IT Ops",
                ],
                "maturity_formula": _choice_formula(
                    "Automated SOAR-to-ITSM Playbooks & CVE SLAs",
                    "Bi-Directional SecOps Ticketing & Priority SLAs",
                    "Documented SOC-to-ITSM Handoff Procedure",
                    "Manual Email Escalations from Security",
                ),
                "scope": "Security & Access Ops",
                "evidence_example": "SecOps-ITSM Integration Workflow & Critical CVE SLA Report",
            },
            {
                "id": "AR-04",
                "practice": "Information Security & Access Operations",
                "topic": "Joiner / Mover / Leaver (JML) Access Automation",
                "question": "How automated is user onboarding, role change, and offboarding access provisioning (HR -> IdP -> ITSM) with least-privilege controls?",
                "description": "Evaluates both employee onboarding velocity and offboarding security risk (orphaned accounts).",
                "metric_type": "Choice: [Fully Automated HR-to-IdP JML & Same-Day Revoke / Automated Core Access + Standardized Tickets / Ticket-Driven Manual Provisioning with Audits / Manual Email Requests & Delayed Offboarding / Ad-Hoc Access Handling]",
                "guidance": "Initial: Ad-hoc | Defined: Ticket-driven with audits | Optimizing: Fully automated HR-to-IdP JML & same-day revoke.",
                "target_field": "service_management_domains.supplier_and_security_ops.jml_access_provisioning_automation",
                "choices": [
                    "Fully Automated HR-to-IdP JML & Same-Day Revoke",
                    "Automated Core Access + Standardized Tickets",
                    "Ticket-Driven Manual Provisioning with Audits",
                    "Manual Email Requests & Delayed Offboarding",
                    "Ad-Hoc Access Handling",
                ],
                "maturity_formula": _choice_formula(
                    "Fully Automated HR-to-IdP JML & Same-Day Revoke",
                    "Automated Core Access + Standardized Tickets",
                    "Ticket-Driven Manual Provisioning with Audits",
                    "Manual Email Requests & Delayed Offboarding",
                ),
                "scope": "Security & Access Ops",
                "evidence_example": "IAM/IdP JML Workflow Architecture & Quarterly Access Recertification",
            },
            {
                "id": "AR-07",
                "practice": "SRE, Availability, Capacity & Reliability Engineering",
                "topic": "SRE Error Budgets, SLO Governance & Reliability Reviews",
                "question": "How mature is the integration of SRE practices (SLOs, error-budget policies governing release cadence, structured reliability reviews, and toil reduction) with ITSM?",
                "description": "Bridges traditional ITSM assurance with modern Site Reliability Engineering to manage reliability objectively.",
                "metric_type": "Choice: [Error Budgets Enforced in CI/CD + Weekly Reliability Reviews / Formal SLOs & Monthly Reliability Reviews on Core Services / Pilot SLOs on Select Digital Products / Uptime Percentages Without Error Budgets / No SRE Reliability Practices]",
                "guidance": "Initial: None | Defined: Pilot SLOs | Optimizing: Error budgets enforced in CI/CD + weekly reliability reviews.",
                "target_field": "service_management_domains.service_levels_and_resilience.sre_error_budgets_and_reviews",
                "choices": [
                    "Error Budgets Enforced in CI/CD + Weekly Reliability Reviews",
                    "Formal SLOs & Monthly Reliability Reviews on Core Services",
                    "Pilot SLOs on Select Digital Products",
                    "Uptime Percentages Without Error Budgets",
                    "No SRE Reliability Practices",
                ],
                "scope": "SRE & Reliability",
                "evidence_example": "SLO/Error-Budget Policy & Monthly Operational Reliability Review Minutes",
            },
            {
                "id": "AR-01",
                "practice": "ITSM Data, Analytics & Reporting Management",
                "topic": "ITSM KPI Definitions, Data Quality & Analytics Data Ownership",
                "question": "Are canonical ITSM KPI definitions, ticket/CMDB data-quality rules, and formal analytics data ownership governed across the enterprise?",
                "description": "Addresses a common enterprise failure mode: mature operational teams hindered by inconsistent KPI math and low-quality ticket data.",
                "metric_type": "Choice: [Governed KPI Dictionary + Automated Data Quality Checks / Documented KPI Definitions + Named Data Owner / Basic Metric Definitions with Manual Cleansing / Conflicting Team Spreadsheets & Definitions / No ITSM Data Governance]",
                "guidance": "Initial: None | Defined: Basic definitions + manual cleansing | Optimizing: Governed KPI dictionary + automated data quality checks.",
                "target_field": "service_management_domains.service_levels_and_resilience.itsm_data_quality_and_governance",
                "choices": [
                    "Governed KPI Dictionary + Automated Data Quality Checks",
                    "Documented KPI Definitions + Named Data Owner",
                    "Basic Metric Definitions with Manual Cleansing",
                    "Conflicting Team Spreadsheets & Definitions",
                    "No ITSM Data Governance",
                ],
                "scope": "Data & Reporting",
                "evidence_example": "ITSM KPI Data Dictionary, Data Quality Scorecard & Owner Registry",
            },
            {
                "id": "AR-02",
                "practice": "ITSM Data, Analytics & Reporting Management",
                "topic": "Executive Dashboarding & Reporting Consistency",
                "question": "Are operational and executive ITSM dashboards generated consistently from a single governed data layer rather than manual PowerPoint/spreadsheet exports?",
                "description": "Measures whether CIO and business leadership see real-time, reconciled service health without manual reconciliation effort.",
                "metric_type": "Choice: [Live Single-Source Executive & Operational BI Dashboards / Automated Weekly Dashboards from Governed Warehouse / Standardized Monthly Platform Reports / Manual Excel & Slide Deck Compilation / Ad-Hoc Reporting Only]",
                "guidance": "Initial: Ad-hoc | Defined: Standardized monthly reports | Optimizing: Live single-source executive & operational BI dashboards.",
                "target_field": "service_management_domains.service_levels_and_resilience.executive_reporting_consistency",
                "choices": [
                    "Live Single-Source Executive & Operational BI Dashboards",
                    "Automated Weekly Dashboards from Governed Warehouse",
                    "Standardized Monthly Platform Reports",
                    "Manual Excel & Slide Deck Compilation",
                    "Ad-Hoc Reporting Only",
                ],
                "scope": "Data & Reporting",
                "evidence_example": "CIO Service Health Dashboard & Automated Reporting Pipeline Docs",
            },
            {
                "id": "AR-12",
                "practice": "Service Level & Experience Management (SLA / XLA / DEX)",
                "topic": "Digital Employee Experience (DEX), User Journey Mapping & Sentiment Analytics",
                "question": "How systematically does IT combine endpoint DEX telemetry, end-to-end user journey mapping, and continuous sentiment analytics to improve employee experience?",
                "description": "Extends basic ticket CSAT into proactive experience management across onboarding, workplace tooling, and critical business journeys.",
                "metric_type": "Choice: [Live DEX + Journey Mapping + Continuous Sentiment Analytics / DEX Telemetry & Journey Reviews for Top Workflows / Periodic Employee Surveys & Ticket CSAT / Post-Ticket CSAT Only (Low Response Rate) / No Experience Analytics]",
                "guidance": "Initial: None | Defined: Periodic surveys + CSAT | Optimizing: Live DEX + journey mapping + continuous sentiment analytics.",
                "target_field": "service_management_domains.service_levels_and_resilience.experience_dex_and_sentiment",
                "choices": [
                    "Live DEX + Journey Mapping + Continuous Sentiment Analytics",
                    "DEX Telemetry & Journey Reviews for Top Workflows",
                    "Periodic Employee Surveys & Ticket CSAT",
                    "Post-Ticket CSAT Only (Low Response Rate)",
                    "No Experience Analytics",
                ],
                "scope": "Experience & DEX",
                "evidence_example": "DEX Telemetry Dashboard, Employee Journey Maps & Sentiment Reports",
            },
            {
                "id": "AR-09",
                "practice": "Service Continuity & Disaster Recovery",
                "topic": "RTO/RPO Tiering, Cyber-Recovery Playbooks & Failover Remediation",
                "question": "Are business-validated RTO/RPO targets mapped to Tier-0/Tier-1 services with tested cyber-recovery playbooks and tracked remediation of DR test gaps?",
                "description": "Measures Governance & Process completeness of Service Continuity beyond test cadence alone.",
                "metric_type": "Choice: [Business-Validated RTO/RPO + Cyber-Recovery Vaults + 100% Gap Closure / Tiered RTO/RPO Register + Formal DR Remediation Tracking / Documented DR Plans with Partial RTO/RPO Alignment / Outdated Technical Runbooks Without Business Sign-Off / No Formal RTO/RPO or Continuity Governance]",
                "guidance": "Initial: None | Defined: Documented DR plans | Optimizing: Business-validated RTO/RPO + cyber-recovery + 100% gap closure.",
                "target_field": "service_management_domains.service_levels_and_resilience.continuity_rto_rpo_governance",
                "choices": [
                    "Business-Validated RTO/RPO + Cyber-Recovery Vaults + 100% Gap Closure",
                    "Tiered RTO/RPO Register + Formal DR Remediation Tracking",
                    "Documented DR Plans with Partial RTO/RPO Alignment",
                    "Outdated Technical Runbooks Without Business Sign-Off",
                    "No Formal RTO/RPO or Continuity Governance",
                ],
                "scope": "Continuity & DR",
                "evidence_example": "BIA / RTO-RPO Register, Cyber-Recovery Playbook & DR After-Action Log",
            },
        ],
    },
]

# Lookup maps + v2.0 Capability Maturity vs. Operational KPI separation
ID_TO_ITEM: Dict[str, Dict[str, Any]] = {}
ID_TO_TARGET_FIELD: Dict[str, str] = {}
for _tab in QUESTIONNAIRE_TABS:
    _norm_col = get_column_letter(9 if _tab.get("has_practice_column") else 8)
    for _item in _tab["items"]:
        _choices = _item.get("choices") or []
        _tf = str(_item.get("target_field") or "")
        _leaf = _tf.split(".")[-1] if _tf else ""
        if len(_choices) >= 5:
            _item["measurement_class"] = "capability_maturity"
            # Only auto-generate from positional choices[0..5] order when the item
            # hasn't already authored its own maturity_formula -- CONFIRMED AS A REAL
            # BUG (regressed from an earlier fix during the v2.0 rewrite): this used
            # to unconditionally overwrite ANY explicit formula whenever
            # len(choices) >= 5, silently discarding hand-written N/A/catch-all
            # branches (e.g. AR-06/AR-07's na_choice-only calls) the moment a future
            # edit needed non-positional grading logic.
            if "maturity_formula" not in _item:
                _na_ch = _choices[5] if len(_choices) > 5 else None
                _item["maturity_formula"] = _choice_formula(
                    _choices[0],
                    _choices[1],
                    _choices[2],
                    _choices[3],
                    init_choice=_choices[4],
                    na_choice=_na_ch,
                    norm_col=_norm_col,
                )
        elif _leaf in OPERATIONAL_KPI_BENCHMARKS:
            _item["measurement_class"] = "operational_kpi"
            _kspec = OPERATIONAL_KPI_BENCHMARKS[_leaf]
            if _kspec["higher_is_better"]:
                _item["maturity_formula"] = _kpi_higher_formula(
                    _kspec["warning_threshold"],
                    _kspec["target_threshold"],
                    _kspec["leading_threshold"],
                    norm_col=_norm_col,
                )
            else:
                _item["maturity_formula"] = _kpi_lower_formula(
                    _kspec["leading_threshold"],
                    _kspec["target_threshold"],
                    _kspec["warning_threshold"],
                    norm_col=_norm_col,
                )
            _item["guidance"] = (
                f"Operational KPI ({_kspec['benchmark_source']} {_kspec['benchmark_date']}: "
                f"Target {_kspec['benchmark_value']} | Tracked separately from Capability Maturity)"
            )
        else:
            _item["measurement_class"] = "metadata"
        ID_TO_ITEM[_item["id"]] = _item
        if _tf:
            ID_TO_TARGET_FIELD[_item["id"]] = _tf


# ==============================================================================
# HELPER FUNCTIONS (NESTED PATHS, VALUE PARSING, EXACT FORMULA EVALUATION)
# ==============================================================================


def _get_nested_val(data: Dict[str, Any], path: str) -> Any:
    cur: Any = data
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _set_nested_val(data: Dict[str, Any], path: str, val: Any) -> None:
    parts = path.split(".")
    cur = data
    for p in parts[:-1]:
        if p not in cur or not isinstance(cur[p], dict):
            cur[p] = {}
        cur = cur[p]
    cur[parts[-1]] = merged_value(cur.get(parts[-1]), val)


def _extract_clean_number(text: Any) -> Optional[float]:
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return float(text) if math.isfinite(text) else None
    s = str(text).strip()
    if not s:
        return None
    m = re.search(r"[-+]?\d[\d,]*(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def parse_money_to_usd(val: Any) -> Optional[float]:
    """Parses human-readable currency strings ('$8,500,000', '$8.5M', '$28', '$6M - $10M')
    into a finite non-negative USD float without unanchored multiplier bugs."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val) if math.isfinite(val) and val >= 0 else None
    text = str(val or "").strip()
    if not text:
        return None
    currency_pat = re.compile(
        r"(?:[$£€]|USD\s*)(\d[\d,]*(?:\.\d+)?)\s*(billion|million|thousand|[kmb]\b)?",
        re.IGNORECASE,
    )
    matches = currency_pat.findall(text)
    if not matches:
        bare_pat = re.compile(
            r"\b(\d[\d,]*(?:\.\d+)?)\s*(billion|million|thousand|[kmb]\b)?",
            re.IGNORECASE,
        )
        matches = bare_pat.findall(text)
    if not matches:
        return None
    mult_map = {
        "k": 1_000.0,
        "thousand": 1_000.0,
        "m": 1_000_000.0,
        "million": 1_000_000.0,
        "b": 1_000_000_000.0,
        "billion": 1_000_000_000.0,
    }
    vals: List[float] = []
    for num_s, unit in matches:
        try:
            vals.append(float(num_s.replace(",", "")) * mult_map.get((unit or "").lower(), 1.0))
        except ValueError:
            continue
    if not vals:
        return None
    if len(vals) == 2 and re.search(r"[-–—]|\bto\b", text, re.IGNORECASE):
        return round((vals[0] + vals[1]) / 2.0, 2)
    return round(vals[0], 2)


def parse_ticket_count(val: Any) -> Optional[int]:
    """Parses annual ticket volumes like '180,000 tickets/yr', '180k', '1.2M' into an integer."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(round(val)) if math.isfinite(val) and val >= 0 else None
    text = str(val or "").strip()
    if not text:
        return None
    m = re.search(r"\b(\d[\d,]*(?:\.\d+)?)\s*(million|thousand|[km]\b)?", text, re.IGNORECASE)
    if not m:
        return None
    mult = {"k": 1_000.0, "thousand": 1_000.0, "m": 1_000_000.0, "million": 1_000_000.0}.get(
        (m.group(2) or "").lower(), 1.0
    )
    try:
        return int(round(float(m.group(1).replace(",", "")) * mult))
    except ValueError:
        return None


def parse_pct_range(val: Any) -> Tuple[Optional[float], Optional[float]]:
    """Parses percentage range strings like '18% - 25%' or '20%' into (pct_min, pct_max)."""
    text = str(val or "").strip()
    if not text:
        return (None, None)
    pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", with_both_percent_signs(text)) if 0.0 <= float(x) <= 100.0]
    if not pcts:
        return (None, None)
    if len(pcts) >= 2:
        return (min(pcts[0], pcts[1]), max(pcts[0], pcts[1]))
    return (pcts[0], pcts[0])


def _eval_choice_maturity_formula(item: Dict[str, Any], answer: str) -> Optional[str]:
    """Evaluates choice-based Excel IF/OR maturity_formula strings with quote-aware matching."""
    ans = answer.strip()
    if not ans:
        return None
    formula = str(item.get("maturity_formula") or "").strip()
    if formula == '="N/A"':
        return "N/A"
    m_outer = re.match(r'^=IF\([A-Z]+\{row\}="","",\s*(.*)\)$', formula)
    if not m_outer:
        return None
    body = m_outer.group(1).strip()
    while body.startswith("IF("):
        m_or = re.match(
            r'^IF\(OR\(((?:[A-Z]+\{row\}="[^"]+"(?:\s*,\s*)?)+)\),"([^"]+)",\s*(.*)\)$',
            body,
        )
        m_eq = re.match(r'^IF\([A-Z]+\{row\}="([^"]+)","([^"]+)",\s*(.*)\)$', body)
        if m_or:
            cond_vals = re.findall(r'[A-Z]+\{row\}="([^"]+)"', m_or.group(1))
            if ans in cond_vals:
                return m_or.group(2)
            body = m_or.group(3).strip()
        elif m_eq:
            if ans == m_eq.group(1):
                return m_eq.group(2)
            body = m_eq.group(3).strip()
        else:
            return None
    m_lit = re.match(r'^"([^"]+)"$', body)
    if m_lit:
        choices = item.get("choices") or []
        if ans in choices:
            return m_lit.group(1)
    return None


def _eval_numeric_maturity_formula(item: Dict[str, Any], norm_num: Optional[float]) -> Optional[str]:
    """Evaluates 5-level numeric Excel maturity_formula strings generated by _higher_formula / _lower_formula."""
    if norm_num is None or not math.isfinite(norm_num):
        return None
    formula = str(item.get("maturity_formula") or "").strip()
    guard = r'(?:[A-Z]+\{row\}=""|OR\([A-Z]+\{row\}="",NOT\(ISNUMBER\([A-Z]+\{row\}\)\)\))'
    m_hi = re.match(
        rf'^=IF\({guard},"",\s*'
        r'IF\([A-Z]+\{row\}>=([\d.]+),"([^"]+)",'
        r'IF\([A-Z]+\{row\}>=([\d.]+),"([^"]+)",'
        r'IF\([A-Z]+\{row\}>=([\d.]+),"([^"]+)",'
        r'IF\([A-Z]+\{row\}>=([\d.]+),"([^"]+)","([^"]+)"\)\)\)\)\)$',
        formula,
    )
    if m_hi:
        t1, l1, t2, l2, t3, l3, t4, l4, l5 = (
            float(m_hi.group(1)), m_hi.group(2),
            float(m_hi.group(3)), m_hi.group(4),
            float(m_hi.group(5)), m_hi.group(6),
            float(m_hi.group(7)), m_hi.group(8),
            m_hi.group(9),
        )
        if norm_num >= t1:
            return l1
        if norm_num >= t2:
            return l2
        if norm_num >= t3:
            return l3
        if norm_num >= t4:
            return l4
        return l5

    m_lo = re.match(
        rf'^=IF\({guard},"",\s*'
        r'IF\([A-Z]+\{row\}<=([\d.]+),"([^"]+)",'
        r'IF\([A-Z]+\{row\}<=([\d.]+),"([^"]+)",'
        r'IF\([A-Z]+\{row\}<=([\d.]+),"([^"]+)",'
        r'IF\([A-Z]+\{row\}<=([\d.]+),"([^"]+)","([^"]+)"\)\)\)\)\)$',
        formula,
    )
    if m_lo:
        t1, l1, t2, l2, t3, l3, t4, l4, l5 = (
            float(m_lo.group(1)), m_lo.group(2),
            float(m_lo.group(3)), m_lo.group(4),
            float(m_lo.group(5)), m_lo.group(6),
            float(m_lo.group(7)), m_lo.group(8),
            m_lo.group(9),
        )
        if norm_num <= t1:
            return l1
        if norm_num <= t2:
            return l2
        if norm_num <= t3:
            return l3
        if norm_num <= t4:
            return l4
        return l5
    return None


def _snap_value_for_excel(item: Dict[str, Any], val_str: str) -> str:
    """Normalizes captured values so populated Excel cells satisfy dropdown validations
    and numeric percentage thresholds cleanly without altering original intent."""
    cleaned = str(val_str or "").strip()
    if not cleaned:
        return ""
    choices = item.get("choices") or []
    if choices:
        for ch in choices:
            if cleaned.lower() == ch.lower():
                return ch
        low = cleaned.lower()
        # Handle "Not Applicable" shorthand on optional N/A questions
        if any(tok in low for tok in ("not applicable", "n/a", "out of scope")):
            for ch in choices:
                if ch.lower().startswith("not applicable"):
                    return ch
        # Lightweight token-overlap snap when prose closely matches one canonical option
        stop = {"and", "the", "for", "with", "only", "all", "no", "of", "to", "in", "on", "a", "an"}
        val_toks = {t for t in re.findall(r"[a-z0-9]+", low) if len(t) >= 3 and t not in stop}
        best_ch = None
        best_score = 0.0
        for ch in choices:
            ch_toks = {t for t in re.findall(r"[a-z0-9]+", ch.lower()) if len(t) >= 3 and t not in stop}
            if not ch_toks or not val_toks:
                continue
            overlap = len(val_toks & ch_toks)
            score = overlap / max(1, min(len(val_toks), len(ch_toks)))
            if overlap >= 2 and score > best_score:
                best_score = score
                best_ch = ch
        if best_ch and best_score >= 0.45:
            return best_ch
        return cleaned

    # Convert 5-point CSAT ratios (e.g. "3.8 / 5.0") to percentage scale for SO-03
    if item.get("id") == "SO-18" or "csat" in str(item.get("target_field") or "").lower():
        m_ratio = re.match(r"^\s*(\d+(?:\.\d+)?)\s*/\s*5(?:\.0+)?\s*$", cleaned)
        if m_ratio:
            score_5 = float(m_ratio.group(1))
            if 0.0 <= score_5 <= 5.0:
                return f"{round((score_5 / 5.0) * 100.0)}%"
    return cleaned


def _coalesce_maturity_ranges(tab_title: str, cells: List[str]) -> List[str]:
    by_col: Dict[str, List[int]] = {}
    for cell_ref in cells:
        m = re.match(r"^([A-Z]+)(\d+)$", str(cell_ref).strip())
        if m:
            by_col.setdefault(m.group(1), []).append(int(m.group(2)))
    ranges: List[str] = []
    for col_let in sorted(by_col):
        rows = sorted(set(by_col[col_let]))
        if not rows:
            continue
        s = e = rows[0]
        for r in rows[1:]:
            if r == e + 1:
                e = r
            else:
                ranges.append(f"'{tab_title}'!{col_let}{s}:{col_let}{e}")
                s = e = r
        ranges.append(f"'{tab_title}'!{col_let}{s}:{col_let}{e}")
    return ranges


def _build_scorecard_average_formula(ranges: List[str]) -> str:
    """Standard non-array Excel COUNTIF average across 5-level maturity values
    (Optimizing=4.8, Managed=4.0, Defined=3.0, Developing=2.0, Initial=1.0),
    automatically ignoring blank and 'N/A' cells."""
    levels = [
        ("Optimizing", "4.8"),
        ("Managed", "4"),
        ("Defined", "3"),
        ("Developing", "2"),
        ("Initial", "1"),
    ]
    cnt_parts = []
    sum_parts = []
    for lbl, wt in levels:
        expr = "+".join(f'COUNTIF({r},"{lbl}")' for r in ranges)
        cnt_parts.append(expr)
        sum_parts.append(f"({expr})*{wt}")
    tot_cnt = "(" + "+".join(cnt_parts) + ")"
    tot_sum = "(" + "+".join(sum_parts) + ")"
    return f'=IF({tot_cnt}>0, {tot_sum}/{tot_cnt}, "")'


# ==============================================================================
# WORKSHEET BUILDERS
# ==============================================================================


def _create_cover_page_tab(wb: openpyxl.Workbook, data: Optional[Dict[str, Any]], blank_template: bool) -> None:
    ws = wb.create_sheet(title="Cover Page")
    ws.views.sheetView[0].showGridLines = False
    ws.sheet_properties.tabColor = "0F172A"

    navy = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    label_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    val_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")
    notice_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("B2:D2")
    ws["B2"] = "ENTERPRISE IT SERVICE MANAGEMENT (ITSM) MATURITY ASSESSMENT"
    ws["B2"].font = Font(name="Arial", size=15, bold=True, color="FFFFFF")
    ws["B2"].fill = navy
    ws["B2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 36

    ws.merge_cells("B3:D3")
    ws["B3"] = f"{ITSM_MATURITY_FRAMEWORK_VERSION} | {ITSM_MATURITY_STANDARD_REF}"
    ws["B3"].font = Font(name="Arial", size=9, italic=True, color="CBD5E1")
    ws["B3"].fill = navy
    ws["B3"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[3].height = 20

    meta = (data or {}).get("document_metadata") if isinstance((data or {}).get("document_metadata"), dict) else {}
    rows = [
        ("Title", "" if blank_template else str(meta.get("title") or "").strip()),
        ("Organisation", "" if blank_template else str(meta.get("organization_name") or "").strip()),
        ("Author", "" if blank_template else str(meta.get("assessor") or "").strip()),
        ("Version", "" if blank_template else str(meta.get("version") or "").strip()),
    ]
    for offset, (lbl, val) in enumerate(rows):
        r = 5 + offset
        ws.row_dimensions[r].height = 28
        c_lbl = ws.cell(row=r, column=2, value=lbl)
        c_lbl.font = Font(name="Arial", size=10, bold=True, color="0F172A")
        c_lbl.fill = label_fill
        c_lbl.alignment = Alignment(horizontal="left", vertical="center")
        c_lbl.border = border

        ws.merge_cells(f"C{r}:D{r}")
        c_val = ws.cell(row=r, column=3, value=val or None)
        c_val.font = Font(name="Arial", size=10, bold=True, color="1E3A8A")
        c_val.fill = val_fill
        c_val.alignment = Alignment(horizontal="left", vertical="center")
        c_val.border = border
        ws.cell(row=r, column=4).border = border

    ws.merge_cells("B11:D12")
    ws["B11"] = TRADEMARK_NOTICE_FULL
    ws["B11"].font = Font(name="Arial", size=8, italic=True, color="475569")
    ws["B11"].fill = notice_fill
    ws["B11"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[11].height = 26
    ws.row_dimensions[12].height = 26

    ws.column_dimensions["A"].width = 4
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 44
    ws.column_dimensions["D"].width = 28


def _create_5_dimension_rubric_tab(wb: openpyxl.Workbook) -> None:
    ws = wb.create_sheet(title="5-Dimension Rubric & Model")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "334155"

    navy = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    sub_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:H1")
    ws["A1"] = "5-DIMENSION RUBRIC, OBSERVABLE EVIDENCE ANCHORS & 24-PRACTICE TAXONOMY (v2.0)"
    ws["A1"].font = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    ws["A1"].fill = navy
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:H2")
    ws["A2"] = TRADEMARK_NOTICE_SHORT
    ws["A2"].font = Font(name="Arial", size=8, italic=True, color="CBD5E1")
    ws["A2"].fill = navy
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    headers = ["Dimension", "Purpose", "0 - Absent", "1 - Initial", "2 - Defined", "3 - Managed", "4 - Optimizing", "Notes"]
    widths = [24, 34, 24, 24, 24, 26, 28, 28]
    ws.row_dimensions[4].height = 24
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        c = ws.cell(row=4, column=idx, value=h)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.fill = hdr_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
        ws.column_dimensions[get_column_letter(idx)].width = w

    for r_i, dim_name in enumerate(ITSM_DIMENSIONS, start=5):
        d = ITSM_DIMENSION_DEFINITIONS[dim_name]
        ws.row_dimensions[r_i].height = 42
        vals = [dim_name, d["purpose"], d["0"], d["1"], d["2"], d["3"], d["4"], "Score 0-4 per practice cohort"]
        for c_i, val in enumerate(vals, start=1):
            cell = ws.cell(row=r_i, column=c_i, value=val)
            cell.font = Font(name="Arial", size=9, bold=(c_i == 1))
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            cell.border = border

    # Section 2: Observable Evidence Criteria per Maturity Level (Item 10)
    ws.merge_cells("A11:H11")
    ws["A11"] = "MATURITY LEVEL OBSERVABLE EVIDENCE GUIDANCE (OBJECTIVE SCORING ANCHORS)"
    ws["A11"].font = Font(name="Arial", size=11, bold=True, color="0F172A")
    ws["A11"].fill = sub_fill
    ws.row_dimensions[11].height = 24

    ev_hdrs = ["Maturity Level", "Score", "Summary Characterization", "Observable Evidence Criteria (Verify Before Assigning Level)"]
    ws.row_dimensions[12].height = 22
    ws.cell(row=12, column=1, value=ev_hdrs[0]).fill = hdr_fill
    ws.cell(row=12, column=2, value=ev_hdrs[1]).fill = hdr_fill
    ws.merge_cells("C12:D12")
    ws.cell(row=12, column=3, value=ev_hdrs[2]).fill = hdr_fill
    ws.merge_cells("E12:H12")
    ws.cell(row=12, column=5, value=ev_hdrs[3]).fill = hdr_fill
    for ci in range(1, 9):
        c = ws.cell(row=12, column=ci)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border

    ev_r = 13
    for lvl_name, lvl_spec in MATURITY_OBSERVABLE_EVIDENCE.items():
        ws.row_dimensions[ev_r].height = 46
        ws.cell(row=ev_r, column=1, value=lvl_name).font = Font(name="Arial", size=9, bold=True)
        ws.cell(row=ev_r, column=2, value=lvl_spec["score"]).alignment = Alignment(horizontal="center", vertical="center")
        ws.merge_cells(f"C{ev_r}:D{ev_r}")
        ws.cell(row=ev_r, column=3, value=lvl_spec["summary"])
        ws.merge_cells(f"E{ev_r}:H{ev_r}")
        ws.cell(row=ev_r, column=5, value="; ".join(f"• {c}" for c in lvl_spec["observable_criteria"]))
        for ci in range(1, 9):
            cell = ws.cell(row=ev_r, column=ci)
            if ci != 1:
                cell.font = Font(name="Arial", size=8.5)
            if ci != 2:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            cell.border = border
        ev_r += 1

    # Section 3: 24-Practice Taxonomy Table with Explicit Benchmark Attribution (Item 3)
    p_banner_r = ev_r + 1
    ws.merge_cells(f"A{p_banner_r}:H{p_banner_r}")
    ws[f"A{p_banner_r}"] = "VENDOR-NEUTRAL 24-PRACTICE SERVICE MANAGEMENT TAXONOMY (4 DOMAINS x 6 PRACTICES)"
    ws[f"A{p_banner_r}"].font = Font(name="Arial", size=11, bold=True, color="0F172A")
    ws[f"A{p_banner_r}"].fill = sub_fill
    ws.row_dimensions[p_banner_r].height = 24

    p_hdr_r = p_banner_r + 1
    p_hdrs = ["Practice ID", "Practice Name", "Domain", "Lifecycle Stage", "Default Weight", "Benchmark (1-5)", "Benchmark Source", "Description & Weighting Guidance"]
    ws.row_dimensions[p_hdr_r].height = 22
    for c_i, h in enumerate(p_hdrs, start=1):
        c = ws.cell(row=p_hdr_r, column=c_i, value=h)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.fill = hdr_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border

    for idx, p in enumerate(ITSM_PRACTICES, start=p_hdr_r + 1):
        ws.row_dimensions[idx].height = 30
        vals = [
            p.id,
            p.name,
            DOMAIN_DISPLAY_NAMES[p.domain_key],
            p.lifecycle_stage,
            round(p.default_weight / 100.0, 4),
            p.industry_benchmark,
            p.benchmark_source,
            f"{p.description} ({p.weighting_guidance})",
        ]
        for c_i, v in enumerate(vals, start=1):
            c = ws.cell(row=idx, column=c_i, value=v)
            c.font = Font(name="Arial", size=9, bold=(c_i in (1, 2, 4)))
            c.alignment = Alignment(horizontal="center" if c_i in (1, 4, 5, 6) else "left", vertical="center", wrap_text=True)
            c.border = border
            if c_i == 5:
                c.number_format = "0.0%"

    # Section 4: Formal Maturity Assessment Methodology (Item 6) & Anti-Double-Counting Governance (Item 2)
    meth_r = p_hdr_r + len(ITSM_PRACTICES) + 2
    ws.merge_cells(f"A{meth_r}:H{meth_r}")
    ws[f"A{meth_r}"] = "FORMAL MATURITY ASSESSMENT METHODOLOGY (SCORE SOURCES & ANTI-DOUBLE-COUNTING GOVERNANCE)"
    ws[f"A{meth_r}"].font = Font(name="Arial", size=11, bold=True, color="0F172A")
    ws[f"A{meth_r}"].fill = sub_fill
    ws.row_dimensions[meth_r].height = 24

    ms_hdr = meth_r + 1
    ws.row_dimensions[ms_hdr].height = 22
    ws.merge_cells(f"A{ms_hdr}:C{ms_hdr}")
    ws.cell(row=ms_hdr, column=1, value="Score Source").fill = hdr_fill
    ws.cell(row=ms_hdr, column=4, value="Weight (%)").fill = hdr_fill
    ws.merge_cells(f"E{ms_hdr}:H{ms_hdr}")
    ws.cell(row=ms_hdr, column=5, value="Evidence & Calibration Description").fill = hdr_fill
    for ci in range(1, 9):
        c = ws.cell(row=ms_hdr, column=ci)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border

    cur_r = ms_hdr + 1
    for src in DEFAULT_SCORING_METHODOLOGY["score_sources"]:
        ws.row_dimensions[cur_r].height = 24
        ws.merge_cells(f"A{cur_r}:C{cur_r}")
        ws.merge_cells(f"E{cur_r}:H{cur_r}")
        ws.cell(row=cur_r, column=1, value=src["source"]).font = Font(name="Arial", size=9, bold=True)
        c_wt = ws.cell(row=cur_r, column=4, value=src["weight_pct"] / 100.0)
        c_wt.number_format = "0%"
        c_wt.alignment = Alignment(horizontal="center", vertical="center")
        c_wt.font = Font(name="Arial", size=9, bold=True)
        ws.cell(row=cur_r, column=5, value=src["description"]).font = Font(name="Arial", size=8.5)
        for ci in range(1, 9):
            ws.cell(row=cur_r, column=ci).border = border
            if ci in (1, 5):
                ws.cell(row=cur_r, column=ci).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        cur_r += 1

    cur_r += 1
    ws.row_dimensions[cur_r].height = 22
    ws.merge_cells(f"A{cur_r}:B{cur_r}")
    ws.cell(row=cur_r, column=1, value="Input Classification (Anti-Double-Counting)").fill = hdr_fill
    ws.cell(row=cur_r, column=3, value="Scored?").fill = hdr_fill
    ws.merge_cells(f"D{cur_r}:E{cur_r}")
    ws.cell(row=cur_r, column=4, value="Included Elements").fill = hdr_fill
    ws.merge_cells(f"F{cur_r}:H{cur_r}")
    ws.cell(row=cur_r, column=6, value="Scoring Governance Rule").fill = hdr_fill
    for ci in range(1, 9):
        c = ws.cell(row=cur_r, column=ci)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
    cur_r += 1
    for role in SCORING_INPUT_ROLES:
        ws.row_dimensions[cur_r].height = 34
        ws.merge_cells(f"A{cur_r}:B{cur_r}")
        ws.merge_cells(f"D{cur_r}:E{cur_r}")
        ws.merge_cells(f"F{cur_r}:H{cur_r}")
        ws.cell(row=cur_r, column=1, value=role["category"]).font = Font(name="Arial", size=8.5, bold=True)
        c_sc = ws.cell(row=cur_r, column=3, value="YES (100%)" if role["contributes_to_maturity_score"] else "NO (0%)")
        c_sc.alignment = Alignment(horizontal="center", vertical="center")
        c_sc.font = Font(name="Arial", size=8.5, bold=True)
        ws.cell(row=cur_r, column=4, value=role["elements"]).font = Font(name="Arial", size=8.5)
        ws.cell(row=cur_r, column=6, value=role["governance_rule"]).font = Font(name="Arial", size=8.5)
        for ci in range(1, 9):
            ws.cell(row=cur_r, column=ci).border = border
            if ci in (1, 4, 6):
                ws.cell(row=cur_r, column=ci).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        cur_r += 1


STAKEHOLDER_INTERVIEW_TOPICS: List[Dict[str, str]] = [
    {
        "id": "SI-01",
        "topic": "Executive Sponsorship & Visible Leadership",
        "stakeholder_role": "CIO / VP IT Operations / Business Sponsor",
        "question": "Does executive leadership actively sponsor service management outcomes, fund continual improvement, and hold leaders accountable for service quality?",
    },
    {
        "id": "SI-02",
        "topic": "Business Perception & Trust in IT Service Delivery",
        "stakeholder_role": "Business Unit Leaders / Product Owners",
        "question": "Do business stakeholders perceive IT service delivery as transparent, reliable, and aligned to business outcomes rather than a slow ticket queue?",
    },
    {
        "id": "SI-03",
        "topic": "Service Owner Engagement & Decision Authority",
        "stakeholder_role": "Service Owners / Application Managers",
        "question": "Are named Service Owners actively engaged in monthly KPI/XLA reviews, backlog prioritization, and operational readiness sign-offs?",
    },
    {
        "id": "SI-04",
        "topic": "Cross-Team Collaboration (Service Desk, Ops, SRE, DevOps & SecOps)",
        "stakeholder_role": "L1/L2 Leads, SREs, Platform & Security Leads",
        "question": "Do support, infrastructure, product engineering, and security teams collaborate seamlessly during incidents and changes without finger-pointing?",
    },
    {
        "id": "SI-05",
        "topic": "Cultural Adoption, Blameless Learning & Change Readiness",
        "stakeholder_role": "ITSM CoE / Practitioners / Support Staff",
        "question": "Does the organization foster blameless post-incident reviews, knowledge sharing (KCS), and sustained cultural adoption of new practices?",
    },
]


def _create_stakeholder_interviews_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]],
    *,
    blank_template: bool,
) -> None:
    """Creates Tab 7: Stakeholder & Cultural Interviews (Item 11)."""
    raw_si = (data or {}).get("stakeholder_interviews") if isinstance((data or {}).get("stakeholder_interviews"), list) else []
    by_id = {str(r.get("id") or "").strip(): r for r in raw_si if isinstance(r, dict)}
    by_topic = {str(r.get("topic") or "").strip().lower(): r for r in raw_si if isinstance(r, dict)}

    ws = wb.create_sheet(title="Stakeholder Interviews")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "0F766E"

    navy = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:H1")
    ws["A1"] = "STAKEHOLDER & CULTURAL ADOPTION INTERVIEW ASSESSMENT"
    ws["A1"].font = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    ws["A1"].fill = navy
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:H2")
    ws["A2"] = f"{TRADEMARK_NOTICE_SHORT} | Captures cultural, leadership & cross-team adoption signals beyond ticket metrics"
    ws["A2"].font = Font(name="Arial", size=8, italic=True, color="CBD5E1")
    ws["A2"].fill = navy
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    headers = [
        ("ID", 10), ("Interview Theme", 30), ("Target Stakeholder Role", 28),
        ("Guiding Interview Question", 44), ("Assessed Maturity (Fill In)", 18),
        ("Confidence", 14), ("Key Themes / Verbatim Observations", 44), ("Interviewee / Evidence Source", 28),
    ]
    ws.row_dimensions[4].height = 26
    for idx, (h, w) in enumerate(headers, start=1):
        c = ws.cell(row=4, column=idx, value=h)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.fill = hdr_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
        ws.column_dimensions[get_column_letter(idx)].width = w

    start_r = 5
    for offset, spec in enumerate(STAKEHOLDER_INTERVIEW_TOPICS):
        r = start_r + offset
        ws.row_dimensions[r].height = 44
        rec = {} if blank_template else (by_id.get(spec["id"]) or by_topic.get(spec["topic"].lower()) or {})
        ws.cell(row=r, column=1, value=spec["id"]).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=r, column=1).font = Font(name="Arial", size=9, bold=True)
        ws.cell(row=r, column=2, value=spec["topic"]).font = Font(name="Arial", size=9, bold=True)
        ws.cell(row=r, column=3, value=str(rec.get("stakeholder_role") or spec["stakeholder_role"]))
        ws.cell(row=r, column=4, value=spec["question"])

        c_mat = ws.cell(row=r, column=5, value=str(rec.get("maturity") or "").strip() or None)
        c_mat.fill = input_fill
        c_mat.font = Font(name="Arial", size=9, bold=True, color="1E3A8A")
        c_mat.alignment = Alignment(horizontal="center", vertical="center")

        c_conf = ws.cell(row=r, column=6, value=str(rec.get("confidence") or ("" if blank_template else "Medium")).strip() or None)
        c_conf.fill = input_fill
        c_conf.alignment = Alignment(horizontal="center", vertical="center")

        c_obs = ws.cell(row=r, column=7, value=str(rec.get("observations") or rec.get("notes") or "").strip() or None)
        c_obs.fill = input_fill
        c_ev = ws.cell(row=r, column=8, value=str(rec.get("evidence_source") or "").strip() or None)
        c_ev.fill = input_fill

        for ci in range(1, 9):
            cell = ws.cell(row=r, column=ci)
            cell.border = border
            if ci in (2, 3, 4, 7, 8):
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                if ci not in (1, 2, 5):
                    cell.font = Font(name="Arial", size=8.5)

    end_r = start_r + len(STAKEHOLDER_INTERVIEW_TOPICS) - 1
    dv_mat = DataValidation(type="list", formula1='"Initial,Developing,Defined,Managed,Optimizing,N/A"', allow_blank=True)
    ws.add_data_validation(dv_mat)
    dv_mat.add(f"E{start_r}:E{end_r}")

    dv_conf = DataValidation(type="list", formula1='"High,Medium,Low,Assumed,N/A"', allow_blank=True)
    ws.add_data_validation(dv_conf)
    dv_conf.add(f"F{start_r}:F{end_r}")
    _apply_maturity_conditional_formatting(ws, f"E{start_r}:E{end_r}")


def _create_5_dimension_assessment_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]],
    *,
    blank_template: bool,
) -> Optional[Dict[str, int]]:
    raw_records = (data or {}).get("dimension_assessments") if isinstance((data or {}).get("dimension_assessments"), list) else []
    records = [r for r in raw_records if isinstance(r, dict) and has_captured_value(r)]
    if not blank_template and not records:
        return None

    ws = wb.create_sheet(title="5-Dimension Assessment")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "0369A1"

    navy = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:T1")
    ws["A1"] = "5-DIMENSION SERVICE MANAGEMENT PRACTICE ASSESSMENT (0-4 PER DIMENSION | DERIVES 1.0-4.8 PRACTICE MATURITY)"
    ws["A1"].font = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    ws["A1"].fill = navy
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:T2")
    ws["A2"] = f"{TRADEMARK_NOTICE_SHORT} | Primary Practice Maturity Scoring Engine (Governance + Process + People + Automation + Metrics)"
    ws["A2"].font = Font(name="Arial", size=8, italic=True, color="CBD5E1")
    ws["A2"].fill = navy
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    headers = [
        ("Date", 12), ("Target Group", 24), ("Practice Scope", 34),
        ("Governance (T)", 13), ("Process (T)", 12), ("People (T)", 12), ("Automation (T)", 14), ("Metrics (T)", 12),
        ("Governance (C)", 13), ("Process (C)", 12), ("People (C)", 12), ("Automation (C)", 14), ("Metrics (C)", 12),
        ("Current Score (0-20)", 16), ("Target Score (0-20)", 16), ("Gap (C-T)", 12),
        ("Derived Maturity (1-4.8)", 16), ("Current Level", 14), ("Target Level", 14), ("Notes / Evidence", 36),
    ]
    ws.row_dimensions[4].height = 26
    for idx, (h, w) in enumerate(headers, start=1):
        c = ws.cell(row=4, column=idx, value=h)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.fill = hdr_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
        ws.column_dimensions[get_column_letter(idx)].width = w

    start_row = 5
    # In blank template mode, pre-populate all 24 canonical practices so every practice can be scored across all 5 dimensions
    if blank_template and not records:
        records = [{"practice": p.name, "target_group": "ITSM Process Owners / CoE"} for p in ITSM_PRACTICES]
    row_count = max(len(ITSM_PRACTICES), len(records)) if blank_template else len(records)
    end_row = start_row + row_count - 1

    meta = (data or {}).get("document_metadata") if isinstance((data or {}).get("document_metadata"), dict) else {}
    default_date = "" if blank_template else str(meta.get("assessment_date") or "").strip()

    for offset in range(row_count):
        r = start_row + offset
        ws.row_dimensions[r].height = 24
        rec = records[offset] if offset < len(records) else {}
        c_nested = rec.get("current_dimensions") if isinstance(rec.get("current_dimensions"), dict) else {}
        t_nested = rec.get("target_dimensions") if isinstance(rec.get("target_dimensions"), dict) else {}

        vals = [
            rec.get("date") or (default_date if rec else ""),
            rec.get("target_group") or "",
            rec.get("practice") or "",
            rec.get("governance_target") if rec.get("governance_target") is not None else t_nested.get("governance"),
            rec.get("process_target") if rec.get("process_target") is not None else t_nested.get("process"),
            rec.get("people_target") if rec.get("people_target") is not None else t_nested.get("people"),
            rec.get("automation_target") if rec.get("automation_target") is not None else t_nested.get("automation"),
            rec.get("metrics_target") if rec.get("metrics_target") is not None else t_nested.get("metrics"),
            rec.get("governance_current") if rec.get("governance_current") is not None else c_nested.get("governance"),
            rec.get("process_current") if rec.get("process_current") is not None else c_nested.get("process"),
            rec.get("people_current") if rec.get("people_current") is not None else c_nested.get("people"),
            rec.get("automation_current") if rec.get("automation_current") is not None else c_nested.get("automation"),
            rec.get("metrics_current") if rec.get("metrics_current") is not None else c_nested.get("metrics"),
        ]
        for c_i, val in enumerate(vals, start=1):
            cell = ws.cell(row=r, column=c_i, value=val if val != "" else None)
            cell.font = Font(name="Arial", size=9, bold=(c_i == 3))
            cell.fill = input_fill
            cell.alignment = Alignment(horizontal="center" if c_i >= 4 else "left", vertical="center", wrap_text=True)
            cell.border = border

        # Formulas: Current Score (N), Target Score (O), Gap (P), Derived Maturity 1.0-4.8 (Q), Current Level (R), Target Level (S)
        ws.cell(row=r, column=14, value=f'=IF(COUNT(I{r}:M{r})>0,SUM(I{r}:M{r}),"")').border = border
        ws.cell(row=r, column=15, value=f'=IF(COUNT(D{r}:H{r})>0,SUM(D{r}:H{r}),"")').border = border
        ws.cell(row=r, column=16, value=f'=IF(AND(ISNUMBER(N{r}),ISNUMBER(O{r})),N{r}-O{r},"")').border = border
        c_dm = ws.cell(row=r, column=17, value=f'=IF(COUNT(I{r}:M{r})>0,ROUND(1+(SUM(I{r}:M{r})/(COUNT(I{r}:M{r})*4))*3.8,2),"")')
        c_dm.border = border
        c_dm.number_format = "0.00"
        ws.cell(
            row=r, column=18,
            value=f'=IF(ISNUMBER(Q{r}),IF(Q{r}>=4.4,"Optimizing",IF(Q{r}>=3.6,"Managed",IF(Q{r}>=2.6,"Defined",IF(Q{r}>=1.6,"Developing","Initial")))),"")',
        ).border = border
        ws.cell(
            row=r, column=19,
            value=f'=IF(COUNT(D{r}:H{r})>0,IF(ROUND(1+(SUM(D{r}:H{r})/(COUNT(D{r}:H{r})*4))*3.8,2)>=4.4,"Optimizing",IF(ROUND(1+(SUM(D{r}:H{r})/(COUNT(D{r}:H{r})*4))*3.8,2)>=3.6,"Managed",IF(ROUND(1+(SUM(D{r}:H{r})/(COUNT(D{r}:H{r})*4))*3.8,2)>=2.6,"Defined",IF(ROUND(1+(SUM(D{r}:H{r})/(COUNT(D{r}:H{r})*4))*3.8,2)>=1.6,"Developing","Initial")))),"")',
        ).border = border
        c_notes = ws.cell(row=r, column=20, value=str(rec.get("notes") or rec.get("comments") or "").strip() or None)
        c_notes.border = border
        c_notes.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        for col_f in (14, 15, 16, 17, 18, 19):
            ws.cell(row=r, column=col_f).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=r, column=col_f).font = Font(name="Arial", size=9, bold=True)

    summary_row = end_row + 1
    ws.row_dimensions[summary_row].height = 24
    amber = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    ws.cell(row=summary_row, column=1, value="AVG").font = Font(name="Arial", size=9, bold=True)
    ws.cell(row=summary_row, column=3, value="Average Across Assessed Practices").font = Font(name="Arial", size=9, bold=True)
    for col_avg in range(4, 18):
        cl = get_column_letter(col_avg)
        c = ws.cell(row=summary_row, column=col_avg, value=f'=IF(COUNT({cl}{start_row}:{cl}{end_row})>0,AVERAGE({cl}{start_row}:{cl}{end_row}),"")')
        c.font = Font(name="Arial", size=9, bold=True)
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.number_format = "0.00" if col_avg == 17 else "0.0"
    for col_all in range(1, 21):
        ws.cell(row=summary_row, column=col_all).fill = amber
        ws.cell(row=summary_row, column=col_all).border = border

    # Dropdowns for scores 0-4 and Target Groups
    dv_num = DataValidation(type="list", formula1='"0,1,2,3,4"', allow_blank=True)
    ws.add_data_validation(dv_num)
    dv_num.add(f"D{start_row}:M{end_row}")

    dv_grp = DataValidation(type="list", formula1=f'"{",".join(ITSM_TARGET_GROUPS)}"', allow_blank=True)
    ws.add_data_validation(dv_grp)
    dv_grp.add(f"B{start_row}:B{end_row}")

    _apply_maturity_conditional_formatting(ws, f"R{start_row}:S{end_row}")
    return {"start_row": start_row, "end_row": end_row, "summary_row": summary_row, "row_count": row_count}


def _create_scorecard_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]],
    *,
    blank_template: bool,
    captured_cell_map: Dict[Tuple[str, str], str],
) -> Optional[Dict[str, Any]]:
    # Strictly Capability Maturity questions only (Operational KPIs tracked separately below!)
    domain_specs = [
        {
            "id": "SMM-001",
            "name": SCORECARD_AREA_BY_ID["SMM-001"].label,
            "phase": SCORECARD_AREA_BY_ID["SMM-001"].phase,
            "item_refs": [("Service Ops & Response", iid) for iid in ("SO-04", "SO-05", "SO-06", "SO-07", "SO-01", "SO-02", "SO-08")],
            "domain_keys": ["incident_and_event_ops"],
        },
        {
            "id": "SMM-002",
            "name": SCORECARD_AREA_BY_ID["SMM-002"].label,
            "phase": SCORECARD_AREA_BY_ID["SMM-002"].phase,
            "item_refs": (
                [("Service Ops & Response", iid) for iid in ("SO-17", "SO-14", "SO-15", "SO-19")]
                + [("Transition, Change & CMDB", iid) for iid in ("TC-07", "TC-08")]
            ),
            "domain_keys": ["service_desk_and_experience"],
        },
        {
            "id": "SMM-003",
            "name": SCORECARD_AREA_BY_ID["SMM-003"].label,
            "phase": SCORECARD_AREA_BY_ID["SMM-003"].phase,
            "item_refs": (
                [("Service Ops & Response", iid) for iid in ("SO-09", "SO-11")]
                + [("Strategy & Governance", iid) for iid in ("SG-03", "SG-04", "SG-05", "SG-06")]
            ),
            "domain_keys": ["problem_and_improvement"],
        },
        {
            "id": "SMM-004",
            "name": SCORECARD_AREA_BY_ID["SMM-004"].label,
            "phase": SCORECARD_AREA_BY_ID["SMM-004"].phase,
            "item_refs": [("Transition, Change & CMDB", iid) for iid in ("TC-03", "TC-09", "TC-10", "TC-14", "TC-15", "TC-04")],
            "domain_keys": ["change_and_release"],
        },
        {
            "id": "SMM-005",
            "name": SCORECARD_AREA_BY_ID["SMM-005"].label,
            "phase": SCORECARD_AREA_BY_ID["SMM-005"].phase,
            "item_refs": [("Transition, Change & CMDB", iid) for iid in ("TC-11", "TC-13", "TC-05", "TC-06")],
            "domain_keys": ["cmdb_and_asset_mgmt"],
        },
        {
            "id": "SMM-006",
            "name": SCORECARD_AREA_BY_ID["SMM-006"].label,
            "phase": SCORECARD_AREA_BY_ID["SMM-006"].phase,
            "item_refs": [("Assurance & Resilience", iid) for iid in ("AR-11", "AR-05", "AR-06", "AR-08", "AR-07", "AR-01", "AR-02", "AR-12", "AR-09")],
            "domain_keys": ["service_levels_and_resilience"],
        },
        {
            "id": "SMM-007",
            "name": SCORECARD_AREA_BY_ID["SMM-007"].label,
            "phase": SCORECARD_AREA_BY_ID["SMM-007"].phase,
            "item_refs": [("Strategy & Governance", iid) for iid in ("SG-14", "SG-08", "SG-10", "SG-01", "SG-12", "SG-15", "SG-13", "SG-09", "SG-11", "SG-02")],
            "domain_keys": ["service_strategy_and_portfolio"],
        },
        {
            "id": "SMM-008",
            "name": SCORECARD_AREA_BY_ID["SMM-008"].label,
            "phase": SCORECARD_AREA_BY_ID["SMM-008"].phase,
            "item_refs": [("Assurance & Resilience", iid) for iid in ("AR-13", "AR-14", "AR-03", "AR-04")],
            "domain_keys": ["supplier_and_security_ops"],
        },
    ]

    norm_domains = normalize_captured_domains(data)
    active_specs: List[Dict[str, Any]] = []

    for spec in domain_specs:
        cells_by_tab: Dict[str, List[str]] = {}
        for tab_title, iid in spec["item_refs"]:
            if (tab_title, iid) in captured_cell_map:
                cells_by_tab.setdefault(tab_title, []).append(captured_cell_map[(tab_title, iid)])
        resolved_ranges: List[str] = []
        for tab_title, cells in cells_by_tab.items():
            resolved_ranges.extend(_coalesce_maturity_ranges(tab_title, cells))
        direct_mat = None
        for dk in spec["domain_keys"]:
            dval = norm_domains.get(dk)
            if isinstance(dval, dict) and str(dval.get("maturity") or "").strip() in MATURITY_SCORE_MAP:
                direct_mat = str(dval["maturity"]).strip()
                break
        if blank_template or resolved_ranges or direct_mat:
            active_specs.append({**spec, "resolved_ranges": resolved_ranges, "direct_maturity": direct_mat})

    if not active_specs:
        return None

    ws = wb.create_sheet(title="Maturity Scorecard & Grading")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "0F172A"

    resolved_w = resolve_weights(data)
    sc_weights = resolved_w["scorecard_area_weights"]

    navy = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    blue_hdr = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    light_slate = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    amber = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    start_row = 10
    end_row = start_row + len(active_specs) - 1
    summary_row = end_row + 1

    ws.merge_cells("A1:K1")
    ws["A1"] = "IT SERVICE MANAGEMENT MATURITY SCORECARD & GAP ANALYSIS"
    ws["A1"].font = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    ws["A1"].fill = navy
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:K2")
    ws["A2"] = f"{TRADEMARK_NOTICE_SHORT} | Multi-Question Averaged Scoring & Configurable Weights"
    ws["A2"].font = Font(name="Arial", size=8, italic=True, color="CBD5E1")
    ws["A2"].fill = navy
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    # Executive KPI Cards
    kpi_cards = [
        ("A4:C4", "A5:C5", "OVERALL ITSM MATURITY",
         f'=IF(ISNUMBER(E{summary_row}),IF(E{summary_row}>=4.4,"Optimizing",IF(E{summary_row}>=3.6,"Managed",IF(E{summary_row}>=2.6,"Defined",IF(E{summary_row}>=1.6,"Developing","Initial")))),"Not Assessed")', None),
        ("D4:F4", "D5:F5", "WEIGHTED COMPOSITE SCORE (1.0 - 5.0)", f"=E{summary_row}", "0.00"),
        ("G4:I4", "G5:I5", "TARGET MATURITY LEVEL",
         '=IF(A5="Not Assessed","Not Assessed",IF(A5="Optimizing","Optimizing (Sustain & Innovate)","Managed / Optimizing Transition"))', None),
        ("J4:K4", "J5:K5", "TOTAL CONFIGURED WEIGHT", f"=I{summary_row}", "0.0%"),
    ]
    for top_rng, bot_rng, lbl, formula, num_fmt in kpi_cards:
        ws.merge_cells(top_rng)
        ws.merge_cells(bot_rng)
        top_c = ws[top_rng.split(":")[0]]
        bot_c = ws[bot_rng.split(":")[0]]
        top_c.value = lbl
        top_c.font = Font(name="Arial", size=9, bold=True, color="475569")
        top_c.fill = light_slate
        top_c.alignment = Alignment(horizontal="center", vertical="center")
        bot_c.value = formula
        bot_c.font = Font(name="Arial", size=14, bold=True, color="1E3A8A")
        bot_c.fill = light_slate
        bot_c.alignment = Alignment(horizontal="center", vertical="center")
        if num_fmt:
            bot_c.number_format = num_fmt

    for r in (4, 5):
        ws.row_dimensions[r].height = 22
        for c in range(1, 12):
            ws.cell(row=r, column=c).border = border

    headers = [
        ("ID", 11), ("Service Management Area", 36), ("Lifecycle Phase", 14),
        ("Current Maturity", 16), ("Score (1-5)", 13), ("Grading Status", 24),
        ("Observed Findings / Strengths", 38), ("Priority Actions", 42),
        ("Weight (%) [Edit]", 15), ("Effective Weight (%)", 16), ("Weighted Score", 15),
    ]
    ws.row_dimensions[9].height = 26
    for idx, (h, w) in enumerate(headers, start=1):
        c = ws.cell(row=9, column=idx, value=h)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.fill = blue_hdr
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
        ws.column_dimensions[get_column_letter(idx)].width = w

    cap_rows: Dict[str, int] = {}
    for idx, spec in enumerate(active_specs, start=start_row):
        cap_rows[spec["id"]] = idx
        ws.row_dimensions[idx].height = 34
        ws.cell(row=idx, column=1, value=spec["id"]).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=2, value=spec["name"]).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.cell(row=idx, column=3, value=spec["phase"]).alignment = Alignment(horizontal="center", vertical="center")

        if spec["resolved_ranges"]:
            formula_score = _build_scorecard_average_formula(spec["resolved_ranges"])
            formula_mat = (
                f'=IF(ISNUMBER(E{idx}),IF(E{idx}>=4.4,"Optimizing",'
                f'IF(E{idx}>=3.6,"Managed",IF(E{idx}>=2.6,"Defined",'
                f'IF(E{idx}>=1.6,"Developing","Initial")))),"")'
            )
        else:
            formula_mat = spec["direct_maturity"] or ""
            formula_score = (
                f'=IF(D{idx}="Optimizing",4.8,IF(D{idx}="Managed",4.0,'
                f'IF(D{idx}="Defined",3.0,IF(D{idx}="Developing",2.0,IF(D{idx}="Initial",1.0,"")))))'
            )

        c4 = ws.cell(row=idx, column=4, value=formula_mat)
        c4.font = Font(name="Arial", size=9, bold=True)
        c4.alignment = Alignment(horizontal="center", vertical="center")

        c5 = ws.cell(row=idx, column=5, value=formula_score)
        c5.font = Font(name="Arial", size=9, bold=True)
        c5.alignment = Alignment(horizontal="center", vertical="center")
        c5.number_format = "0.00"

        c6 = ws.cell(
            row=idx, column=6,
            value=f'=IF(OR(D{idx}="Optimizing",D{idx}="Managed"),"STRONG (Target/Leading)",IF(D{idx}="Defined","PROGRESSING (Standardized)",IF(OR(D{idx}="Developing",D{idx}="Initial"),"PRIORITY GAP (Action Needed)","NOT ASSESSED")))',
        )
        c6.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        findings_txt = "" if blank_template else "; ".join(
            str(norm_domains[dk].get("findings")).strip()
            for dk in spec["domain_keys"]
            if dk in norm_domains and has_captured_value(norm_domains[dk].get("findings"))
        )
        recs_txt = "" if blank_template else "; ".join(
            str(norm_domains[dk].get("recommendations")).strip()
            for dk in spec["domain_keys"]
            if dk in norm_domains and has_captured_value(norm_domains[dk].get("recommendations"))
        )
        ws.cell(row=idx, column=7, value=findings_txt).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.cell(row=idx, column=8, value=recs_txt).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        w_pct = float(sc_weights.get(spec["id"], DEFAULT_SCORECARD_AREA_WEIGHTS.get(spec["id"], 12.5)))
        c9 = ws.cell(row=idx, column=9, value=round(w_pct / 100.0, 4))
        c9.fill = input_fill
        c9.font = Font(name="Arial", size=9, bold=True, color="1E3A8A")
        c9.alignment = Alignment(horizontal="center", vertical="center")
        c9.number_format = "0.0%"

        c10 = ws.cell(row=idx, column=10, value=f"=IF(SUM($I${start_row}:$I${end_row})>0,I{idx}/SUM($I${start_row}:$I${end_row}),0)")
        c10.alignment = Alignment(horizontal="center", vertical="center")
        c10.number_format = "0.0%"

        c11 = ws.cell(row=idx, column=11, value=f"=IF(ISNUMBER(E{idx}),E{idx}*J{idx},0)")
        c11.font = Font(name="Arial", size=9, bold=True)
        c11.alignment = Alignment(horizontal="center", vertical="center")
        c11.number_format = "0.00"

        for col_all in range(1, 12):
            ws.cell(row=idx, column=col_all).border = border
            if col_all in (1, 2):
                ws.cell(row=idx, column=col_all).font = Font(name="Arial", size=9, bold=True)

    # Summary row
    ws.row_dimensions[summary_row].height = 26
    ws.cell(row=summary_row, column=1, value="COMPOSITE")
    ws.cell(row=summary_row, column=2, value="Weighted Service Management Composite Score")
    ws.cell(row=summary_row, column=3, value="Overall")
    ws.cell(
        row=summary_row, column=4,
        value=f'=IF(ISNUMBER(E{summary_row}),IF(E{summary_row}>=4.4,"Optimizing",IF(E{summary_row}>=3.6,"Managed",IF(E{summary_row}>=2.6,"Defined",IF(E{summary_row}>=1.6,"Developing","Initial")))),"")',
    )
    c_tot_s = ws.cell(
        row=summary_row, column=5,
        value=f'=IF(SUMIF(E{start_row}:E{end_row},">0",J{start_row}:J{end_row})>0,SUM(K{start_row}:K{end_row})/SUMIF(E{start_row}:E{end_row},">0",J{start_row}:J{end_row}),"")',
    )
    c_tot_s.number_format = "0.00"
    ws.cell(row=summary_row, column=9, value=f"=SUM(I{start_row}:I{end_row})").number_format = "0.0%"
    ws.cell(row=summary_row, column=10, value=f"=SUM(J{start_row}:J{end_row})").number_format = "0.0%"
    ws.cell(row=summary_row, column=11, value=f"=SUM(K{start_row}:K{end_row})").number_format = "0.00"
    for col_all in range(1, 12):
        cell = ws.cell(row=summary_row, column=col_all)
        cell.fill = amber
        cell.font = Font(name="Arial", size=9, bold=True)
        cell.border = border
        if col_all not in (2, 7, 8):
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # Data validation on editable weights (0-1)
    dv_w = DataValidation(type="decimal", operator="between", formula1="0", formula2="1", allow_blank=False)
    ws.add_data_validation(dv_w)
    dv_w.add(f"I{start_row}:I{end_row}")

    # Maturity dropdown ONLY on manual/direct rows
    manual_rows = [start_row + i for i, sp in enumerate(active_specs) if not sp.get("resolved_ranges")]
    if manual_rows:
        dv_mat = DataValidation(type="list", formula1='"Initial,Developing,Defined,Managed,Optimizing,N/A"', allow_blank=True)
        ws.add_data_validation(dv_mat)
        for mr in manual_rows:
            dv_mat.add(f"D{mr}")

    _apply_maturity_conditional_formatting(ws, f"D{start_row}:D{summary_row}")

    # Section 2 on Scorecard: Separated Operational Performance KPIs & Capability Correlation (Item 1 & Item 3)
    if not blank_template and isinstance(data, dict):
        corrs = correlate_capability_vs_performance(data)
        conf_info = compute_assessment_confidence(data)
        bmeta = resolve_benchmark_metadata(data)
        info_r = summary_row + 2
        ws.merge_cells(f"A{info_r}:K{info_r}")
        conf_str = (
            f"Overall Assessment Confidence: {conf_info['overall_confidence_pct']:.0f}% ({conf_info['overall_confidence_label']})"
            if conf_info.get("has_data") else "Overall Assessment Confidence: Pending Evidence"
        )
        ws[f"A{info_r}"] = f"{conf_str}  |  Benchmark Source: {bmeta['source']} ({bmeta['date']})"
        ws[f"A{info_r}"].font = Font(name="Arial", size=9, bold=True, color="1E3A8A")
        ws[f"A{info_r}"].fill = light_slate
        ws.row_dimensions[info_r].height = 22

        if corrs:
            kpi_hdr_r = info_r + 2
            ws.merge_cells(f"A{kpi_hdr_r}:K{kpi_hdr_r}")
            ws[f"A{kpi_hdr_r}"] = "OPERATIONAL PERFORMANCE KPIs vs. CAPABILITY MATURITY CORRELATION (SEPARATED FROM MATURITY SCORE)"
            ws[f"A{kpi_hdr_r}"].font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
            ws[f"A{kpi_hdr_r}"].fill = navy
            ws[f"A{kpi_hdr_r}"].alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[kpi_hdr_r].height = 24

            tbl_r = kpi_hdr_r + 1
            k_cols = [
                ("Practice ID", 1), ("Practice", 2), ("Capability Maturity", 4),
                ("Operational KPI", 5), ("Observed Value", 6), ("Reference Benchmark", 7),
                ("KPI Performance Tier", 8), ("Correlation Diagnostic", 9),
            ]
            ws.row_dimensions[tbl_r].height = 22
            ws.merge_cells(f"B{tbl_r}:C{tbl_r}")
            ws.merge_cells(f"I{tbl_r}:K{tbl_r}")
            for lbl, ci in k_cols:
                c = ws.cell(row=tbl_r, column=ci, value=lbl)
                c.font = Font(name="Arial", size=8.5, bold=True, color="FFFFFF")
                c.fill = blue_hdr
                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            for ci in range(1, 12):
                ws.cell(row=tbl_r, column=ci).fill = blue_hdr
                ws.cell(row=tbl_r, column=ci).border = border

            for idx_k, cr in enumerate(corrs, start=tbl_r + 1):
                ws.row_dimensions[idx_k].height = 28
                ws.merge_cells(f"B{idx_k}:C{idx_k}")
                ws.merge_cells(f"I{idx_k}:K{idx_k}")
                ws.cell(row=idx_k, column=1, value=cr["practice_id"]).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row=idx_k, column=2, value=cr["practice"])
                cap_txt = f"{cr['capability_maturity']} ({cr['capability_score']:.1f})" if cr["capability_score"] is not None else cr["capability_maturity"]
                ws.cell(row=idx_k, column=4, value=cap_txt).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row=idx_k, column=5, value=cr["kpi_label"])
                ws.cell(row=idx_k, column=6, value=cr["kpi_observed"]).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row=idx_k, column=7, value=cr["kpi_benchmark"]).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row=idx_k, column=8, value=cr["performance_tier"]).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row=idx_k, column=9, value=f"{cr['correlation_status']}: {cr['diagnostic_insight']}")
                for ci in range(1, 12):
                    cell = ws.cell(row=idx_k, column=ci)
                    cell.border = border
                    cell.font = Font(name="Arial", size=8.5, bold=(ci in (1, 8)))
                    if ci in (2, 5, 9):
                        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            _apply_maturity_conditional_formatting(ws, f"H{tbl_r + 1}:H{tbl_r + len(corrs)}")
            next_r = tbl_r + len(corrs) + 2
        else:
            next_r = info_r + 2
    else:
        next_r = summary_row + 2

    # Section 3 on Scorecard: Assessment Assumptions & Limitations (Item 3 — present on BOTH blank & populated workbooks!)
    assumptions = resolve_assumptions_and_limitations(data if isinstance(data, dict) else None)
    ws.merge_cells(f"A{next_r}:K{next_r}")
    ws[f"A{next_r}"] = "ASSESSMENT ASSUMPTIONS, LIMITATIONS & SCORING BOUNDARIES (NOT AN ISO/IEC 20000 CERTIFICATION OR SECURITY AUDIT)"
    ws[f"A{next_r}"].font = Font(name="Arial", size=9.5, bold=True, color="FFFFFF")
    ws[f"A{next_r}"].fill = navy
    ws[f"A{next_r}"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[next_r].height = 22
    ar = next_r + 1
    for cat, bullets in assumptions.items():
        ws.row_dimensions[ar].height = 26
        ws.merge_cells(f"A{ar}:B{ar}")
        ws.merge_cells(f"C{ar}:K{ar}")
        ws.cell(row=ar, column=1, value=cat).font = Font(name="Arial", size=8.5, bold=True, color="1E3A8A")
        ws.cell(row=ar, column=3, value=" • ".join(bullets)).font = Font(name="Arial", size=8.5, color="334155")
        for ci in range(1, 12):
            cell = ws.cell(row=ar, column=ci)
            cell.border = border
            cell.fill = light_slate if ci <= 2 else PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
            if ci in (1, 3):
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ar += 1

    return {
        "start_row": start_row,
        "end_row": end_row,
        "summary_row": summary_row,
        "cap_rows": cap_rows,
        "row_count": len(active_specs),
    }


def _create_practice_weights_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]],
    scorecard_meta: Optional[Dict[str, Any]],
    *,
    blank_template: bool = False,
) -> None:
    ws = wb.create_sheet(title="Practice Weights & Config")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "1D4ED8"

    resolved_w = resolve_weights(data)
    pw = resolved_w["practice_weights"]
    navy = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")
    amber = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # On partial populated assessments, include only practices belonging to covered domains
    # or explicitly assessed practices (auto-normalized to 100%, matching FinOps missing-item filtering).
    practices_to_render = list(ITSM_PRACTICES)
    if not blank_template and isinstance(data, dict):
        norm_doms = normalize_captured_domains(data)
        assessed_pids = {
            str(p.get("id") or "").strip()
            for p in (data.get("practice_assessments") or [])
            if isinstance(p, dict)
            and p.get("assessed") is not False
            and has_captured_value({k: v for k, v in p.items() if k not in ("id", "name", "practice", "domain", "assessed")})
        }
        if norm_doms or assessed_pids:
            filtered = [
                p for p in ITSM_PRACTICES
                if (p.domain_data_key in norm_doms) or (p.id in assessed_pids)
            ]
            if filtered:
                practices_to_render = filtered

    is_partial = len(practices_to_render) < len(ITSM_PRACTICES)

    ws.merge_cells("A1:G1")
    ws["A1"] = (
        f"PRACTICE PERCENTAGE WEIGHTING & INDUSTRY PROFILES ({len(practices_to_render)} ASSESSED PRACTICES | AUTO-NORMALIZED TO 100%)"
        if is_partial
        else f"PRACTICE PERCENTAGE WEIGHTING & INDUSTRY PROFILES ({len(ITSM_PRACTICES)} PRACTICES | AUTO-NORMALIZED TO 100%)"
    )
    ws["A1"].font = Font(name="Arial", size=12, bold=True, color="FFFFFF")
    ws["A1"].fill = navy
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws["A3"] = "Active Weighting Preset:"
    ws["A3"].font = Font(name="Arial", size=9, bold=True)
    ws["B3"] = resolved_w.get("preset", "enterprise_default")
    ws["B3"].fill = input_fill
    ws["B3"].font = Font(name="Arial", size=9, bold=True, color="1E3A8A")
    ws["B3"].border = border
    ws["C3"] = "Rationale:"
    ws["C3"].font = Font(name="Arial", size=9, bold=True)
    ws.merge_cells("D3:G3")
    ws["D3"] = resolved_w.get("rationale", "")
    ws["D3"].fill = input_fill
    ws["D3"].border = border

    dv_preset = DataValidation(type="list", formula1=f'"{",".join(list(WEIGHTING_PRESETS.keys()) + ["custom"])}"', allow_blank=False)
    ws.add_data_validation(dv_preset)
    dv_preset.add("B3")

    headers = [("ID", 10), ("ITSM Practice", 38), ("Service Management Domain", 32), ("Configured Weight (%)", 18), ("Effective Weight (%)", 18), ("Default (%)", 14), ("Weighting Guidance", 46)]
    ws.row_dimensions[5].height = 24
    for idx, (h, w) in enumerate(headers, start=1):
        c = ws.cell(row=5, column=idx, value=h)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.fill = hdr_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
        ws.column_dimensions[get_column_letter(idx)].width = w

    start_r = 6
    end_r = start_r + len(practices_to_render) - 1
    for i, p in enumerate(practices_to_render, start=start_r):
        ws.row_dimensions[i].height = 22
        ws.cell(row=i, column=1, value=p.id).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=i, column=2, value=p.name).font = Font(name="Arial", size=9, bold=True)
        ws.cell(row=i, column=3, value=DOMAIN_DISPLAY_NAMES[p.domain_key])
        c4 = ws.cell(row=i, column=4, value=round(float(pw.get(p.name, p.default_weight)) / 100.0, 4))
        c4.fill = input_fill
        c4.font = Font(name="Arial", size=9, bold=True, color="1E3A8A")
        c4.alignment = Alignment(horizontal="center", vertical="center")
        c4.number_format = "0.0%"
        c5 = ws.cell(row=i, column=5, value=f"=IF(SUM($D${start_r}:$D${end_r})>0,D{i}/SUM($D${start_r}:$D${end_r}),0)")
        c5.alignment = Alignment(horizontal="center", vertical="center")
        c5.number_format = "0.0%"
        c6 = ws.cell(row=i, column=6, value=round(p.default_weight / 100.0, 4))
        c6.alignment = Alignment(horizontal="center", vertical="center")
        c6.number_format = "0.0%"
        ws.cell(row=i, column=7, value=PRACTICE_WEIGHTING_GUIDANCE[p.name])
        for col_all in range(1, 8):
            ws.cell(row=i, column=col_all).border = border

    tot_r = end_r + 1
    ws.cell(row=tot_r, column=1, value="TOTAL")
    ws.cell(
        row=tot_r,
        column=2,
        value=f"Assessed Service Management Practices ({len(practices_to_render)})" if is_partial else f"All {len(ITSM_PRACTICES)} Service Management Practices",
    )
    ws.cell(row=tot_r, column=4, value=f"=SUM(D{start_r}:D{end_r})").number_format = "0.0%"
    ws.cell(row=tot_r, column=5, value=f"=SUM(E{start_r}:E{end_r})").number_format = "0.0%"
    ws.cell(row=tot_r, column=6, value=f"=SUM(F{start_r}:F{end_r})").number_format = "0.0%"
    for col_all in range(1, 8):
        c = ws.cell(row=tot_r, column=col_all)
        c.fill = amber
        c.font = Font(name="Arial", size=9, bold=True)
        c.border = border
        if col_all in (1, 4, 5, 6):
            c.alignment = Alignment(horizontal="center", vertical="center")


def _create_instructions_tab(wb: openpyxl.Workbook) -> None:
    ws = wb.create_sheet(title="Instructions & Guide")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "475569"

    navy = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:C1")
    ws["A1"] = "STEP-BY-STEP USER & IMPLEMENTATION GUIDE — ITSM MATURITY ASSESSMENT"
    ws["A1"].font = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    ws["A1"].fill = navy
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 88

    steps = [
        ("Step 1", "Cover Page & Overview (Tabs 1-2)", "Fill Cover Page metadata (Title, Organisation, Author, Version) and baseline operational metrics on 'Overview & Scope' (platform, annual ticket volume, ops spend, cost per ticket, FTEs)."),
        ("Step 2", "Complete 4 Domain Tabs (Tabs 3-6)", "Enter empirical metrics or select dropdown options in yellow Column H ('Client Metric / Value') across Strategy & Governance, Service Ops & Response, Transition/Change/CMDB, and Assurance & Resilience. Columns I-J auto-compute maturity."),
        ("Step 3", "5-Dimension Assessment (Tabs 7-8)", "Review the 0-4 dimension definitions on Tab 7 and score all in-scope practices across Governance, Process, People, Automation, and Metrics on Tab 8 (Column Q derives Practice Maturity 1.0-4.8 automatically)."),
        ("Step 4", "Scorecard, Weights & N/A Handling", f"Review live multi-question averaged domain scores on 'Maturity Scorecard & Grading' and adjust percentage weights or industry profiles on 'Practice Weights & Config'. {NA_HANDLING_GUIDANCE['scoring_rule']}"),
        ("Step 5", "Completion Time & Sizing Tiers", " | ".join(f"{et['tier']} ({et['duration']}): {et['scope_and_confidence']}" for et in ASSESSMENT_EFFORT_TIERS)),
        ("Step 6", "Visual Analytics & Import", "Inspect executive KPI cards and automated charts on the final tab, then import the completed workbook into the ITSM Maturity pipeline to generate the Word report and PowerPoint executive deck."),
        ("Legal Notice", "Framework & Trademark Notice", TRADEMARK_NOTICE_FULL),
    ]
    ws.row_dimensions[3].height = 24
    for c_i, h in enumerate(("Phase", "Topic", "Instructions & Guidance"), start=1):
        c = ws.cell(row=3, column=c_i, value=h)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.fill = hdr_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border

    for idx, (ph, top, desc) in enumerate(steps, start=4):
        ws.row_dimensions[idx].height = 44
        for c_i, val in enumerate((ph, top, desc), start=1):
            c = ws.cell(row=idx, column=c_i, value=val)
            c.font = Font(name="Arial", size=9, bold=(c_i <= 2))
            c.alignment = Alignment(horizontal="center" if c_i == 1 else "left", vertical="center", wrap_text=True)
            c.border = border


def _create_visual_analytics_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]],
    *,
    blank_template: bool,
    scorecard_meta: Optional[Dict[str, Any]],
    dim_meta: Optional[Dict[str, int]],
) -> None:
    ws = wb.create_sheet(title="Visual Analytics & Results")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "0F172A"

    navy = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    light = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:K1")
    ws["A1"] = "IT SERVICE MANAGEMENT ASSESSMENT RESULTS & VISUAL ANALYTICS"
    ws["A1"].font = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    ws["A1"].fill = navy
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:K2")
    ws["A2"] = TRADEMARK_NOTICE_SHORT
    ws["A2"].font = Font(name="Arial", size=8, italic=True, color="CBD5E1")
    ws["A2"].fill = navy
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    if scorecard_meta:
        ss = scorecard_meta["summary_row"]
        s_start = scorecard_meta["start_row"]
        s_end = scorecard_meta["end_row"]
        cards = [
            ("A4:C4", "A5:C5", "OVERALL MATURITY", f"='Maturity Scorecard & Grading'!A5"),
            ("D4:F4", "D5:F5", "WEIGHTED COMPOSITE (1-5)", f"=IF(ISNUMBER('Maturity Scorecard & Grading'!E{ss}),TEXT('Maturity Scorecard & Grading'!E{ss},\"0.00\")&\" / 5.0\",\"Not Assessed\")"),
            ("G4:I4", "G5:I5", "ASSESSED SCORECARD AREAS", f"=COUNT('Maturity Scorecard & Grading'!E{s_start}:E{s_end})&\" / {scorecard_meta['row_count']} Areas\""),
            ("J4:K4", "J5:K5", "WEIGHT TOTAL", f"=TEXT('Maturity Scorecard & Grading'!I{ss},\"0.0%\")"),
        ]
        for top_r, bot_r, lbl, val in cards:
            ws.merge_cells(top_r)
            ws.merge_cells(bot_r)
            tc = ws[top_r.split(":")[0]]
            bc = ws[bot_r.split(":")[0]]
            tc.value = lbl
            tc.font = Font(name="Arial", size=9, bold=True, color="475569")
            tc.fill = light
            tc.alignment = Alignment(horizontal="center", vertical="center")
            bc.value = val
            bc.font = Font(name="Arial", size=13, bold=True, color="1E3A8A")
            bc.fill = light
            bc.alignment = Alignment(horizontal="center", vertical="center")
        for r in (4, 5):
            ws.row_dimensions[r].height = 22
            for c in range(1, 12):
                ws.cell(row=r, column=c).border = border

        # Native Chart: Scorecard Area Maturity Scores (1.0 - 5.0)
        ws_sc = wb["Maturity Scorecard & Grading"]
        chart = BarChart()
        chart.type = "bar"
        chart.title = "Service Management Area Maturity Scores (1.0 - 5.0)"
        chart.y_axis.title = "Scorecard Area"
        chart.x_axis.title = "Maturity Score"
        chart.x_axis.scaling.min = 0
        chart.x_axis.scaling.max = 5
        data_ref = Reference(ws_sc, min_col=5, min_row=9, max_row=s_end)
        cats_ref = Reference(ws_sc, min_col=2, min_row=s_start, max_row=s_end)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.legend = None
        chart.width = 20
        chart.height = 11
        ws.add_chart(chart, "A7")

    if dim_meta and "5-Dimension Assessment" in wb.sheetnames:
        ws_dim = wb["5-Dimension Assessment"]
        c2 = BarChart()
        c2.type = "col"
        c2.title = "5-Dimension Practice Scores: Current vs. Target (0-20)"
        c2.y_axis.scaling.min = 0
        c2.y_axis.scaling.max = 20
        d_ref = Reference(ws_dim, min_col=14, max_col=15, min_row=4, max_row=dim_meta["end_row"])
        cat_ref = Reference(ws_dim, min_col=3, min_row=dim_meta["start_row"], max_row=dim_meta["end_row"])
        c2.add_data(d_ref, titles_from_data=True)
        c2.set_categories(cat_ref)
        c2.width = 20
        c2.height = 11
        ws.add_chart(c2, "A29")

    # Embed Matplotlib executive dashboard images for populated assessments
    if not blank_template and isinstance(data, dict):
        try:
            from openpyxl.drawing.image import Image as XLImage
            from process_toolkit.docgen.itsm_maturity_charts import generate_itsm_maturity_chart_bundle

            bundle = generate_itsm_maturity_chart_bundle(data)
            assessed_p_n = (bundle.get("profile") or {}).get("assessed_practice_count", len(ITSM_PRACTICES))
            dash_title = (
                f"Full {len(ITSM_PRACTICES)}-Practice Service Management Maturity Dashboard"
                if assessed_p_n >= len(ITSM_PRACTICES)
                else f"Service Management Maturity Dashboard ({assessed_p_n} Assessed Practices)"
            )
            img_specs = [
                ("executive_overview", "Executive Maturity Overview vs. Illustrative Benchmark", 52),
                ("report_dashboard" if bundle.get("report_dashboard") else "full_dashboard", dash_title, 74),
                ("weighting_model", "Scoring Methodology & Practice Weighting Model", 104),
                ("savings_by_recommendation", "Efficiency Opportunity by Recommendation (Gross, Unvalidated)", 128),
                ("dimension_radar", "5-Dimension Orthogonal Radar Dashboard", 152),
                ("roi_matrix", "Prioritized Recommendations ROI vs. Effort Matrix", 176),
            ]
            for key, title, row_anchor in img_specs:
                img_path = bundle.get(key)
                if img_path and os.path.isfile(img_path):
                    ws.cell(row=row_anchor - 1, column=1, value=title).font = Font(name="Arial", size=10, bold=True, color="0F172A")
                    xl_img = XLImage(img_path)
                    scale = min(760 / xl_img.width, 400 / xl_img.height)
                    xl_img.width, xl_img.height = int(xl_img.width * scale), int(xl_img.height * scale)
                    ws.add_image(xl_img, f"A{row_anchor}")
        except Exception as e:
            logger.debug("Skipping embedded Excel dashboard PNGs: %s", e)


# ==============================================================================
# PUBLIC EXPORT & IMPORT ENTRY POINTS
# ==============================================================================


def export_itsm_maturity_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
    blank_template: bool = False,
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
) -> str:
    """Exports the multi-tab Vendor-Neutral ITSM Maturity Assessment workbook (.xlsx)."""
    if output_path is None:
        output_path = paths.output_path(ITSM_MATURITY_XLSX_FILENAME)

    if data is None and not blank_template:
        persisted_path = paths.output_path("itsm_maturity_data.json")
        if os.path.isfile(persisted_path):
            loaded = load_master_itsm_maturity_json()
            if isinstance(loaded, dict) and (loaded.get("document_metadata") or {}).get("organization_name"):
                data = loaded
            else:
                blank_template = True
        else:
            blank_template = True

    if not blank_template and isinstance(data, dict) and (exclude_areas or include_areas):
        from .validation import prune_uncovered_itsm_maturity_areas
        data, _ = prune_uncovered_itsm_maturity_areas(
            data, exclude_areas=exclude_areas, include_areas=include_areas
        )

    if not blank_template:
        validate_itsm_maturity_critical_data(data, artifact_label="ITSM maturity spreadsheet")
        from .validation import enforce_itsm_maturity_consistency_gate
        gate = enforce_itsm_maturity_consistency_gate(
            data,
            artifact_label="ITSM maturity spreadsheet",
            strict=True,
            auto_sync=True,
        )
        data = gate["data"]

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    wb = openpyxl.Workbook()
    default_sheet = wb.active

    # Index any captured question-level evidence / evidence_quality / confidence metadata
    qr_meta_by_id: Dict[str, Dict[str, Any]] = {}
    qr_meta_by_path: Dict[str, Dict[str, Any]] = {}
    if not blank_template and isinstance(data, dict):
        for qr_entry in (data.get("questionnaire_responses") or []):
            if isinstance(qr_entry, dict):
                qid = str(qr_entry.get("id") or "").strip()
                tpath = str(qr_entry.get("target_field") or "").strip()
                if qid:
                    qr_meta_by_id[qid] = qr_entry
                if tpath:
                    qr_meta_by_path[tpath] = qr_entry

    # Index explicit area-level confidence ONLY if user actually captured `assessment_confidence.by_area`
    explicit_conf_by_area: Dict[str, Dict[str, Any]] = {}
    if not blank_template and isinstance(data, dict):
        ac_block = data.get("assessment_confidence") if isinstance(data.get("assessment_confidence"), dict) else {}
        for ca in (ac_block.get("by_area") or []):
            if isinstance(ca, dict) and has_captured_value(ca.get("area")):
                explicit_conf_by_area[str(ca["area"]).strip().lower()] = ca

    cover_page_fields = (
        "document_metadata.title",
        "document_metadata.organization_name",
        "document_metadata.assessor",
        "document_metadata.version",
    )
    if blank_template or any(has_captured_value(_get_nested_val(data or {}, fp)) for fp in cover_page_fields):
        _create_cover_page_tab(wb, data, blank_template=blank_template)

    # Styling matches the FinOps questionnaire tabs exactly (shared visual identity
    # across both assessment spreadsheets) -- see export_finops_assessment_spreadsheet.
    hdr_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")
    thin = Side(style="thin", color="D1D5DB")
    med_blue = Side(style="medium", color="3B82F6")
    cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)
    input_border = Border(left=med_blue, right=med_blue, top=thin, bottom=thin)

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="E0E6ED")
    font_header = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Arial", size=9, bold=True)
    font_data = Font(name="Arial", size=9)
    font_guidance = Font(name="Arial", size=8, italic=True, color="4B5563")
    font_input = Font(name="Arial", size=9, bold=True, color="1E3A8A")

    captured_cell_map: Dict[Tuple[str, str], str] = {}

    for tab_def in QUESTIONNAIRE_TABS:
        has_prac = bool(tab_def.get("has_practice_column"))
        ordered_items = (
            sorted(tab_def["items"], key=lambda it: it.get("practice", ""))
            if has_prac
            else list(tab_def["items"])
        )

        # In populated mode, include only items with real captured values
        render_items: List[Tuple[Dict[str, Any], str]] = []
        for item in ordered_items:
            val = _get_nested_val(data or {}, item["target_field"]) if not blank_template else ""
            raw_str = str(val).strip() if has_captured_value(val) else ""
            val_str = _snap_value_for_excel(item, raw_str) if raw_str else ""
            if blank_template or val_str:
                render_items.append((item, val_str))

        if not render_items:
            continue

        ws = wb.create_sheet(title=tab_def["title"])
        ws.views.sheetView[0].showGridLines = True
        ws.sheet_properties.tabColor = tab_def["tab_color"]
        banner_fill = PatternFill(start_color=tab_def["tab_color"], end_color=tab_def["tab_color"], fill_type="solid")

        if has_prac:
            headers = [
                ("ID", 10), ("Practice", 30), ("Assessment Topic", 28), ("Granular Measurable Question", 44),
                ("Question Description & Intent", 42), ("Unit / Measurement Type", 28),
                ("Benchmark Guidance", 38), ("Client Metric / Value (Fill In)", 30),
                ("Normalized Value", 22), ("Capability Maturity / KPI Tier", 18),
                ("Evidence / Verification Source", 30), ("Evidence Quality", 24),
                ("Data Confidence", 15), ("Scope / Category", 20),
            ]
            col_val, col_norm, col_mat, col_ev, col_evq, col_conf, col_scope = 8, 9, 10, 11, 12, 13, 14
        else:
            headers = [
                ("ID", 10), ("Assessment Topic", 28), ("Granular Measurable Question", 44),
                ("Question Description & Intent", 42), ("Unit / Measurement Type", 28),
                ("Benchmark Guidance", 38), ("Client Metric / Value (Fill In)", 30),
                ("Normalized Value", 22), ("Capability Maturity / KPI Tier", 18),
                ("Evidence / Verification Source", 30), ("Evidence Quality", 24),
                ("Data Confidence", 15), ("Scope / Category", 20),
            ]
            col_val, col_norm, col_mat, col_ev, col_evq, col_conf, col_scope = 7, 8, 9, 10, 11, 12, 13

        last_col = get_column_letter(len(headers))
        val_col_let = get_column_letter(col_val)
        mat_col_let = get_column_letter(col_mat)
        evq_col_let = get_column_letter(col_evq)
        conf_col_let = get_column_letter(col_conf)
        desc_col_let = get_column_letter(5 if has_prac else 4)

        ws.merge_cells(f"A1:{last_col}1")
        ws["A1"] = tab_def["banner"]
        ws["A1"].font = font_banner
        ws["A1"].fill = banner_fill
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28

        ws.merge_cells(f"A2:{last_col}2")
        ws["A2"] = (
            f"Fill yellow Column {val_col_let} ('Client Metric / Value'); read Column {desc_col_let} "
            f"('Question Description & Intent') for context; Column {mat_col_let} ('Current Maturity') auto-calculates."
        )
        ws["A2"].font = font_subbanner
        ws["A2"].fill = banner_fill
        ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[2].height = 18

        ws.row_dimensions[4].height = 26
        for c_i, (h, w) in enumerate(headers, start=1):
            c = ws.cell(row=4, column=c_i, value=h)
            c.font = font_header
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = cell_border
            ws.column_dimensions[get_column_letter(c_i)].width = w

        start_row = 5
        for offset, (item, existing_val) in enumerate(render_items):
            r = start_row + offset
            ws.row_dimensions[r].height = 42

            c_id = ws.cell(row=r, column=1, value=item["id"])
            c_id.font = font_bold
            c_id.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_id.border = cell_border

            off = 1 if has_prac else 0
            if has_prac:
                c_p = ws.cell(row=r, column=2, value=item["practice"])
                c_p.font = font_input
                c_p.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                c_p.border = cell_border

            ws.cell(row=r, column=2 + off, value=item["topic"]).font = font_bold
            ws.cell(row=r, column=3 + off, value=item["question"]).font = font_data
            ws.cell(row=r, column=4 + off, value=item["description"]).font = font_guidance
            ws.cell(row=r, column=5 + off, value=item["metric_type"]).font = font_guidance
            ws.cell(row=r, column=6 + off, value=item["guidance"]).font = font_guidance
            for tc in range(2 + off, 7 + off):
                ws.cell(row=r, column=tc).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                ws.cell(row=r, column=tc).border = cell_border

            # Value cell
            c_v = ws.cell(row=r, column=col_val, value=existing_val or None)
            c_v.fill = input_fill
            c_v.border = input_border
            c_v.font = font_input
            c_v.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

            choices = item.get("choices") or []
            if choices:
                clean_choices = [ch.replace('"', "").replace("'", "") for ch in choices]
                dv_ch = DataValidation(type="list", formula1=f'"{",".join(clean_choices)}"', allow_blank=True)
                ws.add_data_validation(dv_ch)
                dv_ch.add(f"{val_col_let}{r}")

            # Normalized value: preserve exact trimmed text for choices, parse number for numeric rows
            if choices:
                norm_f = f'=IF(TRIM({val_col_let}{r})="","",TRIM({val_col_let}{r}))'
            else:
                is_pct = "%" in str(item.get("metric_type") or "")
                norm_f = _normalized_formula(r, value_col=val_col_let, is_percent=is_pct)
            c_n = ws.cell(row=r, column=col_norm, value=norm_f)
            c_n.font = font_data
            c_n.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_n.border = cell_border

            # Maturity formula
            mat_tmpl = item.get("maturity_formula", '="N/A"')
            if "{row}" in mat_tmpl:
                mat_val = mat_tmpl.format(row=r)
                captured_cell_map[(tab_def["title"], item["id"])] = f"{mat_col_let}{r}"
            else:
                mat_val = mat_tmpl
            c_m = ws.cell(row=r, column=col_mat, value=mat_val)
            c_m.font = font_input
            c_m.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_m.border = cell_border

            # Evidence / Evidence Quality / Data Confidence (strict zero-fabrication: mirrors FinOps)
            qr_meta = qr_meta_by_id.get(item["id"]) or qr_meta_by_path.get(item["target_field"]) or {}
            area_conf: Dict[str, Any] = {}
            if not qr_meta and explicit_conf_by_area and item["target_field"].startswith("service_management_domains."):
                dk_parts = item["target_field"].split(".")
                if len(dk_parts) >= 2:
                    from .taxonomy import DOMAIN_WEIGHT_KEYS
                    sc_id = DOMAIN_WEIGHT_KEYS.get(dk_parts[1])
                    if sc_id and sc_id in SCORECARD_AREA_BY_ID:
                        area_conf = explicit_conf_by_area.get(SCORECARD_AREA_BY_ID[sc_id].short_domain.lower(), {})

            if blank_template:
                ev_val = item.get("evidence_example", "")
                evq_val = ""
                conf_val = ""
            else:
                ev_val = str(qr_meta.get("evidence") or area_conf.get("evidence_source") or "").strip()
                evq_val = str(qr_meta.get("evidence_quality") or area_conf.get("evidence_quality") or "").strip()
                conf_val = str(qr_meta.get("confidence") or area_conf.get("confidence") or "").strip()

            c_e = ws.cell(row=r, column=col_ev, value=ev_val)
            c_e.font = font_guidance
            c_e.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_e.border = cell_border

            c_evq = ws.cell(row=r, column=col_evq, value=evq_val)
            c_evq.font = font_data
            c_evq.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_evq.border = cell_border

            c_cf = ws.cell(row=r, column=col_conf, value=conf_val)
            c_cf.font = font_data
            c_cf.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_cf.border = cell_border

            c_sc = ws.cell(row=r, column=col_scope, value=item.get("scope", "ITSM"))
            c_sc.font = font_data
            c_sc.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_sc.border = cell_border

        end_row = start_row + len(render_items) - 1
        dv_evq = DataValidation(type="list", formula1=f'"{",".join(EVIDENCE_QUALITY_LEVELS)}"', allow_blank=True)
        ws.add_data_validation(dv_evq)
        dv_evq.add(f"{evq_col_let}{start_row}:{evq_col_let}{end_row}")

        dv_conf = DataValidation(type="list", formula1='"High,Medium,Low,Assumed,N/A"', allow_blank=True)
        ws.add_data_validation(dv_conf)
        dv_conf.add(f"{conf_col_let}{start_row}:{conf_col_let}{end_row}")

        _apply_maturity_conditional_formatting(ws, f"{mat_col_let}{start_row}:{mat_col_let}{end_row}")

        fn_row = end_row + 2
        ws.merge_cells(f"A{fn_row}:{last_col}{fn_row}")
        ws[f"A{fn_row}"] = TRADEMARK_NOTICE_FULL
        ws[f"A{fn_row}"].font = Font(name="Arial", size=8, italic=True, color="475569")
        ws[f"A{fn_row}"].fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
        ws[f"A{fn_row}"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.row_dimensions[fn_row].height = 24

    if blank_template or has_captured_stakeholder_interviews(data):
        _create_stakeholder_interviews_tab(wb, data, blank_template=blank_template)

    dim_meta: Optional[Dict[str, int]] = None
    if blank_template or has_captured_dimension_assessments(data):
        _create_5_dimension_rubric_tab(wb)
        dim_meta = _create_5_dimension_assessment_tab(wb, data, blank_template=blank_template)

    scorecard_meta = _create_scorecard_tab(
        wb, data, blank_template=blank_template, captured_cell_map=captured_cell_map
    )

    if blank_template or scorecard_meta is not None or has_captured_value((data or {}).get("practice_weights")):
        _create_practice_weights_tab(wb, data, scorecard_meta=scorecard_meta, blank_template=blank_template)

    if blank_template:
        _create_instructions_tab(wb)

    _create_visual_analytics_tab(
        wb, data, blank_template=blank_template, scorecard_meta=scorecard_meta, dim_meta=dim_meta
    )

    if default_sheet in wb.worksheets and len(wb.worksheets) > 1:
        wb.remove(default_sheet)

    # Ensure word wrap is applied across all worksheets (matches FinOps's own export)
    for sheet in wb.worksheets:
        sheet.oddFooter.left.text = TRADEMARK_NOTICE_FOOTER
        sheet.oddFooter.left.size = 7
        for row in sheet.iter_rows():
            for cell in row:
                if cell.alignment:
                    cell.alignment = Alignment(
                        horizontal=cell.alignment.horizontal,
                        vertical=cell.alignment.vertical,
                        indent=cell.alignment.indent,
                        wrap_text=True,
                    )

    wb.save(output_path)
    logger.info("Exported ITSM Maturity Assessment workbook to %s", output_path)
    return os.path.abspath(output_path)


def _parse_weight_pairs(pairs: List[Tuple[str, Any]]) -> Dict[str, float]:
    parsed: Dict[str, float] = {}
    for name, raw in pairs:
        if raw is None or isinstance(raw, str) and raw.strip().startswith("="):
            continue
        try:
            num = float(str(raw).replace("%", "").strip())
            if 0.0 <= num <= 1.0 and "%" not in str(raw):
                num = round(num * 100.0, 2)
            parsed[name] = max(0.0, num)
        except ValueError:
            continue
    return parsed


def import_itsm_maturity_spreadsheet(
    file_path: Optional[str] = None,
    persist: bool = True,
    seed_from_baseline: bool = True,
) -> Dict[str, Any]:
    """Imports a completed Vendor-Neutral ITSM Maturity Assessment workbook (.xlsx)
    into `itsm_maturity_data.json` with exact Excel formula parity and multi-question
    domain maturity averaging."""
    if file_path is None:
        file_path = paths.output_path(ITSM_MATURITY_XLSX_FILENAME)
    if not os.path.isfile(file_path):
        return {"status": "ERROR", "message": f"Questionnaire spreadsheet not found at {file_path}", "extracted_fields_count": 0}

    try:
        wb = openpyxl.load_workbook(file_path, data_only=True)
    except Exception as e:
        return {"status": "ERROR", "message": f"Failed to open spreadsheet {file_path}: {e}", "extracted_fields_count": 0}

    current_data = load_master_itsm_maturity_json() if seed_from_baseline else load_itsm_maturity_template()
    set_aside: Optional[Dict[str, Any]] = None
    if seed_from_baseline:
        saved_org = (current_data.get("document_metadata") or {}).get("organization_name")
        other = other_organization_in_workbook(wb, saved_org)
        if other:
            set_aside = set_other_assessment_aside("itsm_maturity", saved_org, other, "import") if persist else None
            current_data = load_itsm_maturity_template()
    current_data["schema_version"] = "2.0.0"
    current_data["assessment_type"] = "itsm_maturity"
    current_data["framework_version"] = ITSM_MATURITY_FRAMEWORK_VERSION
    current_data["standard_reference"] = ITSM_MATURITY_STANDARD_REF

    extracted_count = 0
    tabs_scanned: List[str] = []
    question_records: List[Dict[str, Any]] = []
    domain_maturity_scores: Dict[str, List[float]] = {}
    practice_score_buckets: Dict[str, List[float]] = {}
    imported_target_paths: set = set()
    excel_practice_weights: List[Tuple[str, Any]] = []
    excel_sc_weights: List[Tuple[str, Any]] = []
    excel_preset = ""

    for ws in wb.worksheets:
        tl = ws.title.lower()
        if any(skip in tl for skip in ("instruction", "rubric", "visual", "analytics")):
            continue

        # Cover Page
        if "cover" in tl:
            cover_map = {
                "title": "document_metadata.title",
                "organisation": "document_metadata.organization_name",
                "organization": "document_metadata.organization_name",
                "author": "document_metadata.assessor",
                "version": "document_metadata.version",
            }
            for r in range(4, 12):
                lbl = str(ws.cell(row=r, column=2).value or "").strip().lower()
                val = str(ws.cell(row=r, column=3).value or "").strip()
                if lbl in cover_map and val:
                    _set_nested_val(current_data, cover_map[lbl], val)
                    extracted_count += 1
            tabs_scanned.append(ws.title)
            continue

        # Practice Weights & Config
        if "weight" in tl:
            preset_v = str(ws["B3"].value or "").strip().lower()
            if preset_v in WEIGHTING_PRESETS or preset_v == "custom":
                excel_preset = preset_v
            for r in range(6, ws.max_row + 1):
                col1 = str(ws.cell(row=r, column=1).value or "").strip().upper()
                if col1 == "TOTAL":
                    break
                pname = ws.cell(row=r, column=2).value
                pw_val = ws.cell(row=r, column=4).value
                if pname and str(pname).strip() and not str(pname).strip().upper().startswith(("ALL ", "ASSESSED ")):
                    excel_practice_weights.append((str(pname).strip(), pw_val))
            tabs_scanned.append(ws.title)
            continue

        # Stakeholder Interviews tab
        if "interview" in tl:
            interviews_out: List[Dict[str, Any]] = []
            for r in range(5, ws.max_row + 1):
                sid = str(ws.cell(row=r, column=1).value or "").strip()
                if not sid.startswith("SI-"):
                    continue
                mat_v = str(ws.cell(row=r, column=5).value or "").strip()
                obs_v = str(ws.cell(row=r, column=7).value or "").strip()
                if not mat_v and not obs_v:
                    continue
                interviews_out.append({
                    "id": sid,
                    "topic": str(ws.cell(row=r, column=2).value or "").strip(),
                    "stakeholder_role": str(ws.cell(row=r, column=3).value or "").strip(),
                    "maturity": mat_v,
                    "confidence": str(ws.cell(row=r, column=6).value or "").strip() or "Medium",
                    "observations": obs_v,
                    "evidence_source": str(ws.cell(row=r, column=8).value or "").strip(),
                })
            if interviews_out:
                current_data["stakeholder_interviews"] = interviews_out
                extracted_count += len(interviews_out)
            tabs_scanned.append(ws.title)
            continue

        # Scorecard weights
        if "scorecard" in tl:
            for r in range(10, 18):
                sid = str(ws.cell(row=r, column=1).value or "").strip()
                sw = ws.cell(row=r, column=9).value
                if sid.startswith("SMM-"):
                    excel_sc_weights.append((sid, sw))
            tabs_scanned.append(ws.title)
            continue

        # 5-Dimension Assessment
        if "5-dimension" in tl or "dimension" in tl:
            dims_out: List[Dict[str, Any]] = []
            for r in range(5, ws.max_row + 1):
                if str(ws.cell(row=r, column=1).value or "").strip().upper() == "AVG":
                    break
                prac = str(ws.cell(row=r, column=3).value or "").strip()
                grp = str(ws.cell(row=r, column=2).value or "").strip()
                if not prac and not grp:
                    continue
                def _int_or_none(v: Any) -> Optional[int]:
                    try:
                        return int(round(float(v))) if v is not None and str(v).strip() != "" else None
                    except (TypeError, ValueError):
                        return None
                rec = {
                    "date": str(ws.cell(row=r, column=1).value or "").strip(),
                    "target_group": grp,
                    "practice": prac,
                    "governance_target": _int_or_none(ws.cell(row=r, column=4).value),
                    "process_target": _int_or_none(ws.cell(row=r, column=5).value),
                    "people_target": _int_or_none(ws.cell(row=r, column=6).value),
                    "automation_target": _int_or_none(ws.cell(row=r, column=7).value),
                    "metrics_target": _int_or_none(ws.cell(row=r, column=8).value),
                    "governance_current": _int_or_none(ws.cell(row=r, column=9).value),
                    "process_current": _int_or_none(ws.cell(row=r, column=10).value),
                    "people_current": _int_or_none(ws.cell(row=r, column=11).value),
                    "automation_current": _int_or_none(ws.cell(row=r, column=12).value),
                    "metrics_current": _int_or_none(ws.cell(row=r, column=13).value),
                    "notes": str(ws.cell(row=r, column=19).value or "").strip(),
                }
                if any(rec[f"{k}_current"] is not None or rec[f"{k}_target"] is not None for k in ("governance", "process", "people", "automation", "metrics")):
                    dims_out.append(rec)
            if dims_out:
                current_data["dimension_assessments"] = dims_out
                extracted_count += len(dims_out)
            tabs_scanned.append(ws.title)
            continue

        # Question tabs (supports both v1 12/13-col and v2 13/14-col layouts dynamically)
        tabs_scanned.append(ws.title)
        hdr_map = {
            str(ws.cell(row=4, column=c).value or "").strip().lower(): c
            for c in range(1, ws.max_column + 1)
        }
        has_prac = str(ws.cell(row=4, column=2).value or "").strip().lower() == "practice"
        ans_col = 8 if has_prac else 7
        mat_col = 10 if has_prac else 9
        ev_col = 11 if has_prac else 10
        evq_col = hdr_map.get("evidence quality")
        conf_col = hdr_map.get("data confidence", (12 if has_prac else 11))
        scope_col = hdr_map.get("scope / category", (13 if has_prac else 12))

        for r in range(5, ws.max_row + 1):
            qid = str(ws.cell(row=r, column=1).value or "").strip()
            if not qid or qid.startswith("Framework & Trademark"):
                continue
            ans_raw = ws.cell(row=r, column=ans_col).value
            answer = str(ans_raw).strip() if ans_raw is not None else ""
            if not answer:
                continue

            target_path = ID_TO_TARGET_FIELD.get(qid, "")
            known_item = ID_TO_ITEM.get(qid)
            m_class = (known_item or {}).get("measurement_class", "capability_maturity")
            norm_num = _extract_clean_number(answer) if not (known_item and known_item.get("choices")) else None

            raw_mat = str(ws.cell(row=r, column=mat_col).value or "").strip()
            maturity = ""
            score_num: Optional[float] = None
            if m_class == "operational_kpi":
                # Operational KPIs are tracked in `operational_kpis`, strictly separated from Capability Maturity!
                maturity = raw_mat if raw_mat in ("Leading", "On Target", "Below Target", "Critical Gap") else "KPI"
                leaf_key = target_path.split(".")[-1] if target_path else ""
                if leaf_key:
                    current_data.setdefault("operational_kpis", {})[leaf_key] = answer
            elif raw_mat in MATURITY_SCORE_MAP:
                maturity = raw_mat
                score_num = MATURITY_SCORE_MAP[raw_mat]
            elif raw_mat == "N/A":
                maturity = "N/A"
            elif known_item:
                exact_mat = _eval_choice_maturity_formula(known_item, answer)
                if exact_mat is None and norm_num is not None and not known_item.get("choices"):
                    exact_mat = _eval_numeric_maturity_formula(known_item, norm_num)
                if exact_mat in MATURITY_SCORE_MAP:
                    maturity = exact_mat
                    score_num = MATURITY_SCORE_MAP[exact_mat]
                elif exact_mat == "N/A":
                    maturity = "N/A"
                elif "not applicable" in answer.lower() or "out of scope" in answer.lower():
                    maturity = "N/A"

            if target_path:
                _set_nested_val(current_data, target_path, answer)
                imported_target_paths.add(target_path)
                extracted_count += 1

            if target_path.startswith("service_management_domains.") and score_num is not None and m_class == "capability_maturity":
                parts = target_path.split(".")
                if len(parts) >= 2:
                    domain_maturity_scores.setdefault(parts[1], []).append(score_num)

            prac_label = str(ws.cell(row=r, column=2).value or "").strip() if has_prac else ""
            if prac_label and score_num is not None and m_class == "capability_maturity":
                practice_score_buckets.setdefault(prac_label, []).append(score_num)

            question_records.append({
                "id": qid,
                "measurement_class": m_class,
                "domain": ws.title,
                "practice": prac_label,
                "topic": str(ws.cell(row=r, column=3 if has_prac else 2).value or "").strip(),
                "metric_raw": answer,
                "metric_normalized": norm_num,
                "maturity_level": maturity or "N/A",
                "score": score_num,
                "evidence": str(ws.cell(row=r, column=ev_col).value or "").strip(),
                "evidence_quality": str(ws.cell(row=r, column=evq_col).value or "").strip() if evq_col else "Documented & Sampled",
                "confidence": str(ws.cell(row=r, column=conf_col).value or "").strip() or "Medium",
                "scope": str(ws.cell(row=r, column=scope_col).value or "").strip() or "ITSM",
                "target_field": target_path,
            })

    # Aggregate multi-question domain maturities (keep continuous averages for composite parity)
    domain_continuous_avgs: Dict[str, float] = {}
    for d_key, scores in domain_maturity_scores.items():
        if scores:
            avg_d = sum(scores) / len(scores)
            domain_continuous_avgs[d_key] = avg_d
            current_data.setdefault("service_management_domains", {}).setdefault(d_key, {})["maturity"] = score_to_maturity_level(avg_d)
            extracted_count += 1

    if question_records:
        current_data["questionnaire_responses"] = question_records

    # Update canonical practice_assessments without clobbering existing narratives/schema
    if practice_score_buckets:
        canon_l = canonical_practice_lookup()
        prac_meta = {p.name: p for p in ITSM_PRACTICES}
        existing_pa = current_data.get("practice_assessments")
        if not isinstance(existing_pa, list):
            existing_pa = []
        by_name: Dict[str, Dict[str, Any]] = {}
        for rec in existing_pa:
            if isinstance(rec, dict):
                nm = str(rec.get("practice") or rec.get("name") or "").strip()
                if nm:
                    by_name[canon_l.get(nm.lower(), nm)] = rec
        for raw_pname, p_scores in practice_score_buckets.items():
            if not p_scores:
                continue
            cname = canon_l.get(raw_pname.lower(), raw_pname)
            avg_p = round(sum(p_scores) / len(p_scores), 2)
            mat_p = score_to_maturity_level(avg_p)
            if cname in by_name:
                by_name[cname]["score"] = avg_p
                by_name[cname]["current_maturity"] = mat_p
                by_name[cname]["assessed"] = True
            elif cname in prac_meta:
                pm = prac_meta[cname]
                rec = {
                    "id": pm.id,
                    "domain": DOMAIN_DISPLAY_NAMES[pm.domain_key],
                    "practice": pm.name,
                    "assessed": True,
                    "current_maturity": mat_p,
                    "target_maturity": "Managed",
                    "score": avg_p,
                    "target_score": 4.0,
                    "industry_benchmark": pm.industry_benchmark,
                    "findings": "",
                    "recommendations": "",
                }
                existing_pa.append(rec)
                by_name[cname] = rec
        current_data["practice_assessments"] = existing_pa

    # Reconcile weights
    parsed_pw = _parse_weight_pairs(excel_practice_weights)
    parsed_sc = _parse_weight_pairs(excel_sc_weights)
    if parsed_pw or parsed_sc or excel_preset:
        active_preset = str((current_data.get("practice_weights") or {}).get("preset") or "enterprise_default")
        base_p = WEIGHTING_PRESETS.get(active_preset, WEIGHTING_PRESETS["enterprise_default"])
        canon_l = canonical_practice_lookup()
        norm_pw = {canon_l.get(k.lower(), k): v for k, v in parsed_pw.items()}
        p_changed = any(abs(norm_pw.get(p, base_p["practice_weights"].get(p, 0.0)) - base_p["practice_weights"].get(p, 0.0)) > 0.05 for p in norm_pw if p in DEFAULT_PRACTICE_WEIGHTS)
        s_changed = any(abs(parsed_sc.get(s, base_p["scorecard_area_weights"].get(s, 0.0)) - base_p["scorecard_area_weights"].get(s, 0.0)) > 0.05 for s in parsed_sc if s in DEFAULT_SCORECARD_AREA_WEIGHTS)
        if p_changed or s_changed:
            apply_weight_updates(
                current_data,
                practice_updates=norm_pw if p_changed else None,
                scorecard_updates=parsed_sc if s_changed else None,
            )
        elif excel_preset in WEIGHTING_PRESETS:
            apply_weight_updates(current_data, preset=excel_preset)

    # Sync typed executive_summary baseline fields
    es = current_data.setdefault("executive_summary", {})
    if "executive_summary.annual_ticket_volume" in imported_target_paths:
        es["annual_ticket_volume_count"] = parse_ticket_count(es.get("annual_ticket_volume"))
    if "executive_summary.annual_it_ops_spend_estimate" in imported_target_paths:
        parsed_spend = parse_money_to_usd(es.get("annual_it_ops_spend_estimate"))
        es["annual_it_ops_spend_usd"] = parsed_spend
        if parsed_spend is not None and not es.get("currency"):
            es["currency"] = "USD"
    if "executive_summary.avg_cost_per_ticket" in imported_target_paths:
        es["avg_cost_per_ticket_usd"] = parse_money_to_usd(es.get("avg_cost_per_ticket"))
    if "executive_summary.estimated_efficiency_gain_percentage" in imported_target_paths:
        p_min, p_max = parse_pct_range(es.get("estimated_efficiency_gain_percentage"))
        es["estimated_efficiency_pct_min"] = p_min
        es["estimated_efficiency_pct_max"] = p_max

    # Compute weighted composite maturity score across assessed domains (matching Excel Scorecard K10:K17)
    resolved_w = resolve_weights(current_data)
    sc_w = resolved_w["scorecard_area_weights"]
    weighted_pairs: List[Tuple[float, float]] = []
    for d_key, d_val in (current_data.get("service_management_domains") or {}).items():
        if isinstance(d_val, dict):
            if d_key in domain_continuous_avgs:
                weighted_pairs.append((domain_continuous_avgs[d_key], domain_effective_weight(d_key, sc_w)))
            else:
                mat = d_val.get("maturity")
                if mat in MATURITY_SCORE_MAP:
                    weighted_pairs.append((MATURITY_SCORE_MAP[mat], domain_effective_weight(d_key, sc_w)))
    avg_score = compute_weighted_average(weighted_pairs)
    if avg_score is not None:
        es["maturity_score"] = avg_score
        es["overall_maturity"] = score_to_maturity_level(avg_score)

    # Compute Assessment Confidence Summary (Item 2)
    conf_summary = compute_assessment_confidence(current_data)
    if conf_summary.get("has_data"):
        current_data["assessment_confidence"] = {
            "overall_confidence_pct": conf_summary["overall_confidence_pct"],
            "overall_confidence_label": conf_summary["overall_confidence_label"],
            "by_area": conf_summary["by_area"],
        }
        es["overall_confidence_pct"] = conf_summary["overall_confidence_pct"]

    current_data["schema_version"] = "2.0.0"
    val_res = validate_itsm_maturity_json(current_data)
    persist_error = None
    if persist:
        persist_res = persist_final_itsm_maturity_json(current_data)
        if persist_res.startswith("ERROR:"):
            persist_error = persist_res
            logger.error("Failed to persist imported ITSM maturity spreadsheet data: %s", persist_res)

    return {
        "status": "ERROR" if persist_error else "SUCCESS",
        "persisted": persist and not persist_error,
        "persist_error": persist_error,
        "message": f"Extracted {extracted_count} fields, but persistence failed: {persist_error}" if persist_error else f"Successfully extracted {extracted_count} fields across {len(tabs_scanned)} tabs from {file_path}.",
        "extracted_fields_count": extracted_count,
        "tabs_scanned": tabs_scanned,
        "is_valid": val_res.get("valid", False),
        "validation_issues": val_res.get("issues", []),
        "file_path": os.path.abspath(file_path),
        "data": current_data,
        **({"previous_assessment_kept": set_aside} if set_aside else {}),
    }
