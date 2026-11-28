"""FinOps assessment question/answer spreadsheet import and export.

Exports a multi-tab questionnaire spreadsheet (.xlsx) based on the FinOps target JSON
state (FinOps Foundation Framework 2024/2025, FOCUS 1.0, AWS/Azure/GCP best practices),
splitting each capability domain and lifecycle phase into its own dedicated tab with
granular, quantifiably measured questions.

Imports completed questionnaires to populate or update the FinOps assessment JSON state.
"""

import logging
import os
from typing import Any, Dict, List, Optional

import openpyxl
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from process_toolkit import paths
from process_toolkit.schema.finops_json import (
    load_finops_template,
    load_master_finops_json,
    persist_final_finops_json,
    validate_finops_json,
)

logger = logging.getLogger("ProcessArchitect.FinOpsSpreadsheet")


def _pct_formula(walk_thresh: int, run_thresh: int) -> str:
    """Returns an Excel formula string template with {row} for percentage-based maturity evaluation."""
    return (
        f'=IF(F{{row}}="","", '
        f'IF(IF(ISNUMBER(F{{row}}),IF(F{{row}}<=1,F{{row}}*100,F{{row}}),IFERROR(VALUE(SUBSTITUTE(TRIM(F{{row}}),"%","")),0))>={run_thresh},"Run",'
        f'IF(IF(ISNUMBER(F{{row}}),IF(F{{row}}<=1,F{{row}}*100,F{{row}}),IFERROR(VALUE(SUBSTITUTE(TRIM(F{{row}}),"%","")),0))>={walk_thresh},"Walk","Crawl")))'
    )


def _pct_lower_formula(run_thresh: int, walk_thresh: int) -> str:
    """Returns an Excel formula string template with {row} where lower percentage is higher maturity."""
    return (
        f'=IF(F{{row}}="","", '
        f'IF(IF(ISNUMBER(F{{row}}),IF(F{{row}}<=1,F{{row}}*100,F{{row}}),IFERROR(VALUE(SUBSTITUTE(TRIM(F{{row}}),"%","")),100))<={run_thresh},"Run",'
        f'IF(IF(ISNUMBER(F{{row}}),IF(F{{row}}<=1,F{{row}}*100,F{{row}}),IFERROR(VALUE(SUBSTITUTE(TRIM(F{{row}}),"%","")),100))<={walk_thresh},"Walk","Crawl")))'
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
# GRANULAR QUANTIFIABLE QUESTIONNAIRE DEFINITIONS BY DOMAIN TAB
# ==============================================================================

QUESTIONNAIRE_TABS = [
    {
        "tab_id": "overview",
        "title": "Overview & Scope",
        "tab_color": "1B365D",
        "banner": "ASSESSMENT OVERVIEW, SCOPE & SPEND PROFILE",
        "phase": "Inform",
        "items": [
            {
                "id": "OV-01",
                "topic": "Organization Legal Name",
                "question": "What is the organization legal or business name undergoing this assessment?",
                "metric_type": "Text [e.g. Acme HyperScale Logistics]",
                "guidance": "Establishes legal entity and cloud tenant boundary naming.",
                "target_field": "document_metadata.organization_name",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "OV-02",
                "topic": "Assessment Scope Boundaries",
                "question": "Which cloud provider accounts, subscriptions, and environments (Prod / Non-Prod) are in scope?",
                "metric_type": "List / Scope Description",
                "guidance": "Explicit list of included/excluded business units, accounts, and environments.",
                "target_field": "document_metadata.scope",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "OV-03",
                "topic": "Lead Assessor & Key Interviewees",
                "question": "Who is the lead assessor and who are the key client stakeholders being interviewed?",
                "metric_type": "Text [Roles & Names]",
                "guidance": "FinOps Lead, Cloud Platform Architect, and Finance Director.",
                "target_field": "document_metadata.assessor",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "OV-04",
                "topic": "Total Annual Cloud Spend ($ USD)",
                "question": "What is the approximate total cloud spend across all cloud providers over the last 12 months?",
                "metric_type": "Currency ($) [e.g. $12,500,000]",
                "guidance": "Gross amortized trailing 12-month spend across all master billing accounts.",
                "target_field": "executive_summary.annual_cloud_spend_estimate",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "OV-05",
                "topic": "Average Monthly Cloud Spend ($ USD)",
                "question": "What is your current average monthly cloud spend run-rate?",
                "metric_type": "Currency ($/month) [e.g. $1,050,000]",
                "guidance": "Current baseline monthly unblended/amortized expenditure.",
                "target_field": "executive_summary.monthly_cloud_spend",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "OV-06",
                "topic": "Target Savings / Efficiency Goal (%)",
                "question": "What percentage cost reduction or efficiency improvement is the business targeting?",
                "metric_type": "Percentage (%) [e.g. 20%]",
                "guidance": "Typical enterprise targets range from 15% to 30% savings.",
                "target_field": "executive_summary.estimated_savings_percentage",
                "maturity_field": None,
                "choices": ["10%", "15%", "20%", "25%", "30%", "35%+"],
                "maturity_formula": '="N/A"',
            },
            {
                "id": "OV-07",
                "topic": "Cloud Provider Footprint Breakdown",
                "question": "What is your approximate spend distribution across providers (% AWS / % Azure / % GCP / % Other)?",
                "metric_type": "Ratio (%) [e.g. 60% AWS, 30% Azure, 10% GCP]",
                "guidance": "Establishes multi-cloud footprint weighting.",
                "target_field": "executive_summary.provider_distribution",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
        ],
    },
    {
        "tab_id": "cost_allocation",
        "title": "Cost Allocation",
        "tab_color": "0284C7",
        "banner": "INFORM PHASE: COST ALLOCATION, METADATA & FOCUS 1.0",
        "phase": "Inform",
        "items": [
            {
                "id": "CA-01",
                "topic": "Direct Cost Center Allocation Rate",
                "question": "What percentage of monthly cloud spend is directly allocated to specific business units, apps, or cost centers?",
                "metric_type": "Percentage (%) [e.g. 75%]",
                "guidance": "Crawl: <50% | Walk: 50%-80% | Run: >80% allocated directly without central IT dumping.",
                "target_field": "domains.cost_allocation_and_metadata.allocation_percentage",
                "maturity_field": "domains.cost_allocation_and_metadata.maturity",
                "maturity_formula": _pct_formula(50, 80),
            },
            {
                "id": "CA-02",
                "topic": "Resource Tagging Compliance Rate",
                "question": "What percentage of deployed cloud resources currently carry all mandatory cost allocation tags/labels?",
                "metric_type": "Percentage (%) [e.g. 85%]",
                "guidance": "Crawl: <60% | Walk: 60%-85% | Run: >=90% of taggable assets complying.",
                "target_field": "domains.cost_allocation_and_metadata.tagging_compliance_percentage",
                "maturity_field": None,
                "maturity_formula": _pct_formula(60, 85),
            },
            {
                "id": "CA-03",
                "topic": "Mandatory Tag Taxonomy Keys",
                "question": "Which mandatory tag keys are defined in your policy (e.g. Environment, Owner, CostCenter, Application, Service)?",
                "metric_type": "List of Keys [e.g. Env, CostCenter, AppID]",
                "guidance": "FinOps Foundation Core 5: Environment, Owner/Contact, CostCenter, ApplicationID, ServiceName.",
                "target_field": "domains.cost_allocation_and_metadata.tagging_policy_status",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "CA-04",
                "topic": "Automated Tag Enforcement Mechanism",
                "question": "How are tagging standards enforced when resources are created?",
                "metric_type": "Choice: [Manual / IaC Linters / Cloud Policy Deny (SCPs/Azure Policy)]",
                "guidance": "Crawl: Manual/Wiki | Walk: CI/CD linters | Run: Preventative deny in cloud control plane.",
                "target_field": "domains.cost_allocation_and_metadata.enforcement_mechanism",
                "maturity_field": None,
                "choices": ["Cloud Policy Deny (SCPs/Azure Policy)", "IaC CI/CD Linters", "Manual / Wiki Only", "None"],
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("Deny",F{row})),"Run", IF(ISNUMBER(SEARCH("Linter",F{row})),"Walk","Crawl")))',
            },
            {
                "id": "CA-05",
                "topic": "Unallocated Overhead Spend Treatment",
                "question": "How much monthly spend remains unallocated, and how is it treated (absorbed as IT overhead vs. shared back)?",
                "metric_type": "Amount ($/mo) or Policy [e.g. $75k/mo absorbed by IT]",
                "guidance": "Crawl: Absorbed as untracked IT cost | Run: Showback/chargeback with penalty multiplier.",
                "target_field": "domains.cost_allocation_and_metadata.unallocated_spend_treatment",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "CA-06",
                "topic": "Account / Hierarchy Organization Structure",
                "question": "How is your account/subscription structure organized (e.g. AWS Orgs OUs, Azure Management Groups, GCP Folders)?",
                "metric_type": "Structure Type [e.g. AWS Orgs with Prod/Dev OUs]",
                "guidance": "Best practice: Strict account segregation by environment and business capability.",
                "target_field": "domains.cost_allocation_and_metadata.account_subscription_structure",
                "maturity_field": None,
                "choices": ["AWS Organizations OUs", "Azure Management Groups", "GCP Folders", "Multi-Cloud Hybrid", "Single Flat Account"],
                "maturity_formula": '=IF(F{row}="","", IF(F{row}="Single Flat Account","Crawl", IF(OR(F{row}="AWS Organizations OUs",F{row}="Azure Management Groups",F{row}="Multi-Cloud Hybrid"),"Run","Walk")))',
            },
            {
                "id": "CA-07",
                "topic": "FOCUS 1.0 Specification Adoption",
                "question": "Are your cloud billing datasets normalized using the FinOps Open Cost & Usage Specification (FOCUS 1.0)?",
                "metric_type": "Choice: [Implemented / In Progress / Evaluating / Not Started]",
                "guidance": "FOCUS 1.0 unifies multi-cloud billing (EffectiveCost, ChargeCategory, ProviderName).",
                "target_field": "domains.cost_allocation_and_metadata.focus_specification_alignment",
                "maturity_field": None,
                "choices": ["Implemented (Production)", "In Progress", "Evaluating", "Not Started"],
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("Implemented",F{row})),"Run", IF(F{row}="In Progress","Walk","Crawl")))',
            },
            {
                "id": "CA-08",
                "topic": "Shared Container / K8s Cluster Allocation",
                "question": "How are shared Kubernetes clusters (EKS, AKS, GKE) and network transit costs apportioned?",
                "metric_type": "Choice: [Proportional to CPU/RAM / Even Split / Central IT absorbs / Not Allocated]",
                "guidance": "Crawl: Central IT absorbs | Walk: Even split | Run: Kubecost/OpenCost pod request attribution.",
                "target_field": "domains.cost_allocation_and_metadata.shared_cost_allocation_model",
                "maturity_field": None,
                "choices": ["Proportional to CPU/RAM", "Even Split", "Central IT Absorbs", "Not Allocated"],
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("Proportional",F{row})),"Run", IF(ISNUMBER(SEARCH("Even",F{row})),"Walk","Crawl")))',
            },
        ],
    },
    {
        "tab_id": "budgeting",
        "title": "Budgeting & Forecasting",
        "tab_color": "0D9488",
        "banner": "INFORM PHASE: BUDGETING, FORECASTING & ANOMALY DETECTION",
        "phase": "Inform",
        "items": [
            {
                "id": "BF-01",
                "topic": "Forecast Update Cadence",
                "question": "How frequently are cloud cost forecasts updated?",
                "metric_type": "Choice: [Daily / Weekly / Monthly Rolling / Quarterly / Annual Static]",
                "guidance": "Crawl: Annual spreadsheet | Walk: Quarterly refresh | Run: Monthly rolling dynamic forecast.",
                "target_field": "domains.budgeting_and_forecasting.forecasting_cadence",
                "maturity_field": "domains.budgeting_and_forecasting.maturity",
                "choices": ["Daily", "Weekly", "Monthly Rolling", "Quarterly Refresh", "Annual Static"],
                "maturity_formula": '=IF(F{row}="","", IF(OR(F{row}="Daily",F{row}="Weekly",F{row}="Monthly Rolling"),"Run", IF(F{row}="Quarterly Refresh","Walk","Crawl")))',
            },
            {
                "id": "BF-02",
                "topic": "Forecast Planning Horizon",
                "question": "What is the forward planning horizon for cost forecasts?",
                "metric_type": "Planning Horizon [e.g. 3 Months / 6 Months / 12 Months Rolling]",
                "guidance": "Industry standard: 12-month rolling forecast integrated with engineering roadmaps.",
                "target_field": "domains.budgeting_and_forecasting.forecast_horizon",
                "maturity_field": None,
                "choices": ["3 Months", "6 Months", "12 Months Rolling", "24 Months"],
                "maturity_formula": '=IF(F{row}="","", IF(OR(F{row}="12 Months Rolling",F{row}="24 Months"),"Run", IF(F{row}="6 Months","Walk","Crawl")))',
            },
            {
                "id": "BF-03",
                "topic": "Forecast-to-Actual Variance Rate (%)",
                "question": "On average, what is your historical variance percentage between forecasted cloud spend and actual invoices?",
                "metric_type": "Variance (%) [e.g. 8%]",
                "guidance": "Crawl: >20% variance | Walk: 10%-15% variance | Run: <5% variance.",
                "target_field": "domains.budgeting_and_forecasting.historical_variance_percentage",
                "maturity_field": None,
                "maturity_formula": _pct_lower_formula(5, 15),
            },
            {
                "id": "BF-04",
                "topic": "Variance Review Trigger Threshold (%)",
                "question": "What percentage variance deviation triggers formal investigation by finance and engineering leads?",
                "metric_type": "Percentage (%) [e.g. 10%]",
                "guidance": "Best practice: 8%-10% budget overrun threshold for formal post-mortem review.",
                "target_field": "domains.budgeting_and_forecasting.variance_threshold_percentage",
                "maturity_field": None,
                "choices": ["5%", "8%", "10%", "15%", "20%"],
                "maturity_formula": '=IF(F{row}="","", IF(OR(F{row}="5%",F{row}="8%",F{row}="10%"),"Run", IF(F{row}="15%","Walk","Crawl")))',
            },
            {
                "id": "BF-05",
                "topic": "Budget Alerting Mechanisms & Tiers",
                "question": "What budget alert tiers are active (e.g. 50%, 80%, 100% of actual budget, 100% of forecasted)?",
                "metric_type": "Alert Thresholds [e.g. 80% & 100% actual, 110% forecast]",
                "guidance": "AWS Budgets / Azure Cost Alerts / GCP Budgets linked with Slack/Teams webhooks.",
                "target_field": "domains.budgeting_and_forecasting.budget_alerting_mechanisms",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "BF-06",
                "topic": "Automated ML Anomaly Detection Deployment",
                "question": "Are automated machine learning cost anomaly monitors deployed in your cloud environments?",
                "metric_type": "Choice: [AWS Cost Anomaly / Azure Anomaly / GCP Pub-Sub / Third-Party / None]",
                "guidance": "Crawl: None | Walk: Enabled on 1 provider | Run: Multi-cloud real-time ML anomaly detection.",
                "target_field": "domains.budgeting_and_forecasting.anomaly_detection_status",
                "maturity_field": None,
                "choices": ["AWS Cost Anomaly", "Azure Cost Anomaly", "GCP Billing Alerts", "Third-Party ML Tool", "None"],
                "maturity_formula": '=IF(F{row}="","", IF(F{row}="None","Crawl", IF(F{row}="GCP Billing Alerts","Walk","Run")))',
            },
            {
                "id": "BF-07",
                "topic": "Anomaly Alert Triage SLA",
                "question": "What is the average response time from anomaly detection trigger to engineering investigation?",
                "metric_type": "Choice: [<4 Hours / Same Day (<8h) / 24-48 Hours / Best Effort / No SLA]",
                "guidance": "Crawl: Days or ignored | Walk: 24-48 hours | Run: <4 hours automated PagerDuty/Slack triage.",
                "target_field": "domains.budgeting_and_forecasting.anomaly_triage_sla",
                "maturity_field": None,
                "choices": ["<4 Hours", "Same Day (<8h)", "24-48 Hours", "Best Effort", "No SLA"],
                "maturity_formula": '=IF(F{row}="","", IF(F{row}="<4 Hours","Run", IF(OR(F{row}="Same Day (<8h)",F{row}="24-48 Hours"),"Walk","Crawl")))',
            },
        ],
    },
    {
        "tab_id": "rate_optimization",
        "title": "Rate Optimization",
        "tab_color": "4F46E5",
        "banner": "OPTIMIZE PHASE: RATE OPTIMIZATION & COMMITMENT PORTFOLIO",
        "phase": "Optimize",
        "items": [
            {
                "id": "RO-01",
                "topic": "Current Compute Commitment Coverage (%)",
                "question": "What percentage of steady-state baseline compute and DB workloads is covered by commitments (Savings Plans, RIs, CUDs)?",
                "metric_type": "Percentage (%) [e.g. 75%]",
                "guidance": "Crawl: <40% | Walk: 60%-75% | Run: 75%-85% covered by commitments.",
                "target_field": "domains.rate_optimization.commitment_coverage_percentage",
                "maturity_field": "domains.rate_optimization.maturity",
                "maturity_formula": _pct_formula(60, 75),
            },
            {
                "id": "RO-02",
                "topic": "Target Commitment Coverage Goal (%)",
                "question": "What is your organizational target for compute commitment coverage?",
                "metric_type": "Percentage (%) [e.g. 80%]",
                "guidance": "Standard FinOps benchmark is 75%-85% coverage to eliminate on-demand price exposure.",
                "target_field": "domains.rate_optimization.target_commitment_coverage",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "RO-03",
                "topic": "Commitment Utilization Efficiency Rate (%)",
                "question": "What is your average commitment utilization rate (how much of what you purchased gets used)?",
                "metric_type": "Percentage (%) [e.g. 96%]",
                "guidance": "Crawl: <90% (wasteful over-commitment) | Walk: 90%-95% | Run: >=95% utilization.",
                "target_field": "domains.rate_optimization.commitment_utilization_percentage",
                "maturity_field": None,
                "maturity_formula": _pct_formula(90, 95),
            },
            {
                "id": "RO-04",
                "topic": "Term Commitment Duration Mix (1-Yr vs. 3-Yr)",
                "question": "What proportion of your commitments are 1-Year terms vs. 3-Year terms?",
                "metric_type": "Ratio (%) [e.g. 60% 1-Year / 40% 3-Year]",
                "guidance": "Layered strategy: 3-Year No-Upfront for baseline core, 1-Year flexible for variable tranches.",
                "target_field": "domains.rate_optimization.commitment_portfolio_mix",
                "maturity_field": None,
                "choices": ["Layered 3-Yr/1-Yr Mix", "1-Year Only (100%)", "3-Year Only (100%)", "No Commitments"],
                "maturity_formula": '=IF(F{row}="","", IF(F{row}="Layered 3-Yr/1-Yr Mix","Run", IF(OR(F{row}="1-Year Only (100%)",F{row}="3-Year Only (100%)"),"Walk","Crawl")))',
            },
            {
                "id": "RO-05",
                "topic": "Commitment Payment Option Mix",
                "question": "What upfront payment option do you primarily use for commitments?",
                "metric_type": "Choice: [All Upfront / Partial Upfront / No Upfront]",
                "guidance": "Most enterprises favor No-Upfront or Partial-Upfront to optimize capital allocation.",
                "target_field": "domains.rate_optimization.payment_option_mix",
                "maturity_field": None,
                "choices": ["No Upfront (100%)", "Partial Upfront", "All Upfront", "Mixed Upfront Strategy"],
                "maturity_formula": '=IF(F{row}="","", IF(OR(F{row}="Partial Upfront",F{row}="Mixed Upfront Strategy"),"Run", IF(F{row}="No Upfront (100%)","Walk","Crawl")))',
            },
            {
                "id": "RO-06",
                "topic": "Licensing Optimization (AHB / BYOL)",
                "question": "Do you utilize Azure Hybrid Benefit (AHB) or AWS BYOL for Windows Server and SQL Server licenses?",
                "metric_type": "Choice: [Yes, Fully / Partially (25-50%) / No, paying on-demand / Non-Windows]",
                "guidance": "AHB eliminates Windows/SQL license markups on cloud VMs, saving 40%-85%.",
                "target_field": "domains.rate_optimization.licensing_optimization",
                "maturity_field": None,
                "choices": ["Yes - Fully Utilized (>80%)", "Partially Utilized (25-50%)", "No - Paying On-Demand", "Not Applicable"],
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("Fully",F{row})),"Run", IF(ISNUMBER(SEARCH("Partially",F{row})),"Walk", IF(F{row}="Not Applicable","N/A","Crawl"))))',
            },
            {
                "id": "RO-07",
                "topic": "Spot / Preemptible Workload Adoption Rate (%)",
                "question": "What percentage of stateless, batch, CI/CD, or container worker nodes run on Spot / Preemptible VMs?",
                "metric_type": "Percentage (%) [e.g. 15%]",
                "guidance": "Crawl: 0% | Walk: 10%-25% | Run: >30% of eligible fault-tolerant workloads on Spot.",
                "target_field": "domains.rate_optimization.spot_preemptible_adoption",
                "maturity_field": None,
                "maturity_formula": _pct_formula(10, 30),
            },
            {
                "id": "RO-08",
                "topic": "Commitment Centralization Model",
                "question": "Are commitments purchased centrally by FinOps/Cloud CoE or decentralized across individual product teams?",
                "metric_type": "Choice: [Centralized FinOps / Shared Platform / Decentralized per Team]",
                "guidance": "Centralized purchasing pools risk, eliminates silos, and achieves higher blended utilization.",
                "target_field": "domains.rate_optimization.purchasing_model",
                "maturity_field": None,
                "choices": ["Centralized FinOps CoE", "Shared Platform Team", "Decentralized per Product Team", "Finance Only"],
                "maturity_formula": '=IF(F{row}="","", IF(F{row}="Centralized FinOps CoE","Run", IF(F{row}="Shared Platform Team","Walk","Crawl")))',
            },
        ],
    },
    {
        "tab_id": "workload_optimization",
        "title": "Workload Optimization",
        "tab_color": "D97706",
        "banner": "OPTIMIZE PHASE: WORKLOAD OPTIMIZATION & WASTE RECLAMATION",
        "phase": "Optimize",
        "items": [
            {
                "id": "WO-01",
                "topic": "Average Production CPU Utilization (%)",
                "question": "What is the average CPU utilization across your production compute fleet (EC2, Azure VMs, Compute Engine)?",
                "metric_type": "Percentage (%) [e.g. 18%]",
                "guidance": "Crawl: <10% (over-provisioned) | Walk: 15%-30% | Run: 35%-60% with dynamic autoscaling.",
                "target_field": "domains.workload_optimization.average_cpu_utilization",
                "maturity_field": None,
                "maturity_formula": _pct_formula(15, 35),
            },
            {
                "id": "WO-02",
                "topic": "Compute Rightsizing Cadence & Reviews",
                "question": "How frequently are compute and memory rightsizing reviews executed?",
                "metric_type": "Choice: [Continuous / Bi-Weekly Sprints / Monthly / Quarterly / Ad-hoc]",
                "guidance": "Crawl: Ad-hoc when bills spike | Walk: Monthly reviews | Run: Bi-weekly sprint backlog integration.",
                "target_field": "domains.workload_optimization.compute_rightsizing_cadence",
                "maturity_field": "domains.workload_optimization.maturity",
                "choices": ["Continuous (Sprint Backlog)", "Bi-Weekly Sprints", "Monthly Reviews", "Quarterly Sweeps", "Ad-Hoc / Reactive"],
                "maturity_formula": '=IF(F{row}="","", IF(OR(F{row}="Continuous (Sprint Backlog)",F{row}="Bi-Weekly Sprints"),"Run", IF(F{row}="Monthly Reviews","Walk","Crawl")))',
            },
            {
                "id": "WO-03",
                "topic": "Rightsizing Discovery Tools Deployed",
                "question": "Which rightsizing engines or tools are actively used to identify oversized instances?",
                "metric_type": "List of Tools [e.g. AWS Compute Optimizer, Azure Advisor, GCP Recommender]",
                "guidance": "Native cloud recommender engines evaluate 14-day memory and CPU telemetry.",
                "target_field": "domains.workload_optimization.rightsizing_tools",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "WO-04",
                "topic": "Rightsizing Implementation Rate (%)",
                "question": "What percentage of surfaced rightsizing recommendations are actually applied by engineering teams?",
                "metric_type": "Percentage (%) [e.g. 35%]",
                "guidance": "Crawl: <15% applied | Walk: 30%-50% applied | Run: >70% applied within 30 days.",
                "target_field": "domains.workload_optimization.rightsizing_action_rate",
                "maturity_field": None,
                "maturity_formula": _pct_formula(30, 70),
            },
            {
                "id": "WO-05",
                "topic": "Unattached Block Storage Disks Count",
                "question": "Approximately how many unattached block storage volumes (AWS EBS, Azure Managed Disks, GCP PDs) currently exist?",
                "metric_type": "Count of Disks [e.g. 25 unattached disks]",
                "guidance": "Unattached disks generate 100% waste; target is 0 unattached disks older than 7 days.",
                "target_field": "domains.workload_optimization.unattached_disk_count",
                "maturity_field": None,
                "maturity_formula": '=IF(F{row}="","", IF(OR(F{row}=0,F{row}="0"),"Run", IF(ISNUMBER(SEARCH("0",F{row})),"Walk","Crawl")))',
            },
            {
                "id": "WO-06",
                "topic": "Monthly Orphaned Storage & Snapshot Waste ($ USD)",
                "question": "What is the estimated monthly cost of unattached storage volumes, orphaned snapshots, and unused Elastic IPs?",
                "metric_type": "Currency ($/month) [e.g. $4,500/mo]",
                "guidance": "Immediate quick-win cleanup potential; usually 3%-7% of monthly cloud storage spend.",
                "target_field": "domains.workload_optimization.idle_and_orphaned_resource_cleanup",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "WO-07",
                "topic": "Legacy Storage (EBS gp2 to gp3) Migration %",
                "question": "What percentage of your AWS EBS block storage still runs on legacy gp2 rather than upgraded gp3?",
                "metric_type": "Percentage (%) [e.g. 40% on gp2]",
                "guidance": "Migrating EBS gp2 to gp3 delivers an instant 20% cost reduction with better baseline performance.",
                "target_field": "domains.workload_optimization.legacy_gp2_percentage",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "WO-08",
                "topic": "Non-Production Instance Scheduling Rate (%)",
                "question": "What percentage of non-production (Dev, Test, QA) instances are scheduled to automatically stop nights and weekends?",
                "metric_type": "Percentage (%) [e.g. 50%]",
                "guidance": "Crawl: 0% (running 24/7) | Walk: 30%-60% | Run: >80% scheduled off (saves 65% on non-prod).",
                "target_field": "domains.workload_optimization.non_prod_environment_scheduling",
                "maturity_field": None,
                "choices": ["Automated Off (Nights & Weekends)", "Manual / Partial Scheduling", "No Scheduling (Runs 24/7)"],
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("Automated",F{row})),"Run", IF(ISNUMBER(SEARCH("Manual",F{row})),"Walk","Crawl")))',
            },
            {
                "id": "WO-09",
                "topic": "Object Storage Automated Lifecycle Tiering %",
                "question": "What percentage of cloud object storage (S3, Azure Blob, GCS) is governed by automated lifecycle rules or Intelligent-Tiering?",
                "metric_type": "Percentage (%) [e.g. 60%]",
                "guidance": "Crawl: 0% standard storage | Walk: 30%-60% tiering | Run: >80% automated lifecycle transitions.",
                "target_field": "domains.workload_optimization.storage_lifecycle_policies",
                "maturity_field": None,
                "choices": ["Automated Lifecycle Rules (>80%)", "Intelligent-Tiering Active", "Partial Lifecycle Rules (<50%)", "Standard Storage Only"],
                "maturity_formula": '=IF(F{row}="","", IF(OR(ISNUMBER(SEARCH("Automated",F{row})),ISNUMBER(SEARCH("Intelligent",F{row}))),"Run", IF(ISNUMBER(SEARCH("Partial",F{row})),"Walk","Crawl")))',
            },
        ],
    },
    {
        "tab_id": "unit_economics",
        "title": "Unit Economics",
        "tab_color": "059669",
        "banner": "INFORM / RUN PHASE: UNIT ECONOMICS, BUSINESS KPIS & COGS",
        "phase": "Inform",
        "items": [
            {
                "id": "UE-01",
                "topic": "Primary Business Output Metric Name",
                "question": "What is your primary unit of business output (e.g. Orders, Active Users, Transactions, API Calls)?",
                "metric_type": "Metric Name [e.g. Cost per completed order]",
                "guidance": "FinOps Foundation Run level: maps infrastructure costs directly to business scaling units.",
                "target_field": "domains.unit_economics_and_kpis.primary_unit_metrics",
                "maturity_field": "domains.unit_economics_and_kpis.maturity",
                "maturity_formula": '="N/A"',
            },
            {
                "id": "UE-02",
                "topic": "Monthly Business Output Volume",
                "question": "What is the typical monthly volume of that primary business metric?",
                "metric_type": "Volume Number [e.g. 1,500,000 orders/month]",
                "guidance": "Used as the denominator to calculate unit infrastructure cost.",
                "target_field": "domains.unit_economics_and_kpis.primary_metric_volume",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "UE-03",
                "topic": "Current Cloud Cost per Business Unit ($ USD / Unit)",
                "question": "What is your current estimated cloud infrastructure cost per business unit?",
                "metric_type": "Unit Cost ($) [e.g. $0.065 per order]",
                "guidance": "Calculated as: (Monthly Allocated Cloud Spend) / (Monthly Output Volume).",
                "target_field": "domains.unit_economics_and_kpis.cost_per_unit",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "UE-04",
                "topic": "Target Cloud Cost per Unit Goal ($ USD)",
                "question": "What is your target unit cost goal for the upcoming 12 months?",
                "metric_type": "Target Unit Cost ($) [e.g. $0.050 per order]",
                "guidance": "Demonstrates operational leverage as application volume scales.",
                "target_field": "domains.unit_economics_and_kpis.target_cost_per_unit",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "UE-05",
                "topic": "Cloud Spend as a Percentage of Revenue (%)",
                "question": "Approximately what percentage of company top-line revenue is spent on cloud infrastructure?",
                "metric_type": "Percentage (%) [e.g. 4.5% of ARR]",
                "guidance": "SaaS industry benchmark: typically 3% to 7% of ARR depending on compute intensity.",
                "target_field": "domains.unit_economics_and_kpis.business_value_metrics",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "UE-06",
                "topic": "COGS Gross Margin Attribution Rate (%)",
                "question": "Is cloud spend classified as Cost of Goods Sold (COGS) on financial statements, and is it attributed to product lines?",
                "metric_type": "Choice: [Fully Attributed to COGS (>80%) / Partially (40-80%) / Lumped in OpEx R&D]",
                "guidance": "Directly impacts company gross margin calculations presented to executive leadership and investors.",
                "target_field": "domains.unit_economics_and_kpis.gross_margin_correlation",
                "maturity_field": None,
                "choices": ["Fully Attributed to COGS (>80%)", "Partially Attributed (40-80%)", "Lumped in OpEx R&D", "Not Attributed"],
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("Fully",F{row})),"Run", IF(ISNUMBER(SEARCH("Partially",F{row})),"Walk","Crawl")))',
            },
            {
                "id": "UE-07",
                "topic": "Unit Economics Telemetry Cadence",
                "question": "How frequently are unit economic cost metrics refreshed and reported to business leaders?",
                "metric_type": "Choice: [Automated Daily / Monthly / Quarterly / Not Tracked]",
                "guidance": "Crawl: Not tracked | Walk: Monthly spreadsheet | Run: Automated daily dashboard in BI tools.",
                "target_field": "domains.unit_economics_and_kpis.unit_economic_tracking_maturity",
                "maturity_field": None,
                "choices": ["Automated Daily Dashboard", "Weekly Reporting", "Monthly Spreadsheet", "Quarterly Review", "Not Tracked"],
                "maturity_formula": '=IF(F{row}="","", IF(OR(F{row}="Automated Daily Dashboard",F{row}="Weekly Reporting"),"Run", IF(F{row}="Monthly Spreadsheet","Walk","Crawl")))',
            },
        ],
    },
    {
        "tab_id": "governance",
        "title": "Governance & Culture",
        "tab_color": "7C3AED",
        "banner": "OPERATE PHASE: ORGANIZATIONAL GOVERNANCE & FINOPS CULTURE",
        "phase": "Operate",
        "items": [
            {
                "id": "GC-01",
                "topic": "FinOps Team Operating Model",
                "question": "What operating model governs your FinOps practice?",
                "metric_type": "Choice: [Dedicated Central CoE / Federated Hub-and-Spoke / Part-Time Cloud Ops / Finance Only]",
                "guidance": "FinOps Foundation best practice: Centralized CoE for strategy/rates with decentralized engineering execution.",
                "target_field": "domains.organizational_governance_and_culture.finops_operating_model",
                "maturity_field": "domains.organizational_governance_and_culture.maturity",
                "choices": ["Dedicated Central FinOps CoE", "Federated Hub-and-Spoke", "Part-Time Cloud Ops", "Finance-Only Silo", "None"],
                "maturity_formula": '=IF(F{row}="","", IF(F{row}="Dedicated Central FinOps CoE","Run", IF(OR(F{row}="Federated Hub-and-Spoke",F{row}="Part-Time Cloud Ops"),"Walk","Crawl")))',
            },
            {
                "id": "GC-02",
                "topic": "Dedicated FinOps FTE Headcount",
                "question": "How many full-time equivalent (FTE) staff members are dedicated to cloud financial management?",
                "metric_type": "Headcount (FTEs) [e.g. 2 FTEs]",
                "guidance": "Enterprises with >$10M annual spend typically employ 2 to 5 dedicated FinOps practitioners.",
                "target_field": "domains.organizational_governance_and_culture.finops_fte_count",
                "maturity_field": None,
                "maturity_formula": '="N/A"',
            },
            {
                "id": "GC-03",
                "topic": "FinOps Certified Practitioners (FOCP) Count",
                "question": "How many team members hold FinOps Foundation certifications (e.g. FinOps Certified Practitioner - FOCP)?",
                "metric_type": "Certified Count [e.g. 4 certified]",
                "guidance": "Crawl: 0 | Walk: 1-3 practitioners | Run: >5 certified across engineering and finance.",
                "target_field": "domains.organizational_governance_and_culture.enablement_and_training",
                "maturity_field": None,
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("5",F{row})),"Run", IF(OR(ISNUMBER(SEARCH("1",F{row})),ISNUMBER(SEARCH("2",F{row})),ISNUMBER(SEARCH("3",F{row})),ISNUMBER(SEARCH("4",F{row}))),"Walk","Crawl")))',
            },
            {
                "id": "GC-04",
                "topic": "Shift-Left Cost Estimation in CI/CD",
                "question": "Do developers receive automated cost estimations in pull requests before deploying infrastructure (e.g. Infracost)?",
                "metric_type": "Choice: [Automated PR Comments (Infracost) / Planned / No Visibility]",
                "guidance": "Enables engineers to view monthly cost deltas before merging infrastructure code.",
                "target_field": "domains.organizational_governance_and_culture.shift_left_tools",
                "maturity_field": None,
                "choices": ["Automated PR Comments (Infracost)", "Planned for CI/CD", "Manual Ad-Hoc Check", "No Pre-Deployment Visibility"],
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("Infracost",F{row})),"Run", IF(F{row}="Planned for CI/CD","Walk","Crawl")))',
            },
            {
                "id": "GC-05",
                "topic": "Pull Request Cost Gating Adoption Rate (%)",
                "question": "What percentage of infrastructure-as-code pull requests undergo automated cost checks?",
                "metric_type": "Percentage (%) [e.g. 80%]",
                "guidance": "Crawl: 0% | Walk: 25%-60% | Run: >=80% of IaC PRs displaying automated cost diffs.",
                "target_field": "domains.organizational_governance_and_culture.shift_left_cost_visibility",
                "maturity_field": None,
                "maturity_formula": _pct_formula(25, 80),
            },
            {
                "id": "GC-06",
                "topic": "Automated Policy Guardrails Deployed",
                "question": "Which automated preventative guardrails are deployed to block expensive or non-compliant resource provisioning?",
                "metric_type": "List / Tooling [e.g. AWS SCPs, Azure Policies, GCP Org Policies]",
                "guidance": "Preventative policies restrict oversized instance types, unauthorized regions, and unapproved tiers.",
                "target_field": "domains.organizational_governance_and_culture.cloud_policy_guardrails",
                "maturity_field": None,
                "choices": ["Preventative Deny (SCPs/Azure Policy)", "IaC Pre-Commit Linters", "Detective Alerts Only", "Basic IAM (No Guardrails)"],
                "maturity_formula": '=IF(F{row}="","", IF(ISNUMBER(SEARCH("Preventative",F{row})),"Run", IF(ISNUMBER(SEARCH("IaC",F{row})),"Walk","Crawl")))',
            },
            {
                "id": "GC-07",
                "topic": "Cross-Functional Review Cadence",
                "question": "How frequently do Engineering, Finance, and Product leadership meet for formal cloud cost reviews?",
                "metric_type": "Choice: [Weekly Standup / Bi-Weekly / Monthly Formal Review / Quarterly / Ad-hoc]",
                "guidance": "Industry standard: Monthly formal FinOps steering review with weekly operational standups.",
                "target_field": "domains.organizational_governance_and_culture.cross_functional_alignment",
                "maturity_field": None,
                "choices": ["Weekly Standup", "Bi-Weekly Sprints", "Monthly Steering Committee", "Quarterly Review", "Ad-Hoc / Never"],
                "maturity_formula": '=IF(F{row}="","", IF(OR(F{row}="Weekly Standup",F{row}="Bi-Weekly Sprints"),"Run", IF(F{row}="Monthly Steering Committee","Walk","Crawl")))',
            },
            {
                "id": "GC-08",
                "topic": "Executive FinOps Champion / Sponsor",
                "question": "Which executive role formally sponsors and champions your FinOps practice?",
                "metric_type": "Executive Role [e.g. CFO, CTO, VP Cloud Platform, VP Engineering]",
                "guidance": "Executive sponsorship ensures cross-functional alignment and accountability.",
                "target_field": "domains.organizational_governance_and_culture.executive_sponsor",
                "maturity_field": None,
                "choices": ["Chief Technology Officer (CTO)", "Chief Financial Officer (CFO)", "VP of Cloud / Platform", "Head of Infrastructure", "No Executive Sponsor"],
                "maturity_formula": '=IF(F{row}="","", IF(F{row}="No Executive Sponsor","Crawl", IF(OR(F{row}="Chief Technology Officer (CTO)",F{row}="Chief Financial Officer (CFO)"),"Run","Walk")))',
            },
        ],
    },
]


def _create_scorecard_tab(wb: openpyxl.Workbook, data: Optional[Dict[str, Any]] = None) -> None:
    """Builds an interactive Assessment & Maturity Scorecard tab that grades answers,
    calculates maturity scores via formulas, and highlights what is good, what is bad,
    and what needs improvement across all domains.
    """
    ws = wb.create_sheet(title="Maturity Scorecard & Grading")
    ws.views.sheetView[0].showGridLines = True
    ws.sheet_properties.tabColor = "B45309"

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="E0E6ED")
    font_sec_title = Font(name="Arial", size=11, bold=True, color="1B365D")
    font_table_hdr = Font(name="Arial", size=9, bold=True, color="FFFFFF")
    font_bold = Font(name="Arial", size=9, bold=True)
    font_regular = Font(name="Arial", size=9)
    font_small_gray = Font(name="Arial", size=8, color="64748B")
    font_kpi_val = Font(name="Arial", size=15, bold=True, color="1E3A8A")
    font_kpi_lbl = Font(name="Arial", size=8, bold=True, color="475569")

    thin_border_side = Side(style="thin", color="D1D5DB")
    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)

    navy_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    dark_slate_fill = PatternFill(start_color="2C4D75", end_color="2C4D75", fill_type="solid")
    light_slate_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    amber_header_fill = PatternFill(start_color="B45309", end_color="B45309", fill_type="solid")

    green_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    yellow_fill = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
    red_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")

    # Banner Rows
    ws.merge_cells("A1:I1")
    ws["A1"] = "FINOPS MATURITY ASSESSMENT SCORECARD & GAP ANALYSIS"
    ws["A1"].font = font_banner
    ws["A1"].fill = navy_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    ws.merge_cells("A2:I2")
    ws["A2"] = "Dynamic Evaluation Engine | Grades domain answers against FinOps Foundation benchmarks and highlights strengths, gaps, and improvements."
    ws["A2"].font = font_subbanner
    ws["A2"].fill = navy_fill
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # KPI Summary Cards (Rows 4 to 6)
    ws.row_dimensions[4].height = 18
    ws.row_dimensions[5].height = 28
    ws.row_dimensions[6].height = 18

    # Card 1: OVERALL MATURITY (A4:B6)
    ws.merge_cells("A4:B4")
    ws["A4"] = "OVERALL FINOPS MATURITY"
    ws["A4"].font = font_kpi_lbl
    ws["A4"].fill = light_slate_fill
    ws["A4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("A5:B5")
    ws["A5"] = '=IF(C5>=2.5, "RUN", IF(C5>=1.6, "WALK", "CRAWL"))'
    ws["A5"].font = font_kpi_val
    ws["A5"].fill = light_slate_fill
    ws["A5"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("A6:B6")
    ws["A6"] = "Calculated Domain Average"
    ws["A6"].font = font_small_gray
    ws["A6"].fill = light_slate_fill
    ws["A6"].alignment = Alignment(horizontal="center", vertical="center")

    # Card 2: COMPOSITE MATURITY SCORE (C4:D6)
    ws.merge_cells("C4:D4")
    ws["C4"] = "COMPOSITE SCORE (1.0 - 3.0)"
    ws["C4"].font = font_kpi_lbl
    ws["C4"].fill = light_slate_fill
    ws["C4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("C5:D5")
    ws["C5"] = "=ROUND(AVERAGE(E14:E19), 2)"
    ws["C5"].font = font_kpi_val
    ws["C5"].fill = light_slate_fill
    ws["C5"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("C6:D6")
    ws["C6"] = "1=Crawl | 2=Walk | 3=Run"
    ws["C6"].font = font_small_gray
    ws["C6"].fill = light_slate_fill
    ws["C6"].alignment = Alignment(horizontal="center", vertical="center")

    # Card 3: EFFICIENCY & HEALTH STATUS (E4:F6)
    ws.merge_cells("E4:F4")
    ws["E4"] = "OVERALL HEALTH & EFFICIENCY"
    ws["E4"].font = font_kpi_lbl
    ws["E4"].fill = light_slate_fill
    ws["E4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("E5:F5")
    ws["E5"] = '=IF(C5>=2.5, "GOOD (Optimized)", IF(C5>=1.6, "SATISFACTORY (Progressing)", "NEEDS IMPROVEMENT"))'
    ws["E5"].font = Font(name="Arial", size=10, bold=True, color="1E3A8A")
    ws["E5"].fill = light_slate_fill
    ws["E5"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("E6:F6")
    ws["E6"] = "Benchmarked to Tier-1 Enterprises"
    ws["E6"].font = font_small_gray
    ws["E6"].fill = light_slate_fill
    ws["E6"].alignment = Alignment(horizontal="center", vertical="center")

    # Card 4: SAVINGS POTENTIAL (G4:I6)
    ws.merge_cells("G4:I4")
    ws["G4"] = "RECAPTURE SAVINGS POTENTIAL"
    ws["G4"].font = font_kpi_lbl
    ws["G4"].fill = light_slate_fill
    ws["G4"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("G5:I5")
    ws["G5"] = '=IF(C5<1.6, "20% - 30% Savings Potential", IF(C5<2.5, "12% - 20% Optimization", "5% - 10% Continuous Gain"))'
    ws["G5"].font = Font(name="Arial", size=10, bold=True, color="059669")
    ws["G5"].fill = light_slate_fill
    ws["G5"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("G6:I6")
    ws["G6"] = "From Commitment, Storage & Scheduling Waste"
    ws["G6"].font = font_small_gray
    ws["G6"].fill = light_slate_fill
    ws["G6"].alignment = Alignment(horizontal="center", vertical="center")

    # Apply borders to cards
    for r in range(4, 7):
        for c in range(1, 10):
            ws.cell(row=r, column=c).border = cell_border

    # Section 1 Header: Domain Capabilities
    ws.row_dimensions[8].height = 10
    ws.merge_cells("A9:I9")
    ws["A9"] = "1. DOMAIN CAPABILITY SCORECARD & MATURITY GRADING"
    ws["A9"].font = font_sec_title
    ws.row_dimensions[9].height = 22

    ws.merge_cells("A10:I10")
    ws["A10"] = "Evaluates each of the 6 core FinOps capabilities against answers entered in the domain tabs. Review current ratings, scores, and specific areas that are Good vs Needs Work."
    ws["A10"].font = font_small_gray
    ws.row_dimensions[10].height = 18

    # Table Headers (Row 13)
    scorecard_headers = [
        ("ID", 10),
        ("FinOps Capability Domain", 30),
        ("Phase", 12),
        ("Assessed Maturity", 18),
        ("Score (1-3)", 12),
        ("Target Level", 16),
        ("Grading / Status", 26),
        ("Key Strengths (What is Good)", 44),
        ("Areas for Improvement (What is Bad / Needs Work)", 48),
    ]

    header_row = 13
    ws.row_dimensions[header_row].height = 26
    for c_idx, (hdr_text, width) in enumerate(scorecard_headers, start=1):
        cell = ws.cell(row=header_row, column=c_idx, value=hdr_text)
        cell.font = font_table_hdr
        cell.fill = dark_slate_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = cell_border
        col_letter = get_column_letter(c_idx)
        ws.column_dimensions[col_letter].width = width

    domain_specs = [
        {
            "id": "CAP-001",
            "name": "Cost Allocation & Metadata",
            "phase": "Inform",
            "tab": "Cost Allocation",
            "cell": "G5",
            "good": "Consolidated billing hierarchy active; mandatory cost allocation tag keys defined in policy.",
            "bad": "Tagging not enforced in CI/CD or cloud policies; unallocated spend treated as central IT dump.",
        },
        {
            "id": "CAP-002",
            "name": "Budgeting & Forecasting",
            "phase": "Inform",
            "tab": "Budgeting & Forecasting",
            "cell": "G5",
            "good": "Automated budget billing threshold alerts active at 80% and 100% of budgeted threshold.",
            "bad": "Quarterly/annual static forecasts; lack of multi-cloud automated ML anomaly alerting (<4h SLA).",
        },
        {
            "id": "CAP-003",
            "name": "Rate Optimization",
            "phase": "Optimize",
            "tab": "Rate Optimization",
            "cell": "G5",
            "good": "Centralized purchasing model pools commitment risk; commitment utilization rate exceeds 90%.",
            "bad": "Commitment coverage below 75%; unexploited Azure Hybrid Benefit (AHB) & Spot instance adoption.",
        },
        {
            "id": "CAP-004",
            "name": "Workload Optimization",
            "phase": "Optimize",
            "tab": "Workload Optimization",
            "cell": "G6",
            "good": "Native recommender engines active (AWS Compute Optimizer, Azure Advisor, GCP Recommender).",
            "bad": "Dozens of unattached disks and aged snapshots accumulating waste; non-prod VMs running 24/7.",
        },
        {
            "id": "CAP-005",
            "name": "Unit Economics & KPIs",
            "phase": "Inform / Run",
            "tab": "Unit Economics",
            "cell": "G5",
            "good": "Primary business output metrics identified (cost per order, user, or transaction).",
            "bad": "Unit metrics tracked ad-hoc; cloud spend not yet attributed to COGS or company gross margins.",
        },
        {
            "id": "CAP-006",
            "name": "Governance & Culture",
            "phase": "Operate",
            "tab": "Governance & Culture",
            "cell": "G5",
            "good": "Executive awareness of cloud costs; regular cross-functional leadership cost syncs.",
            "bad": "Engineers lack pull request cost visibility (Infracost); zero team members hold FinOps FOCP certification.",
        },
    ]

    start_row = 14
    for idx, spec in enumerate(domain_specs, start=start_row):
        ws.row_dimensions[idx].height = 38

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

        ref_cell = f"'{spec['tab']}'!{spec['cell']}"
        formula_mat = f'=IF({ref_cell}<>"", {ref_cell}, "Crawl")'
        c4 = ws.cell(row=idx, column=4, value=formula_mat)
        c4.font = font_bold
        c4.alignment = Alignment(horizontal="center", vertical="center")
        c4.border = cell_border

        formula_score = f'=IF(D{idx}="Run", 3, IF(D{idx}="Walk", 2, IF(D{idx}="Crawl", 1, "")))'
        c5 = ws.cell(row=idx, column=5, value=formula_score)
        c5.font = font_bold
        c5.alignment = Alignment(horizontal="center", vertical="center")
        c5.border = cell_border

        formula_target = f'=IF(D{idx}="Run", "Run (Maintain)", IF(D{idx}="Walk", "Run", IF(D{idx}="Crawl", "Walk", "N/A")))'
        c6 = ws.cell(row=idx, column=6, value=formula_target)
        c6.font = font_regular
        c6.alignment = Alignment(horizontal="center", vertical="center")
        c6.border = cell_border

        formula_grade = f'=IF(E{idx}=3, "GOOD (Best Practice)", IF(E{idx}=2, "NEEDS WORK (Progressing)", IF(E{idx}=1, "CRITICAL GAP (Urgent Action)", "NOT ASSESSED")))'
        c7 = ws.cell(row=idx, column=7, value=formula_grade)
        c7.font = font_bold
        c7.alignment = Alignment(horizontal="center", vertical="center")
        c7.border = cell_border

        c8 = ws.cell(row=idx, column=8, value=spec["good"])
        c8.font = font_regular
        c8.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c8.border = cell_border

        c9 = ws.cell(row=idx, column=9, value=spec["bad"])
        c9.font = font_regular
        c9.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        c9.border = cell_border

    # Summary Row 20
    summary_row = 20
    ws.row_dimensions[summary_row].height = 26
    ws.merge_cells(f"A{summary_row}:C{summary_row}")
    c_tot_lbl = ws.cell(row=summary_row, column=1, value="OVERALL COMPOSITE MATURITY & SCORE")
    c_tot_lbl.font = font_bold
    c_tot_lbl.fill = amber_header_fill
    c_tot_lbl.alignment = Alignment(horizontal="center", vertical="center")

    c_tot_mat = ws.cell(row=summary_row, column=4, value='=IF(E20>=2.5, "RUN", IF(E20>=1.6, "WALK", "CRAWL"))')
    c_tot_mat.font = font_bold
    c_tot_mat.fill = amber_header_fill
    c_tot_mat.alignment = Alignment(horizontal="center", vertical="center")

    c_tot_score = ws.cell(row=summary_row, column=5, value="=ROUND(AVERAGE(E14:E19), 2)")
    c_tot_score.font = font_bold
    c_tot_score.fill = amber_header_fill
    c_tot_score.alignment = Alignment(horizontal="center", vertical="center")

    c_tot_tgt = ws.cell(row=summary_row, column=6, value="Walk -> Run")
    c_tot_tgt.font = font_bold
    c_tot_tgt.fill = amber_header_fill
    c_tot_tgt.alignment = Alignment(horizontal="center", vertical="center")

    c_tot_stat = ws.cell(row=summary_row, column=7, value='=IF(E20>=2.5, "OPTIMIZED", IF(E20>=1.6, "PROGRESSING", "ACTION REQUIRED"))')
    c_tot_stat.font = font_bold
    c_tot_stat.fill = amber_header_fill
    c_tot_stat.alignment = Alignment(horizontal="center", vertical="center")

    c_tot_good = ws.cell(row=summary_row, column=8, value="Consolidated billing, core tags defined, baseline alerting in place.")
    c_tot_good.font = font_bold
    c_tot_good.fill = amber_header_fill
    c_tot_good.alignment = Alignment(horizontal="left", vertical="center")

    c_tot_bad = ws.cell(row=summary_row, column=9, value="Automate tag guardrails, increase commitment coverage to 80%, schedule non-prod.")
    c_tot_bad.font = font_bold
    c_tot_bad.fill = amber_header_fill
    c_tot_bad.alignment = Alignment(horizontal="left", vertical="center")

    for col_c in range(1, 10):
        ws.cell(row=summary_row, column=col_c).border = cell_border

    # Dropdown validation for scorecard maturity overrides and target levels
    dv_scorecard_mat = DataValidation(
        type="list",
        formula1='"Crawl,Walk,Run,N/A"',
        allow_blank=True,
    )
    dv_scorecard_mat.error = "Please select Crawl, Walk, Run, or N/A"
    dv_scorecard_mat.errorTitle = "Invalid Maturity Level"
    dv_scorecard_mat.prompt = "Select maturity level (or leave default formula)"
    dv_scorecard_mat.promptTitle = "Maturity Level"
    ws.add_data_validation(dv_scorecard_mat)
    dv_scorecard_mat.add("D14:D19")

    dv_scorecard_tgt = DataValidation(
        type="list",
        formula1='"Walk,Run,Run (Maintain),N/A"',
        allow_blank=True,
    )
    dv_scorecard_tgt.error = "Please select Walk, Run, Run (Maintain), or N/A"
    dv_scorecard_tgt.errorTitle = "Invalid Target Level"
    dv_scorecard_tgt.prompt = "Select target maturity level"
    dv_scorecard_tgt.promptTitle = "Target Level"
    ws.add_data_validation(dv_scorecard_tgt)
    dv_scorecard_tgt.add("F14:F19")

    # Conditional formatting for Scorecard Column D and Column G
    _apply_maturity_conditional_formatting(ws, "D14:D19")

    ws.conditional_formatting.add(
        "G14:G19",
        CellIsRule(operator="equal", formula=['"GOOD (Best Practice)"'], fill=green_fill, font=Font(name="Arial", size=9, bold=True, color="166534")),
    )
    ws.conditional_formatting.add(
        "G14:G19",
        CellIsRule(operator="equal", formula=['"NEEDS WORK (Progressing)"'], fill=yellow_fill, font=Font(name="Arial", size=9, bold=True, color="92400E")),
    )
    ws.conditional_formatting.add(
        "G14:G19",
        CellIsRule(operator="equal", formula=['"CRITICAL GAP (Urgent Action)"'], fill=red_fill, font=Font(name="Arial", size=9, bold=True, color="991B1B")),
    )

    # Section 2: Detailed Rubric & Evaluation Reference
    ws.row_dimensions[22].height = 12
    ws.merge_cells("A23:I23")
    ws["A23"] = "2. DETAILED FINOPS RUBRIC: WHAT IS GOOD, NEEDS IMPROVEMENT, AND CRITICAL GAP"
    ws["A23"].font = font_sec_title
    ws.row_dimensions[23].height = 22

    rubric_headers = [
        ("ID", 10),
        ("Domain", 24),
        ("Phase", 12),
        ("CRITICAL GAP (Score 1 - Crawl)", 38),
        ("NEEDS IMPROVEMENT (Score 2 - Walk)", 40),
        ("GOOD / BEST PRACTICE (Score 3 - Run)", 42),
        ("Priority Action to Advance", 38),
    ]

    r_hdr_row = 24
    ws.row_dimensions[r_hdr_row].height = 24
    for c_i, (h_text, _) in enumerate(rubric_headers, start=1):
        cell = ws.cell(row=r_hdr_row, column=c_i, value=h_text)
        cell.font = font_table_hdr
        cell.fill = dark_slate_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    rubric_specs = [
        (
            "CAP-001",
            "Cost Allocation",
            "Inform",
            "<50% directly allocated; untracked IT cost dumping; tags defined only in wiki; no hierarchy segregation.",
            "50%-80% allocated; tagging policy with partial CI/CD linter; shared costs split evenly; manual account mapping.",
            ">80% directly allocated; >=90% tagging compliance; preventative deny policies (SCPs/Azure Policy); FOCUS 1.0; pod attribution.",
            "Deploy tag-on-create Azure Policy / AWS SCP deny rules & enable FOCUS 1.0 billing exports.",
        ),
        (
            "CAP-002",
            "Budgeting & Forecasting",
            "Inform",
            "Annual static spreadsheet; variance >20%; reactive discovery when invoices arrive; no anomaly detection.",
            "Quarterly forecast refresh; variance 10%-15%; static cloud budget alerts at 80% & 100%; manual anomaly reviews.",
            "Monthly rolling dynamic forecast; variance <5%; real-time ML anomaly detection (<4h SLA); automated Slack/PagerDuty webhooks.",
            "Enable AWS Cost Anomaly Detection / Azure Cost Anomaly alerts with automated Slack webhooks.",
        ),
        (
            "CAP-003",
            "Rate Optimization",
            "Optimize",
            "<40% commitment coverage; steady-state compute on on-demand; no Azure Hybrid Benefit; decentralized siloed buying.",
            "50%-75% commitment coverage; 1-year plans only; AHB partially applied; centralized purchasing model.",
            "75%-85% compute commitment coverage; >=95% utilization; layered 3-Yr/1-Yr mix; AHB fully exploited; Spot on worker pools.",
            "Execute baseline 3-Year commitment purchases and activate Azure Hybrid Benefit for Windows/SQL.",
        ),
        (
            "CAP-004",
            "Workload Optimization",
            "Optimize",
            "Average CPU <10%; dozens of unattached disks; orphaned snapshots older than 180 days; non-prod running 24/7.",
            "Average CPU 15%-30%; monthly rightsizing sweeps; manual non-prod shutdown scripts; standard object storage.",
            "Dynamic autoscaling (35%-60% CPU); bi-weekly sprint rightsizing; 0 unattached disks; >80% non-prod automated off; S3 Intelligent-Tiering.",
            "Implement automated non-prod off-hours scheduler and automated unattached disk deletion pipeline.",
        ),
        (
            "CAP-005",
            "Unit Economics & KPIs",
            "Inform / Run",
            "Cloud spend not correlated with business volume; unit metrics not tracked; lumped in general IT overhead OpEx.",
            "Primary unit metric calculated manually in monthly spreadsheet; informal COGS margin modeling.",
            "Automated daily unit cost telemetry (e.g. Cost per Order); direct COGS attribution on financial statements; executive KPI dashboard.",
            "Define primary business metric volume telemetry and build automated Looker/PowerBI unit cost report.",
        ),
        (
            "CAP-006",
            "Governance & Culture",
            "Operate",
            "Finance-only silo; engineers have zero cost visibility in PRs; no guardrails; zero certified practitioners.",
            "Part-time FinOps ops responsibilities; quarterly cost syncs; basic IAM guardrails; 1-2 FOCP certified.",
            "Chartered cross-functional FinOps CoE; shift-left Infracost comments in PRs; automated policy guardrails; >=5 FOCP certified.",
            "Embed Infracost in GitHub Actions / GitLab CI and establish monthly cross-functional FinOps reviews.",
        ),
    ]

    for r_idx, (r_id, r_dom, r_ph, r_crawl, r_walk, r_run, r_act) in enumerate(rubric_specs, start=25):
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


def _get_nested_val(data: Dict[str, Any], path: Optional[str]) -> str:
    """Helper to safely retrieve a nested dict string value by dot-notation path."""
    if not path or not isinstance(data, dict):
        return ""
    parts = path.split(".")
    curr: Any = data
    for part in parts:
        if isinstance(curr, dict) and part in curr:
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
    for i, part in enumerate(parts[:-1]):
        if part not in curr or not isinstance(curr[part], dict):
            curr[part] = {}
        curr = curr[part]
    curr[parts[-1]] = val


def export_finops_assessment_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
) -> str:
    """Exports a multi-tab structured question/answer spreadsheet (.xlsx) for the FinOps assessment.

    Splits each capability domain and phase into its own dedicated tab with granular,
    quantifiably measured questions.

    If `data` is empty or None, it exports a blank questionnaire with clear spaces
    for stakeholders to input answers. If `data` is provided, it populates existing
    answers into the questionnaire.

    Returns the absolute path to the generated .xlsx file.
    """
    if data is None:
        # Check if an existing assessment baseline exists in output_dir
        data = load_master_finops_json()

    if not output_path:
        output_path = paths.output_path("finops_assessment_questionnaire.xlsx")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    wb = openpyxl.Workbook()
    # Remove default sheet created by openpyxl
    default_sheet = wb.active

    # Shared styling constants
    dark_slate_fill = PatternFill(start_color="2C4D75", end_color="2C4D75", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")

    font_banner = Font(name="Arial", size=13, bold=True, color="FFFFFF")
    font_subbanner = Font(name="Arial", size=9, italic=True, color="E0E6ED")
    font_header = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    font_data = Font(name="Arial", size=9)
    font_guidance = Font(name="Arial", size=8, italic=True, color="4B5563")
    font_input = Font(name="Arial", size=9, bold=True, color="1E3A8A")

    thin_border_side = Side(style="thin", color="D1D5DB")
    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    thick_input_side = Side(style="medium", color="3B82F6")
    input_border = Border(left=thick_input_side, right=thick_input_side, top=thin_border_side, bottom=thin_border_side)

    headers = [
        ("ID", 10),
        ("Capability Topic", 28),
        ("Granular Measurable Question", 52),
        ("Unit / Measurement Type", 32),
        ("Benchmark Guidance (AWS / Azure / GCP)", 42),
        ("Client Metric / Value (Fill In)", 46),
        ("Current Maturity (Crawl/Walk/Run)", 20),
        ("Target Field Path", 32),
    ]

    # Iterate through all defined domain tabs
    for tab_def in QUESTIONNAIRE_TABS:
        ws = wb.create_sheet(title=tab_def["title"])
        ws.views.sheetView[0].showGridLines = True
        ws.sheet_properties.tabColor = tab_def["tab_color"]

        banner_fill = PatternFill(start_color=tab_def["tab_color"], end_color=tab_def["tab_color"], fill_type="solid")

        # Banner Rows
        ws.merge_cells("A1:H1")
        ws["A1"] = tab_def["banner"]
        ws["A1"].font = font_banner
        ws["A1"].fill = banner_fill
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 26

        ws.merge_cells("A2:H2")
        ws["A2"] = (
            f"FinOps Foundation Lifecycle Phase: {tab_def['phase']} | "
            "Complete Column F ('Client Metric / Value') and Column G ('Current Maturity Level')."
        )
        ws["A2"].font = font_subbanner
        ws["A2"].fill = banner_fill
        ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[2].height = 20

        # Column Headers
        header_row = 4
        ws.row_dimensions[header_row].height = 26
        for col_idx, (header_text, width) in enumerate(headers, start=1):
            cell = ws.cell(row=header_row, column=col_idx, value=header_text)
            cell.font = font_header
            cell.fill = dark_slate_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = cell_border
            col_letter = get_column_letter(col_idx)
            ws.column_dimensions[col_letter].width = width

        # Data Rows
        start_row = 5
        end_row = len(tab_def["items"]) + start_row - 1

        # Dropdown validation for Column G (Maturity: Crawl, Walk, Run, N/A)
        dv_mat = DataValidation(
            type="list",
            formula1='"Crawl,Walk,Run,N/A"',
            allow_blank=True,
        )
        dv_mat.error = "Please select Crawl, Walk, Run, or N/A"
        dv_mat.errorTitle = "Invalid Maturity"
        dv_mat.prompt = "Select maturity rating (Crawl, Walk, Run, or N/A)"
        dv_mat.promptTitle = "Maturity Level"
        ws.add_data_validation(dv_mat)
        dv_mat.add(f"G{start_row}:G{end_row}")

        # Add Red / Amber / Green / Gray conditional formatting to Column G
        _apply_maturity_conditional_formatting(ws, f"G{start_row}:G{end_row}")

        for idx, item in enumerate(tab_def["items"], start=start_row):
            target_path = item["target_field"]
            maturity_path = item.get("maturity_field")

            existing_val = _get_nested_val(data, target_path)
            existing_maturity = _get_nested_val(data, maturity_path) if maturity_path else ""

            # Dropdown validation for Column F if fixed choices are defined
            if item.get("choices"):
                choices_str = ",".join(item["choices"])
                dv_choice = DataValidation(
                    type="list",
                    formula1=f'"{choices_str}"',
                    allow_blank=True,
                )
                dv_choice.error = "Please select an option from the dropdown list"
                dv_choice.errorTitle = "Invalid Option"
                dv_choice.prompt = "Select an option from the list"
                dv_choice.promptTitle = "Select Option"
                ws.add_data_validation(dv_choice)
                dv_choice.add(f"F{idx}")

            ws.row_dimensions[idx].height = 40

            # Cell 1: ID
            c1 = ws.cell(row=idx, column=1, value=item["id"])
            c1.font = font_data
            c1.alignment = Alignment(horizontal="center", vertical="center")
            c1.border = cell_border

            # Cell 2: Topic
            c2 = ws.cell(row=idx, column=2, value=item["topic"])
            c2.font = font_data
            c2.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c2.border = cell_border

            # Cell 3: Granular Question
            c3 = ws.cell(row=idx, column=3, value=item["question"])
            c3.font = font_data
            c3.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c3.border = cell_border

            # Cell 4: Metric Unit / Type
            c4 = ws.cell(row=idx, column=4, value=item["metric_type"])
            c4.font = font_data
            c4.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c4.border = cell_border

            # Cell 5: Guidance
            c5 = ws.cell(row=idx, column=5, value=item["guidance"])
            c5.font = font_guidance
            c5.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c5.border = cell_border

            # Cell 6: Client Input
            c6 = ws.cell(row=idx, column=6, value=existing_val)
            c6.font = font_input
            c6.fill = input_fill
            c6.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c6.border = input_border

            # Cell 7: Maturity (Autopopulate formula based on benchmark guidance)
            formula_template = item.get("maturity_formula", '="N/A"')
            cell_formula = formula_template.format(row=idx) if "{row}" in formula_template else formula_template
            c7 = ws.cell(row=idx, column=7, value=cell_formula)
            c7.font = font_input
            c7.fill = input_fill
            c7.alignment = Alignment(horizontal="center", vertical="center")
            c7.border = input_border

            # Cell 8: Technical path
            c8 = ws.cell(row=idx, column=8, value=target_path)
            c8.font = font_guidance
            c8.alignment = Alignment(horizontal="left", vertical="center")
            c8.border = cell_border

    # Assessment & Maturity Scorecard Tab
    _create_scorecard_tab(wb, data)

    # Instructions Tab
    ws_ref = wb.create_sheet(title="Instructions & Framework")
    ws_ref.views.sheetView[0].showGridLines = True
    ws_ref.sheet_properties.tabColor = "475569"

    navy_header_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    ws_ref["A1"] = "FINOPS QUESTIONNAIRE REFERENCE GUIDE & BENCHMARKS"
    ws_ref["A1"].font = font_banner
    ws_ref["A1"].fill = navy_header_fill
    ws_ref.merge_cells("A1:C1")
    ws_ref.row_dimensions[1].height = 26

    instructions = [
        ("", ""),
        ("1. Multi-Tab Organization", "Each FinOps capability domain is isolated into its own tab above (Cost Allocation, Budgeting, Rate Optimization, Workload Optimization, Unit Economics, Governance). Complete Column F ('Client Metric / Value') and optionally Column G ('Current Maturity Level')."),
        ("2. Measurable Metrics", "Questions have been broken down into specific quantifiable parameters (percentages, dollar amounts, counts, cadences, and tool mechanisms) to allow precise calibration of your FinOps maturity and financial simulation."),
        ("3. FinOps Phases", "- INFORM (Understand spend, allocate costs, forecast, unit economics)\n- OPTIMIZE (Rate optimization, commitments, workload waste elimination)\n- OPERATE (FinOps CoE governance, shift-left pull request costing, continuous culture)"),
        ("4. Maturity Scale", "- CRAWL: Ad-hoc, reactive, partial tagging, low commitment coverage (<40%), manual waste discovery.\n- WALK: Defined policies, automated alerting, >=75% commitments, regular scheduled rightsizing.\n- RUN: Proactive, FOCUS 1.0 multi-cloud normalization, unit economics (COGS), automated guardrails."),
        ("5. Automated Import", "Save this workbook and provide it to the FinOps agentic pipeline (via chat, CLI, or directory upload). The pipeline automatically ingests all answers across all tabs, updates finops_data.json, runs financial simulations, and generates the ISO Word report."),
    ]

    ws_ref.column_dimensions["A"].width = 25
    ws_ref.column_dimensions["B"].width = 95
    for r_idx, (title_text, desc_text) in enumerate(instructions, start=2):
        c_title = ws_ref.cell(row=r_idx, column=1, value=title_text)
        c_title.font = Font(name="Arial", size=10, bold=True, color="1B365D")
        c_title.alignment = Alignment(vertical="top")

        c_desc = ws_ref.cell(row=r_idx, column=2, value=desc_text)
        c_desc.font = Font(name="Arial", size=9)
        c_desc.alignment = Alignment(vertical="top", wrap_text=True)
        ws_ref.row_dimensions[r_idx].height = 42 if "\n" in desc_text else 22

    # Remove openpyxl's default initial blank sheet
    if default_sheet in wb.worksheets and len(wb.worksheets) > 1:
        wb.remove(default_sheet)

    wb.save(output_path)
    logger.info("Exported multi-tab FinOps questionnaire to %s", output_path)
    return os.path.abspath(output_path)


def import_finops_assessment_spreadsheet(
    file_path: Optional[str] = None,
    persist: bool = True,
) -> Dict[str, Any]:
    """Imports a completed question/answer spreadsheet (.xlsx) across all domain tabs
    and updates or populates the FinOps assessment JSON state.

    Supports both multi-tab and single-tab questionnaires. Extracts answers from
    Column F ('Client Metric / Value') and Column G ('Current Maturity') mapped via
    Column H ('Target Field Path').

    Returns:
        Dict containing:
          - 'status': 'SUCCESS' or 'ERROR'
          - 'extracted_fields_count': int
          - 'tabs_scanned': list of scanned tab titles
          - 'data': populated FinOps assessment dict
          - 'validation': result of validate_finops_json
          - 'file_path': absolute path to imported spreadsheet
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

    # Load baseline template or existing JSON
    current_data = load_master_finops_json()
    extracted_count = 0
    tabs_scanned: List[str] = []

    for ws in wb.worksheets:
        # Skip instruction/reference sheet and scorecard tab from direct Q/A scanning
        if any(term in ws.title.lower() for term in ("instruction", "framework", "reference", "scorecard", "grading")):
            continue

        tabs_scanned.append(ws.title)

        # Scan rows starting at row 5
        for row in range(5, ws.max_row + 1):
            target_path_cell = ws.cell(row=row, column=8).value
            answer_cell = ws.cell(row=row, column=6).value
            maturity_cell = ws.cell(row=row, column=7).value

            target_path = str(target_path_cell).strip() if target_path_cell else ""
            answer = str(answer_cell).strip() if answer_cell is not None else ""
            maturity = str(maturity_cell).strip() if maturity_cell is not None else ""

            if target_path and answer:
                _set_nested_val(current_data, target_path, answer)
                extracted_count += 1

            # Check if a maturity score/level was set on the domain's primary capability question
            domain_maturity_targets = {
                "domains.cost_allocation_and_metadata.allocation_percentage": "cost_allocation_and_metadata",
                "domains.budgeting_and_forecasting.forecasting_cadence": "budgeting_and_forecasting",
                "domains.rate_optimization.commitment_coverage_percentage": "rate_optimization",
                "domains.workload_optimization.compute_rightsizing_cadence": "workload_optimization",
                "domains.unit_economics_and_kpis.primary_unit_metrics": "unit_economics_and_kpis",
                "domains.organizational_governance_and_culture.finops_operating_model": "organizational_governance_and_culture",
            }

            if target_path in domain_maturity_targets:
                domain_key = domain_maturity_targets[target_path]
                if maturity and maturity in ("Crawl", "Walk", "Run"):
                    current_data["domains"][domain_key]["maturity"] = maturity
                    extracted_count += 1
                elif (not maturity or maturity.startswith("=")) and answer:
                    ans_lower = answer.lower()
                    inferred = "Walk"
                    if any(w in ans_lower for w in ("80%", "85%", "90%", "95%", "daily", "continuous", "sprint")):
                        inferred = "Run"
                    elif any(w in ans_lower for w in ("crawl", "<40%", "annual", "adhoc", "ad-hoc")):
                        inferred = "Crawl"
                    current_data["domains"][domain_key]["maturity"] = inferred
                    extracted_count += 1

    # Synthesize key summary fields if granular parameters were populated
    domains = current_data.get("domains", {})

    # 1. Cost Allocation synthesis
    ca = domains.get("cost_allocation_and_metadata", {})
    if not ca.get("allocation_percentage") and ca.get("tagging_compliance_percentage"):
        ca["allocation_percentage"] = f"{ca['tagging_compliance_percentage']} allocated / tagged"
    if not ca.get("tagging_policy_status") and ca.get("enforcement_mechanism"):
        ca["tagging_policy_status"] = f"Enforced via {ca['enforcement_mechanism']}"

    # 2. Rate Optimization synthesis
    ro = domains.get("rate_optimization", {})
    if not ro.get("commitment_coverage_percentage") and ro.get("target_commitment_coverage"):
        ro["commitment_coverage_percentage"] = ro["target_commitment_coverage"]

    # 3. Workload Optimization synthesis
    wo = domains.get("workload_optimization", {})
    if not wo.get("idle_and_orphaned_resource_cleanup") and wo.get("unattached_disk_count"):
        wo["idle_and_orphaned_resource_cleanup"] = f"{wo['unattached_disk_count']} unattached disks identified"
    if not wo.get("compute_rightsizing_cadence") and wo.get("rightsizing_tools"):
        wo["compute_rightsizing_cadence"] = f"Continuous reviews via {wo['rightsizing_tools']}"

    # 4. Compute composite maturity score and update maturity matrix
    level_scores = {"Crawl": 1, "Walk": 2, "Run": 3}
    scores = []
    for d_key, d_val in domains.items():
        mat = d_val.get("maturity", "Crawl")
        if mat in level_scores:
            scores.append(level_scores[mat])

    if scores:
        avg_score = round(sum(scores) / len(scores), 2)
        exec_summary = current_data.setdefault("executive_summary", {})
        exec_summary["maturity_score"] = avg_score
        if avg_score >= 2.5:
            exec_summary["overall_maturity"] = "Run"
        elif avg_score >= 1.6:
            exec_summary["overall_maturity"] = "Walk"
        else:
            exec_summary["overall_maturity"] = "Crawl"

    matrix_map = {
        "cost_allocation_and_metadata": "CAP-001",
        "budgeting_and_forecasting": "CAP-002",
        "rate_optimization": "CAP-003",
        "workload_optimization": "CAP-004",
        "unit_economics_and_kpis": "CAP-005",
        "organizational_governance_and_culture": "CAP-006",
    }
    for m in current_data.get("maturity_matrix", []):
        cid = m.get("capability_id")
        for d_key, mapped_cid in matrix_map.items():
            if cid == mapped_cid:
                d_mat = domains.get(d_key, {}).get("maturity", "Crawl")
                m["current_level"] = d_mat
                m["score"] = level_scores.get(d_mat, 1)

    # Validate populated JSON
    val_res = validate_finops_json(current_data)

    if persist:
        persist_final_finops_json(current_data)
        logger.info("Persisted imported spreadsheet data to finops_data.json")

    return {
        "status": "SUCCESS",
        "message": f"Successfully extracted {extracted_count} fields across {len(tabs_scanned)} tabs from {file_path}.",
        "extracted_fields_count": extracted_count,
        "tabs_scanned": tabs_scanned,
        "is_valid": val_res.get("valid", False),
        "validation_issues": val_res.get("issues", []),
        "file_path": os.path.abspath(file_path),
        "data": current_data,
    }
