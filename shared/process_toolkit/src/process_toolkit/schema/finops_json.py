"""FinOps (Cloud Financial Management) assessment JSON persistence, structural
validation, and interview question diagnosis.

Implements the FinOps Foundation Framework best-of-breed standards across:
- Phases: Inform, Optimize, Operate
- Maturity Levels: Crawl, Walk, Run
- Core Domains:
  1. Cost Allocation & Metadata (Tagging, Account Structure, Shared Costs)
  2. Budgeting & Forecasting (Variance Analysis, Trend Detection, Threshold Alerts)
  3. Rate Optimization (Commitments: RI/Savings Plans/CUDs, Licensing, Spot)
  4. Workload Optimization (Rightsizing, Idle/Orphaned Waste, Lifecycle Policies)
  5. Unit Economics & KPIs (Cost per Customer/Transaction/Business Metric)
  6. Organizational Governance & Culture (FinOps CoE, Cross-Functional Alignment, Policy Guardrails)

Provides:
- FINOPS_TEMPLATE: One-item structural exemplar for LLM generation
- load_master_finops_json: Safe loader falling back to template
- validate_finops_json: Structural and required field validator
- diagnose_finops_missing_fields: Inspects current state and produces targeted interview questions
- persist_final_finops_json: Output writer with validation
"""

import copy
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit.assessment.guards import restored_content
from process_toolkit.assessment.views import coverage_table, rating_in_words
from process_toolkit import paths
from process_toolkit.schema.template_loader import load_template_file, validate_against_schema

logger = logging.getLogger("ProcessArchitect.FinOpsJson")

FINOPS_JSON_FILENAME = "finops_data.json"

FINOPS_TEMPLATE: Dict[str, Any] = {
    "schema_version": "2.0.0",
    "framework_version": "FinOps Framework 2026",
    "focus_version": "FOCUS 1.1",
    "assessment_metadata": {
        "assessor": "",
        "assessment_date": "",
        "scope": "",
        "tool_version": "2.0.0",
    },
    "scopes": [],
    "capability_weights": {},
    "capabilities": [],
    "lens_assessments": [],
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
        "primary_cloud_providers": [],
        "scope": "",
    },
    "executive_summary": {
        "overall_maturity": "",
        "maturity_score": None,
        "target_maturity_score": None,
        "industry_benchmark_score": None,
        "annual_cloud_spend_estimate": "",
        "annual_cloud_spend_usd": None,
        "currency": "",
        "monthly_cloud_spend": "",
        "provider_distribution": "",
        "estimated_savings_percentage": "",
        "estimated_savings_pct_min": None,
        "estimated_savings_pct_max": None,
        "estimated_savings_usd_min": None,
        "estimated_savings_usd_max": None,
        "key_strengths": [],
        "critical_gaps": [],
        "executive_takeaway": "",
        "top_10_priority_actions": [],
    },
    "domains": {
        "cost_allocation_and_metadata": {
            "tagging_policy_status": "",
            "tagging_compliance_percentage": "",
            "enforcement_mechanism": "",
            "allocation_percentage": "",
            "unallocated_spend_treatment": "",
            "account_subscription_structure": "",
            "focus_specification_alignment": "",
            "shared_cost_allocation_model": "",
            "billing_data_normalization": "",
            "tbm_and_tagging_alignment": "",
            "tbm_product_pnl_mapping": "",
            "non_taggable_cost_handling": "",
            "reseller_billing_access": "",
            "billing_data_granularity": "",
            "reseller_cmsp_control": "",
            "billing_data_latency": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "budgeting_and_forecasting": {
            "forecasting_cadence": "",
            "forecast_driver_inputs": "",
            "forecast_horizon": "",
            "historical_variance_percentage": "",
            "budget_alerting_mechanisms": "",
            "budget_governance_controls": "",
            "anomaly_detection_status": "",
            "anomaly_resolution_sla_hours": "",
            "variance_threshold_percentage": "",
            "trend_and_seasonality_analysis": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "rate_optimization": {
            "commitment_coverage_percentage": "",
            "target_commitment_coverage": "",
            "commitment_utilization_percentage": "",
            "commitment_portfolio_mix": "",
            "commitment_laddering_policy": "",
            "licensing_optimization": "",
            "saas_spend_allocation": "",
            "saas_license_reclamation": "",
            "enterprise_commit_drawdown": "",
            "marketplace_spend_governance": "",
            "commitment_ownership_and_contract_model": "",
            "spot_preemptible_adoption": "",
            "contractual_commitment_guardrails": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "workload_optimization": {
            "compute_rightsizing_cadence": "",
            "average_cpu_utilization": "",
            "idle_and_orphaned_resource_cleanup": "",
            "unattached_disks_count": "",
            "non_prod_environment_scheduling": "",
            "non_prod_scheduling_percentage": "",
            "modern_storage_volume_percentage": "",
            "storage_lifecycle_policies": "",
            "autoscaling_adoption": "",
            "cost_to_optimize_roi_governance": "",
            "architecture_modernization": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "unit_economics_and_kpis": {
            "primary_unit_metrics": "",
            "additional_unit_metrics": "",
            "unit_economic_tracking_maturity": "",
            "cost_metrics_governance_and_usage": "",
            "unit_cost_trend": "",
            "business_value_metrics": "",
            "gross_margin_correlation": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "organizational_governance_and_culture": {
            "finops_operating_model": "",
            "dedicated_finops_function_status": "",
            "dedicated_finops_headcount": "",
            "focp_certified_engineers_count": "",
            "cross_functional_alignment": "",
            "iac_cost_estimation_in_cicd": "",
            "deployment_cost_approval_model": "",
            "cloud_policy_guardrails": "",
            "service_allowlist_denylist_guardrails": "",
            "executive_reporting_cadence": "",
            "shift_left_cost_visibility": "",
            "enablement_and_training": "",
            "infosec_tool_vetting_status": "",
            "ocm_and_federated_pacing": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "network_and_data_transfer": {
            "egress_spend_percentage": "",
            "private_connectivity_status": "",
            "nat_gateway_spend_estimate": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "ai_and_data_platforms": {
            "managed_vs_self_hosted_data_services": "",
            "managed_vs_hosted_cost_governance": "",
            "ai_spend_tracking_granularity": "",
            "ai_unit_cost_metric": "",
            "lakehouse_cost_governance": "",
            "gpu_utilization_tracking": "",
            "llm_model_routing_and_token_efficiency": "",
            "maturity": "",
            "findings": "",
            "recommendations": "",
        },
        "sustainability": {
            "emissions_tracking_status": "",
            "scope_3_coverage": "",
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
FINOPS_TEMPLATE_FILE = os.path.join(TEMPLATE_DIR, "finops_assessment_template.json")


def load_finops_template() -> Dict[str, Any]:
    """Returns a fresh deep copy of the FinOps assessment template JSON,
    externalized from the template directory."""
    return load_template_file("finops_assessment_template.json", FINOPS_TEMPLATE)


def load_master_finops_json() -> Dict[str, Any]:
    """Loads finops_data.json from output_dir if present; otherwise returns FINOPS_TEMPLATE."""
    path = paths.output_path(FINOPS_JSON_FILENAME)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and data.get("document_metadata"):
                    from process_toolkit.finops.capability_fields import with_standard_capability_fields

                    return with_standard_capability_fields(data)
        except Exception as e:
            logger.warning("Could not read existing %s: %s -- falling back to template.", path, e)
    return load_finops_template()


def load_full_finops_context() -> Dict[str, Any]:
    """Alias for load_master_finops_json used by consultant and reviewer agents."""
    return load_master_finops_json()


def _restored(json_content: Any) -> Any:
    return restored_content(
        json_content,
        lambda saved: isinstance(saved.get("document_metadata"), dict) and bool({"domains", "executive_summary", "lens_assessments", "maturity_matrix"} & set(saved)),
        "FinOps",
    )


def validate_finops_json(json_content: Any) -> Dict[str, Any]:
    """Validates structural essentials of a FinOps assessment JSON document.

    Supports partial assessments cleanly: requires `document_metadata.organization_name`
    plus at least one captured assessment section, and validates types/enums/ranges
    for every field that IS populated (without forcing uncaptured domains or sections
    to be fabricated).
    """
    from process_toolkit.finops.validation import (
        get_captured_organization_name,
        has_any_captured_assessment_data,
    )

    issues = []
    try:
        json_content = _restored(json_content)
    except ValueError as exc:
        return {"valid": False, "issues": [str(exc)]}
    if not isinstance(json_content, dict):
        return {"valid": False, "issues": ["Root must be a JSON object"]}

    issues.extend(
        f"{item['location']}: {item['issue']}"
        for item in validate_against_schema(json_content, "finops_assessment_schema.json")
    )

    metadata = json_content.get("document_metadata")
    if not isinstance(metadata, dict):
        issues.append("Missing required 'document_metadata' object")
    elif not get_captured_organization_name(json_content):
        issues.append("document_metadata.organization_name is missing or empty")

    if not has_any_captured_assessment_data(json_content):
        issues.append(
            "At least one captured assessment section (executive_summary, domains, capabilities, "
            "lens_assessments, maturity_matrix, observations_and_findings, actionable_recommendations, or roadmap) must be provided"
        )

    exec_sum = json_content.get("executive_summary")
    if exec_sum is not None:
        if not isinstance(exec_sum, dict):
            issues.append("'executive_summary' must be an object")
        else:
            mat = exec_sum.get("overall_maturity")
            if mat not in (None, "") and mat not in ("Crawl", "Walk", "Run"):
                issues.append(f"executive_summary.overall_maturity must be 'Crawl', 'Walk', or 'Run', got '{mat}'")
            score = exec_sum.get("maturity_score")
            if score is not None:
                if not isinstance(score, (int, float)) or not (1.0 <= score <= 5.0):
                    issues.append(f"executive_summary.maturity_score must be between 1.0 and 5.0, got {score}")

    domains = json_content.get("domains")
    if domains is not None:
        if not isinstance(domains, dict):
            issues.append("'domains' must be an object")
        else:
            for dom, dom_obj in domains.items():
                if not isinstance(dom_obj, dict):
                    issues.append(f"domains.{dom} must be an object")
                    continue
                for mkey in ("maturity", "maturity_level"):
                    dom_mat = dom_obj.get(mkey)
                    if dom_mat not in (None, "") and dom_mat not in ("Crawl", "Walk", "Run"):
                        issues.append(f"domains.{dom}.{mkey} must be 'Crawl', 'Walk', or 'Run', got '{dom_mat}'")

    matrix = json_content.get("maturity_matrix")
    if matrix is not None and not isinstance(matrix, list):
        issues.append("'maturity_matrix' must be a list of capability evaluations")

    lens_list = json_content.get("lens_assessments")
    if lens_list is not None:
        if not isinstance(lens_list, list):
            issues.append("'lens_assessments' must be a list of 5-Lens capability assessments")
        else:
            flat_lens_keys = {
                "knowledge_current", "process_current", "metrics_current",
                "adoption_current", "automation_current",
            }
            for idx, item in enumerate(lens_list):
                if not isinstance(item, dict):
                    issues.append(f"lens_assessments[{idx}] must be an object")
                    continue
                if "lens" in item and "score" in item and not isinstance(item.get("current_lenses"), dict):
                    issues.append(
                        f"lens_assessments[{idx}] uses invalid single-lens '{{lens, score}}' shape; "
                        "omit lens_assessments unless real 5-Lens current_lenses scores (0-4) were captured"
                    )
                elif not item.get("capability") or (
                    not isinstance(item.get("current_lenses"), dict)
                    and not any(k in item for k in flat_lens_keys)
                ):
                    issues.append(
                        f"lens_assessments[{idx}] must include 'capability' and 'current_lenses' (or flat *_current lens scores)"
                    )
                else:
                    lens_keys = ("knowledge", "process", "metrics", "adoption", "automation")
                    for grp_key in ("current_lenses", "target_lenses"):
                        grp = item.get(grp_key)
                        if not isinstance(grp, dict):
                            continue
                        vals = []
                        for lk in lens_keys:
                            if lk in grp and grp[lk] is not None:
                                lv = grp[lk]
                                if not isinstance(lv, (int, float)) or isinstance(lv, bool) or not (0 <= lv <= 4):
                                    issues.append(f"lens_assessments[{idx}].{grp_key}.{lk} must be between 0 and 4, got {lv}")
                                else:
                                    vals.append(lv)
                        if vals and "total" in grp and grp["total"] is not None:
                            expected_total = sum(vals)
                            if not isinstance(grp["total"], (int, float)) or abs(grp["total"] - expected_total) > 0.01:
                                issues.append(
                                    f"lens_assessments[{idx}].{grp_key}.total is {grp['total']} but lens scores sum to {expected_total}"
                                )

    recs = json_content.get("actionable_recommendations")
    if recs is not None and not isinstance(recs, list):
        issues.append("'actionable_recommendations' must be a list of recommendations")

    roadmap = json_content.get("roadmap")
    if roadmap is not None and not isinstance(roadmap, dict):
        issues.append("'roadmap' must be an object")

    return {"valid": len(issues) == 0, "issues": issues}


def diagnose_finops_missing_fields(json_content: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Inspects an existing or partial FinOps assessment JSON state and produces
    the structured gap analysis and questions to ask the client.

    Reflects best-of-breed requirements from the FinOps Foundation Framework (2026),
    FOCUS 1.0/1.1+ specification, and multi-cloud best practices from AWS, Azure, and Google Cloud.

    Used by FinOps Consultant and Assessment Interview agents to methodically guide
    the client conversation towards populating the full target state.
    """
    if not json_content or not isinstance(json_content, dict):
        json_content = {}

    missing_areas: List[str] = []
    guided_questions: List[Dict[str, Any]] = []

    metadata = json_content.get("document_metadata") or {}
    if not metadata.get("organization_name") or not metadata.get("scope"):
        missing_areas.append("Assessment Scope & Organization")
        guided_questions.append({
            "domain": "Metadata & Scope",
            "question": (
                "What is the organization name, cloud providers used (AWS, Azure, GCP, or hybrid/multi-cloud), "
                "primary billing account structures (e.g., AWS Organizations/Payer IDs, Azure Management Groups/EA/MCA, "
                "GCP Organization & Cloud Billing Accounts), and assessment scope?"
            ),
            "target_fields": ["document_metadata.organization_name", "document_metadata.scope"],
            "rationale": "Establishes cloud footprint boundaries, billing root hierarchy, and assessor context aligned with FinOps Foundation Scope specifications.",
            "provider_best_practices": {
                "aws": "AWS Organizations consolidated billing, payer account segregation, and member account grouping by environment/lifecycle.",
                "azure": "Azure Enterprise Agreement (EA) / Microsoft Customer Agreement (MCA) enrollment hierarchy with Management Groups and subscription boundaries.",
                "gcp": "Google Cloud Resource Manager organization node, folder hierarchy (env/dept), and centralized Cloud Billing Account associations.",
                "finops_foundation": "Establish clear assessment boundaries across all IaaS, PaaS, and managed cloud SaaS services.",
            },
        })

    exec_sum = json_content.get("executive_summary") or {}
    has_typed_spend = (
        isinstance(exec_sum.get("annual_cloud_spend_usd"), (int, float))
        and not isinstance(exec_sum.get("annual_cloud_spend_usd"), bool)
        and exec_sum["annual_cloud_spend_usd"] > 0
    )
    if not exec_sum.get("annual_cloud_spend_estimate") and not has_typed_spend:
        missing_areas.append("Spend Magnitude")
        guided_questions.append({
            "domain": "Executive Overview",
            "question": (
                "What is the approximate annual or monthly cloud spend across accounts and providers, "
                "what is your target savings goal, and what are the primary cost growth drivers?"
            ),
            "target_fields": ["executive_summary.annual_cloud_spend_estimate"],
            "rationale": "Required to calibrate potential rate and workload savings percentages into concrete monetary run-rate value.",
            "provider_best_practices": {
                "aws": "Ingest AWS Cost & Usage Report (CUR 2.0) and Cost Explorer trailing 12-month run rates.",
                "azure": "Ingest Azure Cost Management export datasets and EA/MCA billing invoice summaries.",
                "gcp": "Ingest Google Cloud Billing detailed BigQuery export tables (gcp_billing_export_resource_v1).",
                "finops_foundation": "Establish baseline amortized and unblended spend to calibrate commitment ROI.",
            },
        })

    from process_toolkit.finops.validation import has_captured_value

    def _domain_is_captured(dom_obj: Dict[str, Any], primary_keys: tuple[str, ...]) -> bool:
        """Returns True if a core FinOps domain has captured evidence -- either via any
        of its canonical primary metric fields, OR via a captured maturity rating paired
        with substantive domain findings/recommendations/metrics. Returns False for
        blank template dicts."""
        if not isinstance(dom_obj, dict):
            return False
        if any(has_captured_value(dom_obj.get(k)) for k in primary_keys):
            return True
        has_maturity = has_captured_value(dom_obj.get("maturity")) or has_captured_value(dom_obj.get("maturity_level"))
        if has_maturity:
            for k, v in dom_obj.items():
                if k not in ("maturity", "maturity_level") and has_captured_value(v):
                    return True
        return False

    domains = json_content.get("domains") or {}

    # 1. Cost Allocation
    alloc = domains.get("cost_allocation_and_metadata") or {}
    if not _domain_is_captured(alloc, ("allocation_percentage", "tagging_policy_status")):
        missing_areas.append("Cost Allocation & Tagging")
        guided_questions.append({
            "domain": "Cost Allocation & Metadata",
            "question": (
                "What percentage of cloud spend is allocated back to business units/products? "
                "Do you enforce mandatory cost-allocation tags/labels across AWS (Cost Allocation Tags / AWS Tag Policies), "
                "Azure (Azure Policy tag governance), and GCP (Resource Manager label inheritance), "
                "and are billing exports aligned with the FinOps Open Cost & Usage Specification (FOCUS 1.0/1.1+)?"
            ),
            "target_fields": [
                "domains.cost_allocation_and_metadata.allocation_percentage",
                "domains.cost_allocation_and_metadata.tagging_policy_status",
            ],
            "rationale": "FinOps Foundation Inform phase: you cannot optimize or hold teams accountable for costs you cannot allocate. FOCUS 1.0/1.1+ and tag governance provide unified cross-cloud visibility.",
            "provider_best_practices": {
                "aws": "Activate User-Defined Cost Allocation Tags in Billing Console, enforce tags via AWS Organizations Tag Policies and Service Control Policies (SCPs).",
                "azure": "Enforce mandatory tags (Owner, Environment, CostCenter, ApplicationID) via Azure Policy 'deny' or 'modify' effects across Resource Groups and resources.",
                "gcp": "Define mandatory resource labels (env, cost_center, service, owner) and automate label propagation via Terraform / Resource Manager.",
                "finops_foundation": "Adopt FOCUS 1.0/1.1+ schema (ChargeCategory, ProviderName, BillingAccountId, ResourceId, EffectiveCost) for unified multi-cloud cost datasets.",
            },
        })

    # 2. Budgeting & Forecasting
    budgets = domains.get("budgeting_and_forecasting") or {}
    if not _domain_is_captured(budgets, ("forecasting_cadence", "budget_alerting_mechanisms")):
        missing_areas.append("Budgeting & Forecasting")
        guided_questions.append({
            "domain": "Budgeting & Forecasting",
            "question": (
                "How frequently are cloud cost forecasts updated, and what alerting triggers exist when spend deviates from the forecast? "
                "Do you use automated ML cost anomaly detection (AWS Cost Anomaly Detection, Azure Cost Alerts/Budgets, GCP Cloud Billing budget alerts with Pub/Sub)?"
            ),
            "target_fields": [
                "domains.budgeting_and_forecasting.forecasting_cadence",
                "domains.budgeting_and_forecasting.budget_alerting_mechanisms",
            ],
            "rationale": "Determines whether variance analysis is proactive or post-facto, identifying automated anomaly detection coverage.",
            "provider_best_practices": {
                "aws": "Configure AWS Budgets with SNS/Slack alerts at 80% actual / 100% forecasted, and enable AWS Cost Anomaly Detection monitors.",
                "azure": "Create Azure Cost Management Budgets with Action Groups, and configure scheduled automated anomaly alerts.",
                "gcp": "Set up Google Cloud Billing Budgets with threshold rules (50%, 90%, 100%) and link to Pub/Sub for automated remediation or Slack webhooks.",
                "finops_foundation": "Shift from static annual spreadsheets to dynamic rolling quarterly forecasts integrated with engineering sprint cycles.",
            },
        })

    # 3. Rate Optimization
    rate = domains.get("rate_optimization") or {}
    if not _domain_is_captured(rate, ("commitment_coverage_percentage",)):
        missing_areas.append("Rate Optimization & Commitments")
        guided_questions.append({
            "domain": "Rate Optimization",
            "question": (
                "What proportion of your baseline compute, memory, and database workloads are covered by 1-year or 3-year commitment discounts "
                "(AWS Compute & EC2 Savings Plans / RIs, Azure Savings Plans & Reserved VM Instances, GCP Flexible & Resource-based CUDs)? "
                "Do you leverage Azure Hybrid Benefit for Windows/SQL or AWS BYOL?"
            ),
            "target_fields": ["domains.rate_optimization.commitment_coverage_percentage"],
            "rationale": "FinOps Foundation Optimize phase: rate optimization delivers immediate 20-50% unit cost reductions without code refactoring or engineering friction.",
            "provider_best_practices": {
                "aws": "Target >=80% compute coverage using layered 3-Year No-Upfront Compute Savings Plans for baseline and 1-Year EC2 Savings Plans / RDS RIs for stable workloads.",
                "azure": "Target >=80% coverage using Azure Savings Plans for Compute and Reserved Virtual Machine Instances (RIs); apply Azure Hybrid Benefit (AHB) for Windows Server and SQL licenses.",
                "gcp": "Target >=80% coverage combining Flexible Committed Use Discounts (CUDs) for general compute and Resource-based CUDs for database/GKE nodes.",
                "finops_foundation": "Centralize commitment purchasing within FinOps/Cloud CoE to pool risk and prevent orphaned, underutilized commitments across decentralized teams.",
            },
        })

    # 4. Workload Optimization
    workload = domains.get("workload_optimization") or {}
    if not _domain_is_captured(workload, ("idle_and_orphaned_resource_cleanup", "compute_rightsizing_cadence")):
        missing_areas.append("Workload Optimization & Waste")
        guided_questions.append({
            "domain": "Workload Optimization",
            "question": (
                "Do you have automated routines or regular reviews to clean up orphaned storage disks (unattached AWS EBS gp2/gp3, Azure Managed Disks, GCP Persistent Disks), "
                "aged snapshots, and unattached IPs? How are rightsizing recommendations surfaced and acted upon (AWS Compute Optimizer, Azure Advisor, GCP Active Assist Recommender API), "
                "and are non-production environments automatedly scheduled off outside business hours?"
            ),
            "target_fields": [
                "domains.workload_optimization.idle_and_orphaned_resource_cleanup",
                "domains.workload_optimization.compute_rightsizing_cadence",
            ],
            "rationale": "Workload optimization targets architectural waste and rightsizing, turning engineering efficiency into recurring monthly savings.",
            "provider_best_practices": {
                "aws": "Migrate EBS gp2 to gp3 (20% savings), purge unattached volumes/Elastic IPs, schedule non-prod via AWS Instance Scheduler, and ingest AWS Compute Optimizer findings.",
                "azure": "Delete unattached Managed Disks and orphaned Public IPs, configure auto-shutdown on dev VMs, review Azure Advisor cost recommendations monthly.",
                "gcp": "Enable GCP Recommender API for unattended project/VM recommendations, migrate idle PD-SSD to PD-Standard, and automate Cloud Storage lifecycle rules (Nearline/Coldline/Archive).",
                "finops_foundation": "Automate waste detection and embed rightsizing tasks into regular engineering backlog grooming sprints.",
            },
        })

    # 5. Unit Economics & KPIs
    unit = domains.get("unit_economics_and_kpis") or {}
    if not _domain_is_captured(unit, ("primary_unit_metrics",)):
        missing_areas.append("Unit Economics & Business Value")
        guided_questions.append({
            "domain": "Unit Economics & KPIs",
            "question": (
                "Are cloud costs normalized against core business unit metrics (e.g., cost per active platform user, cost per customer order, cost per million API requests, cost per tenant)? "
                "How is cloud spend attributed directly to Gross Margin and Cost of Goods Sold (COGS)?"
            ),
            "target_fields": ["domains.unit_economics_and_kpis.primary_unit_metrics"],
            "rationale": "FinOps Foundation Run-level maturity: distinguishes healthy cloud cost expansion driven by product growth from operational inefficiency and margin dilution.",
            "provider_best_practices": {
                "aws": "Combine AWS CUR 2.0 with application telemetry in Amazon Athena / QuickSight to calculate cost per customer transaction.",
                "azure": "Export Azure Cost Management datasets to Synapse / Power BI joined with CRM/ERP business transaction volumes.",
                "gcp": "Stream BigQuery Billing Exports and Google Analytics / BigQuery transactional data into unified Looker dashboards for real-time unit economics.",
                "finops_foundation": "Establish shared KPIs linking cloud efficiency metrics (spend/order) directly to executive board-level gross margin targets.",
            },
        })

    # 6. Governance & Culture
    gov = domains.get("organizational_governance_and_culture") or {}
    if not _domain_is_captured(gov, ("finops_operating_model",)):
        missing_areas.append("Organizational Governance & Culture")
        guided_questions.append({
            "domain": "Governance & Culture",
            "question": (
                "Who owns FinOps within your organization (a dedicated FinOps Center of Excellence [FinOps CoE], decentralized cloud architects, or finance), "
                "and do developers have 'shift-left' cost visibility in pull requests (e.g. Infracost/IaC guardrails, AWS SCPs, Azure Policies, GCP Org Policies)? "
                "Are team members certified in FinOps Foundation (FOCP) best practices?"
            ),
            "target_fields": ["domains.organizational_governance_and_culture.finops_operating_model"],
            "rationale": "FinOps Foundation Operate phase: FinOps is a cultural operating model; sustainable cost efficiency requires cross-functional alignment and developer enablement.",
            "provider_best_practices": {
                "aws": "Implement preventative guardrails via AWS Service Control Policies (SCPs), enforce Infracost CLI in GitHub Actions / CodePipeline.",
                "azure": "Enforce budget and SKU guardrails via Azure Policy, integrate pull-request cost estimation, and conduct bi-weekly architectural reviews.",
                "gcp": "Deploy Google Cloud Organization Policies (e.g. restrict allowed machine types and regions), integrate cost linter in Cloud Build.",
                "finops_foundation": "Sponsor cross-functional FinOps Certified Practitioner (FOCP) certifications across engineering, finance, and product management.",
            },
        })

    total_core_areas = 8
    completed_areas = total_core_areas - len(missing_areas)
    completion_score = int((completed_areas / total_core_areas) * 100)

    # Regulated / Public-Sector Playbook Readiness Diagnostics (non-breaking additive signals)
    playbook_data = json_content.get("adoption_playbook") or {}
    gov_dom = (json_content.get("domains") or {}).get("organizational_governance_and_culture") or {}
    alloc_dom = (json_content.get("domains") or {}).get("cost_allocation_and_metadata") or {}
    rate_dom = (json_content.get("domains") or {}).get("rate_optimization") or {}
    regulated_playbook_questions: List[Dict[str, Any]] = []

    if not (playbook_data.get("data_classification") or gov_dom.get("infosec_tool_vetting_status")):
        regulated_playbook_questions.append({
            "stage": "Stage 1: Groundwork",
            "topic": "Data Classification & InfoSec Tool Vetting",
            "question": (
                "What is the data classification of your cloud billing exports, and has InfoSec / your Authorizing "
                "Official vetted which native cloud billing services (including commercial vs. sovereign regions) "
                "or 3rd-party FinOps tools are approved for use?"
            ),
            "target_fields": ["adoption_playbook.data_classification", "domains.organizational_governance_and_culture.infosec_tool_vetting_status"],
        })
    if not (playbook_data.get("reseller_or_cmsp_model") or alloc_dom.get("reseller_billing_access")):
        regulated_playbook_questions.append({
            "stage": "Stage 1: Groundwork",
            "topic": "Reseller & CMSP Billing Access / RACI",
            "question": (
                "Do you procure cloud through a Reseller or operate via a Cloud Managed Service Provider (CMSP)? "
                "If so, do you have direct, timely access to resource-level billing data (CUR/FOCUS) and a clear RACI for optimization actions?"
            ),
            "target_fields": ["adoption_playbook.reseller_or_cmsp_model", "domains.cost_allocation_and_metadata.reseller_billing_access"],
        })
    if not (playbook_data.get("contractual_commitment_constraints") or rate_dom.get("contractual_commitment_guardrails")):
        regulated_playbook_questions.append({
            "stage": "Stage 2: Socialization",
            "topic": "Contractual Commitment & Amortization Constraints",
            "question": (
                "Are there contractual or fiscal funding restrictions on purchasing 1-year or 3-year Reserved Instances / "
                "Savings Plans / CUDs (e.g., purchase timing windows or upfront cash limits), and how does Finance amortize commitments?"
            ),
            "target_fields": ["adoption_playbook.contractual_commitment_constraints", "domains.rate_optimization.contractual_commitment_guardrails"],
        })
    if not (playbook_data.get("organizational_home") or gov_dom.get("ocm_and_federated_pacing")):
        regulated_playbook_questions.append({
            "stage": "Stage 2/3: OCM & Readiness",
            "topic": "Organizational Home, Federated Pacing & Wave-1 KPIs",
            "question": (
                "Where will the FinOps function sit organizationally (CCoE, CFO, PMO, Capital Planning), how will "
                "adoption be paced across business units at differing maturity levels, and which early-adopter teams can prove quick wins?"
            ),
            "target_fields": ["adoption_playbook.organizational_home", "domains.organizational_governance_and_culture.ocm_and_federated_pacing"],
        })

    return {
        "is_complete": len(missing_areas) == 0,
        "completion_percentage": completion_score,
        "missing_areas": missing_areas,
        "guided_questions": guided_questions,
        "total_questions_remaining": len(guided_questions),
        "regulated_playbook_questions": regulated_playbook_questions,
        "coverage_table": coverage_table([(area, area not in missing_areas) for area in _CORE_AREAS]),
        **_saved_views(json_content),
    }


# In the order diagnose_finops_missing_fields asks about them.
_CORE_AREAS = (
    "Assessment Scope & Organization", "Spend Magnitude", "Cost Allocation & Tagging", "Budgeting & Forecasting",
    "Rate Optimization & Commitments", "Workload Optimization & Waste", "Unit Economics & Business Value", "Organizational Governance & Culture",
)


def _saved_views(data: Dict[str, Any]) -> Dict[str, Any]:
    from process_toolkit.finops.update import _saved_views as views

    return views(data)


def _normalize_lens_totals_inplace(data: Dict[str, Any]) -> None:
    """Ensures `current_lenses.total` and `target_lenses.total` match the exact sum
    of valid 0-4 lens scores whenever lens_assessments entries are present."""
    lens_list = data.get("lens_assessments")
    if not isinstance(lens_list, list):
        return
    lens_keys = ("knowledge", "process", "metrics", "adoption", "automation")
    for item in lens_list:
        if not isinstance(item, dict):
            continue
        for grp_key in ("current_lenses", "target_lenses"):
            grp = item.get(grp_key)
            if not isinstance(grp, dict):
                continue
            vals = [
                grp[lk] for lk in lens_keys
                if lk in grp and isinstance(grp[lk], (int, float)) and not isinstance(grp[lk], bool) and 0 <= grp[lk] <= 4
            ]
            if vals:
                total = sum(vals)
                grp["total"] = int(total) if float(total).is_integer() else round(float(total), 2)


def _load_saved_finops_json() -> Optional[Dict[str, Any]]:
    """The saved finops_data.json exactly as written, or None if there is none."""
    try:
        with open(paths.output_path(FINOPS_JSON_FILENAME), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _sync_headline_score(data: Dict[str, Any]) -> None:
    """Gives a saved overall score the value the report calculates. An agent typed 1.0 where every output showed 1.5."""
    summary = data.get("executive_summary")
    if not isinstance(summary, dict) or summary.get("maturity_score") is None:
        return
    from process_toolkit.docgen.finops_charts import resolve_finops_framework_profile

    profile = resolve_finops_framework_profile(data)
    if profile.get("has_maturity_scores"):
        summary.update(maturity_score=profile["overall_current"], overall_maturity=profile["overall_current_maturity"])


def persist_authored_finops_json(json_content: Any) -> str:
    """persist_final_finops_json for JSON an agent wrote: ratings of a new assessment are tied to its intake facts."""
    from process_toolkit.assessment.intake_facts import areas_follow_rows, authored_message, ground_new_assessment, recommendations_from_roadmap, tidy_authored_areas
    from process_toolkit.finops.source_facts import FINOPS
    from process_toolkit.finops.validation import _FINOPS_DOMAIN_ALIASES

    data = extract_valid_json(json_content) if isinstance(json_content, str) else json_content
    if not isinstance(data, dict) or not data or data.get("literal_json_path"):
        return persist_final_finops_json(json_content)
    data = copy.deepcopy(data)
    areas = {*load_finops_template()["domains"], *(alias for names in _FINOPS_DOMAIN_ALIASES.values() for alias in names)}
    tidy_authored_areas(data, "domains", areas, FINOPS.level, ("Crawl", "Walk", "Run"))
    changes = ground_new_assessment(FINOPS, data)
    areas_follow_rows(FINOPS, data)
    recommendations_from_roadmap(data)
    message = persist_final_finops_json(data)
    if not message.startswith("SUCCESS"):
        logger.warning("An authored assessment was not saved: %s", message[:600])
    return authored_message(message, changes)


def persist_final_finops_json(json_content: Any) -> str:
    """Validates and persists the final finops_data.json to the output directory.

    Capability ratings sent under other names are saved under the schema's names; new
    ones that match no framework capability, or are not a rating, are rejected."""
    if not json_content or (isinstance(json_content, dict) and len(json_content) == 0):
        logger.debug("persist_final_finops_json called with no content -- nothing to do.")
        return "INFO: No JSON content provided, so nothing has been done."

    sent = json_content
    try:
        json_content = _restored(json_content)
    except ValueError as exc:
        return f"ERROR: Nothing was saved: {exc}"
    is_restore = json_content is not sent

    if isinstance(json_content, str):
        try:
            json_content = json.loads(json_content)
        except Exception as e:
            logger.warning("persist_final_finops_json received a string that is not valid JSON: %s", e)
            return f"ERROR: Could not parse JSON content: {e}"

    if isinstance(json_content, dict):
        import copy
        json_content = copy.deepcopy(json_content)
        if isinstance(json_content.get("capability_weights"), dict):
            from process_toolkit.finops.weights import sanitize_capability_weights_block
            json_content["capability_weights"] = sanitize_capability_weights_block(json_content["capability_weights"])
        _normalize_lens_totals_inplace(json_content)
        from process_toolkit.finops.capability_fields import prepare_capabilities_for_save

        json_content, capability_issues = prepare_capabilities_for_save(json_content, _load_saved_finops_json())
        if capability_issues:
            logger.info("FinOps capability ratings rejected, nothing persisted: %s", capability_issues)
            return f"ERROR: JSON failed validation: {capability_issues}"

    validation = validate_finops_json(json_content)
    if not validation["valid"]:
        logger.info("FinOps assessment JSON failed validation, nothing persisted: %s", validation["issues"])
        return f"ERROR: JSON failed validation: {validation['issues']}"
    if not is_restore:
        _sync_headline_score(json_content)

    path = paths.output_path(FINOPS_JSON_FILENAME)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(json_content, f, indent=2, ensure_ascii=False)
        logger.info("Persisted FinOps assessment JSON to %s.", path)
        return f"SUCCESS: The file {path} was saved successfully.{rating_in_words(json_content, 5)}"
    except Exception as e:
        logger.exception("Failed to write FinOps assessment JSON to %s.", path)
        return f"ERROR: Could not save FinOps assessment JSON: {e}"


def extract_valid_json(raw: str) -> Optional[Dict[str, Any]]:
    """Brace-balanced JSON object extractor for a possibly-noisy LLM string."""
    raw = raw.strip()
    stack = []
    start_idx = None
    candidates = []
    for i, ch in enumerate(raw):
        if ch == "{":
            if not stack:
                start_idx = i
            stack.append("{")
        elif ch == "}":
            if stack:
                stack.pop()
                if not stack and start_idx is not None:
                    candidates.append(raw[start_idx:i + 1])
                    start_idx = None

    for block in sorted(candidates, key=len, reverse=True):
        try:
            return json.loads(block)
        except Exception:
            repaired = re.sub(r",\s*([\]}])", r"\1", block).replace("﻿", "")
            try:
                return json.loads(repaired)
            except Exception:
                continue
    return None
