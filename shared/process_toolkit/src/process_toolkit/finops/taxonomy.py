"""Canonical FinOps Foundation Framework (2026) Single-Source-of-Truth Taxonomy Registry.

All FinOps modules (`weights.py`, `spreadsheet.py`, `update.py`, `finops_charts.py`,
`presentation.py`) derive their 4 Domains, 22 Capabilities, 8 Scorecard Areas,
weighting guidance, rubrics, legacy 2024 aliases, and shared-bucket weight routing
from this module so taxonomy drift across files is structurally impossible.

Adapted from the FinOps Foundation Framework (https://www.finops.org/) under
Creative Commons Attribution 4.0 International (CC BY 4.0). Independent open-source
utility — not affiliated with, endorsed by, or certified by the FinOps Foundation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class DomainSpec:
    """Canonical specification of one of the 4 FinOps Foundation Domains."""

    key: str
    number: str
    display_name: str
    map_label: str


@dataclass(frozen=True)
class CapabilitySpec:
    """Canonical specification of one of the 22 official 2026 FinOps Capabilities."""

    id: str
    name: str
    domain_key: str
    default_weight: float
    former_name: str
    focus: str
    weighting_guidance: str
    legacy_aliases: Tuple[str, ...] = ()
    map_short_name: Optional[str] = None

    @property
    def map_label(self) -> str:
        return self.map_short_name or self.name


@dataclass(frozen=True)
class ScorecardAreaSpec:
    """Canonical specification of one of the 8 Excel Scorecard Capability Areas."""

    id: str
    label: str
    short_domain: str
    phase: str
    default_weight: float
    capability_names: Tuple[str, ...]
    rubric_crawl: str
    rubric_walk: str
    rubric_run: str
    rubric_action: str


@dataclass(frozen=True)
class LegacyDomainRoutingSpec:
    """Routes one of the 9 legacy `domains.*` JSON keys into its Scorecard area
    and proportional share of that area's weight."""

    domain_key: str
    scorecard_area_id: str
    share_of_area: float


# ==============================================================================
# 1. OFFICIAL 2026 FINOPS FOUNDATION DOMAINS (4)
# ==============================================================================

FINOPS_DOMAINS: Tuple[DomainSpec, ...] = (
    DomainSpec(
        key="understand_usage_and_cost",
        number="1.0",
        display_name="Understand Usage & Cost",
        map_label="Understand\nUsage & Cost",
    ),
    DomainSpec(
        key="optimize_usage_and_cost",
        number="2.0",
        display_name="Optimize Usage & Cost",
        map_label="Optimize\nUsage & Cost",
    ),
    DomainSpec(
        key="quantify_business_value",
        number="3.0",
        display_name="Quantify Business Value",
        map_label="Quantify Business Value",
    ),
    DomainSpec(
        key="manage_finops_practice",
        number="4.0",
        display_name="Manage the FinOps Practice",
        map_label="Manage the FinOps Practice",
    ),
)

DOMAIN_BY_KEY: Dict[str, DomainSpec] = {d.key: d for d in FINOPS_DOMAINS}
DOMAIN_DISPLAY_NAMES: Dict[str, str] = {d.key: d.display_name for d in FINOPS_DOMAINS}


# ==============================================================================
# 2. OFFICIAL 2026 FINOPS FOUNDATION CAPABILITIES (22)
# ==============================================================================

FINOPS_CAPABILITIES: Tuple[CapabilitySpec, ...] = (
    # 1.0 Understand Usage & Cost (25.0% default)
    CapabilitySpec(
        id="1.1",
        name="Data Ingestion",
        domain_key="understand_usage_and_cost",
        default_weight=5.0,
        former_name="Data Ingestion & Normalization",
        focus="Consolidating and normalizing raw multi-cloud, SaaS, and AI billing datasets into data warehouses via FOCUS 1.1.",
        weighting_guidance="CUR/FOCUS 1.1 billing pipeline completeness & ingestion latency.",
    ),
    CapabilitySpec(
        id="1.2",
        name="Allocation",
        domain_key="understand_usage_and_cost",
        default_weight=9.0,
        former_name="Cost Allocation (Metadata & Hierarchy)",
        focus="Assigning cloud, AI, and technology costs directly to business units, apps, and cost centers via tagging and account hierarchies.",
        weighting_guidance="Core cost attribution, tagging/labeling, and shared K8s/network splits.",
    ),
    CapabilitySpec(
        id="1.3",
        name="Reporting & Analytics",
        domain_key="understand_usage_and_cost",
        default_weight=6.0,
        former_name="Data Analysis and Showback",
        focus="Delivering self-service cost reporting dashboards and analytics tailored for engineering, finance, and leadership.",
        weighting_guidance="Showback visibility, persona dashboards, and self-service reporting.",
    ),
    CapabilitySpec(
        id="1.4",
        name="Anomaly Management",
        domain_key="understand_usage_and_cost",
        default_weight=5.0,
        former_name="Managing Anomalies",
        focus="Detecting, alerting, and rapidly resolving unexpected cost spikes using ML and threshold rules.",
        weighting_guidance="Real-time spend spike detection, triage SLAs, and root-cause alerting.",
    ),
    # 2.0 Optimize Usage & Cost (30.0% default)
    CapabilitySpec(
        id="2.1",
        name="Architecting & Workload Placement",
        domain_key="optimize_usage_and_cost",
        default_weight=5.0,
        former_name="Architecting for Cloud",
        focus="Designing cost-efficient architectures and choosing optimal workload placement across cloud, SaaS, managed services, and private environments.",
        weighting_guidance="Cost-aware architecture, serverless/modernization, and egress design.",
        legacy_aliases=("architecting for cloud",),
        map_short_name="Architecting & Placement",
    ),
    CapabilitySpec(
        id="2.2",
        name="Usage Optimization",
        domain_key="optimize_usage_and_cost",
        default_weight=9.0,
        former_name="Workload Optimization",
        focus="Continuous compute rightsizing, autoscaling, storage lifecycle tiering, waste remediation, and non-prod scheduling.",
        weighting_guidance="Compute rightsizing, idle/orphaned cleanup, and non-prod scheduling.",
        legacy_aliases=("workload optimization",),
    ),
    CapabilitySpec(
        id="2.3",
        name="Licensing & SaaS",
        domain_key="optimize_usage_and_cost",
        default_weight=5.0,
        former_name="Licensing & SaaS",
        focus="Optimizing software licenses (BYOL, Azure Hybrid Benefit) and multi-cloud SaaS subscription utilization.",
        weighting_guidance="BYOL/AHB portability, database licensing, and SaaS spend governance.",
    ),
    CapabilitySpec(
        id="2.4",
        name="Rate Optimization",
        domain_key="optimize_usage_and_cost",
        default_weight=9.0,
        former_name="Managing Commitment Based Discounts",
        focus="Maximizing discounted commitment coverage (Savings Plans, RIs, CUDs), staggered renewals, and Spot/Preemptible adoption.",
        weighting_guidance="Savings Plans, RIs, CUDs, Spot adoption, and commitment laddering.",
    ),
    CapabilitySpec(
        id="2.5",
        name="Sustainability",
        domain_key="optimize_usage_and_cost",
        default_weight=2.0,
        former_name="Cloud Sustainability",
        focus="Measuring and reducing operational carbon footprint and energy impact alongside cost and performance trade-offs.",
        weighting_guidance="Cloud carbon telemetry, green region placement, and ESG reporting.",
        legacy_aliases=("cloud sustainability",),
    ),
    # 3.0 Quantify Business Value (25.0% default)
    CapabilitySpec(
        id="3.1",
        name="Planning & Estimating",
        domain_key="quantify_business_value",
        default_weight=5.0,
        former_name="Planning & Estimating / Onboarding Workloads",
        focus="Shift-left cost estimation in CI/CD, workload onboarding readiness, and pre-deployment architecture cost modeling.",
        weighting_guidance="Pre-deployment cost modeling, migration TCO, and workload onboarding readiness reviews.",
        # "Onboarding Workloads" folds unambiguously into Planning & Estimating
        # (not Executive Strategy Alignment, which is a distinct C-suite capability).
        legacy_aliases=("onboarding workloads",),
    ),
    CapabilitySpec(
        id="3.2",
        name="Forecasting",
        domain_key="quantify_business_value",
        default_weight=7.0,
        former_name="Forecasting",
        focus="Predicting future technology spend with dynamic rolling models combining historical trends and business drivers.",
        weighting_guidance="Rolling 12-month forecast cadence and forecast-to-actual variance.",
    ),
    CapabilitySpec(
        id="3.3",
        name="Budgeting",
        domain_key="quantify_business_value",
        default_weight=5.0,
        former_name="Budget Management",
        focus="Setting and enforcing cloud financial budgets by team, project, and service with proactive controls.",
        weighting_guidance="Dynamic cloud budgets, threshold alerts, and funding guardrails.",
    ),
    CapabilitySpec(
        id="3.4",
        name="KPIs & Benchmarking",
        domain_key="quantify_business_value",
        default_weight=3.0,
        former_name="Benchmarking",
        focus="Defining actionable FinOps KPIs and comparing cloud efficiency internally across teams and externally against industry peers.",
        weighting_guidance="Internal/external efficiency comparisons and industry peer scoring.",
        legacy_aliases=("benchmarking",),
    ),
    CapabilitySpec(
        id="3.5",
        name="Unit Economics",
        domain_key="quantify_business_value",
        default_weight=5.0,
        former_name="Measuring Unit Costs",
        focus="Correlating cloud and AI expenditure to core business output KPIs (cost per order, customer, user, or 1k tokens).",
        weighting_guidance="Cloud cost per business unit output (order, user, transaction, token).",
    ),
    # 4.0 Manage the FinOps Practice (20.0% default)
    CapabilitySpec(
        id="4.1",
        name="FinOps Practice Operations",
        domain_key="manage_finops_practice",
        default_weight=5.0,
        former_name="Establishing a FinOps Decision & Accountability Structure / Culture",
        focus="Operating the central FinOps CoE, cross-functional working rhythms, and embedded champions network.",
        weighting_guidance="FinOps CoE charter, operating cadence, and cross-functional RACI.",
    ),
    CapabilitySpec(
        id="4.2",
        name="FinOps Education & Enablement",
        domain_key="manage_finops_practice",
        default_weight=2.0,
        former_name="FinOps Education & Enablement",
        focus="Training engineers, finance, and product teams on cloud economics and FinOps certifications.",
        weighting_guidance="FOCP training, engineering playbooks, and cost-aware culture.",
    ),
    CapabilitySpec(
        id="4.3",
        name="Governance, Policy & Risk",
        domain_key="manage_finops_practice",
        default_weight=4.0,
        former_name="Cloud Policy & Governance",
        focus="Establishing automated preventative and detective guardrails (SCPs, Azure Policy, GCP Org Policies, cost approvals) to manage risk.",
        weighting_guidance="Preventative SCP/Azure Policy/Org Policy guardrails and compliance.",
        legacy_aliases=("cloud policy & governance",),
    ),
    CapabilitySpec(
        id="4.4",
        name="Invoicing & Chargeback",
        domain_key="manage_finops_practice",
        default_weight=3.0,
        former_name="Chargeback & Finance Integration",
        focus="Reconciling provider invoices, discounts, and amortized commitments and executing showback or general-ledger chargeback.",
        weighting_guidance="ERP/GL integration, amortization accounting, and BU chargeback.",
    ),
    CapabilitySpec(
        id="4.5",
        name="FinOps Assessment",
        domain_key="manage_finops_practice",
        default_weight=1.5,
        former_name="FinOps Assessment",
        focus="Regularly benchmarking organizational FinOps maturity across the 5 Lenses and tracking gap closure roadmaps.",
        weighting_guidance="Periodic maturity tracking, 5-Lens reviews, and executive reporting.",
    ),
    CapabilitySpec(
        id="4.6",
        name="Executive Strategy Alignment",
        domain_key="manage_finops_practice",
        default_weight=1.5,
        former_name="Executive Sponsorship",
        focus="Connecting technology spend and business value directly to C-suite goals, investment decisions, and executive KPI reviews.",
        weighting_guidance="C-suite KPI reviews, OKR alignment, and executive investment trade-off governance.",
    ),
    CapabilitySpec(
        id="4.7",
        name="Automation, Tools & Services",
        domain_key="manage_finops_practice",
        default_weight=1.5,
        former_name="FinOps Tools & Services",
        focus="Evaluating, security-vetting, integrating, and automating native and third-party FinOps platforms and services.",
        weighting_guidance="Cloud-native + 3rd-party FinOps tooling stack and automation.",
        legacy_aliases=("finops tools & services",),
    ),
    CapabilitySpec(
        id="4.8",
        name="Intersecting Disciplines",
        domain_key="manage_finops_practice",
        default_weight=1.5,
        former_name="FinOps & Intersecting Frameworks",
        focus="Aligning FinOps with ITAM, ITSM, ITFM, SecOps, DevOps, and corporate financial accounting.",
        weighting_guidance="Alignment with ITAM, TBM, ITFM, Security, and Sustainability teams.",
    ),
)

CAPABILITY_BY_ID: Dict[str, CapabilitySpec] = {c.id: c for c in FINOPS_CAPABILITIES}
CAPABILITY_BY_NAME: Dict[str, CapabilitySpec] = {c.name: c for c in FINOPS_CAPABILITIES}

DOMAIN_TO_CAPABILITIES: Dict[str, List[str]] = {
    dom.key: [c.name for c in FINOPS_CAPABILITIES if c.domain_key == dom.key]
    for dom in FINOPS_DOMAINS
}

DEFAULT_CAPABILITY_WEIGHTS: Dict[str, float] = {
    c.name: c.default_weight for c in FINOPS_CAPABILITIES
}

CAPABILITY_WEIGHTING_GUIDANCE: Dict[str, str] = {
    c.name: c.weighting_guidance for c in FINOPS_CAPABILITIES
}

LEGACY_CAPABILITY_ALIASES: Dict[str, str] = {
    alias.lower(): c.name
    for c in FINOPS_CAPABILITIES
    for alias in c.legacy_aliases
}


def canonical_capability_lookup() -> Dict[str, str]:
    """Returns a case-insensitive lookup mapping any current canonical 2026 capability
    name (lowercased) or legacy 2024 alias to its canonical 2026 capability name."""
    lookup = {c.name.lower(): c.name for c in FINOPS_CAPABILITIES}
    lookup.update(LEGACY_CAPABILITY_ALIASES)
    return lookup


def build_rubric_capabilities_table() -> List[Dict[str, str]]:
    """Builds the alphabetically sorted 22-row reference table for the Excel
    '5-Lens Rubric & Framework' tab directly from FINOPS_CAPABILITIES."""
    return [
        {
            "capability": c.name,
            "domain": DOMAIN_DISPLAY_NAMES[c.domain_key],
            "former": c.former_name,
            "focus": c.focus,
        }
        for c in sorted(FINOPS_CAPABILITIES, key=lambda spec: spec.name.lower())
    ]


# ==============================================================================
# 3. OFFICIAL 8 SCORECARD CAPABILITY AREAS & RUBRICS
# ==============================================================================

FINOPS_SCORECARD_AREAS: Tuple[ScorecardAreaSpec, ...] = (
    ScorecardAreaSpec(
        id="CAP-001",
        label="Understand Usage & Cost: Cost Allocation & Tagging",
        short_domain="Cost Allocation & Tagging",
        phase="Inform",
        default_weight=15.0,
        capability_names=("Allocation", "Reporting & Analytics"),
        rubric_crawl="<50% directly allocated; untracked IT/AI cost dumping; tags defined only in wiki; no hierarchy segregation.",
        rubric_walk="50%-80% allocated; tagging policy with partial CI/CD linter; shared costs split evenly; pooled AI cluster tracking.",
        rubric_run=">80% directly allocated; >=90% taggable resource compliance; preventative deny policies (SCPs/Azure Policy); pod & per-model AI token attribution; automated TBM / Product P&L mapping.",
        rubric_action="Deploy tag-on-create Azure Policy / AWS SCP deny rules and implement shared cluster & AI token cost attribution.",
    ),
    ScorecardAreaSpec(
        id="CAP-002",
        label="Understand Usage & Cost: FOCUS 1.1 Ingestion & Anomaly Management",
        short_domain="FOCUS 1.1 Ingestion & Anomaly Management",
        phase="Inform",
        default_weight=10.0,
        capability_names=("Data Ingestion", "Anomaly Management"),
        rubric_crawl="Monthly aggregated invoices via reseller/manual exports; reactive spend discovery; >72h anomaly resolution.",
        rubric_walk="Account/service-level exports with weekly cadence; static threshold alerts; 24h-48h anomaly triage.",
        rubric_run="Continuous automated FOCUS 1.1 daily/near-real-time resource-level ingestion; ML anomaly detection (<8h triage SLA) with automated Slack/PagerDuty webhooks.",
        rubric_action="Enable direct FOCUS 1.1 billing exports and configure automated ML cost anomaly alerts with <8h triage runbooks.",
    ),
    ScorecardAreaSpec(
        id="CAP-003",
        label="Quantify Business Value: Planning, Budgeting & Forecasting",
        short_domain="Planning, Budgeting & Forecasting",
        phase="Inform",
        default_weight=15.0,
        capability_names=("Planning & Estimating", "Forecasting", "Budgeting"),
        rubric_crawl="Annual static spreadsheet; variance >20%; no pre-deployment cost estimation; no cloud budgets or alert-only caps.",
        rubric_walk="Quarterly forecast refresh; variance 10%-15%; informational PR cost estimates; budgets tied to manual approval.",
        rubric_run="Monthly rolling multi-driver forecast; variance <5%; automated CI/CD PR cost gating (Infracost); preventative/automated cloud budget controls.",
        rubric_action="Adopt monthly driver-based rolling forecasts, shift-left IaC PR cost estimation, and automated cloud budget controls.",
    ),
    ScorecardAreaSpec(
        id="CAP-004",
        label="Quantify Business Value: Unit Economics & KPIs",
        short_domain="Unit Economics & KPIs",
        phase="Inform / Run",
        default_weight=10.0,
        capability_names=("KPIs & Benchmarking", "Unit Economics"),
        rubric_crawl="Cloud & AI spend not correlated with business volume; unit metrics not tracked; lumped in general IT overhead OpEx.",
        rubric_walk="Primary unit metric calculated manually in monthly spreadsheet; tracked internally with limited decision impact.",
        rubric_run="Automated daily unit cost telemetry (including GenAI cost per 1k tokens); KPIs actively drive product/engineering decisions and executive reporting.",
        rubric_action="Define canonical business & AI unit metrics and automate daily telemetry joining FOCUS cost with business volume.",
    ),
    ScorecardAreaSpec(
        id="CAP-005",
        label="Optimize Usage & Cost: Rate Optimization & Licensing",
        short_domain="Rate Optimization & Licensing",
        phase="Optimize",
        default_weight=12.0,
        capability_names=("Rate Optimization", "Licensing & SaaS"),
        rubric_crawl="<50% commitment coverage; steady-state compute on on-demand; no BYOL/AHB or SaaS tracking; single cliff expirations; ad-hoc marketplace/enterprise commit oversight.",
        rubric_walk="50%-75% commitment coverage; 1-year plans only; partial BYOL/AHB & quarterly SaaS/commit reviews; documented purchasing policy.",
        rubric_run=">75% compute commitment coverage; >=95% utilization; layered 3-Yr/1-Yr mix with centralized shared scope; active EDP/MACC & Marketplace retirement; >=75% BYOL/AHB; automated SaaS seat reclamation; Spot pools.",
        rubric_action="Execute baseline commitments with centralized shared scope & staggered renewals, govern EDP/MACC & Marketplace retirement, activate BYOL/AHB, and automate SaaS seat reclamation.",
    ),
    ScorecardAreaSpec(
        id="CAP-006",
        label="Optimize Usage & Cost: Usage Optimization, Waste & Sustainability",
        short_domain="Usage Optimization, Waste & Sustainability",
        phase="Optimize",
        default_weight=11.0,
        capability_names=("Usage Optimization", "Sustainability"),
        rubric_crawl="Average CPU <15%; dozens of unattached disks; non-prod running 24/7; unconstrained lakehouse scaling; carbon emissions unmeasured.",
        rubric_walk="Average CPU 15%-35%; monthly rightsizing sweeps; manual non-prod shutdowns; basic warehouse auto-suspend; annual cloud vendor carbon export.",
        rubric_run="Dynamic SLO-calibrated autoscaling (>=35% general-purpose CPU); bi-weekly/automated rightsizing; automated GPU scale-to-zero/MIG; 0 unattached disks; >80% non-prod off; Intelligent-Tiering; automated ESG carbon telemetry.",
        rubric_action="Implement automated non-prod scheduling, orphaned volume cleanup, lakehouse auto-suspend, and monthly carbon telemetry reviews.",
    ),
    ScorecardAreaSpec(
        id="CAP-007",
        label="Optimize Usage & Cost: Architecting & Workload Placement",
        short_domain="Architecting & Workload Placement",
        phase="Optimize",
        default_weight=7.0,
        capability_names=("Architecting & Workload Placement",),
        rubric_crawl="Egress >15% of spend; all traffic via NAT gateways; ad-hoc self-hosted vs. managed data service choices without TCO review.",
        rubric_walk="Partial private endpoints on high-traffic VPCs; balanced managed/self-hosted data services with pre-deployment cost comparison.",
        rubric_run="<5% network egress; enforced private endpoints across all VPCs; continuous TCO evaluation guiding managed vs. self-hosted placement; automated LLM model routing, prompt caching & token quotas.",
        rubric_action="Deploy VPC private endpoints for storage/PaaS traffic and embed continuous TCO architecture reviews for workload placement.",
    ),
    ScorecardAreaSpec(
        id="CAP-008",
        label="Manage the FinOps Practice: Governance, Operations & Chargeback",
        short_domain="Governance, Operations & Chargeback",
        phase="Operate",
        default_weight=20.0,
        capability_names=(
            "Executive Strategy Alignment",
            "FinOps Practice Operations",
            "FinOps Education & Enablement",
            "Governance, Policy & Risk",
            "Invoicing & Chargeback",
            "FinOps Assessment",
            "Automation, Tools & Services",
            "Intersecting Disciplines",
        ),
        rubric_crawl="Finance-only silo; no dedicated FinOps function; no service guardrails; manual invoice reconciliation; no showback/chargeback.",
        rubric_walk="Part-time FinOps function; quarterly executive reviews; partial IAM/policy guardrails; 1-3 trained/certified staff; semi-automated invoice scripts.",
        rubric_run="Chartered FinOps CoE; monthly C-suite KPI steering; preventative allowlist/denylist guardrails; >=4 trained/certified practitioners; automated invoice reconciliation & chargeback.",
        rubric_action="Charter a FinOps CoE with preventative control-plane guardrails, security-vetted tooling, and automated invoice reconciliation/chargeback.",
    ),
)

SCORECARD_AREA_BY_ID: Dict[str, ScorecardAreaSpec] = {a.id: a for a in FINOPS_SCORECARD_AREAS}
DEFAULT_SCORECARD_AREA_WEIGHTS: Dict[str, float] = {a.id: a.default_weight for a in FINOPS_SCORECARD_AREAS}
SCORECARD_AREA_LABELS: Dict[str, str] = {a.id: a.label for a in FINOPS_SCORECARD_AREAS}


# ==============================================================================
# 4. LEGACY 9-DOMAIN JSON WEIGHT ROUTING (SHARED SCORECARD BUCKET SPLITS)
# ==============================================================================
# CAP-001 (allocation/AI: 88%/12%) and CAP-006 (workload/sustainability: 90%/10%)
# are shared scorecard buckets under the 2026 reclassification; CAP-007 and CAP-008
# are single-domain buckets. Every composite-score calculator that evaluates the
# legacy `domains.*` JSON structure (`update.py`, `spreadsheet.py`'s Excel import,
# `presentation.py`'s PPTX deck) calls `legacy_domain_effective_weight()` so split
# ratios can never drift across files. `weights.py` resolves weights at the
# capability/scorecard-area level directly and has no legacy-domain lookup of
# its own to route through this function.

LEGACY_DOMAIN_ROUTING: Tuple[LegacyDomainRoutingSpec, ...] = (
    LegacyDomainRoutingSpec("cost_allocation_and_metadata", "CAP-001", 0.88),
    LegacyDomainRoutingSpec("ai_and_data_platforms", "CAP-001", 0.12),
    LegacyDomainRoutingSpec("budgeting_and_forecasting", "CAP-003", 1.00),
    LegacyDomainRoutingSpec("unit_economics_and_kpis", "CAP-004", 1.00),
    LegacyDomainRoutingSpec("rate_optimization", "CAP-005", 1.00),
    LegacyDomainRoutingSpec("workload_optimization", "CAP-006", 0.90),
    LegacyDomainRoutingSpec("sustainability", "CAP-006", 0.10),
    LegacyDomainRoutingSpec("network_and_data_transfer", "CAP-007", 1.00),
    LegacyDomainRoutingSpec("organizational_governance_and_culture", "CAP-008", 1.00),
)

LEGACY_DOMAIN_ROUTING_BY_KEY: Dict[str, LegacyDomainRoutingSpec] = {
    r.domain_key: r for r in LEGACY_DOMAIN_ROUTING
}

LEGACY_DOMAIN_WEIGHT_KEYS: Dict[str, Tuple[str, float]] = {
    r.domain_key: (
        r.scorecard_area_id,
        round(SCORECARD_AREA_BY_ID[r.scorecard_area_id].default_weight * r.share_of_area, 2),
    )
    for r in LEGACY_DOMAIN_ROUTING
}


def legacy_domain_effective_weight(
    domain_key: str,
    scorecard_area_weights: Optional[Dict[str, float]] = None,
) -> float:
    """Returns the effective percentage weight for one of the 9 legacy `domains.*`
    keys given active `scorecard_area_weights` (or defaults if omitted).

    Applies shared-bucket splits (CAP-001: allocation 88% / AI 12%; CAP-006:
    workload 90% / sustainability 10%) from LEGACY_DOMAIN_ROUTING in one place.
    """
    spec = LEGACY_DOMAIN_ROUTING_BY_KEY.get(domain_key)
    if spec is None:
        return 10.0
    area_default = SCORECARD_AREA_BY_ID[spec.scorecard_area_id].default_weight
    area_weight = float((scorecard_area_weights or {}).get(spec.scorecard_area_id, area_default))
    return area_weight * spec.share_of_area
