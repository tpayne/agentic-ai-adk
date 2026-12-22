"""FinOps Foundation Framework taxonomy (4 Domains, 22 Capabilities),
data resolution helpers, and high-resolution matplotlib visual renderers
for FinOps Maturity Assessment reports (.docx) and executive decks (.pptx).

Generates clean, consulting-grade graphics compliant with the FinOps Foundation
Framework (CC BY 4.0):
1. Domains & Capabilities Architecture Map (4 Domains x 22 Capabilities)
2. Executive Maturity Gauges (Current & Target vs. Illustrative Reference Benchmark) + 4-Domain Overview
3. Full 6-Panel FinOps Maturity Dashboard (Overall + 4 Domain Breakdown Cards)
4. Per-Domain Capability Bar Chart Cards (Current vs. Target 0-5 scale with mini-gauges)
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import math
import os
import re
import shutil
import tempfile
import textwrap
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from matplotlib.patches import FancyBboxPatch, Wedge

from process_toolkit.finops.capability_fields import has_current_rating, with_standard_capability_fields
from process_toolkit.finops.validation import (
    has_captured_adoption_playbook,
    has_captured_lens_assessments,
    has_captured_recommendations,
    has_captured_value,
    has_public_sector_scope,
    normalize_captured_domains,
)
from process_toolkit.finops.taxonomy import (
    CAPABILITY_BY_ID,
    DOMAIN_BY_KEY,
    FINOPS_CAPABILITIES,
)
from process_toolkit.finops.weights import (
    compute_weighted_average,
    format_domain_weights_note,
    resolve_weights,
)

logger = logging.getLogger("ProcessArchitect.FinOpsCharts")


def _literal_text(render):
    """Draws all chart text literally. matplotlib otherwise treats a pair of "$" as
    math markup, turning "$150k-$200k" into italics without the dollar signs."""
    @functools.wraps(render)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with plt.rc_context({"text.parse_math": False}):
            return render(*args, **kwargs)
    return wrapper


def _shrink_text_to_width(ax, texts, max_width: float) -> None:
    """Shrinks every text in ``texts`` by the same factor until the widest fits
    ``max_width`` (x-axis data units), so related labels keep one size."""
    if not texts:
        return
    renderer = ax.figure.canvas.get_renderer()
    x0, x1 = (ax.transData.transform((x, 0))[0] for x in (0, max_width))
    widest = max(t.get_window_extent(renderer).width for t in texts)
    if widest > x1 - x0:
        for t in texts:
            t.set_fontsize(t.get_fontsize() * (x1 - x0) / widest)

# CONFIRMED AS A REAL BUG: generate_finops_chart_bundle (~11 matplotlib
# renders per call) used to be invoked independently by both the Word
# report and pptx deck builders for the same underlying assessment data
# in one logical "generate the FinOps deliverables" request, roughly
# doubling render cost. This small, bounded, content-hash-keyed cache
# lets a second call with identical data reuse the first call's already-
# rendered images. Cleanup is now owned by eviction here, not by each
# individual caller (see generate_finops_chart_bundle's own docstring).
_CHART_BUNDLE_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_CHART_BUNDLE_CACHE_MAX_ENTRIES = 4


def _chart_bundle_cache_key(data: Dict[str, Any]) -> Optional[str]:
    try:
        serialized = json.dumps(data, sort_keys=True, default=str)
    except Exception:
        return None
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _evict_oldest_chart_bundle_cache_entry() -> None:
    _, evicted = _CHART_BUNDLE_CACHE.popitem(last=False)
    chart_dir = evicted.get("chart_dir")
    if chart_dir:
        shutil.rmtree(chart_dir, ignore_errors=True)


def clear_finops_chart_cache() -> None:
    """Test/diagnostic hook: evicts and cleans up every cached chart bundle."""
    while _CHART_BUNDLE_CACHE:
        _evict_oldest_chart_bundle_cache_entry()

# Executive color palette (aligned with Word & PowerPoint themes)
HEX_NAVY = "#0F172A"
HEX_SLATE = "#1E293B"
HEX_MUTED = "#475569"
HEX_LIGHT_TEXT = "#64748B"
HEX_BORDER = "#CBD5E1"
HEX_PANEL_BG = "#FFFFFF"
HEX_SUBTLE_BG = "#F8FAFC"
HEX_HEADER_BLUE = "#245885"
HEX_DOMAIN_BLUE = "#1E5B88"
HEX_CURRENT_BLUE = "#3B7CB8"
HEX_TARGET_GREEN = "#7EA96B"
HEX_GAUGE_BG = "#E2E8F0"
HEX_BENCHMARK_DARK = "#1E293B"
HEX_CRAWL = "#DC2626"
HEX_WALK = "#D97706"
HEX_RUN = "#16A34A"
HEX_NOT_ASSESSED = "#94A3B8"


# ==============================================================================
# OFFICIAL FINOPS FOUNDATION TAXONOMY (4 DOMAINS, 22 CAPABILITIES)
# Adapted under Creative Commons Attribution 4.0 International (CC BY 4.0)
# ==============================================================================

FINOPS_FRAMEWORK_DOMAINS: List[Dict[str, Any]] = [
    {
        "number": "1.0",
        "key": "understand_usage_and_cost",
        "title": "Understand Usage & Cost",
        "short_label": "COST MANAGEMENT",
        "overview_label": "UNDERSTAND USAGE\n& COST",
        "description": (
            "The outcome of this Domain is a complete, transparent understanding of the organization's "
            "cloud usage and expenditure. Within this Domain, organizations gather, normalize, and contextualize "
            "direct and imputed cloud cost, usage, observability, utilization, and sustainability datasets "
            "(aligned to the FOCUS specification). Activities establish organizational metadata, tagging, "
            "and account hierarchies to categorize and allocate costs, and deliver timely reporting, analytics, "
            "and anomaly detection for all FinOps Personas."
        ),
        "legacy_domain_keys": ["cost_allocation_and_metadata"],
        "capabilities": [
            {
                "id": "1.1",
                "name": "Data Ingestion",
                "short_name": "DATA INGESTION",
                "legacy_domain": "cost_allocation_and_metadata",
                "aliases": ["data ingestion", "data ingestion & normalization", "focus", "billing ingestion"],
                "benchmark": 2.9,
                "definition": (
                    "Data Ingestion involves gathering, transferring, processing, transforming, and correlating "
                    "various cloud billing, usage, and observability datasets to create a queryable, contextualized "
                    "repository at the appropriate level of granularity, accessibility, and completeness to support "
                    "activities across all FinOps Capabilities and Personas."
                ),
                "default_action_items": [
                    ("Assess Current Data Sources", "Inventory all cloud billing exports, SaaS invoices, and observability feeds to confirm resource-level granularity."),
                    ("Standardize on FOCUS Schema", "Normalize multi-cloud cost and usage exports into the FinOps Open Cost & Usage Specification (FOCUS 1.1) inside a centralized analytics warehouse."),
                    ("Automate Data Quality Checks", "Implement automated completeness, reconciliation, and latency checks to replace manual spreadsheet spot-checks."),
                    ("Enable Granular Resource Telemetry", "Correlate billing line items with container, cluster, and utilization metrics for full context."),
                ],
                "default_benefits": [
                    ("Enhanced Visibility", "Deliver a unified, resource-level view of multi-cloud usage and amortized costs."),
                    ("Cross-Cloud Consistency", "Ensure a single normalized source of truth across AWS, Azure, GCP, and SaaS providers."),
                    ("Operational Efficiency", "Reduce manual CSV handling and the reporting errors it causes."),
                ],
            },
            {
                "id": "1.2",
                "name": "Allocation",
                "short_name": "ALLOCATION",
                "legacy_domain": "cost_allocation_and_metadata",
                "aliases": ["allocation", "cost allocation", "tagging", "metadata", "shared cost"],
                "benchmark": 2.8,
                "definition": (
                    "Guided by the FinOps Principle 'Everyone takes ownership for their cloud usage,' Allocation "
                    "defines how cloud costs are apportioned to responsible teams and business units, whether directly "
                    "or as a shared element, using account hierarchies, tags, labels, and derived metadata."
                ),
                "default_action_items": [
                    ("Standardize Pragmatic Tag Taxonomy (Business / Ops / Security)", "Align mandatory keys (CostCenter, Application, Owner, Environment, SecurityClass) with existing TBM taxonomy and avoid 'nice-to-have' over-tagging in Crawl/Walk."),
                    ("Deploy Preventative Policy Guardrails", "Block non-compliant untagged deployments using IaC CI/CD linting, AWS SCPs, Azure Policy, and GCP Org Policies."),
                    ("Address Containers, Serverless & Non-Taggable Assets", "Define proportional or fixed split methodologies for shared Kubernetes clusters, transit networking, and non-taggable platform services."),
                    ("Establish Tagging RACI & Unallocated Spend KPI", "Assign explicit RACI ownership for tag governance and publish weekly unallocated spend burn-down metrics targeting >90% direct attribution."),
                ],
                "default_benefits": [
                    ("Clear Financial Accountability", "Give product owners and engineering leads transparent visibility into the exact cost of their services."),
                    ("Accurate P&L Attribution", "Shrink the central overhead pool by sharing infrastructure costs on an agreed basis."),
                    ("Audit Readiness", "Establish consistent metadata lineage required for regulatory and internal financial audits."),
                ],
            },
            {
                "id": "1.3",
                "name": "Reporting & Analytics",
                "short_name": "REPORTING & ANALYTICS",
                "legacy_domain": "cost_allocation_and_metadata",
                "aliases": ["reporting & analytics", "reporting", "analytics", "showback", "data analysis"],
                "benchmark": 2.7,
                "definition": (
                    "Reporting & Analytics is the ability to generate actionable insights from cloud cost and usage "
                    "data by creating persona-specific dashboards, routine showback views, ad hoc investigative tools, "
                    "and executive summaries that drive timely financial decisions."
                ),
                "default_action_items": [
                    ("Build Persona-Tailored Dashboards", "Publish dedicated views for Executives (trend/budget), Finance (accrual/variance), and Engineers (daily resource spend)."),
                    ("Automate Monthly Showback", "Deliver automated monthly cost statements to application and business unit owners."),
                    ("Enable Self-Service Drill-Down", "Provide interactive BI slicing by service, tag, environment, and commitment coverage."),
                ],
                "default_benefits": [
                    ("Faster Decision-Making", "Equip engineering and finance leaders with near-real-time cost visibility."),
                    ("Reduced Reporting Lag", "Show spend trends daily, so overruns are seen before month end."),
                ],
            },
            {
                "id": "1.4",
                "name": "Anomaly Management",
                "short_name": "ANOMALY MANAGEMENT",
                "legacy_domain": "budgeting_and_forecasting",
                "aliases": ["anomaly management", "managing anomalies", "anomaly detection", "cost anomaly"],
                "benchmark": 2.6,
                "definition": (
                    "Anomaly Management equips teams to detect, identify, clarify, alert on, and resolve unexpected "
                    "cloud spend or usage spikes in a timely manner to minimize financial impact and prevent runaway "
                    "configurations."
                ),
                "default_action_items": [
                    ("Activate ML Anomaly Detection", "Enable automated anomaly detection across all AWS, Azure, and GCP billing scopes."),
                    ("Route Alerts to Owning Teams", "Integrate real-time Slack, Teams, or PagerDuty alerts mapped directly to resource owner tags."),
                    ("Establish Triage SLAs", "Define an 8-hour triage SLA and documented runbook for investigating and remediating spend spikes."),
                ],
                "default_benefits": [
                    ("Rapid Risk Containment", "Detect misconfigured autoscaling, runaway queries, or leaked keys sooner, while the cost is still small."),
                    ("Predictable Monthly Spend", "Reduce unexpected variances against quarterly cloud budgets."),
                ],
            },
        ],
    },
    {
        "number": "2.0",
        "key": "optimize_usage_and_cost",
        "title": "Optimize Usage & Cost",
        "short_label": "COST OPTIMIZATION",
        "overview_label": "OPTIMIZE USAGE\n& COST",
        "description": (
            "This Domain focuses on cloud efficiency—ensuring organizations consume resources only when they "
            "deliver business value, and purchase those resources at the lowest acceptable rate and environmental "
            "impact. Capabilities govern architectural cost-efficiency, workload rightsizing and waste elimination, "
            "software licensing and SaaS governance, commitment rate optimization, and cloud sustainability."
        ),
        "legacy_domain_keys": ["rate_optimization", "workload_optimization", "network_and_data_transfer", "ai_and_data_platforms", "sustainability"],
        "capabilities": [
            {
                "id": "2.1",
                "name": "Architecting & Workload Placement",
                "short_name": "ARCHITECT & PLACEMENT",
                "legacy_domain": "workload_optimization",
                "aliases": ["architecting & workload placement", "architecting for cloud", "architect for cloud", "architecture modernization", "workload placement", "network"],
                "benchmark": 2.5,
                "definition": (
                    "Architecting & Workload Placement embeds cost-aware design principles into system architecture and "
                    "workload placement decisions across cloud, SaaS, and on-premises environments—evaluating serverless, "
                    "containerization, modern processor families (ARM/Graviton), network egress patterns, and managed PaaS services against functional and NFR goals."
                ),
                "default_action_items": [
                    ("Mandate FinOps Design Reviews", "Integrate cost estimation and architecture efficiency checks into Architecture Review Board (ARB) gates."),
                    ("Optimize Network & Egress Topology", "Deploy VPC interface endpoints / PrivateLink to reduce avoidable NAT Gateway and cross-AZ transfer fees."),
                    ("Adopt Modern Compute & PaaS Patterns", "Establish migration targets for ARM64/Graviton processors, autoscaling containers, and serverless databases."),
                ],
                "default_benefits": [
                    ("Structural Cost Efficiency", "Reduce unit infrastructure cost at design time rather than through costly post-deployment rework."),
                    ("Resilient Scalability", "Align elastic capacity directly to demand curves while lowering idle baseline overhead."),
                ],
            },
            {
                "id": "2.2",
                "name": "Usage Optimization",
                "short_name": "USAGE OPTIMIZATION",
                "legacy_domain": "workload_optimization",
                "aliases": ["usage optimization", "workload optimization", "rightsizing", "waste elimination", "idle resource"],
                "benchmark": 2.7,
                "definition": (
                    "Usage Optimization ensures cloud and technology resources are properly selected, correctly sized, only running "
                    "when needed, appropriately configured, and highly utilized to satisfy performance requirements at "
                    "minimal cost and environmental impact."
                ),
                "default_action_items": [
                    ("Automate Non-Prod Scheduling", "Deploy automated nightly and weekend stop/start schedules across dev, test, and staging environments."),
                    ("Operationalize Continuous Rightsizing", "Establish monthly engineering sprints ingesting AWS Compute Optimizer, Azure Advisor, and GCP Recommender data."),
                    ("Apply Cost-to-Optimize vs. Savings ROI Governance", "Weigh engineering automation effort against diminishing marginal savings before investing in complex custom tuning."),
                    ("Automate Orphaned Storage Cleanup", "Enforce lifecycle tiering (Standard → Cool → Archive) and automated deletion of unattached disks and aged snapshots."),
                ],
                "default_benefits": [
                    ("Lower Idle Spend", "Reduce spend on idle non-production compute and unattached storage. Measure the saving against the current baseline."),
                    ("Sustained Utilization Gains", "Keep compute and memory utilization on target with less manual cleanup."),
                ],
            },
            {
                "id": "2.3",
                "name": "Licensing & SaaS",
                "short_name": "LICENSING & SAAS",
                "legacy_domain": "rate_optimization",
                "aliases": ["licensing & saas", "licensing", "saas", "hybrid benefit", "byol"],
                "benchmark": 2.4,
                "definition": (
                    "Licensing & SaaS governs the financial and compliance impact of commercial software licenses "
                    "and consumption-based SaaS platforms—optimizing BYOL/Hybrid Benefits, seat utilization, and "
                    "vendor contract terms collaboratively across FinOps, ITAM, Procurement, and Legal."
                ),
                "default_action_items": [
                    ("Activate Bring-Your-Own-License Benefits", "Audit Windows Server, SQL Server, and Linux subscriptions to maximize Azure Hybrid Benefit and BYOL savings."),
                    ("Reclaim Unused SaaS Seats", "Implement quarterly SaaS utilization audits to harvest dormant licenses and rightsize tier entitlements."),
                    ("Align License Terms with Cloud Scaling", "Coordinate Procurement and FinOps ahead of EA/MCA and SaaS renewals to reduce unused licenses."),
                ],
                "default_benefits": [
                    ("Lower Effective Software Cost", "Reduce license cost through Hybrid Benefit and unused-seat reclamation. Size the saving from an entitlement review."),
                    ("Reduced Audit Exposure", "Lower the risk of license over-deployment and vendor true-up charges."),
                ],
            },
            {
                "id": "2.4",
                "name": "Rate Optimization",
                "short_name": "RATE OPTIMIZATION",
                "legacy_domain": "rate_optimization",
                "aliases": ["rate optimization", "commitment discounts", "savings plans", "reserved instances", "cuds"],
                "benchmark": 3.0,
                "definition": (
                    "Rate Optimization lowers the unit price paid for cloud resources through negotiated enterprise "
                    "agreements, spend-based commitment discounts (Savings Plans / Flexible CUDs), resource-based "
                    "commitments (Reserved Instances), volume tiers, and Spot/Preemptible capacity."
                ),
                "default_action_items": [
                    ("Validate Contractual & Fiscal Commitment Guardrails", "Confirm 1-year and 3-year commitment permissions, contract period timing windows, amortization accounting, and preventative controls (e.g., AWS Service Catalog / Azure Policy) with Finance & Procurement."),
                    ("Establish Commitment Portfolio Strategy", "Target 75%-85% effective commitment coverage on steady-state compute using laddered contract-compliant terms."),
                    ("Track Effective Savings Rate (ESR)", "Monitor commitment utilization (>95%) and ESR monthly alongside coverage percentages."),
                    ("Expand Spot & Preemptible Usage", "Shift fault-tolerant batch, CI/CD, and stateless workloads onto Spot/Preemptible compute tiers."),
                    ("Prepare Data-Backed Renewal Models", "Use trailing usage forecasts and multi-cloud benchmarks during EA/MCA/EDP negotiations."),
                ],
                "default_benefits": [
                    ("Lower Unit Rates", "Reduce the unit price of steady-state compute without application changes. Size the saving from provider quotes."),
                    ("Balanced Flexibility & Risk", "Laddered expirations limit over-commitment as architectures change."),
                ],
            },
            {
                "id": "2.5",
                "name": "Sustainability",
                "short_name": "SUSTAINABILITY",
                "legacy_domain": "sustainability",
                "aliases": ["sustainability", "cloud sustainability", "carbon", "greenops"],
                "benchmark": 1.9,
                "definition": (
                    "Sustainability integrates environmental and carbon impact considerations alongside "
                    "financial cost and performance trade-offs when architecting, scheduling, and optimizing cloud "
                    "and technology workloads in alignment with corporate ESG commitments."
                ),
                "default_action_items": [
                    ("Ingest Cloud Carbon Telemetry", "Automate monthly ingestion of AWS, Azure, and GCP carbon emissions data (Scopes 1-3) into FinOps dashboards."),
                    ("Prefer Low-Carbon Regions", "Establish region selection guidance favoring renewable-powered data centers for non-latency-bound workloads."),
                    ("Pair Waste Removal with Carbon KPIs", "Report carbon emissions avoided alongside dollar savings from rightsizing and decommissioning."),
                ],
                "default_benefits": [
                    ("ESG & Regulatory Alignment", "Provide auditable cloud emissions metrics for corporate sustainability disclosures."),
                    ("Dual Cost-Carbon Impact", "Reinforce workload efficiency initiatives by linking idle capacity elimination to lower carbon footprints."),
                ],
            },
        ],
    },
    {
        "number": "3.0",
        "key": "quantify_business_value",
        "title": "Quantify Business Value",
        "short_label": "BUSINESS VALUE",
        "overview_label": "QUANTIFY\nBUSINESS VALUE",
        "description": (
            "Organizations develop Capabilities in this Domain to connect cloud usage and cost data directly "
            "to the business value it creates. Teams map cloud investments to structured estimates, dynamic "
            "forecasts, and accountable budgets, while applying internal/external benchmarking and unit "
            "economics to link cloud spending to revenue, margin, and customer outcomes."
        ),
        "legacy_domain_keys": ["budgeting_and_forecasting", "unit_economics_and_kpis"],
        "capabilities": [
            {
                "id": "3.1",
                "name": "Planning & Estimating",
                "short_name": "PLANNING & ESTIMATING",
                "legacy_domain": "budgeting_and_forecasting",
                "aliases": ["planning & estimating", "planning", "estimating", "cost estimation", "infracost", "onboarding workloads", "workload onboarding"],
                "benchmark": 2.4,
                "definition": (
                    "Planning & Estimating establishes structured practices to model the future cost and resource "
                    "consumption of new workloads, migrations, or architecture changes across multiple lifecycle "
                    "stages—from initial business case through pre-production deployment."
                ),
                "default_action_items": [
                    ("Implement Multi-Stage Estimation", "Require standardized cost estimates at business case, architecture design, and pre-production stages."),
                    ("Enable Shift-Left CI/CD Estimation", "Integrate IaC cost estimators (e.g., Infracost) into pull requests so engineers see cost deltas before merging."),
                    ("Compare Estimates vs. Actuals", "Store project estimates centrally and automatically track post-launch variance at 30/60/90 days."),
                ],
                "default_benefits": [
                    ("Accurate Investment Cases", "Reduce post-launch cost surprises by including shared, platform, and support costs upfront."),
                    ("Cost-Conscious Engineering", "Empower developers to evaluate architectural trade-offs before infrastructure is provisioned."),
                ],
            },
            {
                "id": "3.2",
                "name": "Forecasting",
                "short_name": "FORECASTING",
                "legacy_domain": "budgeting_and_forecasting",
                "aliases": ["forecasting", "cloud forecasting", "rolling forecast"],
                "benchmark": 2.6,
                "definition": (
                    "Forecasting defines repeatable models of future cloud expenditure combining historical usage "
                    "trends, seasonality, engineering product roadmaps, and planned architecture or commitment "
                    "changes to maintain tight variance accuracy."
                ),
                "default_action_items": [
                    ("Adopt Rolling Monthly Forecasts", "Move from static annual spreadsheets to rolling 12-month forecasts refreshed monthly."),
                    ("Combine Trend & Driver Inputs", "Blend ML time-series baselines with engineering launch calendars and expected customer growth drivers."),
                    ("Enforce Forecast Variance KPIs", "Track forecast-to-actual variance by business unit with a target threshold of +/- 5%-8%."),
                ],
                "default_benefits": [
                    ("Financial Predictability", "Give CFO and FP&A teams reliable forward visibility for capital and operating expense planning."),
                    ("Smarter Commitment Sizing", "Provide high-confidence baseline projections to guide Savings Plan and RI purchases."),
                ],
            },
            {
                "id": "3.3",
                "name": "Budgeting",
                "short_name": "BUDGETING",
                "legacy_domain": "budgeting_and_forecasting",
                "aliases": ["budgeting", "budget management", "budgets"],
                "benchmark": 2.8,
                "definition": (
                    "FinOps Budgeting establishes approved cloud funding aligned to business plans, monitors "
                    "actual and forecasted spend against thresholds, enables transparent mid-period adjustments, "
                    "and reinforces cost-center accountability."
                ),
                "default_action_items": [
                    ("Deploy Granular Cloud Budgets", "Configure automated budgets per cost center, product line, and environment with 75%/90%/100% threshold alerts."),
                    ("Establish Agile Re-Forecast Governance", "Create a clear approval workflow for adjusting cloud budgets when business demand scales faster than planned."),
                    ("Link Budgets to Optimization Targets", "Incorporate expected rate and workload savings into quarterly operating budgets."),
                ],
                "default_benefits": [
                    ("Proactive Spend Guardrails", "Surface budget trajectory overruns weeks before fiscal close."),
                    ("Business-Aligned Funding", "Shift cloud budgeting from fixed IT caps toward value-responsive investment governance."),
                ],
            },
            {
                "id": "3.4",
                "name": "KPIs & Benchmarking",
                "short_name": "KPIS & BENCHMARKING",
                "legacy_domain": "unit_economics_and_kpis",
                "aliases": ["kpis & benchmarking", "benchmarking", "benchmarks", "peer comparison", "kpis"],
                "benchmark": 2.1,
                "definition": (
                    "KPIs & Benchmarking uses standardized efficiency metrics and KPIs to compare cloud performance "
                    "internally across teams and business units, and externally against industry peers, to identify "
                    "optimization headroom and validate strategic targets."
                ),
                "default_action_items": [
                    ("Establish Internal Efficiency Scorecards", "Compare tagging compliance, commitment coverage, and idle waste ratios across business units."),
                    ("Compare With External Data", "Compare cloud spend as % of revenue, ESR, and maturity with published survey data, and record the source and date of each comparison."),
                    ("Share Working Practices", "Publish what the most efficient teams do, so other teams can copy it."),
                ],
                "default_benefits": [
                    ("Objective Prioritization", "Focus optimization engineering effort on business units with the highest efficiency gap."),
                    ("Executive Context", "Validate whether cloud spend trends reflect healthy growth or competitive underperformance."),
                ],
            },
            {
                "id": "3.5",
                "name": "Unit Economics",
                "short_name": "UNIT ECONOMICS",
                "legacy_domain": "unit_economics_and_kpis",
                "aliases": ["unit economics", "unit cost", "cogs", "measuring unit costs"],
                "benchmark": 2.2,
                "definition": (
                    "Unit Economics bridges the gap between cloud expenditure and business value by measuring "
                    "cloud cost per meaningful business output (such as cost per transaction, order, active user, "
                    "or 1k AI tokens) to directly inform product pricing and gross margin strategy."
                ),
                "default_action_items": [
                    ("Define Canonical Unit Metrics", "Partner with Product and Finance to select 2-3 north-star unit metrics (e.g., Cost per Transaction, Cost per Active User)."),
                    ("Automate Business-Telemetry Joins", "Combine daily cloud FOCUS cost data with application volume KPIs inside the enterprise data warehouse."),
                    ("Embed Unit Cost in Executive Reviews", "Report unit cost trends alongside gross margin and cloud COGS in monthly leadership packs."),
                ],
                "default_benefits": [
                    ("Value-Driven Spend Conversations", "Reframe leadership discussions from 'spend is rising' to 'unit margin is improving.'"),
                    ("Pricing & Margin Clarity", "Give product teams accurate marginal cloud cost data to guide pricing and AI feature monetization."),
                ],
            },
        ],
    },
    {
        "number": "4.0",
        "key": "manage_finops_practice",
        "title": "Manage the FinOps Practice",
        "short_label": "FINOPS PRACTICE",
        "overview_label": "MANAGE THE\nFINOPS PRACTICE",
        "description": (
            "This Domain enables continuous organizational alignment across people, processes, and technology "
            "to institutionalize FinOps as a sustainable discipline. Capabilities encompass operating a FinOps "
            "Center of Excellence, educating personas, enforcing cloud policy guardrails, integrating invoicing "
            "and chargeback, onboarding workloads, managing FinOps tooling, and collaborating with intersecting IT disciplines."
        ),
        "legacy_domain_keys": ["organizational_governance_and_culture"],
        "capabilities": [
            {
                "id": "4.1",
                "name": "FinOps Practice Operations",
                "short_name": "FINOPS OPERATIONS",
                "legacy_domain": "organizational_governance_and_culture",
                "aliases": ["finops practice operations", "practice operations", "operating model", "coe", "culture"],
                "benchmark": 2.6,
                "definition": (
                    "FinOps Practice Operations encompasses the operating model, governance charter, decision "
                    "frameworks, and cross-functional collaboration structures required to build, fund, and scale "
                    "an authoritative FinOps practice across Engineering, Finance, Procurement, and Product."
                ),
                "default_action_items": [
                    ("Charter a Formal FinOps CoE", "Establish a funded central FinOps practice with executive sponsorship and embedded domain champions."),
                    ("Define RACI & Decision Rights", "Document clear accountability for commitment purchases, anomaly response, and optimization execution."),
                    ("Institute Monthly Steering Cadence", "Run monthly cross-functional FinOps reviews covering KPIs, savings realization, and roadmap blockers."),
                ],
                "default_benefits": [
                    ("Less Reliance on Individuals", "Move FinOps knowledge from a few people into an agreed operating model."),
                    ("Cross-Functional Alignment", "Bridge historical communication gaps between Finance, Engineering, and Procurement."),
                ],
            },
            {
                "id": "4.2",
                "name": "FinOps Education & Enablement",
                "short_name": "FINOPS EDUCATION",
                "legacy_domain": "organizational_governance_and_culture",
                "aliases": ["finops education & enablement", "education", "enablement", "training", "focp"],
                "benchmark": 2.3,
                "definition": (
                    "FinOps Education & Enablement establishes a shared vocabulary and practical fluency in cloud "
                    "economics across all personas through role-based onboarding, FinOps Foundation certifications, "
                    "and internal communities of practice."
                ),
                "default_action_items": [
                    ("Sponsor FOCP Certifications", "Certify core FinOps practitioners and lead cloud architects via FinOps Certified Practitioner (FOCP) training."),
                    ("Deliver Persona-Based Workshops", "Provide targeted 60-minute enablement modules for engineers, product owners, and finance analysts."),
                    ("Publish an Internal FinOps Playbook", "Maintain a central wiki of tagging guides, pricing models, and cost-optimization patterns."),
                ],
                "default_benefits": [
                    ("Cost-Aware Engineering Culture", "Build broad organizational fluency so teams make cost-smart choices autonomously."),
                    ("Accelerated Adoption", "Reduce friction when rolling out new tagging, forecasting, and rightsizing standards."),
                ],
            },
            {
                "id": "4.3",
                "name": "Governance, Policy & Risk",
                "short_name": "GOVERNANCE & POLICY",
                "legacy_domain": "organizational_governance_and_culture",
                "aliases": ["governance, policy & risk", "cloud policy & governance", "policy & governance", "guardrails", "scp", "azure policy"],
                "benchmark": 2.7,
                "definition": (
                    "Governance, Policy & Risk establishes and automates preventative and detective controls—"
                    "including tagging policies, SKU/region restrictions, approval controls, and budget guardrails—ensuring "
                    "technology usage aligns with financial, regulatory, and security policies."
                ),
                "default_action_items": [
                    ("Codify Policy-as-Code Guardrails", "Deploy automated AWS SCPs, Azure Policy, and GCP Org Policies restricting unapproved VM SKUs, GPU quotas, and regions."),
                    ("Integrate Governance in CI/CD", "Add automated policy checks (OPA/Checkov/Sentinel) to IaC pipelines before infrastructure provisioning."),
                    ("Track Policy Compliance Posture", "Monitor exceptions and non-compliant resources with automated remediation tickets."),
                ],
                "default_benefits": [
                    ("Proactive Spend Protection", "Catch costly provisioning mistakes before resources are created."),
                    ("Regulatory Compliance", "Enforce banking/enterprise governance standards consistently across multi-cloud landing zones."),
                ],
            },
            {
                "id": "4.4",
                "name": "Invoicing & Chargeback",
                "short_name": "INVOICING & CHARGEBACK",
                "legacy_domain": "cost_allocation_and_metadata",
                "aliases": ["invoicing & chargeback", "chargeback", "invoicing", "erp", "general ledger"],
                "benchmark": 2.5,
                "definition": (
                    "Invoicing & Chargeback establishes official, auditable processes between the FinOps practice "
                    "and Finance/Accounting to verify cloud supplier invoices, reconcile credits and commitments, "
                    "and post accurate showback or direct general-ledger chargebacks to P&L owners."
                ),
                "default_action_items": [
                    ("Automate Invoice Reconciliation", "Reconcile monthly cloud provider invoices against normalized FOCUS data, Enterprise Discounts, and credits."),
                    ("Transition Showback to Chargeback", "Define a phased path from informational showback to automated ERP/GL journal entry chargeback."),
                    ("Formalize Amortization Accounting", "Align with Accounting on amortized vs. cash treatment of upfront Reserved Instances and Savings Plans."),
                ],
                "default_benefits": [
                    ("True P&L Accountability", "Ensure every business unit bears transparent financial ownership of the cloud capacity it consumes."),
                    ("Faster Financial Close", "Shorten the monthly cloud accrual and invoice reconciliation cycle."),
                ],
            },
            {
                "id": "4.5",
                "name": "FinOps Assessment",
                "short_name": "FINOPS ASSESSMENT",
                "legacy_domain": "organizational_governance_and_culture",
                "aliases": ["finops assessment", "maturity assessment", "assessment"],
                "benchmark": 2.4,
                "definition": (
                    "FinOps Assessment enables the organization to periodically measure FinOps maturity across "
                    "domains and capabilities using the 5-Lens model (Knowledge, Process, Metrics, Adoption, "
                    "Automation), align on realistic target states, and track transformation progress over time."
                ),
                "default_action_items": [
                    ("Establish Bi-Annual Maturity Reviews", "Re-score priority capabilities every 6 months using the FinOps Foundation 5-Lens rubric."),
                    ("Tie Target Scores to Business Goals", "Calibrate Crawl/Walk/Run target maturity per capability based on ROI rather than pursuing Run everywhere."),
                    ("Track Roadmap Closure Metrics", "Publish quarterly progress against assessment gap closure milestones to the Steering Committee."),
                ],
                "default_benefits": [
                    ("Sustained Transformation Momentum", "Maintain executive visibility and measurable accountability for FinOps program progress."),
                    ("Targeted Investment", "Direct FinOps engineering capacity to capabilities delivering the highest financial return."),
                ],
            },
            {
                "id": "4.6",
                "name": "Executive Strategy Alignment",
                "short_name": "EXEC STRATEGY ALIGN",
                "legacy_domain": "organizational_governance_and_culture",
                "aliases": ["executive strategy alignment", "executive alignment", "strategy"],
                "benchmark": 2.4,
                "definition": (
                    "Executive Strategy Alignment connects technology spend, investment priorities, and unit value "
                    "directly to corporate leadership objectives—giving C-suite executives transparent KPIs and "
                    "governance trade-offs to steer cloud, AI, and modernization investments."
                ),
                "default_action_items": [
                    ("Institute Executive FinOps KPI Reviews", "Deliver concise monthly/quarterly executive dashboards tying cloud and AI spend to margin, growth, and strategic goals."),
                    ("Align Cloud Investments to Business OKRs", "Link major workload onboarding, migration, and AI initiatives to executive business cases and value realization checkpoints."),
                    ("Define Executive Escalation & Trade-Off Governance", "Establish clear decision criteria balancing innovation velocity, resilience, compliance, and unit cost targets."),
                ],
                "default_benefits": [
                    ("Strategic Executive Sponsorship", "Transform FinOps from an IT cost-cutting effort into a C-suite value-optimization capability."),
                    ("Disciplined Capital Allocation", "Ensure major cloud and AI investments are funded against transparent business outcomes."),
                ],
            },
            {
                "id": "4.7",
                "name": "Automation, Tools & Services",
                "short_name": "AUTOMATION & TOOLS",
                "legacy_domain": "organizational_governance_and_culture",
                "aliases": ["automation, tools & services", "finops tools & services", "finops tools", "tooling", "cost management tools"],
                "benchmark": 2.6,
                "definition": (
                    "Automation, Tools & Services governs the evaluation, security vetting, selection, integration, "
                    "and lifecycle management of native cloud cost tools, third-party FinOps platforms, and automated "
                    "FOCUS-based workflows supporting organizational FinOps practices."
                ),
                "default_action_items": [
                    ("Audit Current Tooling Footprint", "Evaluate native provider tools vs. third-party FinOps platforms against multi-cloud, Kubernetes, and AI requirements."),
                    ("Integrate Tooling with Workflows", "Connect FinOps platforms directly into Jira, ServiceNow, Slack, and CI/CD to turn insights into action."),
                    ("Measure Tooling ROI", "Review FinOps tool licensing costs annually against documented optimization savings generated."),
                ],
                "default_benefits": [
                    ("Consolidated Multi-Cloud Control", "Give teams one view of cost instead of several provider portals."),
                    ("Automated Actionability", "Route optimization recommendations directly into engineering backlogs where work actually happens."),
                ],
            },
            {
                "id": "4.8",
                "name": "Intersecting Disciplines",
                "short_name": "INTERSECTING DISCIPLINES",
                "legacy_domain": "organizational_governance_and_culture",
                "aliases": ["intersecting disciplines", "itam", "itsm", "secops", "devops", "greenops"],
                "benchmark": 2.2,
                "definition": (
                    "Intersecting Disciplines formalizes collaboration and shared data exchanges between FinOps "
                    "and adjacent IT and business disciplines—including IT Asset Management (ITAM), ITSM/CMDB, "
                    "DevOps/SRE, InfoSec, Procurement, and Sustainability."
                ),
                "default_action_items": [
                    ("Integrate CMDB & ITAM Ownership", "Link ServiceNow/CMDB application ownership records to cloud allocation metadata and SaaS inventories."),
                    ("Coordinate with Procurement & Legal", "Align FinOps usage forecasts with cloud vendor negotiations, private offers, and marketplace spend commitments."),
                    ("Partner with Security & SRE", "Co-design cost-efficiency guardrails that preserve reliability SLOs and security compliance boundaries."),
                ],
                "default_benefits": [
                    ("Less Duplicated Governance", "Reduce overlapping controls across FinOps, ITAM, ITSM, and Procurement."),
                    ("Higher Data Accuracy", "Leverage authoritative CMDB and financial systems to enrich cloud cost attribution."),
                ],
            },
        ],
    },
]

# Synchronize domain display titles, canonical 2026 capability names, and legacy 2024
# aliases directly from the single-source-of-truth registry (`finops/taxonomy.py`) so
# narrative/chart definitions can never drift from weights or the Excel workbook.
for _dom_entry in FINOPS_FRAMEWORK_DOMAINS:
    _dom_spec = DOMAIN_BY_KEY[_dom_entry["key"]]
    _dom_entry["title"] = _dom_spec.display_name
    for _cap_entry in _dom_entry["capabilities"]:
        _cap_spec = CAPABILITY_BY_ID[_cap_entry["id"]]
        _cap_entry["name"] = _cap_spec.name
        _existing_aliases = [a.lower() for a in _cap_entry.get("aliases", [])]
        for _req_alias in (_cap_spec.name.lower(), *_cap_spec.legacy_aliases):
            if _req_alias not in _existing_aliases:
                _existing_aliases.append(_req_alias)
        _cap_entry["aliases"] = _existing_aliases


# ==============================================================================
# SCORE NORMALIZATION & CAPABILITY DATA RESOLUTION
# ==============================================================================

# CONFIRMED AS A REAL BUG: these must match finops/update.py's own
# canonical maturity_map ({"Crawl": 1.5, "Walk": 3.0, "Run": 4.5}) and
# composite thresholds (avg_score >= 3.8 Run, >= 2.3 Walk) exactly --
# this module and finops_sections.py's lens table each used to carry
# their own, slightly different copies of these constants, so the same
# score could render a different Crawl/Walk/Run label depending on
# which of 3+ independent code paths computed it.
_MATURITY_LABEL_SCORES = {"crawl": 1.5, "walk": 3.0, "run": 4.5}
_MATURITY_RUN_THRESHOLD = 3.8
_MATURITY_WALK_THRESHOLD = 2.3
# The same bands as text. Report scores have one decimal, so 3.7 is the top of Walk.
MATURITY_BANDS_TEXT = "Crawl 1.0–2.2, Walk 2.3–3.7, Run 3.8–5.0"


def _maturity_label_to_score(label: Any, default: float = 2.0) -> float:
    """Converts Crawl / Walk / Run (or numeric string) to a 1.0-5.0 score."""
    if isinstance(label, (int, float)):
        val = float(label)
        return round(min(5.0, max(0.0, val)), 1)
    s = str(label or "").strip().lower()
    if not s:
        return default
    try:
        val = float(s)
        return round(min(5.0, max(0.0, val)), 1)
    except ValueError:
        pass
    for key, score in _MATURITY_LABEL_SCORES.items():
        if key in s:
            return score
    return default


def score_to_maturity(score: float) -> str:
    """Maps a 0-5 numeric score to FinOps Foundation Crawl / Walk / Run,
    using the same thresholds as finops/update.py's composite score."""
    if score >= _MATURITY_RUN_THRESHOLD:
        return "Run"
    if score >= _MATURITY_WALK_THRESHOLD:
        return "Walk"
    return "Crawl"


def _extract_lens_totals(la: Dict[str, Any]) -> Tuple[Optional[float], Optional[float]]:
    """Extracts (current_score_0_to_5, target_score_0_to_5) from a lens_assessment dict.
    Supports both nested `current_lenses`/`target_lenses` and flat `*_current`/`*_target` keys."""
    c_lenses = la.get("current_lenses")
    t_lenses = la.get("target_lenses")
    lens_keys = ("knowledge", "process", "metrics", "adoption", "automation")

    c_tot: Optional[float] = None
    if isinstance(c_lenses, dict):
        if c_lenses.get("total") is not None:
            c_tot = float(c_lenses["total"])
        else:
            vals = [float(c_lenses[k]) for k in lens_keys if c_lenses.get(k) is not None]
            if vals:
                c_tot = sum(vals)
    else:
        vals = [float(la[f"{k}_current"]) for k in lens_keys if la.get(f"{k}_current") is not None]
        if vals:
            c_tot = sum(vals)

    t_tot: Optional[float] = None
    if isinstance(t_lenses, dict):
        if t_lenses.get("total") is not None:
            t_tot = float(t_lenses["total"])
        else:
            vals = [float(t_lenses[k]) for k in lens_keys if t_lenses.get(k) is not None]
            if vals:
                t_tot = sum(vals)
    else:
        vals = [float(la[f"{k}_target"]) for k in lens_keys if la.get(f"{k}_target") is not None]
        if vals:
            t_tot = sum(vals)

    c_5 = round(min(5.0, max(0.0, c_tot / 4.0)), 1) if c_tot is not None else None
    t_5 = round(min(5.0, max(0.0, t_tot / 4.0)), 1) if t_tot is not None else None
    return c_5, t_5


def extract_lens_scores_0_to_20(la: Dict[str, Any]) -> Tuple[int, int, Dict[str, int]]:
    """Extracts (current_total_0_20, target_total_0_20, per_lens_current_0_4) supporting both
    nested and flat lens_assessment schemas.

    CONFIRMED AS A REAL BUG: this used to have no fallback to a record's
    aggregate current_score/target_score fields, unlike the Word report's
    own lens table, which added exactly that fallback for the identical
    data -- the pptx deck and Word report disagreed on lens scores for a
    record that only carries aggregate scores (no per-lens breakdown).
    That fallback now lives here so every caller gets it.
    """
    lens_keys = ("knowledge", "process", "metrics", "adoption", "automation")
    c_lenses = la.get("current_lenses") if isinstance(la.get("current_lenses"), dict) else {}
    t_lenses = la.get("target_lenses") if isinstance(la.get("target_lenses"), dict) else {}

    per_lens: Dict[str, int] = {}
    any_current_key = False
    for k in lens_keys:
        raw = c_lenses.get(k) if c_lenses.get(k) is not None else la.get(f"{k}_current")
        if raw is not None:
            any_current_key = True
        per_lens[k] = int(raw) if raw is not None else 0

    if c_lenses.get("total") is not None:
        c_tot = int(c_lenses["total"])
    else:
        c_tot_calc = sum(per_lens.values())
        c_tot = c_tot_calc if (c_tot_calc > 0 or any_current_key or la.get("current_score") is None) else int(la["current_score"])

    any_target_key = any(t_lenses.get(k) is not None or la.get(f"{k}_target") is not None for k in lens_keys)
    if t_lenses.get("total") is not None:
        t_tot = int(t_lenses["total"])
    else:
        t_vals = [
            int(t_lenses.get(k) if t_lenses.get(k) is not None else (la.get(f"{k}_target") or 0))
            for k in lens_keys
        ]
        t_tot_calc = sum(t_vals)
        t_tot = t_tot_calc if (t_tot_calc > 0 or any_target_key or la.get("target_score") is None) else int(la["target_score"])

    return c_tot, t_tot, per_lens


_CAPABILITY_SYNTHESIS_PROFILES: Dict[str, Dict[str, Any]] = {
    "1.1": {
        "signals": [
            ("cost_allocation_and_metadata", ("focus_specification_alignment",), "FOCUS alignment"),
            ("cost_allocation_and_metadata", ("billing_data_normalization",), "Billing normalization"),
        ],
        "rec_body": "Automate daily FOCUS 1.1 ingestion across cloud, SaaS, and AI providers, enforce automated completeness checks, and join utilization telemetry into the central billing dataset.",
    },
    "1.2": {
        "signals": [
            ("cost_allocation_and_metadata", ("allocation_percentage", "allocated_spend_percentage"), "Allocated spend"),
            ("cost_allocation_and_metadata", ("tagging_strategy_coverage", "tagging_policy_status"), "Tagging coverage"),
            ("cost_allocation_and_metadata", ("mandatory_tag_keys",), "Mandatory tag schema"),
        ],
        "rec_body": "Close remaining unallocated spend by enforcing preventative IaC tag gates in CI/CD, automating shared Kubernetes namespace splits, and formalizing transit/platform overhead rules.",
    },
    "1.3": {
        "signals": [
            ("cost_allocation_and_metadata", ("billing_data_normalization", "focus_specification_alignment"), "Reporting data foundation"),
            ("unit_economics_and_kpis", ("executive_finops_reporting_cadence",), "Executive reporting cadence"),
            ("organizational_governance_and_culture", ("engineering_cost_visibility",), "Engineering visibility"),
        ],
        "rec_body": "Deliver persona-specific self-service dashboards (Executive, Finance, Engineering) built on normalized FOCUS 1.1 data with near-real-time cost-delta views and automated variance commentary.",
    },
    "1.4": {
        "signals": [
            ("budgeting_and_forecasting", ("budget_alerting_mechanisms", "anomaly_detection_mechanism", "anomaly_detection_status"), "Anomaly detection"),
            ("budgeting_and_forecasting", ("anomaly_resolution_sla_hours",), "Anomaly resolution SLA"),
            ("organizational_governance_and_culture", ("engineering_cost_visibility",), "Alert delivery"),
        ],
        "rec_body": "Tighten ML-driven anomaly thresholds across compute, storage, egress, and AI token workloads, routing alerts directly to owning engineering channels with a defined triage SLA and root-cause log.",
    },
    "2.1": {
        "signals": [
            ("workload_optimization", ("modern_architecture_adoption", "architecture_modernization"), "Modern architecture"),
            ("network_and_data_transfer", ("egress_spend_percentage",), "Network egress share"),
            ("network_and_data_transfer", ("cross_az_traffic_spend",), "Cross-AZ transfer"),
        ],
        "rec_body": "Embed FinOps cost-architecture checkpoints into Architecture Review Board gates, standardize ARM64/serverless IaC blueprints, and remediate high-chatter cross-AZ network paths.",
    },
    "2.2": {
        "signals": [
            ("workload_optimization", ("average_cpu_utilization",), "Average CPU utilization"),
            ("workload_optimization", ("compute_rightsizing_cadence",), "Rightsizing cadence"),
            ("workload_optimization", ("idle_resource_automation", "idle_and_orphaned_resource_cleanup"), "Idle automation"),
        ],
        "rec_body": "Replace manual rightsizing reviews with automated PR-driven recommendations, Kubernetes VPA/Karpenter bin-packing, and comprehensive cold-tier storage lifecycle policies.",
    },
    "2.3": {
        "signals": [
            ("rate_optimization", ("license_cost_optimization", "licensing_optimization"), "License optimization"),
            ("ai_and_data_platforms", ("data_warehouse_lakehouse_governance", "lakehouse_cost_governance"), "Data/SaaS platform governance"),
            ("rate_optimization", ("saas_license_reclamation",), "SaaS license reclamation"),
        ],
        "rec_body": "Expand Hybrid Benefit and BYOL coverage audits, tie SaaS/data-platform consumption quotas to active seat utilization, and integrate cloud marketplace purchases into FinOps renewal reviews.",
    },
    "2.4": {
        "signals": [
            ("rate_optimization", ("commitment_coverage_percentage",), "Commitment coverage"),
            ("rate_optimization", ("commitment_utilization_percentage",), "Commitment utilization"),
            ("rate_optimization", ("spot_preemptible_adoption",), "Spot/Preemptible adoption"),
        ],
        "rec_body": "Sustain >95% commitment utilization while extending reservations to steady-state managed databases, scaling Spot adoption on stateless batch pools, and tracking monthly Effective Savings Rate (ESR).",
    },
    "2.5": {
        "signals": [
            ("sustainability", ("emissions_tracking_status",), "Carbon emissions tracking"),
            ("sustainability", ("green_region_policy",), "Low-carbon region policy"),
        ],
        "rec_body": "Pair Scope 1–3 carbon intensity metrics directly with FinOps cost telemetry inside region-selection architecture gates and prioritize high-carbon idle workloads for rightsizing.",
    },
    "3.1": {
        "signals": [
            ("organizational_governance_and_culture", ("engineering_cost_visibility",), "Shift-left estimation"),
            ("budgeting_and_forecasting", ("forecasting_cadence",), "Planning cadence"),
        ],
        "rec_body": "Standardize multi-stage TCO estimation templates at project funding gates, mandate Infracost PR cost checks across all IaC repositories, and automate 60-day estimate-vs-actual reviews.",
    },
    "3.2": {
        "signals": [
            ("budgeting_and_forecasting", ("forecasting_cadence",), "Forecasting cadence"),
            ("budgeting_and_forecasting", ("historical_variance_percentage", "variance_percentage", "variance_threshold_percentage"), "Forecast variance"),
        ],
        "rec_body": "Blend automated ML time-series baselines with engineering product launch calendars and AI usage drivers to sustain sub-5% rolling forecast variance across business units.",
    },
    "3.3": {
        "signals": [
            ("budgeting_and_forecasting", ("budget_granularity",), "Budget granularity"),
            ("budgeting_and_forecasting", ("budget_alert_thresholds", "budget_alerting_mechanisms"), "Budget alerts"),
            ("budgeting_and_forecasting", ("historical_variance_percentage", "variance_percentage", "variance_threshold_percentage"), "Observed variance"),
        ],
        "rec_body": "Enforce granular per-application and cost-center budgets with automated forecast-based alert tiers (75%/90%/100%) and establish a lightweight mid-period budget adjustment workflow tied to business growth.",
    },
    "3.4": {
        "signals": [
            ("rate_optimization", ("commitment_coverage_percentage",), "Commitment coverage"),
            ("workload_optimization", ("average_cpu_utilization",), "Compute utilization"),
            ("network_and_data_transfer", ("egress_spend_percentage",), "Network egress ratio"),
        ],
        "rec_body": "Publish quarterly internal efficiency scorecards comparing business units on tagging compliance, ESR, and compute utilization, alongside published survey data with its source and date.",
    },
    "3.5": {
        "signals": [
            ("unit_economics_and_kpis", ("primary_unit_metrics",), "Primary unit metric"),
            ("unit_economics_and_kpis", ("additional_unit_metrics", "secondary_unit_metrics"), "Additional unit metrics"),
            ("unit_economics_and_kpis", ("cogs_vs_opex_classification",), "COGS/OPEX model"),
            ("ai_and_data_platforms", ("genai_unit_economics", "ai_unit_cost_metric"), "GenAI unit cost"),
        ],
        "rec_body": "Automate daily joins between FOCUS billing lines and product volume telemetry, embedding cost-per-order and cost-per-1k-AI-token targets directly into product margin reviews and engineering OKRs.",
    },
    "4.1": {
        "signals": [
            ("organizational_governance_and_culture", ("finops_operating_model",), "Operating model"),
            ("organizational_governance_and_culture", ("cross_functional_alignment",), "Executive steering"),
        ],
        "rec_body": "Scale embedded FinOps champions across 100% of product squads, codify executive RACI decision rights for urgent commitment/anomaly actions, and tie quarterly OKRs to unit margin outcomes.",
    },
    "4.2": {
        "signals": [
            ("organizational_governance_and_culture", ("finops_certified_practitioners_count", "focp_certified_engineers_count", "enablement_and_training"), "Certified talent"),
            ("organizational_governance_and_culture", ("finops_operating_model",), "Enablement hub"),
        ],
        "rec_body": "Expand FOCP certification across lead architects and finance partners, run persona-specific 60-minute FinOps workshops, and maintain a living internal playbook of cloud cost-design patterns.",
    },
    "4.3": {
        "signals": [
            ("cost_allocation_and_metadata", ("enforcement_mechanism",), "Preventative guardrails"),
            ("cost_allocation_and_metadata", ("account_subscription_structure",), "Landing zone scope"),
            ("organizational_governance_and_culture", ("service_allowlist_denylist_guardrails",), "Service allow/deny coverage"),
        ],
        "rec_body": "Codify policy-as-code guardrails (AWS SCPs, Azure Policy, GCP Org Policies, and CI/CD OPA/Checkov checks) covering mandatory tags, approved VM/GPU SKUs, and non-compliant exception workflows.",
    },
    "4.4": {
        "signals": [
            ("cost_allocation_and_metadata", ("shared_cost_allocation_model",), "Shared cost model"),
            ("cost_allocation_and_metadata", ("unallocated_spend_treatment",), "Unallocated overhead"),
        ],
        "rec_body": "Automate monthly cloud invoice reconciliation against FOCUS EffectiveCost, align Finance on commitment amortization accounting, and transition business-unit showback into automated ERP/GL chargeback.",
    },
    "4.5": {
        "signals": [
            ("organizational_governance_and_culture", ("cross_functional_alignment",), "Review cadence"),
            ("organizational_governance_and_culture", ("incentive_kpi_structures",), "KPI tracking"),
        ],
        "rec_body": "Institutionalize bi-annual 5-Lens re-assessments across core stakeholder cohorts, calibrate target states by business-unit ROI, and report quarterly gap-closure velocity to the Steering Committee.",
    },
    "4.6": {
        "signals": [
            ("organizational_governance_and_culture", ("executive_reporting_cadence",), "Executive reporting cadence"),
            ("organizational_governance_and_culture", ("dedicated_finops_headcount",), "Executive-sponsored headcount"),
        ],
        "rec_body": "Deliver concise monthly/quarterly executive dashboards tying cloud and AI spend to margin and growth targets, link major cloud and AI investments to executive business cases, and establish clear escalation/trade-off governance for innovation velocity vs. unit cost targets.",
    },
    "4.7": {
        "signals": [
            ("cost_allocation_and_metadata", ("focus_specification_alignment",), "Normalized billing platform"),
            ("ai_and_data_platforms", ("llm_model_routing_and_token_efficiency", "llm_prompt_caching_and_gateway"), "AI gateway and cost control"),
            ("organizational_governance_and_culture", ("engineering_cost_visibility", "iac_cost_estimation_in_cicd"), "Developer workflow tooling"),
        ],
        "rec_body": "Consolidate multi-cloud, Kubernetes, and GenAI visibility onto unified FOCUS datasets, route optimization alerts directly into engineering backlogs, and review annual tooling ROI against realized savings.",
    },
    "4.8": {
        "signals": [
            ("ai_and_data_platforms", ("gpu_utilization_tracking", "gpu_cluster_cost_attribution"), "AI/MLOps integration"),
            ("sustainability", ("green_region_policy",), "GreenOps alignment"),
            ("organizational_governance_and_culture", ("cross_functional_alignment",), "Cross-discipline forum"),
        ],
        "rec_body": "Link CMDB/ITAM application ownership records directly to cloud billing metadata, align FinOps forecasts with Procurement private-offer negotiations, and co-design cost/reliability guardrails with SRE and InfoSec.",
    },
}


# What a capability already at Run should do next. Used in place of the advancement
# guidance above, which tells Crawl/Walk teams to build what a Run team already has.
_RUN_STATE_NEXT_STEPS: Dict[str, str] = {
    "1.1": "Alert on late or incomplete billing feeds, and test each new provider feed against the FOCUS schema before it reaches reports.",
    "1.2": "Re-check allocation rules whenever a shared platform is added, and publish the remaining unallocated share each month.",
    "1.3": "Retire dashboards nobody uses, and review report definitions with Finance and Engineering twice a year.",
    "1.4": "Track false-positive rate and time to resolve, then retune thresholds for the noisiest services.",
    "2.1": "Refresh reference architectures as providers release new instance families, and record cost exceptions granted at design review.",
    "2.2": "Measure how many rightsizing recommendations are closed on time, and extend automation to the workloads still exempt.",
    "2.3": "Compare active use with entitlements before each renewal, and reclaim idle seats automatically where reclamation is still manual.",
    "2.4": "Re-forecast coverage before each commitment purchase, and report Effective Savings Rate alongside utilization.",
    "2.5": "Add carbon data to region-selection reviews, and report progress against the sustainability target each quarter.",
    "3.1": "Compare estimates with actuals 60 days after launch, and feed the differences back into the estimating templates.",
    "3.2": "Track forecast error by driver as well as in total, and bring launch dates and AI usage plans into each cycle.",
    "3.3": "Review alert thresholds after each budget cycle, and record why mid-period changes were approved.",
    "3.4": "Refresh external comparisons yearly, and retire measures that no longer lead to a decision.",
    "3.5": "Recalculate unit costs when products or pricing change, and give each unit metric a named business owner.",
    "4.1": "Rotate FinOps champions so knowledge does not sit with a few people, and review decision rights once a year.",
    "4.2": "Schedule certification renewals, and add role-based onboarding for new engineers and finance partners.",
    "4.3": "Report policy exceptions and their expiry dates, and extend guardrails to accounts and services not yet covered.",
    "4.4": "Reconcile invoices to allocated cost each month, and log disputes with their resolution time.",
    "4.5": "Score each capability individually at the next assessment, and track whether agreed gaps close on schedule.",
    "4.6": "Tie one or two cloud cost measures to each strategic investment, and review the trade-offs with executives quarterly.",
    "4.7": "Compare tooling cost with the savings it supports each year, and remove overlapping tools.",
    "4.8": "Agree shared measures with ITAM, SRE, Security and Procurement, and review them in one forum each quarter.",
}


# Capitalized words to keep when an answer option is written into a sentence.
_KEEP_CAPITALIZED = {
    "aws", "azure", "gcp", "google", "cloud run", "microsoft", "oracle", "kubernetes", "kubecost", "opencost",
    "lambda", "graviton", "graviton3", "ampere", "aurora", "snowflake", "databricks", "terraform", "infracost",
    "karpenter", "lakehouse", "excel", "jira", "slack", "power", "tableau", "looker",
}


def _in_sentence(value: str) -> str:
    """Rewrites a Title Case answer option ("Same Day (<8h)") the way it would read
    mid-sentence ("same day (<8h)"), keeping acronyms and product names. Text that
    is already ordinary prose is returned unchanged."""
    value = value.strip().rstrip(".")
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", value) if len(w) > 3]
    if not words or len(value) > 110 or sum(w[0].isupper() for w in words) < 0.6 * len(words):
        return value

    def lower(m: "re.Match[str]") -> str:
        w = m.group(0)
        return w if w.lower() in _KEEP_CAPITALIZED else w.lower()

    # Only plain Capitalized words; FOCUS, FinOps, GPU, ARM64 and similar are left alone.
    value = re.sub(r"(?<![A-Za-z0-9])[A-Z][a-z]+(?![A-Za-z0-9])", lower, value)

    def listed(m: "re.Match[str]") -> str:
        items = m.group(0).split(" + ")
        if len(items) < 2:
            return m.group(0)
        return ", ".join(items[:-1]) + " and " + items[-1]

    value = re.sub(r"[^()+;]+(?:\+[^()+;]+)+", listed, value)
    for name in ("Azure Policy", "Cloud SQL", "Cloud Run", "Savings Plans"):
        value = re.sub(re.escape(name), name, value, flags=re.IGNORECASE)
    return value


def _signal_value(label: str, value: str) -> str:
    """One captured value as sentence text, with the unit a bare number lacks."""
    if label == "Certified talent" and re.fullmatch(r"\d+", value):
        return f"{value} FOCP-certified practitioner{'' if value == '1' else 's'}"
    if label == "Anomaly resolution SLA" and re.fullmatch(r"\d+(?:\.\d+)?", value):
        return f"{value} hours"
    return _in_sentence(value)


def _signals_to_prose(signals: List[Tuple[str, str]]) -> str:
    """Turns captured (label, value) evidence into plain sentences, two facts each."""
    def name(label: str) -> str:
        # "Anomaly detection" -> "anomaly detection"; FOCUS, SaaS, AI/MLOps stay as they are.
        return label[0].lower() + label[1:] if re.match(r"[A-Z][a-z-]+(?![A-Za-z])", label) else label

    def clause(label: str, value: str) -> str:
        verb = "were" if re.search(r"[^s]s$", label) else "was"
        if not re.match(r"[$£€<>~]?\d", value):
            verb += " recorded as"
        return f"{name(label)} {verb} {_signal_value(label, value).rstrip('.')}"

    clauses = [clause(label, value) for label, value in signals]
    sentences: List[str] = []
    while clauses:
        # Two short facts share a sentence; a long one stands alone.
        take = 2 if len(clauses) > 1 and max(map(len, clauses[:2])) <= 130 else 1
        text = ", and ".join(clauses[:take])
        sentences.append(text[0].upper() + text[1:] + ".")
        clauses = clauses[take:]
    return " ".join(sentences)


def _collect_capability_signals(
    cap_id: str,
    legacy_domains: Dict[str, Dict[str, Any]],
) -> List[Tuple[str, str]]:
    """Extracts, as (label, value) pairs, only capability-specific telemetry indicators from `legacy_domains`
    so sibling capabilities never recycle unrelated bullets from a shared legacy domain."""
    spec = _CAPABILITY_SYNTHESIS_PROFILES.get(cap_id) or {}
    out: List[Tuple[str, str]] = []
    for dom_key, field_keys, label in spec.get("signals") or []:
        dom_dict = legacy_domains.get(dom_key)
        if not isinstance(dom_dict, dict):
            continue
        for fk in field_keys:
            val = dom_dict.get(fk)
            if isinstance(val, (str, int, float)) and str(val).strip():
                out.append((label, str(val).strip()))
                break
    return out


def _is_in_place(domains: Dict[str, Dict[str, Any]], domain: str, field: str, pattern: str) -> str:
    """The captured answer when it says this control is already running, else ""."""
    value = str((domains.get(domain) or {}).get(field) or "").strip()
    if re.search(r"\b(?:no|not|none|planned|partial|pilot|manual)\b", value, re.IGNORECASE):
        return ""
    return value if re.search(pattern, value, re.IGNORECASE) else ""


# Default guidance assumes a control is missing. Where the captured answers say it is
# already running, these replace it, so the report never tells a client to switch on
# something it has just described as live. {value} is the captured answer.
# capability -> [(default action title, (domain, field, pattern), title, detail)]
_IN_PLACE_ACTIONS: Dict[str, List[Tuple[str, Tuple[str, str, str], str, str]]] = {
    "1.1": [(
        "Standardize on FOCUS Schema",
        ("cost_allocation_and_metadata", "focus_specification_alignment", r"implemented|production"),
        "Extend FOCUS Coverage", "Bring any provider, SaaS, or AI feed still outside the FOCUS dataset into it.",
    )],
    "1.4": [(
        "Activate ML Anomaly Detection",
        ("budgeting_and_forecasting", "budget_alerting_mechanisms", r"anomaly"),
        "Tune Anomaly Thresholds", "Review false alarms and missed spikes by service, then adjust thresholds for the noisiest ones.",
    ), (
        "Establish Triage SLAs",
        ("budgeting_and_forecasting", "anomaly_resolution_sla_hours", r"\d"),
        "Measure the Triage SLA", "Report how often alerts are resolved within the recorded time ({value}), and why the others were not.",
    )],
    "2.2": [(
        "Automate Non-Prod Scheduling",
        ("workload_optimization", "non_prod_scheduling_percentage", r"^\s*(?:[89]\d|100)(?:\.\d+)?\s*%?\s*$"),
        "Review Scheduling Exceptions", "List the non-production environments still running out of hours, with an owner and reason for each.",
    ), (
        "Automate Orphaned Storage Cleanup",
        ("workload_optimization", "idle_and_orphaned_resource_cleanup", r"automated"),
        "Extend Storage Tiering", "Check backup and object-storage retention for data that can move to a colder tier.",
    )],
    "2.5": [(
        "Ingest Cloud Carbon Telemetry",
        ("sustainability", "emissions_tracking_status", r"automated"),
        "Use Carbon Data in Decisions", "Add the carbon data already collected to architecture and region-selection reviews.",
    )],
    "3.2": [(
        "Adopt Rolling Monthly Forecasts",
        ("budgeting_and_forecasting", "forecasting_cadence", r"rolling"),
        "Review Forecast Accuracy by Driver", "Compare each driver with its outcome every cycle, and correct the ones that miss most.",
    )],
    "3.5": [(
        "Define Canonical Unit Metrics",
        ("unit_economics_and_kpis", "primary_unit_metrics", r"\S"),
        "Assign Unit Metric Owners", "Give each unit metric already tracked a named business owner and a target.",
    ), (
        "Automate Business-Telemetry Joins",
        ("unit_economics_and_kpis", "unit_economic_tracking_maturity", r"automated"),
        "Reconcile Unit Costs", "Reconcile the automated unit costs to billed cost each month, and explain the differences.",
    )],
    "4.1": [(
        "Charter a Formal FinOps CoE",
        ("organizational_governance_and_culture", "dedicated_finops_function_status", r"chartered|dedicated"),
        "Review the FinOps Mandate", "Check once a year that the team's mandate and funding still match its workload.",
    ), (
        "Institute Monthly Steering Cadence",
        ("organizational_governance_and_culture", "cross_functional_alignment", r"monthly"),
        "Track Steering Decisions", "Record the decisions made at each steering meeting, with an owner and due date.",
    )],
    "4.4": [(
        "Automate Invoice Reconciliation",
        ("cost_allocation_and_metadata", "billing_data_normalization", r"automated reconciliation"),
        "Clear Reconciliation Exceptions", "Log each invoice line the automated process cannot match, with an owner and a resolution date.",
    )],
}

# The same for the recommendation text.
_IN_PLACE_RECOMMENDATIONS: Dict[str, Tuple[Tuple[str, str, str], str]] = {
    "1.4": (
        ("budgeting_and_forecasting", "budget_alerting_mechanisms", r"anomaly"),
        "Tune the anomaly detection already running, service by service, and report how many alerts are resolved within the agreed time.",
    ),
    "2.5": (
        ("sustainability", "emissions_tracking_status", r"automated"),
        "Use the carbon data already reported when choosing regions and reviewing architectures, and rightsize the idle workloads with the highest emissions first.",
    ),
    "3.5": (
        ("unit_economics_and_kpis", "unit_economic_tracking_maturity", r"automated"),
        "Bring the unit costs already tracked into product margin reviews and engineering objectives, each with a named owner and a target.",
    ),
    "4.4": (
        ("cost_allocation_and_metadata", "billing_data_normalization", r"automated reconciliation"),
        "Build on the automated reconciliation: agree with Finance how commitments are amortized, then move business units from showback to chargeback.",
    ),
}


def _default_action_items(cap_def: Dict[str, Any], domains: Dict[str, Dict[str, Any]]) -> List[Tuple[str, str]]:
    """The framework's action items, minus advice to build what is already running."""
    replacements = {}
    for title, check, new_title, detail in _IN_PLACE_ACTIONS.get(cap_def["id"], []):
        value = _is_in_place(domains, *check)
        if value:
            replacements[title] = (new_title, detail.replace("{value}", _in_sentence(value)))
    return [replacements.get(item[0], item) for item in cap_def["default_action_items"]]


def _default_recommendation(cap_id: str, domains: Dict[str, Dict[str, Any]]) -> str:
    check, text = _IN_PLACE_RECOMMENDATIONS.get(cap_id, (None, ""))
    if check and _is_in_place(domains, *check):
        return text
    return _CAPABILITY_SYNTHESIS_PROFILES[cap_id]["rec_body"]


def _provisional_run_reason(signals: List[Tuple[str, str]]) -> str:
    """Why a Run rating taken from the wider domain needs checking, or "" when the
    evidence for this capability does not contradict it."""
    if not signals:
        return "no evidence captured for this capability"
    weak = [
        label for label, value in signals
        if re.search(r"\b(?:partial|manual|informational|informal|ad[- ]hoc|limited|reactive)\b", value, re.IGNORECASE)
    ]
    if not weak:
        return ""
    names = [w if re.match(r"[A-Z]{2}|SaaS", w) else w[0].lower() + w[1:] for w in weak]
    return f"{', '.join(names)} {'is' if len(names) == 1 else 'are'} partial or manual"


_EXTRA_LEGACY_DOMAIN_FALLBACKS: Dict[str, Tuple[str, ...]] = {
    # 2.1 "Architecting for Cloud" legitimately overlaps network/egress
    # signals (egress_spend_percentage, cross_az_traffic_spend -- see its
    # own _CAPABILITY_SYNTHESIS_PROFILES entry). 2.2 "Workload Optimization"
    # does NOT have a comparable overlap with ai_and_data_platforms (its
    # synthesis profile only references rightsizing/idle-resource fields) --
    # that fallback was removed: it misattributed AI-platform data/narrative
    # to workload-rightsizing maturity whenever only domains.ai_and_data_platforms
    # was captured.
    "2.1": ("network_and_data_transfer",),
}


def resolve_finops_framework_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    """Resolves a normalized 4-Domain / 22-Capability FinOps Foundation maturity
    profile strictly from data captured in ``finops_data.json``.

    Priority per capability:
    1. Explicit ``capabilities`` entries
    2. ``lens_assessments`` (converted from 0-20 scale to 0-5 scale)
    3. ``maturity_matrix`` entries
    4. ``domains`` legacy keys (``cost_allocation_and_metadata``, ``rate_optimization``, etc.)

    Capabilities with no captured assessment evidence are marked ``assessed=False``
    with ``None`` scores and empty narratives so partial assessments are never
    padded or diluted with fabricated numbers.
    """
    data = with_standard_capability_fields(data)
    exec_sum = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

    explicit_exec_cur: Optional[float] = None
    if isinstance(exec_sum.get("maturity_score"), (int, float)):
        explicit_exec_cur = round(min(5.0, max(0.0, float(exec_sum["maturity_score"]))), 1)
    elif has_captured_value(exec_sum.get("overall_maturity")):
        explicit_exec_cur = _maturity_label_to_score(exec_sum.get("overall_maturity"), default=0.0)
        if explicit_exec_cur <= 0.0:
            explicit_exec_cur = None

    explicit_exec_tgt: Optional[float] = None
    if isinstance(exec_sum.get("target_maturity_score"), (int, float)):
        explicit_exec_tgt = round(min(5.0, max(0.0, float(exec_sum["target_maturity_score"]))), 1)

    target_hint = explicit_exec_tgt if explicit_exec_tgt is not None else (
        min(4.6, round(explicit_exec_cur + 1.5, 1)) if explicit_exec_cur is not None else 3.7
    )

    legacy_domains = normalize_captured_domains(data)

    # Index explicit capability entries by lowercase name / id
    explicit_caps: Dict[str, Dict[str, Any]] = {}
    for c in (data.get("capabilities") or []):
        if isinstance(c, dict):
            for key_field in ("capability", "name", "id"):
                val = str(c.get(key_field) or "").strip().lower()
                # An unrated row (an Excel question for the same capability) must not hide a rating.
                if val and (has_current_rating(c) or not has_current_rating(explicit_caps.get(val))):
                    explicit_caps[val] = c

    # Index lens assessments by lowercase capability (averaging across cohorts if multiple)
    lens_by_cap: Dict[str, List[Tuple[float, float, str]]] = {}
    for la in (data.get("lens_assessments") or []):
        if not isinstance(la, dict):
            continue
        cap_name = str(la.get("capability") or "").strip().lower()
        c5, t5 = _extract_lens_totals(la)
        if cap_name and c5 is not None:
            note = str(la.get("notes") or la.get("comments") or "").strip()
            lens_by_cap.setdefault(cap_name, []).append((c5, t5 if t5 is not None else min(4.8, round(c5 + 1.2, 1)), note))

    # Index maturity_matrix entries
    matrix_items = [m for m in (data.get("maturity_matrix") or []) if isinstance(m, dict) and has_captured_value(m)]

    # Resolve percentage-normalized capability & domain weights
    resolved_weights = resolve_weights(data)
    cap_weight_map = resolved_weights["capability_weights"]
    dom_weight_map = resolved_weights["domain_weights"]

    # Build normalized domain -> capabilities tree
    resolved_domains: List[Dict[str, Any]] = []
    all_current_pairs: List[Tuple[float, float]] = []
    all_target_pairs: List[Tuple[float, float]] = []
    all_benchmark_pairs: List[Tuple[float, float]] = []

    for dom_def in FINOPS_FRAMEWORK_DOMAINS:
        dom_caps: List[Dict[str, Any]] = []
        for idx, cap_def in enumerate(dom_def["capabilities"]):
            cap_name_lower = cap_def["name"].lower()
            aliases = [cap_name_lower, cap_def["id"].lower()] + [a.lower() for a in cap_def["aliases"]]

            # 1. Explicit capability entry
            explicit = None
            for a in aliases:
                if a in explicit_caps:
                    explicit = explicit_caps[a]
                    break

            # 2. Matching lens assessments
            lens_matches: List[Tuple[float, float, str]] = []
            for l_name, entries in lens_by_cap.items():
                if l_name == cap_name_lower or any(a in l_name or l_name in a for a in aliases if len(a) >= 4):
                    lens_matches.extend(entries)

            # 3. Matching maturity_matrix item
            matrix_match = None
            for m in matrix_items:
                m_text = f"{m.get('name', '')} {m.get('domain', '')}".lower()
                if any(a in m_text for a in aliases if len(a) >= 4):
                    matrix_match = m
                    break

            # 4. Legacy domain dict (primary legacy key or extra fallback key for Network/AI)
            legacy_dom = legacy_domains.get(cap_def["legacy_domain"], {})
            if not legacy_dom:
                for extra_key in _EXTRA_LEGACY_DOMAIN_FALLBACKS.get(cap_def["id"], ()):
                    if extra_key in legacy_domains:
                        legacy_dom = legacy_domains[extra_key]
                        break

            # Determine whether this capability was actually assessed
            legacy_maturity = legacy_dom.get("maturity") or legacy_dom.get("maturity_level")
            override_raw = str((explicit or {}).get("assessor_override_maturity") or "").strip()
            override_is_na = override_raw.lower() in ("n/a", "na", "not applicable")
            explicit_has_score = bool(
                explicit
                and not override_is_na
                and (
                    explicit.get("current_score") is not None
                    or has_captured_value(explicit.get("current_maturity"))
                    or has_captured_value(explicit.get("assessor_override_maturity"))
                )
            )
            matrix_has_score = bool(
                matrix_match
                and (
                    matrix_match.get("score") is not None
                    or has_captured_value(matrix_match.get("current_level"))
                )
            )
            legacy_has_maturity = bool(legacy_dom and has_captured_value(legacy_maturity))

            assessed = bool(explicit_has_score or lens_matches or matrix_has_score or legacy_has_maturity)
            if override_is_na or (explicit and explicit.get("assessed") is False):
                assessed = False

            cap_w = float(cap_weight_map.get(cap_def["name"], 4.5))
            benchmark = round(float(explicit.get("industry_benchmark", cap_def["benchmark"])), 1) if explicit else cap_def["benchmark"]

            if not assessed:
                dom_caps.append({
                    "id": cap_def["id"],
                    "name": cap_def["name"],
                    "short_name": cap_def["short_name"],
                    "domain_number": dom_def["number"],
                    "domain_title": dom_def["title"],
                    "definition": cap_def["definition"],
                    "assessed": False,
                    "weight_pct": round(cap_w, 2),
                    "current_score": None,
                    "target_score": None,
                    "gap": None,
                    "industry_benchmark": benchmark,
                    "current_maturity": None,
                    "target_maturity": None,
                    "current_situation": "",
                    "recommendation": "",
                    "action_items": [],
                    "benefits": [],
                })
                continue

            current_score: float
            override_applied = False
            override_rationale = ""
            rating_inherited = False
            if explicit and has_captured_value(explicit.get("assessor_override_maturity")):
                current_score = _maturity_label_to_score(explicit.get("assessor_override_maturity"), default=2.5)
                override_applied = True
                override_rationale = str(explicit.get("override_rationale") or "").strip()
            elif explicit and explicit.get("current_score") is not None:
                current_score = round(min(5.0, max(0.0, float(explicit["current_score"]))), 1)
            elif explicit and has_captured_value(explicit.get("current_maturity")):
                current_score = _maturity_label_to_score(explicit.get("current_maturity"), default=2.5)
            elif lens_matches:
                current_score = round(sum(x[0] for x in lens_matches) / len(lens_matches), 1)
            elif matrix_match and matrix_match.get("score") is not None:
                current_score = round(min(5.0, max(0.0, float(matrix_match["score"]))), 1)
            elif matrix_match and has_captured_value(matrix_match.get("current_level")):
                current_score = _maturity_label_to_score(matrix_match.get("current_level"), default=2.5)
            else:
                # Use the exact captured legacy domain score — never inject synthetic index-based ±0.2 jitter.
                rating_inherited = True
                base = _maturity_label_to_score(legacy_maturity, default=2.5)
                current_score = round(min(4.8, max(0.8, base)), 1)

            if explicit and explicit.get("target_score") is not None:
                target_score = round(min(5.0, max(0.0, float(explicit["target_score"]))), 1)
            elif explicit and has_captured_value(explicit.get("target_maturity")):
                target_score = _maturity_label_to_score(explicit.get("target_maturity"), default=min(4.8, current_score + 0.9))
            elif lens_matches:
                target_score = round(sum(x[1] for x in lens_matches) / len(lens_matches), 1)
            elif matrix_match and has_captured_value(matrix_match.get("target_level")):
                t_val = _maturity_label_to_score(matrix_match.get("target_level"), target_hint)
                target_score = round(max(current_score + 0.5, t_val), 1)
            else:
                target_score = round(min(4.8, max(current_score + 0.9, target_hint)), 1)

            # Current situation narrative (strictly capability-specific)
            current_situation = ""
            if explicit and explicit.get("current_situation"):
                current_situation = str(explicit["current_situation"])
            else:
                parts: List[str] = []
                if lens_matches:
                    notes = [n for _, _, n in lens_matches if n]
                    if notes:
                        parts.append(" ".join(dict.fromkeys(notes)))
                if matrix_match and matrix_match.get("observations"):
                    obs_txt = str(matrix_match["observations"])
                    if obs_txt not in " ".join(parts):
                        parts.append(obs_txt)
                if not parts:
                    # The score table above this text already gives the rating, so say only what was captured.
                    cap_signals = _collect_capability_signals(cap_def["id"], legacy_domains)
                    if cap_signals:
                        parts.append(_signals_to_prose(cap_signals[:4]))
                    elif rating_inherited and legacy_dom.get("findings"):
                        parts.append(
                            f"No evidence specific to {cap_def['name']} was captured. The finding for its wider "
                            f"cloud domain is: {str(legacy_dom['findings']).strip()}"
                        )
                    elif rating_inherited:
                        parts.append(
                            f"No evidence specific to {cap_def['name']} was captured. "
                            "Its rating comes from the wider cloud domain."
                        )
                    else:
                        parts.append(f"A rating was captured for {cap_def['name']}, but no supporting evidence.")
                current_situation = " ".join(parts)

            if override_applied and override_rationale:
                current_situation = (
                    f"{current_situation} [Assessor override to {score_to_maturity(current_score)}: {override_rationale}]"
                ).strip()

            # Recommendation narrative (tailored per assessed capability; Run-maturity capabilities
            # receive their own next step rather than Crawl/Walk implementation guidance)
            recommendation = ""
            is_run_capability = current_score >= _MATURITY_RUN_THRESHOLD
            if explicit and explicit.get("recommendation"):
                recommendation = str(explicit["recommendation"])
            elif is_run_capability:
                recommendation = _RUN_STATE_NEXT_STEPS[cap_def["id"]]
            else:
                recommendation = _default_recommendation(cap_def["id"], legacy_domains)

            # Action items (avoid injecting Crawl/Walk "implement from scratch" defaults on Run capabilities)
            if explicit and explicit.get("action_items"):
                raw_actions = explicit.get("action_items")
            elif is_run_capability:
                raw_actions = []
            else:
                raw_actions = _default_action_items(cap_def, legacy_domains)
            action_items: List[Tuple[str, str]] = []
            for item in raw_actions:
                if isinstance(item, dict):
                    action_items.append((str(item.get("title", "")), str(item.get("detail") or item.get("description") or "")))
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    action_items.append((str(item[0]), str(item[1])))
                else:
                    s = str(item)
                    if ":" in s:
                        t, d = s.split(":", 1)
                        action_items.append((t.strip(), d.strip()))
                    else:
                        action_items.append(("", s.strip()))

            # Benefits (avoid projecting Crawl/Walk percentage savings onto Run capabilities)
            if explicit and explicit.get("benefits"):
                raw_benefits = explicit.get("benefits")
            elif is_run_capability:
                raw_benefits = []
            else:
                raw_benefits = cap_def["default_benefits"]
            benefits: List[Tuple[str, str]] = []
            for item in raw_benefits:
                if isinstance(item, dict):
                    detail = str(item.get("detail") or item.get("description") or "")
                    if has_captured_value(item.get("basis")):
                        detail = f"{detail} Basis: {str(item['basis']).strip()}".strip()
                    benefits.append((str(item.get("title", "")), detail))
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    benefits.append((str(item[0]), str(item[1])))
                else:
                    s = str(item)
                    if ":" in s:
                        t, d = s.split(":", 1)
                        benefits.append((t.strip(), d.strip()))
                    else:
                        benefits.append(("", s.strip()))

            signals = _collect_capability_signals(cap_def["id"], legacy_domains)
            cap_entry = {
                "id": cap_def["id"],
                "name": cap_def["name"],
                "short_name": cap_def["short_name"],
                "domain_number": dom_def["number"],
                "domain_title": dom_def["title"],
                "definition": cap_def["definition"],
                "assessed": True,
                "weight_pct": round(cap_w, 2),
                "current_score": current_score,
                "target_score": target_score,
                "gap": round(target_score - current_score, 1),
                "industry_benchmark": benchmark,
                "current_maturity": score_to_maturity(current_score),
                "target_maturity": score_to_maturity(target_score),
                "current_situation": current_situation,
                "recommendation": recommendation,
                "action_items": action_items,
                "benefits": benefits,
                "override_applied": override_applied,
                "override_rationale": override_rationale,
                # True when no capability-level score was captured, so the rating is the
                # whole cloud domain's Crawl/Walk/Run level and siblings share it.
                "rating_inherited": rating_inherited,
                # A Run capability with no narrative of its own: the report lists these
                # in one table instead of a near-empty page each.
                "run_state_summary": is_run_capability and not any(
                    (explicit or {}).get(k)
                    for k in ("current_situation", "recommendation", "action_items", "benefits")
                ),
                "evidence": [f"{label}: {_signal_value(label, value)}" for label, value in signals[:4]],
                # Generic framework benefits are not evidence about this client, so the report
                # prints only the ones the assessment captured.
                "benefits_captured": bool(explicit and explicit.get("benefits")),
                "provisional_reason": (
                    _provisional_run_reason(signals) if rating_inherited and is_run_capability else ""
                ),
            }
            dom_caps.append(cap_entry)
            all_current_pairs.append((current_score, cap_w))
            all_target_pairs.append((target_score, cap_w))
            all_benchmark_pairs.append((benchmark, cap_w))

        assessed_dom_caps = [c for c in dom_caps if c["assessed"] and c["current_score"] is not None]
        dom_cur_val = compute_weighted_average([(c["current_score"], c["weight_pct"]) for c in assessed_dom_caps])
        dom_tgt_val = compute_weighted_average([(c["target_score"], c["weight_pct"]) for c in assessed_dom_caps])
        dom_bench_val = compute_weighted_average([(c["industry_benchmark"], c["weight_pct"]) for c in assessed_dom_caps])
        dom_assessed = bool(assessed_dom_caps)
        dom_cur = round(dom_cur_val, 1) if dom_cur_val is not None else None
        dom_tgt = round(dom_tgt_val, 1) if dom_tgt_val is not None else None
        dom_bench = round(dom_bench_val, 1) if dom_bench_val is not None else None

        resolved_domains.append({
            "number": dom_def["number"],
            "key": dom_def["key"],
            "title": dom_def["title"],
            "short_label": dom_def["short_label"],
            "overview_label": dom_def["overview_label"],
            "description": dom_def["description"],
            "assessed": dom_assessed,
            "assessed_capability_count": len(assessed_dom_caps),
            "weight_pct": round(float(dom_weight_map.get(dom_def["key"], 25.0)), 1),
            "current_score": dom_cur,
            "target_score": dom_tgt,
            "industry_benchmark": dom_bench,
            "current_maturity": score_to_maturity(dom_cur) if dom_cur is not None else None,
            "target_maturity": score_to_maturity(dom_tgt) if dom_tgt is not None else None,
            "capabilities": dom_caps,
        })

    w_cur_calc = compute_weighted_average(all_current_pairs)
    w_tgt_calc = compute_weighted_average(all_target_pairs)
    w_bench_calc = compute_weighted_average(all_benchmark_pairs)
    unweighted_cur: Optional[float] = (
        round(sum(v for v, _ in all_current_pairs) / len(all_current_pairs), 1)
        if all_current_pairs
        else explicit_exec_cur
    )

    has_capability_signals = bool(all_current_pairs)
    if has_capability_signals and w_cur_calc is not None:
        overall_current: Optional[float] = round(w_cur_calc, 1)
    else:
        overall_current = explicit_exec_cur

    if has_capability_signals and w_tgt_calc is not None:
        overall_target: Optional[float] = round(w_tgt_calc, 1)
    else:
        overall_target = explicit_exec_tgt

    if isinstance(exec_sum.get("industry_benchmark_score"), (int, float)):
        overall_benchmark: Optional[float] = round(float(exec_sum["industry_benchmark_score"]), 1)
    elif w_bench_calc is not None:
        overall_benchmark = round(w_bench_calc, 1)
    elif overall_current is not None:
        overall_benchmark = 2.6
    else:
        overall_benchmark = None

    overall_cur_mat: Optional[str] = None
    if has_capability_signals and overall_current is not None:
        overall_cur_mat = score_to_maturity(overall_current)
    elif has_captured_value(exec_sum.get("overall_maturity")):
        overall_cur_mat = str(exec_sum["overall_maturity"]).strip()
    elif overall_current is not None:
        overall_cur_mat = score_to_maturity(overall_current)

    overall_tgt_mat = score_to_maturity(overall_target) if overall_target is not None else None

    return {
        "overall_current": overall_current,
        "overall_target": overall_target,
        "overall_benchmark": overall_benchmark,
        "weighted_calculated_current": round(w_cur_calc, 1) if w_cur_calc is not None else overall_current,
        "unweighted_current": unweighted_cur,
        "overall_current_maturity": overall_cur_mat,
        "overall_target_maturity": overall_tgt_mat,
        "assessed_capability_count": len(all_current_pairs),
        "total_capability_count": sum(len(d["capabilities"]) for d in resolved_domains),
        "assessed_domain_count": sum(1 for d in resolved_domains if d["assessed"]),
        "has_maturity_scores": overall_current is not None,
        "weights": resolved_weights,
        "weights_note": format_domain_weights_note(resolved_weights),
        "domains": resolved_domains,
        "public_sector_scope": has_public_sector_scope(data),
    }


# ==============================================================================
# MATPLOTLIB VISUAL RENDERERS (FINOPS FOUNDATION-COMPLIANT GRAPHICS)
# ==============================================================================

def _draw_semi_gauge(
    ax: Any,
    cx: float,
    cy: float,
    radius: float,
    value: float,
    color: str,
    label_line1: str,
    label_line2: str = "",
    benchmark: Optional[float] = None,
    max_val: float = 5.0,
    font_scale: float = 1.0,
) -> None:
    """Draws a crisp semi-circular maturity gauge (0 to 5) with optional industry benchmark tick."""
    width = radius * 0.34
    # Background track (180 -> 0 degrees)
    bg_wedge = Wedge((cx, cy), radius, 0, 180, width=width, facecolor=HEX_GAUGE_BG, edgecolor="none", zorder=2)
    ax.add_patch(bg_wedge)

    # Value arc (starts at 180 deg = left, sweeps clockwise toward 0 deg = right)
    clamped = max(0.0, min(max_val, value))
    sweep = (clamped / max_val) * 180.0
    if sweep > 0.5:
        val_wedge = Wedge(
            (cx, cy), radius, 180.0 - sweep, 180.0,
            width=width, facecolor=color, edgecolor="none", zorder=3,
        )
        ax.add_patch(val_wedge)

    # Subtle segment dividers aligned with canonical Crawl / Walk / Run thresholds (2.3 and 3.8)
    for divider_val in (2.3, 3.8):
        ang = math.radians(180.0 - (divider_val / max_val) * 180.0)
        x0 = cx + (radius - width) * math.cos(ang)
        y0 = cy + (radius - width) * math.sin(ang)
        x1 = cx + radius * math.cos(ang)
        y1 = cy + radius * math.sin(ang)
        ax.plot([x0, x1], [y0, y1], color="#FFFFFF", linewidth=1.2 * font_scale, zorder=4)

    # Industry benchmark needle tick
    if benchmark is not None:
        b_clamped = max(0.0, min(max_val, benchmark))
        b_ang = math.radians(180.0 - (b_clamped / max_val) * 180.0)
        bx0 = cx + (radius - width - radius * 0.06) * math.cos(b_ang)
        by0 = cy + (radius - width - radius * 0.06) * math.sin(b_ang)
        bx1 = cx + (radius + radius * 0.07) * math.cos(b_ang)
        by1 = cy + (radius + radius * 0.07) * math.sin(b_ang)
        ax.plot([bx0, bx1], [by0, by1], color=HEX_BENCHMARK_DARK, linewidth=1.8 * font_scale, zorder=5)

    # Score numeral centered inside arc
    ax.text(
        cx, cy + radius * 0.14, f"{value:.1f}",
        ha="center", va="bottom",
        fontsize=15 * font_scale, fontweight="bold", color=HEX_NAVY, zorder=6,
    )
    if label_line1:
        ax.text(
            cx, cy - radius * 0.16, label_line1,
            ha="center", va="top",
            fontsize=6.8 * font_scale, fontweight="bold", color=HEX_SLATE, zorder=6,
        )
    if label_line2:
        ax.text(
            cx, cy - radius * 0.40, label_line2,
            ha="center", va="top",
            fontsize=6.0 * font_scale, color=HEX_LIGHT_TEXT, zorder=6,
        )


@_literal_text
def render_domains_capabilities_map(out_path: str) -> str:
    """Renders the FinOps Foundation 4 Domains x 22 Capabilities visual map PNG
    (matching the clean pillar layout of the FinOps Foundation Framework)."""
    fig, ax = plt.subplots(figsize=(10.5, 4.4), dpi=240)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 46)
    ax.axis("off")

    # Top title bar
    ax.text(1.5, 44.0, "FinOps Foundation Domains & Capabilities", fontsize=11.5, fontweight="bold", color=HEX_NAVY, va="center")
    ax.text(98.5, 44.0, "FinOps Framework (CC BY 4.0)", fontsize=8.5, fontweight="bold", color=HEX_DOMAIN_BLUE, ha="right", va="center")

    # Top row: 3 domains side-by-side — derived from the canonical 2026 taxonomy registry
    def _map_caps(domain_key: str) -> List[str]:
        return [c.map_label for c in FINOPS_CAPABILITIES if c.domain_key == domain_key]

    top_domains = [
        (DOMAIN_BY_KEY["understand_usage_and_cost"].map_label, 1.5, 30.0, _map_caps("understand_usage_and_cost"), 1),
        (DOMAIN_BY_KEY["quantify_business_value"].map_label, 33.5, 31.5, _map_caps("quantify_business_value"), 2),
        (DOMAIN_BY_KEY["optimize_usage_and_cost"].map_label, 67.0, 31.5, _map_caps("optimize_usage_and_cost"), 2),
    ]

    label_groups: List[Tuple[list, float]] = []
    for title, x0, width, caps, cols in top_domains:
        # Outer box
        outer = FancyBboxPatch(
            (x0, 18.0), width, 23.5,
            boxstyle="round,pad=0.3,rounding_size=0.8",
            facecolor="#F8FAFC", edgecolor=HEX_BORDER, linewidth=1.0, zorder=1,
        )
        ax.add_patch(outer)
        # Header band
        hdr = FancyBboxPatch(
            (x0, 35.2), width, 6.3,
            boxstyle="round,pad=0.3,rounding_size=0.8",
            facecolor=HEX_DOMAIN_BLUE, edgecolor="none", zorder=2,
        )
        ax.add_patch(hdr)
        ax.text(
            x0 + width / 2, 38.35, title,
            ha="center", va="center", fontsize=8.8, fontweight="bold", color="#FFFFFF", zorder=3,
        )

        # Capabilities inside
        rows_count = math.ceil(len(caps) / cols)
        cell_w = (width - 2.0) / cols
        cell_h = 15.6 / max(rows_count, 3)
        labels = []
        for i, cap in enumerate(caps):
            r = i // cols if cols > 1 else i
            c = i % cols if cols > 1 else 0
            cx = x0 + 1.0 + c * cell_w
            cy = 33.8 - (r + 1) * cell_h
            pill = FancyBboxPatch(
                (cx + 0.3, cy + 0.45), cell_w - 0.6, cell_h - 0.8,
                boxstyle="round,pad=0.15,rounding_size=0.5",
                facecolor="#FFFFFF", edgecolor="#DBEAFE", linewidth=0.8, zorder=2,
            )
            ax.add_patch(pill)
            # Accent dot
            dot = patches.Circle((cx + 1.15, cy + cell_h / 2 + 0.05), 0.45, facecolor=HEX_CURRENT_BLUE, zorder=3)
            ax.add_patch(dot)
            labels.append(ax.text(
                cx + 2.0, cy + cell_h / 2 + 0.05, cap,
                ha="left", va="center", fontsize=6.55 if cols > 1 else 7.2, fontweight="bold", color=HEX_SLATE, zorder=3,
            ))
        label_groups.append((labels, cell_w - 2.9))

    # Bottom full-width domain: Manage the FinOps Practice (8 capabilities, 4x2 grid)
    bx0, bw = 1.5, 97.0
    outer_b = FancyBboxPatch(
        (bx0, 1.5), bw, 14.5,
        boxstyle="round,pad=0.3,rounding_size=0.8",
        facecolor="#F8FAFC", edgecolor=HEX_BORDER, linewidth=1.0, zorder=1,
    )
    ax.add_patch(outer_b)
    hdr_b = FancyBboxPatch(
        (bx0, 11.4), bw, 4.6,
        boxstyle="round,pad=0.3,rounding_size=0.8",
        facecolor=HEX_DOMAIN_BLUE, edgecolor="none", zorder=2,
    )
    ax.add_patch(hdr_b)
    ax.text(
        bx0 + bw / 2, 13.7, "Manage the FinOps Practice",
        ha="center", va="center", fontsize=9.2, fontweight="bold", color="#FFFFFF", zorder=3,
    )

    practice_caps = _map_caps("manage_finops_practice")
    p_cols = 4
    p_cell_w = (bw - 2.4) / p_cols
    p_cell_h = 4.4
    for i, cap in enumerate(practice_caps):
        r = i // p_cols
        c = i % p_cols
        cx = bx0 + 1.2 + c * p_cell_w
        cy = 10.6 - (r + 1) * p_cell_h
        pill = FancyBboxPatch(
            (cx + 0.35, cy + 0.35), p_cell_w - 0.7, p_cell_h - 0.7,
            boxstyle="round,pad=0.15,rounding_size=0.5",
            facecolor="#FFFFFF", edgecolor="#DBEAFE", linewidth=0.8, zorder=2,
        )
        ax.add_patch(pill)
        dot = patches.Circle((cx + 1.5, cy + p_cell_h / 2), 0.55, facecolor=HEX_TARGET_GREEN, zorder=3)
        ax.add_patch(dot)
        ax.text(
            cx + 2.6, cy + p_cell_h / 2, cap,
            ha="left", va="center", fontsize=7.3, fontweight="bold", color=HEX_SLATE, zorder=3,
        )

    plt.tight_layout(pad=0.2)
    for labels, room in label_groups:  # after layout: it changes how wide a cell is
        _shrink_text_to_width(ax, labels, room)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=240, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


@_literal_text
def render_executive_maturity_overview(profile: Dict[str, Any], out_path: str) -> str:
    """Renders the two-panel Executive Summary visual (matching PDF Page 3):
    - Left panel: Crawl -> Walk -> Run progression + Current & Target semi-gauges vs. Illustrative Reference Benchmark
    - Right panel: 4-Domain Overview horizontal bar chart (Current vs. Target) with Crawl/Walk/Run axis."""
    fig = plt.figure(figsize=(10.4, 4.1), dpi=240)
    fig.patch.set_facecolor("#FFFFFF")

    # Left panel: Overall Gauges
    ax_l = fig.add_axes([0.01, 0.04, 0.46, 0.92])
    ax_l.set_xlim(0, 100)
    ax_l.set_ylim(0, 82)
    ax_l.axis("off")

    card_l = FancyBboxPatch(
        (1, 1), 98, 80,
        boxstyle="round,pad=0.4,rounding_size=2.2",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.2, zorder=1,
    )
    ax_l.add_patch(card_l)

    ax_l.text(50, 74.5, "FINOPS MATURITY ASSESSMENT", ha="center", va="center", fontsize=11.5, fontweight="bold", color=HEX_DOMAIN_BLUE)
    ax_l.text(50, 68.2, "OVERALL SCORE vs. FRAMEWORK REFERENCE BENCHMARK", ha="center", va="center", fontsize=7.6, fontweight="bold", color=HEX_MUTED)

    # Crawl -> Walk -> Run visual chevron strip (aligned with canonical 2.3 / 3.8 thresholds)
    stages = [
        ("CRAWL", "1.0–2.2", 19, "#EFF6FF", HEX_CURRENT_BLUE),
        ("WALK", "2.3–3.7", 50, "#E0F2FE", HEX_DOMAIN_BLUE),
        ("RUN", "3.8–5.0", 81, "#DCFCE7", HEX_RUN),
    ]
    cur_mat = str(profile.get("overall_current_maturity", "Walk")).upper()
    for st_name, st_range, sx, bg, fg in stages:
        is_active = (st_name == cur_mat)
        box = FancyBboxPatch(
            (sx - 13, 49.5), 26, 12.5,
            boxstyle="round,pad=0.3,rounding_size=1.4",
            facecolor=fg if is_active else bg,
            edgecolor=fg,
            linewidth=1.5 if is_active else 0.9,
            zorder=2,
        )
        ax_l.add_patch(box)
        ax_l.text(sx, 57.5, st_name, ha="center", va="center", fontsize=8.5, fontweight="bold", color="#FFFFFF" if is_active else fg, zorder=3)
        ax_l.text(sx, 52.3, st_range, ha="center", va="center", fontsize=6.5, color="#F8FAFC" if is_active else HEX_MUTED, zorder=3)

    # Connecting arrows between Crawl -> Walk -> Run
    ax_l.annotate("", xy=(36.2, 55.8), xytext=(32.8, 55.8), arrowprops=dict(arrowstyle="->", color=HEX_MUTED, lw=1.4))
    ax_l.annotate("", xy=(67.2, 55.8), xytext=(63.8, 55.8), arrowprops=dict(arrowstyle="->", color=HEX_MUTED, lw=1.4))

    bench = profile.get("overall_benchmark")
    bench_sub = f"vs. Benchmark ({bench:.1f})" if bench is not None else ""
    cur_val = profile.get("overall_current")
    tgt_val = profile.get("overall_target")
    # Said on the chart itself, because the picture is reused in slides without the report's caption.
    provisional = any(
        c.get("assessed") and c.get("rating_inherited") for d in profile["domains"] for c in d.get("capabilities") or []
    )
    current_label = "CURRENT (PROVISIONAL)" if provisional else "CURRENT RATING"
    if cur_val is not None and tgt_val is not None:
        _draw_semi_gauge(
            ax_l, 27, 20, 18.5,
            cur_val, HEX_CURRENT_BLUE,
            current_label, bench_sub,
            benchmark=bench, font_scale=1.05,
        )
        _draw_semi_gauge(
            ax_l, 73, 20, 18.5,
            tgt_val, HEX_TARGET_GREEN,
            "TARGET RATING", bench_sub,
            benchmark=bench, font_scale=1.05,
        )
    elif cur_val is not None:
        _draw_semi_gauge(
            ax_l, 50, 20, 19.5,
            cur_val, HEX_CURRENT_BLUE,
            current_label, bench_sub,
            benchmark=bench, font_scale=1.1,
        )

    # Right panel: Assessed Domains Overview Bar Chart
    ax_r_bg = fig.add_axes([0.50, 0.04, 0.49, 0.92])
    ax_r_bg.set_xlim(0, 100)
    ax_r_bg.set_ylim(0, 82)
    ax_r_bg.axis("off")
    card_r = FancyBboxPatch(
        (1, 1), 98, 80,
        boxstyle="round,pad=0.4,rounding_size=2.2",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.2, zorder=1,
    )
    ax_r_bg.add_patch(card_r)
    ax_r_bg.text(50, 75.5, "DOMAIN MATURITY OVERVIEW", ha="center", va="center", fontsize=10.8, fontweight="bold", color=HEX_NAVY)

    domains = [d for d in profile["domains"] if d.get("assessed") and d.get("current_score") is not None]
    if not domains:
        ax_r_bg.text(50, 40, "No domain-level maturity scores captured", ha="center", va="center", fontsize=9.0, style="italic", color=HEX_MUTED)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        fig.savefig(out_path, dpi=240, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
        plt.close(fig)
        return out_path

    ax_r = fig.add_axes([0.65, 0.13, 0.31, 0.61])
    ax_r.set_facecolor("#FFFFFF")
    y_pos = list(range(len(domains) - 1, -1, -1))
    bar_h = 0.34

    for idx, dom in enumerate(domains):
        yp = y_pos[idx]
        # Target bar (top, green)
        if dom.get("target_score") is not None:
            ax_r.barh(yp + bar_h / 2, dom["target_score"], height=bar_h, color=HEX_TARGET_GREEN, edgecolor="none", zorder=3, label="Target" if idx == 0 else "")
            ax_r.text(dom["target_score"] - 0.12 if dom["target_score"] >= 0.8 else dom["target_score"] + 0.1, yp + bar_h / 2, f"{dom['target_score']:.1f}",
                      va="center", ha="right" if dom["target_score"] >= 0.8 else "left",
                      fontsize=8.0, fontweight="bold", color="#FFFFFF" if dom["target_score"] >= 0.8 else HEX_NAVY, zorder=4)
        # Current bar (bottom, blue)
        ax_r.barh(yp - bar_h / 2, dom["current_score"], height=bar_h, color=HEX_CURRENT_BLUE, edgecolor="none", zorder=3, label="Current" if idx == 0 else "")
        ax_r.text(dom["current_score"] - 0.12 if dom["current_score"] >= 0.8 else dom["current_score"] + 0.1, yp - bar_h / 2, f"{dom['current_score']:.1f}",
                  va="center", ha="right" if dom["current_score"] >= 0.8 else "left",
                  fontsize=8.0, fontweight="bold", color="#FFFFFF" if dom["current_score"] >= 0.8 else HEX_NAVY, zorder=4)

    ax_r.set_xlim(0, 5.2)
    ax_r.set_xticks([0.8, 2.5, 4.3])
    ax_r.set_xticklabels(["CRAWL", "WALK", "RUN"], fontsize=8.0, fontweight="bold", color=HEX_SLATE)
    ax_r.set_yticks(y_pos)
    ax_r.set_yticklabels(
        [f"{d['overview_label']}\n({d.get('weight_pct', 25.0):.0f}% wt)" for d in domains],
        fontsize=7.0,
        fontweight="bold",
        color=HEX_SLATE,
    )
    ax_r.axvline(2.3, color=HEX_BORDER, linestyle="--", linewidth=0.8, zorder=1)
    ax_r.axvline(3.8, color=HEX_BORDER, linestyle="--", linewidth=0.8, zorder=1)
    ax_r.spines["top"].set_visible(False)
    ax_r.spines["right"].set_visible(False)
    ax_r.spines["bottom"].set_color(HEX_BORDER)
    ax_r.spines["left"].set_color(HEX_SLATE)
    ax_r.tick_params(axis="both", length=0)
    ax_r.legend(loc="upper center", bbox_to_anchor=(0.5, 1.13), ncol=2, frameon=False, fontsize=7.5)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=240, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


def _draw_domain_card_on_axes(
    fig: Any,
    rect: List[float],
    dom: Dict[str, Any],
    compact: bool = False,
    slide_mode: bool = False,
) -> None:
    """Draws a single FinOps Domain maturity card (header + Current/Target mini-gauges +
    horizontal paired bars for every capability in that domain) inside `rect` = [left, bottom, width, height]."""
    left, bottom, width, height = rect
    caps = dom["capabilities"]
    is_dense = len(caps) >= 7

    # Outer rounded card border
    ax_card = fig.add_axes([left, bottom, width, height])
    ax_card.set_xlim(0, 100)
    ax_card.set_ylim(0, 100)
    ax_card.axis("off")
    bg = FancyBboxPatch(
        (0.4, 0.4), 99.2, 99.2,
        boxstyle="round,pad=0.25,rounding_size=1.8",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
    )
    ax_card.add_patch(bg)

    if slide_mode:
        # Compact top header strip so horizontal capability bars get maximum vertical breathing room
        title_fs = 10.0 if is_dense else 10.6
        sub_fs = 7.8 if is_dense else 8.2
        hdr_y = 92.5 if is_dense else 90.5
        sub_y = 85.2 if is_dense else 81.2
        ax_card.text(3.0, hdr_y, dom["short_label"], ha="left", va="center", fontsize=title_fs, fontweight="bold", color=HEX_NAVY, zorder=3)
        ax_card.text(3.0, sub_y, f"{dom['number']} {dom['title']}", ha="left", va="center", fontsize=sub_fs, color=HEX_MUTED, zorder=3)

        if dom.get("assessed") and dom.get("current_score") is not None:
            g_scale = 0.50 if height < 0.45 else 0.54
            g_box_h = height * (0.21 if is_dense else 0.255)
            g_box_w = width * 0.34
            ax_gauges = fig.add_axes([left + width - g_box_w - width * 0.015, bottom + height - g_box_h - height * 0.018, g_box_w, g_box_h])
            ax_gauges.set_aspect("equal", adjustable="box")
            ax_gauges.set_xlim(0, 54)
            ax_gauges.set_ylim(-6, 17)
            ax_gauges.axis("off")
            _draw_semi_gauge(
                ax_gauges, 13.5, 1.5, 11.2,
                dom["current_score"], HEX_CURRENT_BLUE,
                "CURRENT", "", benchmark=dom.get("industry_benchmark"), font_scale=g_scale,
            )
            if dom.get("target_score") is not None:
                _draw_semi_gauge(
                    ax_gauges, 40.5, 1.5, 11.2,
                    dom["target_score"], HEX_TARGET_GREEN,
                    "TARGET", "", benchmark=dom.get("industry_benchmark"), font_scale=g_scale,
                )

        label_pad = 0.345
        bar_plot_h = height * (0.71 if is_dense else 0.645)
        ax_b = fig.add_axes([
            left + width * label_pad,
            bottom + height * 0.035,
            width * (0.97 - label_pad),
            bar_plot_h,
        ])
        ax_b.set_facecolor("#FFFFFF")

        y_pos = list(range(len(caps) - 1, -1, -1))
        bar_h = 0.40
        val_fs = 6.5 if is_dense else (6.9 if len(caps) >= 5 else 7.4)
        ylabel_fs = 7.5 if is_dense else 8.1

        for idx, cap in enumerate(caps):
            yp = y_pos[idx]
            if cap["assessed"]:
                t_val = float(cap["target_score"])
                c_val = float(cap["current_score"])
                ax_b.barh(yp + bar_h / 2, t_val, height=bar_h, color=HEX_TARGET_GREEN, edgecolor="none", zorder=3)
                ax_b.barh(yp - bar_h / 2, c_val, height=bar_h, color=HEX_CURRENT_BLUE, edgecolor="none", zorder=3)
                # Place value labels INSIDE the right end of each bar in crisp white bold text
                # (eliminates stacked outside-bar collisions like 4.8 / 4.7 completely!)
                if t_val >= 1.1:
                    ax_b.text(t_val - 0.10, yp + bar_h / 2, f"{t_val:.1f}", va="center", ha="right", fontsize=val_fs, fontweight="bold", color="#FFFFFF", zorder=4)
                else:
                    ax_b.text(t_val + 0.08, yp + bar_h / 2, f"{t_val:.1f}", va="center", ha="left", fontsize=val_fs, fontweight="bold", color=HEX_SLATE, zorder=4)
                if c_val >= 1.1:
                    ax_b.text(c_val - 0.10, yp - bar_h / 2, f"{c_val:.1f}", va="center", ha="right", fontsize=val_fs, fontweight="bold", color="#FFFFFF", zorder=4)
                else:
                    ax_b.text(c_val + 0.08, yp - bar_h / 2, f"{c_val:.1f}", va="center", ha="left", fontsize=val_fs, fontweight="bold", color=HEX_DOMAIN_BLUE, zorder=4)
            else:
                ax_b.text(2.5, yp, "Not in Assessment Scope", ha="center", va="center", fontsize=7.5, style="italic", color=HEX_NOT_ASSESSED)

        ax_b.set_xlim(0, 5.08)
        ax_b.set_ylim(-0.58, len(caps) - 0.42)
        ax_b.set_xticks([0, 1, 2, 3, 4, 5])
        ax_b.xaxis.tick_top()
        ax_b.tick_params(axis="x", labelsize=7.4, colors=HEX_MUTED, length=0, pad=2)
        ax_b.set_yticks(y_pos)
        ax_b.set_yticklabels([c["short_name"] for c in caps], fontsize=ylabel_fs, fontweight="bold", color=HEX_NAVY)
        ax_b.tick_params(axis="y", length=0, pad=5)
        ax_b.grid(axis="x", linestyle="--", linewidth=0.6, color="#E2E8F0", zorder=1)
        ax_b.spines["top"].set_visible(False)
        ax_b.spines["right"].set_visible(False)
        ax_b.spines["bottom"].set_visible(False)
        ax_b.spines["left"].set_color(HEX_BORDER)
        return

    # Top header strip inside card
    title_fs = 8.4 if compact else 10.8
    ax_card.text(4.0, 90.0, dom["short_label"], ha="left", va="center", fontsize=title_fs, fontweight="bold", color=HEX_NAVY, zorder=3)
    ax_card.text(4.0, 82.0, f"{dom['number']} {dom['title']}", ha="left", va="center", fontsize=title_fs - 2.0, color=HEX_MUTED, zorder=3)

    # Two true-circle mini semi-gauges in their own aspect-locked sub-axes (only when domain is assessed)
    if dom.get("assessed") and dom.get("current_score") is not None:
        g_scale = 0.54 if compact else 0.68
        g_box_h = height * (0.22 if compact else 0.27)
        g_box_w = width * (0.42 if compact else 0.36)
        ax_gauges = fig.add_axes([left + width - g_box_w - width * 0.02, bottom + height - g_box_h - height * 0.025, g_box_w, g_box_h])
        ax_gauges.set_aspect("equal", adjustable="box")
        ax_gauges.set_xlim(0, 54)
        ax_gauges.set_ylim(-6, 17)
        ax_gauges.axis("off")
        _draw_semi_gauge(
            ax_gauges, 13.5, 1.5, 11.2,
            dom["current_score"], HEX_CURRENT_BLUE,
            "CURRENT", "", benchmark=dom.get("industry_benchmark"), font_scale=g_scale,
        )
        if dom.get("target_score") is not None:
            _draw_semi_gauge(
                ax_gauges, 40.5, 1.5, 11.2,
                dom["target_score"], HEX_TARGET_GREEN,
                "TARGET", "", benchmark=dom.get("industry_benchmark"), font_scale=g_scale,
            )

    # Horizontal bar chart area inside lower 68% of card
    label_pad = 0.39 if compact else 0.34
    ax_b = fig.add_axes([
        left + width * label_pad,
        bottom + height * 0.06,
        width * (0.95 - label_pad),
        height * (0.66 if compact else 0.61),
    ])
    ax_b.set_facecolor("#FFFFFF")

    y_pos = list(range(len(caps) - 1, -1, -1))
    bar_h = 0.34

    for idx, cap in enumerate(caps):
        yp = y_pos[idx]
        if cap["assessed"]:
            ax_b.barh(yp + bar_h / 2, cap["target_score"], height=bar_h, color=HEX_TARGET_GREEN, edgecolor="none", zorder=3)
            ax_b.barh(yp - bar_h / 2, cap["current_score"], height=bar_h, color=HEX_CURRENT_BLUE, edgecolor="none", zorder=3)
            # Numeric labels at end of bars when not ultra-compact
            if not compact:
                n_lbl_fs = 5.6 if len(caps) >= 7 else 7.0
                n_offset = bar_h * (0.58 if len(caps) >= 7 else 0.50)
                ax_b.text(cap["target_score"] + 0.08, yp + n_offset, f"{cap['target_score']:.1f}", va="center", ha="left", fontsize=n_lbl_fs, fontweight="bold", color=HEX_SLATE, zorder=4)
                ax_b.text(cap["current_score"] + 0.08, yp - n_offset, f"{cap['current_score']:.1f}", va="center", ha="left", fontsize=n_lbl_fs, fontweight="bold", color=HEX_DOMAIN_BLUE, zorder=4)
        else:
            ax_b.text(2.5, yp, "Not in Assessment Scope", ha="center", va="center", fontsize=6.5 if compact else 7.5, style="italic", color=HEX_NOT_ASSESSED)

    ax_b.set_xlim(0, 5.45 if not compact else 5.15)
    ax_b.set_ylim(-0.65, len(caps) - 0.35)
    ax_b.set_xticks([0, 1, 2, 3, 4, 5])
    ax_b.xaxis.tick_top()
    ax_b.tick_params(axis="x", labelsize=6.5 if compact else 7.5, colors=HEX_MUTED, length=0, pad=2)
    ax_b.set_yticks(y_pos)
    ax_b.set_yticklabels([c["short_name"] for c in caps], fontsize=6.1 if compact else 7.5, fontweight="bold", color=HEX_SLATE)
    ax_b.tick_params(axis="y", length=0, pad=4)
    ax_b.grid(axis="x", linestyle="--", linewidth=0.6, color="#E2E8F0", zorder=1)
    ax_b.spines["top"].set_visible(False)
    ax_b.spines["right"].set_visible(False)
    ax_b.spines["bottom"].set_visible(False)
    ax_b.spines["left"].set_color(HEX_BORDER)


@_literal_text
def render_domain_capability_card(dom: Dict[str, Any], out_path: str) -> str:
    """Renders an individual FinOps Domain capability chart card PNG (matching PDF Pages 8, 12, 16, 20)."""
    n_caps = len(dom["capabilities"])
    fig_h = max(3.0, 1.35 + n_caps * 0.42)
    fig = plt.figure(figsize=(8.0, fig_h), dpi=240)
    fig.patch.set_facecolor("#FFFFFF")
    _draw_domain_card_on_axes(fig, [0.02, 0.03, 0.96, 0.94], dom, compact=False)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=240, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


@_literal_text
def render_full_maturity_dashboard(profile: Dict[str, Any], out_path: str) -> str:
    """Renders the full 6-panel composite FinOps Maturity Dashboard PNG (matching PDF Page 7):
    - Column 1 (top): Overall Maturity Assessment (Crawl/Walk/Run + Current/Target Gauges vs Benchmark)
    - Column 1 (bottom): 4-Domain Overview Bar Chart
    - Column 2 (top): Domain 1 (Understand Usage & Cost)
    - Column 2 (bottom): Domain 2 (Optimize Usage & Cost)
    - Column 3 (top): Domain 3 (Quantify Business Value)
    - Column 3 (bottom): Domain 4 (Manage the FinOps Practice)
    """
    fig = plt.figure(figsize=(13.5, 7.2), dpi=220)
    fig.patch.set_facecolor("#FFFFFF")

    # Column 1 Top: Overall Gauges
    ax_tl = fig.add_axes([0.01, 0.53, 0.30, 0.45])
    ax_tl.set_xlim(0, 100)
    ax_tl.set_ylim(0, 82)
    ax_tl.axis("off")
    card_tl = FancyBboxPatch(
        (0.5, 0.5), 99, 81,
        boxstyle="round,pad=0.3,rounding_size=2.0",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
    )
    ax_tl.add_patch(card_tl)
    ax_tl.text(50, 74.5, "FINOPS MATURITY ASSESSMENT", ha="center", va="center", fontsize=10.2, fontweight="bold", color=HEX_DOMAIN_BLUE)
    ax_tl.text(50, 68.0, "OVERALL MATURITY vs. ILLUSTRATIVE BENCHMARK", ha="center", va="center", fontsize=7.0, fontweight="bold", color=HEX_MUTED)

    cur_mat = str(profile.get("overall_current_maturity", "Walk")).upper()
    for st_name, sx, bg, fg in [("CRAWL", 20, "#EFF6FF", HEX_CURRENT_BLUE), ("WALK", 50, "#E0F2FE", HEX_DOMAIN_BLUE), ("RUN", 80, "#DCFCE7", HEX_RUN)]:
        is_active = (st_name == cur_mat)
        b = FancyBboxPatch((sx - 12, 51.5), 24, 10.0, boxstyle="round,pad=0.25,rounding_size=1.2",
                           facecolor=fg if is_active else bg, edgecolor=fg, linewidth=1.2 if is_active else 0.8, zorder=2)
        ax_tl.add_patch(b)
        ax_tl.text(sx, 56.5, st_name, ha="center", va="center", fontsize=7.6, fontweight="bold", color="#FFFFFF" if is_active else fg, zorder=3)

    bench = profile.get("overall_benchmark")
    bench_lbl = f"Benchmark {bench:.1f}" if bench is not None else ""
    if profile.get("overall_current") is not None:
        _draw_semi_gauge(ax_tl, 27, 20, 18.0, profile["overall_current"], HEX_CURRENT_BLUE, "CURRENT RATING", bench_lbl, benchmark=bench, font_scale=0.88)
    if profile.get("overall_target") is not None:
        _draw_semi_gauge(ax_tl, 73, 20, 18.0, profile["overall_target"], HEX_TARGET_GREEN, "TARGET RATING", bench_lbl, benchmark=bench, font_scale=0.88)

    # Column 1 Bottom: Overview Horizontal Bar Chart (assessed domains only)
    ax_bl_bg = fig.add_axes([0.01, 0.055, 0.30, 0.45])
    ax_bl_bg.set_xlim(0, 100)
    ax_bl_bg.set_ylim(0, 82)
    ax_bl_bg.axis("off")
    ax_bl_bg.add_patch(FancyBboxPatch((0.5, 0.5), 99, 81, boxstyle="round,pad=0.3,rounding_size=2.0",
                                      facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1))
    ax_bl_bg.text(50, 75.0, "OVERVIEW", ha="center", va="center", fontsize=10.2, fontweight="bold", color=HEX_NAVY)

    ax_bl = fig.add_axes([0.115, 0.11, 0.18, 0.31])
    ax_bl.set_facecolor("#FFFFFF")
    domains = profile["domains"]
    assessed_domains = [d for d in domains if d.get("assessed") and d.get("current_score") is not None]
    y_pos = list(range(len(assessed_domains) - 1, -1, -1))
    bar_h = 0.34
    for idx, dom in enumerate(assessed_domains):
        yp = y_pos[idx]
        if dom.get("target_score") is not None:
            ax_bl.barh(yp + bar_h / 2, dom["target_score"], height=bar_h, color=HEX_TARGET_GREEN, edgecolor="none", zorder=3)
            ax_bl.text(dom["target_score"] - 0.1 if dom["target_score"] >= 0.8 else dom["target_score"] + 0.1, yp + bar_h / 2,
                       f"{dom['target_score']:.1f}", va="center", ha="right" if dom["target_score"] >= 0.8 else "left",
                       fontsize=6.8, fontweight="bold", color="#FFFFFF" if dom["target_score"] >= 0.8 else HEX_NAVY, zorder=4)
        ax_bl.barh(yp - bar_h / 2, dom["current_score"], height=bar_h, color=HEX_CURRENT_BLUE, edgecolor="none", zorder=3)
        ax_bl.text(dom["current_score"] - 0.1 if dom["current_score"] >= 0.8 else dom["current_score"] + 0.1, yp - bar_h / 2,
                   f"{dom['current_score']:.1f}", va="center", ha="right" if dom["current_score"] >= 0.8 else "left",
                   fontsize=6.8, fontweight="bold", color="#FFFFFF" if dom["current_score"] >= 0.8 else HEX_NAVY, zorder=4)

    ax_bl.set_xlim(0, 5.2)
    ax_bl.set_xticks([0.8, 2.5, 4.3])
    ax_bl.set_xticklabels(["CRAWL", "WALK", "RUN"], fontsize=6.8, fontweight="bold", color=HEX_SLATE)
    ax_bl.set_yticks(y_pos)
    ax_bl.set_yticklabels([d["short_label"] for d in assessed_domains], fontsize=6.4, fontweight="bold", color=HEX_SLATE)
    ax_bl.spines["top"].set_visible(False)
    ax_bl.spines["right"].set_visible(False)
    ax_bl.spines["bottom"].set_color(HEX_BORDER)
    ax_bl.spines["left"].set_color(HEX_SLATE)
    ax_bl.tick_params(axis="both", length=0)

    # Columns 2 & 3: 4 Domain Cards
    card_rects = [
        [0.33, 0.53, 0.32, 0.45],   # 1.0 Understand Usage & Cost
        [0.33, 0.055, 0.32, 0.45],  # 2.0 Optimize Usage & Cost
        [0.67, 0.53, 0.32, 0.45],   # 3.0 Quantify Business Value
        [0.67, 0.055, 0.32, 0.45],  # 4.0 Manage FinOps Practice
    ]
    for dom, rect in zip(domains, card_rects):
        _draw_domain_card_on_axes(fig, rect, dom, compact=True)

    # High-contrast, large, easily readable legend & weighting footer bar
    w_note = profile.get("weights_note") or "Weighted Composite Scoring (Normalized 100%)"
    fig.text(
        0.50, 0.010,
        "LEGEND:  Blue = Current Rating   |   Green = Target Rating   |   Black Tick = Illustrative Reference Benchmark",
        ha="center", va="bottom", fontsize=9.4, fontweight="bold", color=HEX_NAVY,
    )
    # On its own line: beside the legend it ran wider than the cards and shrank the whole figure.
    fig.text(0.50, -0.016, w_note, ha="center", va="bottom", fontsize=8.6, color=HEX_MUTED)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=220, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


@_literal_text
def render_capability_rating_chart(profile: Dict[str, Any], out_path: str) -> str:
    """Every assessed capability on one line: current, target and reference benchmark.

    Drawn at the size it is printed in the Word report, so its text is the size set here.
    The six-panel dashboard is laid out for a slide and prints at about 3pt on a page.
    Ratings taken from a wider domain have a hollow marker.
    """
    domains = [
        (d, [c for c in d["capabilities"] if c.get("assessed") and c.get("current_score") is not None])
        for d in profile["domains"]
    ]
    domains = [(d, caps) for d, caps in domains if caps]
    n_rows = sum(len(caps) + 1 for _, caps in domains)
    height = 0.72 + 0.18 * n_rows
    fig = plt.figure(figsize=(6.5, height), dpi=240)
    fig.patch.set_facecolor("#FFFFFF")
    ax = fig.add_axes([0.40, 0.30 / height, 0.58, 1 - 0.65 / height])

    for lo, hi, color, label in (
        (0, _MATURITY_WALK_THRESHOLD, "#FEF2F2", "Crawl"),
        (_MATURITY_WALK_THRESHOLD, _MATURITY_RUN_THRESHOLD, "#FFFBEB", "Walk"),
        (_MATURITY_RUN_THRESHOLD, 5, "#F0FDF4", "Run"),
    ):
        ax.axvspan(lo, hi, color=color, zorder=0)
        ax.text((lo + hi) / 2, -0.95, label, ha="center", va="center", fontsize=8, fontweight="bold", color=HEX_MUTED)

    y = 0
    has_inherited = False
    for dom, caps in domains:
        ax.text(-3.05, y, f"{dom['title']}", ha="left", va="center", fontsize=8.5, fontweight="bold", color=HEX_DOMAIN_BLUE, clip_on=False)
        y += 1
        for cap in caps:
            cur, tgt, bench = cap["current_score"], cap["target_score"], cap["industry_benchmark"]
            inherited = bool(cap.get("rating_inherited"))
            has_inherited = has_inherited or inherited
            ax.text(-2.95, y, f"{cap['id']} {cap['name']}", ha="left", va="center", fontsize=8, color=HEX_NAVY, clip_on=False)
            ax.plot([cur, tgt], [y, y], color="#94A3B8", linewidth=1.6, zorder=2, solid_capstyle="butt")
            ax.plot([bench, bench], [y - 0.32, y + 0.32], color=HEX_BENCHMARK_DARK, linewidth=1.3, zorder=3)
            ax.scatter([tgt], [y], s=34, color=HEX_TARGET_GREEN, zorder=4)
            ax.scatter([cur], [y], s=34, facecolor="#FFFFFF" if inherited else HEX_CURRENT_BLUE,
                       edgecolor=HEX_CURRENT_BLUE, linewidth=1.4, zorder=5)
            # Clear of the benchmark tick when that sits just left of the marker.
            label_x = bench - 0.07 if 0 <= cur - bench < 0.55 else cur - 0.13
            ax.text(label_x, y, f"{cur:.1f}", ha="right", va="center", fontsize=7.5, color=HEX_DOMAIN_BLUE, zorder=6,
                    bbox={"facecolor": "#FFFFFF", "edgecolor": "none", "pad": 0.4, "alpha": 0.85})
            if abs(tgt - cur) >= 0.05:
                ax.text(tgt + (0.13 if tgt >= cur else -0.42), y, f"{tgt:.1f}", ha="left", va="center", fontsize=7.5, color="#3F6B2E", zorder=6)
            y += 1
    ax.set_xlim(0, 5.25)
    ax.set_ylim(y - 0.4, -1.4)
    ax.set_xticks(range(6))
    ax.set_yticks([])
    ax.tick_params(axis="x", labelsize=8, colors=HEX_MUTED, length=0)
    ax.grid(axis="x", color="#E2E8F0", linewidth=0.6, zorder=1)
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)

    def key(**style: Any) -> Any:
        return plt.Line2D([], [], linestyle="none", markersize=5.5, **style)

    handles = [
        (key(marker="o", markerfacecolor=HEX_CURRENT_BLUE, markeredgecolor=HEX_CURRENT_BLUE), "Current"),
        (key(marker="o", markerfacecolor=HEX_TARGET_GREEN, markeredgecolor=HEX_TARGET_GREEN), "Target"),
        (key(marker="|", markeredgecolor=HEX_BENCHMARK_DARK, markeredgewidth=1.3), "Illustrative benchmark"),
    ]
    if has_inherited:
        handles.insert(1, (
            key(marker="o", markerfacecolor="#FFFFFF", markeredgecolor=HEX_CURRENT_BLUE), "Current, from wider domain",
        ))
    fig.legend([h for h, _ in handles], [t for _, t in handles], loc="upper center", ncol=len(handles),
               fontsize=8, frameon=False, bbox_to_anchor=(0.5, 1.0), handletextpad=0.2, columnspacing=1.2)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=240, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


@_literal_text
def render_capability_grid_dashboard(profile: Dict[str, Any], out_path: str) -> str:
    """Renders a spacious, proportional 2x2 Domain x 22-Capability Maturity Grid PNG for Slide 6.

    - Exact 16:9 slide-matched aspect ratio (11.7" x 4.72") so cards fill the slide edge-to-edge
      with zero side whitespace shrinkage.
    - Proportional row heights: Top row (4 & 5 capabilities) = 39%, Bottom row (5 & 8 capabilities) = 53%
      so the 8-capability FinOps Practice domain has generous vertical breathing room.
    - Crisp in-bar white bold score labels prevent adjacent value collisions.
    """
    fig = plt.figure(figsize=(11.7, 4.72), dpi=240)
    fig.patch.set_facecolor("#FFFFFF")

    domains = [d for d in profile["domains"] if d.get("assessed")]
    if len(domains) == 1:
        card_rects = [[0.04, 0.06, 0.92, 0.92]]
    elif len(domains) == 2:
        card_rects = [
            [0.008, 0.06, 0.486, 0.92],
            [0.506, 0.06, 0.486, 0.92],
        ]
    else:
        card_rects = [
            [0.008, 0.576, 0.486, 0.412],
            [0.506, 0.576, 0.486, 0.412],
            [0.008, 0.056, 0.486, 0.502],
            [0.506, 0.056, 0.486, 0.502],
        ]
    for dom, rect in zip(domains, card_rects):
        _draw_domain_card_on_axes(fig, rect, dom, compact=False, slide_mode=True)

    # Concise legend strictly narrower than the 2x2 card span so bbox_inches never adds side whitespace
    fig.text(
        0.50, 0.014,
        "LEGEND:   Blue Bar = Current Rating (0–5)    |    Green Bar = Target Rating (0–5)    |    Black Gauge Tick = Illustrative Reference Benchmark",
        ha="center", va="bottom", fontsize=8.4, fontweight="bold", color=HEX_NAVY,
    )

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=240, bbox_inches="tight", pad_inches=0.04, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


# ==============================================================================
# FINOPS ADOPTION PLAYBOOK REFERENCE MATRICES (CC BY 4.0)
# Adapted from FinOps Foundation Public Sector & Regulated Enterprise Playbook
# ==============================================================================

FINOPS_ENTERPRISE_PERSONAS: List[Dict[str, str]] = [
    {
        "persona": "Executives (CIO / CFO / CTO)",
        "commercial": "Yes",
        "regulated": "Yes",
        "focus": "Forecasting accuracy, budget adherence, regulatory mandates, cumulative spend vs. business outcomes, and ROI.",
    },
    {
        "persona": "FinOps Practitioner / CoE",
        "commercial": "Yes",
        "regulated": "Yes",
        "focus": "Operates central best-practices hub, KPI dashboards, showback/chargeback, and cross-functional enablement.",
    },
    {
        "persona": "Business / Product Owner",
        "commercial": "Yes",
        "regulated": "Yes",
        "focus": "Balances feature velocity, product margin, and unit economics (cost per transaction / customer / order).",
    },
    {
        "persona": "Engineering & Cloud Operations",
        "commercial": "Yes",
        "regulated": "Yes",
        "focus": "Rightsizing, architecture modernization, tagging-at-deploy, anomaly triage, and automated scheduling.",
    },
    {
        "persona": "Finance & Procurement",
        "commercial": "Yes",
        "regulated": "Yes",
        "focus": "Cloud consumption vs. CapEx/OpEx budgets, accruals, EA/MCA negotiations, amortization, and funding lines.",
    },
    {
        "persona": "IT Capital Planning & Enterprise Architecture",
        "commercial": "Optional",
        "regulated": "Yes",
        "focus": "Translates business cases into IT investment portfolios (CPIC/ARB), funding submissions, and target blueprints.",
        "commercial_focus": "Turns business cases into the IT investment portfolio, funding requests, and target architecture.",
    },
    {
        "persona": "Contracting Officer / Vendor Mgmt (COR/CO)",
        "commercial": "Optional",
        "regulated": "Yes",
        "focus": "Governs contract vehicles, CLIN/SLIN alignment, commitment term restrictions (1-yr vs. 3-yr), and NDA controls.",
        "commercial_persona": "Vendor & Contract Management",
        "commercial_focus": "Governs cloud vendor contracts, commitment terms (1-yr vs. 3-yr), and NDA controls.",
    },
    {
        "persona": "Cyber Security / InfoSec / Authorizing Official",
        "commercial": "Optional",
        "regulated": "Yes",
        "focus": "Vets billing data classification, approves 3rd-party & native FinOps tools (ATO/FedRAMP/InfoSec), and commercial vs. sovereign billing regions.",
        "commercial_persona": "Cyber Security / InfoSec",
        "commercial_focus": "Classifies billing data and approves third-party and native FinOps tools.",
    },
    {
        "persona": "Cloud Service Provider (CSP)",
        "commercial": "Yes",
        "regulated": "Yes",
        "focus": "Delivers IaaS/PaaS infrastructure, native billing telemetry, commitment mechanisms, and enterprise support.",
    },
    {
        "persona": "Cloud Managed Service Provider (CMSP)",
        "commercial": "Yes",
        "regulated": "Yes",
        "focus": "Operates managed workloads/OS layers above CSP infrastructure; requires explicit RACI for cost optimization actions.",
    },
    {
        "persona": "Cloud Reseller / Channel Partner",
        "commercial": "Optional",
        "regulated": "Yes",
        "focus": "Mediates billing and contract delivery; contracts must mandate timely, granular FOCUS/CUR billing console access.",
    },
]


FINOPS_CLOUD_NATIVE_TOOLS: List[Dict[str, str]] = [
    {
        "provider": "AWS",
        "service": "AWS Cost Explorer & Cost and Usage Report (CUR 2.0 / FOCUS)",
        "capabilities": "Hourly/daily resource-level billing export, cost categories, tag slicing, commitment utilization, and trend forecasting.",
        "compliance_note": "Verify commercial billing region access with InfoSec/AO if workloads run in GovCloud or sovereign partitions.",
        "commercial_compliance_note": "Confirm with InfoSec who may read billing exports, and restrict access to the export bucket.",
    },
    {
        "provider": "AWS",
        "service": "CloudWatch, CloudTrail & Trusted Advisor / Compute Optimizer",
        "capabilities": "1-second utilization metrics, governance/change audit trail, rightsizing checks, and idle resource detection.",
        "compliance_note": "Native AWS telemetry & optimization services; confirm partition accreditation (e.g. GovCloud) with InfoSec/Compliance.",
        "commercial_compliance_note": "Native AWS telemetry and optimization services; no third-party access to billing data is needed.",
    },
    {
        "provider": "AWS",
        "service": "AWS Organizations & AWS Service Catalog",
        "capabilities": "Consolidated billing hierarchy, SCP tag-deny guardrails, and approved service catalogs (e.g., restricting 3-yr RI terms).",
        "compliance_note": "Enforces preventative procurement and governance controls natively inside the cloud control plane.",
    },
    {
        "provider": "Azure",
        "service": "Microsoft Cost Management & Billing (FOCUS 1.0/1.1+ Export)",
        "capabilities": "Unified EA/MCA spend tracking, management-group allocation, budgets, anomaly alerts, and automated ADLS exports.",
        "compliance_note": "Native Azure cost management; confirm regulatory/sovereign-cloud compliance with InfoSec before enabling exports.",
        "commercial_compliance_note": "Native Azure cost management; confirm data-handling rules with InfoSec before enabling exports.",
    },
    {
        "provider": "Azure",
        "service": "Azure Advisor & Azure Policy",
        "capabilities": "Telemetry-driven VM/SQL rightsizing, Azure Hybrid Benefit tracking, Reservation guidance, and preventative SKU/tag policies.",
        "compliance_note": "Native Azure governance & advisory services; targetable per subscription/resource group for federated governance.",
    },
    {
        "provider": "GCP",
        "service": "Cloud Billing Reports, BigQuery Billing Export & CUD Analysis",
        "capabilities": "Granular resource-level BigQuery export (FOCUS-ready), flexible/resource CUD effectiveness analysis, and custom Looker/BI views.",
        "compliance_note": "Validate data residency and Org Policy / VPC Service Controls with InfoSec/Authorizing Official.",
        "commercial_compliance_note": "Validate data residency and Org Policy / VPC Service Controls with InfoSec.",
    },
    {
        "provider": "GCP",
        "service": "Budgets, Alerts, Quotas & Cloud Recommender",
        "capabilities": "Programmatic Pub/Sub budget alerts, rate/allocation quotas to cap spikes, and ML-driven VM/idle-resource rightsizing.",
        "compliance_note": "Native ML recommendations executable with zero external data sharing outside the GCP security perimeter.",
    },
]


FINOPS_ADOPTION_READINESS_CHECKLIST: List[Dict[str, str]] = [
    {
        "stage": "Stage 1: Groundwork",
        "item": "Organizational Home & Cloud Charter",
        "criteria": "Designated FinOps home (CCoE, CFO, PMO, or Capital Planning), executive sponsor, funded headcount, and documented RACI across internal teams, CMSP, and Reseller.",
    },
    {
        "stage": "Stage 1: Groundwork",
        "item": "Data Classification & InfoSec Tool Vetting",
        "criteria": "Billing data classification confirmed with InfoSec/AO; native and/or accredited 3rd-party tools approved for production billing ingestion.",
        "commercial_criteria": "Billing data classification confirmed with InfoSec; native and third-party tools approved for production billing ingestion.",
    },
    {
        "stage": "Stage 2: Socialization",
        "item": "Pragmatic Tagging & TBM Taxonomy",
        "criteria": "Business, Operations, and Security tag pillars standardized (aligned with Cost Centers/CLINs and TBM) with plan for containers, serverless, and non-taggable items.",
        "commercial_criteria": "Business, Operations, and Security tag pillars standardized (aligned with Cost Centers and TBM) with a plan for containers, serverless, and non-taggable items.",
    },
    {
        "stage": "Stage 2: Socialization",
        "item": "Contractual Commitment & Amortization Rules",
        "criteria": "1-yr/3-yr commitment permissions, EA/MCA purchase timing windows, and Finance amortization accounting rules codified with Procurement.",
    },
    {
        "stage": "Stage 2: Socialization",
        "item": "Hub-and-Spoke OCM & Federated Pacing",
        "criteria": "Change network mapped (sponsors, influencers, early adopters) with differentiated adoption pacing for federated business units.",
    },
    {
        "stage": "Stage 3: Readiness",
        "item": "Phased KPI Waves & Funding Lead-Time Alerts",
        "criteria": "Wave-1 Crawl KPIs agreed (avoiding executive/team overwhelm) and spend alert thresholds calibrated to procurement funding lead times.",
    },
    {
        "stage": "Stage 3: Readiness",
        "item": "Smoke-Tested Dashboards & Early-Adopter Wins",
        "criteria": "Persona-based self-service dashboards, initial forecasting/unit-cost model, and documented early-adopter savings wins ready to drive advocacy.",
    },
]


@_literal_text
def render_adoption_ocm_playbook(profile: Dict[str, Any], out_path: str) -> str:
    """Renders the FinOps 3-Stage Adoption Playbook & Organizational Change Management (OCM)
    Commitment Curve PNG (adapted from FinOps Foundation Public Sector Playbook, CC BY 4.0)."""
    fig = plt.figure(figsize=(11.5, 5.6), dpi=230)
    fig.patch.set_facecolor("#FFFFFF")

    # Top panel: 3-Stage FinOps Adoption Playbook chevron flow
    ax_top = fig.add_axes([0.01, 0.50, 0.98, 0.48])
    ax_top.set_xlim(0, 100)
    ax_top.set_ylim(0, 48)
    ax_top.axis("off")

    ax_top.text(1.5, 44.5, "FinOps 3-Stage Adoption Playbook (Crawl → Walk → Run)", fontsize=11.5, fontweight="bold", color=HEX_NAVY, va="center")
    ax_top.text(98.5, 44.5, "FinOps Foundation Playbook (CC BY 4.0)", fontsize=8.2, fontweight="bold", color=HEX_DOMAIN_BLUE, ha="right", va="center")

    stages = [
        ("STAGE 1", "Lay the Groundwork", HEX_HEADER_BLUE, [
            "• Map Personas, Procurement & Resellers",
            "• Confirm Data Classification & InfoSec",
            "• Charter FinOps Home (CCoE / CFO)",
            "• Recruit Sponsors & Change Coalition",
        ]),
        ("STAGE 2", "Socialize & Build Strategy", HEX_CURRENT_BLUE, [
            "• Run Lunch & Learns + Hub-and-Spoke OCM",
            "• Define Pragmatic Tagging & TBM Rules",
            "• Align Showback/Chargeback & Contracts",
            "• Vet Native & 3rd-Party FinOps Tooling",
        ]),
        ("STAGE 3", "Readiness & Operate", HEX_TARGET_GREEN, [
            "• Smoke-Test Tools & Persona Dashboards",
            "• Launch Phased Wave-1 KPIs & Alerts",
            "• Deliver Early-Adopter Quick Wins",
            "• Iterate Cyclically Across Business Units",
        ]),
    ]

    box_w = 30.2
    gap = 3.2
    for idx, (st_code, st_title, col, bullets) in enumerate(stages):
        x0 = 1.5 + idx * (box_w + gap)
        # Card body
        ax_top.add_patch(FancyBboxPatch(
            (x0, 2.5), box_w, 38.0,
            boxstyle="round,pad=0.3,rounding_size=1.2",
            facecolor="#F8FAFC", edgecolor=HEX_BORDER, linewidth=1.0, zorder=1,
        ))
        # Header band
        ax_top.add_patch(FancyBboxPatch(
            (x0, 30.0), box_w, 10.5,
            boxstyle="round,pad=0.3,rounding_size=1.2",
            facecolor=col, edgecolor="none", zorder=2,
        ))
        ax_top.text(x0 + box_w / 2, 37.0, st_code, ha="center", va="center", fontsize=8.2, fontweight="bold", color="#E2E8F0", zorder=3)
        ax_top.text(x0 + box_w / 2, 32.8, st_title, ha="center", va="center", fontsize=9.8, fontweight="bold", color="#FFFFFF", zorder=3)

        for b_i, b_txt in enumerate(bullets):
            ax_top.text(x0 + 1.4, 25.0 - b_i * 5.8, b_txt, ha="left", va="center", fontsize=7.6, color=HEX_SLATE, zorder=3)

        if idx < 2:
            ax_top.annotate(
                "", xy=(x0 + box_w + gap - 0.3, 21.5), xytext=(x0 + box_w + 0.3, 21.5),
                arrowprops=dict(arrowstyle="->,head_width=0.35,head_length=0.4", color=HEX_DOMAIN_BLUE, lw=2.0),
                zorder=4,
            )

    # Bottom-left panel: Organizational Change Management (OCM) Commitment Curve
    ax_bl = fig.add_axes([0.01, 0.03, 0.48, 0.44])
    ax_bl.set_xlim(0, 100)
    ax_bl.set_ylim(0, 50)
    ax_bl.axis("off")

    ax_bl.add_patch(FancyBboxPatch(
        (1, 1), 98, 48,
        boxstyle="round,pad=0.3,rounding_size=1.4",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
    ))
    ax_bl.text(4.5, 44.0, "ORGANIZATIONAL CHANGE MANAGEMENT (OCM) CURVE", ha="left", va="center", fontsize=8.8, fontweight="bold", color=HEX_NAVY)

    # Staircase bars: Awareness -> Acceptance -> Adoption -> Advocacy
    ocm_steps = [
        ("AWARENESS", 10, 82, 8.5, "#1E5B88", "#FFFFFF"),
        ("ACCEPTANCE", 26, 66, 16.5, "#3B7CB8", "#FFFFFF"),
        ("ADOPTION", 44, 48, 24.5, "#7CA7D9", "#0F172A"),
        ("ADVOCACY", 64, 28, 32.5, "#7EA96B", "#FFFFFF"),
    ]
    for label, x_start, bar_w, y_bot, bg, fg in ocm_steps:
        ax_bl.add_patch(FancyBboxPatch(
            (x_start, y_bot), bar_w, 6.4,
            boxstyle="round,pad=0.15,rounding_size=0.8",
            facecolor=bg, edgecolor="none", zorder=2,
        ))
        ax_bl.text(x_start + 3.0, y_bot + 3.2, label, ha="left", va="center", fontsize=7.8, fontweight="bold", color=fg, zorder=3)

    # Axes arrows (Time on X, Commitment on Y)
    ax_bl.annotate("", xy=(94, 5.5), xytext=(8, 5.5), arrowprops=dict(arrowstyle="->", color=HEX_SLATE, lw=1.2))
    ax_bl.text(50, 2.8, "Time & Adoption Waves", ha="center", va="center", fontsize=7.3, fontweight="bold", color=HEX_MUTED)
    ax_bl.annotate("", xy=(94.5, 40.0), xytext=(94.5, 7.0), arrowprops=dict(arrowstyle="->", color=HEX_SLATE, lw=1.2))
    ax_bl.text(97.0, 23.5, "Commitment", ha="center", va="center", rotation=90, fontsize=7.3, fontweight="bold", color=HEX_MUTED)

    # Bottom-right panel: Regulated Enterprise & Federated Rollout Principles
    ax_br = fig.add_axes([0.51, 0.03, 0.48, 0.44])
    ax_br.set_xlim(0, 100)
    ax_br.set_ylim(0, 50)
    ax_br.axis("off")

    ax_br.add_patch(FancyBboxPatch(
        (1, 1), 98, 48,
        boxstyle="round,pad=0.3,rounding_size=1.4",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
    ))
    public_sector = bool(profile.get("public_sector_scope"))
    ax_br.text(4.5, 44.0, "REGULATED ENTERPRISE ROLLOUT GUARDRAILS" if public_sector else "ROLLOUT GUARDRAILS", ha="left", va="center", fontsize=8.8, fontweight="bold", color=HEX_NAVY)

    guardrails = [
        ("Hub-and-Spoke Federated Pacing", "Adapt Crawl/Walk/Run expectations per business unit rather than forcing uniform maturity."),
        ("Cost-to-Optimize vs. Savings ROI", "Measure engineering automation effort against diminishing marginal savings before tuning."),
        ("InfoSec & Data Classification Gate", f"Vet billing region access, AI/SaaS tooling, and Reseller/CMSP contracts with Security{' & AO' if public_sector else ''}."),
        ("Contractual Commitment Controls", "Verify 1-yr/3-yr restrictions, fiscal funding windows, and amortization rules before buying."),
    ]
    for g_i, (g_t, g_d) in enumerate(guardrails):
        gy = 36.2 - g_i * 8.6
        ax_br.add_patch(patches.Circle((6.0, gy), 1.1, facecolor=HEX_CURRENT_BLUE, zorder=2))
        ax_br.text(9.0, gy + 1.3, g_t, ha="left", va="center", fontsize=7.9, fontweight="bold", color=HEX_NAVY, zorder=3)
        ax_br.text(9.0, gy - 2.3, g_d, ha="left", va="center", fontsize=6.9, color=HEX_MUTED, zorder=3)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=230, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


def _parse_money_millions(raw: Any, default_m: float = 12.0) -> float:
    """Parses a spend string like '$24,500,000' or '$12.0M' into USD millions."""
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val / 1_000_000.0 if val >= 10_000 else val
    s = str(raw or "").strip().replace(",", "").replace("$", "").replace("£", "").replace("€", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([kmb])?", s, re.IGNORECASE)
    if not m:
        return default_m
    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit == "b":
        return num * 1000.0
    if unit == "m":
        return num
    if unit == "k":
        return num / 1000.0
    return num / 1_000_000.0 if num >= 10_000 else num


def _parse_savings_pct(raw: Any, default_pct: float = 22.0) -> float:
    """Parses a savings percentage string like '18% - 24%' or '25%' into midpoint %."""
    s = str(raw or "")
    pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", s)]
    if len(pcts) >= 2:
        return round((pcts[0] + pcts[1]) / 2.0, 1)
    if len(pcts) == 1:
        return pcts[0]
    return default_pct


def compute_spend_savings_bridge(data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Single source of truth for Cloud Spend & Addressable Savings Waterfall numbers.

    Returns ``None`` when either annual cloud spend or estimated savings potential
    was not captured in ``data`` — never fabricates a default financial bridge.

    When both are present, reconciles every displayed lever value at 1-decimal $M
    precision so that:
      1. sum(lever_values) == total_savings_m   (exact)
      2. baseline_m - total_savings_m == optimized_m   (exact)
      3. realized_pct == round((total_savings_m / baseline_m) * 100, 1)
    """
    exec_sum = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    typed_spend = exec_sum.get("annual_cloud_spend_usd")
    if (
        isinstance(typed_spend, (int, float))
        and not isinstance(typed_spend, bool)
        and math.isfinite(typed_spend)
        and typed_spend >= 0
    ):
        parsed_spend = float(typed_spend) / 1_000_000.0
    else:
        raw_spend = exec_sum.get("annual_cloud_spend_estimate") or exec_sum.get("annual_cloud_spend")
        if not has_captured_value(raw_spend):
            return None
        # A negative sentinel default (never a real parse result -- the regex
        # only matches non-negative digits) distinguishes "failed to parse" from
        # a genuinely captured, legitimate "$0"/"0%" value, which must still
        # render rather than being treated as uncaptured.
        parsed_spend = _parse_money_millions(raw_spend, default_m=-1.0)
        if parsed_spend < 0.0:
            return None

    def _valid_pct(v: Any) -> Optional[float]:
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0.0 <= v <= 100.0:
            return float(v)
        return None

    raw_savings = exec_sum.get("estimated_savings_percentage") or exec_sum.get("identified_savings_potential")
    pct_min = _valid_pct(exec_sum.get("estimated_savings_pct_min"))
    pct_max = _valid_pct(exec_sum.get("estimated_savings_pct_max"))
    if pct_min is not None and pct_max is not None:
        lo, hi = min(pct_min, pct_max), max(pct_min, pct_max)
        parsed_pct = (lo + hi) / 2.0
        typed_label = f"{lo:g}%" if lo == hi else f"{lo:g}% - {hi:g}%"
        # Reuse raw_savings display label only if its parsed midpoint agrees with typed bounds
        if has_captured_value(raw_savings) and abs(_parse_savings_pct(str(raw_savings), default_pct=-1.0) - parsed_pct) <= 0.5:
            raw_savings_str = str(raw_savings)
        else:
            raw_savings_str = typed_label
    elif pct_min is not None:
        parsed_pct = pct_min
        raw_savings_str = f"{pct_min:g}%"
    elif pct_max is not None:
        parsed_pct = pct_max
        raw_savings_str = f"{pct_max:g}%"
    else:
        if not has_captured_value(raw_savings):
            return None
        raw_savings_str = str(raw_savings)
        parsed_pct = _parse_savings_pct(raw_savings_str, default_pct=-1.0)
        if parsed_pct < 0.0:
            return None

    baseline_m = round(parsed_spend, 1)
    if parsed_spend > 0.0 and baseline_m == 0.0:
        return None
    target_pct = min(45.0, max(1.0, parsed_pct))

    # Reconcile at displayed 1-decimal $M precision so bar labels ALWAYS add up exactly.
    # Dynamically calibrate lever shares against captured operational reality (so already-mature
    # controls like 0 unattached disks / >=80% scheduling or >=80% commitment coverage are
    # appropriately down-weighted instead of using static 36/34/17/13% shares).
    total_sav_m = round(baseline_m * (target_pct / 100.0), 1)
    domains_blk = data.get("domains") if isinstance(data.get("domains"), dict) else {}
    rate_dom = domains_blk.get("rate_optimization") or {}
    work_dom = domains_blk.get("workload_optimization") or {}
    net_dom = domains_blk.get("network_and_data_transfer") or {}

    from ..finops.simulation import _parse_percentage
    from ..finops.validation import _is_zero_disk_count

    w_rate, w_work, w_idle, w_net = 0.36, 0.34, 0.17, 0.13
    cov_pct = _parse_percentage(rate_dom.get("commitment_coverage_percentage"))
    if cov_pct is not None and cov_pct >= 80.0:
        w_rate = 0.24  # Compute SPs mature; remaining opportunity shifts to DB/Spot/licensing
    disks_zero = _is_zero_disk_count(work_dom.get("unattached_disks_count"))
    sched_pct = _parse_percentage(work_dom.get("non_prod_scheduling_percentage"))
    if disks_zero and sched_pct is not None and sched_pct >= 80.0:
        w_idle = 0.08  # Idle cleanup & scheduling already mature; residual storage/snapshot lifecycle only
        w_work = 0.48  # Primary opportunity sits in production compute rightsizing/autoscaling
    if str(net_dom.get("maturity") or "").strip().lower() == "crawl":
        w_net = 0.20

    w_sum = w_rate + w_work + w_idle + w_net
    l1 = round(total_sav_m * (w_rate / w_sum), 1)
    l2 = round(total_sav_m * (w_work / w_sum), 1)
    l3 = round(total_sav_m * (w_idle / w_sum), 1)
    l4 = round(total_sav_m - l1 - l2 - l3, 1)
    if l4 < 0.1 and total_sav_m >= 0.4:
        l4 = 0.1
        l2 = round(total_sav_m - l1 - l3 - l4, 1)

    levers: List[Tuple[str, float]] = [
        ("Rate, DB &\nSpot Mix", l1),
        ("Workload\nRightsizing", l2),
        ("Storage &\nLifecycle", l3),
        ("Network &\nAI Efficiency", l4),
    ]
    total_sav_m = round(sum(v for _, v in levers), 1)
    optimized_m = round(baseline_m - total_sav_m, 1)
    realized_pct = round((total_sav_m / baseline_m) * 100.0, 1) if baseline_m > 0 else 0.0
    top_two_pct = round(((l1 + l2) / total_sav_m) * 100.0) if total_sav_m > 0 else 70

    # Quantify direct run-rate savings from actionable_recommendations (strictly excluding governance/allocation-only rows)
    from ..finops.validation import classify_recommendation_benefit_type
    near_term_rec_savings_m = 0.0
    quantified_rec_ids: List[str] = []
    quantified_recs: List[Tuple[str, str, float]] = []
    for rec in (data.get("actionable_recommendations") or []):
        if not isinstance(rec, dict):
            continue
        if classify_recommendation_benefit_type(rec) != "Direct Spend Reduction":
            continue
        est_usd = rec.get("estimated_annual_savings_usd")
        if isinstance(est_usd, (int, float)) and not isinstance(est_usd, bool) and est_usd > 0:
            val_m = float(est_usd) / 1_000_000.0
        else:
            imp = str(rec.get("financial_impact") or "")
            val_m = _parse_money_millions(imp, default_m=0.0) if any(ch.isdigit() for ch in imp) else 0.0
        if val_m > 0:
            near_term_rec_savings_m += val_m
            quantified_recs.append((str(rec.get("id") or ""), str(rec.get("title") or ""), val_m))
            if rec.get("id"):
                quantified_rec_ids.append(str(rec["id"]))
    near_term_rec_savings_m = round(near_term_rec_savings_m, 3)

    return {
        "baseline_m": baseline_m,
        "total_savings_m": total_sav_m,
        "optimized_m": optimized_m,
        "realized_pct": realized_pct,
        "target_pct": target_pct,
        "savings_range_label": raw_savings_str,
        "levers": levers,
        "top_two_pct": top_two_pct,
        "near_term_rec_savings_m": near_term_rec_savings_m,
        "quantified_rec_ids": quantified_rec_ids,
        "quantified_recs": quantified_recs,
    }


@_literal_text
def render_spend_savings_waterfall(data: Dict[str, Any], out_path: str) -> Optional[str]:
    """Renders what recommendations quantify (solid) apart from what nobody has scoped (hatched).

    There is deliberately no "optimized run-rate" bar: subtracting an unvalidated
    estimate from real spend reads as a forecast. Returns None if annual spend or a
    savings estimate was not captured."""
    from ..finops.validation import compute_savings_position, format_savings_usd

    bridge = compute_spend_savings_bridge(data)
    position = compute_savings_position(data) if bridge else None
    if not bridge or not position:
        return None
    low, high = position["range_low_usd"] / 1e6, position["range_high_usd"] / 1e6
    scoped = bridge["near_term_rec_savings_m"]

    def money(value: float) -> str:
        return format_savings_usd(round(value * 1e6))

    # (label, start, end, text, kind)
    rows: List[Tuple[str, float, float, str, str]] = []
    recs = bridge["quantified_recs"]
    if 1 < len(recs) <= 6:
        running = 0.0
        for rec_id, title, value in recs:
            words = textwrap.shorten(f"{rec_id} {title}".strip(), width=105, placeholder="…")
            rows.append((textwrap.fill(words, 38), running, running + value, money(value), "rec"))
            running += value
    if scoped > 0:
        rows.append(("Quantified total (gross,\nbefore overlap is removed)", 0.0, scoped, money(scoped), "total"))
    if high > scoped:
        start = min(scoped, low)
        text = money(high - scoped) if high - low < 0.005 or low <= scoped else f"{money(low - scoped)} - {money(high - scoped)}"
        rows.append(("Not yet scoped\n(unvalidated)", start if low > scoped else scoped, high, text, "open"))
    if not rows:
        return None

    height = 1.25 + 0.52 * len(rows)
    fig = plt.figure(figsize=(9.4, height), dpi=230)
    fig.patch.set_facecolor("#FFFFFF")
    ax = fig.add_axes([0.31, 0.50 / height, 0.65, 1 - 1.0 / height])
    span = max(high, scoped)
    for i, (label, start, end, text, kind) in enumerate(rows):
        if kind == "open":
            ax.barh(i, end - start, left=start, height=0.56, facecolor="#F1F5F9", edgecolor="#94A3B8",
                    hatch="////", linewidth=0.8, zorder=3)
        else:
            ax.barh(i, end - start, left=start, height=0.56, zorder=3,
                    color=HEX_HEADER_BLUE if kind == "total" else HEX_CURRENT_BLUE)
        inside = kind == "open"
        ax.text(
            (start + end) / 2 if inside else end + span * 0.012, i, text,
            ha="center" if inside else "left", va="center", fontsize=9.5, fontweight="bold", zorder=5,
            color=HEX_SLATE if inside else HEX_NAVY,
            bbox={"facecolor": "#FFFFFF", "edgecolor": "none", "pad": 1.5} if inside else None,
        )
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in rows], fontsize=8.5, color=HEX_SLATE)
    ax.invert_yaxis()
    ax.set_xlim(0, span * 1.08)
    ax.set_xlabel("Estimated savings ($M per year)", fontsize=9, color=HEX_MUTED)
    ax.tick_params(axis="x", labelsize=9, colors=HEX_MUTED)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="x", linewidth=0.6, color="#E2E8F0", zorder=1)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(HEX_BORDER)
    range_text = money(high) if high - low < 0.005 else f"{money(low)} - {money(high)}"
    fig.text(0.02, 1 - 0.24 / height, f"Savings opportunity: {range_text} a year estimated on ${bridge['baseline_m']:.1f}M spend",
             fontsize=11, fontweight="bold", color=HEX_NAVY, va="center")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=230, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


_FINOPS_SCENARIO_PHASE_COLORS = {
    "Phase 1: Quick Wins": "#DCFCE7",
    "Phase 2: Operational Foundations": "#DBEAFE",
    "Phase 3: Scale & Continuous Governance": "#EDE9FE",
}


@_literal_text
def render_efficiency_scenario_chart(data: Dict[str, Any], out_path: str) -> Optional[str]:
    """Renders simulate_finops_savings_and_risk's 12-month trajectory as its own
    explicitly-labeled "modeled scenario" chart -- an independent, formula-driven
    what-if simulation, additive to (never replacing) the assessor-captured
    executive_summary savings figures shown elsewhere in the deck. Returns None
    when the simulation has no usable baseline or produced zero recommendations,
    matching this module's zero-fabrication convention of omitting slides with
    no data."""
    from process_toolkit.finops.simulation import simulate_finops_savings_and_risk

    sim = simulate_finops_savings_and_risk(data)
    # A recommendation can be included by simulate_finops_savings_and_risk even
    # when its own projected savings rounds to $0 (e.g. commitment coverage is
    # already past the 80% target) -- not useful to surface on a savings chart.
    usable_recs = [r for r in (sim.get("simulated_recommendations") or []) if r.get("projected_annual_savings", 0) > 0]
    if sim.get("status") == "ERROR" or not usable_recs:
        return None

    trajectory = sim["monthly_trajectory"]
    months = [t["month"] for t in trajectory]
    cum_k = [t["cumulative_savings"] / 1000.0 for t in trajectory]
    phases = [t["phase"] for t in trajectory]

    fig = plt.figure(figsize=(11.5, 4.8), dpi=220)
    fig.patch.set_facecolor("#FFFFFF")

    ax_bg = fig.add_axes([0.01, 0.02, 0.98, 0.96])
    ax_bg.set_xlim(0, 100)
    ax_bg.set_ylim(0, 50)
    ax_bg.axis("off")
    ax_bg.add_patch(FancyBboxPatch(
        (0.5, 0.5), 99, 49,
        boxstyle="round,pad=0.3,rounding_size=1.4",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
    ))
    ax_bg.text(2.5, 46.3, "12-Month Modeled Efficiency Scenario", fontsize=10.8, fontweight="bold", color=HEX_NAVY, va="center")
    # CONFIRMED AS A REAL BUG: drawn with no width constraint at the figure's
    # full 0-100 axis span, this disclaimer ran straight across the boundary
    # with the right-hand recommendations panel and overlapped its heading.
    # Wrap it to the left (chart) column's own width instead.
    subtitle_lines = textwrap.wrap(
        "CONSERVATIVE WHAT-IF STRESS TEST (Workload + Netted Commitment Coverage to 80% only) — "
        "excludes DB/licensing/network/architecture initiatives in the broader Executive Summary range.",
        width=74,
    )
    ax_bg.text(
        2.5, 42.6, "\n".join(subtitle_lines),
        fontsize=6.9, style="italic", color=HEX_MUTED, va="center", linespacing=1.3,
    )

    ax = fig.add_axes([0.07, 0.11, 0.56, 0.64])
    ax.set_facecolor("#FFFFFF")
    start_idx = 0
    for i in range(1, len(months) + 1):
        if i == len(months) or phases[i] != phases[start_idx]:
            ax.axvspan(
                months[start_idx] - 0.5, months[i - 1] + 0.5,
                color=_FINOPS_SCENARIO_PHASE_COLORS.get(phases[start_idx], "#F1F5F9"), alpha=0.55, zorder=0,
            )
            start_idx = i
    ax.plot(months, cum_k, color=HEX_CURRENT_BLUE, linewidth=2.6, marker="o", markersize=4, zorder=3)
    ax.fill_between(months, 0, cum_k, color=HEX_CURRENT_BLUE, alpha=0.14, zorder=2)
    ax.set_xlim(0.5, 12.5)
    ax.set_xticks(months)
    top_val = max(cum_k) if cum_k else 0.0
    ax.set_ylim(0, top_val * 1.22 if top_val > 0 else 1.0)
    ax.set_xlabel("Month", fontsize=8.4, color=HEX_MUTED)
    ax.set_ylabel("Cumulative Modeled Savings ($K)", fontsize=8.4, color=HEX_MUTED)
    ax.grid(axis="y", linestyle="--", linewidth=0.6, color="#E2E8F0", zorder=1)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(HEX_BORDER)
    ax.spines["bottom"].set_color(HEX_SLATE)
    ax.tick_params(labelsize=7.6, colors=HEX_MUTED)
    if cum_k:
        ax.annotate(
            f"${cum_k[-1]:,.0f}K Year-1 Cumul. Cash", xy=(months[-1], cum_k[-1]), xytext=(-6, 12),
            textcoords="offset points", ha="right", fontsize=8.1, fontweight="bold", color=HEX_NAVY,
        )
    legend_handles = [
        patches.Patch(facecolor=col, alpha=0.55, label=lbl.split(": ", 1)[1])
        for lbl, col in _FINOPS_SCENARIO_PHASE_COLORS.items() if lbl in set(phases)
    ]
    if legend_handles:
        ax.legend(handles=legend_handles, loc="upper left", fontsize=6.8, frameon=False)

    ax2 = fig.add_axes([0.665, 0.07, 0.32, 0.80])
    ax2.axis("off")
    ax2.set_xlim(0, 100)
    ax2.set_ylim(0, 100)
    ax2.text(2, 97, "MODELED RECOMMENDATIONS", fontsize=9.0, fontweight="bold", color=HEX_NAVY, va="top")
    y = 88
    for rec in usable_recs[:4]:
        lines = textwrap.wrap(rec["action"], width=42)[:2]
        if lines and len(" ".join(lines)) < len(rec["action"]):
            lines[-1] = lines[-1].rstrip(".,; ") + "…"
        label = "\n".join(lines) if lines else rec["action"]
        ax2.text(2, y, label, fontsize=7.3, fontweight="bold", color=HEX_SLATE, va="top", linespacing=1.15)
        y -= 10.5 if "\n" in label else 6.5
        sav_txt = f"${rec['projected_annual_savings']:,.0f}/yr".replace("$", r"\$")
        ax2.text(2, y, sav_txt, fontsize=7.6, color="#047857", fontweight="bold", va="top")
        y -= 10.5
    ax2.axhline(y + 4, xmin=0.02, xmax=0.98, color=HEX_BORDER, linewidth=0.9)
    total_txt = f"Total Modeled Annual Savings:\n${sim['projected_annual_savings']:,.0f}/yr ({sim['effective_savings_percentage']})".replace("$", r"\$")
    ax2.text(2, max(3, y - 3), total_txt, fontsize=7.8, fontweight="bold", color=HEX_NAVY, va="top", linespacing=1.2)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=220, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


@_literal_text
def render_5lens_radar_dashboard(data: Dict[str, Any], out_path: str) -> Optional[str]:
    """Renders a 2-panel 5-Lens Diagnostic Dashboard PNG:
    - Left: Polar Radar (Spider) Chart comparing Current vs. Target across the 5 FinOps Lenses (0-4)
    - Right: Lens-by-Lens Gap Bars + Primary Bottleneck Diagnostic Callout.
    Returns None if no per-lens scores were captured in ``lens_assessments``."""
    lens_keys = ("knowledge", "process", "metrics", "adoption", "automation")
    lens_labels = ["Knowledge", "Process", "Metrics", "Adoption", "Automation"]
    lens_assessments = [la for la in (data.get("lens_assessments") or []) if isinstance(la, dict)]
    if not lens_assessments:
        return None

    cur_avgs: List[float] = []
    tgt_avgs: List[float] = []
    any_cur_captured = False
    uncaptured_lenses: List[bool] = []
    for k in lens_keys:
        c_vals: List[float] = []
        t_vals: List[float] = []
        for la in lens_assessments:
            c_lenses = la.get("current_lenses") if isinstance(la.get("current_lenses"), dict) else {}
            t_lenses = la.get("target_lenses") if isinstance(la.get("target_lenses"), dict) else {}
            cv = c_lenses.get(k) if c_lenses.get(k) is not None else la.get(f"{k}_current")
            tv = t_lenses.get(k) if t_lenses.get(k) is not None else la.get(f"{k}_target")
            if cv is not None:
                c_vals.append(float(cv))
                any_cur_captured = True
            if tv is not None:
                t_vals.append(float(tv))
        cur_avgs.append(round(sum(c_vals) / len(c_vals), 2) if c_vals else 0.0)
        tgt_avgs.append(round(sum(t_vals) / len(t_vals), 2) if t_vals else (cur_avgs[-1]))
        # A lens with no captured current value defaults to 0.0 above purely
        # so the radar chart has a number to plot -- that 0.0 must not be
        # mistaken for a genuine "scored zero" result, so its axis label is
        # marked instead of silently looking identical to a real low score.
        uncaptured_lenses.append(not c_vals)

    if not any_cur_captured:
        return None

    lens_labels = [
        f"{label}\n(not assessed)" if uncaptured else label
        for label, uncaptured in zip(lens_labels, uncaptured_lenses)
    ]

    fig = plt.figure(figsize=(10.6, 4.4), dpi=230)
    fig.patch.set_facecolor("#FFFFFF")

    # Left panel border
    ax_lbg = fig.add_axes([0.01, 0.02, 0.48, 0.96])
    ax_lbg.set_xlim(0, 100)
    ax_lbg.set_ylim(0, 50)
    ax_lbg.axis("off")
    ax_lbg.add_patch(FancyBboxPatch(
        (0.5, 0.5), 99, 49,
        boxstyle="round,pad=0.3,rounding_size=1.4",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
    ))
    ax_lbg.text(50, 46.2, "5-LENS MATURITY RADAR (0-4 SCALE)", ha="center", va="center", fontsize=9.8, fontweight="bold", color=HEX_NAVY)

    # Polar radar axes
    ax_r = fig.add_axes([0.06, 0.06, 0.38, 0.70], polar=True)
    ax_r.set_facecolor("#FFFFFF")
    angles = [n / float(len(lens_labels)) * 2 * math.pi for n in range(len(lens_labels))]
    angles_closed = angles + [angles[0]]
    cur_closed = cur_avgs + [cur_avgs[0]]
    tgt_closed = tgt_avgs + [tgt_avgs[0]]

    ax_r.set_theta_offset(math.pi / 2)
    ax_r.set_theta_direction(-1)
    ax_r.set_xticks(angles)
    ax_r.set_xticklabels(lens_labels, fontsize=8.3, fontweight="bold", color=HEX_SLATE)
    ax_r.set_ylim(0, 4.2)
    ax_r.set_yticks([1, 2, 3, 4])
    ax_r.set_yticklabels(["1", "2", "3", "4"], fontsize=7.0, color=HEX_LIGHT_TEXT)
    ax_r.yaxis.grid(True, linestyle="--", color="#CBD5E1", linewidth=0.7)
    ax_r.xaxis.grid(True, linestyle="-", color="#E2E8F0", linewidth=0.7)
    ax_r.spines["polar"].set_color(HEX_BORDER)

    ax_r.plot(angles_closed, tgt_closed, color=HEX_TARGET_GREEN, linewidth=2.0, linestyle="--", label="Target")
    ax_r.fill(angles_closed, tgt_closed, color=HEX_TARGET_GREEN, alpha=0.18)
    ax_r.plot(angles_closed, cur_closed, color=HEX_CURRENT_BLUE, linewidth=2.4, label="Current")
    ax_r.fill(angles_closed, cur_closed, color=HEX_CURRENT_BLUE, alpha=0.28)
    ax_r.scatter(angles, cur_avgs, color=HEX_DOMAIN_BLUE, s=28, zorder=5)
    ax_r.legend(loc="upper right", bbox_to_anchor=(1.08, 1.10), frameon=False, fontsize=7.5)

    # Right panel: Lens Gap Breakdown + Primary Bottleneck
    ax_rbg = fig.add_axes([0.51, 0.02, 0.48, 0.96])
    ax_rbg.set_xlim(0, 100)
    ax_rbg.set_ylim(0, 50)
    ax_rbg.axis("off")
    ax_rbg.add_patch(FancyBboxPatch(
        (0.5, 0.5), 99, 49,
        boxstyle="round,pad=0.3,rounding_size=1.4",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
    ))
    ax_rbg.text(4.0, 46.0, "ORTHOGONAL LENS GAP DIAGNOSTICS", ha="left", va="center", fontsize=9.8, fontweight="bold", color=HEX_NAVY)

    ax_bar = fig.add_axes([0.635, 0.28, 0.32, 0.54])
    ax_bar.set_facecolor("#FFFFFF")
    y_pos = list(range(len(lens_labels) - 1, -1, -1))
    bh = 0.34
    for i, (cv, tv) in enumerate(zip(cur_avgs, tgt_avgs)):
        yp = y_pos[i]
        ax_bar.barh(yp + bh / 2, tv, height=bh, color=HEX_TARGET_GREEN, edgecolor="none", zorder=3)
        ax_bar.barh(yp - bh / 2, cv, height=bh, color=HEX_CURRENT_BLUE, edgecolor="none", zorder=3)
        ax_bar.text(tv + 0.08, yp + bh / 2, f"{tv:.1f}", va="center", ha="left", fontsize=7.2, fontweight="bold", color=HEX_SLATE)
        ax_bar.text(cv + 0.08, yp - bh / 2, f"{cv:.1f}", va="center", ha="left", fontsize=7.2, fontweight="bold", color=HEX_DOMAIN_BLUE)
    ax_bar.set_xlim(0, 4.75)
    ax_bar.set_xticks([0, 1, 2, 3, 4])
    ax_bar.set_yticks(y_pos)
    ax_bar.set_yticklabels(lens_labels, fontsize=8.0, fontweight="bold", color=HEX_SLATE)
    ax_bar.tick_params(axis="both", labelsize=7.5, length=0, pad=4)
    ax_bar.grid(axis="x", linestyle="--", linewidth=0.6, color="#E2E8F0", zorder=1)
    ax_bar.spines["top"].set_visible(False)
    ax_bar.spines["right"].set_visible(False)
    ax_bar.spines["bottom"].set_color(HEX_BORDER)
    ax_bar.spines["left"].set_color(HEX_BORDER)

    # An uncaptured lens defaults cur_avgs to 0.0 (the minimum possible), so it must be
    # excluded from "weakest assessed lens" selection -- otherwise a merely-unassessed
    # lens always wins the Primary Bottleneck callout instead of the genuinely weakest
    # scored one.
    assessed_idxs = [i for i, uncaptured in enumerate(uncaptured_lenses) if not uncaptured] or list(range(len(cur_avgs)))
    weak_idx = min(assessed_idxs, key=lambda idx: cur_avgs[idx])
    strong_idx = max(assessed_idxs, key=lambda idx: cur_avgs[idx])
    gap_weak = round(tgt_avgs[weak_idx] - cur_avgs[weak_idx], 1)
    ax_rbg.add_patch(FancyBboxPatch(
        (3.5, 2.5), 93, 9.2,
        boxstyle="round,pad=0.25,rounding_size=1.0",
        facecolor="#FEF3C7", edgecolor="#D97706", linewidth=1.0, zorder=2,
    ))
    weak_lbl = lens_labels[weak_idx].replace("\n", " ")
    strong_lbl = lens_labels[strong_idx].replace("\n", " ")
    _lens_remedy = {
        "Knowledge": "Expand role-based FinOps enablement, practitioner training, and architecture cost-pattern guides.",
        "Process": "Standardize monthly cadence, exception workflows, and clear Finance-Engineering RACI ownership.",
        "Metrics": "Publish automated KPI/unit-cost dashboards and tie variance thresholds to business-unit owners.",
        "Adoption": "Embed FinOps champions across product squads and integrate cost reviews into sprint rituals.",
        "Automation": "Embed policy-as-code guardrails, automated rightsizing PRs, and CI/CD cost checks.",
    }
    remedy_txt = _lens_remedy.get(weak_lbl, f"Prioritize targeted improvements to close the {weak_lbl} gap.")
    ax_rbg.text(
        6.0, 8.8,
        f"PRIMARY BOTTLENECK: {weak_lbl.upper()} ({cur_avgs[weak_idx]:.1f} / 4.0  |  Gap +{gap_weak:.1f})",
        ha="left", va="center", fontsize=8.0, fontweight="bold", color="#92400E", zorder=3,
    )
    remedy = ax_rbg.text(
        5.5, 5.2,
        f"Strongest: {strong_lbl} ({cur_avgs[strong_idx]:.1f}/4.0). {remedy_txt}",
        ha="left", va="center", fontsize=6.4, color="#78350F", zorder=3,
    )
    _shrink_text_to_width(ax_rbg, [remedy], 88.0)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=230, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


@_literal_text
def render_roi_effort_matrix(data: Dict[str, Any], profile: Dict[str, Any], out_path: str) -> str:
    """Renders a consulting-grade 2x2 ROI vs. Implementation Effort Prioritization Quadrant PNG
    visualizing Quick Wins, Strategic Bets, Tactical Hygiene, and Cost-to-Optimize Deferrals."""
    recs = [r for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict)][:6]

    def _effort_x(eff: Any, idx: int) -> float:
        s = str(eff or "medium").lower()
        # Keep Low strictly inside Quick Wins/Hygiene (<5.0) and Medium/High strictly >=5.2 (Strategic/Defer)
        if "low" in s and "medium" not in s:
            base = 2.4
            jitter = ((idx % 3) - 1) * 0.75
            return min(4.5, max(1.1, base + jitter))
        if "high" in s:
            base = 8.0
            jitter = ((idx % 3) - 1) * 0.6
            return min(9.2, max(6.8, base + jitter))
        base = 6.0
        jitter = ((idx % 3) - 1) * 0.55
        return min(7.2, max(5.25, base + jitter))

    def _impact_y_text_fallback(imp: Any) -> str:
        """Used only when priority is missing/unrecognized -- "high"/
        "medium" keyword checks, deliberately without the old "m" in s /
        "$" in s checks that matched almost any real financial_impact
        string."""
        s = str(imp or "").lower()
        if "high" in s:
            return "high"
        if "medium" in s or "avoid" in s:
            return "medium"
        return "low"

    def _impact_y(imp: Any, pri: Any, idx: int) -> float:
        # CONFIRMED AS A REAL BUG: "m" in s and "$" in s matched almost
        # any real financial_impact string (nearly all contain a dollar
        # amount, and words like "Margin"/"Monthly" contain "m"), so this
        # heuristic was effectively priority-agnostic -- confirmed against
        # this repo's own shipped example data, where it misclassified a
        # P3 item ("Strategic Margin & ESG") and a P2 item ("$200k/yr
        # Savings") into the P1 tier. The real `priority` field (P1/P2/P3)
        # is checked first now; the impact-text heuristic is only a
        # fallback for items with no priority set at all.
        p = str(pri or "").strip().lower()
        if p in ("p1", "1"):
            base = 8.0
        elif p in ("p2", "2"):
            base = 5.6
        elif p in ("p3", "3"):
            base = 3.6
        elif _impact_y_text_fallback(imp) == "high":
            base = 8.0
        elif _impact_y_text_fallback(imp) == "medium":
            base = 5.6
        else:
            base = 3.6
        jitter = (((idx + 1) % 3) - 1) * 0.65
        return min(9.1, max(1.4, base + jitter))

    items: List[Dict[str, Any]] = []
    if recs:
        for idx, r in enumerate(recs):
            items.append({
                "num": idx + 1,
                "id": str(r.get("id") or f"REC-0{idx+1}"),
                "title": str(r.get("title") or "FinOps Action"),
                "impact_label": str(r.get("financial_impact") or r.get("priority") or "High"),
                "effort_label": str(r.get("effort") or "not captured"),
                "x": _effort_x(r.get("effort"), idx),
                "y": _impact_y(r.get("financial_impact"), r.get("priority"), idx),
            })
    else:
        # CONFIRMED AS A REAL BUG: this used to fall back to 6 fully
        # specific-looking fabricated recommendations (titles, IDs, plotted
        # positions) presented as if they were the client's own analysis --
        # the same "fabricated specific data standing in for real input"
        # anti-pattern already removed twice elsewhere in this codebase's
        # FinOps rendering. An assessment with no recommendations yet gets
        # an honest empty quadrant instead.
        items = []

    fig = plt.figure(figsize=(10.8, 4.6), dpi=230)
    fig.patch.set_facecolor("#FFFFFF")

    # Outer frame
    ax_bg = fig.add_axes([0.01, 0.02, 0.98, 0.96])
    ax_bg.set_xlim(0, 100)
    ax_bg.set_ylim(0, 50)
    ax_bg.axis("off")
    ax_bg.add_patch(FancyBboxPatch(
        (0.5, 0.5), 99, 49,
        boxstyle="round,pad=0.3,rounding_size=1.4",
        facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
    ))
    ax_bg.text(2.5, 46.2, "ROI vs. Implementation Effort Prioritization Matrix (Cost-to-Optimize Lens)", fontsize=10.6, fontweight="bold", color=HEX_NAVY, va="center")

    # Left quadrant plot
    ax = fig.add_axes([0.07, 0.14, 0.49, 0.72])
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)

    # 4 Quadrant fills
    ax.add_patch(patches.Rectangle((0, 5), 5, 5, facecolor="#DCFCE7", alpha=0.55, zorder=1))   # Quick Wins
    ax.add_patch(patches.Rectangle((5, 5), 5, 5, facecolor="#DBEAFE", alpha=0.55, zorder=1))   # Strategic
    ax.add_patch(patches.Rectangle((0, 0), 5, 5, facecolor="#FEF3C7", alpha=0.45, zorder=1))   # Hygiene
    ax.add_patch(patches.Rectangle((5, 0), 5, 5, facecolor="#F1F5F9", alpha=0.75, zorder=1))   # Defer
    ax.axhline(5, color=HEX_MUTED, linestyle="--", linewidth=1.0, zorder=2)
    ax.axvline(5, color=HEX_MUTED, linestyle="--", linewidth=1.0, zorder=2)

    ax.text(0.3, 9.45, "QUICK WINS (Do First)", fontsize=7.6, fontweight="bold", color="#166534", va="top", zorder=3)
    ax.text(9.7, 9.45, "STRATEGIC BETS (Plan & Fund)", fontsize=7.6, fontweight="bold", color="#1E40AF", ha="right", va="top", zorder=3)
    ax.text(0.3, 0.45, "TACTICAL HYGIENE", fontsize=7.2, fontweight="bold", color="#92400E", va="bottom", zorder=3)
    ax.text(9.7, 0.45, "DEFER (Cost-to-Optimize Guardrail)", fontsize=7.0, fontweight="bold", color="#475569", ha="right", va="bottom", zorder=3)

    for it in items:
        q_col = "#15803D" if (it["x"] < 5 and it["y"] >= 5) else ("#1D4ED8" if it["y"] >= 5 else "#D97706")
        ax.scatter(it["x"], it["y"], s=340, color=q_col, edgecolors="#FFFFFF", linewidth=1.8, zorder=5)
        ax.text(it["x"], it["y"], str(it["num"]), ha="center", va="center", fontsize=8.5, fontweight="bold", color="#FFFFFF", zorder=6)

    if not items:
        ax.text(5, 5, "No actionable recommendations\nhave been assessed yet.", ha="center", va="center",
                 fontsize=9, fontweight="bold", color=HEX_MUTED, zorder=5)

    ax.set_xticks([1.5, 5.0, 8.5])
    ax.set_xticklabels(["Low Effort", "Medium Effort", "High Effort"], fontsize=7.8, fontweight="bold", color=HEX_SLATE)
    ax.set_yticks([1.5, 5.0, 8.5])
    ax.set_yticklabels(["Low", "Medium", "High"], fontsize=7.8, fontweight="bold", color=HEX_SLATE)
    ax.set_xlabel("Implementation Effort & Engineering Cost to Optimize  →", fontsize=7.8, fontweight="bold", color=HEX_MUTED, labelpad=4)
    ax.set_ylabel("Financial / Maturity Impact (ROI)  →", fontsize=7.8, fontweight="bold", color=HEX_MUTED, labelpad=4)
    ax.tick_params(length=0)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color(HEX_SLATE)

    # Right legend panel listing numbered recommendations cleanly without mid-word clipping
    ax_leg = fig.add_axes([0.575, 0.06, 0.405, 0.81])
    ax_leg.set_xlim(0, 100)
    ax_leg.set_ylim(0, 100)
    ax_leg.axis("off")
    ax_leg.text(1.5, 97.2, "INITIATIVE KEY (BY PRIORITY)", fontsize=8.4, fontweight="bold", color=HEX_DOMAIN_BLUE, va="center")
    if not items:
        ax_leg.text(1.5, 89, "Recommendations will appear here once\nthe assessment identifies prioritized actions.",
                     fontsize=7.4, color=HEX_MUTED, va="top")

    step_y = 15.2
    for idx, it in enumerate(items):
        cy = 86.2 - idx * step_y
        q_col = "#15803D" if (it["x"] < 5 and it["y"] >= 5) else ("#1D4ED8" if it["y"] >= 5 else "#D97706")
        ax_leg.add_patch(FancyBboxPatch(
            (1.0, cy - 6.2), 97.5, 13.6,
            boxstyle="round,pad=0.2,rounding_size=1.2",
            facecolor="#F8FAFC", edgecolor="#E2E8F0", linewidth=0.8, zorder=1,
        ))
        ax_leg.add_patch(patches.Circle((6.8, cy + 0.6), 3.4, facecolor=q_col, zorder=2))
        ax_leg.text(6.8, cy + 0.6, str(it["num"]), ha="center", va="center", fontsize=7.6, fontweight="bold", color="#FFFFFF", zorder=3)

        wrapped_lines = textwrap.wrap(it["title"], width=44)
        if len(wrapped_lines) > 2:
            wrapped_lines = [wrapped_lines[0], wrapped_lines[1][:41].rstrip() + "..."]
        if len(wrapped_lines) == 1:
            ax_leg.text(12.8, cy + 2.8, wrapped_lines[0], ha="left", va="center", fontsize=7.1, fontweight="bold", color=HEX_NAVY, zorder=3)
            meta_y = cy - 2.3
        else:
            ax_leg.text(12.8, cy + 4.3, wrapped_lines[0], ha="left", va="center", fontsize=6.6, fontweight="bold", color=HEX_NAVY, zorder=3)
            ax_leg.text(12.8, cy + 0.6, wrapped_lines[1], ha="left", va="center", fontsize=6.6, fontweight="bold", color=HEX_NAVY, zorder=3)
            meta_y = cy - 3.6
        meta = ax_leg.text(
            12.8, meta_y,
            f"{it['id']}  |  Effort: {it['effort_label']}  |  Impact: {it['impact_label']}",
            ha="left", va="center", fontsize=6.2, color=HEX_MUTED, zorder=3,
        )
        _shrink_text_to_width(ax_leg, [meta], 84.0)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=230, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


@_literal_text
def render_weighting_model_chart(profile: Dict[str, Any], out_path: str) -> str:
    """Renders a high-resolution, boardroom-legible 2-panel Capability Weighting Model PNG:
    - Left panel: 4 FinOps Foundation Domains percentage weight distribution (summing to 100%)
    - Right panel: Top 10 Weighted Capabilities across the 22 capabilities (color-coded by domain)"""
    fig = plt.figure(figsize=(12.2, 4.15), dpi=240)
    fig.patch.set_facecolor("#FFFFFF")

    weights_info = profile.get("weights") or {}
    preset_raw = str(weights_info.get("preset") or "enterprise_default")
    preset_label = preset_raw.replace("_", " ").title()
    is_custom = bool(weights_info.get("is_custom"))
    domains = profile.get("domains") or []

    dom_colors = {
        "understand_usage_and_cost": "#0284C7",  # Sky blue
        "optimize_usage_and_cost": "#1E3A8A",    # Royal navy
        "quantify_business_value": "#0D9488",    # Teal
        "manage_finops_practice": "#6366F1",     # Indigo
    }

    # Outer header
    ax_hdr = fig.add_axes([0.01, 0.86, 0.98, 0.13])
    ax_hdr.set_xlim(0, 100)
    ax_hdr.set_ylim(0, 10)
    ax_hdr.axis("off")
    ax_hdr.text(
        0.5, 7.0,
        "FINOPS SCORING METHODOLOGY & CAPABILITY WEIGHTING MODEL (100% NORMALIZED)",
        ha="left", va="center", fontsize=12.2, fontweight="bold", color=HEX_NAVY,
    )
    w_cur = profile.get("overall_current")
    u_cur = profile.get("unweighted_current") if profile.get("unweighted_current") is not None else w_cur
    score_segment = (
        f"   |   Weighted Score: {w_cur:.1f}/5.0  (Unweighted: {u_cur:.1f}/5.0)"
        if w_cur is not None and u_cur is not None
        else ""
    )
    ax_hdr.text(
        0.5, 2.0,
        f"Active Profile: {preset_label} ({'Custom' if is_custom else 'Default'}){score_segment}   |   "
        "Configurable via FinOps Consultant & Excel",
        ha="left", va="center", fontsize=9.0, fontweight="bold", color=HEX_SLATE,
    )

    # Left Card: 4 Domain Percentage Weights
    ax_l_bg = fig.add_axes([0.01, 0.02, 0.46, 0.82])
    ax_l_bg.set_xlim(0, 100)
    ax_l_bg.set_ylim(0, 100)
    ax_l_bg.axis("off")
    ax_l_bg.add_patch(FancyBboxPatch(
        (0.6, 0.8), 98.8, 98.4,
        boxstyle="round,pad=0.3,rounding_size=2.2",
        facecolor="#F8FAFC", edgecolor=HEX_BORDER, linewidth=1.2, zorder=1,
    ))
    ax_l_bg.text(3.5, 92, "DOMAIN WEIGHT DISTRIBUTION (SUM = 100%)", ha="left", va="center", fontsize=9.8, fontweight="bold", color=HEX_NAVY)

    ax_l = fig.add_axes([0.175, 0.12, 0.275, 0.61])
    ax_l.set_facecolor("#F8FAFC")
    y_dom = list(range(len(domains) - 1, -1, -1))
    max_dom_w = max([float(d.get("weight_pct", 25.0)) for d in domains] + [35.0])
    for idx, d in enumerate(domains):
        w_val = float(d.get("weight_pct", 25.0))
        c = dom_colors.get(d["key"], HEX_CURRENT_BLUE)
        ax_l.barh(y_dom[idx], w_val, height=0.56, color=c, edgecolor="none", zorder=3)
        score_tag = f" (Score {d['current_score']:.1f})" if d.get("current_score") is not None else " (Not Assessed)"
        ax_l.text(
            w_val + max_dom_w * 0.03, y_dom[idx],
            f"{w_val:.0f}%{score_tag}",
            va="center", ha="left", fontsize=9.0, fontweight="bold", color=HEX_NAVY, zorder=4,
        )
    ax_l.set_xlim(0, max_dom_w * 1.82)
    ax_l.set_yticks(y_dom)
    ax_l.set_yticklabels([d["overview_label"] for d in domains], fontsize=8.4, fontweight="bold", color=HEX_NAVY)
    ax_l.set_xlabel("Domain Share (%)", fontsize=8.5, fontweight="bold", color=HEX_SLATE)
    ax_l.spines["top"].set_visible(False)
    ax_l.spines["right"].set_visible(False)
    ax_l.spines["bottom"].set_color(HEX_BORDER)
    ax_l.spines["left"].set_color(HEX_SLATE)
    ax_l.tick_params(axis="both", labelsize=8.2, colors=HEX_SLATE, length=0)
    ax_l.grid(axis="x", linestyle="--", alpha=0.4, color=HEX_BORDER, zorder=1)

    # Right Card: Top 10 Weighted Capabilities across all 22
    ax_r_bg = fig.add_axes([0.49, 0.02, 0.50, 0.82])
    ax_r_bg.set_xlim(0, 100)
    ax_r_bg.set_ylim(0, 100)
    ax_r_bg.axis("off")
    ax_r_bg.add_patch(FancyBboxPatch(
        (0.6, 0.8), 98.8, 98.4,
        boxstyle="round,pad=0.3,rounding_size=2.2",
        facecolor="#F8FAFC", edgecolor=HEX_BORDER, linewidth=1.2, zorder=1,
    ))
    ax_r_bg.text(3.2, 92, "TOP 10 WEIGHTED CAPABILITIES (OF 22 TOTAL)", ha="left", va="center", fontsize=9.8, fontweight="bold", color=HEX_NAVY)

    all_caps = []
    for d in domains:
        for c in d.get("capabilities", []):
            all_caps.append((c["name"], float(c.get("weight_pct", 0.0)), d["key"], c["current_score"]))
    all_caps.sort(key=lambda item: (-item[1], item[0]))
    top_caps = all_caps[:10]

    ax_r = fig.add_axes([0.695, 0.12, 0.275, 0.61])
    ax_r.set_facecolor("#F8FAFC")
    y_cap = list(range(len(top_caps) - 1, -1, -1))
    max_cap_w = max([item[1] for item in top_caps] + [10.0])
    for idx, (c_name, c_w, d_key, c_score) in enumerate(top_caps):
        col = dom_colors.get(d_key, HEX_CURRENT_BLUE)
        ax_r.barh(y_cap[idx], c_w, height=0.64, color=col, edgecolor="none", zorder=3)
        ax_r.text(
            c_w + max_cap_w * 0.03, y_cap[idx],
            f"{c_w:.1f}%",
            va="center", ha="left", fontsize=8.6, fontweight="bold", color=HEX_NAVY, zorder=4,
        )
    ax_r.set_xlim(0, max_cap_w * 1.28)
    ax_r.set_yticks(y_cap)
    ax_r.set_yticklabels([item[0] for item in top_caps], fontsize=8.2, fontweight="bold", color=HEX_NAVY)
    ax_r.set_xlabel("Capability Weight (%)", fontsize=8.5, fontweight="bold", color=HEX_SLATE)
    ax_r.spines["top"].set_visible(False)
    ax_r.spines["right"].set_visible(False)
    ax_r.spines["bottom"].set_color(HEX_BORDER)
    ax_r.spines["left"].set_color(HEX_SLATE)
    ax_r.tick_params(axis="both", labelsize=8.2, colors=HEX_SLATE, length=0)
    ax_r.grid(axis="x", linestyle="--", alpha=0.4, color=HEX_BORDER, zorder=1)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=240, bbox_inches="tight", pad_inches=0.06, facecolor="#FFFFFF")
    plt.close(fig)
    return out_path


def _safe_render(label: str, fn, *args: Any) -> Optional[str]:
    """Runs one chart renderer, returning None (and logging) on failure
    instead of propagating -- CONFIRMED AS A REAL BUG: a single failing
    render_* call used to take the ENTIRE bundle down via an uncaught
    exception, including the already-computed `profile`, which the Word
    report's capability-details narrative (definitions, recommendations,
    action items -- not just chart images) depends on. One bad chart
    should not silently delete the rest of the report's written content."""
    try:
        return fn(*args)
    except Exception:
        logger.exception("Failed to render FinOps chart '%s'; continuing without it.", label)
        return None


def generate_finops_chart_bundle(
    data: Dict[str, Any],
    out_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Generates the complete bundle of FinOps Foundation visual charts for a report/deck.
    Returns a dict with `profile` and absolute paths to all rendered PNGs --
    `profile` is always present even if individual chart renders fail (see
    _safe_render); only an outright failure to resolve the profile itself
    propagates to the caller.

    Results are cached by a hash of `data`'s content when out_dir is not
    explicitly provided (the normal case for both the Word report and
    pptx deck builders), so generating both deliverables for the same
    assessment in one request only renders the chart bundle once -- see
    _CHART_BUNDLE_CACHE above."""
    cache_key = _chart_bundle_cache_key(data) if out_dir is None else None
    if cache_key is not None:
        cached = _CHART_BUNDLE_CACHE.get(cache_key)
        if cached is not None and os.path.isdir(cached.get("chart_dir", "")):
            _CHART_BUNDLE_CACHE.move_to_end(cache_key)
            return cached

    target_dir = out_dir or tempfile.mkdtemp(prefix="finops_charts_")
    os.makedirs(target_dir, exist_ok=True)
    profile = resolve_finops_framework_profile(data)

    has_assessed_caps = profile.get("assessed_capability_count", 0) > 0
    has_assessed_domains = profile.get("assessed_domain_count", 0) > 0
    has_maturity_scores = bool(profile.get("has_maturity_scores"))
    has_custom_weights = bool(isinstance(data.get("capability_weights"), dict) and has_captured_value(data.get("capability_weights")))

    framework_map = (
        _safe_render("domains_map", render_domains_capabilities_map, os.path.join(target_dir, "finops_domains_map.png"))
        if has_assessed_caps
        else None
    )
    exec_overview = (
        _safe_render("executive_overview", render_executive_maturity_overview, profile, os.path.join(target_dir, "finops_executive_overview.png"))
        if has_maturity_scores
        else None
    )
    full_dashboard = (
        _safe_render("full_dashboard", render_full_maturity_dashboard, profile, os.path.join(target_dir, "finops_maturity_dashboard.png"))
        if has_assessed_caps
        else None
    )
    capability_ratings = (
        _safe_render("capability_ratings", render_capability_rating_chart, profile, os.path.join(target_dir, "finops_capability_ratings.png"))
        if has_assessed_caps
        else None
    )
    capability_grid = (
        _safe_render("capability_grid", render_capability_grid_dashboard, profile, os.path.join(target_dir, "finops_capability_grid.png"))
        if has_assessed_caps
        else None
    )
    adoption_playbook = (
        _safe_render("adoption_playbook", render_adoption_ocm_playbook, profile, os.path.join(target_dir, "finops_adoption_playbook.png"))
        if has_captured_adoption_playbook(data)
        else None
    )
    savings_bridge = compute_spend_savings_bridge(data)
    savings_waterfall = (
        _safe_render("savings_waterfall", render_spend_savings_waterfall, data, os.path.join(target_dir, "finops_savings_waterfall.png"))
        if savings_bridge is not None
        else None
    )
    efficiency_scenario = _safe_render(
        "efficiency_scenario", render_efficiency_scenario_chart, data, os.path.join(target_dir, "finops_efficiency_scenario.png"),
    )
    lens_radar = (
        _safe_render("lens_radar", render_5lens_radar_dashboard, data, os.path.join(target_dir, "finops_5lens_radar.png"))
        if has_captured_lens_assessments(data)
        else None
    )
    roi_matrix = (
        _safe_render("roi_matrix", render_roi_effort_matrix, data, profile, os.path.join(target_dir, "finops_roi_effort_matrix.png"))
        if has_captured_recommendations(data)
        else None
    )
    weighting_model = (
        _safe_render("weighting_model", render_weighting_model_chart, profile, os.path.join(target_dir, "finops_weighting_model.png"))
        if (has_assessed_domains or has_custom_weights)
        else None
    )

    domain_charts: Dict[str, str] = {}
    for dom in profile["domains"]:
        if not dom.get("assessed"):
            continue
        c_path = os.path.join(target_dir, f"finops_domain_{dom['key']}.png")
        rendered = _safe_render(f"domain_card[{dom['key']}]", render_domain_capability_card, dom, c_path)
        if rendered:
            domain_charts[dom["key"]] = rendered

    bundle = {
        "profile": profile,
        "savings_bridge": savings_bridge,
        "framework_map": framework_map,
        "executive_overview": exec_overview,
        "full_dashboard": full_dashboard,
        "capability_ratings": capability_ratings,
        "capability_grid": capability_grid,
        "adoption_playbook": adoption_playbook,
        "savings_waterfall": savings_waterfall,
        "efficiency_scenario": efficiency_scenario,
        "lens_radar": lens_radar,
        "roi_matrix": roi_matrix,
        "weighting_model": weighting_model,
        "domain_charts": domain_charts,
        "chart_dir": target_dir,
    }

    if cache_key is not None:
        _CHART_BUNDLE_CACHE[cache_key] = bundle
        _CHART_BUNDLE_CACHE.move_to_end(cache_key)
        while len(_CHART_BUNDLE_CACHE) > _CHART_BUNDLE_CACHE_MAX_ENTRIES:
            _evict_oldest_chart_bundle_cache_entry()

    return bundle
