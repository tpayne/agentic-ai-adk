"""FinOps assessment question/answer spreadsheet import and export.

Exports a multi-tab questionnaire spreadsheet (.xlsx) aligned with the FinOps Foundation
Framework (2025/2026), FOCUS 1.1, and multi-cloud best practices (AWS, Azure, GCP).

Organizes questions across the 4 FinOps Foundation Domains:
  1. Understand Usage & Cost
  2. Quantify Business Value
  3. Optimize Usage & Cost (Rates, Workload, Network & AI Platforms)
  4. Manage the FinOps Practice (Culture, Automation, Governance & Sustainability)

Tab 1 is a lightweight executive Cover Page capturing Title, Organisation, Author, and
Version (no questionnaire columns). Tab 2 ('Overview & Scope') uses a 12-column structure:
  Col A: ID
  Col B: Capability Topic
  Col C: Granular Measurable Question
  Col D: Question Description & Intent (plain-English explanation of what the question means and aims to assess)
  Col E: Unit / Measurement Type
  Col F: Benchmark Guidance (AWS / Azure / GCP)
  Col G: Client Metric / Value (Fill In)
  Col H: Normalized Value (Clean numeric or canonical value)
  Col I: Current Maturity (Crawl / Walk / Run / N/A autopopulated formula)
  Col J: Evidence / Verification Source (e.g. CUR/FOCUS export, Recommender, SCP audit)
  Col K: Data Confidence (High / Medium / Low / N/A dropdown)
  Col L: FinOps Scope / Tech Category

Tabs flagged "has_capability_column": True (Understand Usage & Cost, Quantify Business Value,
Manage FinOps Practice, and the 3 Optimize tabs) use a 13-column variant instead, with a
leading "Capability" column naming which of the FinOps Foundation's 22 named Capabilities
the row assesses, and every column from "Capability Topic" onward shifted one letter right
(Col B: Capability, Col C: Capability Topic, Col D: Granular Measurable Question, Col E:
Question Description & Intent, ... Col H: Client Metric / Value, Col I: Normalized Value,
Col J: Current Maturity, ... Col M: FinOps Scope / Tech Category). Within those tabs,
questions are grouped and sorted by Capability.

Imports completed questionnaires to populate or update the FinOps assessment JSON state
with deterministic ingestion, validation, and metadata enrichment.
"""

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
from process_toolkit.finops.validation import (
    has_captured_lens_assessments,
    has_captured_value,
    normalize_captured_domains,
    validate_finops_critical_data,
)
from process_toolkit.finops.taxonomy import (
    CAPABILITY_WEIGHTING_GUIDANCE,
    FINOPS_SCORECARD_AREAS,
    LEGACY_DOMAIN_ROUTING,
    SCORECARD_AREA_BY_ID,
    build_rubric_capabilities_table,
    legacy_domain_effective_weight,
)
from process_toolkit.finops.weights import (
    DEFAULT_CAPABILITY_WEIGHTS,
    DEFAULT_SCORECARD_AREA_WEIGHTS,
    DOMAIN_DISPLAY_NAMES,
    DOMAIN_TO_CAPABILITIES,
    SCORECARD_AREA_LABELS,
    WEIGHTING_PRESETS,
    apply_weight_updates,
    canonical_capability_lookup,
    compute_weighted_average,
    resolve_weights,
)
from process_toolkit.assessment.guards import merged_value, other_organization_in_workbook, set_other_assessment_aside, with_both_percent_signs
from process_toolkit.schema.finops_json import (
    load_finops_template,
    load_master_finops_json,
    persist_final_finops_json,
    validate_finops_json,
)

logger = logging.getLogger("ProcessArchitect.FinOpsSpreadsheet")


def _normalized_formula(row: int, value_col: str = "G", *, is_percentage: bool = False) -> str:
    """Returns an Excel formula for the Normalized Value column that safely parses
    numbers/percentages from `value_col` (the Client Metric / Value column -- "G" on
    the standard 12-column tabs, "H" on tabs with an inserted leading Capability
    column). When `is_percentage=True`, real Excel numeric percentage entries stored
    as 0–1 decimals (e.g. 0.84 for 84%) are scaled by 100 in-place while text entries
    such as '0.8%' or '1%' stay 0.8 / 1 without mis-scaling."""
    v = f"{value_col}{row}"
    parsed = (
        f'IFERROR(VALUE(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(LEFT(TRIM({v}),SEARCH(" ",TRIM({v})&" ")-1),"%",""),"$",""),",","")), '
        f'IFERROR(VALUE(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(TRIM({v}),"%",""),"$",""),",","")), {v}))'
    )
    if is_percentage:
        return f'=IF({v}="","", IF(AND(ISNUMBER({v}),{v}>0,{v}<=1),{v}*100, {parsed}))'
    return f'=IF({v}="","", {parsed})'


def _pct_formula(walk_thresh: float, run_thresh: float, norm_col: str = "H") -> str:
    """Returns an Excel formula string template with {row} for percentage-based maturity evaluation
    on the Normalized Value column (already normalized to 0-100 scale by `_normalized_formula`).
    Handles blank, N/A, and non-numeric text (flagged as 'Invalid / Review')."""
    c = f"{norm_col}{{row}}"
    return (
        f'=IF({c}="","", '
        f'IF(UPPER(TRIM({c}))="N/A","N/A",'
        f'IF(NOT(ISNUMBER({c})),"Invalid / Review",'
        f'IF({c}>={run_thresh},"Run",'
        f'IF({c}>={walk_thresh},"Walk","Crawl")))))'
    )


def _pct_lower_formula(run_thresh: float, walk_thresh: float, norm_col: str = "H") -> str:
    """Returns an Excel formula string template with {row} where lower percentage is higher maturity.
    Safely guards blank, N/A, and non-numeric text."""
    c = f"{norm_col}{{row}}"
    return (
        f'=IF({c}="","", '
        f'IF(UPPER(TRIM({c}))="N/A","N/A",'
        f'IF(NOT(ISNUMBER({c})),"Invalid / Review",'
        f'IF({c}<={run_thresh},"Run",'
        f'IF({c}<={walk_thresh},"Walk","Crawl")))))'
    )


def _count_lower_formula(run_thresh: float, walk_thresh: float, norm_col: str = "H") -> str:
    """Returns an Excel formula string template with {row} where lower count is higher maturity.
    Safely guards N/A and non-numeric text."""
    c = f"{norm_col}{{row}}"
    return (
        f'=IF({c}="","", '
        f'IF(UPPER(TRIM({c}))="N/A","N/A",'
        f'IF(NOT(ISNUMBER({c})),"Invalid / Review",'
        f'IF({c}<={run_thresh},"Run",'
        f'IF({c}<={walk_thresh},"Walk","Crawl")))))'
    )


def _count_higher_formula(walk_thresh: float, run_thresh: float, norm_col: str = "H") -> str:
    """Returns an Excel formula string template with {row} where higher count is higher maturity.
    Safely guards N/A and non-numeric text."""
    c = f"{norm_col}{{row}}"
    return (
        f'=IF({c}="","", '
        f'IF(UPPER(TRIM({c}))="N/A","N/A",'
        f'IF(NOT(ISNUMBER({c})),"Invalid / Review",'
        f'IF({c}>={run_thresh},"Run",'
        f'IF({c}>={walk_thresh},"Walk","Crawl")))))'
    )


def _apply_maturity_conditional_formatting(ws: Any, cell_range: str) -> None:
    """Adds Red / Amber / Green / Gray conditional formatting to a cell range based on Crawl / Walk / Run / N/A."""
    red_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    red_font = Font(name="Arial", size=9, bold=True, color="991B1B")

    amber_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    amber_font = Font(name="Arial", size=9, bold=True, color="92400E")

    green_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    green_font = Font(name="Arial", size=9, bold=True, color="166534")

    gray_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    gray_font = Font(name="Arial", size=9, bold=True, color="64748B")

    ws.conditional_formatting.add(
        cell_range,
        CellIsRule(operator="equal", formula=['"Crawl"'], fill=red_fill, font=red_font),
    )
    ws.conditional_formatting.add(
        cell_range,
        CellIsRule(operator="equal", formula=['"Walk"'], fill=amber_fill, font=amber_font),
    )
    ws.conditional_formatting.add(
        cell_range,
        CellIsRule(operator="equal", formula=['"Run"'], fill=green_fill, font=green_font),
    )
    ws.conditional_formatting.add(
        cell_range,
        CellIsRule(operator="equal", formula=['"N/A"'], fill=gray_fill, font=gray_font),
    )


# ==============================================================================
# GRANULAR QUANTIFIABLE QUESTIONNAIRE DEFINITIONS BY FINOPS DOMAIN TAB (12 COLUMNS)
# ==============================================================================

QUESTIONNAIRE_TABS = [
    {
        "tab_id": "overview",
        "title": "Overview & Scope",
        "tab_color": "1B365D",
        "banner": "ASSESSMENT OVERVIEW, SCOPE & SPEND PROFILE",
        "phase": "Inform",
        "domain": "Executive Overview",
        "items": [
            {
                "id": "OV-01",
                "aliases": ["OV-01"],
                "topic": "Organization Legal Name",
                "question": "What is the organization legal or business name undergoing this assessment?",
                "description": "Identifies the exact organization or business unit being assessed so all reports, executive decks, and scorecards are labeled accurately.",
                "metric_type": "Text [e.g. Northwind Cloud Logistics]",
                "guidance": "Establishes legal entity and cloud tenant boundary naming.",
                "target_field": "document_metadata.organization_name",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Corporate Master Services Agreement / Tenant Registration",
            },
            {
                "id": "OV-02",
                "aliases": ["OV-02"],
                "topic": "Assessment Scope Boundaries",
                "question": "Which cloud provider accounts, subscriptions, and environments (Prod / Non-Prod) are in scope?",
                "description": "Defines clear boundaries for what is included or excluded (providers, business units, production vs. non-production accounts) so maturity findings are interpreted accurately.",
                "metric_type": "List / Scope Description",
                "guidance": "Explicit list of included/excluded business units, accounts, and environments.",
                "target_field": "document_metadata.scope",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "AWS Organizations OU tree, Azure Management Group hierarchy, GCP Resource Manager export",
            },
            {
                "id": "OV-03",
                "aliases": ["OV-03"],
                "topic": "Lead Assessor & Key Interviewees",
                "question": "Who is the lead assessor and who are the key client stakeholders being interviewed?",
                "description": "Records who conducted the assessment and which stakeholder roles (Engineering, Finance, CloudOps, Product) contributed answers to support auditability and follow-up.",
                "metric_type": "Text [Roles & Names]",
                "guidance": "FinOps Lead, Cloud Platform Architect, and Finance Director.",
                "target_field": "document_metadata.assessor",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Assessment Interview Participant Roster",
            },
            {
                "id": "OV-04",
                "aliases": ["OV-04"],
                "topic": "Total Annual Cloud Spend ($ USD)",
                "question": "What is the approximate total cloud spend across all cloud providers over the last 12 months?",
                "description": "Establishes the financial materiality of your cloud footprint so savings estimates and optimization recommendations can be sized accurately in dollar terms.",
                "metric_type": "Currency ($) [e.g. $12,500,000]",
                "guidance": "Gross amortized trailing 12-month spend across all master billing accounts.",
                "target_field": "executive_summary.annual_cloud_spend_estimate",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS Consolidated Billing Invoice, Azure MCA Invoice, GCP Cloud Billing Statement",
            },
            {
                "id": "OV-05",
                "aliases": ["OV-05"],
                "topic": "Average Monthly Cloud Spend ($ USD)",
                "question": "What is your current average monthly cloud spend run-rate?",
                "description": "Captures your current monthly cloud run-rate to show recent spend momentum compared against your trailing 12-month total.",
                "metric_type": "Currency ($/month) [e.g. $1,050,000]",
                "guidance": "Current baseline monthly unblended/amortized expenditure.",
                "target_field": "executive_summary.monthly_cloud_spend",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Monthly trailing 3-month average billing report",
            },
            {
                "id": "OV-06",
                "aliases": ["OV-06"],
                "topic": "Target Savings / Efficiency Goal (%)",
                "question": "What percentage cost reduction or efficiency improvement is the business targeting?",
                "description": "Captures executive expectations for cost reduction or efficiency gains so the recommendation roadmap can be prioritized against your target savings goal.",
                "metric_type": "Percentage (%) [e.g. 20%]",
                "guidance": "Typical enterprise targets range from 15% to 30% savings.",
                "target_field": "executive_summary.estimated_savings_percentage",
                "maturity_field": None,
                "choices": ["10%", "15%", "20%", "25%", "30%", "35%+"],
                "maturity_formula": '="N/A"',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "CFO Annual IT Cost Optimization Charter / FinOps OKR Document",
            },
            {
                "id": "OV-07",
                "aliases": ["OV-07"],
                "topic": "Cloud Provider Footprint Breakdown",
                "question": "What is your approximate spend distribution across providers (% AWS / % Azure / % GCP / % Other)?",
                "description": "Clarifies which cloud providers represent the largest share of spend so recommendations focus on the highest-impact provider tools and discount programs first.",
                "metric_type": "Ratio (%) [e.g. 60% AWS, 30% Azure, 10% GCP]",
                "guidance": "Establishes multi-cloud footprint weighting.",
                "target_field": "executive_summary.provider_distribution",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Consolidated ERP Ledger by Cloud Vendor",
            },
        ],
    },
    {
        "tab_id": "understand_usage_cost",
        "title": "Understand Usage & Cost",
        "has_capability_column": True,
        "tab_color": "0284C7",
        "banner": "FINOPS DOMAIN 1: UNDERSTAND USAGE & COST (ALLOCATION, METADATA & FOCUS 1.1)",
        "phase": "Inform",
        "domain": "Understand Usage & Cost",
        "items": [
            {
                "id": "UUC-01",
                "capability": "Allocation",
                "aliases": ["CA-01"],
                "topic": "Direct Cost Center Allocation Rate",
                "question": "What percentage of monthly cloud spend is directly allocated to specific business units, apps, or cost centers?",
                "description": "Measures how much of your cloud bill can be accurately traced to the team, product, or cost center responsible for it rather than sitting in an unallocated central IT bucket.",
                "metric_type": "Percentage (%) [e.g. 75%]",
                "guidance": "Crawl: <50% | Walk: 50%-80% | Run: >80% allocated directly without central IT dumping.",
                "target_field": "domains.cost_allocation_and_metadata.allocation_percentage",
                "maturity_field": "domains.cost_allocation_and_metadata.maturity",
                "maturity_formula": _pct_formula(50, 80, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS CUR 2.0 / Azure Cost Management / GCP BigQuery Billing export",
            },
            {
                "id": "UUC-02",
                "capability": "Allocation",
                "aliases": ["CA-02"],
                "topic": "Resource Tagging Compliance Rate",
                "question": "What percentage of taggable deployed cloud resources currently carry all mandatory cost allocation tags/labels?",
                "description": "Checks how consistently taggable deployed cloud resources actually have the required metadata tags or labels applied in practice (complemented by spend-weighted allocation in UUC-01 for untaggable services).",
                "metric_type": "Percentage (%) [e.g. 85%]",
                "guidance": "Crawl: <70% | Walk: 70%-89% | Run: >=90% of taggable resources complying (95%+ for top-quartile mature practices).",
                "target_field": "domains.cost_allocation_and_metadata.tagging_compliance_percentage",
                "maturity_field": None,
                "maturity_formula": _pct_formula(70, 90, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS Tag Editor / Azure Policy Compliance Report / GCP Cloud Asset Inventory",
            },
            {
                "id": "UUC-03",
                "capability": "Allocation",
                "aliases": ["CA-03"],
                "topic": "Mandatory Tag Taxonomy Keys",
                "question": "Which mandatory tag keys are defined in your policy (e.g. Environment, Owner, CostCenter, Application, Service)?",
                "description": "Captures the exact tag/label names required across your cloud accounts so cost reports can group spending by owner, environment, application, and cost center.",
                "metric_type": "List of Keys [e.g. Env, CostCenter, AppID]",
                "guidance": "FinOps Foundation Core 5: Environment, Owner/Contact, CostCenter, ApplicationID, ServiceName.",
                "target_field": "domains.cost_allocation_and_metadata.tagging_policy_status",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Cloud Governance Tagging Standard Document / Terraform variable definitions",
            },
            {
                "id": "UUC-04",
                "capability": "Allocation",
                "aliases": ["CA-04"],
                "topic": "Automated Tag Enforcement Mechanism",
                "question": "How are tagging standards enforced when resources are created?",
                "description": "Assesses whether missing tags are prevented automatically before deployment (via CI/CD checks or cloud deny policies) or only discovered manually afterward.",
                "metric_type": "Choice: [Cloud Policy Deny (SCPs/Azure Policy) / IaC CI/CD Linters / Manual / Wiki Only / None]",
                "guidance": "Crawl: Manual/Wiki | Walk: CI/CD linters | Run: Preventative deny in cloud control plane.",
                "target_field": "domains.cost_allocation_and_metadata.enforcement_mechanism",
                "maturity_field": None,
                "choices": ["Cloud Policy Deny (SCPs/Azure Policy)", "IaC CI/CD Linters", "Manual / Wiki Only", "None"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Cloud Policy Deny (SCPs/Azure Policy)","Run", IF(I{row}="IaC CI/CD Linters","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS Organizations SCP JSON policy / Azure Policy 'deny' assignment",
            },
            {
                "id": "UUC-05",
                "capability": "Allocation",
                "aliases": ["CA-05"],
                "topic": "Unallocated Overhead Spend Treatment",
                "question": "How much monthly spend remains unallocated, and how is it treated (absorbed as IT overhead vs. shared back)?",
                "description": "Identifies the size of untagged or shared cloud spend and whether it is left untracked in central IT or transparently distributed back to consuming business units.",
                "metric_type": "Amount ($/mo) or Policy [e.g. $75k/mo absorbed by IT]",
                "guidance": "Crawl: Absorbed as untracked IT cost | Run: Showback/chargeback with clear allocation rule.",
                "target_field": "domains.cost_allocation_and_metadata.unallocated_spend_treatment",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "Cloud Infrastructure",
                "confidence_default": "Medium",
                "evidence_example": "Monthly Chargeback / Showback Ledger or IT Overhead Pool Reconciliation",
            },
            {
                "id": "UUC-06",
                "capability": "Allocation",
                "aliases": ["CA-06"],
                "topic": "Account / Hierarchy Organization Structure",
                "question": "How is your account/subscription structure organized (e.g. AWS Orgs OUs, Azure Management Groups, GCP Folders)?",
                "description": "Evaluates whether cloud accounts, subscriptions, or projects are cleanly separated by environment and business unit to simplify billing attribution and access control.",
                "metric_type": "Structure Type [e.g. AWS Orgs with Prod/Dev OUs]",
                "guidance": "Best practice: Strict account segregation by environment and business capability.",
                "target_field": "domains.cost_allocation_and_metadata.account_subscription_structure",
                "maturity_field": None,
                "choices": ["AWS Organizations OUs", "Azure Management Groups", "GCP Folders", "Multi-Cloud Hybrid", "Environment-Separated Accounts (Partial)", "Single Flat Account"],
                "maturity_formula": '=IF(I{row}="","", IF(UPPER(TRIM(I{row}))="N/A","N/A", IF(I{row}="Single Flat Account","Crawl", IF(I{row}="Environment-Separated Accounts (Partial)","Walk", IF(OR(I{row}="AWS Organizations OUs",I{row}="Azure Management Groups",I{row}="Multi-Cloud Hybrid",I{row}="GCP Folders"),"Run","Invalid / Review")))))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Root management group diagram / AWS Organizations hierarchy export",
            },
            {
                "id": "UUC-13",
                "capability": "Data Ingestion",
                "aliases": ["CA-07"],
                "topic": "FOCUS Billing Data Format Alignment",
                "question": "Do you standardize your cloud billing data into the FOCUS format (FinOps Open Cost & Usage Specification — an open standard that puts AWS, Azure, and GCP bills into one consistent schema)?",
                "description": "FOCUS (FinOps Open Cost & Usage Specification) is an open billing data format created to normalize billing and cost data across AWS, Azure, GCP, and SaaS providers into one consistent structure, making multi-cloud reporting much easier without provider-specific translation scripts.",
                "metric_type": "Choice: [Implemented (Production FOCUS 1.1) / Implemented (Production FOCUS 1.0) / In Progress / Evaluating / Not Started]",
                "guidance": "Crawl: Not started or evaluating | Walk: Normalization to FOCUS in progress | Run: Production FOCUS 1.0/1.1+ dataset unifying multi-cloud billing.",
                "target_field": "domains.cost_allocation_and_metadata.focus_specification_alignment",
                "maturity_field": None,
                "choices": ["Implemented (Production FOCUS 1.1)", "Implemented (Production FOCUS 1.0)", "In Progress", "Evaluating", "Not Started"],
                "maturity_formula": '=IF(I{row}="","", IF(OR(I{row}="Implemented (Production FOCUS 1.1)",I{row}="Implemented (Production FOCUS 1.0)"),"Run", IF(I{row}="In Progress","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Data warehouse schema or native cloud billing export matching FOCUS 1.1 columns",
            },
            {
                "id": "UUC-07",
                "capability": "Allocation",
                "aliases": ["CA-08"],
                "topic": "Shared Container / K8s Cluster Allocation",
                "question": "How are shared Kubernetes clusters (EKS, AKS, GKE) and network transit costs apportioned?",
                "description": "Assesses how multi-tenant platform costs (such as shared Kubernetes clusters or shared transit networks) are split fairly among the teams and applications using them.",
                "metric_type": "Choice: [Proportional to CPU/RAM (Kubecost/OpenCost) / Even Split / Central IT Absorbs / Not Allocated]",
                "guidance": "Crawl: Central IT absorbs | Walk: Even split | Run: Kubecost/OpenCost pod request attribution.",
                "target_field": "domains.cost_allocation_and_metadata.shared_cost_allocation_model",
                "maturity_field": None,
                "choices": ["Proportional to CPU/RAM (Kubecost/OpenCost)", "Even Split", "Central IT Absorbs", "Not Allocated"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Proportional to CPU/RAM (Kubecost/OpenCost)","Run", IF(I{row}="Even Split","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "Medium",
                "evidence_example": "Kubecost deployment manifest / OpenCost Prometheus metric pipeline",
            },
            {
                "id": "UUC-08",
                "capability": "Allocation",
                "topic": "Tagging Standards & Business / Ops / Security Categories",
                "question": "Are cloud tagging standards formally defined and grouped into clear Business (e.g. CostCenter, Product), Operations (e.g. Environment, Owner), and Security (e.g. DataClassification) categories?",
                "description": "Checks whether your organization has a clear, documented tagging policy organized by practical business, operational, and security purposes (aligned with corporate cost centers/TBM) rather than ad-hoc or inconsistent tags.",
                "metric_type": "Choice: [Formally Defined Across Business/Ops/Security / Business & Ops Tags Defined Only / Informal / Ad-Hoc Tags / No Tagging Standards]",
                "guidance": "Crawl: No standards or ad-hoc tags | Walk: Core Business & Ops tags defined | Run: Clear tagging standard grouped across Business, Operations, and Security aligned to financial cost centers.",
                "target_field": "domains.cost_allocation_and_metadata.tbm_and_tagging_alignment",
                "maturity_field": None,
                "choices": ["Formally Defined Across Business/Ops/Security", "Business & Ops Tags Defined Only", "Informal / Ad-Hoc Tags", "No Tagging Standards"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Formally Defined Across Business/Ops/Security","Run", IF(I{row}="Business & Ops Tags Defined Only","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "Medium",
                "evidence_example": "Cloud Tagging Standard document showing Business, Operations, and Security tag categories and owners",
            },
            {
                "id": "UUC-09",
                "capability": "Allocation",
                "aliases": ["UUC-09"],
                "topic": "Handling Non-Taggable & Shared Cloud Services",
                "question": "Do you have defined allocation rules for cloud costs that cannot be tagged directly (such as enterprise support fees, shared networking, data transfer, containers, or serverless overhead)?",
                "description": "Because not every cloud line item supports resource tags, this question checks whether non-taggable and shared charges are allocated transparently using documented rules instead of remaining unallocated.",
                "metric_type": "Choice: [Automated Proportional Allocation Rules / Documented Manual Split Rules / Absorbed in Central IT Overhead / Not Handled]",
                "guidance": "Crawl: Not handled or dumped into central IT | Walk: Documented manual split rules | Run: Automated proportional or usage-based allocation rules for non-taggable services.",
                "target_field": "domains.cost_allocation_and_metadata.non_taggable_cost_handling",
                "maturity_field": None,
                "choices": ["Automated Proportional Allocation Rules", "Documented Manual Split Rules", "Absorbed in Central IT Overhead", "Not Handled"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Proportional Allocation Rules","Run", IF(I{row}="Documented Manual Split Rules","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "Medium",
                "evidence_example": "Shared cost allocation policy & FinOps tool allocation rules for support, network, and platform fees",
            },
            {
                "id": "UUC-14",
                "capability": "Data Ingestion",
                "topic": "Direct Cloud Billing Account Access",
                "question": "Does your organization have direct access to cloud provider billing consoles and automated billing data exports?",
                "description": "Determines whether internal FinOps and finance staff can directly access native cloud billing portals and raw export pipelines without relying on manual handoffs.",
                "metric_type": "Choice: [Direct Automated Console & Export Access / Read-Only Console Access Only / Requested Manually via Intermediary / No Direct Access]",
                "guidance": "Crawl: No direct access or manual requests | Walk: Read-only console access | Run: Direct console and automated billing export pipeline access.",
                "target_field": "domains.cost_allocation_and_metadata.reseller_billing_access",
                "maturity_field": None,
                "choices": ["Direct Automated Console & Export Access", "Read-Only Console Access Only", "Requested Manually via Intermediary", "No Direct Access"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Direct Automated Console & Export Access","Run", IF(I{row}="Read-Only Console Access Only","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Cloud billing IAM permissions / automated CUR, Azure Cost Export, or GCP BigQuery Billing export config",
            },
            {
                "id": "UUC-15",
                "capability": "Data Ingestion",
                "aliases": ["UUC-15"],
                "topic": "Billing Data Granularity (Resource-Level vs. Aggregated)",
                "question": "Is your available cloud billing data detailed at the individual resource and hourly/daily usage-line level, or only provided as aggregated monthly summaries?",
                "description": "Checks whether your billing data contains enough detail (resource IDs, tags, usage types) to pinpoint specific wasteful workloads and attribute costs accurately, versus high-level invoice totals.",
                "metric_type": "Choice: [Resource-Level Hourly/Daily Line Items / Service & Account Level Only / Monthly Aggregated Invoice Summary Only / Unavailable]",
                "guidance": "Crawl: Monthly summary only | Walk: Account/service level only | Run: Full resource-level hourly or daily billing line items with tags.",
                "target_field": "domains.cost_allocation_and_metadata.billing_data_granularity",
                "maturity_field": None,
                "choices": ["Resource-Level Hourly/Daily Line Items", "Service & Account Level Only", "Monthly Aggregated Invoice Summary Only", "Unavailable"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Resource-Level Hourly/Daily Line Items","Run", IF(I{row}="Service & Account Level Only","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Sample billing export schema confirming ResourceId, Tags/Labels, and hourly/daily UsageQuantity columns",
            },
            {
                "id": "UUC-16",
                "capability": "Data Ingestion",
                "aliases": ["UUC-16"],
                "topic": "Reseller / Managed Service Provider (CMSP) Billing Control",
                "question": "Does a cloud reseller or Managed Service Provider (CMSP) control access to your billing accounts or restrict visibility into raw cloud provider cost data?",
                "description": "Identifies whether third-party procurement or managed service contracts hide raw discounts, restrict native billing tools, or require clear RACI agreements before FinOps optimization can happen.",
                "metric_type": "Choice: [Direct CSP Relationship (No Restrictions) / Reseller/CMSP with Full Raw Data Access / Reseller/CMSP with Partial Portal Access / Reseller/CMSP Restricts Billing Visibility]",
                "guidance": "Crawl: Reseller restricts raw cost visibility | Walk: Partial reseller portal access | Run: Direct CSP billing or reseller/CMSP contract guaranteeing full raw data access.",
                "target_field": "domains.cost_allocation_and_metadata.reseller_cmsp_control",
                "maturity_field": None,
                "choices": ["Direct CSP Relationship (No Restrictions)", "Reseller/CMSP with Full Raw Data Access", "Reseller/CMSP with Partial Portal Access", "Reseller/CMSP Restricts Billing Visibility"],
                "maturity_formula": '=IF(I{row}="","", IF(OR(I{row}="Direct CSP Relationship (No Restrictions)",I{row}="Reseller/CMSP with Full Raw Data Access"),"Run", IF(I{row}="Reseller/CMSP with Partial Portal Access","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Cloud Reseller / EA / MCA / CMSP contract addendum documenting billing data access rights",
            },
            {
                "id": "UUC-17",
                "capability": "Data Ingestion",
                "aliases": ["UUC-17"],
                "topic": "Billing Data Availability & Latency",
                "question": "How quickly does updated cloud billing and usage data become available to FinOps and engineering teams?",
                "description": "Measures the lag between when cloud resources are consumed and when teams can see those costs—faster visibility enables rapid anomaly detection and prevents end-of-month bill shock.",
                "metric_type": "Choice: [Near Real-Time / Daily (<24h) / Every Few Days (2-5 Days) / Weekly / Monthly After Invoice Close]",
                "guidance": "Crawl: Monthly after invoice close | Walk: Weekly or 2-5 day lag | Run: Daily (<24h) or near real-time billing data ingestion.",
                "target_field": "domains.cost_allocation_and_metadata.billing_data_latency",
                "maturity_field": None,
                "choices": ["Near Real-Time / Daily (<24h)", "Every Few Days (2-5 Days)", "Weekly", "Monthly After Invoice Close"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Near Real-Time / Daily (<24h)","Run", IF(OR(I{row}="Every Few Days (2-5 Days)",I{row}="Weekly"),"Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Data pipeline schedule or FinOps platform last-refresh timestamp log",
            },
            {
                "id": "UUC-10",
                "capability": "Allocation",
                "aliases": ["AI-01"],
                "topic": "AI / GenAI & GPU Spend Tracking",
                "question": "How granularly is AI, LLM token consumption, and GPU inference/training spend tracked and attributed?",
                "description": "Measures visibility into rapidly growing AI, GenAI API token, and GPU compute spend so costs can be attributed to individual models, products, and business features.",
                "metric_type": "Choice: [Per-Model / Per-Feature Token Attribution / Per-Project / GPU Cluster Allocation / Central Pooled AI Budget / Untracked in General Cloud Spend / Not Applicable (No Material AI / GPU Workloads)]",
                "guidance": "Crawl: Untracked or central pooled budget | Walk: Per-project/cluster allocation | Run: Per-model and per-feature token attribution (choose Not Applicable if no material AI/GPU spend).",
                "target_field": "domains.ai_and_data_platforms.ai_spend_tracking_granularity",
                "maturity_field": "domains.ai_and_data_platforms.maturity",
                "choices": [
                    "Per-Model / Per-Feature Token Attribution",
                    "Per-Project / GPU Cluster Allocation",
                    "Central Pooled AI Budget",
                    "Untracked in General Cloud Spend",
                    "Not Applicable (No Material AI / GPU Workloads)",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable (No Material AI / GPU Workloads)","N/A", IF(I{row}="Per-Model / Per-Feature Token Attribution","Run", IF(I{row}="Per-Project / GPU Cluster Allocation","Walk","Crawl"))))',
                "scope": "AI & GenAI",
                "confidence_default": "Medium",
                "evidence_example": "OpenAI / Bedrock / Vertex AI project telemetry logs with application tagging",
            },
            {
                "id": "UUC-18",
                "capability": "Reporting & Analytics",
                "aliases": ["UUC-18"],
                "topic": "TBM, Application Portfolio & Product P&L Cost Mapping",
                "question": "Are cloud costs mapped to an enterprise application portfolio, business capabilities, or product P&L (such as a TBM taxonomy)?",
                "description": "Assesses whether cloud spend is translated beyond raw technical accounts and tags into business-level reporting (Technology Business Management / TBM taxonomy, application portfolio, or product P&L) so CIO/CFO and product owners see true total cost of ownership.",
                "metric_type": "Choice: [Automated TBM / Product P&L Attribution (Near Real-Time) / Mapped to App Portfolio / Business Capabilities (Monthly) / Manual Mapping to IT Cost Centers Only / No Business / Application Portfolio Mapping]",
                "guidance": "Crawl: No mapping or manual IT cost centers only | Walk: Monthly mapping to application portfolio/business capabilities | Run: Automated TBM / Product P&L attribution.",
                "target_field": "domains.cost_allocation_and_metadata.tbm_product_pnl_mapping",
                "maturity_field": None,
                "choices": [
                    "Automated TBM / Product P&L Attribution (Near Real-Time)",
                    "Mapped to App Portfolio / Business Capabilities (Monthly)",
                    "Manual Mapping to IT Cost Centers Only",
                    "No Business / Application Portfolio Mapping",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated TBM / Product P&L Attribution (Near Real-Time)","Run", IF(I{row}="Mapped to App Portfolio / Business Capabilities (Monthly)","Walk","Crawl")))',
                "scope": "Cloud Infrastructure / TBM",
                "confidence_default": "High",
                "evidence_example": "Apptio / TBM taxonomy mapping, CMDB application portfolio IDs, or Product P&L FinOps BI report",
            },
            {
                "id": "UUC-11",
                "capability": "Anomaly Management",
                "aliases": ["BF-05"],
                "topic": "Budget Alerting & Anomaly Detection",
                "question": "What automated mechanisms are configured to alert on anomalous spend spikes?",
                "description": "Assesses how quickly unexpected cost spikes (such as runaway jobs or misconfigured autoscaling) are detected and routed to the responsible team.",
                "metric_type": "Choice: [Real-time ML Anomaly Detection (<2h) / Daily Cloud Provider Alerts / Weekly/Monthly Digest / Manual Invoice Check]",
                "guidance": "Crawl: Manual invoice check | Walk: Static threshold alerts | Run: Real-time ML anomaly detection (<2h SLA).",
                "target_field": "domains.budgeting_and_forecasting.budget_alerting_mechanisms",
                "maturity_field": None,
                "choices": ["Real-time ML Anomaly Detection (<2h)", "Daily Cloud Provider Alerts", "Weekly/Monthly Digest", "Manual Invoice Check"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Real-time ML Anomaly Detection (<2h)","Run", IF(I{row}="Daily Cloud Provider Alerts","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "AWS Cost Anomaly Detection SNS topic / Azure Cost Alerts webhook / GCP Pub/Sub subscriber",
            },
            {
                "id": "UUC-12",
                "capability": "Anomaly Management",
                "aliases": ["BF-07"],
                "topic": "Anomaly Resolution SLA",
                "question": "What is the targeted SLA to detect, triage, and resolve unexpected spend anomalies?",
                "description": "Measures how rapidly teams investigate and remediate cost anomalies once an alert fires, limiting the financial blast radius of accidental overspend.",
                "metric_type": "Hours [e.g. Same Day (<8h), <24h, 48-72h]",
                "guidance": "Crawl: >72h | Walk: 24h-48h | Run: <8h triage SLA.",
                "target_field": "domains.budgeting_and_forecasting.anomaly_resolution_sla_hours",
                "maturity_field": None,
                "choices": ["Same Day (<8h)", "Next Business Day (<24h)", "2-3 Days (48-72h)", "Weekly or Greater (>72h)"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Same Day (<8h)","Run", IF(I{row}="Next Business Day (<24h)","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "Medium",
                "evidence_example": "PagerDuty / OpsGenie FinOps escalation policy and runbook",
            },
        ],
    },
    {
        "tab_id": "quantify_business_value",
        "title": "Quantify Business Value",
        "has_capability_column": True,
        "tab_color": "0D9488",
        "banner": "FINOPS DOMAIN 2: QUANTIFY BUSINESS VALUE (UNIT ECONOMICS, BUDGETING & FORECASTING)",
        "phase": "Inform",
        "domain": "Quantify Business Value",
        "items": [
            {
                "id": "QBV-08",
                "capability": "Unit Economics",
                "aliases": ["UE-01"],
                "topic": "Primary Cloud Unit Metric Definition",
                "question": "What is your primary unit cost metric (e.g. Cost per Active User, Cost per 1k API Calls, Cost per Order)?",
                "description": "Identifies the headline business metric used to connect cloud infrastructure cost to business value output, distinguishing healthy growth-driven spend from inefficiency.",
                "metric_type": "Unit Metric Name [e.g. Cost per Active Shipment]",
                "guidance": "Correlates infrastructure expenditure with business volume output.",
                "target_field": "domains.unit_economics_and_kpis.primary_unit_metrics",
                "maturity_field": "domains.unit_economics_and_kpis.maturity",
                "maturity_formula": '="N/A"',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Product KPI catalog or BI Executive dashboard",
            },
            {
                "id": "QBV-09",
                "capability": "Unit Economics",
                "aliases": ["QBV-09"],
                "topic": "Additional Unit & Cloud Cost Metrics Tracked",
                "question": "What other cloud unit or efficiency cost metrics does the organization track (e.g. Cost per Customer, Cost per Transaction, Cost per Workload, Cost per API Call)? List all that apply.",
                "description": "Captures secondary and workload-specific cost metrics used alongside your primary unit KPI so multiple product lines, APIs, and environments are evaluated accurately.",
                "metric_type": "Multi-Value List [e.g. Cost per Customer, Cost per Transaction, Cost per Workload]",
                "guidance": "Document all additional unit/cost metrics monitored across product, engineering, and finance.",
                "target_field": "domains.unit_economics_and_kpis.additional_unit_metrics",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "Medium",
                "evidence_example": "FinOps KPI catalog, product margin dashboards, or engineering cost scorecards",
            },
            {
                "id": "QBV-10",
                "capability": "Unit Economics",
                "aliases": ["UE-02"],
                "topic": "Unit Cost Tracking Maturity",
                "question": "How automated is the calculation and tracking of your primary unit economic metrics?",
                "description": "Assesses whether unit cost metrics are produced automatically in live dashboards by joining billing and business telemetry, or compiled manually in periodic spreadsheets.",
                "metric_type": "Choice: [Automated Daily Unit Telemetry / Monthly Static Ratio Calculation / Ad-Hoc / Quarterly Estimate / Not Tracked]",
                "guidance": "Crawl: Not tracked or ad-hoc | Walk: Monthly spreadsheet | Run: Automated daily telemetry dashboard.",
                "target_field": "domains.unit_economics_and_kpis.unit_economic_tracking_maturity",
                "maturity_field": None,
                "choices": ["Automated Daily Unit Telemetry", "Monthly Static Ratio Calculation", "Ad-Hoc / Quarterly Estimate", "Not Tracked"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Daily Unit Telemetry","Run", IF(I{row}="Monthly Static Ratio Calculation","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "Medium",
                "evidence_example": "Looker / PowerBI / Tableau scheduled pipeline joining cloud cost with transactional DB",
            },
            {
                "id": "QBV-06",
                "capability": "KPIs & Benchmarking",
                "aliases": ["QBV-06"],
                "topic": "Active Monitoring, Decision Influence & Management Reporting of Cost Metrics",
                "question": "Across your tracked cloud cost metrics, which ones are actively monitored, used to influence engineering/product decisions, and reported to senior management?",
                "description": "Evaluates whether your tracked cost metrics are genuinely actionable—actively watched, influencing architecture/pricing decisions, and shared with leadership—rather than passive reference numbers.",
                "metric_type": "Choice: [Actively Monitored & Drives Decisions & Executive Reporting / Monitored & Reported to Management / Tracked Internally Only (Limited Decision Impact) / Not Actively Monitored]",
                "guidance": "Crawl: Not actively monitored or no decision impact | Walk: Reported to management with limited decision use | Run: Actively monitored, drives engineering/business decisions, and reported to leadership.",
                "target_field": "domains.unit_economics_and_kpis.cost_metrics_governance_and_usage",
                "maturity_field": None,
                "choices": [
                    "Actively Monitored & Drives Decisions & Executive Reporting",
                    "Monitored & Reported to Management",
                    "Tracked Internally Only (Limited Decision Impact)",
                    "Not Actively Monitored",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Actively Monitored & Drives Decisions & Executive Reporting","Run", IF(I{row}="Monitored & Reported to Management","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "Medium",
                "evidence_example": "Monthly executive business review packs, product pricing models, and sprint prioritization logs",
            },
            {
                "id": "QBV-11",
                "capability": "Unit Economics",
                "aliases": ["UE-03"],
                "topic": "Unit Cost Trend Over Defined Reporting Period",
                "question": "Over a defined reporting period (specify Last 3 Months, Last 6 Months, or Last 12 Months), has your unit cost metric been trending downward (improving efficiency) as business volume scales?",
                "description": "Measures whether marginal cloud cost per business unit is improving or worsening over an explicit, consistent reporting timeframe (Last 3, 6, or 12 months).",
                "metric_type": "Choice with Explicit Timeframe [Last 3 / 6 / 12 Months]",
                "guidance": "Crawl: Increasing or unknown over the last 6-12 months | Walk: Flat/stable over the last 6-12 months | Run: Decreasing (improving efficiency) over a defined 3, 6, or 12 month reporting window.",
                "target_field": "domains.unit_economics_and_kpis.unit_cost_trend",
                "maturity_field": None,
                "choices": [
                    "Decreasing / Improving (Last 12 Months)",
                    "Decreasing / Improving (Last 6 Months)",
                    "Decreasing / Improving (Last 3 Months)",
                    "Flat / Stable (Last 6-12 Months)",
                    "Increasing / Degrading (Last 6-12 Months)",
                    "Unknown / No Timeframe Tracked",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(OR(I{row}="Decreasing / Improving (Last 12 Months)",I{row}="Decreasing / Improving (Last 6 Months)",I{row}="Decreasing / Improving (Last 3 Months)"),"Run", IF(I{row}="Flat / Stable (Last 6-12 Months)","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "Medium",
                "evidence_example": "3-, 6-, or 12-month unit cost and gross margin trend report",
            },
            {
                "id": "QBV-02",
                "capability": "Forecasting",
                "aliases": ["BF-01"],
                "topic": "Forecast Update Cadence",
                "question": "How frequently are cloud cost forecasts updated?",
                "description": "Measures how often cloud spend projections are refreshed so finance and engineering can respond promptly to workload growth or architectural changes.",
                "metric_type": "Choice: [Daily Dynamic / Weekly / Monthly Rolling / Quarterly Refresh / Annual Static]",
                "guidance": "Crawl: Annual spreadsheet | Walk: Quarterly refresh | Run: Monthly rolling dynamic forecast.",
                "target_field": "domains.budgeting_and_forecasting.forecasting_cadence",
                "maturity_field": "domains.budgeting_and_forecasting.maturity",
                "choices": ["Daily Dynamic", "Weekly", "Monthly Rolling", "Quarterly Refresh", "Annual Static"],
                "maturity_formula": '=IF(I{row}="","", IF(OR(I{row}="Daily Dynamic",I{row}="Weekly",I{row}="Monthly Rolling"),"Run", IF(I{row}="Quarterly Refresh","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Finance planning calendar / Anaplan or Adaptive Insights model cadence",
            },
            {
                "id": "QBV-03",
                "capability": "Forecasting",
                "aliases": ["QBV-03"],
                "topic": "Data Inputs Driving Forecast Updates",
                "question": "What data inputs are used to update cloud cost forecasts (e.g. Historical Spend, Business Forecasts, Project Plans, Application Growth, Seasonal Factors, Capacity Planning)?",
                "description": "Evaluates whether forecasts are merely simple extrapolations of past cloud bills or driver-based models incorporating business demand, new projects, seasonality, and engineering capacity plans.",
                "metric_type": "Choice / Inputs [Historical, Business, Projects, Growth, Seasonality, Capacity]",
                "guidance": "Crawl: Ad-hoc or historical spend trend only | Walk: Historical spend + project/application growth plans | Run: Multi-driver model combining historical spend, business forecasts, projects, seasonality, and capacity planning.",
                "target_field": "domains.budgeting_and_forecasting.forecast_driver_inputs",
                "maturity_field": None,
                "choices": [
                    "Multi-Driver (Historical + Business + Projects + Growth + Seasonality + Capacity)",
                    "Historical Spend + Project / Application Growth Plans",
                    "Historical Spend Trend Only",
                    "Ad-Hoc / Rough Estimates",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Multi-Driver (Historical + Business + Projects + Growth + Seasonality + Capacity)","Run", IF(I{row}="Historical Spend + Project / Application Growth Plans","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Cloud forecast model inputs documentation / FP&A driver-based assumptions sheet",
            },
            {
                "id": "QBV-04",
                "capability": "Forecasting",
                "aliases": ["BF-02"],
                "topic": "Forecast Planning Horizon",
                "question": "What is the forward planning horizon for cost forecasts?",
                "description": "Captures how far ahead cloud spend is projected so multi-quarter budgets and 1-year/3-year commitment purchases are backed by reliable demand visibility.",
                "metric_type": "Planning Horizon [e.g. 3 Months / 6 Months / 12 Months Rolling / 24 Months]",
                "guidance": "Industry standard: 12-month rolling forecast integrated with engineering roadmaps.",
                "target_field": "domains.budgeting_and_forecasting.forecast_horizon",
                "maturity_field": None,
                "choices": ["3 Months", "6 Months", "12 Months Rolling", "24 Months"],
                "maturity_formula": '=IF(I{row}="","", IF(OR(I{row}="12 Months Rolling",I{row}="24 Months"),"Run", IF(I{row}="6 Months","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Rolling FP&A budget spreadsheet or financial forecasting system",
            },
            {
                "id": "QBV-05",
                "capability": "Forecasting",
                "aliases": ["BF-03"],
                "topic": "Forecast-to-Actual Variance Rate (%)",
                "question": "On average, what is your historical variance percentage between forecasted cloud spend and actual invoices?",
                "description": "Measures forecasting accuracy by comparing predicted cloud spend against actual billed invoices—tighter variance improves CFO confidence and reduces surprise overruns.",
                "metric_type": "Variance (%) [e.g. 8%]",
                "guidance": "Crawl: >20% variance | Walk: 10%-15% variance | Run: <5% variance.",
                "target_field": "domains.budgeting_and_forecasting.historical_variance_percentage",
                "maturity_field": None,
                "maturity_formula": _pct_lower_formula(5, 15, norm_col="I"),
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Monthly variance analysis deck presented to Finance Committee",
            },
            {
                "id": "QBV-01",
                "capability": "Budgeting",
                "aliases": ["QBV-01"],
                "topic": "Cloud Provider Budget Controls (Alerting vs. Enforcement)",
                "question": "Are cloud provider budget mechanisms (e.g. AWS Budgets, Azure Budgets, GCP Billing Budgets) used to control spending, and are they enforced or alert-only?",
                "description": "Determines whether native cloud budgets actively prevent overspend through approvals or automated enforcement actions (such as stopping sandbox resources or restricting provisioning) rather than only sending informational alerts.",
                "metric_type": "Choice: [Automated Enforcement / Prevention Controls / Budget Approval Process / Alert-Only Budgets / No Budgets]",
                "guidance": "Crawl: No budgets or alert-only budgets | Walk: Budgets tied to formal approval process | Run: Automated enforcement / preventative budget actions in cloud control plane.",
                "target_field": "domains.budgeting_and_forecasting.budget_governance_controls",
                "maturity_field": None,
                "choices": [
                    "Automated Enforcement / Prevention Controls",
                    "Budget Approval Process",
                    "Alert-Only Budgets",
                    "No Budgets",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Enforcement / Prevention Controls","Run", IF(I{row}="Budget Approval Process","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "AWS Budgets Actions / Azure Budget Action Groups / GCP Billing Budget Pub/Sub automation config",
            },
            {
                "id": "QBV-07",
                "capability": "Planning & Estimating",
                "aliases": ["GC-05"],
                "topic": "IaC Pre-Deployment Cost Estimation in CI/CD",
                "question": "Are infrastructure pull requests gated by automated pre-deployment cost estimations (e.g. Infracost, Terraform Cloud)?",
                "description": "Measures 'shift-left' cost visibility—showing developers the monthly dollar impact of infrastructure changes directly in pull requests before code is merged.",
                "metric_type": "Choice: [Automated Infracost/Cost-Gating in PRs / Informational Cost Comments in PRs / Post-Deploy Cost Inspection Only / None]",
                "guidance": "Crawl: None | Walk: Informational PR comments | Run: Automated policy blocking PRs exceeding budget delta.",
                "target_field": "domains.organizational_governance_and_culture.iac_cost_estimation_in_cicd",
                "maturity_field": None,
                "choices": ["Automated Infracost/Cost-Gating in PRs", "Informational Cost Comments in PRs", "Post-Deploy Cost Inspection Only", "None"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Infracost/Cost-Gating in PRs","Run", IF(I{row}="Informational Cost Comments in PRs","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "GitHub Actions / GitLab CI pipeline yaml showing Infracost step",
            },
            {
                "id": "QBV-12",
                "capability": "Unit Economics",
                "aliases": ["AI-02"],
                "topic": "AI Unit Cost Metric (Cost per 1k Tokens or Query)",
                "question": "Is there a defined and monitored unit economic metric for GenAI workloads (e.g. Cost per 1,000 prompt/completion tokens or cost per search query)?",
                "description": "Checks whether AI/GenAI features have measurable unit economics and rate/anomaly controls to prevent runaway inference bills as adoption scales.",
                "metric_type": "Choice: [Monitored Continuously with Anomaly Gating / Calculated Periodically in BI Dashboards / Target Defined But Not Monitored / None / Not Applicable (No Material AI / LLM Workloads)]",
                "guidance": "Crawl: None | Walk: Calculated periodically | Run: Monitored continuously with rate-limit and anomaly gating (choose Not Applicable if no material AI/LLM workloads).",
                "target_field": "domains.ai_and_data_platforms.ai_unit_cost_metric",
                "maturity_field": None,
                "choices": [
                    "Monitored Continuously with Anomaly Gating",
                    "Calculated Periodically in BI Dashboards",
                    "Target Defined But Not Monitored",
                    "None",
                    "Not Applicable (No Material AI / LLM Workloads)",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable (No Material AI / LLM Workloads)","N/A", IF(I{row}="Monitored Continuously with Anomaly Gating","Run", IF(I{row}="Calculated Periodically in BI Dashboards","Walk","Crawl"))))',
                "scope": "AI & GenAI",
                "confidence_default": "Medium",
                "evidence_example": "LangSmith / Arize / Helicone LLM observability unit cost report",
            },
        ],
    },
    {
        "tab_id": "manage_practice",
        "title": "Manage FinOps Practice",
        "has_capability_column": True,
        "tab_color": "4F46E5",
        "banner": "FINOPS DOMAIN 4: MANAGE THE FINOPS PRACTICE (GOVERNANCE, OPERATIONS & CHARGEBACK)",
        "phase": "Operate",
        "domain": "Manage the FinOps Practice",
        "items": [
            {
                "id": "MGT-05",
                "capability": "FinOps Practice Operations",
                "aliases": ["GC-01"],
                "topic": "FinOps Operating Model Structure",
                "question": "What operating model describes your cloud cost management function?",
                "description": "Identifies how cloud financial accountability is structured across Finance, Engineering, and Cloud Platform teams (central hub-and-spoke CoE vs. part-time or ad-hoc ownership).",
                "metric_type": "Choice: [Dedicated Central FinOps Hub + Guild Champions / Part-Time Cloud Platform Lead / Distributed Engineering Ownership / No Formal FinOps Team]",
                "guidance": "Crawl: No formal team | Walk: Part-time assignment | Run: Dedicated central FinOps CoE + distributed guild champions.",
                "target_field": "domains.organizational_governance_and_culture.finops_operating_model",
                "maturity_field": "domains.organizational_governance_and_culture.maturity",
                "choices": ["Dedicated Central FinOps Hub + Guild Champions", "Part-Time Cloud Platform Lead", "Distributed Engineering Ownership", "No Formal FinOps Team"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Dedicated Central FinOps Hub + Guild Champions","Run", IF(I{row}="Part-Time Cloud Platform Lead","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "FinOps Team Charter / Corporate Org Chart",
            },
            {
                "id": "MGT-06",
                "capability": "FinOps Practice Operations",
                "aliases": ["MGT-06"],
                "topic": "Dedicated FinOps Function Ownership",
                "question": "Do you have a dedicated FinOps function to keep track of cloud spend, costing, and ongoing optimization?",
                "description": "Directly assesses whether there is a formally chartered, dedicated FinOps function accountable for continuous cloud spend tracking, cost allocation, and optimization rather than relying on informal side-of-desk effort.",
                "metric_type": "Choice: [Dedicated Chartered FinOps Function / Formal Part-Time / Virtual Function / Informal Shared Responsibility / No Dedicated Function]",
                "guidance": "Crawl: No dedicated function or informal shared effort | Walk: Formal part-time or virtual FinOps function | Run: Dedicated chartered FinOps function with clear mandate and KPIs.",
                "target_field": "domains.organizational_governance_and_culture.dedicated_finops_function_status",
                "maturity_field": None,
                "choices": [
                    "Dedicated Chartered FinOps Function",
                    "Formal Part-Time / Virtual Function",
                    "Informal Shared Responsibility",
                    "No Dedicated Function",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Dedicated Chartered FinOps Function","Run", IF(I{row}="Formal Part-Time / Virtual Function","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "FinOps Function Mandate, Role Descriptions, and Governance Charter",
            },
            {
                "id": "MGT-07",
                "capability": "FinOps Practice Operations",
                "aliases": ["GC-02"],
                "topic": "Dedicated FinOps Headcount (FTEs)",
                "question": "How many full-time equivalents (FTEs) are dedicated to FinOps, cloud financial architecture, and rate optimization?",
                "description": "Measures dedicated staffing capacity committed to running cloud financial operations, tooling, and rate/workload optimization programs.",
                "metric_type": "Number [e.g. 2 FTEs]",
                "guidance": "Crawl: 0 FTE | Walk: 0.5-1 FTE | Run: >=2 dedicated FTEs (context-dependent; smaller orgs may override with rationale).",
                "target_field": "domains.organizational_governance_and_culture.dedicated_finops_headcount",
                "maturity_field": None,
                "maturity_formula": _count_higher_formula(0.5, 2, norm_col="I"),
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "HR headcount allocation roster",
            },
            {
                "id": "MGT-03",
                "capability": "FinOps Education & Enablement",
                "aliases": ["GC-03"],
                "topic": "Cloud Cost Management & FinOps Trained / Certified Staff Count",
                "question": "How many engineers, architects, and finance team members hold formal cloud cost management or FinOps certifications or training (e.g. cloud provider cost management, FinOps, or IT financial management)?",
                "description": "Measures organizational capability by counting staff across engineering, architecture, and finance who have completed recognized cloud cost management, cloud economics, or FinOps training/certifications (not limited to any single vendor or body).",
                "metric_type": "Integer Count [e.g. 4]",
                "guidance": "Crawl: 0 | Walk: 1-3 trained/certified staff | Run: >=4 trained or certified cloud cost practitioners across engineering and finance.",
                "target_field": "domains.organizational_governance_and_culture.focp_certified_engineers_count",
                "maturity_field": None,
                "maturity_formula": _count_higher_formula(1, 4, norm_col="I"),
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Cloud cost management / FinOps certification records, LMS completion reports, or training roster",
            },
            {
                "id": "MGT-04",
                "capability": "FinOps Education & Enablement",
                "aliases": ["GC-04"],
                "topic": "Engineering FinOps Enablement & Training Cadence",
                "question": "How regularly are engineering teams trained on cost-aware cloud architecture patterns and waste elimination?",
                "description": "Evaluates how consistently engineers receive practical enablement on designing cost-efficient cloud systems and acting on optimization recommendations.",
                "metric_type": "Choice: [Quarterly Mandatory FinOps Workshops / Annual Training Webinar / Self-Service Wiki Only / None]",
                "guidance": "Crawl: None | Walk: Annual webinar | Run: Quarterly interactive workshops with architectural reviews.",
                "target_field": "domains.organizational_governance_and_culture.enablement_and_training",
                "maturity_field": None,
                "choices": ["Quarterly Mandatory FinOps Workshops", "Annual Training Webinar", "Self-Service Wiki Only", "None"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Quarterly Mandatory FinOps Workshops","Run", IF(I{row}="Annual Training Webinar","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "Medium",
                "evidence_example": "L&D workshop attendance log and slide deck repository",
            },
            {
                "id": "MGT-08",
                "capability": "Governance, Policy & Risk",
                "aliases": ["MGT-08"],
                "topic": "Pre-Deployment Cloud Cost Approval Model",
                "question": "Do deployments of cloud services require cost approval prior to deployment, or do they draw from a pre-allocated budget with spending controls?",
                "description": "Evaluates how financial authorization works before cloud infrastructure is provisioned—comparing automated pre-allocated budget guardrails, manual pre-deployment approvals, and uncontrolled self-service.",
                "metric_type": "Choice: [Automated Approval & Pre-Allocated Budget Controls / Pre-Approved Budget Model / Manual Approval Model / No Controls]",
                "guidance": "Crawl: No controls | Walk: Manual cost approval or pre-approved budget without automation | Run: Automated approval controls tied to pre-allocated team/project budgets.",
                "target_field": "domains.organizational_governance_and_culture.deployment_cost_approval_model",
                "maturity_field": None,
                "choices": [
                    "Automated Approval & Pre-Allocated Budget Controls",
                    "Pre-Approved Budget Model",
                    "Manual Approval Model",
                    "No Controls",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Approval & Pre-Allocated Budget Controls","Run", IF(OR(I{row}="Pre-Approved Budget Model",I{row}="Manual Approval Model"),"Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Cloud service intake / FinOps approval workflow policy or CI/CD budget-gate configuration",
            },
            {
                "id": "MGT-09",
                "capability": "Governance, Policy & Risk",
                "aliases": ["GC-07"],
                "topic": "Cloud Policy Enforcement Guardrails (SKU & Sizing)",
                "question": "What control plane guardrails prevent provisioning unauthorized expensive instances (e.g. p4de.24xlarge, M-series)?",
                "description": "Checks whether automated policies block or alert on unusually expensive compute sizes and instance families before they generate major unexpected bills.",
                "metric_type": "Choice: [Preventative Deny Policies (SCPs/Azure Policy) / Automated Detective Remediation (AWS Config/CSPM) / Email Warnings to Resource Creators / No Policy Enforcement]",
                "guidance": "Crawl: No enforcement | Walk: Detective alerts | Run: Preventative deny policies blocking unauthorized SKUs.",
                "target_field": "domains.organizational_governance_and_culture.cloud_policy_guardrails",
                "maturity_field": None,
                "choices": ["Preventative Deny Policies (SCPs/Azure Policy)", "Automated Detective Remediation (AWS Config/CSPM)", "Email Warnings to Resource Creators", "No Policy Enforcement"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Preventative Deny Policies (SCPs/Azure Policy)","Run", IF(I{row}="Automated Detective Remediation (AWS Config/CSPM)","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "AWS Organizations SCP JSON or Azure Policy Definition denying disallowed instance types",
            },
            {
                "id": "MGT-10",
                "capability": "Governance, Policy & Risk",
                "aliases": ["MGT-10"],
                "topic": "Control Plane Service Allowlist / Denylist Guardrails",
                "question": "Do control plane guardrails (allowlists/denylists via AWS SCPs, Azure Policy, or GCP Org Policies) automatically control what types of cloud services and resources can be deployed?",
                "description": "Evaluates preventative platform governance—whether automated allowlists/denylists restrict deployment strictly to approved cloud services, regions, and resource types across accounts.",
                "metric_type": "Choice: [Automated Preventative Allowlist/Denylist (All Accounts) / Partial Service Guardrails (Prod or High-Cost Only) / Detective / Alert-Only Policies / No Service Guardrails]",
                "guidance": "Crawl: No service guardrails or alert-only | Walk: Partial allowlist/denylist guardrails | Run: Automated preventative allowlist/denylist policies enforced across all cloud accounts via SCP/Azure Policy/GCP Org Policy.",
                "target_field": "domains.organizational_governance_and_culture.service_allowlist_denylist_guardrails",
                "maturity_field": None,
                "choices": [
                    "Automated Preventative Allowlist/Denylist (All Accounts)",
                    "Partial Service Guardrails (Prod or High-Cost Only)",
                    "Detective / Alert-Only Policies",
                    "No Service Guardrails",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Preventative Allowlist/Denylist (All Accounts)","Run", IF(I{row}="Partial Service Guardrails (Prod or High-Cost Only)","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "AWS Organizations SCPs, Azure Policy Allowed Resource Types, or GCP Organization Policy constraints",
            },
            {
                "id": "MGT-02",
                "capability": "Executive Strategy Alignment",
                "aliases": ["GC-08"],
                "topic": "Executive FinOps Review & KPI Dashboard Cadence",
                "question": "How frequently do CTO, CIO, and business unit leaders meet to review cloud unit metrics and optimization progress?",
                "description": "Measures executive visibility and sponsorship—regular leadership reviews sustain accountability and unlock cross-functional investments in cloud efficiency.",
                "metric_type": "Choice: [Monthly Executive Dashboard & Review / Quarterly CIO/CFO Review / Ad-Hoc Budget Updates / No Executive Reporting]",
                "guidance": "Crawl: None | Walk: Quarterly review | Run: Monthly cross-functional executive steering committee with KPI dashboards.",
                "target_field": "domains.organizational_governance_and_culture.executive_reporting_cadence",
                "maturity_field": None,
                "choices": ["Monthly Executive Dashboard & Review", "Quarterly CIO/CFO Review", "Ad-Hoc Budget Updates", "No Executive Reporting"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Monthly Executive Dashboard & Review","Run", IF(I{row}="Quarterly CIO/CFO Review","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Executive Monthly FinOps Steering Committee Agenda & Minutes",
            },
            {
                "id": "MGT-01",
                "capability": "Automation, Tools & Services",
                "aliases": ["MGT-01"],
                "topic": "Security Review, Data Classification & FinOps Tool Approval",
                "question": "Has your security team reviewed the data classification of your cloud billing data and formally approved which cloud-native or third-party FinOps tools can be used?",
                "description": "Checks whether Information Security has classified cloud billing exports and completed security reviews to approve native billing tools and any third-party FinOps platforms before onboarding them.",
                "metric_type": "Choice: [Security Approved for Native & Third-Party Tools / Native Cloud Tools Approved Only / Security Review In Progress / Not Reviewed / Unapproved]",
                "guidance": "Crawl: Not reviewed or unapproved | Walk: Native cloud billing tools approved only | Run: Completed security review and data classification approving both native and third-party FinOps tools.",
                "target_field": "domains.organizational_governance_and_culture.infosec_tool_vetting_status",
                "maturity_field": None,
                "choices": [
                    "Security Approved for Native & Third-Party Tools",
                    "Native Cloud Tools Approved Only",
                    "Security Review In Progress",
                    "Not Reviewed / Unapproved",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Security Approved for Native & Third-Party Tools","Run", IF(I{row}="Native Cloud Tools Approved Only","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "High",
                "evidence_example": "Information Security tool approval record, data classification assessment, or vendor security review sign-off",
            },
            {
                "id": "MGT-11",
                "capability": "Intersecting Disciplines",
                "aliases": ["MGT-11"],
                "topic": "Organizational Change Management (OCM) & Federated BU Pacing",
                "question": "How is FinOps socialized and paced across federated business units, CMSPs, and stakeholder personas (Awareness -> Acceptance -> Adoption -> Advocacy)?",
                "description": "Evaluates how FinOps culture and practices are rolled out across decentralized business units—supporting teams at differing maturity levels rather than issuing top-down mandates.",
                "metric_type": "Choice: [Hub-and-Spoke OCM with Phased KPI Waves / Periodic Lunch & Learns Only / Top-Down Mandates Only / None]",
                "guidance": "Crawl: None or mandates only | Walk: Lunch & learns | Run: Hub-and-spoke change network with phased KPI waves adapted to federated BU maturity.",
                "target_field": "domains.organizational_governance_and_culture.ocm_and_federated_pacing",
                "maturity_field": None,
                "choices": ["Hub-and-Spoke OCM with Phased KPI Waves", "Periodic Lunch & Learns Only", "Top-Down Mandates Only", "None"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Hub-and-Spoke OCM with Phased KPI Waves","Run", IF(I{row}="Periodic Lunch & Learns Only","Walk","Crawl")))',
                "scope": "FinOps Practice & Culture",
                "confidence_default": "Medium",
                "evidence_example": "FinOps Change Network Map, CMSP RACI, and Early-Adopter Pilot Rollout Plan",
            },
            {
                "id": "MGT-12",
                "capability": "Invoicing & Chargeback",
                "aliases": ["MGT-12"],
                "topic": "Invoice Reconciliation, Discounts & Amortized Cost Automation",
                "question": "How automated is your process for reconciling monthly cloud invoices, applying enterprise discounts and credits, and spreading upfront commitment purchases across usage periods (amortized cost)?",
                "description": "Evaluates whether monthly cloud invoices are automatically reconciled with usage reports—correctly reflecting negotiated enterprise discounts, credits, and amortized commitment costs (e.g. spreading a 1-year upfront Reserved Instance across 12 months)—rather than manual spreadsheet checks.",
                "metric_type": "Choice: [Fully Automated Reconciliation & Amortized Reporting / Semi-Automated Monthly Scripts / Manual Spreadsheet / Invoice Review / None]",
                "guidance": "Crawl: Manual invoice review in spreadsheets | Walk: Semi-automated monthly reconciliation scripts | Run: Fully automated pipeline reconciling invoices, discounts/credits, and amortized costs.",
                "target_field": "domains.cost_allocation_and_metadata.billing_data_normalization",
                "maturity_field": None,
                "choices": ["Fully Automated Reconciliation & Amortized Reporting", "Semi-Automated Monthly Scripts", "Manual Spreadsheet / Invoice Review", "None"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Fully Automated Reconciliation & Amortized Reporting","Run", IF(I{row}="Semi-Automated Monthly Scripts","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Automated dbt / BigQuery / FinOps tool invoice reconciliation report showing gross vs. net amortized charges",
            },
        ],
    },
    {
        "tab_id": "optimize_rates",
        "title": "Optimize - Rates & Commit",
        "has_capability_column": True,
        "tab_color": "D97706",
        "banner": "FINOPS DOMAIN 3A: OPTIMIZE RATES & COMMITMENT LIFECYCLE",
        "phase": "Optimize",
        "domain": "Optimize Usage & Cost",
        "items": [
            {
                "id": "OPT-RATE-04",
                "capability": "Rate Optimization",
                "aliases": ["RO-01"],
                "topic": "Current Compute Commitment Coverage (%)",
                "question": "What percentage of steady-state eligible compute/database spend is covered by commitment discounts (Savings Plans, Reserved Instances, or Committed Use Discounts)?",
                "description": "Measures how much of your predictable, always-on compute and database usage benefits from lower commitment pricing instead of paying full on-demand rates.",
                "metric_type": "Percentage (%) [e.g. 74%]",
                "guidance": "Crawl: <50% | Walk: 50%-75% | Run: >75% coverage of steady-state baseline.",
                "target_field": "domains.rate_optimization.commitment_coverage_percentage",
                "maturity_field": "domains.rate_optimization.maturity",
                "maturity_formula": _pct_formula(50, 75, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS Cost Explorer Savings Plans Coverage report / Azure Advisor / GCP CUD console",
            },
            {
                "id": "OPT-RATE-05",
                "capability": "Rate Optimization",
                "aliases": ["RO-03"],
                "topic": "Reserved Instance / Savings Plan Utilization Rate (%)",
                "question": "What is the utilization rate of your purchased cloud commitments (AWS Reserved Instance / Savings Plan Utilization, Azure Reservation Utilization, or GCP CUD Consumption)?",
                "description": "Measures how much of your already-purchased Reserved Instances, Savings Plans, or CUDs is actually consumed by running workloads—ensuring you are not paying for unused commitment capacity.",
                "metric_type": "Percentage (%) [e.g. 96%]",
                "guidance": "Crawl: <85% (underutilized/wasted commitments) | Walk: 85%-94% | Run: >=95% Reserved Instance / Savings Plan utilization.",
                "target_field": "domains.rate_optimization.commitment_utilization_percentage",
                "maturity_field": None,
                "maturity_formula": _pct_formula(85, 95, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS Savings Plans & RI Utilization report / Azure Reservation Utilization / GCP CUD consumption report",
            },
            {
                "id": "OPT-RATE-06",
                "capability": "Rate Optimization",
                "aliases": ["RO-04"],
                "topic": "Commitment Types, Duration & Flexibility Mix",
                "question": "How do you combine different commitment types and durations (e.g. flexible 1-year and 3-year Savings Plans for baseline compute vs. workload-specific Reserved Instances or CUDs)?",
                "description": "Assesses how your discount commitments are structured across types (flexible vs. instance-specific), contract lengths (1-year vs. 3-year), and workload coverage to balance maximum savings with architectural flexibility.",
                "metric_type": "Choice: [Layered 3-Yr/1-Yr Mix / 1-Year Only (Conservative) / 3-Year Only (Aggressive) / Ad-Hoc / Single Commitment / None]",
                "guidance": "Crawl: None or ad-hoc purchases | Walk: 1-year only or 3-year only | Run: Layered mix of flexible 3-year baseline commitments plus 1-year commitments for variable usage.",
                "target_field": "domains.rate_optimization.commitment_portfolio_mix",
                "maturity_field": None,
                "choices": ["Layered 3-Yr/1-Yr Mix", "1-Year Only (Conservative)", "3-Year Only (Aggressive)", "Ad-Hoc / Single Commitment", "None"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Layered 3-Yr/1-Yr Mix","Run", IF(OR(I{row}="1-Year Only (Conservative)",I{row}="3-Year Only (Aggressive)"),"Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Active Reservations / Savings Plans / CUD inventory table showing term length and coverage mix",
            },
            {
                "id": "OPT-RATE-07",
                "capability": "Rate Optimization",
                "aliases": ["RO-09"],
                "topic": "Staggered Commitment Renewal & Expiration Schedule",
                "question": "Are your commitment purchases and renewal dates staggered across the year (e.g. quarterly batches) so large discounts do not all expire on the same date?",
                "description": "Checks whether commitment renewals are spread out over time in smaller, staggered batches—reducing renewal risk and allowing you to adjust commitment levels smoothly as cloud usage changes.",
                "metric_type": "Choice: [Staggered Quarterly Renewals / Biannual Staggered Renewals / Annual Single Expiration Date / No Renewal Strategy]",
                "guidance": "Crawl: Single annual expiration date or no strategy | Walk: Biannual staggered renewals | Run: Quarterly staggered renewal schedule avoiding cliff expirations.",
                "target_field": "domains.rate_optimization.commitment_laddering_policy",
                "maturity_field": None,
                "choices": ["Staggered Quarterly Renewals", "Biannual Staggered Renewals", "Annual Single Expiration Date", "No Renewal Strategy"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Staggered Quarterly Renewals","Run", IF(I{row}="Biannual Staggered Renewals","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Commitment expiration calendar and staggered renewal purchase schedule",
            },
            {
                "id": "OPT-RATE-01",
                "capability": "Licensing & SaaS",
                "aliases": ["RO-06"],
                "topic": "Bring Your Own License (BYOL) & Hybrid Benefit Usage",
                "question": "Do you use Bring Your Own License (BYOL) to reuse existing software licenses for cloud services (such as Azure Hybrid Benefit or AWS BYOL for Windows, SQL Server, Oracle, or Red Hat)?",
                "description": "Checks whether eligible existing enterprise software licenses are applied to cloud virtual machines and databases instead of paying cloud providers again for license-included hourly pricing.",
                "metric_type": "Choice: [Fully Utilized (>75%) / Partially Utilized (25-50%) / Unutilized (0%) / Not Applicable]",
                "guidance": "Crawl: Paying cloud license markup (0% BYOL) | Walk: Partially utilized (25%-50%) | Run: >75% eligible workloads leveraging BYOL / Azure Hybrid Benefit (choose Not Applicable if no eligible commercial licenses).",
                "target_field": "domains.rate_optimization.licensing_optimization",
                "maturity_field": None,
                "choices": ["Fully Utilized (>75%)", "Partially Utilized (25-50%)", "Unutilized (0%)", "Not Applicable"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable","N/A", IF(I{row}="Fully Utilized (>75%)","Run", IF(I{row}="Partially Utilized (25-50%)","Walk","Crawl"))))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Microsoft EA Software Assurance audit / Azure Hybrid Benefit or AWS BYOL VM inventory",
            },
            {
                "id": "OPT-RATE-08",
                "capability": "Rate Optimization",
                "aliases": ["RO-07"],
                "topic": "Preemptible / Spot Instance Adoption (%)",
                "question": "What percentage of non-production, stateless, or batch computing runs on Spot/Preemptible VMs?",
                "description": "Measures adoption of steep-discount spare cloud capacity (Spot / Preemptible VMs, often 60%-90% cheaper) for fault-tolerant, stateless, CI/CD, or batch workloads.",
                "metric_type": "Percentage (%) [e.g. 20%]",
                "guidance": "Crawl: 0% Spot | Walk: 10%-19% Spot | Run: >=20% in eligible workloads.",
                "target_field": "domains.rate_optimization.spot_preemptible_adoption",
                "maturity_field": None,
                "maturity_formula": _pct_formula(10, 20, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "Medium",
                "evidence_example": "EKS/GKE Spot node pool configuration / AWS Spot instance pricing dashboard",
            },
            {
                "id": "OPT-RATE-09",
                "capability": "Rate Optimization",
                "aliases": ["OPT-RATE-09"],
                "topic": "Commitment Purchasing Governance & Approval Controls",
                "question": "Are clear purchasing policies, approval controls, and renewal governance processes in place for buying 1-year and 3-year cloud commitments?",
                "description": "Evaluates whether commitment purchases follow defined approval limits, clear ownership between Finance and Cloud/FinOps teams, and scheduled renewal reviews rather than uncoordinated ad-hoc buying.",
                "metric_type": "Choice: [Formal Approval Controls & Purchasing Policy & Renewal Governance / Documented Purchasing Policy Only / Informal Approvals / No Formal Controls]",
                "guidance": "Crawl: No formal controls or informal approvals | Walk: Documented purchasing policy only | Run: Formal approval workflows, purchasing guardrails, and proactive renewal governance.",
                "target_field": "domains.rate_optimization.contractual_commitment_guardrails",
                "maturity_field": None,
                "choices": [
                    "Formal Approval Controls & Purchasing Policy & Renewal Governance",
                    "Documented Purchasing Policy Only",
                    "Informal Approvals",
                    "No Formal Controls",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Formal Approval Controls & Purchasing Policy & Renewal Governance","Run", IF(I{row}="Documented Purchasing Policy Only","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Cloud commitment purchasing policy, approval workflow RACI, and Finance/Procurement sign-off records",
            },
            {
                "id": "OPT-RATE-02",
                "capability": "Licensing & SaaS",
                "aliases": ["OPT-RATE-02"],
                "topic": "SaaS Spend Visibility & Business Unit Allocation",
                "question": "How are major enterprise SaaS platform costs (e.g. M365, Salesforce, ServiceNow, Atlassian, GitHub, Snowflake, Databricks) tracked and allocated to consuming business units?",
                "description": "Evaluates whether SaaS subscriptions—a rapidly growing share of cloud-adjacent IT spend under FinOps Cloud+—are ingested into cost visibility and allocated to consuming departments rather than sitting in opaque central IT overhead.",
                "metric_type": "Choice: [Automated SaaS Spend Ingestion & BU Chargeback / Tracked Centrally with Periodic BU Showback / Siloed Vendor Invoices / Central IT Overhead / Not Applicable (SaaS Out of Scope)]",
                "guidance": "Crawl: Siloed vendor invoices in central IT overhead | Walk: Tracked centrally with periodic BU showback | Run: Automated SaaS spend ingestion & BU chargeback/showback.",
                "target_field": "domains.rate_optimization.saas_spend_allocation",
                "maturity_field": None,
                "choices": [
                    "Automated SaaS Spend Ingestion & BU Chargeback",
                    "Tracked Centrally with Periodic BU Showback",
                    "Siloed Vendor Invoices / Central IT Overhead",
                    "Not Applicable (SaaS Out of Scope)",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable (SaaS Out of Scope)","N/A", IF(I{row}="Automated SaaS Spend Ingestion & BU Chargeback","Run", IF(I{row}="Tracked Centrally with Periodic BU Showback","Walk","Crawl"))))',
                "scope": "SaaS & Shared Services",
                "confidence_default": "Medium",
                "evidence_example": "SaaS management platform (Zylo/Productiv/Torii) or FOCUS SaaS spend allocation dashboard",
            },
            {
                "id": "OPT-RATE-03",
                "capability": "Licensing & SaaS",
                "aliases": ["OPT-RATE-03"],
                "topic": "SaaS Active Seat Utilization & Inactive License Reclamation",
                "question": "How frequently is SaaS active-user license utilization reviewed and are inactive or over-tiered seats reclaimed?",
                "description": "Measures active license governance across enterprise SaaS tools—comparing monthly active users against paid seats and automatically reclaiming dormant licenses or downgrading unused premium tiers.",
                "metric_type": "Choice: [Automated Monthly Usage Tracking & Seat Reclamation / Quarterly Manual License Review & Reclamation / Annual Renewal Review Only / Ad-Hoc / No License Utilization Tracking / Not Applicable (SaaS Out of Scope)]",
                "guidance": "Crawl: No tracking or annual renewal review only | Walk: Quarterly manual license review and reclamation | Run: Automated monthly active-usage tracking & inactive seat reclamation.",
                "target_field": "domains.rate_optimization.saas_license_reclamation",
                "maturity_field": None,
                "choices": [
                    "Automated Monthly Usage Tracking & Seat Reclamation",
                    "Quarterly Manual License Review & Reclamation",
                    "Annual Renewal Review Only / Ad-Hoc",
                    "No License Utilization Tracking",
                    "Not Applicable (SaaS Out of Scope)",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable (SaaS Out of Scope)","N/A", IF(I{row}="Automated Monthly Usage Tracking & Seat Reclamation","Run", IF(I{row}="Quarterly Manual License Review & Reclamation","Walk","Crawl"))))',
                "scope": "SaaS & Shared Services",
                "confidence_default": "Medium",
                "evidence_example": "SSO/IdP (Okta/Entra ID) active-user license utilization report and reclamation workflow logs",
            },
            {
                "id": "OPT-RATE-10",
                "capability": "Rate Optimization",
                "aliases": ["OPT-RATE-10"],
                "topic": "Enterprise Cloud Spend Commitment Drawdown (EDP / MACC / CUD)",
                "question": "How actively are enterprise-level cloud spend commitments (e.g. AWS EDP/PPA, Azure MACC, GCP Enterprise Spend Commitments) tracked against burn-down targets and renewal milestones?",
                "description": "Assesses commercial governance over multi-year enterprise cloud discount contracts so the organization avoids shortfall penalties, maximizes negotiated discount tiers, and prepares data-driven renewals well ahead of expiration.",
                "metric_type": "Choice: [Automated Monthly Burn-Down Forecast & Renewal Modeling / Quarterly Manual Commit Tracking vs. Targets / Ad-Hoc or Near Contract Expiration Only / No Enterprise Commit Tracking / Not Applicable (No Enterprise Spend Commit)]",
                "guidance": "Crawl: No tracking or near-expiration only | Walk: Quarterly manual commit tracking vs. contract targets | Run: Automated monthly burn-down forecasting & proactive renewal modeling.",
                "target_field": "domains.rate_optimization.enterprise_commit_drawdown",
                "maturity_field": None,
                "choices": [
                    "Automated Monthly Burn-Down Forecast & Renewal Modeling",
                    "Quarterly Manual Commit Tracking vs. Targets",
                    "Ad-Hoc or Near Contract Expiration Only",
                    "No Enterprise Commit Tracking",
                    "Not Applicable (No Enterprise Spend Commit)",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable (No Enterprise Spend Commit)","N/A", IF(I{row}="Automated Monthly Burn-Down Forecast & Renewal Modeling","Run", IF(I{row}="Quarterly Manual Commit Tracking vs. Targets","Walk","Crawl"))))',
                "scope": "Cloud Infrastructure / Commercial",
                "confidence_default": "High",
                "evidence_example": "AWS EDP / Azure MACC / GCP Enterprise Commit burn-down tracker and Finance renewal model",
            },
            {
                "id": "OPT-RATE-11",
                "capability": "Rate Optimization",
                "aliases": ["OPT-RATE-11"],
                "topic": "Cloud Marketplace Spend Governance & Commit Retirement",
                "question": "Are third-party software and SaaS purchases routed through Cloud Marketplaces (AWS, Azure, GCP) governed to maximize enterprise commitment drawdown (e.g. EDP/MACC retirement) and avoid duplicate spend?",
                "description": "Checks whether Procurement, Finance, and FinOps coordinate cloud marketplace private offers so eligible ISV software purchases retire contractual cloud commitments under clear approval controls.",
                "metric_type": "Choice: [Formal Marketplace Policy Integrated with Commit Strategy / Opportunistic Marketplace Purchases & Partial Tracking / Uncontrolled / Ad-Hoc Marketplace Spend / Not Applicable (No Marketplace Spend)]",
                "guidance": "Crawl: Uncontrolled/ad-hoc marketplace spend | Walk: Opportunistic marketplace purchases with partial tracking | Run: Formal marketplace procurement policy integrated with EDP/MACC retirement strategy.",
                "target_field": "domains.rate_optimization.marketplace_spend_governance",
                "maturity_field": None,
                "choices": [
                    "Formal Marketplace Policy Integrated with Commit Strategy",
                    "Opportunistic Marketplace Purchases & Partial Tracking",
                    "Uncontrolled / Ad-Hoc Marketplace Spend",
                    "Not Applicable (No Marketplace Spend)",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable (No Marketplace Spend)","N/A", IF(I{row}="Formal Marketplace Policy Integrated with Commit Strategy","Run", IF(I{row}="Opportunistic Marketplace Purchases & Partial Tracking","Walk","Crawl"))))',
                "scope": "Cloud Infrastructure / Commercial",
                "confidence_default": "Medium",
                "evidence_example": "Cloud Marketplace procurement policy, private-offer register, and EDP/MACC decrement summary",
            },
            {
                "id": "OPT-RATE-12",
                "capability": "Rate Optimization",
                "aliases": ["OPT-RATE-12"],
                "topic": "Commitment Scope, Ownership & Commercial Contract Flexibility",
                "question": "How are cloud commitment scope and ownership (central shared/root billing vs. isolated account/subscription ownership, and Direct EA/MCA/EDP vs. CSP/NCE/Reseller terms) governed to maximize discount sharing?",
                "description": "Evaluates whether Reservations and Savings Plans are owned and scoped centrally to maximize cross-account utilization and whether commercial contract terms (direct enterprise agreement vs. CSP/NCE/reseller) preserve full commitment optimization flexibility.",
                "metric_type": "Choice: [Centralized Shared Scope with Full Contract Flexibility / Hybrid Central & BU Ownership with Periodic Rebalancing / Siloed Account Ownership or Restrictive Reseller/CSP Terms / No Defined Ownership or Contract Governance]",
                "guidance": "Crawl: Siloed account ownership or restrictive CSP/reseller terms | Walk: Hybrid central & BU ownership with periodic rebalancing | Run: Centralized shared-scope governance with full commercial contract flexibility.",
                "target_field": "domains.rate_optimization.commitment_ownership_and_contract_model",
                "maturity_field": None,
                "choices": [
                    "Centralized Shared Scope with Full Contract Flexibility",
                    "Hybrid Central & BU Ownership with Periodic Rebalancing",
                    "Siloed Account Ownership or Restrictive Reseller/CSP Terms",
                    "No Defined Ownership or Contract Governance",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Centralized Shared Scope with Full Contract Flexibility","Run", IF(I{row}="Hybrid Central & BU Ownership with Periodic Rebalancing","Walk","Crawl")))',
                "scope": "Cloud Infrastructure / Commercial",
                "confidence_default": "High",
                "evidence_example": "AWS Payer / Azure EA-MCA / CSP contract scope settings and RI/Savings Plan ownership RACI",
            },
        ],
    },
    {
        "tab_id": "optimize_workload",
        "title": "Optimize - Workload & Waste",
        "has_capability_column": True,
        "tab_color": "EA580C",
        "banner": "FINOPS DOMAIN 3B: USAGE OPTIMIZATION, WASTE ELIMINATION & SUSTAINABILITY",
        "phase": "Optimize",
        "domain": "Optimize Usage & Cost",
        "items": [
            {
                "id": "OPT-WORK-02",
                "capability": "Usage Optimization",
                "aliases": ["WO-02"],
                "topic": "Compute Rightsizing Evaluation Cadence",
                "question": "How frequently are compute instance rightsizing recommendations reviewed and applied?",
                "description": "Measures how regularly oversized virtual machines, containers, and databases are resized to match real CPU and memory demand.",
                "metric_type": "Choice: [Continuous Automated Policy / Bi-Weekly Sprints / Monthly Engineering Review / Quarterly Audit / Annual / Ad-Hoc]",
                "guidance": "Crawl: Annual or quarterly ad-hoc | Walk: Monthly review | Run: Continuous automated recommendations or bi-weekly sprint execution.",
                "target_field": "domains.workload_optimization.compute_rightsizing_cadence",
                "maturity_field": "domains.workload_optimization.maturity",
                "choices": ["Continuous Automated Policy", "Bi-Weekly Sprints", "Monthly Engineering Review", "Quarterly Audit", "Annual / Ad-Hoc"],
                "maturity_formula": '=IF(I{row}="","", IF(OR(I{row}="Continuous Automated Policy",I{row}="Bi-Weekly Sprints"),"Run", IF(I{row}="Monthly Engineering Review","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "Jira FinOps sprint board / AWS Compute Optimizer / Azure Advisor / GCP Recommender dashboard",
            },
            {
                "id": "OPT-WORK-03",
                "capability": "Usage Optimization",
                "aliases": ["WO-01"],
                "topic": "Production General-Purpose Average CPU Utilization (%)",
                "question": "What is the average CPU utilization across your general-purpose production virtual machine and container clusters (excluding latency-critical, regulated burst, or GPU-bound workloads)?",
                "description": "Provides an empirical indicator of compute efficiency on general-purpose fleets—very low average CPU utilization typically signals over-provisioned instances and immediate rightsizing savings, while excluding latency-sensitive or GPU-bound workloads that legitimately keep lower CPU headroom.",
                "metric_type": "Percentage (%) [e.g. 22%]",
                "guidance": "Crawl: <20% on general-purpose fleets (severely oversized) | Walk: 20%-34% | Run: >=35% average utilization on general-purpose fleets with SLO-calibrated autoscaling (exclude latency-critical/burst/GPU-bound workloads).",
                "target_field": "domains.workload_optimization.average_cpu_utilization",
                "maturity_field": None,
                "maturity_formula": _pct_formula(20, 35, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "CloudWatch / Azure Monitor / Datadog 90-day CPU aggregate metric for general-purpose compute",
            },
            {
                "id": "OPT-WORK-04",
                "capability": "Usage Optimization",
                "aliases": ["WO-06"],
                "topic": "Idle & Orphaned Volume / Snapshot Cleanup Policy",
                "question": "What automated policies exist to identify and delete unattached disks, idle load balancers, and aged snapshots?",
                "description": "Assesses whether 'zombie' cloud resources (unattached storage volumes, unused IPs, forgotten snapshots) are cleaned up automatically rather than silently accumulating monthly bills.",
                "metric_type": "Choice: [Automated Lambda/Cloud Function Cleanup / Weekly Scripted Reports to Owners / Manual Console Inspection / No Policy]",
                "guidance": "Crawl: Manual console inspection | Walk: Weekly scripted reports | Run: Automated cleanup pipeline.",
                "target_field": "domains.workload_optimization.idle_and_orphaned_resource_cleanup",
                "maturity_field": None,
                "choices": ["Automated Lambda/Cloud Function Cleanup", "Weekly Scripted Reports to Owners", "Manual Console Inspection", "No Policy"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Lambda/Cloud Function Cleanup","Run", IF(I{row}="Weekly Scripted Reports to Owners","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS Lambda / Azure Automation / Cloud Function runbook scheduled for orphaned resource cleanup",
            },
            {
                "id": "OPT-WORK-05",
                "capability": "Usage Optimization",
                "aliases": ["WO-05"],
                "topic": "Unattached Block Storage Volumes Count",
                "question": "How many unattached EBS volumes, Azure Managed Disks, or GCP Persistent Disks currently exist?",
                "description": "Quantifies immediate zero-risk storage waste by counting provisioned block disks that are no longer attached to any running virtual machine.",
                "metric_type": "Integer Count [e.g. 12 disks]",
                "guidance": "Crawl: >10 disks | Walk: 1-10 disks | Run: 0 unattached disks (zero orphaned waste).",
                "target_field": "domains.workload_optimization.unattached_disks_count",
                "maturity_field": None,
                "maturity_formula": _count_lower_formula(0, 10, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS CLI `describe-volumes --filters Name=status,Values=available` / Azure Resource Graph export",
            },
            {
                "id": "OPT-WORK-06",
                "capability": "Usage Optimization",
                "aliases": ["WO-08"],
                "topic": "Non-Production Scheduled Shutdown Automation",
                "question": "What percentage of non-production development and test environments are scheduled off nights and weekends?",
                "description": "Measures adoption of automated off-hours shutdown schedules for dev, test, and staging environments—typically eliminating 60%-70% of non-production compute costs.",
                "metric_type": "Percentage (%) [e.g. 65%]",
                "guidance": "Crawl: <30% | Walk: 30%-79% | Run: >=80% automated sleep (yielding ~65% savings on non-prod).",
                "target_field": "domains.workload_optimization.non_prod_scheduling_percentage",
                "maturity_field": None,
                "maturity_formula": _pct_formula(30, 80, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "Medium",
                "evidence_example": "AWS Instance Scheduler / Azure Start/Stop VMs v2 / GCP Instance Schedules configuration",
            },
            {
                "id": "OPT-WORK-07",
                "capability": "Usage Optimization",
                "aliases": ["WO-07"],
                "topic": "EBS gp2 to gp3 / Premium SSD v2 Modernization Rate (%)",
                "question": "What percentage of eligible block storage volumes have been modernized from legacy gp2 to gp3 (saving ~20%)?",
                "description": "Tracks migration from older, higher-cost storage volume generations to newer price-performance storage tiers (e.g. AWS gp3, Azure Premium SSD v2, GCP Hyperdisk).",
                "metric_type": "Percentage (%) [e.g. 75%]",
                "guidance": "Crawl: <50% gp3 | Walk: 50%-89% gp3 | Run: >=90% gp3/SSD v2.",
                "target_field": "domains.workload_optimization.modern_storage_volume_percentage",
                "maturity_field": None,
                "maturity_formula": _pct_formula(50, 90, norm_col="I"),
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS CUR / Azure Disk SKU distribution query",
            },
            {
                "id": "OPT-WORK-08",
                "capability": "Usage Optimization",
                "aliases": ["OPT-WORK-08"],
                "topic": "Cost-to-Optimize vs. Realized Savings ROI Discipline",
                "question": "Does the organization evaluate engineering effort ('cost to optimize') against projected savings before investing in custom rightsizing or automation?",
                "description": "Checks whether optimization work is prioritized by net return on investment (projected savings minus engineering time) so teams focus on high-value savings rather than low-impact micro-tuning.",
                "metric_type": "Choice: [Formal Business/Tech ROI Case Required / Informal Effort Triage / Ad-Hoc Tuning Without ROI / None]",
                "guidance": "Crawl: Ad-hoc tuning without ROI | Walk: Informal effort triage | Run: Formal business/technical case balancing engineering cost against savings.",
                "target_field": "domains.workload_optimization.cost_to_optimize_roi_governance",
                "maturity_field": None,
                "choices": ["Formal Business/Tech ROI Case Required", "Informal Effort Triage", "Ad-Hoc Tuning Without ROI", "None"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Formal Business/Tech ROI Case Required","Run", IF(I{row}="Informal Effort Triage","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "Medium",
                "evidence_example": "FinOps optimization backlog ranked by Net ROI (Annual Savings minus Engineering Effort)",
            },
            {
                "id": "OPT-WORK-09",
                "capability": "Usage Optimization",
                "aliases": ["OPT-WORK-09"],
                "topic": "Intelligent Storage & Data Lifecycle Management",
                "question": "Do you use intelligent or automated data lifecycle management rules to archive or delete data that is not regularly accessed?",
                "description": "Evaluates whether object storage, logs, and backups automatically transition to cheaper cold/archive tiers or expire after retention periods (e.g. AWS S3 Intelligent-Tiering, Azure Blob Lifecycle, GCS Autoclass) instead of staying on expensive hot storage indefinitely.",
                "metric_type": "Choice: [Intelligent Tiering / Lifecycle Optimization / Automated Lifecycle Policies / Manual Archiving / No Lifecycle Management]",
                "guidance": "Crawl: No lifecycle management or manual archiving | Walk: Automated lifecycle policies (archive/delete rules) | Run: Intelligent tiering and automated lifecycle optimization across storage.",
                "target_field": "domains.workload_optimization.storage_lifecycle_policies",
                "maturity_field": None,
                "choices": [
                    "Intelligent Tiering / Lifecycle Optimization",
                    "Automated Lifecycle Policies",
                    "Manual Archiving",
                    "No Lifecycle Management",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Intelligent Tiering / Lifecycle Optimization","Run", IF(I{row}="Automated Lifecycle Policies","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "S3 Lifecycle / Intelligent-Tiering rules, Azure Blob lifecycle policy JSON, or GCS Autoclass config",
            },
            {
                "id": "OPT-WORK-10",
                "capability": "Usage Optimization",
                "aliases": ["OPT-WORK-10"],
                "topic": "Compute Auto Scaling Policies",
                "question": "Do you use auto scaling policies to automatically scale compute assets up and down in response to usage trends?",
                "description": "Assesses whether compute capacity (VMs, Kubernetes nodes/pods, serverless) dynamically scales down during low demand and scales up during peaks rather than running statically sized for peak load 24/7.",
                "metric_type": "Choice: [Automated Predictive Autoscaling / Rule-Based Autoscaling / Partial / Manual Autoscaling / No Autoscaling]",
                "guidance": "Crawl: No autoscaling or partial/manual scaling | Walk: Rule-based autoscaling (CPU/memory/queue thresholds) | Run: Automated predictive and dynamic autoscaling across eligible workloads.",
                "target_field": "domains.workload_optimization.autoscaling_adoption",
                "maturity_field": None,
                "choices": [
                    "Automated Predictive Autoscaling",
                    "Rule-Based Autoscaling",
                    "Partial / Manual Autoscaling",
                    "No Autoscaling",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Predictive Autoscaling","Run", IF(I{row}="Rule-Based Autoscaling","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "High",
                "evidence_example": "AWS Auto Scaling / Karpenter / Azure VMSS Autoscale / GKE Autopilot or HPA/VPA configuration",
            },
            {
                "id": "OPT-WORK-11",
                "capability": "Usage Optimization",
                "aliases": ["DATA-01"],
                "topic": "Data Warehouse & Lakehouse Autoscaling Governance",
                "question": "How are BigQuery, Snowflake, or Databricks query slots, warehouse auto-suspend, and cache offloading governed?",
                "description": "Evaluates cost guardrails on modern analytics and data warehouse platforms (query limits, auto-suspend timers, slot reservations) to stop expensive unoptimized queries.",
                "metric_type": "Choice: [Automated Guardrails & Slot Reservation Controls / Auto-Suspend (<=5m) & Resource Monitors / Manual Admin Oversight / Unconstrained Autoscaling]",
                "guidance": "Crawl: Unconstrained autoscaling | Walk: Basic auto-suspend | Run: Automated query slot governance and partition caching.",
                "target_field": "domains.ai_and_data_platforms.lakehouse_cost_governance",
                "maturity_field": None,
                "choices": ["Automated Guardrails & Slot Reservation Controls", "Auto-Suspend (<=5m) & Resource Monitors", "Manual Admin Oversight", "Unconstrained Autoscaling"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Guardrails & Slot Reservation Controls","Run", IF(I{row}="Auto-Suspend (<=5m) & Resource Monitors","Walk","Crawl")))',
                "scope": "Data Platforms & Lakehouse",
                "confidence_default": "High",
                "evidence_example": "BigQuery Reservations / Snowflake Resource Monitor configuration DDL",
            },
            {
                "id": "OPT-WORK-12",
                "capability": "Usage Optimization",
                "aliases": ["OPT-WORK-12"],
                "topic": "GPU & AI Accelerator Utilization & Idle Governance",
                "question": "How is GPU / AI accelerator utilization (for model training, fine-tuning, and inference) monitored and are idle or underutilized GPU instances automatically scaled down or reclaimed?",
                "description": "Measures operational efficiency of high-cost GPU and AI accelerator fleets (e.g. NVIDIA H100/A100, AWS Trainium/Inferentia, GCP TPUs), where even small pockets of idle capacity can dominate monthly cloud bills.",
                "metric_type": "Choice: [Automated GPU Telemetry with Scale-to-Zero / MIG Sharing / Regular GPU Monitoring with Manual Right-Sizing / Shutdown / Ad-Hoc Monitoring or Static Always-On GPUs / No GPU Utilization Tracking / Not Applicable (No Material GPU / AI Compute)]",
                "guidance": "Crawl: No tracking or static always-on GPUs | Walk: Regular GPU monitoring with manual rightsizing/shutdown | Run: Automated GPU utilization telemetry with scale-to-zero or MIG/vGPU sharing.",
                "target_field": "domains.ai_and_data_platforms.gpu_utilization_tracking",
                "maturity_field": None,
                "choices": [
                    "Automated GPU Telemetry with Scale-to-Zero / MIG Sharing",
                    "Regular GPU Monitoring with Manual Right-Sizing / Shutdown",
                    "Ad-Hoc Monitoring or Static Always-On GPUs",
                    "No GPU Utilization Tracking",
                    "Not Applicable (No Material GPU / AI Compute)",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable (No Material GPU / AI Compute)","N/A", IF(I{row}="Automated GPU Telemetry with Scale-to-Zero / MIG Sharing","Run", IF(I{row}="Regular GPU Monitoring with Manual Right-Sizing / Shutdown","Walk","Crawl"))))',
                "scope": "AI & GenAI",
                "confidence_default": "Medium",
                "evidence_example": "NVIDIA DCGM / Prometheus GPU utilization dashboard and Kubernetes GPU autoscaler / MIG policy",
            },
            {
                "id": "OPT-WORK-01",
                "capability": "Sustainability",
                "aliases": ["SUST-01"],
                "topic": "Sustainability & Carbon Emissions Tracking",
                "question": "Does the organization track cloud operational carbon footprints (e.g. AWS Customer Carbon Footprint, Azure Emissions Impact, GCP Carbon Footprint)?",
                "description": "Assesses whether cloud carbon emissions are measured alongside cost to support corporate ESG reporting and greener workload placement.",
                "metric_type": "Choice: [Automated Carbon Reporting Integrated with ESG / Annual Cloud Vendor Carbon Export / Planned / Evaluating / Not Tracked]",
                "guidance": "Crawl: Not tracked | Walk: Annual cloud export | Run: Automated carbon telemetry integrated with FinOps optimization.",
                "target_field": "domains.sustainability.emissions_tracking_status",
                "maturity_field": "domains.sustainability.maturity",
                "choices": ["Automated Carbon Reporting Integrated with ESG", "Annual Cloud Vendor Carbon Export", "Planned / Evaluating", "Not Tracked"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Automated Carbon Reporting Integrated with ESG","Run", IF(I{row}="Annual Cloud Vendor Carbon Export","Walk","Crawl")))',
                "scope": "Cloud Infrastructure",
                "confidence_default": "Medium",
                "evidence_example": "AWS Customer Carbon Footprint Tool export or ESG Annual Sustainability Report",
            },
        ],
    },
    {
        "tab_id": "optimize_tech",
        "title": "Optimize - Network, Data, AI",
        "has_capability_column": True,
        "tab_color": "7C3AED",
        "banner": "FINOPS DOMAIN 3C: ARCHITECTING & WORKLOAD PLACEMENT (NETWORK, DATA SERVICES & AI)",
        "phase": "Optimize",
        "domain": "Optimize Usage & Cost",
        "items": [
            {
                "id": "OPT-TECH-01",
                "capability": "Architecting & Workload Placement",
                "aliases": ["NET-01"],
                "topic": "Cross-AZ / Inter-Region Egress & NAT Gateway Spend Share (%)",
                "question": "What percentage of overall cloud expenditure is driven by network data transfer, cross-AZ traffic, and NAT Gateways?",
                "description": "Identifies hidden network transfer costs—high egress or NAT Gateway spend often indicates architectural inefficiencies that can be eliminated through private endpoints and traffic locality.",
                "metric_type": "Percentage (%) [e.g. 8%]",
                "guidance": "Crawl: >12% (unmonitored transit) | Walk: 6%-12% | Run: <=5% (VPC Endpoints & Local Peering optimized).",
                "target_field": "domains.network_and_data_transfer.egress_spend_percentage",
                "maturity_field": "domains.network_and_data_transfer.maturity",
                "maturity_formula": _pct_lower_formula(5, 12, norm_col="I"),
                "scope": "Cross-Cloud Network",
                "confidence_default": "High",
                "evidence_example": "AWS Cost Explorer UsageType `%Bytes%` and `%NatGateway%` analysis",
            },
            {
                "id": "OPT-TECH-02",
                "capability": "Architecting & Workload Placement",
                "aliases": ["NET-02"],
                "topic": "Private Endpoint & VPC Transit Architecture",
                "question": "Are private endpoints (PrivateLink, PSC, Private Endpoints) used to bypass NAT gateways for S3, GCS, and PaaS services?",
                "description": "Checks whether cloud storage and managed service traffic routes over low-cost private VPC endpoints instead of paying per-GB NAT Gateway processing fees.",
                "metric_type": "Choice: [Enforced Private Endpoints Across All VPCs / Partial Private Endpoints on High-Traffic VPCs / All Traffic Routes via NAT Gateways / No Assessment Done]",
                "guidance": "Crawl: All via NAT | Walk: High-traffic VPC endpoints | Run: Enforced private endpoints across all cloud VPCs.",
                "target_field": "domains.network_and_data_transfer.private_connectivity_status",
                "maturity_field": None,
                "choices": ["Enforced Private Endpoints Across All VPCs", "Partial Private Endpoints on High-Traffic VPCs", "All Traffic Routes via NAT Gateways", "No Assessment Done"],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Enforced Private Endpoints Across All VPCs","Run", IF(I{row}="Partial Private Endpoints on High-Traffic VPCs","Walk","Crawl")))',
                "scope": "Cross-Cloud Network",
                "confidence_default": "High",
                "evidence_example": "Terraform VPC module inspecting aws_vpc_endpoint / azurerm_private_endpoint",
            },
            {
                "id": "OPT-TECH-03",
                "capability": "Architecting & Workload Placement",
                "aliases": ["OPT-TECH-03"],
                "topic": "Cloud Managed vs. Self-Hosted Data Services",
                "question": "Are data services such as databases, caches, and queues implemented using cloud-managed services (PaaS) or self-hosted on virtual machines/compute?",
                "description": "Compares usage of cloud-managed PaaS data services (e.g. RDS, Cloud SQL, Azure SQL, Managed Redis) versus self-hosted databases on VMs, assessing operational overhead, licensing efficiency, and scaling flexibility.",
                "metric_type": "Choice: [Managed Cloud Services First (Workload-Optimized) / Balanced Mix of Managed & Self-Hosted / Primarily Self-Hosted on Compute / Ad-Hoc / No Standard]",
                "guidance": "Crawl: Ad-hoc or unoptimized self-hosted VMs | Walk: Balanced mix of managed and self-hosted services | Run: Cloud-managed services default where TCO-optimal, with self-hosted justified by scale/architecture.",
                "target_field": "domains.ai_and_data_platforms.managed_vs_self_hosted_data_services",
                "maturity_field": None,
                "choices": [
                    "Managed Cloud Services First (Workload-Optimized)",
                    "Balanced Mix of Managed & Self-Hosted",
                    "Primarily Self-Hosted on Compute",
                    "Ad-Hoc / No Standard",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Managed Cloud Services First (Workload-Optimized)","Run", IF(I{row}="Balanced Mix of Managed & Self-Hosted","Walk","Crawl")))',
                "scope": "Data Platforms & Lakehouse",
                "confidence_default": "High",
                "evidence_example": "Cloud database & data service inventory comparing PaaS vs. IaaS VM-hosted instances",
            },
            {
                "id": "OPT-TECH-04",
                "capability": "Architecting & Workload Placement",
                "aliases": ["OPT-TECH-04"],
                "topic": "Cost-Driven Managed vs. Compute-Hosted Decision Governance",
                "question": "Is cost a key decision point when determining whether to use a cloud-managed service or a self-hosted compute service?",
                "description": "Evaluates whether architecture teams perform structured Total Cost of Ownership (TCO) comparisons—factoring in cloud spend, software licensing, and operational effort—before choosing managed vs. self-hosted services, and revisit those choices as workloads scale.",
                "metric_type": "Choice: [Continuous TCO Evaluation / Formal Cost Comparison / Informal Review / No Cost Assessment]",
                "guidance": "Crawl: No cost assessment or informal review | Walk: Formal pre-deployment cost comparison | Run: Continuous TCO evaluation incorporating cloud spend, licensing, and operational labor.",
                "target_field": "domains.ai_and_data_platforms.managed_vs_hosted_cost_governance",
                "maturity_field": None,
                "choices": [
                    "Continuous TCO Evaluation",
                    "Formal Cost Comparison",
                    "Informal Review",
                    "No Cost Assessment",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Continuous TCO Evaluation","Run", IF(I{row}="Formal Cost Comparison","Walk","Crawl")))',
                "scope": "Data Platforms & Lakehouse",
                "confidence_default": "Medium",
                "evidence_example": "Architecture Decision Records (ADRs) / TCO comparison models for managed vs. self-hosted services",
            },
            {
                "id": "OPT-TECH-05",
                "capability": "Architecting & Workload Placement",
                "aliases": ["OPT-TECH-05"],
                "topic": "LLM Model Selection, Cost-Aware Routing & Token Efficiency",
                "question": "Are AI/LLM workloads governed for cost-performance trade-offs—such as routing simpler tasks to smaller/cheaper models, enforcing prompt/context token efficiency, and using response/prompt caching?",
                "description": "Evaluates architectural cost control for Generative AI applications—avoiding defaulting every request to frontier models when lightweight model routing, prompt optimization, semantic caching, and token rate limits can cut AI inference spend by 40%-80%.",
                "metric_type": "Choice: [Automated Model Routing + Prompt Caching + Token Quotas / Documented Model Tiering with Periodic Prompt Reviews / Ad-Hoc Model Selection / Uncapped Frontier Models / Not Applicable (No Material AI / LLM Workloads)]",
                "guidance": "Crawl: Ad-hoc model selection / uncapped frontier usage | Walk: Documented model tiering guidelines with periodic prompt reviews | Run: Automated model routing, prompt caching, and token quotas.",
                "target_field": "domains.ai_and_data_platforms.llm_model_routing_and_token_efficiency",
                "maturity_field": None,
                "choices": [
                    "Automated Model Routing + Prompt Caching + Token Quotas",
                    "Documented Model Tiering with Periodic Prompt Reviews",
                    "Ad-Hoc Model Selection / Uncapped Frontier Models",
                    "Not Applicable (No Material AI / LLM Workloads)",
                ],
                "maturity_formula": '=IF(I{row}="","", IF(I{row}="Not Applicable (No Material AI / LLM Workloads)","N/A", IF(I{row}="Automated Model Routing + Prompt Caching + Token Quotas","Run", IF(I{row}="Documented Model Tiering with Periodic Prompt Reviews","Walk","Crawl"))))',
                "scope": "AI & GenAI",
                "confidence_default": "Medium",
                "evidence_example": "AI Gateway / LiteLLM routing config, prompt caching hit-rate report, and token rate-limit policies",
            },
        ],
    },
]

# Lookup map from Question ID / Alias to target JSON field path
ID_TO_TARGET_FIELD: Dict[str, str] = {}
for _tab in QUESTIONNAIRE_TABS:
    for _item in _tab["items"]:
        ID_TO_TARGET_FIELD[_item["id"]] = _item["target_field"]
        for _alias in _item.get("aliases", []):
            ID_TO_TARGET_FIELD[_alias] = _item["target_field"]

# Legacy Cover Page table IDs retained for backwards-compatible import of older workbooks
ID_TO_TARGET_FIELD.setdefault("CVR-01", "document_metadata.title")
ID_TO_TARGET_FIELD.setdefault("CVR-02", "document_metadata.assessor")
ID_TO_TARGET_FIELD.setdefault("CVR-03", "document_metadata.version")
ID_TO_TARGET_FIELD.setdefault("CVR-04", "document_metadata.assessment_date")


# ---------------------------------------------------------------------------
# FINOPS FOUNDATION 5-LENS ASSESSMENT MODEL & 2026 CAPABILITIES TAXONOMY
# ---------------------------------------------------------------------------
FINOPS_LENSES = {
    "knowledge": [
        "0 / No Knowledge",
        "1 / Partial Knowledge",
        "2 / Developing Knowledge",
        "3 / Full Knowledge",
        "4 / Knowledge Leader",
    ],
    "process": [
        "0 / No Process",
        "1 / Implementing Process",
        "2 / Developing POC Process",
        "3 / Scaled Process",
        "4 / Mature (Agile) Process",
    ],
    "metrics": [
        "0 / No Metrics",
        "1 / Identified Metrics",
        "2 / Baselined Metrics",
        "3 / Established & collecting Metric Targets data",
        "4 / Mature — Global KPIs",
    ],
    "adoption": [
        "0 / No Adoption",
        "1 / Siloed Adoption",
        "2 / Initial Standardized Adoption",
        "3 / Key Adoption",
        "4 / Full Adoption",
    ],
    "automation": [
        "0 / No Automation",
        "1 / Identified Automation Opportunities",
        "2 / Experimental Automation",
        "3 / Primary Automation",
        "4 / Full Automation",
    ],
}

FINOPS_TARGET_GROUPS = [
    "Engineering",
    "Finance",
    "CloudOps / Platform",
    "Central FinOps Team",
    "Product",
    "Executive Leadership",
    "Central IT",
    "Cross-Functional Team",
]

FINOPS_CAPABILITIES_2026: List[Dict[str, str]] = build_rubric_capabilities_table()

FINOPS_LENS_DEFINITIONS = [
    # KNOWLEDGE
    ("Knowledge", 0, "No Knowledge", "At this level, knowledge of the capability as defined by the framework is effectively non-existent within the target group. There are no discussions happening about this capability, and nobody is actively involved in developing any further knowledge."),
    ("Knowledge", 1, "Partial Knowledge", "Preliminary knowledge of the Capability being assessed is now beginning to spread amongst key stakeholders and individuals, but the capability is not yet common knowledge across the target group."),
    ("Knowledge", 2, "Developing Knowledge", "Basic knowledge of the Capability is understood by a limited number of key stakeholders but information is limited in unscaled disbursements."),
    ("Knowledge", 3, "Full Knowledge", "Strong knowledge of the assessed capability is known throughout the target group, incorporated with starter onboarding and periodic reinforcement via training or other appropriate communication methods."),
    ("Knowledge", 4, "Knowledge Leader", "The target group is now driving awareness of this capability beyond itself to other peer groups and the wider industry. Leveraging deep awareness across individuals in the group, working to improve awareness and build new insights into the capability."),

    # PROCESS
    ("Process", 0, "No Process", "There are no described, consistent processes in place governing any aspect of the assessed capability within the target group."),
    ("Process", 1, "Implementing Process", "Processes to standardise this assessed capability are being formed, defined and possibly tested. Processes are not yet formalised as BAU for the target group."),
    ("Process", 2, "Developing POC Process", "Relevant, functional processes are now in place, agreed upon and being followed by at least some of the teams."),
    ("Process", 3, "Scaled Process", "Scaled processes are now in place, documented and you’ve implemented periodic feedback loops."),
    ("Process", 4, "Mature (Agile) Process", "Clearly defined, transparent, and fully integrated processes are now universally established and consistent. This does not necessarily mean there is one process for each task but that processes in place are all in this state. Processes are being iterated on with key stakeholder feedback and ongoing agile refinement."),

    # METRICS
    ("Metrics", 0, "No Metrics", "There are no measurements being taken at this point. No direct insight is available concerning the progress or current state of this capability."),
    ("Metrics", 1, "Identified Metrics", "Identified key metrics the business finds valuable for this capability to make trade-off decisions."),
    ("Metrics", 2, "Baselined Metrics", "Initial, manually generated metrics are in place providing rudimentary traffic-light (eg: Red/Yellow/Green) measurement of this capability."),
    ("Metrics", 3, "Established & collecting Metric Targets data", "KPIs are now in place covering at least some of this capability within the target group and cadence has been established for collection."),
    ("Metrics", 4, "Mature, Global KPIs", "S.M.A.R.T. KPIs are now globally in place, automated and refined/iterated on with a regular cadence. Direct links to business goals and business performance."),

    # ADOPTION
    ("Adoption", 0, "No Adoption", "The capability is not in place anywhere within the target group."),
    ("Adoption", 1, "Siloed Adoption", "Elements of the capability are being adopted by a siloed group, lacking standardization and evidence best practices."),
    ("Adoption", 2, "Initial Standardized Adoption", "Early elements of the capability are being standardized and vetted by a few individuals within the target group."),
    ("Adoption", 3, "Key Adoption", "Fully established standardized elements of the capability as a part of majority target groups BAU (Business As Usual) behaviors."),
    ("Adoption", 4, "Full Adoption", "The capability now exists in totality across all elements of the target group, and is being actively engaged with and worked on."),

    # AUTOMATION
    ("Automation", 0, "No Automation", "Virtually all of the required actions within the Capability are being executed manually at this stage."),
    ("Automation", 1, "Identified Automation Opportunities", "Starting to identify and map your automation requirements for a solution that will reduce labor and time toil."),
    ("Automation", 2, "Experimental Automation", "Early adoption of some key actions are beginning to be optimised through automated workflows and solutions."),
    ("Automation", 3, "Primary Automation", "Primary or most demanding actions have now been offloaded to automation solutions."),
    ("Automation", 4, "Full Automation", "All material, repeatable tasks within this capability are now automated, any new tasks are reviewed for automation potential or implemented as automation as the capability evolves."),
]


def _create_5_lens_rubric_tab(wb: openpyxl.Workbook) -> None:
    """Builds the 5 Lenses Reference & Capability Taxonomy tab."""
    ws = wb.create_sheet(title="5-Lens Rubric & Framework")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "475569"

    dark_navy_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    dark_slate_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    teal_fill = PatternFill(start_color="0D9488", end_color="0D9488", fill_type="solid")
    indigo_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
    gray_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="CBD5E1")
    font_sec_title = Font(name="Arial", size=11, bold=True, color="0F172A")
    font_table_hdr = Font(name="Arial", size=9, bold=True, color="FFFFFF")
    font_bold = Font(name="Arial", size=9, bold=True)
    font_regular = Font(name="Arial", size=9)

    thin_border_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)

    # Banner Rows
    ws.merge_cells("A1:D1")
    ws["A1"] = "FINOPS FOUNDATION 5-LENS ASSESSMENT MODEL & CAPABILITY RUBRIC"
    ws["A1"].font = font_banner
    ws["A1"].fill = dark_navy_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:D2")
    ws["A2"] = "FinOps Framework Reference (Adapted under CC BY 4.0; Independent, Not FinOps Foundation-Endorsed) | 5 Lenses | 22 Capabilities"
    ws["A2"].font = font_subbanner
    ws["A2"].fill = dark_navy_fill
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # Section 1: Overview
    ws.row_dimensions[4].height = 22
    ws.merge_cells("A4:D4")
    ws["A4"] = "1. THE FINOPS FOUNDATION 5-LENS ASSESSMENT MODEL OVERVIEW"
    ws["A4"].font = font_sec_title

    ws.merge_cells("A5:D5")
    ws["A5"] = (
        "This adapted 5-Lens diagnostic (based on the FinOps Foundation Framework, CC BY 4.0) assesses organizational maturity across "
        "5 orthogonal 'Lenses' (Knowledge, Process, Metrics, Adoption, Automation) for each capability on a 0 - 4 scale. Summing the "
        "5 lenses yields a Capability Score out of 20 points, mapped to custom toolkit thresholds: Crawl (0 - 9 pts / 0-49%), "
        "Walk (10 - 15 pts / 50-79%), and Run (16 - 20 pts / 80-100%)."
    )
    ws["A5"].font = font_regular
    ws["A5"].alignment = Alignment(wrap_text=True)
    ws.row_dimensions[5].height = 34

    # Section 2: Detailed Lens Definitions Table
    ws.row_dimensions[7].height = 22
    ws.merge_cells("A7:D7")
    ws["A7"] = "2. THE 5 LENSES: DETAILED MATURITY LEVEL CRITERIA (0 - 4)"
    ws["A7"].font = font_sec_title

    lens_headers = [
        ("Assessment Lens", 20),
        ("Score / Level", 14),
        ("Heading / Designation", 36),
        ("FinOps Framework Description (CC BY 4.0)", 78),
    ]

    ws.row_dimensions[8].height = 24
    for c_idx, (h_text, width) in enumerate(lens_headers, start=1):
        cell = ws.cell(row=8, column=c_idx, value=h_text)
        cell.font = font_table_hdr
        cell.fill = teal_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border
        col_letter = get_column_letter(c_idx)
        ws.column_dimensions[col_letter].width = width

    curr_row = 9
    for lens_name, lvl, heading, desc in FINOPS_LENS_DEFINITIONS:
        ws.row_dimensions[curr_row].height = 36 if len(desc) > 80 else 22

        c1 = ws.cell(row=curr_row, column=1, value=lens_name)
        c1.font = font_bold
        c1.alignment = Alignment(horizontal="center", vertical="center")
        c1.border = cell_border

        c2 = ws.cell(row=curr_row, column=2, value=lvl)
        c2.font = font_bold
        c2.alignment = Alignment(horizontal="center", vertical="center")
        c2.border = cell_border

        c3 = ws.cell(row=curr_row, column=3, value=heading)
        c3.font = font_bold
        c3.alignment = Alignment(horizontal="left", vertical="center")
        c3.border = cell_border

        c4 = ws.cell(row=curr_row, column=4, value=desc)
        c4.font = font_regular
        c4.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c4.border = cell_border

        curr_row += 1

    # Section 3: Maturity Score Translation Table
    curr_row += 1
    ws.row_dimensions[curr_row].height = 22
    ws.merge_cells(f"A{curr_row}:D{curr_row}")
    ws[f"A{curr_row}"] = "3. CAPABILITY SCORE TO MATURITY LEVEL MAPPING (OUT OF 20 POINTS)"
    ws[f"A{curr_row}"].font = font_sec_title

    curr_row += 1
    score_headers = [
        ("Capability Score Range", 24),
        ("% Progress Range", 20),
        ("Maturity Level", 20),
        ("Organizational Characteristics", 70),
    ]
    ws.row_dimensions[curr_row].height = 24
    for c_idx, (h_text, _) in enumerate(score_headers, start=1):
        cell = ws.cell(row=curr_row, column=c_idx, value=h_text)
        cell.font = font_table_hdr
        cell.fill = indigo_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    curr_row += 1
    matrix = [
        ("0 - 7 Points", "0% - 39% Progress", "Crawl", "Foundational awareness; ad-hoc manual tasks; siloed adoption; rudimentary or absent metrics."),
        ("8 - 15 Points", "40% - 79% Progress", "Walk", "Defined BAU processes; baselined metrics; standardizing across key teams; early workflow automation."),
        ("16 - 20 Points", "80% - 100% Progress", "Run", "Proactive industry leader; mature agile iteration; global S.M.A.R.T. KPIs tied to business performance; full automation."),
    ]
    for rng, pct, mat, chars in matrix:
        ws.row_dimensions[curr_row].height = 26
        ws.cell(row=curr_row, column=1, value=rng).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=curr_row, column=2, value=pct).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=curr_row, column=3, value=mat).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=curr_row, column=4, value=chars).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        for c in range(1, 5):
            cell = ws.cell(row=curr_row, column=c)
            cell.font = font_bold if c in (1, 3) else font_regular
            cell.border = cell_border
        curr_row += 1

    # Section 4: 22 FinOps Capabilities Taxonomy (Fixed rows 50 to 71)
    curr_row = 48
    ws.row_dimensions[curr_row].height = 22
    ws.merge_cells(f"A{curr_row}:D{curr_row}")
    ws[f"A{curr_row}"] = "4. FINOPS FRAMEWORK CAPABILITIES TAXONOMY (22 CAPABILITIES)"
    ws[f"A{curr_row}"].font = font_sec_title

    curr_row = 49
    cap_headers = [
        ("Capability Name (Framework 2026)", 32),
        ("FinOps Domain", 28),
        ("Former Scope Name / Alias", 36),
        ("Core Focus & Objectives", 65),
    ]
    ws.row_dimensions[curr_row].height = 24
    for c_idx, (h_text, _) in enumerate(cap_headers, start=1):
        cell = ws.cell(row=curr_row, column=c_idx, value=h_text)
        cell.font = font_table_hdr
        cell.fill = dark_slate_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    # Rows 50 to 71: Capability items (referenced by 5-Lens Assessment tab dropdown)
    for c_item in FINOPS_CAPABILITIES_2026:
        r = ws.max_row + 1
        ws.row_dimensions[r].height = 26
        c1 = ws.cell(row=r, column=1, value=c_item["capability"])
        c1.font = font_bold
        c1.alignment = Alignment(horizontal="left", vertical="center")
        c1.border = cell_border

        c2 = ws.cell(row=r, column=2, value=c_item["domain"])
        c2.font = font_regular
        c2.alignment = Alignment(horizontal="left", vertical="center")
        c2.border = cell_border

        c3 = ws.cell(row=r, column=3, value=c_item["former"])
        c3.font = font_regular
        c3.alignment = Alignment(horizontal="left", vertical="center")
        c3.border = cell_border

        c4 = ws.cell(row=r, column=4, value=c_item["focus"])
        c4.font = font_regular
        c4.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c4.border = cell_border


def _create_5_lens_assessment_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]] = None,
    *,
    blank_template: bool = False,
) -> Dict[str, int]:
    """Builds the official FinOps Foundation 5-Lens Capability Assessment tab."""
    ws = wb.create_sheet(title="5-Lens Assessment")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "6366F1"

    dark_navy_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    dark_slate_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    teal_fill = PatternFill(start_color="0D9488", end_color="0D9488", fill_type="solid")
    blue_fill = PatternFill(start_color="2563EB", end_color="2563EB", fill_type="solid")
    indigo_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
    slate_fill = PatternFill(start_color="475569", end_color="475569", fill_type="solid")
    amber_header_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")

    green_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    yellow_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    red_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="CBD5E1")
    font_table_hdr = Font(name="Arial", size=9, bold=True, color="FFFFFF")
    font_group_hdr = Font(name="Arial", size=9, bold=True, color="FFFFFF")
    font_bold = Font(name="Arial", size=9, bold=True)
    font_regular = Font(name="Arial", size=9)
    font_input = Font(name="Arial", size=9, bold=True, color="1E3A8A")

    thin_border_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    thick_input_side = Side(style="medium", color="3B82F6")
    input_border = Border(left=thick_input_side, right=thick_input_side, top=thin_border_side, bottom=thin_border_side)

    # Banner Rows
    ws.merge_cells("A1:Y1")
    ws["A1"] = "FINOPS FOUNDATION 5-LENS CAPABILITY MATURITY ASSESSMENT (ADAPTED — CC BY 4.0)"
    ws["A1"].font = font_banner
    ws["A1"].fill = dark_navy_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:Y2")
    ws["A2"] = (
        "Aligned with FinOps Foundation Framework 2024/2026 | Step 1: Select Target Group & Capability | "
        "Step 2: Set Target Scores (0-4) | Step 3: Measure Current Scores (0-4) | Review Calculated Gaps"
    )
    ws["A2"].font = font_subbanner
    ws["A2"].fill = dark_navy_fill
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # Row 3: Super-headers
    ws.row_dimensions[3].height = 22
    ws.merge_cells("A3:C3")
    ws["A3"] = "STEP 1: TARGET GROUP & CAPABILITY"
    ws["A3"].font = font_group_hdr
    ws["A3"].fill = dark_slate_fill
    ws["A3"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("D3:H3")
    ws["D3"] = "STEP 2: TARGET LENS SCORES (0 - 4)"
    ws["D3"].font = font_group_hdr
    ws["D3"].fill = teal_fill
    ws["D3"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("I3:M3")
    ws["I3"] = "STEP 3: CURRENT LENS SCORES (0 - 4)"
    ws["I3"].font = font_group_hdr
    ws["I3"].fill = blue_fill
    ws["I3"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("N3:S3")
    ws["N3"] = "EVALUATED CAPABILITY TOTALS & MATURITY"
    ws["N3"].font = font_group_hdr
    ws["N3"].fill = indigo_fill
    ws["N3"].alignment = Alignment(horizontal="center", vertical="center")

    ws["T3"] = "COMMENTS / EVIDENCE"
    ws["T3"].font = font_group_hdr
    ws["T3"].fill = dark_slate_fill
    ws["T3"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("U3:Y3")
    ws["U3"] = "LENS GAPS TO TARGET (TARGET - CURRENT; + = REMAINING GAP)"
    ws["U3"].font = font_group_hdr
    ws["U3"].fill = slate_fill
    ws["U3"].alignment = Alignment(horizontal="center", vertical="center")

    for c in range(1, 26):
        ws.cell(row=3, column=c).border = cell_border

    # Row 4: Column Headers
    headers = [
        ("Date", 14),
        ("Target Group", 24),
        ("Target Capability Scope", 28),
        ("Knowledge (Target)", 24),
        ("Process (Target)", 24),
        ("Metrics (Target)", 28),
        ("Adoption (Target)", 26),
        ("Automation (Target)", 28),
        ("Knowledge (Current)", 24),
        ("Process (Current)", 24),
        ("Metrics (Current)", 28),
        ("Adoption (Current)", 26),
        ("Automation (Current)", 28),
        ("Current Score (0-20)", 18),
        ("Target Score (0-20)", 18),
        ("Relative to Target (Gap)", 22),
        ("% Progress", 14),
        ("Current Maturity", 16),
        ("Target Maturity", 16),
        ("Assessment Comments & Verification Evidence", 44),
        ("Knowledge Gap", 14),
        ("Process Gap", 14),
        ("Metrics Gap", 14),
        ("Adoption Gap", 14),
        ("Automation Gap", 14),
    ]

    ws.row_dimensions[4].height = 26
    for c_idx, (h_name, width) in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=c_idx, value=h_name)
        cell.font = font_table_hdr
        cell.fill = dark_slate_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = cell_border
        col_let = get_column_letter(c_idx)
        ws.column_dimensions[col_let].width = width

    # Prepare Dropdown DataValidations
    dv_group = DataValidation(
        type="list",
        formula1=f'"{",".join(FINOPS_TARGET_GROUPS)}"',
        allow_blank=True,
    )
    ws.add_data_validation(dv_group)

    # Reference Section 4 on 5-Lens Rubric & Framework tab (range A50:A71)
    dv_cap = DataValidation(
        type="list",
        formula1="'5-Lens Rubric & Framework'!$A$50:$A$71",
        allow_blank=True,
    )
    ws.add_data_validation(dv_cap)

    dv_k = DataValidation(type="list", formula1=f'"{",".join(FINOPS_LENSES["knowledge"])}"', allow_blank=True)
    dv_p = DataValidation(type="list", formula1=f'"{",".join(FINOPS_LENSES["process"])}"', allow_blank=True)
    dv_m = DataValidation(type="list", formula1=f'"{",".join(FINOPS_LENSES["metrics"])}"', allow_blank=True)
    dv_a = DataValidation(type="list", formula1=f'"{",".join(FINOPS_LENSES["adoption"])}"', allow_blank=True)
    dv_auto = DataValidation(type="list", formula1=f'"{",".join(FINOPS_LENSES["automation"])}"', allow_blank=True)

    ws.add_data_validation(dv_k)
    ws.add_data_validation(dv_p)
    ws.add_data_validation(dv_m)
    ws.add_data_validation(dv_a)
    ws.add_data_validation(dv_auto)

    start_row = 5
    # Only ever populate this tab from real, caller-supplied lens_assessments
    # data -- never fabricate rows, scores, departments, or narrative comments.
    raw_records = (data.get("lens_assessments") if data else None) or []
    sample_records = [r for r in raw_records if has_captured_value(r)]

    if blank_template:
        total_rows = max(len(sample_records) + 8, 22)
    else:
        total_rows = max(len(sample_records), 1)
    end_row = start_row + total_rows - 1

    # Attach DataValidation ranges
    dv_group.add(f"B{start_row}:B{end_row}")
    dv_cap.add(f"C{start_row}:C{end_row}")

    dv_k.add(f"D{start_row}:D{end_row}")
    dv_k.add(f"I{start_row}:I{end_row}")

    dv_p.add(f"E{start_row}:E{end_row}")
    dv_p.add(f"J{start_row}:J{end_row}")

    dv_m.add(f"F{start_row}:F{end_row}")
    dv_m.add(f"K{start_row}:K{end_row}")

    dv_a.add(f"G{start_row}:G{end_row}")
    dv_a.add(f"L{start_row}:L{end_row}")

    dv_auto.add(f"H{start_row}:H{end_row}")
    dv_auto.add(f"M{start_row}:M{end_row}")

    for idx in range(start_row, end_row + 1):
        ws.row_dimensions[idx].height = 28
        row_offset = idx - start_row

        record = None
        if row_offset < len(sample_records):
            raw_rec = sample_records[row_offset]
            if isinstance(raw_rec, tuple):
                record = {
                    "date": raw_rec[0], "group": raw_rec[1], "cap": raw_rec[2],
                    "t_k": raw_rec[3], "t_p": raw_rec[4], "t_m": raw_rec[5], "t_a": raw_rec[6], "t_auto": raw_rec[7],
                    "c_k": raw_rec[8], "c_p": raw_rec[9], "c_m": raw_rec[10], "c_a": raw_rec[11], "c_auto": raw_rec[12],
                    "comments": raw_rec[13],
                }
            elif isinstance(raw_rec, dict):
                t_lenses = raw_rec.get("target_lenses") or {}
                c_lenses = raw_rec.get("current_lenses") or {}

                def _resolve_lens_text(lens_type: str, val: Any) -> str:
                    opts = FINOPS_LENSES.get(lens_type, [])
                    if val is None:
                        return ""
                    val_str = str(val).strip()
                    for opt in opts:
                        if val_str == opt or val_str.startswith(f"{opt.split('/')[0].strip()} /"):
                            return opt
                    try:
                        idx_num = int(re.match(r"^(\d+)", val_str).group(1))
                        return opts[min(max(idx_num, 0), len(opts) - 1)]
                    except Exception:
                        return val_str

                t_k_val = t_lenses.get("knowledge", raw_rec.get("knowledge_target"))
                t_p_val = t_lenses.get("process", raw_rec.get("process_target"))
                t_m_val = t_lenses.get("metrics", raw_rec.get("metrics_target"))
                t_a_val = t_lenses.get("adoption", raw_rec.get("adoption_target"))
                t_auto_val = t_lenses.get("automation", raw_rec.get("automation_target"))

                c_k_val = c_lenses.get("knowledge", raw_rec.get("knowledge_current"))
                c_p_val = c_lenses.get("process", raw_rec.get("process_current"))
                c_m_val = c_lenses.get("metrics", raw_rec.get("metrics_current"))
                c_a_val = c_lenses.get("adoption", raw_rec.get("adoption_current"))
                c_auto_val = c_lenses.get("automation", raw_rec.get("automation_current"))

                record = {
                    "date": raw_rec.get("date", ""),
                    "group": raw_rec.get("target_group", ""),
                    "cap": raw_rec.get("capability", ""),
                    "t_k": _resolve_lens_text("knowledge", t_k_val),
                    "t_p": _resolve_lens_text("process", t_p_val),
                    "t_m": _resolve_lens_text("metrics", t_m_val),
                    "t_a": _resolve_lens_text("adoption", t_a_val),
                    "t_auto": _resolve_lens_text("automation", t_auto_val),
                    "c_k": _resolve_lens_text("knowledge", c_k_val),
                    "c_p": _resolve_lens_text("process", c_p_val),
                    "c_m": _resolve_lens_text("metrics", c_m_val),
                    "c_a": _resolve_lens_text("adoption", c_a_val),
                    "c_auto": _resolve_lens_text("automation", c_auto_val),
                    "comments": raw_rec.get("comments", raw_rec.get("notes", "")),
                }

        # Col A: Date
        c_date = ws.cell(row=idx, column=1, value=record["date"] if record else "")
        c_date.alignment = Alignment(horizontal="center", vertical="center")
        c_date.font = font_regular
        c_date.border = cell_border

        # Col B: Target Group
        c_grp = ws.cell(row=idx, column=2, value=record["group"] if record else "")
        c_grp.alignment = Alignment(horizontal="center", vertical="center")
        c_grp.font = font_bold
        c_grp.border = cell_border
        c_grp.fill = input_fill

        # Col C: Target Capability Scope
        c_cap = ws.cell(row=idx, column=3, value=record["cap"] if record else "")
        c_cap.alignment = Alignment(horizontal="left", vertical="center")
        c_cap.font = font_bold
        c_cap.border = cell_border
        c_cap.fill = input_fill

        # Cols D-H: Target Lenses
        ws.cell(row=idx, column=4, value=record["t_k"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=5, value=record["t_p"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=6, value=record["t_m"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=7, value=record["t_a"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=8, value=record["t_auto"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        for c in range(4, 9):
            ws.cell(row=idx, column=c).border = input_border
            ws.cell(row=idx, column=c).fill = input_fill
            ws.cell(row=idx, column=c).font = font_regular

        # Cols I-M: Current Lenses
        ws.cell(row=idx, column=9, value=record["c_k"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=10, value=record["c_p"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=11, value=record["c_m"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=12, value=record["c_a"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(row=idx, column=13, value=record["c_auto"] if record else "").alignment = Alignment(horizontal="center", vertical="center")
        for c in range(9, 14):
            ws.cell(row=idx, column=c).border = input_border
            ws.cell(row=idx, column=c).fill = input_fill
            ws.cell(row=idx, column=c).font = font_input

        # Col N: Current Score (Sum of I..M; partial lenses sum cleanly without #VALUE!)
        f_c_score = f'=IF(COUNTA(I{idx}:M{idx})=0, "", (IF(I{idx}="",0,VALUE(LEFT(I{idx},1))) + IF(J{idx}="",0,VALUE(LEFT(J{idx},1))) + IF(K{idx}="",0,VALUE(LEFT(K{idx},1))) + IF(L{idx}="",0,VALUE(LEFT(L{idx},1))) + IF(M{idx}="",0,VALUE(LEFT(M{idx},1)))))'
        c_n = ws.cell(row=idx, column=14, value=f_c_score)
        c_n.font = font_bold
        c_n.alignment = Alignment(horizontal="center", vertical="center")
        c_n.border = cell_border

        # Col O: Target Score (Sum of D..H; partial lenses sum cleanly without #VALUE!)
        f_t_score = f'=IF(COUNTA(D{idx}:H{idx})=0, "", (IF(D{idx}="",0,VALUE(LEFT(D{idx},1))) + IF(E{idx}="",0,VALUE(LEFT(E{idx},1))) + IF(F{idx}="",0,VALUE(LEFT(F{idx},1))) + IF(G{idx}="",0,VALUE(LEFT(G{idx},1))) + IF(H{idx}="",0,VALUE(LEFT(H{idx},1)))))'
        c_o = ws.cell(row=idx, column=15, value=f_t_score)
        c_o.font = font_bold
        c_o.alignment = Alignment(horizontal="center", vertical="center")
        c_o.border = cell_border

        # Col P: Relative to Target (Gap = Target - Current; positive = remaining gap)
        f_gap = f'=IF(OR(N{idx}="",O{idx}=""), "", O{idx}-N{idx})'
        c_p = ws.cell(row=idx, column=16, value=f_gap)
        c_p.font = font_bold
        c_p.alignment = Alignment(horizontal="center", vertical="center")
        c_p.border = cell_border

        # Col Q: % Progress
        f_prog = f'=IF(OR(N{idx}="",O{idx}="",O{idx}=0), "", N{idx}/O{idx})'
        c_q = ws.cell(row=idx, column=17, value=f_prog)
        c_q.font = font_regular
        c_q.number_format = "0.0%"
        c_q.alignment = Alignment(horizontal="center", vertical="center")
        c_q.border = cell_border

        # Col R: Current Maturity (Aligned with 2.3/3.8 on 0-5 scale: Crawl 0-9, Walk 10-15, Run 16-20)
        f_c_mat = f'=IF(N{idx}="","", IF(N{idx}>=16, "Run", IF(N{idx}>=10, "Walk", "Crawl")))'
        c_r = ws.cell(row=idx, column=18, value=f_c_mat)
        c_r.font = font_bold
        c_r.alignment = Alignment(horizontal="center", vertical="center")
        c_r.border = cell_border

        # Col S: Target Maturity
        f_t_mat = f'=IF(O{idx}="","", IF(O{idx}>=16, "Run", IF(O{idx}>=10, "Walk", "Crawl")))'
        c_s = ws.cell(row=idx, column=19, value=f_t_mat)
        c_s.font = font_bold
        c_s.alignment = Alignment(horizontal="center", vertical="center")
        c_s.border = cell_border

        # Col T: Comments / Verification Evidence
        c_t = ws.cell(row=idx, column=20, value=record["comments"] if record else "")
        c_t.font = font_regular
        c_t.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c_t.border = cell_border

        # Cols U-Y: Lens Gaps (Target - Current; positive = remaining gap)
        lens_cols = [("I", "D", 21), ("J", "E", 22), ("K", "F", 23), ("L", "G", 24), ("M", "H", 25)]
        for c_col, t_col, out_col in lens_cols:
            f_l_gap = f'=IF(OR({c_col}{idx}="",{t_col}{idx}=""), "", VALUE(LEFT({t_col}{idx},1))-VALUE(LEFT({c_col}{idx},1)))'
            c_gap = ws.cell(row=idx, column=out_col, value=f_l_gap)
            c_gap.font = font_regular
            c_gap.alignment = Alignment(horizontal="center", vertical="center")
            c_gap.border = cell_border

    # Summary Row
    summary_row = end_row + 1
    ws.row_dimensions[summary_row].height = 28

    ws.cell(row=summary_row, column=1, value="COMPOSITE AVERAGE").alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(row=summary_row, column=2, value="All Target Groups").alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(row=summary_row, column=3, value="Cohort Overview").alignment = Alignment(horizontal="left", vertical="center")

    for c in range(1, 14):
        cell = ws.cell(row=summary_row, column=c)
        cell.font = font_bold
        cell.fill = amber_header_fill
        cell.border = cell_border

    # Average Current Score
    c_tot_curr = ws.cell(row=summary_row, column=14, value=f'=IFERROR(AVERAGE(N{start_row}:N{end_row}), "")')
    c_tot_curr.font = font_bold
    c_tot_curr.fill = amber_header_fill
    c_tot_curr.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_curr.number_format = "0.0"
    c_tot_curr.border = cell_border

    # Average Target Score
    c_tot_tgt = ws.cell(row=summary_row, column=15, value=f'=IFERROR(AVERAGE(O{start_row}:O{end_row}), "")')
    c_tot_tgt.font = font_bold
    c_tot_tgt.fill = amber_header_fill
    c_tot_tgt.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_tgt.number_format = "0.0"
    c_tot_tgt.border = cell_border

    # Composite Gap (Target - Current)
    c_tot_gap = ws.cell(row=summary_row, column=16, value=f'=IF(OR(N{summary_row}="",O{summary_row}=""), "", O{summary_row}-N{summary_row})')
    c_tot_gap.font = font_bold
    c_tot_gap.fill = amber_header_fill
    c_tot_gap.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_gap.number_format = "0.0"
    c_tot_gap.border = cell_border

    # Composite Progress
    c_tot_prog = ws.cell(row=summary_row, column=17, value=f'=IF(OR(N{summary_row}="",O{summary_row}="",O{summary_row}=0), "", N{summary_row}/O{summary_row})')
    c_tot_prog.font = font_bold
    c_tot_prog.fill = amber_header_fill
    c_tot_prog.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_prog.number_format = "0.0%"
    c_tot_prog.border = cell_border

    # Composite Current Maturity (Aligned: Crawl 0-9, Walk 10-15, Run 16-20)
    c_tot_c_mat = ws.cell(row=summary_row, column=18, value=f'=IF(N{summary_row}="", "", IF(N{summary_row}>=16, "Run", IF(N{summary_row}>=10, "Walk", "Crawl")))')
    c_tot_c_mat.font = font_bold
    c_tot_c_mat.fill = amber_header_fill
    c_tot_c_mat.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_c_mat.border = cell_border

    # Composite Target Maturity
    c_tot_t_mat = ws.cell(row=summary_row, column=19, value=f'=IF(O{summary_row}="", "", IF(O{summary_row}>=16, "Run", IF(O{summary_row}>=10, "Walk", "Crawl")))')
    c_tot_t_mat.font = font_bold
    c_tot_t_mat.fill = amber_header_fill
    c_tot_t_mat.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_t_mat.border = cell_border

    for c in range(20, 26):
        cell = ws.cell(row=summary_row, column=c)
        cell.font = font_bold
        cell.fill = amber_header_fill
        cell.border = cell_border

    # Apply conditional formatting
    _apply_maturity_conditional_formatting(ws, f"R{start_row}:S{summary_row}")

    ws.conditional_formatting.add(
        f"P{start_row}:P{summary_row}",
        CellIsRule(operator="greaterThanOrEqual", formula=['0'], fill=green_fill, font=Font(name="Arial", size=9, bold=True, color="166534")),
    )
    ws.conditional_formatting.add(
        f"P{start_row}:P{summary_row}",
        CellIsRule(operator="between", formula=['-3', '-1'], fill=yellow_fill, font=Font(name="Arial", size=9, bold=True, color="92400E")),
    )
    ws.conditional_formatting.add(
        f"P{start_row}:P{summary_row}",
        CellIsRule(operator="lessThan", formula=['-3'], fill=red_fill, font=Font(name="Arial", size=9, bold=True, color="991B1B")),
    )

    return {
        "start_row": start_row,
        "end_row": end_row,
        "summary_row": summary_row,
        "row_count": total_rows,
        "captured_count": len(sample_records),
    }



def _coalesce_maturity_ranges(tab_title: str, cells: List[str]) -> List[str]:
    """Coalesces individual cell references (e.g. ['J5', 'J6', 'J7', 'J12']) on a
    single worksheet into minimal contiguous Excel range references suitable for
    standard non-array COUNTIF formulas (e.g. ["'Tab'!J5:J7", "'Tab'!J12:J12"])."""
    by_col: Dict[str, List[int]] = {}
    for cell_ref in cells:
        m = re.match(r"^([A-Z]+)(\d+)$", str(cell_ref).strip())
        if not m:
            continue
        by_col.setdefault(m.group(1), []).append(int(m.group(2)))

    ranges: List[str] = []
    for col_let in sorted(by_col):
        rows = sorted(set(by_col[col_let]))
        if not rows:
            continue
        run_start = rows[0]
        run_end = rows[0]
        for r in rows[1:]:
            if r == run_end + 1:
                run_end = r
            else:
                ranges.append(f"'{tab_title}'!{col_let}{run_start}:{col_let}{run_end}")
                run_start = r
                run_end = r
        ranges.append(f"'{tab_title}'!{col_let}{run_start}:{col_let}{run_end}")
    return ranges


def _build_scorecard_average_formula(ranges: List[str]) -> str:
    """Builds a standard, universal Excel formula averaging all scored maturity cells
    (Run=4.5, Walk=3.0, Crawl=1.5) across one or more contiguous ranges while ignoring
    blank and 'N/A' cells."""
    run_expr = "+".join(f'COUNTIF({r},"Run")' for r in ranges)
    walk_expr = "+".join(f'COUNTIF({r},"Walk")' for r in ranges)
    crawl_expr = "+".join(f'COUNTIF({r},"Crawl")' for r in ranges)
    cnt_expr = f"({run_expr}+{walk_expr}+{crawl_expr})"
    return f'=IF({cnt_expr}>0, (({run_expr})*4.5+({walk_expr})*3+({crawl_expr})*1.5)/{cnt_expr}, "")'


def _create_scorecard_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]] = None,
    *,
    blank_template: bool = False,
    captured_cell_map: Optional[Dict[Tuple[str, str], str]] = None,
    tab_first_scored_cell: Optional[Dict[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    """Builds the FinOps Maturity Assessment Scorecard & Grading tab with configurable percentage weights.

    Each scorecard area aggregates (averages) ALL answered scored questions mapped to that
    area across its domain tab (Run=4.5, Walk=3.0, Crawl=1.5; blanks and N/A excluded)
    rather than relying on a single proxy anchor question.

    In blank-template mode, all 8 capability areas are included with dynamic cross-sheet
    COUNTIF average formulas and no fabricated default maturity levels. In captured-data
    mode, only capability areas with captured metrics or domain maturity in `data` are
    included; returns None (skipping the tab) when none were captured.
    """
    def _blank_template_cells(tab_title: str, item_ids: List[str]) -> List[str]:
        for tab in QUESTIONNAIRE_TABS:
            if tab["title"] == tab_title:
                has_cap_col = bool(tab.get("has_capability_column"))
                ordered_items = (
                    sorted(tab["items"], key=lambda it: it.get("capability", ""))
                    if has_cap_col
                    else tab["items"]
                )
                mat_col = "J" if has_cap_col else "I"
                id_to_cell = {
                    item["id"]: f"{mat_col}{5 + idx}"
                    for idx, item in enumerate(ordered_items)
                    if "{row}" in item.get("maturity_formula", "")
                }
                return [id_to_cell[iid] for iid in item_ids if iid in id_to_cell]
        return []

    domain_specs = [
        {
            "id": "CAP-001",
            "name": SCORECARD_AREA_BY_ID["CAP-001"].label,
            "phase": SCORECARD_AREA_BY_ID["CAP-001"].phase,
            "tab": "Understand Usage & Cost",
            "item_ids": ["UUC-01", "UUC-02", "UUC-04", "UUC-06", "UUC-07", "UUC-08", "UUC-09", "UUC-18", "UUC-10"],
            "domain_keys": ["cost_allocation_and_metadata", "ai_and_data_platforms"],
        },
        {
            "id": "CAP-002",
            "name": SCORECARD_AREA_BY_ID["CAP-002"].label,
            "phase": SCORECARD_AREA_BY_ID["CAP-002"].phase,
            "tab": "Understand Usage & Cost",
            "item_ids": ["UUC-13", "UUC-14", "UUC-15", "UUC-16", "UUC-17", "UUC-11", "UUC-12"],
            "domain_keys": ["cost_allocation_and_metadata"],
        },
        {
            "id": "CAP-003",
            "name": SCORECARD_AREA_BY_ID["CAP-003"].label,
            "phase": SCORECARD_AREA_BY_ID["CAP-003"].phase,
            "tab": "Quantify Business Value",
            "item_ids": ["QBV-02", "QBV-03", "QBV-04", "QBV-05", "QBV-01", "QBV-07"],
            "domain_keys": ["budgeting_and_forecasting"],
        },
        {
            "id": "CAP-004",
            "name": SCORECARD_AREA_BY_ID["CAP-004"].label,
            "phase": SCORECARD_AREA_BY_ID["CAP-004"].phase,
            "tab": "Quantify Business Value",
            "item_ids": ["QBV-10", "QBV-06", "QBV-11", "QBV-12"],
            "domain_keys": ["unit_economics_and_kpis"],
        },
        {
            "id": "CAP-005",
            "name": SCORECARD_AREA_BY_ID["CAP-005"].label,
            "phase": SCORECARD_AREA_BY_ID["CAP-005"].phase,
            "tab": "Optimize - Rates & Commit",
            "item_ids": [
                "OPT-RATE-04", "OPT-RATE-05", "OPT-RATE-06", "OPT-RATE-07",
                "OPT-RATE-01", "OPT-RATE-08", "OPT-RATE-09", "OPT-RATE-02",
                "OPT-RATE-03", "OPT-RATE-10", "OPT-RATE-11", "OPT-RATE-12",
            ],
            "domain_keys": ["rate_optimization"],
        },
        {
            "id": "CAP-006",
            "name": SCORECARD_AREA_BY_ID["CAP-006"].label,
            "phase": SCORECARD_AREA_BY_ID["CAP-006"].phase,
            "tab": "Optimize - Workload & Waste",
            "item_ids": [
                "OPT-WORK-02", "OPT-WORK-03", "OPT-WORK-04", "OPT-WORK-05",
                "OPT-WORK-06", "OPT-WORK-07", "OPT-WORK-08", "OPT-WORK-09",
                "OPT-WORK-10", "OPT-WORK-12", "OPT-WORK-11", "OPT-WORK-01",
            ],
            "domain_keys": ["workload_optimization", "sustainability"],
        },
        {
            "id": "CAP-007",
            "name": SCORECARD_AREA_BY_ID["CAP-007"].label,
            "phase": SCORECARD_AREA_BY_ID["CAP-007"].phase,
            "tab": "Optimize - Network, Data, AI",
            "item_ids": ["OPT-TECH-01", "OPT-TECH-02", "OPT-TECH-03", "OPT-TECH-04", "OPT-TECH-05"],
            "domain_keys": ["network_and_data_transfer"],
        },
        {
            "id": "CAP-008",
            "name": SCORECARD_AREA_BY_ID["CAP-008"].label,
            "phase": SCORECARD_AREA_BY_ID["CAP-008"].phase,
            "tab": "Manage FinOps Practice",
            "item_ids": [
                "MGT-05", "MGT-06", "MGT-07", "MGT-03", "MGT-04",
                "MGT-08", "MGT-09", "MGT-10", "MGT-02", "MGT-01", "MGT-11", "MGT-12",
            ],
            "domain_keys": ["organizational_governance_and_culture"],
        },
    ]

    norm_domains = normalize_captured_domains(data or {})
    cell_map = captured_cell_map or {}
    tab_fallback_map = tab_first_scored_cell or {}

    def _domain_text_summary(domain_keys: List[str], field: str) -> str:
        parts: List[str] = []
        for dk in domain_keys:
            dval = norm_domains.get(dk)
            if isinstance(dval, dict) and has_captured_value(dval.get(field)):
                parts.append(str(dval[field]).strip())
        return "; ".join(parts)

    def _domain_direct_maturity(domain_keys: List[str]) -> Optional[str]:
        for dk in domain_keys:
            dval = norm_domains.get(dk)
            if isinstance(dval, dict):
                mat = str(dval.get("maturity") or "").strip()
                if mat in ("Crawl", "Walk", "Run"):
                    return mat
        return None

    active_specs: List[Dict[str, Any]] = []
    if blank_template:
        for spec in domain_specs:
            matched_cells = [
                cell_map[(spec["tab"], iid)]
                for iid in spec["item_ids"]
                if (spec["tab"], iid) in cell_map
            ]
            if not matched_cells:
                matched_cells = _blank_template_cells(spec["tab"], spec["item_ids"])
            resolved_ranges = _coalesce_maturity_ranges(spec["tab"], matched_cells)
            active_specs.append({**spec, "resolved_ranges": resolved_ranges, "direct_maturity": None})
    else:
        for spec in domain_specs:
            matched_cells = [
                cell_map[(spec["tab"], iid)]
                for iid in spec["item_ids"]
                if (spec["tab"], iid) in cell_map
            ]
            resolved_ranges = _coalesce_maturity_ranges(spec["tab"], matched_cells)
            direct_mat = _domain_direct_maturity(spec["domain_keys"])
            if resolved_ranges:
                active_specs.append({**spec, "resolved_ranges": resolved_ranges, "direct_maturity": direct_mat})
            elif direct_mat and spec["id"] != "CAP-002":
                active_specs.append({**spec, "resolved_ranges": [], "direct_maturity": direct_mat})

    if not active_specs:
        return None

    ws = wb.create_sheet(title="Maturity Scorecard & Grading")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "0F172A"

    resolved_w = resolve_weights(data)
    sc_weights = resolved_w["scorecard_area_weights"]

    dark_navy_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    dark_slate_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    light_slate_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    blue_header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    amber_header_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")

    green_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    yellow_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    red_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="CBD5E1")
    font_sec_title = Font(name="Arial", size=11, bold=True, color="0F172A")
    font_kpi_label = Font(name="Arial", size=9, bold=True, color="475569")
    font_kpi_value = Font(name="Arial", size=15, bold=True, color="1E3A8A")
    font_table_hdr = Font(name="Arial", size=9, bold=True, color="FFFFFF")
    font_bold = Font(name="Arial", size=9, bold=True)
    font_regular = Font(name="Arial", size=9)
    font_input = Font(name="Arial", size=9, bold=True, color="1E3A8A")
    font_note = Font(name="Arial", size=8, italic=True, color="334155")

    thin_border_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    thick_input_side = Side(style="medium", color="3B82F6")
    input_border = Border(left=thick_input_side, right=thick_input_side, top=thin_border_side, bottom=thin_border_side)

    start_row = 10
    end_row = start_row + len(active_specs) - 1
    summary_row = end_row + 1

    # 1. Main Banner
    ws.merge_cells("A1:K1")
    ws["A1"] = "FINOPS MATURITY ASSESSMENT SCORECARD & GAP ANALYSIS"
    ws["A1"].font = font_banner
    ws["A1"].fill = dark_navy_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:K2")
    ws["A2"] = (
        "Adapted from FinOps Foundation Framework & FOCUS 1.1 (CC BY 4.0; Independent, Not Endorsed) | "
        "Percentage-Weighted Maturity Scoring & Configurable Capability Weights"
    )
    ws["A2"].font = font_subbanner
    ws["A2"].fill = dark_navy_fill
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # 2. Executive KPI Summary Cards
    ws.row_dimensions[3].height = 10

    ws.merge_cells("A4:C4")
    ws["A4"] = "OVERALL FINOPS MATURITY"
    ws["A4"].font = font_kpi_label
    ws["A4"].fill = light_slate_fill
    ws["A4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("A5:C5")
    ws["A5"] = f'=IF(ISNUMBER(E{summary_row}), IF(E{summary_row}>=3.8, "Run", IF(E{summary_row}>=2.3, "Walk", "Crawl")), "Not Assessed")'
    ws["A5"].font = font_kpi_value
    ws["A5"].fill = light_slate_fill
    ws["A5"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("D4:F4")
    ws["D4"] = "WEIGHTED COMPOSITE SCORE (1.0 - 5.0)"
    ws["D4"].font = font_kpi_label
    ws["D4"].fill = light_slate_fill
    ws["D4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("D5:F5")
    ws["D5"] = f"=E{summary_row}"
    ws["D5"].font = font_kpi_value
    ws["D5"].fill = light_slate_fill
    ws["D5"].alignment = Alignment(horizontal="center", vertical="center")
    ws["D5"].number_format = "0.00"

    ws.merge_cells("G4:I4")
    ws["G4"] = "TARGET MATURITY LEVEL"
    ws["G4"].font = font_kpi_label
    ws["G4"].fill = light_slate_fill
    ws["G4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("G5:I5")
    ws["G5"] = '=IF(A5="Not Assessed", "Not Assessed", IF(A5="Run", "Run (Maintain & Innovate)", "Walk / Run Transition"))'
    ws["G5"].font = font_kpi_value
    ws["G5"].fill = light_slate_fill
    ws["G5"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("J4:K4")
    ws["J4"] = "TOTAL CONFIGURED WEIGHT"
    ws["J4"].font = font_kpi_label
    ws["J4"].fill = light_slate_fill
    ws["J4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("J5:K5")
    ws["J5"] = f"=I{summary_row}"
    ws["J5"].font = font_kpi_value
    ws["J5"].fill = light_slate_fill
    ws["J5"].alignment = Alignment(horizontal="center", vertical="center")
    ws["J5"].number_format = "0.0%"

    for r in range(4, 6):
        ws.row_dimensions[r].height = 22
        for c in range(1, 12):
            ws.cell(row=r, column=c).border = cell_border

    # Section 1: Domain-Level Scorecard Table
    ws.row_dimensions[7].height = 12
    ws.merge_cells("A8:K8")
    ws["A8"] = "1. CAPABILITY DOMAIN MATURITY ASSESSMENT (WEIGHTED COMPOSITE EVALUATED FROM TAB RESPONSES)"
    ws["A8"].font = font_sec_title
    ws.row_dimensions[8].height = 22

    scorecard_headers = [
        ("ID", 10),
        ("FinOps Capability Domain", 34),
        ("Lifecycle Phase", 14),
        ("Current Maturity", 18),
        ("Score (1-5)", 14),
        ("Current Assessment Grading", 28),
        ("Observed Findings / Strengths", 44),
        ("Priority Recommendations / Actions", 48),
        ("Weight (%) [Edit]", 16),
        ("Effective Weight (%)", 18),
        ("Weighted Score", 16),
    ]

    hdr_row = 9
    ws.row_dimensions[hdr_row].height = 26
    for c_idx, (h_name, width) in enumerate(scorecard_headers, start=1):
        c = ws.cell(row=hdr_row, column=c_idx, value=h_name)
        c.font = font_table_hdr
        c.fill = blue_header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = cell_border
        col_let = get_column_letter(c_idx)
        ws.column_dimensions[col_let].width = width

    cap_rows: Dict[str, int] = {}
    for idx, spec in enumerate(active_specs, start=start_row):
        cap_rows[spec["id"]] = idx
        ws.row_dimensions[idx].height = 36

        c1 = ws.cell(row=idx, column=1, value=spec["id"])
        c1.font = font_bold
        c1.alignment = Alignment(horizontal="center", vertical="center")
        c1.border = cell_border

        c2 = ws.cell(row=idx, column=2, value=spec["name"])
        c2.font = font_bold
        c2.alignment = Alignment(horizontal="left", vertical="center")
        c2.border = cell_border

        c3 = ws.cell(row=idx, column=3, value=spec["phase"])
        c3.font = font_regular
        c3.alignment = Alignment(horizontal="center", vertical="center")
        c3.border = cell_border

        if spec["resolved_ranges"]:
            # Multi-question average across all scored questions in this scorecard area
            # (Run=4.5, Walk=3.0, Crawl=1.5; blanks and N/A excluded from denominator).
            formula_score = _build_scorecard_average_formula(spec["resolved_ranges"])
            formula_mat = f'=IF(ISNUMBER(E{idx}), IF(E{idx}>=3.8, "Run", IF(E{idx}>=2.3, "Walk", "Crawl")), "")'
        else:
            formula_mat = spec["direct_maturity"] or ""
            formula_score = f'=IF(D{idx}="Run", 4.5, IF(D{idx}="Walk", 3.0, IF(D{idx}="Crawl", 1.5, "")))'

        c4 = ws.cell(row=idx, column=4, value=formula_mat)
        c4.font = font_bold
        c4.alignment = Alignment(horizontal="center", vertical="center")
        c4.border = cell_border

        c5 = ws.cell(row=idx, column=5, value=formula_score)
        c5.font = font_bold
        c5.alignment = Alignment(horizontal="center", vertical="center")
        c5.border = cell_border
        c5.number_format = "0.00"

        formula_grade = f'=IF(D{idx}="Run", "GOOD (Best Practice)", IF(D{idx}="Walk", "NEEDS WORK (Progressing)", IF(D{idx}="Crawl", "CRITICAL GAP (Urgent Action)", "NOT ASSESSED")))'
        c6 = ws.cell(row=idx, column=6, value=formula_grade)
        c6.font = font_bold
        c6.alignment = Alignment(horizontal="center", vertical="center")
        c6.border = cell_border

        obs_findings = "" if blank_template else _domain_text_summary(spec["domain_keys"], "findings")
        obs_recs = "" if blank_template else _domain_text_summary(spec["domain_keys"], "recommendations")

        c7 = ws.cell(row=idx, column=7, value=obs_findings)
        c7.font = font_regular
        c7.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c7.border = cell_border

        c8 = ws.cell(row=idx, column=8, value=obs_recs)
        c8.font = font_regular
        c8.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c8.border = cell_border

        # Col I (9): Editable Percentage Weight (stored as decimal fraction formatted 0.0%)
        weight_pct = float(sc_weights.get(spec["id"], DEFAULT_SCORECARD_AREA_WEIGHTS.get(spec["id"], 12.5)))
        c9 = ws.cell(row=idx, column=9, value=round(weight_pct / 100.0, 4))
        c9.font = font_input
        c9.fill = input_fill
        c9.alignment = Alignment(horizontal="center", vertical="center")
        c9.border = input_border
        c9.number_format = "0.0%"

        # Col J (10): Effective Auto-Normalized Weight (%)
        c10 = ws.cell(row=idx, column=10, value=f"=IF(SUM($I${start_row}:$I${end_row})>0, I{idx}/SUM($I${start_row}:$I${end_row}), 0)")
        c10.font = font_regular
        c10.alignment = Alignment(horizontal="center", vertical="center")
        c10.border = cell_border
        c10.number_format = "0.0%"

        # Col K (11): Weighted Score Contribution
        c11 = ws.cell(row=idx, column=11, value=f"=IF(ISNUMBER(E{idx}), E{idx}*J{idx}, 0)")
        c11.font = font_bold
        c11.alignment = Alignment(horizontal="center", vertical="center")
        c11.border = cell_border
        c11.number_format = "0.00"

    # Summary Row: Weighted Composite Averages
    ws.row_dimensions[summary_row].height = 28

    c_tot_label = ws.cell(row=summary_row, column=1, value="COMPOSITE")
    c_tot_label.font = font_bold
    c_tot_label.fill = amber_header_fill
    c_tot_label.alignment = Alignment(horizontal="center", vertical="center")

    c_tot_desc = ws.cell(row=summary_row, column=2, value="FinOps Foundation Framework Weighted Composite")
    c_tot_desc.font = font_bold
    c_tot_desc.fill = amber_header_fill
    c_tot_desc.alignment = Alignment(horizontal="left", vertical="center")

    c_tot_ph = ws.cell(row=summary_row, column=3, value="Overall")
    c_tot_ph.font = font_bold
    c_tot_ph.fill = amber_header_fill
    c_tot_ph.alignment = Alignment(horizontal="center", vertical="center")

    c_tot_mat = ws.cell(row=summary_row, column=4, value=f'=IF(ISNUMBER(E{summary_row}), IF(E{summary_row}>=3.8, "Run", IF(E{summary_row}>=2.3, "Walk", "Crawl")), "")')
    c_tot_mat.font = font_kpi_value
    c_tot_mat.fill = amber_header_fill
    c_tot_mat.alignment = Alignment(horizontal="center", vertical="center")

    # Weighted average using auto-normalized Col J weights and safely ignoring blank/unassessed cells
    c_tot_score = ws.cell(
        row=summary_row,
        column=5,
        value=f'=IF(SUMIF(E{start_row}:E{end_row}, ">0", J{start_row}:J{end_row})>0, SUM(K{start_row}:K{end_row})/SUMIF(E{start_row}:E{end_row}, ">0", J{start_row}:J{end_row}), "")',
    )
    c_tot_score.font = font_kpi_value
    c_tot_score.fill = amber_header_fill
    c_tot_score.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_score.number_format = "0.00"

    c_tot_grade = ws.cell(
        row=summary_row,
        column=6,
        value=f'=IF(D{summary_row}="Run", "GOOD (Best Practice)", IF(D{summary_row}="Walk", "NEEDS WORK (Progressing)", IF(D{summary_row}="Crawl", "CRITICAL GAP (Urgent Action)", "NOT ASSESSED")))',
    )
    c_tot_grade.font = font_bold
    c_tot_grade.fill = amber_header_fill
    c_tot_grade.alignment = Alignment(horizontal="center", vertical="center")

    exec_sum = (data or {}).get("executive_summary") if isinstance((data or {}).get("executive_summary"), dict) else {}
    top_strengths = ""
    top_gaps = ""
    if not blank_template:
        s_list = [str(s).strip() for s in (exec_sum.get("key_strengths") or []) if has_captured_value(s)]
        g_list = [str(g).strip() for g in (exec_sum.get("critical_gaps") or []) if has_captured_value(g)]
        top_strengths = "; ".join(s_list[:2])
        top_gaps = "; ".join(g_list[:2])

    c_tot_good = ws.cell(row=summary_row, column=7, value=top_strengths)
    c_tot_good.font = font_bold
    c_tot_good.fill = amber_header_fill
    c_tot_good.alignment = Alignment(horizontal="left", vertical="center")

    c_tot_bad = ws.cell(row=summary_row, column=8, value=top_gaps)
    c_tot_bad.font = font_bold
    c_tot_bad.fill = amber_header_fill
    c_tot_bad.alignment = Alignment(horizontal="left", vertical="center")

    c_tot_w = ws.cell(row=summary_row, column=9, value=f"=SUM(I{start_row}:I{end_row})")
    c_tot_w.font = font_bold
    c_tot_w.fill = amber_header_fill
    c_tot_w.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_w.number_format = "0.0%"

    c_tot_eff = ws.cell(row=summary_row, column=10, value=f"=SUM(J{start_row}:J{end_row})")
    c_tot_eff.font = font_bold
    c_tot_eff.fill = amber_header_fill
    c_tot_eff.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_eff.number_format = "0.0%"

    c_tot_wscore = ws.cell(row=summary_row, column=11, value=f"=SUM(K{start_row}:K{end_row})")
    c_tot_wscore.font = font_bold
    c_tot_wscore.fill = amber_header_fill
    c_tot_wscore.alignment = Alignment(horizontal="center", vertical="center")
    c_tot_wscore.number_format = "0.00"

    for col_c in range(1, 12):
        ws.cell(row=summary_row, column=col_c).border = cell_border

    # Weighting Configuration Note
    note_row = summary_row + 1
    ws.merge_cells(f"A{note_row}:K{note_row}")
    preset_label = resolved_w.get("preset", "enterprise_default")
    ws[f"A{note_row}"] = (
        f"Weighting Note (Active Profile: {preset_label}): Edit yellow percentage weights in Col I to prioritize client capability areas "
        "(or edit all 22 FinOps Foundation capability weights on the 'Capability Weights & Config' tab). "
        "Effective weights in Col J auto-normalize to 100% and sync back to finops_data.json on import."
    )
    ws[f"A{note_row}"].font = font_note
    ws[f"A{note_row}"].fill = light_slate_fill
    ws[f"A{note_row}"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[note_row].height = 24
    for col_c in range(1, 12):
        ws.cell(row=note_row, column=col_c).border = cell_border

    # Highlight total configured weight green at 100%, amber if unnormalized
    ws.conditional_formatting.add(
        f"I{summary_row}",
        CellIsRule(operator="between", formula=["0.995", "1.005"], fill=green_fill, font=Font(name="Arial", size=9, bold=True, color="166534")),
    )
    ws.conditional_formatting.add(
        f"I{summary_row}",
        CellIsRule(operator="notBetween", formula=["0.995", "1.005"], fill=yellow_fill, font=Font(name="Arial", size=9, bold=True, color="92400E")),
    )
    ws.conditional_formatting.add(
        "J5",
        CellIsRule(operator="between", formula=["0.995", "1.005"], fill=green_fill, font=Font(name="Arial", size=14, bold=True, color="166534")),
    )
    ws.conditional_formatting.add(
        "J5",
        CellIsRule(operator="notBetween", formula=["0.995", "1.005"], fill=yellow_fill, font=Font(name="Arial", size=14, bold=True, color="92400E")),
    )

    # Validate editable Weight (%) column (0% to 100%)
    dv_scorecard_weight = DataValidation(
        type="decimal",
        operator="between",
        formula1="0",
        formula2="1",
        allow_blank=False,
    )
    ws.add_data_validation(dv_scorecard_weight)
    dv_scorecard_weight.add(f"I{start_row}:I{end_row}")

    # Attach maturity dropdown ONLY to manual/direct-maturity rows (where Col E derives from Col D).
    # Formula-averaged rows derive Col D from Col E so an override on Col D would contradict Col E/K.
    manual_rows = [
        start_row + i
        for i, spec in enumerate(active_specs)
        if not spec.get("resolved_ranges")
    ]
    if manual_rows:
        dv_scorecard_mat = DataValidation(
            type="list",
            formula1='"Crawl,Walk,Run,N/A"',
            allow_blank=True,
        )
        ws.add_data_validation(dv_scorecard_mat)
        for mr in manual_rows:
            dv_scorecard_mat.add(f"D{mr}")

    # Conditional formatting for Scorecard Column D and Column F
    _apply_maturity_conditional_formatting(ws, f"D{start_row}:D{summary_row}")

    ws.conditional_formatting.add(
        f"F{start_row}:F{summary_row}",
        CellIsRule(operator="equal", formula=['"GOOD (Best Practice)"'], fill=green_fill, font=Font(name="Arial", size=9, bold=True, color="166534")),
    )
    ws.conditional_formatting.add(
        f"F{start_row}:F{summary_row}",
        CellIsRule(operator="equal", formula=['"NEEDS WORK (Progressing)"'], fill=yellow_fill, font=Font(name="Arial", size=9, bold=True, color="92400E")),
    )
    ws.conditional_formatting.add(
        f"F{start_row}:F{summary_row}",
        CellIsRule(operator="equal", formula=['"CRITICAL GAP (Urgent Action)"'], fill=red_fill, font=Font(name="Arial", size=9, bold=True, color="991B1B")),
    )

    # Section 2: Detailed Rubric & Evaluation Reference
    spacer_row = note_row + 1
    sec2_title_row = spacer_row + 1
    r_hdr_row = sec2_title_row + 1
    ws.row_dimensions[spacer_row].height = 12
    ws.merge_cells(f"A{sec2_title_row}:H{sec2_title_row}")
    ws[f"A{sec2_title_row}"] = "2. DETAILED FINOPS RUBRIC: WHAT IS GOOD, NEEDS IMPROVEMENT, AND CRITICAL GAP"
    ws[f"A{sec2_title_row}"].font = font_sec_title
    ws.row_dimensions[sec2_title_row].height = 22

    rubric_headers = [
        ("ID", 10),
        ("Domain", 24),
        ("Phase", 12),
        ("CRITICAL GAP (Score 1.5 - Crawl)", 38),
        ("NEEDS IMPROVEMENT (Score 3.0 - Walk)", 40),
        ("GOOD / BEST PRACTICE (Score 4.5 - Run)", 42),
        ("Priority Action to Advance", 38),
    ]

    ws.row_dimensions[r_hdr_row].height = 24
    for c_i, (h_text, _) in enumerate(rubric_headers, start=1):
        cell = ws.cell(row=r_hdr_row, column=c_i, value=h_text)
        cell.font = font_table_hdr
        cell.fill = dark_slate_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    rubric_specs = [
        (a.id, a.short_domain, a.phase, a.rubric_crawl, a.rubric_walk, a.rubric_run, a.rubric_action)
        for a in FINOPS_SCORECARD_AREAS
    ]

    active_ids = set(cap_rows.keys())
    filtered_rubric = rubric_specs if blank_template else [r for r in rubric_specs if r[0] in active_ids]

    for r_idx, (r_id, r_dom, r_ph, r_crawl, r_walk, r_run, r_act) in enumerate(filtered_rubric, start=r_hdr_row + 1):
        ws.row_dimensions[r_idx].height = 42

        c_a = ws.cell(row=r_idx, column=1, value=r_id)
        c_a.font = font_bold
        c_a.alignment = Alignment(horizontal="center", vertical="center")
        c_a.border = cell_border

        c_b = ws.cell(row=r_idx, column=2, value=r_dom)
        c_b.font = font_bold
        c_b.alignment = Alignment(horizontal="left", vertical="center")
        c_b.border = cell_border

        c_c = ws.cell(row=r_idx, column=3, value=r_ph)
        c_c.font = font_regular
        c_c.alignment = Alignment(horizontal="center", vertical="center")
        c_c.border = cell_border

        c_d = ws.cell(row=r_idx, column=4, value=r_crawl)
        c_d.font = font_regular
        c_d.fill = red_fill
        c_d.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c_d.border = cell_border

        c_e = ws.cell(row=r_idx, column=5, value=r_walk)
        c_e.font = font_regular
        c_e.fill = yellow_fill
        c_e.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c_e.border = cell_border

        c_f = ws.cell(row=r_idx, column=6, value=r_run)
        c_f.font = font_regular
        c_f.fill = green_fill
        c_f.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c_f.border = cell_border

        c_g = ws.cell(row=r_idx, column=7, value=r_act)
        c_g.font = font_bold
        c_g.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c_g.border = cell_border

    return {
        "cap_rows": cap_rows,
        "start_row": start_row,
        "end_row": end_row,
        "summary_row": summary_row,
        "count": len(active_specs),
    }


def _create_capability_weights_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]] = None,
    *,
    scorecard_meta: Optional[Dict[str, Any]] = None,
) -> None:
    """Builds the configurable 'Capability Weights & Config' tab for all 22 FinOps Foundation
    Capabilities, 4 Domain Rollups, and Scorecard Capability Areas (percentage-normalized to 100%)."""
    ws = wb.create_sheet(title="Capability Weights & Config")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "7C3AED"

    resolved_w = resolve_weights(data)
    cap_weights = resolved_w["capability_weights"]
    preset_name = resolved_w.get("preset", "enterprise_default")
    rationale = resolved_w.get("rationale", "")

    dark_purple_fill = PatternFill(start_color="4C1D95", end_color="4C1D95", fill_type="solid")
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    dark_slate_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    light_slate_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    amber_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    green_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="EDE9FE")
    font_sec = Font(name="Arial", size=11, bold=True, color="0F172A")
    font_hdr = Font(name="Arial", size=9, bold=True, color="FFFFFF")
    font_bold = Font(name="Arial", size=9, bold=True, color="0F172A")
    font_regular = Font(name="Arial", size=9, color="1E293B")
    font_input = Font(name="Arial", size=9, bold=True, color="1E3A8A")
    font_kpi_label = Font(name="Arial", size=8, bold=True, color="475569")
    font_kpi_val = Font(name="Arial", size=12, bold=True, color="4C1D95")

    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    thick_input_side = Side(style="medium", color="3B82F6")
    input_border = Border(left=thick_input_side, right=thick_input_side, top=thin_side, bottom=thin_side)

    # 1. Banner
    ws.merge_cells("A1:G1")
    ws["A1"] = "FINOPS CAPABILITY WEIGHTING CONFIGURATION (PERCENTAGE-NORMALIZED)"
    ws["A1"].font = font_banner
    ws["A1"].fill = dark_purple_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:G2")
    ws["A2"] = (
        "Edit yellow percentage cells in Column D to customize capability weights for this client. "
        "Effective weights auto-normalize to 100% and sync back into finops_data.json, Word report, and Executive Deck on import."
    )
    ws["A2"].font = font_subbanner
    ws["A2"].fill = dark_purple_fill
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # 2. Metadata & Live Status Block (Rows 4-7)
    ws.row_dimensions[3].height = 8
    ws["A4"] = "Active Weighting Preset"
    ws["A4"].font = font_bold
    ws["A4"].fill = light_slate_fill
    ws["A4"].border = cell_border

    ws["B4"] = preset_name
    ws["B4"].font = font_input
    ws["B4"].fill = input_fill
    ws["B4"].border = input_border
    ws["B4"].alignment = Alignment(horizontal="center", vertical="center")

    dv_preset = DataValidation(
        type="list",
        formula1='"enterprise_default,regulated_banking,cost_reduction_sprint,equal,custom"',
        allow_blank=True,
    )
    ws.add_data_validation(dv_preset)
    dv_preset.add("B4")

    ws["A5"] = "Weighting Method"
    ws["A5"].font = font_bold
    ws["A5"].fill = light_slate_fill
    ws["A5"].border = cell_border

    ws["B5"] = resolved_w.get("weighting_method", "percentage_normalized")
    ws["B5"].font = font_regular
    ws["B5"].alignment = Alignment(horizontal="center", vertical="center")
    ws["B5"].border = cell_border

    ws.merge_cells("D4:E4")
    ws["D4"] = "CONFIGURED CAPABILITY WEIGHT SUM"
    ws["D4"].font = font_kpi_label
    ws["D4"].fill = light_slate_fill
    ws["D4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("D5:E5")
    ws["D5"] = "=SUM(D11:D32)"
    ws["D5"].font = font_kpi_val
    ws["D5"].fill = light_slate_fill
    ws["D5"].alignment = Alignment(horizontal="center", vertical="center")
    ws["D5"].number_format = "0.0%"

    ws.merge_cells("F4:G4")
    ws["F4"] = "NORMALIZATION STATUS"
    ws["F4"].font = font_kpi_label
    ws["F4"].fill = light_slate_fill
    ws["F4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("F5:G5")
    ws["F5"] = '=IF(ABS(D5-1)<0.005, "BALANCED (100.0%)", "AUTO-NORMALIZED FROM " & TEXT(D5,"0.0%"))'
    ws["F5"].font = font_bold
    ws["F5"].fill = light_slate_fill
    ws["F5"].alignment = Alignment(horizontal="center", vertical="center")

    for r in (4, 5):
        ws.row_dimensions[r].height = 22
        for c in range(4, 8):
            ws.cell(row=r, column=c).border = cell_border

    ws["A6"] = "Weighting Rationale [Edit]"
    ws["A6"].font = font_bold
    ws["A6"].fill = light_slate_fill
    ws["A6"].border = cell_border

    ws.merge_cells("B6:G6")
    ws["B6"] = rationale
    ws["B6"].font = font_input
    ws["B6"].fill = input_fill
    ws["B6"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[6].height = 34
    for c in range(2, 8):
        ws.cell(row=6, column=c).border = input_border if c == 2 else cell_border

    # Column Widths
    col_widths = {
        "A": 30,
        "B": 32,
        "C": 18,
        "D": 22,
        "E": 22,
        "F": 20,
        "G": 46,
    }
    for col_let, w in col_widths.items():
        ws.column_dimensions[col_let].width = w

    # 3. Section 1: 22 FinOps Foundation Capability Weights
    ws.row_dimensions[8].height = 10
    ws.merge_cells("A9:G9")
    ws["A9"] = "1. FINOPS FOUNDATION CAPABILITY WEIGHTS (22 CAPABILITIES — EDIT YELLOW CELLS IN COLUMN D)"
    ws["A9"].font = font_sec
    ws.row_dimensions[9].height = 22

    cap_headers = [
        "FinOps Domain",
        "FinOps Capability (22 Framework Capabilities)",
        "Default Weight (%)",
        "Configured Weight (%) [Edit]",
        "Effective Normalized (%)",
        "Domain Subtotal (%)",
        "Weighting Guidance & Influence",
    ]
    ws.row_dimensions[10].height = 26
    for c_idx, h_text in enumerate(cap_headers, start=1):
        c = ws.cell(row=10, column=c_idx, value=h_text)
        c.font = font_hdr
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = cell_border

    cap_guidance = CAPABILITY_WEIGHTING_GUIDANCE

    row_cursor = 11
    for dom_key, caps in DOMAIN_TO_CAPABILITIES.items():
        dom_label = DOMAIN_DISPLAY_NAMES[dom_key]
        for cap_name in caps:
            ws.row_dimensions[row_cursor].height = 22
            def_w = float(DEFAULT_CAPABILITY_WEIGHTS.get(cap_name, 0.0)) / 100.0
            cur_w = float(cap_weights.get(cap_name, DEFAULT_CAPABILITY_WEIGHTS.get(cap_name, 0.0))) / 100.0

            c1 = ws.cell(row=row_cursor, column=1, value=dom_label)
            c1.font = font_bold
            c1.alignment = Alignment(horizontal="left", vertical="center")
            c1.border = cell_border

            c2 = ws.cell(row=row_cursor, column=2, value=cap_name)
            c2.font = font_regular
            c2.alignment = Alignment(horizontal="left", vertical="center")
            c2.border = cell_border

            c3 = ws.cell(row=row_cursor, column=3, value=round(def_w, 4))
            c3.font = font_regular
            c3.alignment = Alignment(horizontal="center", vertical="center")
            c3.border = cell_border
            c3.number_format = "0.0%"

            c4 = ws.cell(row=row_cursor, column=4, value=round(cur_w, 4))
            c4.font = font_input
            c4.fill = input_fill
            c4.alignment = Alignment(horizontal="center", vertical="center")
            c4.border = input_border
            c4.number_format = "0.0%"

            c5 = ws.cell(row=row_cursor, column=5, value=f"=IF(SUM($D$11:$D$32)>0, D{row_cursor}/SUM($D$11:$D$32), 0)")
            c5.font = font_bold
            c5.alignment = Alignment(horizontal="center", vertical="center")
            c5.border = cell_border
            c5.number_format = "0.0%"

            c6 = ws.cell(row=row_cursor, column=6, value=f'=SUMIF($A$11:$A$32, A{row_cursor}, $E$11:$E$32)')
            c6.font = font_regular
            c6.alignment = Alignment(horizontal="center", vertical="center")
            c6.border = cell_border
            c6.number_format = "0.0%"

            c7 = ws.cell(row=row_cursor, column=7, value=cap_guidance.get(cap_name, ""))
            c7.font = font_regular
            c7.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c7.border = cell_border

            row_cursor += 1

    # Row 33: Total Row
    tot_row = row_cursor  # 33
    ws.row_dimensions[tot_row].height = 24
    ws.cell(row=tot_row, column=1, value="TOTAL (ALL 22 CAPABILITIES)").font = font_bold
    ws.cell(row=tot_row, column=2, value="22 Framework Capabilities").font = font_bold
    c_def_tot = ws.cell(row=tot_row, column=3, value="=SUM(C11:C32)")
    c_def_tot.number_format = "0.0%"
    c_cfg_tot = ws.cell(row=tot_row, column=4, value="=SUM(D11:D32)")
    c_cfg_tot.number_format = "0.0%"
    c_eff_tot = ws.cell(row=tot_row, column=5, value="=SUM(E11:E32)")
    c_eff_tot.number_format = "0.0%"
    ws.cell(row=tot_row, column=6, value="100.0%").alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(row=tot_row, column=7, value="Set any capability to 0% to exclude it; remaining weights auto-normalize to 100%.")

    for c_idx in range(1, 8):
        cell = ws.cell(row=tot_row, column=c_idx)
        cell.font = font_bold
        cell.fill = amber_fill
        cell.border = cell_border
        if c_idx in (3, 4, 5, 6):
            cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.conditional_formatting.add(
        f"D{tot_row}",
        CellIsRule(operator="between", formula=["0.995", "1.005"], fill=green_fill, font=Font(name="Arial", size=9, bold=True, color="166534")),
    )
    ws.conditional_formatting.add(
        "D5",
        CellIsRule(operator="between", formula=["0.995", "1.005"], fill=green_fill, font=Font(name="Arial", size=12, bold=True, color="166534")),
    )
    ws.conditional_formatting.add(
        "D5",
        CellIsRule(operator="notBetween", formula=["0.995", "1.005"], fill=amber_fill, font=Font(name="Arial", size=12, bold=True, color="92400E")),
    )

    # 4. Section 2: 4 FinOps Domain Weight Rollup Summary (Rows 35-41)
    ws.row_dimensions[34].height = 10
    ws.merge_cells("A35:G35")
    ws["A35"] = "2. FINOPS DOMAIN WEIGHT ROLLUP (DERIVED AUTOMATICALLY FROM SECTION 1)"
    ws["A35"].font = font_sec
    ws.row_dimensions[35].height = 22

    dom_headers = [
        "FinOps Foundation Domain",
        "Capabilities in Domain",
        "Default Domain Weight (%)",
        "Configured Sum (%)",
        "Effective Domain Weight (%)",
        "Delta vs. Default",
        "Notes",
    ]
    ws.row_dimensions[36].height = 24
    for c_idx, h_text in enumerate(dom_headers, start=1):
        c = ws.cell(row=36, column=c_idx, value=h_text)
        c.font = font_hdr
        c.fill = dark_slate_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = cell_border

    for d_idx, (dom_key, caps) in enumerate(DOMAIN_TO_CAPABILITIES.items(), start=37):
        dom_label = DOMAIN_DISPLAY_NAMES[dom_key]
        ws.row_dimensions[d_idx].height = 22
        c1 = ws.cell(row=d_idx, column=1, value=dom_label)
        c1.font = font_bold
        c1.border = cell_border

        c2 = ws.cell(row=d_idx, column=2, value=len(caps))
        c2.font = font_regular
        c2.alignment = Alignment(horizontal="center", vertical="center")
        c2.border = cell_border

        c3 = ws.cell(row=d_idx, column=3, value=f'=SUMIF($A$11:$A$32, A{d_idx}, $C$11:$C$32)')
        c3.font = font_regular
        c3.alignment = Alignment(horizontal="center", vertical="center")
        c3.border = cell_border
        c3.number_format = "0.0%"

        c4 = ws.cell(row=d_idx, column=4, value=f'=SUMIF($A$11:$A$32, A{d_idx}, $D$11:$D$32)')
        c4.font = font_regular
        c4.alignment = Alignment(horizontal="center", vertical="center")
        c4.border = cell_border
        c4.number_format = "0.0%"

        c5 = ws.cell(row=d_idx, column=5, value=f'=SUMIF($A$11:$A$32, A{d_idx}, $E$11:$E$32)')
        c5.font = font_bold
        c5.alignment = Alignment(horizontal="center", vertical="center")
        c5.border = cell_border
        c5.number_format = "0.0%"

        c6 = ws.cell(row=d_idx, column=6, value=f"=E{d_idx}-C{d_idx}")
        c6.font = font_regular
        c6.alignment = Alignment(horizontal="center", vertical="center")
        c6.border = cell_border
        c6.number_format = "+0.0%;-0.0%;0.0%"

        c7 = ws.cell(row=d_idx, column=7, value=f"Weighted average across {len(caps)} capabilities in {dom_label}.")
        c7.font = font_regular
        c7.border = cell_border

    ws.row_dimensions[41].height = 24
    ws.cell(row=41, column=1, value="TOTAL (4 DOMAINS)").font = font_bold
    ws.cell(row=41, column=2, value="=SUM(B37:B40)").alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(row=41, column=3, value="=SUM(C37:C40)").number_format = "0.0%"
    ws.cell(row=41, column=4, value="=SUM(D37:D40)").number_format = "0.0%"
    ws.cell(row=41, column=5, value="=SUM(E37:E40)").number_format = "0.0%"
    ws.cell(row=41, column=6, value="=SUM(F37:F40)").number_format = "+0.0%;-0.0%;0.0%"
    ws.cell(row=41, column=7, value="Applied to Word Report Executive Summary & PowerPoint Domain Charts.")
    for c_idx in range(1, 8):
        cell = ws.cell(row=41, column=c_idx)
        cell.font = font_bold
        cell.fill = amber_fill
        cell.border = cell_border
        if c_idx in (2, 3, 4, 5, 6):
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # 5. Section 3: Scorecard Capability Area Weights (Live Link to Scorecard Col I)
    if scorecard_meta and scorecard_meta.get("cap_rows"):
        sc_cap_rows: Dict[str, int] = scorecard_meta["cap_rows"]
        sc_summary_row: int = scorecard_meta["summary_row"]
        active_cap_ids = [f"CAP-00{i + 1}" for i in range(8) if f"CAP-00{i + 1}" in sc_cap_rows]

        ws.row_dimensions[42].height = 10
        ws.merge_cells("A43:G43")
        ws["A43"] = "3. SCORECARD CAPABILITY AREA WEIGHTS (LIVE SYNC WITH 'MATURITY SCORECARD & GRADING' COL I)"
        ws["A43"].font = font_sec
        ws.row_dimensions[43].height = 22

        sc_headers = [
            "Scorecard ID",
            "Scorecard Capability Area",
            "Default Weight (%)",
            "Active Weight (Scorecard Col I)",
            "Effective Normalized (%)",
            "Scorecard Score (1-5)",
            "Where to Edit",
        ]
        ws.row_dimensions[44].height = 24
        for c_idx, h_text in enumerate(sc_headers, start=1):
            c = ws.cell(row=44, column=c_idx, value=h_text)
            c.font = font_hdr
            c.fill = dark_slate_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = cell_border

        sec3_start = 45
        for idx_i, cap_id in enumerate(active_cap_ids):
            r_target = sec3_start + idx_i
            sc_row = sc_cap_rows[cap_id]
            ws.row_dimensions[r_target].height = 22

            c1 = ws.cell(row=r_target, column=1, value=cap_id)
            c1.font = font_bold
            c1.alignment = Alignment(horizontal="center", vertical="center")
            c1.border = cell_border

            c2 = ws.cell(row=r_target, column=2, value=SCORECARD_AREA_LABELS[cap_id])
            c2.font = font_regular
            c2.border = cell_border

            c3 = ws.cell(row=r_target, column=3, value=round(DEFAULT_SCORECARD_AREA_WEIGHTS[cap_id] / 100.0, 4))
            c3.font = font_regular
            c3.alignment = Alignment(horizontal="center", vertical="center")
            c3.border = cell_border
            c3.number_format = "0.0%"

            c4 = ws.cell(row=r_target, column=4, value=f"='Maturity Scorecard & Grading'!I{sc_row}")
            c4.font = font_bold
            c4.alignment = Alignment(horizontal="center", vertical="center")
            c4.border = cell_border
            c4.number_format = "0.0%"

            c5 = ws.cell(row=r_target, column=5, value=f"='Maturity Scorecard & Grading'!J{sc_row}")
            c5.font = font_bold
            c5.alignment = Alignment(horizontal="center", vertical="center")
            c5.border = cell_border
            c5.number_format = "0.0%"

            c6 = ws.cell(row=r_target, column=6, value=f"='Maturity Scorecard & Grading'!E{sc_row}")
            c6.font = font_regular
            c6.alignment = Alignment(horizontal="center", vertical="center")
            c6.border = cell_border
            c6.number_format = "0.00"

            c7 = ws.cell(row=r_target, column=7, value=f"Edit on 'Maturity Scorecard & Grading' cell I{sc_row} (or ask FinOps Consultant Agent).")
            c7.font = font_regular
            c7.border = cell_border

        sec3_end = sec3_start + len(active_cap_ids) - 1
        sec3_tot = sec3_end + 1
        ws.row_dimensions[sec3_tot].height = 24
        ws.cell(row=sec3_tot, column=1, value="TOTAL").font = font_bold
        ws.cell(row=sec3_tot, column=2, value=f"{len(active_cap_ids)} Scorecard Capability Areas").font = font_bold
        ws.cell(row=sec3_tot, column=3, value=f"=SUM(C{sec3_start}:C{sec3_end})").number_format = "0.0%"
        ws.cell(row=sec3_tot, column=4, value=f"=SUM(D{sec3_start}:D{sec3_end})").number_format = "0.0%"
        ws.cell(row=sec3_tot, column=5, value=f"=SUM(E{sec3_start}:E{sec3_end})").number_format = "0.0%"
        ws.cell(row=sec3_tot, column=6, value=f"='Maturity Scorecard & Grading'!E{sc_summary_row}").number_format = "0.00"
        ws.cell(row=sec3_tot, column=7, value="Weighted Composite Maturity Score (1.0 - 5.0 scale).")
        for c_idx in range(1, 8):
            cell = ws.cell(row=sec3_tot, column=c_idx)
            cell.font = font_bold
            cell.fill = amber_fill
            cell.border = cell_border
            if c_idx in (1, 3, 4, 5, 6):
                cell.alignment = Alignment(horizontal="center", vertical="center")


def _create_instructions_tab(wb: openpyxl.Workbook) -> None:
    """Builds the comprehensive Step-by-Step User Guide and Framework reference tab."""
    ws = wb.create_sheet(title="Instructions & Framework")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "475569"

    dark_navy_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    sec_hdr_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    blue_header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    light_slate_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="E2E8F0")
    font_sec = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    font_step_title = Font(name="Arial", size=10, bold=True, color="1E3A8A")
    font_regular = Font(name="Arial", size=9)
    font_bold = Font(name="Arial", size=9, bold=True)

    cell_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    # 1. Main Banner
    ws.merge_cells("A1:B1")
    ws["A1"] = "FINOPS FOUNDATION ASSESSMENT: STEP-BY-STEP USER & IMPLEMENTATION GUIDE"
    ws["A1"].font = font_banner
    ws["A1"].fill = dark_navy_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:B2")
    ws["A2"] = "FinOps Framework 2026 Standard | FOCUS 1.1 | Complete Step-by-Step Instructions on How to Use This Workbook"
    ws["A2"].font = font_subbanner
    ws["A2"].fill = dark_navy_fill
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 110

    guide_sections = [
        ("OVERVIEW: WORKBOOK ARCHITECTURE & 2026 STANDARD ALIGNMENT", [
            ("FinOps Framework 2026 Alignment", "This workbook adapts the 2026 FinOps Foundation Framework (4 Domains x 22 Capabilities, including 2026 updates: Usage Optimization, Architecting & Workload Placement, Licensing & SaaS, Governance, Policy & Risk, and Executive Strategy Alignment — CC BY 4.0) and FOCUS 1.0/1.1+. The 1.0–5.0 weighted composite scale, 2.3/3.8 Crawl/Walk/Run cutoffs, and configurable percentage weights are custom toolkit conventions (not an official FinOps Foundation certification or scoring standard). Legacy 2024 capability names (e.g., Workload Optimization) remain automatically accepted as aliases during import."),
            ("14-Worksheet Architecture", "This workbook combines interview-based discovery with the adapted 5-Lens capability diagnostic model (CC BY 4.0) and configurable percentage weighting: 1 Cover Page, 1 Overview tab, 6 Domain Question tabs (mapped to the 4 FinOps Domains), 1 Rubric reference tab, 1 5-Lens Assessment tab, 1 Weighted Scorecard tab, 1 Capability Weights & Config tab, this Step-by-Step Guide, and 1 Visual Analytics Charts tab (the last page)."),
            ("Attribution & Non-Endorsement (CC BY 4.0)", "Framework taxonomy, 5-Lens model, and playbook concepts are adapted from the FinOps Foundation (https://www.finops.org/) under Creative Commons Attribution 4.0 International (CC BY 4.0). This workbook is an independent open-source tool and is not affiliated with, endorsed by, or certified by the FinOps Foundation."),
            ("Configurable Capability Weighting", "Default enterprise percentage weights (Optimize 30%, Understand 25%, Business Value 25%, Practice 20%) can be tailored per client on the 'Capability Weights & Config' tab (22 capabilities) and 'Maturity Scorecard & Grading' Col I (8 scorecard areas). Weights auto-normalize to 100% across applicable assessed areas and sync back to finops_data.json on import."),
            ("Dual Assessment Tracks (Explicit Relationship)", "Track A (Interview Discovery): Detailed domain questions feed the automated Weighted Scorecard (1.0–5.0 composite: Crawl <2.3, Walk 2.3–3.79, Run >=3.8). Track B (5-Lens Diagnostic): Evaluates up to 22 capabilities across 5 orthogonal lenses (0–4 each; 0–20 total) and stakeholder cohorts as an independent diagnostic & triangulation lens (not silently mixed into Excel Scorecard averages; used in downstream reports only as a diagnostic view or fallback when explicit capability ratings are absent)."),
            ("Multi-Cloud Alignment", "Aligned with AWS, Azure, and GCP native billing, rate commitments (Savings Plans, RIs, GCP CUDs), shared cluster attribution (Kubecost, OpenCost), and the FOCUS 1.0/1.1+ EffectiveCost specification."),
        ]),
        ("STEP-BY-STEP GUIDE: HOW TO CONDUCT THE ASSESSMENT", [
            ("Step 1: Cover Page & Scoping (Tabs 1-2)", "Start on Tab 1 ('Cover Page') and enter the assessment Title, Organisation, Author, and Version. Then go to Tab 2 ('Overview & Scope') to capture Organization Name, Scope Boundaries, Stakeholders, Primary Cloud Providers (AWS/Azure/GCP), and Annual/Monthly Cloud Spend."),
            ("Step 2: Domain Discovery Interviews (Tabs 3-8)", "Conduct interviews with Engineering, Finance, CloudOps, and Product leads across the 6 domain tabs: Understand Usage & Cost (Tab 3), Quantify Business Value (Tab 4), Manage FinOps Practice (Tab 5), Optimize - Rates & Commit (Tab 6), Optimize - Workload & Waste (Tab 7), and Optimize - Network, Data, AI (Tab 8). Each of these 6 tabs carries a leading Column B ('Capability') naming which of the 22 FinOps Foundation Capabilities the row assesses, with questions grouped by Capability. Read Column E ('Question Description & Intent') for plain-English context on what each question assesses."),
            ("Step 3: Answering Questions & Verification", "In Column H ('Client Metric / Value') on the 6 domain tabs (Column G on Tab 2 'Overview & Scope'), enter your metric (e.g. '84%', '$18.5k/mo', '48 unattached disks') or select a canonical choice from the dropdown. Column I ('Normalized Value') automatically extracts clean numeric data, and Column J ('Current Maturity') autopopulates Crawl/Walk/Run maturity using benchmark formulas."),
            ("Step 4: Auditable Evidence & Confidence", "In the 'Evidence / Verification Source' column (Column K on the 6 domain tabs; Column J on Tab 2), record the verification artifact (e.g., CUR/FOCUS export, Terraform SCP audit, Azure Policy report, or GCP Billing). In the 'Data Confidence' column (Column L on the 6 domain tabs; Column K on Tab 2), select High/Medium/Low from the dropdown to distinguish empirically verified metrics from estimates."),
            ("Step 5: Review 5-Lens Rubric (Tab 9)", "Before taking the 5-Lens assessment, review Tab 9: '5-Lens Rubric & Framework'. Understand the 5 orthogonal lenses (Knowledge, Process, Metrics, Adoption, Automation - scored 0 to 4) and review the complete 22-capability taxonomy across the 4 FinOps domains."),
            ("Step 6: Execute 5-Lens Scoring (Tab 10)", "Go to Tab 10: '5-Lens Assessment'. Select your stakeholder Target Group (dropdown) and Target Capability (dropdown). Select Target Lens Ratings (Cols D-H) and Current Observed Lens Ratings (Cols I-M). Automated formulas compute Current Score (0-20), Target Score (0-20), Relative Gap, % Progress, and Current/Target Maturity."),
            ("Step 7: Review Scorecard & Weights (Tabs 11-12)", "Go to Tab 11: 'Maturity Scorecard & Grading' to review the composite 1.0 - 5.0 score per domain, overall maturity grade (Crawl, Walk, Run), qualitative status badges (GOOD, NEEDS WORK, CRITICAL GAP), and priority recommendations. Optionally customize the 22 capability weights on Tab 12: 'Capability Weights & Config'."),
            ("Step 8: Analyze Visual Charts & Dashboards (Tab 14 / Last Tab)", "Navigate to the final worksheet: 'Visual Analytics & Results'. Review both the live interactive Excel charts (Capability Current vs Target, Relative Gap Bottlenecks, 5-Lens Orthogonal Profiles, Domain Composite Scores) and the embedded Executive Dashboard Graphics matching the presentation deck (Maturity Overview gauges, 4-Domain Dashboard, Weighting Model, Spend & Savings Bridge Waterfall, 5-Lens Radar, ROI vs Effort Matrix, and Adoption Playbook — shown for all captured sections)."),
            ("Step 9: Pipeline Ingestion & Reports", "Provide the completed workbook to FinOps_Consultant_Agent or run import_finops_assessment_spreadsheet. The agent ingests cover metadata, interview responses, capability weights, and 5-Lens ratings into finops_data.json and synchronizes the executive Word report (*_FinOps_Assessment.docx) in lockstep."),
        ]),
        ("MATURITY RATING BENCHMARKS & LENS DEFINITIONS", [
            ("Crawl Maturity (0 - 9 pts / Score < 2.3)", "Basic cost visibility; manual static spreadsheets; ad-hoc waste cleanup; low commitment coverage (<40%); siloed engineering awareness."),
            ("Walk Maturity (10 - 15 pts / Score 2.3 - 3.79)", "Standardized multi-cloud tagging (60%-89%); rolling forecasts; commitment coverage 40%-74%; scheduled non-prod shutdowns; unit economics baselined."),
            ("Run Maturity (16 - 20 pts / Score >= 3.8)", "Automated policy-based tag enforcement; continuous FOCUS normalization; commitment coverage >=75% with renewal governance; automated rightsizing and autoscaling; GenAI token attribution; ESG carbon tracking."),
            ("5 Lenses Scored (0 - 4 Continuum)", "Knowledge (0: None -> 4: Leader) | Process (0: None -> 4: Mature Agile) | Metrics (0: None -> 4: Global SMART KPIs) | Adoption (0: None -> 4: Full BAU) | Automation (0: None -> 4: Fully Automated)."),
        ]),
    ]

    r_idx = 4
    for section_title, items in guide_sections:
        ws.row_dimensions[r_idx].height = 24
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=2)
        c_sec = ws.cell(row=r_idx, column=1, value=section_title)
        c_sec.font = font_sec
        c_sec.fill = sec_hdr_fill
        c_sec.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        r_idx += 1

        for step_title, step_desc in items:
            est_h = max(24, min(92, int(len(step_desc) / 95.0) * 14 + 16))
            ws.row_dimensions[r_idx].height = est_h
            c_title = ws.cell(row=r_idx, column=1, value=step_title)
            c_title.font = font_step_title
            c_title.alignment = Alignment(vertical="top", wrap_text=True)
            c_title.border = cell_border

            c_desc = ws.cell(row=r_idx, column=2, value=step_desc)
            c_desc.font = font_regular
            c_desc.alignment = Alignment(vertical="top", wrap_text=True)
            c_desc.border = cell_border
            r_idx += 1

        r_idx += 1  # Empty row spacer between sections


def _resolve_slide_deck_dashboard_graphics(data: Optional[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """Renders (or fetches from cache) the same executive dashboard PNGs used in
    the FinOps PowerPoint slide deck, strictly filtered to visuals backed by
    captured data. Returns list of ``(title, png_path)`` pairs."""
    if not isinstance(data, dict) or not data:
        return []
    try:
        from ..docgen.finops_charts import generate_finops_chart_bundle

        bundle = generate_finops_chart_bundle(data)
    except Exception:
        logger.exception("Failed to generate FinOps dashboard chart bundle for Excel workbook.")
        return []

    specs = [
        ("executive_overview", "Executive Maturity Overview vs. Illustrative Benchmark"),
        ("full_dashboard", "FinOps Foundation 4-Domain Maturity Dashboard"),
        ("weighting_model", "Scoring Methodology & Capability Weighting Model"),
        ("savings_waterfall", "Savings Opportunity: Quantified vs. Not Yet Scoped"),
        ("lens_radar", "FinOps Foundation 5-Lens Orthogonal Radar Dashboard"),
        ("roi_matrix", "Prioritized Recommendations ROI vs. Effort Matrix"),
        ("adoption_playbook", "FinOps Adoption & OCM Playbook Dashboard"),
    ]
    graphics: List[Tuple[str, str]] = []
    for key, title in specs:
        path = bundle.get(key)
        if path and os.path.isfile(path):
            graphics.append((title, path))
    return graphics


def _create_visual_analytics_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]] = None,
    *,
    blank_template: bool = False,
    lens_meta: Optional[Dict[str, int]] = None,
    scorecard_meta: Optional[Dict[str, Any]] = None,
) -> None:
    """Builds the Visual Analytics & Results tab featuring interactive charts,
    live formula KPI cards, and (for populated assessments) the executive
    dashboard graphics matching the FinOps slide deck.

    Only creates sections, charts, and dashboard graphics backed by captured data.
    """
    dashboard_graphics: List[Tuple[str, str]] = (
        [] if blank_template else _resolve_slide_deck_dashboard_graphics(data)
    )
    if not blank_template and lens_meta is None and scorecard_meta is None and not dashboard_graphics:
        return

    ws = wb.create_sheet(title="Visual Analytics & Results")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "2563EB"

    dark_navy_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    blue_header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    dark_slate_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    light_slate_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="CBD5E1")
    font_sec_title = Font(name="Arial", size=11, bold=True, color="0F172A")
    font_table_hdr = Font(name="Arial", size=9, bold=True, color="FFFFFF")
    font_kpi_label = Font(name="Arial", size=8, bold=True, color="475569")
    font_kpi_value = Font(name="Arial", size=13, bold=True, color="1E3A8A")
    font_regular = Font(name="Arial", size=9)
    font_bold = Font(name="Arial", size=9, bold=True)

    thin_border_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)

    # 1. Main Banner
    ws.merge_cells("A1:U1")
    ws["A1"] = "FINOPS FOUNDATION ASSESSMENT RESULTS & VISUAL ANALYTICS"
    ws["A1"].font = font_banner
    ws["A1"].fill = dark_navy_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:U2")
    ws["A2"] = "Capability Maturity Scores, 5-Lens Breakdown, Relative Gaps, and Domain Progress | FinOps Framework 2026"
    ws["A2"].font = font_subbanner
    ws["A2"].fill = dark_navy_fill
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # 2. Executive KPI Summary Cards (100% live Excel formulas — no hardcoded sample figures)
    kpis: List[Tuple[str, str, str, str, str, str]] = []
    if lens_meta is not None and scorecard_meta is not None:
        ls = lens_meta["summary_row"]
        lstart = lens_meta["start_row"]
        lend = lens_meta["end_row"]
        ss = scorecard_meta["summary_row"]
        kpis = [
            ("A4", "C4", "A5", "C5", "AVERAGE 5-LENS SCORE", f'=IF(\'5-Lens Assessment\'!N{ls}="", "Not Assessed", TEXT(\'5-Lens Assessment\'!N{ls}, "0.0") & " / 20 (" & \'5-Lens Assessment\'!R{ls} & ")")'),
            ("D4", "F4", "D5", "F5", "OVERALL MATURITY RATING", f'=IF(\'Maturity Scorecard & Grading\'!D{ss}="", "Not Assessed", \'Maturity Scorecard & Grading\'!D{ss} & " (" & TEXT(\'Maturity Scorecard & Grading\'!E{ss}, "0.00") & "/5.0)")'),
            ("G4", "I4", "G5", "I5", "EVALUATED CAPABILITIES", f'=COUNT(\'5-Lens Assessment\'!N{lstart}:N{lend}) & " Evaluated"'),
            ("J4", "K4", "J5", "K5", "5-LENS TARGET PROGRESS", f'=IF(\'5-Lens Assessment\'!Q{ls}="", "Not Assessed", TEXT(\'5-Lens Assessment\'!Q{ls}, "0.0%") & " of Target")'),
        ]
    elif lens_meta is not None:
        ls = lens_meta["summary_row"]
        lstart = lens_meta["start_row"]
        lend = lens_meta["end_row"]
        kpis = [
            ("A4", "C4", "A5", "C5", "AVERAGE 5-LENS SCORE", f'=IF(\'5-Lens Assessment\'!N{ls}="", "Not Assessed", TEXT(\'5-Lens Assessment\'!N{ls}, "0.0") & " / 20")'),
            ("D4", "F4", "D5", "F5", "OVERALL 5-LENS MATURITY", f'=IF(\'5-Lens Assessment\'!R{ls}="", "Not Assessed", \'5-Lens Assessment\'!R{ls})'),
            ("G4", "I4", "G5", "I5", "EVALUATED CAPABILITIES", f'=COUNT(\'5-Lens Assessment\'!N{lstart}:N{lend}) & " Evaluated"'),
            ("J4", "K4", "J5", "K5", "5-LENS TARGET PROGRESS", f'=IF(\'5-Lens Assessment\'!Q{ls}="", "Not Assessed", TEXT(\'5-Lens Assessment\'!Q{ls}, "0.0%") & " of Target")'),
        ]
    elif scorecard_meta is not None:
        ss = scorecard_meta["summary_row"]
        sstart = scorecard_meta["start_row"]
        send = scorecard_meta["end_row"]
        scount = scorecard_meta["count"]
        kpis = [
            ("A4", "C4", "A5", "C5", "OVERALL MATURITY RATING", f'=IF(\'Maturity Scorecard & Grading\'!D{ss}="", "Not Assessed", \'Maturity Scorecard & Grading\'!D{ss})'),
            ("D4", "F4", "D5", "F5", "WEIGHTED COMPOSITE SCORE", f'=IF(ISNUMBER(\'Maturity Scorecard & Grading\'!E{ss}), TEXT(\'Maturity Scorecard & Grading\'!E{ss}, "0.00") & " / 5.0", "Not Assessed")'),
            ("G4", "I4", "G5", "I5", "ASSESSED SCORECARD AREAS", f'=COUNT(\'Maturity Scorecard & Grading\'!E{sstart}:E{send}) & " / {scount} Areas"'),
            ("J4", "K4", "J5", "K5", "CONFIGURED WEIGHT TOTAL", f'=TEXT(\'Maturity Scorecard & Grading\'!I{ss}, "0.0%")'),
        ]

    for top_l, top_r, bot_l, bot_r, label, val in kpis:
        ws.merge_cells(f"{top_l}:{top_r}")
        ws[top_l] = label
        ws[top_l].font = font_kpi_label
        ws[top_l].fill = light_slate_fill
        ws[top_l].alignment = Alignment(horizontal="center", vertical="center")

        ws.merge_cells(f"{bot_l}:{bot_r}")
        ws[bot_l] = val
        ws[bot_l].font = font_kpi_value
        ws[bot_l].fill = light_slate_fill
        ws[bot_l].alignment = Alignment(horizontal="center", vertical="center")

    if kpis:
        for r in range(4, 6):
            ws.row_dimensions[r].height = 20
            for c in range(1, 12):
                ws.cell(row=r, column=c).border = cell_border

    sec2_start_row = 7

    # 3. Section 1: Capability Maturity & 5-Lens Breakdown Table (only when 5-Lens tab exists)
    if lens_meta is not None:
        ws.cell(row=7, column=1, value="1. CAPABILITY MATURITY & 5-LENS BREAKDOWN").font = font_sec_title
        headers1 = [
            ("Capability & Cohort", 30),
            ("Cohort", 18),
            ("Current Score", 14),
            ("Target Score", 14),
            ("Relative Gap", 14),
            ("Knowledge", 12),
            ("Process", 12),
            ("Metrics", 12),
            ("Adoption", 12),
            ("Automation", 12),
        ]
        ws.row_dimensions[8].height = 24
        for c_idx, (h_name, width) in enumerate(headers1, 1):
            cell = ws.cell(row=8, column=c_idx, value=h_name)
            cell.font = font_table_hdr
            cell.fill = blue_header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = cell_border
            col_let = get_column_letter(c_idx)
            ws.column_dimensions[col_let].width = width

        if blank_template:
            lens_row_count = max(lens_meta.get("captured_count", 0), 6)
        else:
            lens_row_count = max(lens_meta.get("captured_count", 0), 1)

        for idx in range(lens_row_count):
            r_target = 9 + idx
            src_row = lens_meta["start_row"] + idx
            ws.row_dimensions[r_target].height = 20

            c1 = ws.cell(
                row=r_target,
                column=1,
                value=f'=IF(\'5-Lens Assessment\'!C{src_row}="", "", \'5-Lens Assessment\'!C{src_row} & IF(\'5-Lens Assessment\'!B{src_row}="", "", " (" & \'5-Lens Assessment\'!B{src_row} & ")"))',
            )
            c1.font = font_bold
            c1.alignment = Alignment(horizontal="left", vertical="center")
            c1.border = cell_border

            c2 = ws.cell(row=r_target, column=2, value=f"='5-Lens Assessment'!B{src_row}")
            c2.font = font_regular
            c2.alignment = Alignment(horizontal="center", vertical="center")
            c2.border = cell_border

            c3 = ws.cell(row=r_target, column=3, value=f"='5-Lens Assessment'!N{src_row}")
            c3.font = font_bold
            c3.alignment = Alignment(horizontal="center", vertical="center")
            c3.border = cell_border

            c4 = ws.cell(row=r_target, column=4, value=f"='5-Lens Assessment'!O{src_row}")
            c4.font = font_regular
            c4.alignment = Alignment(horizontal="center", vertical="center")
            c4.border = cell_border

            c5 = ws.cell(row=r_target, column=5, value=f"='5-Lens Assessment'!P{src_row}")
            c5.font = font_bold
            c5.alignment = Alignment(horizontal="center", vertical="center")
            c5.border = cell_border

            lens_cols = [("I", 6), ("J", 7), ("K", 8), ("L", 9), ("M", 10)]
            for src_col, tgt_col in lens_cols:
                c = ws.cell(
                    row=r_target,
                    column=tgt_col,
                    value=f"=IF('5-Lens Assessment'!{src_col}{src_row}=\"\", \"\", VALUE(LEFT('5-Lens Assessment'!{src_col}{src_row}, 1)))",
                )
                c.font = font_regular
                c.alignment = Alignment(horizontal="center", vertical="center")
                c.border = cell_border

        # Chart 1: Capability Scores: Current vs Target
        ch1 = BarChart()
        ch1.type = "col"
        ch1.title = "Capability Scores: Current vs. Target (0-20 pts)"
        ch1.style = 10
        ch1.y_axis.title = "Score (0-20)"
        ch1.x_axis.title = "Capability (Cohort)"
        ch1.width = 16
        ch1.height = 10
        d1 = Reference(ws, min_col=3, min_row=8, max_col=4, max_row=8 + lens_row_count)
        cat1 = Reference(ws, min_col=1, min_row=9, max_row=8 + lens_row_count)
        ch1.add_data(d1, titles_from_data=True)
        ch1.set_categories(cat1)
        ws.add_chart(ch1, "L7")

        # Chart 2: Capability Relative Gap Analysis
        ch2 = BarChart()
        ch2.type = "col"
        ch2.title = "Capability Relative Gap Analysis (Bottlenecks)"
        ch2.style = 11
        ch2.y_axis.title = "Relative Gap (Current - Target)"
        ch2.width = 16
        ch2.height = 10
        d2 = Reference(ws, min_col=5, min_row=8, max_col=5, max_row=8 + lens_row_count)
        ch2.add_data(d2, titles_from_data=True)
        ch2.set_categories(cat1)
        ch2.legend = None
        ws.add_chart(ch2, "L28")

        # Chart 3: 5-Lens Orthogonal Profile Across Capabilities
        ch3 = BarChart()
        ch3.type = "col"
        ch3.title = "5-Lens Orthogonal Profile Across Capabilities (0-4 pts)"
        ch3.style = 12
        ch3.y_axis.title = "Lens Rating (0-4)"
        ch3.width = 18
        ch3.height = 10
        d3 = Reference(ws, min_col=6, min_row=8, max_col=10, max_row=8 + lens_row_count)
        ch3.add_data(d3, titles_from_data=True)
        ch3.set_categories(cat1)
        ws.add_chart(ch3, "A28")

        sec2_start_row = max(50, 9 + lens_row_count + 24)

    # 4. Section 2: Domain Composite Scores Summary Table (only when Scorecard tab exists)
    if scorecard_meta is not None and scorecard_meta.get("count", 0) > 0:
        sec_num = "2" if lens_meta is not None else "1"
        ws.cell(row=sec2_start_row, column=1, value=f"{sec_num}. DOMAIN COMPOSITE MATURITY SCORES (FROM SCORECARD)").font = font_sec_title
        headers2 = [
            ("FinOps Capability Domain", 42),
            ("Composite Score (1.0 - 5.0)", 26),
            ("Maturity Level", 18),
        ]
        hdr2_row = sec2_start_row + 1
        ws.row_dimensions[hdr2_row].height = 24
        for c_idx, (h_name, width) in enumerate(headers2, 1):
            cell = ws.cell(row=hdr2_row, column=c_idx, value=h_name)
            cell.font = font_table_hdr
            cell.fill = dark_slate_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = cell_border
            col_let = get_column_letter(c_idx)
            if width > (ws.column_dimensions[col_let].width or 0):
                ws.column_dimensions[col_let].width = width

        domain_count = scorecard_meta["count"]
        sc_start = scorecard_meta["start_row"]
        for idx in range(domain_count):
            r_target = hdr2_row + 1 + idx
            src_row = sc_start + idx
            ws.row_dimensions[r_target].height = 20

            c_d = ws.cell(row=r_target, column=1, value=f"='Maturity Scorecard & Grading'!B{src_row}")
            c_d.font = font_regular
            c_d.alignment = Alignment(horizontal="left", vertical="center")
            c_d.border = cell_border

            c_s = ws.cell(row=r_target, column=2, value=f"='Maturity Scorecard & Grading'!E{src_row}")
            c_s.font = font_bold
            c_s.alignment = Alignment(horizontal="center", vertical="center")
            c_s.border = cell_border

            c_m = ws.cell(row=r_target, column=3, value=f"='Maturity Scorecard & Grading'!D{src_row}")
            c_m.font = font_bold
            c_m.alignment = Alignment(horizontal="center", vertical="center")
            c_m.border = cell_border

        # Chart 4: Domain Composite Maturity Scores (Horizontal Bar Chart)
        ch4 = BarChart()
        ch4.type = "bar"
        ch4.title = "Domain Composite Maturity Scores (1.0 - 5.0 Scale)"
        ch4.style = 13
        ch4.x_axis.title = "Score (1.0 - 5.0)"
        ch4.y_axis.title = "FinOps Domain"
        ch4.width = 16
        ch4.height = 10
        d4 = Reference(ws, min_col=2, min_row=hdr2_row, max_col=2, max_row=hdr2_row + domain_count)
        cat4 = Reference(ws, min_col=1, min_row=hdr2_row + 1, max_row=hdr2_row + domain_count)
        ch4.add_data(d4, titles_from_data=True)
        ch4.set_categories(cat4)
        ch4.legend = None
        ws.add_chart(ch4, f"L{sec2_start_row}")

        dashboard_start_row = sec2_start_row + max(domain_count + 4, 22)
    else:
        dashboard_start_row = sec2_start_row

    # 5. Executive Dashboard Graphics (same high-DPI visuals used in the FinOps slide deck)
    if dashboard_graphics:
        import io
        import math
        from openpyxl.drawing.image import Image as XLImage
        from PIL import Image as PILImage

        # Ensure left (A..J) and right (L..U) gallery columns have generous widths
        for c_idx in range(1, 11):
            col_let = get_column_letter(c_idx)
            if (ws.column_dimensions[col_let].width or 0) < 12:
                ws.column_dimensions[col_let].width = 12
        ws.column_dimensions["K"].width = 4
        for c_idx in range(12, 22):
            col_let = get_column_letter(c_idx)
            if (ws.column_dimensions[col_let].width or 0) < 12:
                ws.column_dimensions[col_let].width = 12

        sec_idx = (1 if lens_meta is not None else 0) + (1 if (scorecard_meta is not None and scorecard_meta.get("count", 0) > 0) else 0) + 1
        ws.merge_cells(f"A{dashboard_start_row}:U{dashboard_start_row}")
        hdr_cell = ws.cell(
            row=dashboard_start_row,
            column=1,
            value=f"{sec_idx}. EXECUTIVE DASHBOARD GRAPHICS (SLIDE-DECK VISUAL ANALYTICS)",
        )
        hdr_cell.font = font_sec_title
        hdr_cell.fill = light_slate_fill
        hdr_cell.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[dashboard_start_row].height = 24

        cur_row = dashboard_start_row + 2
        target_width_px = 680

        for pair_idx in range(0, len(dashboard_graphics), 2):
            pair = dashboard_graphics[pair_idx : pair_idx + 2]
            ws.row_dimensions[cur_row].height = 22
            max_scaled_h_px = 0

            for slot_idx, (g_title, png_path) in enumerate(pair):
                if slot_idx == 0:
                    start_col, end_col, anchor_col = "A", "J", "A"
                else:
                    start_col, end_col, anchor_col = "L", "U", "L"

                ws.merge_cells(f"{start_col}{cur_row}:{end_col}{cur_row}")
                cap_cell = ws[f"{start_col}{cur_row}"]
                cap_cell.value = g_title
                cap_cell.font = font_table_hdr
                cap_cell.fill = blue_header_fill if slot_idx == 0 else dark_slate_fill
                cap_cell.alignment = Alignment(horizontal="left", vertical="center")

                try:
                    with open(png_path, "rb") as img_f:
                        raw_png = img_f.read()
                    with PILImage.open(io.BytesIO(raw_png)) as pil_img:
                        orig_w, orig_h = pil_img.size
                    scaled_w = target_width_px
                    scaled_h = max(180, int(round(orig_h * (scaled_w / max(orig_w, 1)))))
                    max_scaled_h_px = max(max_scaled_h_px, scaled_h)

                    xl_img = XLImage(io.BytesIO(raw_png))
                    xl_img.width = scaled_w
                    xl_img.height = scaled_h
                    ws.add_image(xl_img, f"{anchor_col}{cur_row + 1}")
                except Exception:
                    logger.exception("Failed to embed dashboard graphic '%s' into Excel.", g_title)

            rows_for_img = math.ceil(max_scaled_h_px / 26.0) + 2 if max_scaled_h_px else 16
            for r_fill in range(cur_row + 1, cur_row + 1 + rows_for_img):
                ws.row_dimensions[r_fill].height = 20
            cur_row += 1 + rows_for_img

        # CC BY 4.0 attribution footer beneath executive dashboard gallery
        ws.merge_cells(f"A{cur_row}:U{cur_row}")
        attr_cell = ws[f"A{cur_row}"]
        attr_cell.value = (
            "Attribution (CC BY 4.0): FinOps Framework taxonomy, 5-Lens maturity model, and playbook visuals are adapted "
            "from the FinOps Foundation (https://www.finops.org/) under CC BY 4.0. Independent tool — not endorsed by the FinOps Foundation."
        )
        attr_cell.font = Font(name="Arial", size=8, italic=True, color="475569")
        attr_cell.fill = light_slate_fill
        attr_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.row_dimensions[cur_row].height = 24


def _get_nested_val(data: Dict[str, Any], path: Optional[str]) -> str:
    """Helper to safely retrieve a nested dict string value by dot-notation path.

    Also handles `domains` stored as a list of domain objects via `normalize_captured_domains`.
    """
    if not path or not isinstance(data, dict):
        return ""
    parts = path.split(".")
    curr: Any = data
    for i, part in enumerate(parts):
        if i == 0 and part == "domains" and isinstance(curr.get("domains"), list):
            curr = normalize_captured_domains(curr)
        elif isinstance(curr, dict) and part in curr:
            curr = curr[part]
        else:
            return ""
    if isinstance(curr, (str, int, float, bool)):
        return str(curr)
    return ""


def _set_nested_val(data: Dict[str, Any], path: Optional[str], val: Any) -> None:
    """Helper to safely set a nested dict value by dot-notation path."""
    if not path or val is None:
        return
    parts = path.split(".")
    curr = data
    for part in parts[:-1]:
        if part not in curr or not isinstance(curr[part], dict):
            curr[part] = {}
        curr = curr[part]
    curr[parts[-1]] = merged_value(curr.get(parts[-1]), val)


_COVER_PAGE_FIELDS: List[Tuple[str, str]] = [
    ("Title", "document_metadata.title"),
    ("Organisation", "document_metadata.organization_name"),
    ("Author", "document_metadata.assessor"),
    ("Version", "document_metadata.version"),
]


def _create_cover_page_tab(
    wb: openpyxl.Workbook,
    data: Optional[Dict[str, Any]] = None,
    *,
    blank_template: bool = False,
) -> None:
    """Builds a clean executive Cover Page worksheet (Tab 1) containing only
    Title, Organisation, Author, and Version — not a questionnaire table."""
    ws = wb.create_sheet(title="Cover Page")
    ws.views.sheetView[0].showGridLines = False
    ws.sheet_properties.tabColor = "0F172A"

    navy_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    slate_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    label_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")
    footer_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    thin_side = Side(style="thin", color="CBD5E1")
    accent_side = Side(style="medium", color="3B82F6")
    label_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    value_border = Border(left=accent_side, right=accent_side, top=thin_side, bottom=thin_side)

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 68
    ws.column_dimensions["D"].width = 6

    ws.row_dimensions[1].height = 18

    ws.merge_cells("B2:C2")
    ws["B2"] = "FINOPS FOUNDATION MATURITY ASSESSMENT"
    ws["B2"].font = Font(name="Arial", size=16, bold=True, color="FFFFFF")
    ws["B2"].fill = navy_fill
    ws["B2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 38

    ws.merge_cells("B3:C3")
    ws["B3"] = "FinOps Framework (2025/2026)  |  FOCUS 1.1 Standard"
    ws["B3"].font = Font(name="Arial", size=10, italic=True, color="CBD5E1")
    ws["B3"].fill = slate_fill
    ws["B3"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[3].height = 24

    ws.row_dimensions[4].height = 16

    payload = data or {}
    for row_idx, (label, field_path) in enumerate(_COVER_PAGE_FIELDS, start=5):
        ws.row_dimensions[row_idx].height = 30
        c_lbl = ws.cell(row=row_idx, column=2, value=label)
        c_lbl.font = Font(name="Arial", size=11, bold=True, color="0F172A")
        c_lbl.fill = label_fill
        c_lbl.alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)
        c_lbl.border = label_border

        raw_val = "" if blank_template else _get_nested_val(payload, field_path)
        c_val = ws.cell(row=row_idx, column=3, value=raw_val if raw_val else None)
        c_val.font = Font(name="Arial", size=11, bold=True, color="1E3A8A")
        c_val.fill = input_fill
        c_val.alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)
        c_val.border = value_border

    ws.row_dimensions[9].height = 16
    ws.merge_cells("B10:C10")
    ws["B10"] = (
        "Attribution (CC BY 4.0): Framework taxonomy, 5-Lens maturity model, and playbook concepts are adapted from "
        "the FinOps Foundation (https://www.finops.org/) under Creative Commons Attribution 4.0 International "
        "(CC BY 4.0). Independent open-source tool — not affiliated with, endorsed by, or certified by the FinOps Foundation."
    )
    ws["B10"].font = Font(name="Arial", size=8, italic=True, color="475569")
    ws["B10"].fill = footer_fill
    ws["B10"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[10].height = 28


def export_finops_assessment_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
    blank_template: bool = False,
) -> str:
    """Exports a multi-tab structured question/answer spreadsheet (.xlsx) for the FinOps assessment.

    Two operating modes:
      - Blank questionnaire template (`blank_template=True`, or `data=None` when no
        persisted `finops_data.json` exists): emits all 13 worksheets ready for a client
        to complete and re-import, with no fabricated default scores or sample figures.
      - Captured-data export (`blank_template=False` with `data` supplied or loaded from
        disk): validates critical FinOps information (raising `FinOpsMissingCriticalDataError`
        if critical fields are missing) and generates ONLY tabs, rows, scorecard areas,
        and charts for information actually captured in `data`.

    Returns the absolute path to the generated .xlsx file.
    """
    if blank_template:
        data = {}
    elif data is None:
        finops_json_path = paths.output_path("finops_data.json")
        if os.path.isfile(finops_json_path):
            data = load_master_finops_json()
        else:
            blank_template = True
            data = {}

    if not blank_template:
        validate_finops_critical_data(data, artifact_label="FinOps spreadsheet")

    if not output_path:
        output_path = paths.output_path("finops_assessment_questionnaire.xlsx")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    wb = openpyxl.Workbook()
    default_sheet = wb.active

    dark_slate_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="E0E6ED")
    font_header = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Arial", size=9, bold=True)
    font_data = Font(name="Arial", size=9)
    font_guidance = Font(name="Arial", size=8, italic=True, color="4B5563")
    font_input = Font(name="Arial", size=9, bold=True, color="1E3A8A")

    thin_border_side = Side(style="thin", color="D1D5DB")
    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    thick_input_side = Side(style="medium", color="3B82F6")
    input_border = Border(left=thick_input_side, right=thick_input_side, top=thin_border_side, bottom=thin_border_side)

    headers = [
        ("ID", 11),
        ("Capability Topic", 30),
        ("Granular Measurable Question", 48),
        ("Question Description & Intent", 50),
        ("Unit / Measurement Type", 28),
        ("Benchmark Guidance (AWS / Azure / GCP)", 42),
        ("Client Metric / Value (Fill In)", 44),
        ("Normalized Value", 18),
        ("Current Maturity", 18),
        ("Evidence / Verification Source", 36),
        ("Data Confidence", 16),
        ("FinOps Scope / Tech Category", 24),
    ]
    # Same 12 columns, with "Capability" inserted before "Capability Topic" --
    # used by tabs flagged "has_capability_column": True.
    headers_with_capability = [headers[0], ("Capability", 26)] + headers[1:]

    # Index any captured capability metadata (evidence / confidence) by id and target_field
    cap_meta_by_id: Dict[str, Dict[str, Any]] = {}
    cap_meta_by_path: Dict[str, Dict[str, Any]] = {}
    for cap_entry in (data.get("capabilities") or []):
        if isinstance(cap_entry, dict):
            cid = str(cap_entry.get("id") or "").strip()
            tpath = str(cap_entry.get("target_field") or "").strip()
            if cid:
                cap_meta_by_id[cid] = cap_entry
            if tpath:
                cap_meta_by_path[tpath] = cap_entry

    captured_cell_map: Dict[Tuple[str, str], str] = {}
    tab_first_scored_cell: Dict[str, str] = {}

    # Tab 1: Executive Cover Page (Title, Organisation, Author, Version — no questions)
    if blank_template or any(has_captured_value(_get_nested_val(data, fp)) for _, fp in _COVER_PAGE_FIELDS):
        _create_cover_page_tab(wb, data, blank_template=blank_template)

    for tab_def in QUESTIONNAIRE_TABS:
        if blank_template:
            items_to_render = list(tab_def["items"])
        else:
            items_to_render = [
                item
                for item in tab_def["items"]
                if has_captured_value(_get_nested_val(data, item["target_field"]))
            ]
            if not items_to_render:
                continue

        has_cap_col = bool(tab_def.get("has_capability_column"))
        if has_cap_col:
            # Stable sort: items sharing a capability keep their original
            # relative order, grouping each capability's questions together.
            items_to_render = sorted(items_to_render, key=lambda it: it.get("capability", ""))

        # Column layout: with a leading Capability column inserted, every
        # column from "Capability Topic" onward shifts right by one.
        offset = 1 if has_cap_col else 0
        col_capability = 2 if has_cap_col else None
        col_topic = 2 + offset
        col_question = 3 + offset
        col_description = 4 + offset
        col_metric = 5 + offset
        col_guidance = 6 + offset
        col_value = 7 + offset
        col_normalized = 8 + offset
        col_maturity = 9 + offset
        col_evidence = 10 + offset
        col_confidence = 11 + offset
        col_scope = 12 + offset
        last_col_letter = get_column_letter(col_scope)
        desc_col_letter = get_column_letter(col_description)
        value_col_letter = get_column_letter(col_value)
        maturity_col_letter = get_column_letter(col_maturity)
        confidence_col_letter = get_column_letter(col_confidence)
        tab_headers = headers_with_capability if has_cap_col else headers

        ws = wb.create_sheet(title=tab_def["title"])
        ws.views.sheetView[0].showGridLines = True
        ws.sheet_properties.tabColor = tab_def["tab_color"]

        banner_fill = PatternFill(start_color=tab_def["tab_color"], end_color=tab_def["tab_color"], fill_type="solid")

        # Banner Rows
        ws.merge_cells(f"A1:{last_col_letter}1")
        ws["A1"] = tab_def["banner"]
        ws["A1"].font = font_banner
        ws["A1"].fill = banner_fill
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 26

        ws.merge_cells(f"A2:{last_col_letter}2")
        ws["A2"] = (
            f"FinOps Foundation Domain: {tab_def.get('domain', tab_def['title'])} | Phase: {tab_def['phase']} | "
            f"Read Column {desc_col_letter} ('Question Description & Intent'), fill Column {value_col_letter} ('Client Metric / Value'), "
            f"and review Column {maturity_col_letter} ('Current Maturity')."
        )
        ws["A2"].font = font_subbanner
        ws["A2"].fill = banner_fill
        ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[2].height = 20

        # Column Headers
        header_row = 4
        ws.row_dimensions[header_row].height = 26
        for col_idx, (header_text, width) in enumerate(tab_headers, start=1):
            cell = ws.cell(row=header_row, column=col_idx, value=header_text)
            cell.font = font_header
            cell.fill = dark_slate_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = cell_border
            col_letter = get_column_letter(col_idx)
            ws.column_dimensions[col_letter].width = width

        start_row = 5
        end_row = len(items_to_render) + start_row - 1

        # Dropdown validation for the Maturity column (Crawl, Walk, Run, N/A)
        dv_mat = DataValidation(
            type="list",
            formula1='"Crawl,Walk,Run,N/A"',
            allow_blank=True,
        )
        ws.add_data_validation(dv_mat)
        dv_mat.add(f"{maturity_col_letter}{start_row}:{maturity_col_letter}{end_row}")

        # Dropdown validation for the Data Confidence column (High, Medium, Low, N/A)
        dv_conf = DataValidation(
            type="list",
            formula1='"High,Medium,Low,N/A"',
            allow_blank=True,
        )
        ws.add_data_validation(dv_conf)
        dv_conf.add(f"{confidence_col_letter}{start_row}:{confidence_col_letter}{end_row}")

        # Add Red / Amber / Green / Gray conditional formatting to the Maturity column
        _apply_maturity_conditional_formatting(ws, f"{maturity_col_letter}{start_row}:{maturity_col_letter}{end_row}")

        for idx, item in enumerate(items_to_render, start=start_row):
            target_path = item["target_field"]
            existing_val = "" if blank_template else _get_nested_val(data, target_path)
            desc_text = item.get("description", "")

            # Size row height cleanly to fit wrapped Question, Description, and Benchmark Guidance
            est_lines = max(
                len(str(item.get("question", ""))) / 42.0,
                len(str(desc_text)) / 46.0,
                len(str(item.get("guidance", ""))) / 38.0,
            )
            ws.row_dimensions[idx].height = max(42, min(96, int(est_lines * 14) + 12))

            # Col A (1): ID -- plain bold text (not font_header's white, which has no
            # dark fill on a data row and would render invisible; matches the Scorecard
            # tab's own CAP-00X id-cell convention below).
            c_a = ws.cell(row=idx, column=1, value=item["id"])
            c_a.font = font_bold
            c_a.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_a.border = cell_border

            # Capability (new leading column, only on flagged tabs): which of
            # the FinOps Foundation's 22 named Capabilities this question
            # assesses.
            if has_cap_col:
                c_cap = ws.cell(row=idx, column=col_capability, value=item.get("capability", ""))
                c_cap.font = Font(name="Arial", size=9, bold=True, color="1E3A8A")
                c_cap.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                c_cap.border = cell_border

            # Capability Topic
            c_b = ws.cell(row=idx, column=col_topic, value=item["topic"])
            c_b.font = Font(name="Arial", size=9, bold=True)
            c_b.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_b.border = cell_border

            # Granular Measurable Question
            c_c = ws.cell(row=idx, column=col_question, value=item["question"])
            c_c.font = font_data
            c_c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_c.border = cell_border

            # Question Description & Intent (plain-English explanation)
            c_d = ws.cell(row=idx, column=col_description, value=desc_text)
            c_d.font = font_guidance
            c_d.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_d.border = cell_border

            # Unit / Measurement Type
            c_e = ws.cell(row=idx, column=col_metric, value=item["metric_type"])
            c_e.font = font_guidance
            c_e.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_e.border = cell_border

            # Benchmark Guidance
            c_f = ws.cell(row=idx, column=col_guidance, value=item["guidance"])
            c_f.font = font_guidance
            c_f.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_f.border = cell_border

            # Client Metric / Value (Fill In)
            c_g = ws.cell(row=idx, column=col_value)
            c_g.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_g.border = input_border
            c_g.fill = input_fill
            c_g.value = existing_val if existing_val else None
            c_g.font = font_input

            # Data validation dropdown on the Value column if choices exist
            choices = item.get("choices")
            if choices and len(choices) > 0:
                clean_choices = [c.replace('"', "").replace("'", "") for c in choices]
                dv_choice = DataValidation(
                    type="list",
                    formula1=f'"{",".join(clean_choices)}"',
                    allow_blank=True,
                )
                ws.add_data_validation(dv_choice)
                dv_choice.add(f"{value_col_letter}{idx}")

            # Normalized Value: for choice-based questions preserve the exact trimmed text
            # (avoiding numeric-token stripping on choices like "12 Months Rolling" or "2-3 Days (48-72h)");
            # for numeric/free-text questions extract the clean numeric value.
            if choices and len(choices) > 0:
                norm_formula = f'=IF(TRIM({value_col_letter}{idx})="","",TRIM({value_col_letter}{idx}))'
            else:
                is_pct_item = "%" in str(item.get("metric_type") or "")
                norm_formula = _normalized_formula(idx, value_col=value_col_letter, is_percentage=is_pct_item)
            c_h = ws.cell(row=idx, column=col_normalized, value=norm_formula)
            c_h.font = font_data
            c_h.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_h.border = cell_border

            # Current Maturity (Formula or N/A)
            maturity_formula_tmpl = item.get("maturity_formula", '="N/A"')
            if "{row}" in maturity_formula_tmpl:
                guarded_tmpl = _guard_choice_formula_for_excel(item, maturity_formula_tmpl)
                mat_val = guarded_tmpl.format(row=idx)
                captured_cell_map[(tab_def["title"], item["id"])] = f"{maturity_col_letter}{idx}"
                if tab_def["title"] not in tab_first_scored_cell:
                    tab_first_scored_cell[tab_def["title"]] = f"{maturity_col_letter}{idx}"
            else:
                mat_val = maturity_formula_tmpl

            c_i = ws.cell(row=idx, column=col_maturity, value=mat_val)
            c_i.font = font_input
            c_i.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_i.border = cell_border

            # Evidence / Verification Source & Data Confidence:
            # NEVER pre-populate "High" confidence or example verification artifacts into
            # unanswered cells on a blank template -- leave blank until verified evidence is supplied.
            cap_meta = cap_meta_by_id.get(item["id"]) or cap_meta_by_path.get(target_path) or {}
            if blank_template:
                ev_val = ""
                conf_val = ""
            else:
                ev_val = str(cap_meta.get("evidence") or "").strip()
                conf_val = str(cap_meta.get("confidence") or "").strip()

            c_j = ws.cell(row=idx, column=col_evidence, value=ev_val)
            c_j.font = font_guidance
            c_j.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_j.border = cell_border

            # Data Confidence
            c_k = ws.cell(row=idx, column=col_confidence, value=conf_val)
            c_k.font = font_data
            c_k.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c_k.border = cell_border

            # FinOps Scope / Tech Category
            scope_val = item.get("scope", "Cloud Infrastructure")
            c_l = ws.cell(row=idx, column=col_scope, value=scope_val)
            c_l.font = font_data
            c_l.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c_l.border = cell_border

        # Footnote row: CC BY 4.0 attribution & non-endorsement notice
        fn_row = end_row + 2
        ws.merge_cells(f"A{fn_row}:{last_col_letter}{fn_row}")
        ws[f"A{fn_row}"] = (
            "Attribution (CC BY 4.0): Framework taxonomy, 5-Lens maturity model, and playbook concepts are adapted from "
            "the FinOps Foundation (https://www.finops.org/) under Creative Commons Attribution 4.0 International "
            "(CC BY 4.0). Independent open-source tool — not affiliated with, endorsed by, or certified by the FinOps Foundation."
        )
        ws[f"A{fn_row}"].font = Font(name="Arial", size=8, italic=True, color="475569")
        ws[f"A{fn_row}"].fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
        ws[f"A{fn_row}"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.row_dimensions[fn_row].height = 24

    # Build 5-Lens, Scorecard, Capability Weights, Instructions, and Visual Analytics tabs
    # strictly based on blank_template mode or captured data
    lens_meta: Optional[Dict[str, int]] = None
    if blank_template or has_captured_lens_assessments(data):
        _create_5_lens_rubric_tab(wb)
        lens_meta = _create_5_lens_assessment_tab(wb, data, blank_template=blank_template)

    scorecard_meta = _create_scorecard_tab(
        wb,
        data,
        blank_template=blank_template,
        captured_cell_map=captured_cell_map,
        tab_first_scored_cell=tab_first_scored_cell,
    )

    if blank_template or scorecard_meta is not None or has_captured_value(data.get("capability_weights")):
        _create_capability_weights_tab(wb, data, scorecard_meta=scorecard_meta)

    if blank_template:
        _create_instructions_tab(wb)

    _create_visual_analytics_tab(
        wb,
        data,
        blank_template=blank_template,
        lens_meta=lens_meta,
        scorecard_meta=scorecard_meta,
    )

    if default_sheet in wb.worksheets and len(wb.worksheets) > 1:
        wb.remove(default_sheet)

    # Ensure word wrap and CC BY 4.0 print footer are applied across all worksheets
    xls_print_footer = (
        "Adapted from FinOps Foundation Framework & Playbook (CC BY 4.0) — Independent, not FinOps Foundation-endorsed"
    )
    for sheet in wb.worksheets:
        sheet.oddFooter.left.text = xls_print_footer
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
                else:
                    cell.alignment = Alignment(wrap_text=True)

    wb.save(output_path)
    logger.info("Exported multi-tab FinOps questionnaire to %s", output_path)
    return os.path.abspath(output_path)


def _extract_clean_number(text: Any) -> Optional[float]:
    """Helper to extract a clean float from free-text strings like '8.5% average variance' or '48 unattached disks'."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    s = str(text).strip()
    if not s:
        return None
    # Strip common units and currencies
    match = re.search(r"[-+]?\d*\.?\d+", s.replace(",", ""))
    if match:
        try:
            return float(match.group(0))
        except ValueError:
            return None
    return None


def _parse_weight_column(raw_pairs: List[Tuple[str, Any]]) -> Dict[str, float]:
    """Parses a list of (key, raw_cell_value) pairs from an Excel percentage weight column
    into 0..100 percentage floats.

    Handles:
      - Excel decimal percentage storage (e.g. 0.15 for 15.0% when column sum <= 2.5)
      - Explicit percentage strings (e.g. '15%', '12.5%')
      - Whole-number percentage entries (e.g. 15, 25.0)
      - Explicit zero (0 or 0.0) to exclude a capability
    """
    parsed_raw: List[Tuple[str, float, bool]] = []  # (key, numeric_val, had_pct_sign)
    for key, val in raw_pairs:
        if val is None or val == "":
            continue
        if isinstance(val, (int, float)):
            parsed_raw.append((key, max(0.0, float(val)), False))
        else:
            s = str(val).strip()
            if not s or s.startswith("="):
                continue
            has_pct = "%" in s
            num = _extract_clean_number(s)
            if num is not None:
                parsed_raw.append((key, max(0.0, float(num)), has_pct))

    if not parsed_raw:
        return {}

    # Detect whether numeric cells without '%' are stored as Excel decimal fractions (sum ~ 1.0)
    non_pct_vals = [v for _, v, has_pct in parsed_raw if not has_pct]
    is_decimal_fraction = bool(non_pct_vals) and sum(non_pct_vals) <= 2.5 and max(non_pct_vals) <= 1.0

    result: Dict[str, float] = {}
    for key, v, has_pct in parsed_raw:
        if has_pct:
            result[key] = round(v, 2)
        elif is_decimal_fraction:
            result[key] = round(v * 100.0, 2)
        else:
            result[key] = round(v, 2)
    return result


def parse_spend_to_usd(val: Any) -> Optional[float]:
    """Parses a human-readable annual cloud spend string (e.g. '$24,500,000', '$18.5M',
    '$20M - $30M', 'FY2026: $24,500,000 multi-cloud', '$500 thousand') into a USD float.
    Returns None if unparseable, non-finite, or negative."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val) if math.isfinite(val) and val >= 0 else None
    text = str(val or "").strip()
    if not text:
        return None
    # Prefer currency-anchored amounts so leading years ("FY2026: $24.5M") or periods
    # ("Trailing 12 months: $24.5M") are never mistaken for spend.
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
            base = float(num_s.replace(",", ""))
        except ValueError:
            continue
        mult = mult_map.get((unit or "").lower(), 1.0)
        vals.append(base * mult)
    if not vals:
        return None
    if len(vals) == 2 and re.search(r"[-–—]|\bto\b", text, re.IGNORECASE):
        return round((vals[0] + vals[1]) / 2.0, 2)
    return round(vals[0], 2)


def parse_savings_pct_range(val: Any) -> Tuple[Optional[float], Optional[float]]:
    """Parses savings percentage(s) from strings like '18% - 24% ($4.4M - $5.9M/yr)'
    or '20%' into (pct_min, pct_max). Returns (None, None) if unparseable."""
    text = str(val or "").strip()
    if not text:
        return (None, None)
    text = with_both_percent_signs(text)
    pcts = [float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\s*%", text)]
    pcts = [p for p in pcts if 0.0 <= p <= 100.0]
    if not pcts:
        return (None, None)
    if len(pcts) >= 2:
        return (min(pcts[0], pcts[1]), max(pcts[0], pcts[1]))
    return (pcts[0], pcts[0])


def _eval_choice_maturity_formula(item: Dict[str, Any], answer: str) -> Optional[str]:
    """Deterministically evaluates a choice-based Excel IF/OR maturity_formula string
    against `answer` so Python import and update.py match Excel's exact grading logic
    with zero drift — including choices containing parentheses."""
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
        m_na = re.match(r'^IF\(UPPER\(TRIM\([A-Z]+\{row\}\)\)="N/A","N/A",\s*(.*)\)$', body)
        if m_na:
            if ans.upper() == "N/A":
                return "N/A"
            body = m_na.group(1).strip()
            continue
        # Quote-aware OR(...) matcher so parentheses inside quoted choice labels never truncate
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
        # Apply the default else branch only when `answer` is an actual defined choice
        if ans in choices:
            return m_lit.group(1)
    return None


def _guard_choice_formula_for_excel(item: Dict[str, Any], formula: str) -> str:
    """Replaces an unconditional trailing '"Crawl"' else-branch on choice-based formulas
    with an explicit check against the item's defined choices so unrecognized strings
    evaluate to 'Invalid / Review' in Excel instead of silently grading as 'Crawl'."""
    choices = item.get("choices") or []
    if not choices or "Invalid / Review" in formula:
        return formula
    m_col = re.match(r'^=IF\(([A-Z]+)\{row\}="","",', formula.strip())
    if not m_col:
        return formula
    col = m_col.group(1)
    # Find choices already explicitly checked in the formula
    checked = set(re.findall(rf'{col}\{{row\}}="([^"]+)"', formula))
    remaining = [c for c in choices if c not in checked]
    if not remaining:
        return formula
    m_tail = re.search(r',"([^"]+)"(\)+)$', formula.strip())
    if not m_tail:
        return formula
    else_lbl = m_tail.group(1)
    parens = m_tail.group(2)
    if len(remaining) == 1:
        cond = f'{col}{{row}}="{remaining[0]}"'
    else:
        cond = "OR(" + ",".join(f'{col}{{row}}="{c}"' for c in remaining) + ")"
    replacement = f',IF(UPPER(TRIM({col}{{row}}))="N/A","N/A",IF({cond},"{else_lbl}","Invalid / Review")){parens}'
    return formula.strip()[:m_tail.start()] + replacement


def _eval_numeric_maturity_formula(
    item: Dict[str, Any],
    norm_num: Optional[float],
    *,
    raw_value: Any = None,
    assume_decimal_pct: Optional[bool] = None,
) -> Optional[str]:
    """Deterministically evaluates numeric Excel maturity_formula strings generated by
    _pct_formula, _pct_lower_formula, _count_lower_formula, or _count_higher_formula.

    Only scales ``0 < norm_num <= 1.0`` by 100 when ``assume_decimal_pct`` is True
    (or omitted with a raw numeric ``raw_value`` / no ``raw_value``), preventing strings
    such as ``'0.8%'`` or ``'1%'`` and already-scaled Excel imports from being mis-scaled.
    """
    if norm_num is None or not math.isfinite(norm_num):
        return None
    if str(item.get("target_field") or "").endswith("average_cpu_utilization") and re.search(r"non[-\s]?prod", str(raw_value or ""), re.IGNORECASE):
        return None  # the thresholds are for production
    formula = str(item.get("maturity_formula") or "").strip()
    is_pct_formula = "%" in str(item.get("metric_type") or "") or "I{row}*100" in formula or "H{row}*100" in formula
    if assume_decimal_pct is None:
        if raw_value is not None:
            assume_decimal_pct = isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool)
        else:
            assume_decimal_pct = True
    eval_num = (norm_num * 100.0) if (is_pct_formula and assume_decimal_pct and 0.0 < norm_num <= 1.0) else norm_num
    # Extract the two threshold comparisons (>= or <=) cleanly regardless of outer N/A / ISNUMBER / AND(c>0,c<=1) wrappers
    m_hi = re.search(
        r'>=([\d.]+),"([^"]+)",\s*IF\([^"]+>=([\d.]+),"([^"]+)","([^"]+)"\)',
        formula,
    )
    if m_hi:
        t1, lbl1, t2, lbl2, lbl3 = (
            float(m_hi.group(1)),
            m_hi.group(2),
            float(m_hi.group(3)),
            m_hi.group(4),
            m_hi.group(5),
        )
        return lbl1 if eval_num >= t1 else (lbl2 if eval_num >= t2 else lbl3)
    m_lo = re.search(
        r'<=([\d.]+),"([^"]+)",\s*IF\([^"]+<=([\d.]+),"([^"]+)","([^"]+)"\)',
        formula,
    )
    if m_lo:
        t1, lbl1, t2, lbl2, lbl3 = (
            float(m_lo.group(1)),
            m_lo.group(2),
            float(m_lo.group(3)),
            m_lo.group(4),
            m_lo.group(5),
        )
        return lbl1 if eval_num <= t1 else (lbl2 if eval_num <= t2 else lbl3)
    return None


# Quick lookup map from Question ID (or legacy alias) to its canonical item dict
ID_TO_ITEM: Dict[str, Dict[str, Any]] = {}
for _tab in QUESTIONNAIRE_TABS:
    for _item in _tab["items"]:
        ID_TO_ITEM[_item["id"]] = _item
        for _alias in _item.get("aliases", []):
            ID_TO_ITEM.setdefault(_alias, _item)


def import_finops_assessment_spreadsheet(
    file_path: Optional[str] = None,
    persist: bool = True,
    seed_from_baseline: bool = True,
) -> Dict[str, Any]:
    """Imports a completed question/answer spreadsheet (.xlsx) across the Cover Page and
    all domain tabs and updates or populates the FinOps assessment JSON state.

    Supports 13-column (with leading Capability column), 12-column, and legacy 11-column /
    8-column spreadsheets dynamically. Performs deterministic ingestion, numeric
    normalization, schema validation, and capability array population.

    seed_from_baseline (default True) starts from the current session's
    persisted finops_data.json (or a blank template if none exists) -- the
    correct behavior for updating an existing assessment with a completed
    questionnaire. Callers that only want to EXTRACT what this one
    spreadsheet itself contains (e.g. inspecting a new, unrelated import
    directory) must pass seed_from_baseline=False, or the returned data
    silently inherits every field from whatever assessment happens to be
    persisted from a prior, unrelated session.
    """
    if not file_path:
        file_path = paths.output_path("finops_assessment_questionnaire.xlsx")

    if not os.path.isfile(file_path):
        err_msg = f"Questionnaire spreadsheet not found at {file_path}"
        logger.error(err_msg)
        return {"status": "ERROR", "message": err_msg, "extracted_fields_count": 0}

    try:
        wb = openpyxl.load_workbook(file_path, data_only=True)
    except Exception as e:
        err_msg = f"Failed to open spreadsheet {file_path}: {e}"
        logger.error(err_msg)
        return {"status": "ERROR", "message": err_msg, "extracted_fields_count": 0}

    current_data = load_master_finops_json() if seed_from_baseline else load_finops_template()
    set_aside: Optional[Dict[str, Any]] = None
    if seed_from_baseline:
        saved_org = (current_data.get("document_metadata") or {}).get("organization_name")
        other = other_organization_in_workbook(wb, saved_org)
        if other:
            set_aside = set_other_assessment_aside("finops", saved_org, other, "import") if persist else None
            current_data = load_finops_template()
    extracted_count = 0
    tabs_scanned: List[str] = []

    # Initialize v2 metadata and capability collections
    current_data["schema_version"] = "2.0.0"
    current_data["framework_version"] = "FinOps Framework 2026"
    current_data["focus_version"] = "FOCUS 1.1"
    current_data["scopes"] = [
        "Cloud Infrastructure",
        "AI & GenAI",
        "Data Platforms & Lakehouse",
        "Cross-Cloud Network",
        "SaaS & Shared Services",
        "FinOps Practice & Culture",
    ]
    capabilities: List[Dict[str, Any]] = []
    # Accumulate all scored question values per domain key for multi-question averaging
    # (matching the Excel Maturity Scorecard's COUNTIF average across all scored questions).
    domain_maturity_scores: Dict[str, List[float]] = {}
    imported_target_paths: set = set()

    excel_cap_weight_pairs: List[Tuple[str, Any]] = []
    excel_sc_weight_pairs: List[Tuple[str, Any]] = []
    excel_weight_preset: Optional[str] = None
    excel_weight_rationale: Optional[str] = None

    # Iterate through all worksheets
    for ws in wb.worksheets:
        title_lower = ws.title.lower()

        # Extract editable 22-capability weights from 'Capability Weights & Config' tab
        if "weight" in title_lower:
            p_cell = ws.cell(row=4, column=2).value
            if p_cell:
                excel_weight_preset = str(p_cell).strip()
            r_cell = ws.cell(row=6, column=2).value
            if r_cell:
                excel_weight_rationale = str(r_cell).strip()
            for r_idx in range(11, 33):
                cap_name_cell = ws.cell(row=r_idx, column=2).value
                cfg_w_cell = ws.cell(row=r_idx, column=4).value
                if cap_name_cell and str(cap_name_cell).strip():
                    excel_cap_weight_pairs.append((str(cap_name_cell).strip(), cfg_w_cell))
            tabs_scanned.append(ws.title)
            continue

        # Extract editable 8-area weights from 'Maturity Scorecard & Grading' Col I (Rows 10-17)
        if "scorecard" in title_lower or "grading" in title_lower:
            for r_idx in range(10, 18):
                cap_id_cell = ws.cell(row=r_idx, column=1).value
                w_cell = ws.cell(row=r_idx, column=9).value
                if cap_id_cell and str(cap_id_cell).strip().startswith("CAP-"):
                    excel_sc_weight_pairs.append((str(cap_id_cell).strip(), w_cell))
            continue

        if any(term in title_lower for term in ("instruction", "framework", "reference", "visual", "analytics")):
            continue

        tabs_scanned.append(ws.title)

        if "5-lens" in title_lower:
            # Parse official FinOps Foundation 5-Lens Assessment sheet
            lens_records: List[Dict[str, Any]] = []
            for row_idx in range(5, ws.max_row + 1):
                cap_cell = ws.cell(row=row_idx, column=3).value
                if not cap_cell:
                    continue
                cap_val = str(cap_cell).strip()
                if "composite" in cap_val.lower() or "cohort" in cap_val.lower():
                    continue

                date_val = str(ws.cell(row=row_idx, column=1).value or "").strip()
                group_val = str(ws.cell(row=row_idx, column=2).value or "").strip()

                def _extract_lens_num(cell_val: Any) -> Optional[int]:
                    if cell_val is None:
                        return None
                    m = re.match(r"^(\d+)", str(cell_val).strip())
                    return int(m.group(1)) if m else None

                t_k = _extract_lens_num(ws.cell(row=row_idx, column=4).value)
                t_p = _extract_lens_num(ws.cell(row=row_idx, column=5).value)
                t_m = _extract_lens_num(ws.cell(row=row_idx, column=6).value)
                t_a = _extract_lens_num(ws.cell(row=row_idx, column=7).value)
                t_auto = _extract_lens_num(ws.cell(row=row_idx, column=8).value)

                c_k = _extract_lens_num(ws.cell(row=row_idx, column=9).value)
                c_p = _extract_lens_num(ws.cell(row=row_idx, column=10).value)
                c_m = _extract_lens_num(ws.cell(row=row_idx, column=11).value)
                c_a = _extract_lens_num(ws.cell(row=row_idx, column=12).value)
                c_auto = _extract_lens_num(ws.cell(row=row_idx, column=13).value)

                t_lens_vals = [x for x in (t_k, t_p, t_m, t_a, t_auto) if x is not None]
                c_lens_vals = [x for x in (c_k, c_p, c_m, c_a, c_auto) if x is not None]

                t_total = sum(t_lens_vals) if t_lens_vals else None
                c_total = sum(c_lens_vals) if c_lens_vals else None
                # Standardize gap direction across Excel/JSON/Word/PPTX: Target - Current (positive = remaining gap)
                rel_gap = (t_total - c_total) if (t_total is not None and c_total is not None) else None
                progress = round(c_total / t_total, 3) if (t_total and t_total > 0 and c_total is not None) else None
                # Aligned with 2.3/3.8 cutoffs on 0-5 scale (total/4.0): Crawl 0-9, Walk 10-15, Run 16-20
                c_mat = ("Run" if c_total >= 16 else ("Walk" if c_total >= 10 else "Crawl")) if c_total is not None else None
                t_mat = ("Run" if t_total >= 16 else ("Walk" if t_total >= 10 else "Crawl")) if t_total is not None else None
                comments = str(ws.cell(row=row_idx, column=20).value or "").strip()

                lens_records.append({
                    "date": date_val,
                    "target_group": group_val,
                    "capability": cap_val,
                    "target_lenses": {
                        "knowledge": t_k,
                        "process": t_p,
                        "metrics": t_m,
                        "adoption": t_a,
                        "automation": t_auto,
                        "total": t_total,
                    },
                    "current_lenses": {
                        "knowledge": c_k,
                        "process": c_p,
                        "metrics": c_m,
                        "adoption": c_a,
                        "automation": c_auto,
                        "total": c_total,
                    },
                    "lens_gaps": {
                        "knowledge": (t_k - c_k) if (c_k is not None and t_k is not None) else None,
                        "process": (t_p - c_p) if (c_p is not None and t_p is not None) else None,
                        "metrics": (t_m - c_m) if (c_m is not None and t_m is not None) else None,
                        "adoption": (t_a - c_a) if (c_a is not None and t_a is not None) else None,
                        "automation": (t_auto - c_auto) if (c_auto is not None and t_auto is not None) else None,
                        "relative_to_target": rel_gap,
                    },
                    "progress_percentage": progress,
                    "current_maturity": c_mat,
                    "target_maturity": t_mat,
                    "comments": comments,
                })
            current_data["lens_assessments"] = lens_records
            continue

        if "cover" in title_lower and str(ws.cell(row=4, column=1).value or "").strip().lower() != "id":
            # Parse lightweight executive Cover Page (Title / Organisation / Author / Version)
            cover_label_map = {
                "title": "document_metadata.title",
                "organisation": "document_metadata.organization_name",
                "organization": "document_metadata.organization_name",
                "author": "document_metadata.assessor",
                "lead assessor": "document_metadata.assessor",
                "assessor": "document_metadata.assessor",
                "version": "document_metadata.version",
            }
            for r_idx in range(1, ws.max_row + 1):
                for c_idx in range(1, min(ws.max_column, 3)):
                    raw_lbl = ws.cell(row=r_idx, column=c_idx).value
                    if raw_lbl is None:
                        continue
                    norm_lbl = str(raw_lbl).strip().rstrip(":").lower()
                    target_path = cover_label_map.get(norm_lbl)
                    if target_path:
                        raw_val = ws.cell(row=r_idx, column=c_idx + 1).value
                        val_str = str(raw_val).strip() if raw_val is not None else ""
                        if val_str:
                            _set_nested_val(current_data, target_path, val_str)
                            extracted_count += 1
                        break
            continue

        # Inspect row 4 headers to detect column layout (supports 13-col, 12-col, legacy 11-col, and legacy 8-col)
        col_map: Dict[str, int] = {}
        for c in range(1, ws.max_column + 1):
            val = ws.cell(row=4, column=c).value
            if val:
                header_str = str(val).strip().lower()
                if "id" == header_str:
                    col_map["id"] = c
                elif header_str == "capability":
                    col_map["capability"] = c
                elif "topic" in header_str:
                    col_map["topic"] = c
                elif "description" in header_str or "intent" in header_str:
                    col_map["description"] = c
                elif "question" in header_str:
                    col_map["question"] = c
                elif "unit" in header_str:
                    col_map["unit"] = c
                elif "client metric" in header_str:
                    col_map["answer"] = c
                elif "normalized" in header_str:
                    col_map["normalized"] = c
                elif "maturity" in header_str:
                    col_map["maturity"] = c
                elif "target field" in header_str:
                    col_map["target_path"] = c
                elif "evidence" in header_str:
                    col_map["evidence"] = c
                elif "confidence" in header_str:
                    col_map["confidence"] = c
                elif "scope" in header_str:
                    col_map["scope"] = c

        # Default fallback indices if headers missing (aware of 13-col Capability & 12-col Description vs legacy layouts)
        has_cap = "capability" in col_map
        has_desc = "description" in col_map
        default_ans_col = (8 if has_cap else 7) if has_desc else (7 if has_cap else 6)
        id_col = col_map.get("id", 1)
        cap_col = col_map.get("capability")
        topic_col = col_map.get("topic", 3 if has_cap else 2)
        ans_col = col_map.get("answer", default_ans_col)
        norm_col = col_map.get("normalized", (ans_col + 1) if "normalized" in col_map else None)
        mat_col = col_map.get("maturity", (ans_col + 2) if norm_col else (ans_col + 1))
        target_col = col_map.get("target_path", None)
        ev_col = col_map.get("evidence", (mat_col + 1) if target_col is None else (mat_col + 2))
        conf_col = col_map.get("confidence", (ev_col + 1) if ev_col else None)
        scope_col = col_map.get("scope", (conf_col + 1) if conf_col else None)

        for row in range(5, ws.max_row + 1):
            target_path_cell = ws.cell(row=row, column=target_col).value if target_col else None
            answer_cell = ws.cell(row=row, column=ans_col).value
            maturity_cell = ws.cell(row=row, column=mat_col).value
            row_id_cell = ws.cell(row=row, column=id_col).value
            cap_cell = ws.cell(row=row, column=cap_col).value if cap_col else None
            topic_cell = ws.cell(row=row, column=topic_col).value

            row_id = str(row_id_cell).strip() if row_id_cell else f"ITEM-{row}"
            cap_name = str(cap_cell).strip() if cap_cell else ""
            topic = str(topic_cell).strip() if topic_cell else ""
            answer = str(answer_cell).strip() if answer_cell is not None else ""
            maturity = str(maturity_cell).strip() if maturity_cell is not None else ""

            # Resolve target path from Question ID lookup first, then fallback to cell if present
            target_path = ID_TO_TARGET_FIELD.get(row_id, "")
            if not target_path and target_path_cell:
                target_path = str(target_path_cell).strip()

            if not target_path and not answer:
                continue

            # Extract normalized numeric value (handling Excel real percentage decimals 0..1)
            norm_num = _extract_clean_number(answer)
            known_item_pre = ID_TO_ITEM.get(row_id)
            if isinstance(answer_cell, (int, float)) and not isinstance(answer_cell, bool):
                is_pct_pre = "%" in str((known_item_pre or {}).get("metric_type") or "")
                if is_pct_pre and 0.0 < float(answer_cell) <= 1.0:
                    norm_num = round(float(answer_cell) * 100.0, 2)
                    answer = f"{norm_num:g}%"

            # Ingestion validation: validate percentages (0-100)
            if "%" in answer and norm_num is not None:
                if norm_num > 100.0:
                    norm_num = 100.0
                elif norm_num < 0.0:
                    norm_num = 0.0

            evidence = str(ws.cell(row=row, column=ev_col).value).strip() if ev_col and ws.cell(row=row, column=ev_col).value else ""
            raw_conf = str(ws.cell(row=row, column=conf_col).value).strip() if conf_col and ws.cell(row=row, column=conf_col).value else ""
            if raw_conf in ("High", "Medium", "Low", "N/A", "Unverified"):
                confidence = raw_conf
            elif not raw_conf:
                confidence = "Unverified"
            else:
                confidence = "Medium"
            scope_val = str(ws.cell(row=row, column=scope_col).value).strip() if scope_col and ws.cell(row=row, column=scope_col).value else "Cloud Infrastructure"

            # Determine maturity score if cell has an uncalculated formula
            score_num = None
            if maturity in ("Crawl", "Walk", "Run"):
                score_num = 1.5 if maturity == "Crawl" else (3.0 if maturity == "Walk" else 4.5)
            elif maturity == "N/A":
                score_num = None
            elif (not maturity or maturity.startswith("=")) and answer:
                # 1. Exact parity with the item's own Excel choice or numeric maturity_formula
                known_item = ID_TO_ITEM.get(row_id)
                exact_mat = None
                if known_item:
                    exact_mat = _eval_choice_maturity_formula(known_item, answer)
                    if exact_mat is None and norm_num is not None and not known_item.get("choices"):
                        exact_mat = _eval_numeric_maturity_formula(
                            known_item, norm_num, raw_value=answer, assume_decimal_pct=False
                        )
                if exact_mat in ("Crawl", "Walk", "Run"):
                    maturity = exact_mat
                    score_num = 1.5 if maturity == "Crawl" else (3.0 if maturity == "Walk" else 4.5)
                elif exact_mat == "N/A":
                    maturity = "N/A"
                    score_num = None
                elif known_item and known_item.get("choices"):
                    ans_lower = answer.lower()
                    if any(na in ans_lower for na in ("not applicable", "out of scope", "n/a")):
                        maturity = "N/A"
                        score_num = None
                    else:
                        maturity = "Invalid / Review"
                        score_num = None
                else:
                    # 2. Deterministic fallback evaluation for custom/legacy items not in QUESTIONNAIRE_TABS
                    ans_lower = answer.lower()
                    if any(na in ans_lower for na in ("not applicable", "out of scope", "n/a")):
                        maturity = "N/A"
                        score_num = None
                    elif norm_num is not None and not (known_item and known_item.get("choices")):
                        if norm_num >= 80:
                            maturity, score_num = "Run", 4.5
                        elif norm_num >= 50:
                            maturity, score_num = "Walk", 3.0
                        else:
                            maturity, score_num = "Crawl", 1.5
                    elif any(w in ans_lower for w in (
                        "run", "deny", "implemented", "daily", "continuous", "proportional",
                        "intelligent", "predictive", "allowlist", "chartered", "staggered",
                        "automated enforcement", "security approved", "fully automated",
                        "direct csp", "real-time", "near real-time",
                        "automated tbm", "automated saas", "seat reclamation",
                        "burn-down forecast", "formal marketplace", "centralized shared scope",
                        "scale-to-zero", "automated model routing", "per-model / per-feature",
                    )):
                        maturity = "Run"
                        score_num = 4.5
                    elif any(w in ans_lower for w in (
                        "walk", "linter", "in progress", "monthly", "quarterly", "semi-automated",
                        "rule-based", "budget approval", "pre-allocated", "managed-first",
                        "dedicated", "partial", "alert-only", "automated lifecycle",
                        "mapped to app portfolio", "tracked centrally", "opportunistic marketplace",
                        "hybrid central", "regular gpu", "documented model tiering",
                        "per-project / gpu",
                    )):
                        maturity = "Walk"
                        score_num = 3.0
                    elif any(w in ans_lower for w in (
                        "crawl", "manual", "not started", "none", "single",
                        "no budgets", "no lifecycle", "no autoscaling", "no controls",
                        "no guardrails", "no review", "ad-hoc", "no enforcement", "not allocated",
                        "siloed", "uncontrolled", "no enterprise commit", "no defined ownership",
                        "no gpu utilization", "no license utilization", "no business / application",
                        "uncapped frontier", "untracked",
                    )):
                        maturity = "Crawl"
                        score_num = 1.5
                    else:
                        maturity = "N/A"

            if target_path and answer:
                _set_nested_val(current_data, target_path, answer)
                imported_target_paths.add(target_path)
                extracted_count += 1

            # Aggregate scored questions across each domain (ignoring blank and N/A)
            if target_path.startswith("domains.") and score_num is not None:
                parts = target_path.split(".")
                if len(parts) >= 2:
                    domain_maturity_scores.setdefault(parts[1], []).append(score_num)

            # Append structured capability object only for answered rows (skip blank template rows
            # so unanswered cells never pollute evidence confidence counts as 'Unverified').
            if answer:
                cap_record: Dict[str, Any] = {
                    "id": row_id,
                    "domain": ws.title,
                    "scope": scope_val,
                    "topic": topic,
                    "metric_raw": answer,
                    "metric_normalized": norm_num,
                    "maturity_level": maturity,
                    "score": score_num,
                    "confidence": confidence,
                    "evidence": evidence,
                    "target_field": target_path,
                }
                if cap_name:
                    cap_record["capability"] = cap_name
                capabilities.append(cap_record)

    # Set each domain's maturity from the average of all scored questions in that domain
    for domain_key, scores in domain_maturity_scores.items():
        if not scores:
            continue
        avg_dom = sum(scores) / len(scores)
        agg_mat = "Run" if avg_dom >= 3.8 else ("Walk" if avg_dom >= 2.3 else "Crawl")
        current_data.setdefault("domains", {}).setdefault(domain_key, {})["maturity"] = agg_mat
        extracted_count += 1

    current_data["questionnaire_responses"] = capabilities
    # Preserve existing 22-capability structured assessment entries (which use current_score/current_maturity/override)
    # while keeping questionnaire rows accessible in capabilities[] for backwards compatibility when none exist.
    existing_22_caps = [
        c for c in (current_data.get("capabilities") or [])
        if isinstance(c, dict) and (
            c.get("current_score") is not None
            or c.get("current_maturity") is not None
            or c.get("assessor_override_maturity") is not None
        )
    ]
    current_data["capabilities"] = existing_22_caps if existing_22_caps else capabilities

    # Cross-domain synthesis & fallback population
    domains = current_data.get("domains", {})

    # Cost Allocation
    ca = domains.setdefault("cost_allocation_and_metadata", {})
    if not ca.get("allocation_percentage") and ca.get("tagging_compliance_percentage"):
        ca["allocation_percentage"] = f"{ca['tagging_compliance_percentage']} allocated / tagged"
    if not ca.get("tagging_policy_status") and ca.get("enforcement_mechanism"):
        ca["tagging_policy_status"] = f"Enforced via {ca['enforcement_mechanism']}"

    # Rate Optimization
    ro = domains.setdefault("rate_optimization", {})
    if not ro.get("commitment_coverage_percentage") and ro.get("target_commitment_coverage"):
        ro["commitment_coverage_percentage"] = ro["target_commitment_coverage"]

    # Workload Optimization
    wo = domains.setdefault("workload_optimization", {})
    if not wo.get("idle_and_orphaned_resource_cleanup") and wo.get("unattached_disks_count"):
        wo["idle_and_orphaned_resource_cleanup"] = f"{wo['unattached_disks_count']} unattached disks identified"
    if not wo.get("compute_rightsizing_cadence") and wo.get("rightsizing_tools"):
        wo["compute_rightsizing_cadence"] = f"Continuous reviews via {wo['rightsizing_tools']}"

    # Reconcile configurable capability & scorecard weights imported from Excel
    raw_parsed_cap_weights = _parse_weight_column(excel_cap_weight_pairs)
    # Normalize any legacy 2024 capability names (or differently-cased 2026 names)
    # imported from older workbooks to their exact 2026 canonical form.
    canon_lookup = canonical_capability_lookup()
    parsed_cap_weights: Dict[str, float] = {}
    for k, v in raw_parsed_cap_weights.items():
        canon_k = canon_lookup.get(k.strip().lower(), k)
        parsed_cap_weights[canon_k] = v
    parsed_sc_weights = _parse_weight_column(excel_sc_weight_pairs)

    if parsed_cap_weights or parsed_sc_weights or excel_weight_preset:
        # CONFIRMED AS A REAL BUG: this used to diff the Excel-parsed
        # weights against the hardcoded enterprise_default weights
        # regardless of which preset is actually active. If a non-default
        # preset (e.g. regulated_banking) was active, its weights
        # legitimately differ from the defaults, so cap_changed/sc_changed
        # were always True on a pure reimport with zero user edits,
        # silently flipping the preset identity to "custom". Compare
        # against the ACTIVE preset's own weights instead.
        # Prefer the workbook's declared preset when starting fresh (seed_from_baseline=False)
        # so importing an unmodified non-default preset does not falsely flip to "custom".
        existing_preset = str((current_data.get("capability_weights") or {}).get("preset") or "")
        active_preset_name = (
            excel_weight_preset
            if (not seed_from_baseline and excel_weight_preset and excel_weight_preset in WEIGHTING_PRESETS)
            else (existing_preset or excel_weight_preset or "enterprise_default")
        )
        active_preset = WEIGHTING_PRESETS.get(active_preset_name, WEIGHTING_PRESETS["enterprise_default"])
        active_cap_weights = active_preset["capability_weights"]
        active_sc_weights = active_preset["scorecard_area_weights"]
        cap_changed = any(
            abs(parsed_cap_weights.get(c, active_cap_weights.get(c, 0.0)) - active_cap_weights.get(c, 0.0)) > 0.05
            for c in parsed_cap_weights
            if c in DEFAULT_CAPABILITY_WEIGHTS
        )
        sc_changed = any(
            abs(parsed_sc_weights.get(k, active_sc_weights.get(k, 0.0)) - active_sc_weights.get(k, 0.0)) > 0.05
            for k in parsed_sc_weights
            if k in DEFAULT_SCORECARD_AREA_WEIGHTS
        )
        if cap_changed or sc_changed:
            apply_weight_updates(
                current_data,
                capability_updates=parsed_cap_weights if cap_changed else None,
                scorecard_updates=parsed_sc_weights if sc_changed else None,
                rationale=excel_weight_rationale or None,
            )
            extracted_count += len(parsed_cap_weights) + len(parsed_sc_weights)
        elif excel_weight_preset and excel_weight_preset in WEIGHTING_PRESETS:
            apply_weight_updates(
                current_data,
                preset=excel_weight_preset,
                rationale=excel_weight_rationale or None,
            )

    # Compute percentage-weighted composite maturity score strictly across domains
    # that have an actual captured maturity level. Never stamp a synthetic "Crawl"
    # floor onto unassessed skeleton domains.
    level_scores = {"Crawl": 1.5, "Walk": 3.0, "Run": 4.5}
    resolved_weights = resolve_weights(current_data)
    sc_area_weights = resolved_weights["scorecard_area_weights"]
    weighted_pairs: List[Tuple[float, float]] = []
    for d_key, d_val in domains.items():
        if isinstance(d_val, dict):
            mat = d_val.get("maturity") or d_val.get("maturity_level")
            if mat not in level_scores:
                continue
            score_val = level_scores[mat]
            dom_w = legacy_domain_effective_weight(d_key, sc_area_weights)
            weighted_pairs.append((score_val, dom_w))

    avg_score = compute_weighted_average(weighted_pairs)
    exec_summary = current_data.setdefault("executive_summary", {})
    # Keep typed financial metrics strictly in sync with imported display strings
    if "executive_summary.annual_cloud_spend_estimate" in imported_target_paths:
        parsed_usd = parse_spend_to_usd(exec_summary.get("annual_cloud_spend_estimate"))
        exec_summary["annual_cloud_spend_usd"] = parsed_usd
        if parsed_usd is not None and not exec_summary.get("currency"):
            exec_summary["currency"] = "USD"
    if "executive_summary.estimated_savings_percentage" in imported_target_paths:
        p_min, p_max = parse_savings_pct_range(exec_summary.get("estimated_savings_percentage"))
        exec_summary["estimated_savings_pct_min"] = p_min
        exec_summary["estimated_savings_pct_max"] = p_max
    if avg_score is not None:
        exec_summary["maturity_score"] = avg_score
        if avg_score >= 3.8:
            exec_summary["overall_maturity"] = "Run"
        elif avg_score >= 2.3:
            exec_summary["overall_maturity"] = "Walk"
        else:
            exec_summary["overall_maturity"] = "Crawl"

    # Keep maturity_matrix's current_level/score in sync with captured domain
    # maturities using the canonical taxonomy's legacy domain -> capability routing
    # (the single source of truth also used for weighting), not a hand-maintained map.
    routes_by_cap: Dict[str, List[Any]] = {}
    for route in LEGACY_DOMAIN_ROUTING:
        routes_by_cap.setdefault(route.scorecard_area_id, []).append(route)
    for m in current_data.get("maturity_matrix", []):
        cid = m.get("capability_id")
        # When a capability is shared across legacy domains (e.g. CAP-001: cost
        # allocation 88% / AI platforms 12%), prefer the majority-share domain's
        # captured maturity and only fall back to the minority domain if unset.
        for route in sorted(routes_by_cap.get(cid, []), key=lambda r: -r.share_of_area):
            d_mat = domains.get(route.domain_key, {}).get("maturity") or domains.get(route.domain_key, {}).get("maturity_level")
            if d_mat in level_scores:
                m["current_level"] = d_mat
                m["score"] = level_scores[d_mat]
                break

    # Normalize optional recommendation metadata without inventing fake capability IDs or prerequisites
    for rec in current_data.get("actionable_recommendations", []):
        if not rec.get("implementation_effort"):
            rec["implementation_effort"] = rec.get("effort", "Medium")
        if not rec.get("benefit_type"):
            from .validation import classify_recommendation_benefit_type
            rec["benefit_type"] = classify_recommendation_benefit_type(rec)
        if not rec.get("savings_classification"):
            rec["savings_classification"] = "Estimated" if rec.get("benefit_type") == "Direct Spend Reduction" else "Identified"

    from .validation import validate_finops_consistency

    val_res = validate_finops_json(current_data)
    consistency = validate_finops_consistency(current_data)

    persisted = False
    persist_error = None
    if persist:
        persist_res = persist_final_finops_json(current_data)
        if isinstance(persist_res, str) and persist_res.startswith("ERROR:"):
            persist_error = persist_res
            logger.error("Failed to persist imported FinOps spreadsheet data: %s", persist_res)
        else:
            persisted = True
            logger.info("Persisted imported spreadsheet data to finops_data.json")

    return {
        "status": "ERROR" if persist_error else "SUCCESS",
        "message": (
            f"Extracted {extracted_count} fields across {len(tabs_scanned)} tabs, but persistence failed: {persist_error}"
            if persist_error
            else f"Successfully extracted {extracted_count} fields across {len(tabs_scanned)} tabs from {file_path}."
        ),
        "extracted_fields_count": extracted_count,
        "tabs_scanned": tabs_scanned,
        "persisted": persisted,
        "persist_error": persist_error,
        "is_valid": val_res.get("valid", False),
        "validation_issues": val_res.get("issues", []),
        "consistency": consistency,
        "file_path": os.path.abspath(file_path),
        "data": current_data,
        **({"previous_assessment_kept": set_aside} if set_aside else {}),
    }
