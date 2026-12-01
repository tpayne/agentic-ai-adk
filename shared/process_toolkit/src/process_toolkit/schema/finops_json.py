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

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit import paths
from process_toolkit.schema.template_loader import load_template_file, validate_against_schema

logger = logging.getLogger("ProcessArchitect.FinOpsJson")

FINOPS_JSON_FILENAME = "finops_data.json"

FINOPS_TEMPLATE: Dict[str, Any] = {
    "schema_version": "2.0.0",
    "framework_version": "FinOps Framework 2026",
    "focus_version": "FOCUS 1.1",
    "assessment_metadata": {
        "assessor": "FinOps Principal Lead",
        "assessment_date": "2026-11-28",
        "scope": "Multi-Cloud (AWS, Azure, and Google Cloud Platform Production & Pre-Production Workloads)",
        "tool_version": "2.0.0",
    },
    "scopes": [
        "Cloud Infrastructure",
        "AI & GenAI",
        "Data Platforms & Lakehouse",
        "Cross-Cloud Network",
        "SaaS & Shared Services",
        "FinOps Practice & Culture",
    ],
    "document_metadata": {
        "document_id": "FINOPS-ASSESS-001",
        "organization_name": "Acme Global Enterprise",
        "title": "Cloud FinOps Maturity & Optimization Assessment",
        "version": "1.0",
        "status": "draft",
        "assessor": "FinOps Principal Lead",
        "assessment_date": "2026-11-28",
        "scope": "Multi-Cloud (AWS, Azure, and Google Cloud Platform Production & Pre-Production Workloads)",
    },

    "executive_summary": {
        "overall_maturity": "Crawl",
        "maturity_score": 2.2,
        "annual_cloud_spend_estimate": "$12,000,000",
        "estimated_savings_percentage": "22% - 28%",
        "key_strengths": [
            "Centralized billing consolidating master accounts across all production environments",
            "Executive awareness of growing cloud expenditures",
            "Initial deployment of AWS Budgets and Azure Cost Alerts",
        ],
        "critical_gaps": [
            "Less than 45% of cloud spend is tagged or allocated to business cost centers",
            "Compute commitment coverage sits at 35%, leaving substantial on-demand exposure across AWS, Azure, and GCP",
            "No automated non-production scheduling or orphaned storage cleanup pipelines in place",
            "Absence of unit economic metrics correlating infrastructure cost with business volume KPIs",
        ],
        "executive_takeaway": (
            "The organization is currently operating at a Crawl maturity level with emerging Walk "
            "capabilities. By formalizing tagging standards, implementing rate commitments, and establishing "
            "automated waste remediation, the organization can recapture an estimated $2.8M to $3.4M annually."
        ),
    },

    "domains": {
        "cost_allocation_and_metadata": {
            "tagging_policy_status": "Partial: Core tags defined in policy; missing automated CI/CD gating",
            "allocation_percentage": "45%",
            "unallocated_spend_treatment": "Treated as central IT overhead with no business attribution",
            "account_subscription_structure": "AWS Organizations OUs + Azure Management Groups + GCP Projects under consolidated billing",
            "provider_specific_practices": {
                "aws": "AWS Cost Allocation Tags, Cost Categories, and AWS CUR 2.0 data exports to S3",
                "azure": "Azure Policy tagging enforcement and Microsoft Cost Management scheduled exports to ADLS Gen2",
                "gcp": "Google Cloud Resource Hierarchy (Org/Folder/Project) with BigQuery detailed billing export",
            },
            "focus_specification_alignment": "Crawl - Preparing billing exports for FOCUS 1.0 schema normalization",
            "shared_cost_allocation_model": "Proportional attribution for shared EKS/GKE/AKS clusters and transit network gateways",
            "maturity": "Crawl",
            "findings": (
                "Mandatory cost-allocation tags (Environment, Owner, CostCenter, Application, Service) are defined "
                "in policy documentation but are not enforced by IaC pipelines, AWS SCPs, Azure Policies, or GCP Org Policies."
            ),
            "recommendations": (
                "Enforce tag-on-create guardrails in Terraform/Bicep and deploy automated alerts for untagged resources."
            ),
        },
        "budgeting_and_forecasting": {
            "forecasting_cadence": "Quarterly spreadsheets with static historical extrapolations",
            "budget_alerting_mechanisms": "Native cloud billing alerts configured at 80% and 100% of threshold",
            "anomaly_detection_status": "AWS Cost Anomaly Detection enabled; Azure and GCP anomaly alerts pending configuration",
            "variance_threshold_percentage": "10%",
            "trend_and_seasonality_analysis": "Manual reviews conducted by finance after monthly invoices arrive",
            "provider_specific_practices": {
                "aws": "AWS Budgets and AWS Cost Anomaly Detection with SNS notifications",
                "azure": "Microsoft Cost Management Budgets and Anomaly Alerts",
                "gcp": "Cloud Billing Budgets with Pub/Sub programmatic notifications",
            },
            "maturity": "Crawl",
            "findings": (
                "Budgets are static and fail to account for dynamic engineering releases or seasonal traffic spikes, "
                "leading to unexpected cost overruns."
            ),
            "recommendations": (
                "Implement rolling 12-month forecasts updated monthly with engineering workload roadmaps and real-time anomaly alerting."
            ),
        },
        "rate_optimization": {
            "commitment_coverage_percentage": "35%",
            "target_commitment_coverage": "75% - 85%",
            "commitment_utilization_percentage": "94%",
            "commitment_portfolio_mix": "AWS Compute Savings Plans (1-yr), Azure Reservations (VMs & SQL), GCP Flexible CUDs",
            "licensing_optimization": "Primarily on-demand licensing with unexploited Azure Hybrid Benefit (AHB) for Windows Server/SQL",
            "spot_preemptible_adoption": "Limited to experimental dev clusters; no Spot adoption on stateless worker pools",
            "provider_specific_practices": {
                "aws": "AWS Compute Savings Plans, EC2 Instance Savings Plans, and Convertible Reserved Instances",
                "azure": "Azure Savings Plans for Compute, Azure Reserved Virtual Machine Instances, and Azure Hybrid Benefit",
                "gcp": "Google Cloud Flexible (Spend-based) and Resource-based Committed Use Discounts (CUDs), plus Sustained Use Discounts",
            },
            "maturity": "Crawl",
            "findings": (
                "Predictable, baseline production workloads remain on costly on-demand pricing. Substantial "
                "3-year Savings Plans, Reserved Instances, and Committed Use Discounts opportunities remain untapped."
            ),
            "recommendations": (
                "Increase compute commitment coverage to 75%-80% using flexible 1-year and 3-year term commitments, and activate Azure Hybrid Benefit."
            ),
        },
        "workload_optimization": {
            "compute_rightsizing_cadence": "Ad-hoc reviews when costs spike; no continuous rightsizing pipeline",
            "idle_and_orphaned_resource_cleanup": "Manual discovery with no automated retention deletion",
            "non_prod_environment_scheduling": "Manual start/stop; dev and test instances run 24/7 over weekends and holidays",
            "storage_lifecycle_policies": "Default standard tier used across 80% of object storage",
            "architecture_modernization": "Predominantly x86 VM-based with gradual containerization in progress; ARM/Graviton unadopted",
            "provider_specific_practices": {
                "aws": "AWS Compute Optimizer, AWS Storage Lens, S3 Intelligent-Tiering, and gp2 to gp3 EBS migration",
                "azure": "Azure Advisor cost recommendations, Azure Resource Graph queries for unattached disks, and Blob Cool/Archive lifecycle",
                "gcp": "Google Cloud Recommender API for VM rightsizing, idle IP detection, and GCS Object Lifecycle Management",
            },
            "maturity": "Crawl",
            "findings": (
                "Identified over 350 unattached storage volumes and thousands of unattached snapshots older than 180 days, "
                "as well as severely underutilized compute instances running at under 8% average CPU."
            ),
            "recommendations": (
                "Implement automated lifecycle rules transitioning older data to cold/archive storage, schedule "
                "automated weekly rightsizing sweeps, and deploy instance schedulers for non-production environments."
            ),
        },
        "unit_economics_and_kpis": {
            "primary_unit_metrics": "Cost per customer order, Cost per active platform user, Cost per million API requests",
            "unit_economic_tracking_maturity": "Informal / Not tracked in real time",
            "business_value_metrics": "Cloud spend as a percentage of total revenue (currently 4.8%)",
            "gross_margin_correlation": "Infrastructure COGS attribution modeled manually on quarterly basis",
            "maturity": "Crawl",
            "findings": (
                "Finance and engineering do not currently track unit economics, preventing business teams from "
                "understanding whether cost increases correlate with customer growth or operational inefficiency."
            ),
            "recommendations": (
                "Establish telemetry combining application business metrics (orders/users) with daily cloud spend and attribute COGS."
            ),
        },
        "organizational_governance_and_culture": {
            "finops_operating_model": "Ad-hoc part-time responsibilities split between Cloud Ops and Finance",
            "cross_functional_alignment": "Monthly review meeting between Finance and Cloud Platform Lead",
            "cloud_policy_guardrails": "Basic IAM roles; no preventative automated guardrails in IaC or cloud consoles",
            "shift_left_cost_visibility": "No pre-deployment cost estimations in developer pull requests or CI pipelines",
            "enablement_and_training": "No formal FinOps Foundation practitioner training or certifications",
            "provider_specific_practices": {
                "aws": "AWS Service Control Policies (SCPs) and AWS Cost Allocation Tagging policies",
                "azure": "Azure Policy definitions restricting VM sizes and enforcing mandatory tag assignment",
                "gcp": "Google Cloud Organization Policies restricting resource locations and service usage",
            },
            "maturity": "Crawl",
            "findings": (
                "Engineers lack cost visibility in their development environments and CI/CD pipelines, treating "
                "cloud spend strictly as a finance concern."
            ),
            "recommendations": (
                "Charter a cross-functional FinOps Center of Excellence (FinOps CoE), deploy Infracost in pull requests, and sponsor FOCP training."
            ),
        },
        "network_and_data_transfer": {
            "egress_spend_percentage": "12%",
            "private_connectivity_status": "Partial Private Endpoints on High-Traffic VPCs",
            "nat_gateway_spend_estimate": "$42,000/mo",
            "maturity": "Walk",
            "findings": "Significant inter-region egress and unmonitored NAT gateway processing for public API traffic.",
            "recommendations": "Deploy VPC interface endpoints (AWS PrivateLink / Azure Private Endpoints) to bypass NAT gateways for cloud object storage and internal APIs.",
        },
        "ai_and_data_platforms": {
            "ai_spend_tracking_granularity": "Per-Project / GPU Cluster Allocation",
            "ai_unit_cost_metric": "Calculated Periodically in BI Dashboards",
            "lakehouse_cost_governance": "Auto-Suspend (<=5m) & Resource Monitors",
            "gpu_utilization_tracking": "Managed via Kubernetes DCGM exporter",
            "maturity": "Walk",
            "findings": "AI inference spend on GPU clusters is growing 35% quarter-over-quarter without token-level cost attribution.",
            "recommendations": "Implement token-level cost telemetry and prompt-level caching to contain inference costs.",
        },
        "sustainability": {
            "emissions_tracking_status": "Annual Cloud Vendor Carbon Export",
            "scope_3_coverage": "Evaluating vendor supply chain emissions",
            "maturity": "Crawl",
            "findings": "Carbon emissions are only reviewed annually from static provider reports without alignment to workload optimization.",
            "recommendations": "Integrate cloud carbon telemetry into monthly FinOps reviews to prioritize decommissioning in carbon-intensive regions.",
        },
    },

    "maturity_matrix": [
        {
            "capability_id": "CAP-001",
            "domain": "Cost Allocation",
            "name": "Metadata & Cost Categorization (AWS/Azure/GCP Tagging)",
            "phase": "Inform",
            "current_level": "Crawl",
            "target_level": "Walk",
            "score": 2,
            "observations": "Tagging policies exist on paper but lack automated pipeline enforcement across AWS, Azure, and GCP.",
        },
        {
            "capability_id": "CAP-002",
            "domain": "Budgeting & Forecasting",
            "name": "Cloud Cost Forecasting & ML Anomaly Detection",
            "phase": "Inform",
            "current_level": "Crawl",
            "target_level": "Walk",
            "score": 2,
            "observations": "Forecasts rely on trailing averages; automated ML anomaly detection is unconfigured in Azure and GCP.",
        },
        {
            "capability_id": "CAP-003",
            "domain": "Rate Optimization",
            "name": "Commitment Discount Portfolio (Savings Plans, RIs, CUDs)",
            "phase": "Optimize",
            "current_level": "Crawl",
            "target_level": "Walk",
            "score": 2,
            "observations": "Commitment coverage is 35%; baseline compute runs unnecessarily on on-demand rates; Azure Hybrid Benefit unutilized.",
        },
        {
            "capability_id": "CAP-004",
            "domain": "Workload Optimization",
            "name": "Rightsizing & Automated Waste Elimination",
            "phase": "Optimize",
            "current_level": "Crawl",
            "target_level": "Walk",
            "score": 2,
            "observations": "Oversized VMs and unattached disks accumulate across accounts; dev environments run 24/7 unmonitored.",
        },
        {
            "capability_id": "CAP-005",
            "domain": "Unit Economics",
            "name": "Business Metric Alignment & COGS Attribution",
            "phase": "Inform",
            "current_level": "Crawl",
            "target_level": "Walk",
            "score": 1,
            "observations": "No unit cost tracking exists; finance only views aggregate monthly invoices without business metric correlation.",
        },
        {
            "capability_id": "CAP-006",
            "domain": "Governance & Culture",
            "name": "FinOps CoE, Shift-Left Costing & Policy Guardrails",
            "phase": "Operate",
            "current_level": "Crawl",
            "target_level": "Walk",
            "score": 2,
            "observations": "Ad-hoc collaboration without dedicated CoE ownership, Infracost CI/CD visibility, or FOCP certified leadership.",
        },
    ],

    "observations_and_findings": [
        {
            "id": "FIND-001",
            "domain": "Rate Optimization",
            "severity": "High",
            "title": "Severe Compute Under-Commitment on Steady-State Baseline across AWS and Azure",
            "description": (
                "Continuous telemetry indicates 65% of production compute runs on on-demand pricing despite having "
                "a constant, non-fluctuating baseline profile over the past 12 months. Azure Hybrid Benefit is also unexploited."
            ),
            "business_impact": "Direct overspending of approximately $1.4M annually compared to 3-year commitment discount rates and AHB benefits.",
        },
        {
            "id": "FIND-002",
            "domain": "Cost Allocation",
            "severity": "High",
            "title": "Low Multi-Cloud Tagging Compliance Obscuring Business Attribution",
            "description": (
                "Over 55% of monthly billing lines across AWS CUR, Azure Cost Export, and GCP BigQuery export lack CostCenter and Application tags."
            ),
            "business_impact": "Product owners cannot be held accountable for application margins or infrastructure waste.",
        },
        {
            "id": "FIND-003",
            "domain": "Workload Optimization",
            "severity": "Medium",
            "title": "Accumulation of Orphaned Storage, Legacy gp2 Volumes, and Unscheduled Non-Prod Workloads",
            "description": (
                "Hundreds of unattached block storage volumes, aged snapshots, legacy gp2 volumes, and idle development environments remain active over weekends."
            ),
            "business_impact": "Generates roughly $45,000 per month in unutilized infrastructure expenditure.",
        },
    ],

    "actionable_recommendations": [
        {
            "id": "REC-001",
            "domain": "Rate Optimization",
            "priority": "P1",
            "title": "Execute 3-Year Flexible Compute Savings Plans & Activate Azure Hybrid Benefit",
            "effort": "Low",
            "financial_impact": "High",
            "action_plan": (
                "1. Analyze trailing 90-day minimum hourly compute spend across AWS, Azure, and GCP.\n"
                "2. Procure flexible Compute Savings Plans targeting 75% coverage of the baseline.\n"
                "3. Enable Azure Hybrid Benefit for qualifying Windows Server and SQL Server virtual machines.\n"
                "4. Monitor hourly utilization dashboards weekly to ensure >98% utilization."
            ),
        },
        {
            "id": "REC-002",
            "domain": "Cost Allocation",
            "priority": "P1",
            "title": "Enforce Tagging Guardrails (AWS SCPs, Azure Policy, GCP Org Policies) and Adopt FOCUS Specification",
            "effort": "Medium",
            "financial_impact": "Medium",
            "action_plan": (
                "1. Standardize core tag keys: Environment, Application, Owner, CostCenter, Service.\n"
                "2. Implement pre-deployment tag linting in Terraform/IaC pipelines and cloud governance policies.\n"
                "3. Format billing exports into the FOCUS 1.0 (FinOps Open Cost & Usage Specification) schema in BigQuery/Athena."
            ),
        },
        {
            "id": "REC-003",
            "domain": "Workload Optimization",
            "priority": "P2",
            "title": "Deploy Non-Production Auto-Scheduling and Automated Storage Waste Remediation",
            "effort": "Low",
            "financial_impact": "Medium",
            "action_plan": (
                "1. Implement automated schedulers to shut down non-production dev/test instances nights and weekends (saving ~65% non-prod compute).\n"
                "2. Execute automated migration of AWS EBS gp2 volumes to gp3 (yielding immediate 20% cost reduction and higher baseline IOPS).\n"
                "3. Enable S3 Intelligent-Tiering and Azure Blob Lifecycle policies to transition aged data to Archive."
            ),
        },
    ],

    "roadmap": {
        "phase_1_quick_wins": [
            "Procure 1-year and 3-year Compute Savings Plans / CUDs to capture immediate 25%-38% compute discount",
            "Run automated cleanup script to delete orphaned block storage volumes and aged unattached snapshots across AWS, Azure, and GCP",
            "Configure weekend/overnight auto-stop policies for development and staging environments (saving up to 65% non-prod compute)",
            "Migrate legacy AWS EBS gp2 volumes to gp3 for instant 20% cost reduction",
        ],
        "phase_2_foundations": [
            "Standardize mandatory cost allocation taxonomy and enforce via IaC linting, AWS SCPs, and Azure Policies",
            "Establish monthly FinOps review cadence between Engineering leads, Finance, and Procurement",
            "Deploy automated ML anomaly detection alerts for daily spend spikes exceeding 10% across AWS, Azure, and GCP",
            "Implement automated rightsizing recommendations using AWS Compute Optimizer, Azure Advisor, and Google Cloud Recommender",
            "Configure S3 Intelligent-Tiering, Azure Blob Lifecycle, and GCS Object Lifecycle rules",
        ],
        "phase_3_scale_and_culture": [
            "Formalize FinOps Center of Excellence (FinOps CoE) with FinOps Certified Practitioners (FOCP)",
            "Deploy Infracost into GitHub/GitLab pull requests for shift-left developer cost transparency",
            "Incorporate unit economics (Cost per Customer / Cost per Transaction) into executive dashboards and COGS reporting",
            "Normalize multi-cloud billing data using the FOCUS 1.0 specification for unified cross-cloud showback/chargeback",
        ],
    },

    "glossary_and_references": [
        {"term": "FinOps", "definition": "An operational framework and cultural practice that maximizes cloud business value by enabling cross-functional collaboration on data-driven financial decisions."},
        {"term": "FOCUS", "definition": "FinOps Open Cost and Usage Specification: the vendor-neutral open standard for cloud billing data developed by the FinOps Foundation."},
        {"term": "Commitment-Based Discounts", "definition": "Discounts (AWS Savings Plans, Azure Reservations, GCP CUDs) offered in exchange for term commitments (1-year or 3-year)."},
        {"term": "Unit Economics", "definition": "Measurement of cloud spend relative to a business output metric (e.g. cost per transaction or active user) to evaluate operational efficiency independent of scale."},
        {"term": "Azure Hybrid Benefit (AHB)", "definition": "A pricing benefit allowing organizations with Software Assurance to use on-premises Windows Server and SQL Server licenses on Azure with no licensing markup."},
        {"term": "Rightsizing", "definition": "The practice of adjusting provisioned cloud compute/memory capacity to match actual workload performance profiles (e.g. via AWS Compute Optimizer, Azure Advisor, GCP Recommender)."},
        {"term": "Shared Costs", "definition": "Cloud infrastructure expenses (e.g. centralized Kubernetes clusters, transit networking, database instances) that must be apportioned across multiple consumer teams."},
    ],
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
                    return data
        except Exception as e:
            logger.warning("Could not read existing %s: %s -- falling back to template.", path, e)
    return load_finops_template()


def load_full_finops_context() -> Dict[str, Any]:
    """Alias for load_master_finops_json used by consultant and reviewer agents."""
    return load_master_finops_json()


def validate_finops_json(json_content: Any) -> Dict[str, Any]:
    """Validates structural essentials of a FinOps assessment JSON document."""
    issues = []
    if not isinstance(json_content, dict):
        return {"valid": False, "issues": ["Root must be a JSON object"]}

    # This module's own issues are plain strings (unlike the other
    # validate_*_json functions' {"location", "issue"} dicts) -- convert
    # to match rather than force a format change on established callers.
    issues.extend(
        f"{item['location']}: {item['issue']}"
        for item in validate_against_schema(json_content, "finops_assessment_schema.json")
    )

    metadata = json_content.get("document_metadata")
    if not isinstance(metadata, dict):
        issues.append("Missing required 'document_metadata' object")
    else:
        for req in ("document_id", "organization_name", "title"):
            if not metadata.get(req):
                issues.append(f"document_metadata.{req} is missing or empty")

    exec_sum = json_content.get("executive_summary")
    if not isinstance(exec_sum, dict):
        issues.append("Missing required 'executive_summary' object")
    else:
        mat = exec_sum.get("overall_maturity")
        if not mat:
            issues.append("executive_summary.overall_maturity is missing or empty")
        elif mat not in ("Crawl", "Walk", "Run"):
            issues.append(f"executive_summary.overall_maturity must be 'Crawl', 'Walk', or 'Run', got '{mat}'")
        score = exec_sum.get("maturity_score")
        if score is not None:
            if not isinstance(score, (int, float)) or not (1.0 <= score <= 5.0):
                issues.append(f"executive_summary.maturity_score must be between 1.0 and 5.0, got {score}")

    domains = json_content.get("domains")
    if not isinstance(domains, dict):
        issues.append("Missing required 'domains' object")
    else:
        expected_domains = (
            "cost_allocation_and_metadata",
            "budgeting_and_forecasting",
            "rate_optimization",
            "workload_optimization",
            "unit_economics_and_kpis",
            "organizational_governance_and_culture",
        )
        for dom in expected_domains:
            dom_obj = domains.get(dom)
            if not isinstance(dom_obj, dict):
                issues.append(f"domains.{dom} is missing or not an object")
            else:
                dom_mat = dom_obj.get("maturity_level")
                if dom_mat and dom_mat not in ("Crawl", "Walk", "Run"):
                    issues.append(f"domains.{dom}.maturity_level must be 'Crawl', 'Walk', or 'Run', got '{dom_mat}'")

    matrix = json_content.get("maturity_matrix")
    if not isinstance(matrix, list) or len(matrix) == 0:
        issues.append("'maturity_matrix' must be a non-empty list of capability evaluations")

    recs = json_content.get("actionable_recommendations")
    if not isinstance(recs, list) or len(recs) == 0:
        issues.append("'actionable_recommendations' must be a non-empty list of recommendations")

    roadmap = json_content.get("roadmap")
    if not isinstance(roadmap, dict):
        issues.append("Missing required 'roadmap' object")

    return {"valid": len(issues) == 0, "issues": issues}


def diagnose_finops_missing_fields(json_content: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Inspects an existing or partial FinOps assessment JSON state and produces
    the structured gap analysis and questions to ask the client.

    Reflects best-of-breed requirements from the FinOps Foundation Framework (2024/2025),
    FOCUS 1.0 specification, and multi-cloud best practices from AWS, Azure, and Google Cloud.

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
    if not exec_sum.get("annual_cloud_spend_estimate"):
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

    domains = json_content.get("domains") or {}

    # 1. Cost Allocation
    alloc = domains.get("cost_allocation_and_metadata") or {}
    if not alloc.get("allocation_percentage") or not alloc.get("tagging_policy_status"):
        missing_areas.append("Cost Allocation & Tagging")
        guided_questions.append({
            "domain": "Cost Allocation & Metadata",
            "question": (
                "What percentage of cloud spend is allocated back to business units/products? "
                "Do you enforce mandatory cost-allocation tags/labels across AWS (Cost Allocation Tags / AWS Tag Policies), "
                "Azure (Azure Policy tag governance), and GCP (Resource Manager label inheritance), "
                "and are billing exports aligned with the FinOps Open Cost & Usage Specification (FOCUS 1.0)?"
            ),
            "target_fields": [
                "domains.cost_allocation_and_metadata.allocation_percentage",
                "domains.cost_allocation_and_metadata.tagging_policy_status",
            ],
            "rationale": "FinOps Foundation Inform phase: you cannot optimize or hold teams accountable for costs you cannot allocate. FOCUS 1.0 and tag governance provide unified cross-cloud visibility.",
            "provider_best_practices": {
                "aws": "Activate User-Defined Cost Allocation Tags in Billing Console, enforce tags via AWS Organizations Tag Policies and Service Control Policies (SCPs).",
                "azure": "Enforce mandatory tags (Owner, Environment, CostCenter, ApplicationID) via Azure Policy 'deny' or 'modify' effects across Resource Groups and resources.",
                "gcp": "Define mandatory resource labels (env, cost_center, service, owner) and automate label propagation via Terraform / Resource Manager.",
                "finops_foundation": "Adopt FOCUS 1.0 schema (ChargeCategory, ProviderName, BillingAccountId, ResourceId, EffectiveCost) for unified multi-cloud cost datasets.",
            },
        })

    # 2. Budgeting & Forecasting
    budgets = domains.get("budgeting_and_forecasting") or {}
    if not budgets.get("forecasting_cadence") or not budgets.get("budget_alerting_mechanisms"):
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
    if not rate.get("commitment_coverage_percentage"):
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
    if not workload.get("idle_and_orphaned_resource_cleanup") or not workload.get("compute_rightsizing_cadence"):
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
    if not unit.get("primary_unit_metrics"):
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
    if not gov.get("finops_operating_model"):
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
    }


def persist_final_finops_json(json_content: Any) -> str:
    """Validates and persists the final finops_data.json to the output directory."""
    if not json_content or (isinstance(json_content, dict) and len(json_content) == 0):
        logger.debug("persist_final_finops_json called with no content -- nothing to do.")
        return "INFO: No JSON content provided, so nothing has been done."

    if isinstance(json_content, str):
        try:
            json_content = json.loads(json_content)
        except Exception as e:
            logger.warning("persist_final_finops_json received a string that is not valid JSON: %s", e)
            return f"ERROR: Could not parse JSON content: {e}"

    validation = validate_finops_json(json_content)
    if not validation["valid"]:
        logger.info("FinOps assessment JSON failed validation, nothing persisted: %s", validation["issues"])
        return f"ERROR: JSON failed validation: {validation['issues']}"

    path = paths.output_path(FINOPS_JSON_FILENAME)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(json_content, f, indent=2, ensure_ascii=False)
        logger.info("Persisted FinOps assessment JSON to %s.", path)
        return f"SUCCESS: The file {path} was saved successfully."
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
