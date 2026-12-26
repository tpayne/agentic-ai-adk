"""Framework specification dataclasses and shared cybersecurity assessment primitives."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple


# ==============================================================================
# SHARED 5-DIMENSION DIAGNOSTIC MODEL (0-4 EACH, 0-20 TOTAL)
# ==============================================================================

CYBER_DIMENSIONS: Tuple[Tuple[str, str], ...] = (
    ("governance", "Policy & Governance"),
    ("process", "Documented Process"),
    ("people", "Workforce & Ownership"),
    ("automation", "Technical Controls & Automation"),
    ("metrics", "Verification & Assurance"),
)

CYBER_DIMENSION_KEYS: Tuple[str, ...] = tuple(k for k, _ in CYBER_DIMENSIONS)

CYBER_DIMENSION_DEFINITIONS: Dict[str, str] = {
    "governance": "Formal cybersecurity policies, risk appetite, executive sponsorship, regulatory alignment, and clear authority.",
    "process": "Repeatable, documented procedures, playbooks, standards, baselines, and exception workflows.",
    "people": "Named control owners, role competence, security awareness, and cross-functional IT/OT/engineering engagement.",
    "automation": "Automated technical enforcement (IAM/MFA/PAM, EDR/SIEM/SOAR, automated patching, IaC policy-as-code).",
    "metrics": "Continuous telemetry, tabletop/red-team/recovery testing, KPIs/KRIs, audit evidence, and continual improvement.",
}

# What a score of 0, 1, 2, 3 and 4 means on each dimension.
CYBER_DIMENSION_ANCHORS: Dict[str, Tuple[str, str, str, str, str]] = {
    "governance": (
        "No security policy or named owner.", "Informal expectations in some teams, without enforcement.",
        "Approved policies with named owners for the main areas.", "Policies enforced across the organization and reviewed on a schedule.",
        "Policy requirements built into platforms and tracked against risk appetite.",
    ),
    "process": (
        "Work depends on whoever is available.", "Some steps written down but followed unevenly.",
        "Documented procedures and playbooks used by the main teams.", "Procedures followed across teams, with exceptions recorded and approved.",
        "Procedures improved routinely from incidents, tests and metrics.",
    ),
    "people": (
        "No assigned security responsibilities.", "Responsibilities fall to a few individuals.",
        "Roles defined, with basic training for the people in them.", "Skilled, covered roles working across IT, OT and engineering.",
        "Skills planned ahead of need, with succession and regular exercises.",
    ),
    "automation": (
        "No technical enforcement.", "Isolated tools, configured by hand.",
        "Standard controls deployed to the most important systems.", "Controls integrated and enforced across most systems.",
        "Controls enforced as code, with automated response where it is safe.",
    ),
    "metrics": (
        "Nothing measured or tested.", "Occasional checks, mostly after incidents.",
        "Key metrics reported and controls tested on a schedule.", "Metrics drive action, and tests cover recovery and response.",
        "Continuous assurance, with results used to adjust priorities.",
    ),
}

CYBER_TARGET_GROUPS: Tuple[str, ...] = (
    "Enterprise-Wide",
    "Security Operations (SOC / IR)",
    "Cloud & Infrastructure Engineering",
    "Identity & Access Engineering",
    "OT / Industrial Control Systems",
    "Application Security & DevSecOps",
    "GRC, Risk & Third-Party Management",
)


# ==============================================================================
# EVIDENCE, CONFIDENCE & EFFORT MODELS (ALIGNED WITH FINOPS & ITSM MATURITY)
# ==============================================================================

CONFIDENCE_LEVELS: Tuple[str, ...] = ("High", "Medium", "Low", "Assumed")

CONFIDENCE_WEIGHTS: Dict[str, float] = {
    "High": 1.00,
    "Medium": 0.70,
    "Low": 0.40,
    "Assumed": 0.20,
}

CONFIDENCE_UNCERTAINTY_BANDS: Dict[str, float] = {
    "High": 0.1,
    "Medium": 0.2,
    "Low": 0.35,
    "Assumed": 0.5,
}

CONFIDENCE_SCORE_FACTORS: Dict[str, float] = {
    "High": 1.00,
    "Medium": 0.90,
    "Low": 0.75,
    "Assumed": 0.50,
}

EVIDENCE_QUALITY_LEVELS: Tuple[str, ...] = (
    "System Telemetry / Audit Verified",
    "Documented & Sampled",
    "Stakeholder Interview / Workshop",
    "Self-Declared",
    "Assumed / Unverified",
)

EVIDENCE_QUALITY_DEFAULT_CONFIDENCE: Dict[str, str] = {
    "System Telemetry / Audit Verified": "High",
    "Documented & Sampled": "High",
    "Stakeholder Interview / Workshop": "Medium",
    "Self-Declared": "Low",
    "Assumed / Unverified": "Assumed",
}

ASSESSMENT_EFFORT_TIERS: Tuple[Dict[str, str], ...] = (
    {
        "tier": "Quick Diagnostic",
        "duration": "2-Hour Executive Workshop",
        "scope_and_confidence": "Rapid domain/function calibration + headline security KPIs; directional maturity & risk view (typically Medium/Low confidence).",
    },
    {
        "tier": "Standard Assessment",
        "duration": "1-2 Weeks",
        "scope_and_confidence": "Multi-question workbook + 90-day vulnerability/SOC/IAM telemetry exports + stakeholder interviews; confidence-weighted report, heatmap & 12-month roadmap.",
    },
    {
        "tier": "Comprehensive Assessment",
        "duration": "4-6 Weeks",
        "scope_and_confidence": "Multi-cohort 5-Dimension scoring (SOC, Cloud, IAM, OT/IT, GRC) + control-artifact sampling + tabletop validation + executive remediation business case.",
    },
)

DEFAULT_SCORING_METHODOLOGY: Dict[str, Any] = {
    "score_sources": (
        {"source": "Empirical Telemetry & Technical Control Evidence", "weight_pct": 40, "description": "Vulnerability scans, SIEM/EDR coverage reports, IAM/MFA/PAM logs, backup recovery test records, and audit findings."},
        {"source": "Stakeholder & Practitioner Interviews", "weight_pct": 30, "description": "Structured workshops across CISO/GRC, SOC/IR, Cloud/Platform Engineering, IAM, IT/OT Operations, and Procurement."},
        {"source": "Policy, Architecture & Playbook Review", "weight_pct": 20, "description": "Inspection of security policies, network segmentation designs, IR playbooks, DR runbooks, and third-party risk questionnaires."},
        {"source": "Structured Assessor Judgment", "weight_pct": 10, "description": "Calibration against observable maturity criteria across the 5 orthogonal diagnostic dimensions."},
    ),
    "minimum_question_depth": 2,
    "single_question_policy": (
        "No practice or category may be credibly graded from a single isolated dropdown; every assessed item requires "
        "5-Dimension scoring (Policy/Process/Workforce/Automation/Verification) or at least 2 distinct evidence points."
    ),
}


# ==============================================================================
# SEPARATED CYBERSECURITY OPERATIONAL KPI BENCHMARKS (ILLUSTRATIVE REFERENCE)
# ==============================================================================

CYBER_OPERATIONAL_KPI_BENCHMARKS: Dict[str, Dict[str, Any]] = {
    "critical_vuln_patch_sla_percentage": {
        "kpi_id": "KPI-VULN",
        "label": "Critical Vulnerability Remediation Within SLA (%)",
        "unit": "%",
        "higher_is_better": True,
        "leading_threshold": 98.0,
        "target_threshold": 90.0,
        "warning_threshold": 75.0,
        "benchmark_value": "90%",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Vulnerability Management Programs",
    },
    "mttd_hours": {
        "kpi_id": "KPI-MTTD",
        "label": "Mean Time to Detect Security Incidents (MTTD, hours)",
        "unit": "hrs",
        "higher_is_better": False,
        "leading_threshold": 4.0,
        "target_threshold": 12.0,
        "warning_threshold": 48.0,
        "benchmark_value": "12 hrs",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "24x7 Enterprise SOC Operations",
    },
    "mttr_containment_hours": {
        "kpi_id": "KPI-MTTR",
        "label": "Mean Time to Contain / Respond (MTTR, hours)",
        "unit": "hrs",
        "higher_is_better": False,
        "leading_threshold": 2.0,
        "target_threshold": 8.0,
        "warning_threshold": 24.0,
        "benchmark_value": "8 hrs",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Incident Response Teams",
    },
    "mfa_coverage_percentage": {
        "kpi_id": "KPI-MFA",
        "label": "MFA / Phishing-Resistant Auth Coverage (%)",
        "unit": "%",
        "higher_is_better": True,
        "leading_threshold": 99.0,
        "target_threshold": 95.0,
        "warning_threshold": 80.0,
        "benchmark_value": "95%",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Identity & Access Programs",
    },
    "edr_siem_asset_coverage_percentage": {
        "kpi_id": "KPI-EDR",
        "label": "EDR & SIEM Telemetry Asset Coverage (%)",
        "unit": "%",
        "higher_is_better": True,
        "leading_threshold": 98.0,
        "target_threshold": 92.0,
        "warning_threshold": 75.0,
        "benchmark_value": "92%",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Security Monitoring Programs",
    },
    "privileged_access_pam_percentage": {
        "kpi_id": "KPI-PAM",
        "label": "Privileged Accounts Vaulted / JIT in PAM (%)",
        "unit": "%",
        "higher_is_better": True,
        "leading_threshold": 98.0,
        "target_threshold": 90.0,
        "warning_threshold": 70.0,
        "benchmark_value": "90%",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Privileged Access Programs",
    },
    "phishing_simulation_click_rate_percentage": {
        "kpi_id": "KPI-PHISH",
        "label": "Phishing Simulation Click Rate (%)",
        "unit": "%",
        "higher_is_better": False,
        "leading_threshold": 3.0,
        "target_threshold": 6.0,
        "warning_threshold": 12.0,
        "benchmark_value": "6%",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Security Awareness Programs",
    },
    "backup_recovery_test_success_percentage": {
        "kpi_id": "KPI-BKP",
        "label": "Immutable Backup & Cyber Recovery Test Pass Rate (%)",
        "unit": "%",
        "higher_is_better": True,
        "leading_threshold": 99.0,
        "target_threshold": 95.0,
        "warning_threshold": 80.0,
        "benchmark_value": "95%",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Cyber Resilience Programs",
    },
    "third_party_tier1_assessed_percentage": {
        "kpi_id": "KPI-TPRM",
        "label": "Tier-1 Third-Party Vendors Security-Assessed Annually (%)",
        "unit": "%",
        "higher_is_better": True,
        "leading_threshold": 98.0,
        "target_threshold": 90.0,
        "warning_threshold": 70.0,
        "benchmark_value": "90%",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Third-Party Risk Programs",
    },
    "asset_inventory_completeness_percentage": {
        "kpi_id": "KPI-ASSET",
        "label": "Authoritative IT/OT Asset Inventory Coverage (%)",
        "unit": "%",
        "higher_is_better": True,
        "leading_threshold": 96.0,
        "target_threshold": 88.0,
        "warning_threshold": 70.0,
        "benchmark_value": "88%",
        "benchmark_source": "Framework reference benchmark",
        "benchmark_date": "2026-Q4",
        "benchmark_population": "Enterprise Cyber Asset Programs",
    },
}


def derive_score_from_5_dimensions(
    dims: Mapping[str, Any],
    score_min: float,
    score_max: float,
) -> Optional[float]:
    """Derives a framework maturity score (`score_min`..`score_max`) from the 5 orthogonal
    diagnostic dimensions (each scored 0-4, total 0-20)."""
    vals: List[float] = []
    for k in CYBER_DIMENSION_KEYS:
        v = dims.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            vals.append(min(4.0, max(0.0, float(v))))
    if not vals:
        return None
    max_possible = 4.0 * len(vals)
    ratio = sum(vals) / max_possible
    return round(score_min + ratio * (score_max - score_min), 2)


# ==============================================================================
# DATACLASS SPECIFICATIONS
# ==============================================================================


@dataclass(frozen=True)
class DomainSpec:
    key: str
    number: int
    code: str
    display_name: str
    short_name: str
    color_hex: str


@dataclass(frozen=True)
class PracticeSpec:
    id: str
    name: str
    domain_key: str
    default_weight: float
    industry_benchmark: float
    description: str
    weighting_guidance: str
    short_name: str
    domain_data_key: str
    aliases: Tuple[str, ...] = ()
    benchmark_source: str = "Framework reference benchmark"
    lifecycle_stage: str = "Protect"


@dataclass(frozen=True)
class SubPracticeSpec:
    """One practice inside an item: C2M2's ASSET-1a inside ASSET-1, or NIST's GV.OC-01 inside GV.OC."""

    id: str
    item_id: str
    level: int  # 0 where the framework gives its practices no level
    summary: str


@dataclass(frozen=True)
class ScorecardAreaSpec:
    id: str
    label: str
    short_domain: str
    phase: str
    default_weight: float
    practice_names: Tuple[str, ...]
    rubric_low: str
    rubric_mid: str
    rubric_high: str
    rubric_action: str


@dataclass(frozen=True)
class DomainRoutingSpec:
    domain_data_key: str
    scorecard_id: str
    share: float = 1.0


@dataclass(frozen=True)
class CyberFrameworkSpec:
    """Complete immutable specification for a cybersecurity maturity framework (C2M2 or NIST CSF 2.0)."""

    schema_type: str
    display_name: str
    short_name: str
    report_subtitle: str
    framework_version: str
    standard_reference: str
    json_filename: str
    schema_filename: str
    template_filename: str
    xlsx_filename: str
    domains_key: str  # e.g. "c2m2_domains" or "csf_functions"
    items_key: str  # e.g. "practice_assessments" or "category_assessments"
    item_name_field: str  # e.g. "practice" or "category"
    weights_key: str  # e.g. "practice_weights" or "category_weights"
    group_label_singular: str  # "Domain" or "Function"
    group_label_plural: str  # "Domains" or "Functions"
    item_label_singular: str  # "Practice Objective" or "CSF Category"
    item_label_plural: str  # "Practice Objectives" or "CSF Categories"
    maturity_levels: Tuple[str, ...]
    maturity_score_map: Dict[str, float]
    score_min: float
    score_max: float
    scale_label: str  # e.g. "0-3 MIL" or "1-4 Tier"
    scale_range_hint: str  # e.g. "0 to 3" or "1 to 4"
    fragile_heroics_low_cap: float  # capability score below which high KPI = Fragile Heroics
    execution_lag_high_cap: float  # capability score at/above which low KPI = Paper Compliance / Execution Lag
    heatmap_red_max: float
    heatmap_amber_max: float
    trademark_notice_full: str
    trademark_notice_footer: str
    trademark_notice_short: str
    forbidden_endorsement_phrases: Tuple[str, ...]
    benchmark_metadata: Dict[str, Any]
    assumptions_and_limitations: Dict[str, Tuple[str, ...]]
    observable_evidence: Dict[str, Dict[str, Any]]
    domains: Tuple[DomainSpec, ...]
    practices: Tuple[PracticeSpec, ...]
    scorecard_areas: Tuple[ScorecardAreaSpec, ...]
    domain_routing: Tuple[DomainRoutingSpec, ...]
    weighting_presets: Dict[str, Dict[str, Any]]
    preset_aliases: Dict[str, str]
    kpi_domain_map: Dict[str, Tuple[str, str]]  # kpi_key -> (domain_data_key, practice_id)
    questionnaire_tabs: Tuple[Dict[str, Any], ...]
    interview_steps: Tuple[Dict[str, Any], ...]
    diagnostic_checks: Tuple[Tuple[str, str, Tuple[str, ...]], ...]  # (area_name, question, target_fields)
    score_to_level_fn: Callable[[Optional[float]], str]
    label_to_score_fn: Callable[[Optional[str], float], float]
    primary_color_hex: str = "#1E3A8A"
    accent_color_hex: str = "#0284C7"
    secondary_color_hex: str = "#0D9488"
    template_builder: Optional[Callable[[], Dict[str, Any]]] = None
    extra_metadata: Dict[str, Any] = field(default_factory=dict)
    sub_practices: Tuple[SubPracticeSpec, ...] = ()  # rated one by one when their responses are captured
    sub_practice_label: str = "Practice"  # or "Subcategory"
    sub_practice_label_plural: str = "Practices"
    responses_key: str = "practice_responses"
    cumulative_levels: bool = True  # a level needs every practice up to it; otherwise the responses are averaged
    former_items: Dict[str, Tuple[str, str]] = field(default_factory=dict)  # former name -> (former ID, current ID)

    def domain_rating_score(self, domain: Dict[str, Any]) -> Optional[float]:
        """The score behind a domain's stated level: the suggested one while it still belongs to that level, else the level's own."""
        level = str(domain.get("maturity") or "")
        suggested = domain.get("suggested_score")
        if isinstance(suggested, (int, float)) and not isinstance(suggested, bool) and self.score_to_level_fn(float(suggested)) == level:
            return float(suggested)
        return self.maturity_score_map.get(level)

    @property
    def domain_by_key(self) -> Dict[str, DomainSpec]:
        return {d.key: d for d in self.domains}

    @property
    def domain_display_names(self) -> Dict[str, str]:
        return {d.key: d.display_name for d in self.domains}

    @property
    def domain_to_practices(self) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {d.key: [] for d in self.domains}
        for p in self.practices:
            out.setdefault(p.domain_key, []).append(p.name)
        return out

    @property
    def default_practice_weights(self) -> Dict[str, float]:
        return {p.name: p.default_weight for p in self.practices}

    @property
    def default_scorecard_area_weights(self) -> Dict[str, float]:
        return {a.id: a.default_weight for a in self.scorecard_areas}

    def level_title(self, level: str) -> str:
        """The level with its name, e.g. "Tier 4 (Adaptive)"."""
        name = str((self.observable_evidence.get(level) or {}).get("summary") or "").partition(" — ")
        return f"{level} ({name[0]})" if name[1] else level

    @property
    def self_evaluation_title(self) -> str:
        return f"{self.sub_practice_label} Self-Evaluation"

    @property
    def item_text(self) -> str:
        """The item label inside a sentence: "practice objective", "CSF category"."""
        return " ".join(w if w.isupper() else w.lower() for w in self.item_label_singular.split())

    @property
    def items_text(self) -> str:
        return " ".join(w if w.isupper() else w.lower() for w in self.item_label_plural.split())

    @property
    def practice_by_id(self) -> Dict[str, PracticeSpec]:
        return {p.id: p for p in self.practices}

    @property
    def practice_by_name_lower(self) -> Dict[str, PracticeSpec]:
        out: Dict[str, PracticeSpec] = {}
        for p in self.practices:
            out[p.name.lower()] = p
            out[p.short_name.lower()] = p
            out[p.id.lower()] = p
            for al in p.aliases:
                out[al.lower()] = p
        return out

    @property
    def scorecard_area_by_id(self) -> Dict[str, ScorecardAreaSpec]:
        return {a.id: a for a in self.scorecard_areas}

    def derive_score_from_dimensions(self, dims: Mapping[str, Any]) -> Optional[float]:
        return derive_score_from_5_dimensions(dims, self.score_min, self.score_max)

    def domain_effective_weight(self, domain_data_key: str, scorecard_weights: Mapping[str, float]) -> float:
        total = 0.0
        for r in self.domain_routing:
            if r.domain_data_key == domain_data_key:
                total += float(scorecard_weights.get(r.scorecard_id, 0.0)) * r.share
        if total > 0.0:
            return round(total, 4)
        # Fallback: direct match on domain_key in practices
        p_sum = sum(p.default_weight for p in self.practices if p.domain_data_key == domain_data_key)
        return round(p_sum, 4) if p_sum > 0 else round(100.0 / max(1, len(self.domains)), 4)

    def operational_kpis(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for k, meta in CYBER_OPERATIONAL_KPI_BENCHMARKS.items():
            d_key, p_id = self.kpi_domain_map.get(k, ("", ""))
            entry = dict(meta)
            entry["domain_data_key"] = d_key
            entry["practice_id"] = p_id
            out[k] = entry
        return out
