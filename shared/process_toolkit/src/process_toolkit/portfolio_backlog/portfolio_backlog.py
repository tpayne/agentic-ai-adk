"""Persist an Enterprise Agile Portfolio Backlog and render its workbook."""

import copy
from fractions import Fraction
import json
import logging
import os
import re
import tempfile
from typing import Any, Dict, List, MutableMapping, Optional, Set, Tuple

from openpyxl import load_workbook
from openpyxl.chart.data_source import StrRef
from openpyxl.styles import Alignment, Font, PatternFill

from process_toolkit import paths

logger = logging.getLogger("ProcessArchitect.PortfolioBacklog")

PORTFOLIO_BACKLOG_FILENAME = "portfolio_backlog.json"
PORTFOLIO_BACKLOG_WORKBOOK_FILENAME = "portfolio_backlog.xlsx"
STATE_KEY = "portfolio_backlog"
TEMPLATE_FILENAME = "Enterprise_Agile_Portfolio_Backlog.xlsx"
TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "templates", TEMPLATE_FILENAME)
FIBONACCI_SIZES = {1, 2, 3, 5, 8, 13, 20, 40, 100}
StateLike = MutableMapping[str, Any]

_DATA_START_ROW = 6
_CHART_DATA_START_ROW = 2
_CHART_CATEGORY_COLUMN = 20
_CHART_VALUE_COLUMN = 21
_DATA_ROW_FILL = PatternFill("solid", fgColor="FFFFFF")
ROLE_PRODUCT_OWNER = "Product Owner"
ROLE_BUSINESS_ANALYST = "Business Analyst"
ROLE_SOLUTION_ARCHITECT = "Solution Architect"
ROLE_SOFTWARE_ENGINEER = "Software Engineer"
ROLE_QA_ENGINEER = "QA Engineer"
ROLE_DEVOPS_ENGINEER = "DevOps / Platform Engineer"

_ROLE_ROW_INDEX = {
    ROLE_PRODUCT_OWNER: 5,
    ROLE_BUSINESS_ANALYST: 6,
    ROLE_SOLUTION_ARCHITECT: 7,
    ROLE_SOFTWARE_ENGINEER: 8,
    ROLE_QA_ENGINEER: 9,
    ROLE_DEVOPS_ENGINEER: 10,
}

ROLE_BENCHMARK_RATES: dict[str, tuple[float, str]] = {
    ROLE_PRODUCT_OWNER: (1200.0, "Product ownership benchmark; backlog prioritization, stakeholder alignment, and acceptance."),
    ROLE_BUSINESS_ANALYST: (1000.0, "Business analysis & requirements engineering benchmark; user stories and workflow specs."),
    ROLE_SOLUTION_ARCHITECT: (1500.0, "Senior Solution Architecture benchmark; system context, governance, and technical design."),
    ROLE_SOFTWARE_ENGINEER: (1275.0, "Full-stack software engineering benchmark; feature delivery and implementation."),
    ROLE_QA_ENGINEER: (1000.0, "Quality assurance & test automation benchmark; verification, regression, and E2E."),
    ROLE_DEVOPS_ENGINEER: (1200.0, "Cloud platform & DevOps engineering benchmark; CI/CD, IaC, and observability."),
    "Programme Delivery Manager": (1300.0, "Programme delivery management and governance benchmark; delivery oversight, cadence, and reporting."),
    "Project Manager": (1200.0, "Project management and delivery coordination benchmark; tracking, risks, and issue mitigation."),
    "Lead Business Analyst": (1100.0, "Lead business analysis and requirements engineering benchmark; discovery facilitation, catalogue ownership."),
    "Enterprise Architect": (1600.0, "Enterprise architecture and strategy benchmark; target operating models and strategic alignment."),
    "Data Engineer": (1350.0, "Data engineering benchmark; ETL pipelines, data warehousing, and analytics infrastructure."),
    "Technical Architect": (1500.0, "Technical architecture and systems engineering benchmark."),
    "Data Architect": (1550.0, "Data architecture benchmark; data modeling, governance, and storage topology."),
    "Security Engineer": (1400.0, "Security & compliance engineering benchmark; threat modeling, IAM, and hardening."),
    "Scrum Master / Agile Coach": (1150.0, "Agile delivery coaching and facilitation benchmark."),
    "UI/UX Designer": (1100.0, "UI/UX design benchmark; wireframes, user journeys, and design systems."),
    "Engagement Lead": (1400.0, "Consulting engagement leadership benchmark; client management and executive steering."),
    "Senior Consultant": (1200.0, "Management consulting benchmark; discovery, options appraisal, and business case support."),
    "Consultant": (1000.0, "Consulting analysis benchmark; stakeholder workshops, data gathering, and deliverables."),
    "Financial Analyst": (1100.0, "Financial & commercial modeling benchmark; business case, ROI, and cost-benefit analysis."),
    "Change Management Lead": (1150.0, "Change management & organizational readiness benchmark; training and adoption."),
    "FinOps Lead": (1300.0, "Cloud FinOps practice leadership benchmark; governance, commitment strategy, and executive showback/chargeback."),
    "FinOps Practitioner": (1150.0, "Cloud FinOps practitioner benchmark; tagging, cost allocation, anomaly triage, and optimization tracking."),
    "Cloud FinOps Architect": (1500.0, "Cloud FinOps architecture benchmark; multi-cloud billing pipelines (FOCUS), workload rightsizing, and commitment modeling."),
    "ITSM Process Architect": (1400.0, "ITSM process architecture benchmark; service design, ORR, change enablement, and practice governance."),
    "ITSM Lead": (1300.0, "ITSM transformation leadership benchmark; service ownership, governance cadence, and continual improvement."),
    "ITSM Platform Engineer": (1250.0, "ITSM platform engineering benchmark; workflow automation, portal catalog, integrations, and API orchestration."),
    "CMDB / Configuration Manager": (1200.0, "Configuration management benchmark; CMDB/service mapping, discovery reconciliation, and CI governance."),
    "Service Desk / KCS Lead": (1150.0, "Service desk & KCS knowledge management benchmark; shift-left deflection, FCR, and self-service adoption."),
    "SRE / Reliability Engineer": (1350.0, "Site Reliability Engineering benchmark; SLOs, error budgets, observability, and operational readiness."),
}


def get_role_benchmark(role_name: str) -> tuple[float, str]:
    """Resolves sensible market benchmark daily rates and rationale across any project domain."""
    if not isinstance(role_name, str):
        role_name = str(role_name or "").strip()
    clean = role_name.strip()
    if not clean:
        return (1200.0, "Standard professional market benchmark rate; standard 8hr daily basis.")

    # 1. Exact match (case-sensitive and case-insensitive)
    if clean in ROLE_BENCHMARK_RATES:
        return ROLE_BENCHMARK_RATES[clean]

    lower = clean.lower()
    for k, v in ROLE_BENCHMARK_RATES.items():
        if k.lower() == lower:
            return v

    # 2. Domain keyword heuristics (check seniority & specialization before broad substring)
    if any(w in lower for w in ("partner", "director", "programme director", "executive")):
        return (1600.0, f"Executive leadership benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("principal", "enterprise architect", "chief")):
        return (1550.0, f"Principal advisory benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("solution architect", "data architect", "cloud architect", "technical architect", "lead architect")):
        return (1500.0, f"Architecture benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("engagement lead", "programme manager", "delivery director", "pdm", "programme delivery")):
        return (1350.0, f"Programme delivery benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("lead", "senior")) and any(w in lower for w in ("consultant", "analyst")):
        return (1150.0, f"Senior consulting & analysis benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("finops", "cloud cost", "cloud financial")):
        return (1300.0, f"Cloud FinOps benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("itsm", "service management", "cmdb", "kcs", "service desk", "change enablement")):
        return (1250.0, f"ITSM delivery benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("data engineer", "platform engineer", "sre", "devops", "cloud engineer")):
        return (1250.0, f"Cloud & platform engineering benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("developer", "software engineer", "full stack", "backend", "frontend")):
        return (1275.0, f"Software engineering benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("security", "infosec", "cyber", "compliance", "ciso", "soc ", "iam ", "vulnerability", "grc ")):
        return (1400.0, f"Security & compliance benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("project manager", "scrum master", "agile coach", "delivery lead", "pm")):
        return (1200.0, f"Delivery management benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("designer", "ux", "ui", "product design")):
        return (1100.0, f"Experience design benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("analyst", "consultant", "ba", "researcher")):
        return (1000.0, f"Analysis & consulting benchmark for {clean}; standard 8hr daily basis.")
    if any(w in lower for w in ("qa", "test", "verification", "quality", "sdet")):
        return (1000.0, f"Quality assurance benchmark for {clean}; standard 8hr daily basis.")

    # 3. Substring matching against dictionary keys (sorted by length descending so longer/more specific match first)
    for k in sorted(ROLE_BENCHMARK_RATES.keys(), key=len, reverse=True):
        if k.lower() in lower or lower in k.lower():
            return ROLE_BENCHMARK_RATES[k]

    return (1200.0, f"Sensible market benchmark rate for {clean}; standard 8hr daily basis.")

_ROLE_COSTING_DEFAULTS = [
    ("TBD", ROLE_PRODUCT_OWNER, 0.10, 1200, "Illustrative default; replace with the approved rate card."),
    ("TBD", ROLE_BUSINESS_ANALYST, 0.15, 1000, "Illustrative default; replace with the approved rate card."),
    ("TBD", ROLE_SOLUTION_ARCHITECT, 0.10, 1500, "Illustrative default; replace with the approved rate card."),
    ("TBD", ROLE_SOFTWARE_ENGINEER, 0.40, 1275, "Illustrative default; replace with the approved rate card."),
    ("TBD", ROLE_QA_ENGINEER, 0.15, 1000, "Illustrative default; replace with the approved rate card."),
    (
        "TBD",
        ROLE_DEVOPS_ENGINEER,
        0.10,
        1200,
        "Illustrative default; replace with the approved rate card.",
    ),
]


def _parse_role_string(s: str) -> tuple[str, float]:
    """Parses role strings like 'Programme Delivery Manager (50%)' or 'Solution Architect 50%'
    into (canonical_name, allocation_percent). Defaults to 100% allocation when percentage is omitted."""
    match = re.search(r"^(.*?)\s*\(?\s*(\d+(?:\.\d+)?)\s*%\s*\)?$", s)
    if match:
        name = match.group(1).strip()
        pct = float(match.group(2))
        return name, pct
    return s.strip(), 100.0


def _normalize_id_format(identifier: str) -> str:
    """Normalizes requirement/traceability IDs to a consistent hyphenated format (e.g. FR_001A -> FR-001A)."""
    if not isinstance(identifier, str):
        return str(identifier)
    s = identifier.strip()
    return re.sub(r"^([A-Za-z]+)_(\d+.*)$", r"\1-\2", s)


def _clean_effort_mix(entries: list[dict[str, Any]]) -> None:
    """Cleans effort_mix rounding across rate card entries so symmetric roles have
    exact identical values, matching standard fractional ratios and summing strictly to 1.0."""
    if not entries:
        return
    tot = sum(e["effort_mix"] for e in entries)
    if tot <= 0:
        return
    cleaned = []
    for e in entries:
        prop = e["effort_mix"] / tot
        f = Fraction(prop).limit_denominator(24)
        if abs(float(f) - prop) < 0.005:
            cleaned.append(float(f))
        else:
            cleaned.append(prop)
    clean_tot = sum(cleaned)
    rounded = [round(c / clean_tot, 4) for c in cleaned]
    diff = round(1.0 - sum(rounded), 4)
    if diff != 0:
        max_idx = rounded.index(max(rounded))
        rounded[max_idx] = round(rounded[max_idx] + diff, 4)
    for i, e in enumerate(entries):
        e["effort_mix"] = rounded[i]


def resolve_backlog_currency(backlog: Dict[str, Any]) -> tuple[str, str]:
    """Resolves canonical currency code and symbol: ('GBP', '£'), ('USD', '$'), or ('EUR', '€').
    Prioritizes explicit backlog currency, rate card currency/symbols, UK calendar/terms, then corpus.
    """
    explicit = backlog.get("currency") or backlog.get("currency_code")
    if explicit:
        clean = str(explicit).strip().upper()
        if clean in ("GBP", "£"):
            return ("GBP", "£")
        if clean in ("EUR", "€"):
            return ("EUR", "€")
        if clean in ("USD", "$"):
            return ("USD", "$")

    # Check rate card entries
    for entry in backlog.get("rate_card") or []:
        if isinstance(entry, dict):
            basis = str(entry.get("basis") or "")
            daily = str(entry.get("daily_rate") or entry.get("rate") or "")
            cur = str(entry.get("currency") or "")
            combined = f"{basis} {daily} {cur}".lower()
            if "£" in combined or "gbp" in combined:
                return ("GBP", "£")
            if "€" in combined or "eur" in combined:
                return ("EUR", "€")
            if "$" in combined or "usd" in combined:
                return ("USD", "$")

    # Check holiday calendar or UK terms
    if str(backlog.get("holiday_calendar") or "").lower() == "uk":
        return ("GBP", "£")

    corpus = " ".join([
        str(backlog.get("name") or ""),
        str(backlog.get("summary") or ""),
        str(backlog.get("source_name") or ""),
        str(backlog.get("description") or ""),
    ]).lower()

    if "£" in corpus or "gbp" in corpus or "bank holiday" in corpus or "uk " in corpus or "united kingdom" in corpus:
        return ("GBP", "£")
    if "€" in corpus or "eur" in corpus:
        return ("EUR", "€")
    if "$" in corpus or "usd" in corpus:
        return ("USD", "$")

    # Default to GBP if holiday calendar is UK else USD
    return ("USD", "$")


def _raise_availability(backlog: Dict[str, Any]) -> None:
    """Makes each role at least as available as its busiest story needs.

    Models have filled the team list with each role's share of the total work (15% each), which then
    reads as a one-person team that is overbooked by the very stories it is assigned to."""
    needed: Dict[str, float] = {}
    for epic in backlog.get("epics") or []:
        for feature in (epic.get("features") if isinstance(epic, dict) else None) or []:
            for story in (feature.get("stories") if isinstance(feature, dict) else None) or []:
                if not isinstance(story, dict) or story.get("is_milestone") or story.get("job_size") == 0:
                    continue
                for res in story.get("resources") or []:
                    if isinstance(res, dict) and isinstance(res.get("allocation_percent"), (int, float)):
                        name = str(res.get("name") or res.get("role") or "").strip()
                        needed[name] = max(needed.get(name, 0.0), float(res["allocation_percent"]))
    for field in ("roles", "resources"):
        for entry in backlog.get(field) if isinstance(backlog.get(field), list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("allocation_percent"), (int, float)):
                name = str(entry.get("name") or entry.get("role") or "").strip()
                entry["allocation_percent"] = min(100.0, max(float(entry["allocation_percent"]), needed.get(name, 0.0)))


def _mentions_uk(backlog: Dict[str, Any]) -> bool:
    text = json.dumps({k: v for k, v in backlog.items() if k != "holiday_calendar"}, ensure_ascii=False)
    return bool(re.search(r"£|\bGBP\b|\bUK\b|\bbank holiday|united kingdom|\bbritish\b|\bengland\b|\bscotland\b|\bwales\b", text, re.IGNORECASE))


def _assessment_currency(assessment: Dict[str, Any]) -> str:
    """The one currency an assessment states its money in, or "" when it states none or several."""
    named = str((assessment.get("executive_summary") or {}).get("currency") or "").strip().upper()
    if named in ("GBP", "USD", "EUR"):
        return named
    text = json.dumps(assessment, ensure_ascii=False)
    found = [code for code, pattern in (("USD", r"\$\s?\d"), ("GBP", r"£\s?\d"), ("EUR", r"€\s?\d")) if re.search(pattern, text)]
    return found[0] if len(found) == 1 else ""


def _framework_items(assessment: Dict[str, Any]) -> Dict[str, str]:
    """ID and name of every official C2M2 objective or NIST CSF category of the framework this assessment uses."""
    from process_toolkit.c2m2.taxonomy import C2M2_SPEC
    from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

    return {p.id: p.name for spec in (C2M2_SPEC, NIST_CSF_SPEC) if spec.items_key in assessment and spec.domains_key in assessment for p in spec.practices}


def _practice_summary(practice_id: str) -> str:
    from process_toolkit.c2m2.taxonomy import C2M2_SPEC
    from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

    return next((p.summary for spec in (C2M2_SPEC, NIST_CSF_SPEC) for p in spec.sub_practices if p.id.lower() == practice_id.lower()), "")


def build_rate_card(
    backlog: Dict[str, Any],
    work_items: Optional[list[tuple[dict[str, Any], str, str]]] = None,
) -> list[dict[str, Any]]:
    """Builds, projects, or normalizes an illustrative rate card with sensible market-grounded
    estimations for resource daily rates and bases.
    If backlog contains an explicit `rate_card` or `roles`, its rates, roles, and bases are respected
    and normalized. Missing roles used in stories are appended with sensible estimations.
    If no rate card is provided, a sensible rate card is projected based on default benchmarks
    and any specialized roles present in the backlog stories.
    """
    explicit = backlog.get("rate_card") or backlog.get("roles")
    if isinstance(explicit, list) and explicit:
        normalized = []
        seen_roles = set()
        for entry in explicit:
            if not isinstance(entry, dict):
                if isinstance(entry, str) and entry.strip():
                    role, pct = _parse_role_string(entry.strip())
                    if role in seen_roles:
                        continue
                    seen_roles.add(role)
                    bench = get_role_benchmark(role)
                    normalized.append({
                        "person": "TBD",
                        "role": role,
                        "effort_mix": pct / 100.0 if pct > 0 else 0.10,
                        "daily_rate": bench[0],
                        "basis": bench[1],
                    })
                continue
            role = str(entry.get("role") or entry.get("name") or "").strip()
            if not role or role in seen_roles:
                continue
            seen_roles.add(role)
            person = str(entry.get("person") or "TBD").strip()
            daily_rate = entry.get("daily_rate") or entry.get("rate")
            try:
                daily_rate = float(daily_rate)
            except (TypeError, ValueError):
                daily_rate = None
            if daily_rate is None or daily_rate <= 0:
                daily_rate = get_role_benchmark(role)[0]

            basis = str(entry.get("basis") or "").strip()
            if not basis:
                basis = get_role_benchmark(role)[1]

            mix = entry.get("effort_mix") or entry.get("mix") or entry.get("allocation_percent")
            try:
                mix = float(mix)
                if mix > 1.0:
                    mix = mix / 100.0
            except (TypeError, ValueError):
                mix = None
            if mix is None or mix < 0:
                mix = 0.10

            normalized.append({
                "person": person,
                "role": role,
                "effort_mix": mix,
                "daily_rate": daily_rate,
                "basis": basis,
            })

        # Check for roles in work_items/stories not covered in rate_card
        story_roles = set()
        if work_items:
            for item, item_type, _ in work_items:
                if item_type == "Story":
                    for res in item.get("resources") or []:
                        if isinstance(res, dict):
                            r_name = str(res.get("name") or res.get("role") or "").strip()
                        elif isinstance(res, str) and res.strip():
                            r_name = res.strip()
                        else:
                            continue
                        if r_name:
                            story_roles.add(r_name)
        for r_name in sorted(story_roles):
            if r_name not in seen_roles:
                seen_roles.add(r_name)
                bench = get_role_benchmark(r_name)
                normalized.append({
                    "person": "TBD",
                    "role": r_name,
                    "effort_mix": 0.05,
                    "daily_rate": bench[0],
                    "basis": bench[1],
                })

        # Clean and normalize effort_mix so total is 1.0 without precision skew
        _clean_effort_mix(normalized)
        return normalized

    # Default market benchmark rate card
    card = [
        {
            "person": person,
            "role": role,
            "effort_mix": mix,
            "daily_rate": rate,
            "basis": basis,
        }
        for person, role, mix, rate, basis in _ROLE_COSTING_DEFAULTS
    ]
    seen_roles = {c["role"] for c in card}
    if work_items:
        for item, item_type, _ in work_items:
            if item_type == "Story":
                for res in item.get("resources") or []:
                    if isinstance(res, dict):
                        r_name = str(res.get("name") or res.get("role") or "").strip()
                    elif isinstance(res, str) and res.strip():
                        r_name = res.strip()
                    else:
                        continue
                    if r_name and r_name not in seen_roles:
                        seen_roles.add(r_name)
                        bench = get_role_benchmark(r_name)
                        card.append({
                            "person": "TBD",
                            "role": r_name,
                            "effort_mix": 0.05,
                            "daily_rate": bench[0],
                            "basis": bench[1],
                        })
        _clean_effort_mix(card)
    return card


def calculate_story_resources(
    story: Dict[str, Any],
    available_roles: Optional[List[Any]] = None,
) -> list[dict[str, Any]]:
    """Calculates realistic role and resource allocations (percentages summing to 100%)
    based on the activity being performed in the story (analyzing title, description,
    acceptance criteria, and strategic theme), dynamically selecting from available_roles
    when provided, or drawing from domain benchmark roles.
    """
    existing = story.get("resources") or story.get("roles")
    if isinstance(existing, list) and existing:
        normalized = []
        for r in existing:
            if isinstance(r, str) and r.strip():
                normalized.append({"name": r.strip(), "allocation_percent": 100.0})
                continue
            if not isinstance(r, dict):
                continue
            name = str(r.get("name") or r.get("role") or "").strip()
            if not name:
                continue
            try:
                pct = float(r.get("allocation_percent", 100))
            except (TypeError, ValueError):
                pct = 100.0
            if pct > 0:
                normalized.append({"name": name, "allocation_percent": pct})
        if normalized:
            return normalized

    text_parts = [
        story.get("title", ""),
        story.get("description", ""),
        " ".join(story.get("acceptance_criteria", []) if isinstance(story.get("acceptance_criteria"), list) else []),
        story.get("strategic_theme", ""),
    ]
    text = " ".join(part for part in text_parts if isinstance(part, str)).lower()

    devops_keywords = [
        "devops", "platform", "infrastructure", "iac", "terraform", "cloudformation",
        "bicep", "ansible", "kubernetes", "k8s", "docker", "container", "helm",
        "cluster", "backup", "backups", "lockdown", "vpc", "subnet", "iam", "kms",
        "secrets", "provision", "deploy", "deployment", "pipeline", "ci/cd",
        "telemetry", "cloudwatch", "datadog", "prometheus", "grafana", "alerting",
        "sre", "firewall", "network", "ingress", "egress", "route53", "dns", "gateway",
    ]
    qa_keywords = [
        "test", "tests", "testing", "qa", "verify", "verification", "validate",
        "validation", "validator", "e2e", "cypress", "selenium", "playwright",
        "smoke", "regression", "penetration", "pentest", "performance test",
        "load test", "stress test", "audit", "compliance verification", "benchmark",
    ]
    arch_keywords = [
        "architect", "architecture", "solution design", "high-level design", "hld",
        "low-level design", "lld", "framework", "governance", "topology",
        "system context", "tradeoff", "trade-off", "standards", "evaluation",
        "evaluate", "feasibility", "conceptual", "reference architecture",
    ]
    ba_keywords = [
        "requirement", "requirements", "business analyst", "analyst", "user research",
        "interview", "stakeholder", "business process", "workflow", "gap analysis",
        "specification", "business rule", "onboarding flow", "user journey",
    ]
    po_keywords = [
        "product owner", "roadmap", "backlog refinement", "prioritization",
        "user persona", "market analysis", "vision document", "scope definition",
        "release planning", "feature prioritization",
    ]
    consulting_keywords = [
        "consulting", "engagement", "discovery", "current state", "future state",
        "options appraisal", "business case", "commercial", "operating model", "tom",
        "readiness assessment", "recommendation", "handover", "steering", "executive",
        "governance", "mobilisation", "kickoff", "vendor scorecard",
    ]

    # Clean and extract available_roles if provided
    candidate_roles: list[str] = []
    if available_roles:
        for item in available_roles:
            if isinstance(item, dict):
                r_name = str(item.get("role") or item.get("name") or "").strip()
            else:
                r_name = str(item or "").strip()
            if r_name and r_name not in candidate_roles:
                candidate_roles.append(r_name)

    if candidate_roles:
        role_categories: dict[str, list[str]] = {
            "management": [],
            "analysis": [],
            "architecture": [],
            "engineering": [],
            "qa": [],
            "devops": [],
        }
        for r in candidate_roles:
            rl = r.lower()
            if any(k in rl for k in ("architect", "design", "principal", "ux", "ui")):
                role_categories["architecture"].append(r)
            elif any(k in rl for k in ("qa", "test", "verification", "audit")):
                role_categories["qa"].append(r)
            elif any(k in rl for k in ("devops", "platform", "cloud", "infra", "sre", "security")):
                role_categories["devops"].append(r)
            elif any(k in rl for k in ("analyst", "consultant", "business", "commercial", "financial", "change")):
                role_categories["analysis"].append(r)
            elif any(k in rl for k in ("manager", "delivery", "director", "pdm", "pm", "scrum", "agile coach", "product owner", "engagement lead")) or (
                "lead" in rl and not any(spec in rl for spec in ("developer", "engineer", "analyst", "architect"))
            ):
                role_categories["management"].append(r)
            else:
                role_categories["engineering"].append(r)

        for c, rlist in role_categories.items():
            rlist.sort(key=lambda x: 0 if any(s in x.lower() for s in ("lead", "senior", "principal", "head")) else 1)

        cat_scores = {
            "management": sum(text.count(kw) for kw in po_keywords + ["governance", "reporting", "steering", "pdm", "cadence"]),
            "analysis": sum(text.count(kw) for kw in ba_keywords + consulting_keywords),
            "architecture": sum(text.count(kw) for kw in arch_keywords),
            "devops": sum(text.count(kw) for kw in devops_keywords),
            "qa": sum(text.count(kw) for kw in qa_keywords),
            "engineering": sum(text.count(kw) for kw in ["develop", "implement", "build", "code", "construct", "endpoint", "api"]),
        }
        available_cats = [c for c, roles in role_categories.items() if roles]
        if available_cats:
            available_cats.sort(key=lambda c: cat_scores[c], reverse=True)
            top_cat = available_cats[0]
            lead_role = role_categories[top_cat][0]

            other_roles = [r for r in candidate_roles if r != lead_role]
            if not other_roles:
                return [{"name": lead_role, "allocation_percent": 100.0}]
            elif len(other_roles) == 1:
                return [
                    {"name": lead_role, "allocation_percent": 60.0},
                    {"name": other_roles[0], "allocation_percent": 40.0},
                ]
            else:
                return [
                    {"name": lead_role, "allocation_percent": 60.0},
                    {"name": other_roles[0], "allocation_percent": 25.0},
                    {"name": other_roles[1], "allocation_percent": 15.0},
                ]

    # No candidate_roles provided: use built-in domain logic
    devops_score = sum(text.count(kw) for kw in devops_keywords)
    qa_score = sum(text.count(kw) for kw in qa_keywords)
    arch_score = sum(text.count(kw) for kw in arch_keywords)
    ba_score = sum(text.count(kw) for kw in ba_keywords)
    po_score = sum(text.count(kw) for kw in po_keywords)
    consulting_score = sum(text.count(kw) for kw in consulting_keywords)

    scores = [
        ("devops", devops_score),
        ("qa", qa_score),
        ("arch", arch_score),
        ("ba", ba_score),
        ("po", po_score),
    ]
    scores.sort(key=lambda s: s[1], reverse=True)
    top_cat, top_score = scores[0]

    if top_score > 0:
        if top_cat == "devops":
            return [
                {"name": ROLE_DEVOPS_ENGINEER, "allocation_percent": 60.0},
                {"name": ROLE_SOFTWARE_ENGINEER, "allocation_percent": 25.0},
                {"name": ROLE_QA_ENGINEER, "allocation_percent": 15.0},
            ]
        elif top_cat == "qa":
            return [
                {"name": ROLE_QA_ENGINEER, "allocation_percent": 60.0},
                {"name": ROLE_SOFTWARE_ENGINEER, "allocation_percent": 25.0},
                {"name": ROLE_DEVOPS_ENGINEER, "allocation_percent": 15.0},
            ]
        elif top_cat == "arch":
            return [
                {"name": ROLE_SOLUTION_ARCHITECT, "allocation_percent": 60.0},
                {"name": ROLE_SOFTWARE_ENGINEER, "allocation_percent": 20.0},
                {"name": ROLE_BUSINESS_ANALYST, "allocation_percent": 20.0},
            ]
        elif top_cat == "ba":
            return [
                {"name": ROLE_BUSINESS_ANALYST, "allocation_percent": 60.0},
                {"name": ROLE_PRODUCT_OWNER, "allocation_percent": 25.0},
                {"name": ROLE_SOLUTION_ARCHITECT, "allocation_percent": 15.0},
            ]
        elif top_cat == "po":
            return [
                {"name": ROLE_PRODUCT_OWNER, "allocation_percent": 60.0},
                {"name": ROLE_BUSINESS_ANALYST, "allocation_percent": 25.0},
                {"name": ROLE_SOLUTION_ARCHITECT, "allocation_percent": 15.0},
            ]

    return [
        {"name": ROLE_SOFTWARE_ENGINEER, "allocation_percent": 60.0},
        {"name": ROLE_QA_ENGINEER, "allocation_percent": 20.0},
        {"name": ROLE_SOLUTION_ARCHITECT, "allocation_percent": 10.0},
        {"name": ROLE_DEVOPS_ENGINEER, "allocation_percent": 10.0},
    ]
_HEADERS = [
    "Work Item ID",
    "Work Item Name",
    "Strategic Theme / Portfolio",
    "State",
    "User-Business Value",
    "Time Criticality",
    "Risk Reduction / Opportunity Enablement",
    "Cost of Delay (CoD)",
    "Job Size (Duration)",
    "WSJF Score",
    "WSJF Rank",
    "Work Item Type",
    "Parent ID",
    "Source Traceability",
    "Description",
    "Acceptance Criteria",
    "Cost Estimate (USD)",
    "Cost Basis / Notes",
    "Costed Roles",
]


def _use_title_alias(item: dict) -> None:
    # The text is there under another name often enough, and a rejection costs minutes of rewriting.
    for alias in ("name", *(f"{k}_{n}" for k in ("epic", "feature", "story") for n in ("title", "name")), "summary", "epic", "feature", "story", "heading"):
        if isinstance(item.get(alias), str) and item[alias].strip():
            item["title"] = item[alias].strip()
            return


def _validate_work_item(item: Any, item_type: str, seen_ids: set[str], location: str) -> List[str]:
    """Normalizes one work item in place and returns EVERY problem found.

    Deliberately collects rather than raising on the first problem: the caller
    is normally an LLM that has to regenerate the whole backlog to retry, so
    reporting one defect per attempt costs a full regeneration per defect.
    """
    if not isinstance(item, dict):
        return [f"{location} must be a JSON object."]

    errors: List[str] = []
    if not str(item.get("title") or "").strip():
        _use_title_alias(item)
    for field in ("id", "title", "description"):
        val = item.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"{location}.{field} must be a non-empty string (fields sent: {', '.join(map(str, item)) or 'none'}).")

    item_id = item.get("id")
    if isinstance(item_id, str) and item_id.strip():
        item["id"] = item_id = _normalize_id_format(item_id)
        if item_id in seen_ids:
            errors.append(f"Duplicate work item id: {item_id} (at {location}).")
        seen_ids.add(item_id)

    deps = item.get("dependencies") or item.get("predecessors")
    if deps is not None:
        if isinstance(deps, str):
            deps = [deps]
        if isinstance(deps, list):
            item["dependencies"] = [_normalize_id_format(str(d).strip()) for d in deps if str(d).strip()]
            if item_id in item["dependencies"]:
                errors.append(f"Work item {item_id} cannot depend on itself.")
        else:
            item["dependencies"] = []

    traces_to = item.get("traces_to")
    if isinstance(traces_to, str) and traces_to.strip():
        traces_to = [traces_to.strip()]
    normalized_traces = [
        _normalize_id_format(str(trace).strip())
        for trace in (traces_to if isinstance(traces_to, list) else [])
        if str(trace).strip()
    ]
    if normalized_traces:
        item["traces_to"] = normalized_traces
    else:
        errors.append(f"{location}.traces_to must contain at least one source reference.")

    components = item.get("priority_components")
    if not isinstance(components, dict):
        errors.append(
            f"{location}.priority_components must be a JSON object with user_business_value, "
            "time_criticality, and risk_reduction."
        )
        components = None
    for field in ("user_business_value", "time_criticality", "risk_reduction") if components is not None else ():
        val = components.get(field)
        try:
            val_int = int(float(val)) if val is not None else None
        except (ValueError, TypeError):
            val_int = None
        if val_int is None:
            errors.append(f"{location}.priority_components.{field} must be a number.")
            continue
        if val_int not in FIBONACCI_SIZES:
            # A genuinely-provided but off-scale value (e.g. 4) is snapped
            # to the nearest valid size -- coercing real input onto this
            # system's discrete scale, not fabricating a value that was
            # never provided at all (that case is rejected above).
            val_int = min(FIBONACCI_SIZES, key=lambda x: abs(x - val_int))
        components[field] = val_int

    js = item.get("job_size")
    if isinstance(js, (str, float)):
        try:
            # A fraction below 1 must not truncate to 0 and pass as a milestone.
            if float(js) == 0 or abs(float(js)) >= 1:
                item["job_size"] = int(float(js))
        except (ValueError, TypeError, OverflowError):
            pass
    if item_type == "Story" and type(item.get("job_size")) is int and item["job_size"] == 0:
        # A zero-size story is a milestone: the generator is told to emit phase
        # gates this way, and project_plan_export already reads size 0 as one.
        item["is_milestone"] = True
    elif type(item.get("job_size")) is not int or item["job_size"] not in FIBONACCI_SIZES:
        hint = " (or 0 for a milestone)" if item_type == "Story" else ""
        errors.append(f"{location}.job_size must be one of {sorted(FIBONACCI_SIZES)}{hint}.")

    if item_type == "Story":
        criteria = item.get("acceptance_criteria")
        if isinstance(criteria, str) and criteria.strip():
            criteria = [criteria.strip()]
        norm_criteria = [
            str(c).strip() for c in (criteria if isinstance(criteria, list) else []) if str(c).strip()
        ]
        if norm_criteria:
            item["acceptance_criteria"] = norm_criteria
        else:
            errors.append(f"{location}.acceptance_criteria must contain at least one non-empty string.")

    return errors


def _trace_refs(item: Any) -> list[str]:
    """The non-blank source references an item already gives in traces_to."""
    if not isinstance(item, dict):
        return []
    traces = item.get("traces_to")
    if isinstance(traces, str):
        traces = [traces]
    return [str(t).strip() for t in (traces if isinstance(traces, list) else []) if str(t).strip()]


def _fill_parent_traces_from_children(epics: list[Any]) -> None:
    """Gives a feature or epic with no traces_to the references of the items
    beneath it.

    A feature delivers its stories, so it traces to whatever they trace to (and
    an epic to what its features trace to). The model often leaves a parent's
    traces_to out, and rejecting it costs a full regeneration. Only references
    already in the backlog are copied, so nothing is invented; a parent whose
    children give none is left empty and still rejected.
    """
    def fill(parent: dict, children: Any, kind: str) -> None:
        if _trace_refs(parent) or not isinstance(children, list):
            return
        refs: list[str] = []
        for child in children:
            for ref in _trace_refs(child):
                if ref not in refs:
                    refs.append(ref)
        if refs:
            parent["traces_to"] = refs
            logger.info(
                "save_portfolio_backlog: %s %s had no traces_to; used its children's %s",
                kind, parent.get("id") or "(no id)", refs,
            )

    for epic in epics:
        if not isinstance(epic, dict):
            continue
        features = epic.get("features")
        for feature in features if isinstance(features, list) else []:
            if isinstance(feature, dict):
                fill(feature, feature.get("stories"), "feature")
        fill(epic, features, "epic")


def _fill_child_traces_from_parents(epics: list[Any]) -> None:
    """Gives a feature or story that cites nothing the references of the item above it, when that cites some."""
    def fill(parent: Any, children: Any) -> None:
        refs = _trace_refs(parent)
        for child in children if isinstance(children, list) else []:
            if refs and isinstance(child, dict) and not _trace_refs(child):
                child["traces_to"] = list(refs)

    for epic in epics:
        features = epic.get("features") if isinstance(epic, dict) else None
        fill(epic, features)
        for feature in features if isinstance(features, list) else []:
            fill(feature, feature.get("stories") if isinstance(feature, dict) else None)


def _work_items(epics: Any) -> list[dict]:
    """Every epic, feature and story that is an object, parents first."""
    found: list[dict] = []
    level = epics
    for children in ("features", "stories", None):
        level = [i for i in level if isinstance(i, dict)] if isinstance(level, list) else []
        found += level
        level = [c for i in level if children and isinstance(i.get(children), list) for c in i[children]]
    return found


def _first_clause(text: Any) -> str:
    return re.split(r"[.;:\n](?:\s|$)", str(text or "").strip(), maxsplit=1)[0].strip()


def _title_from_description(text: Any) -> str:
    """The opening clause of a description, short enough for a title."""
    first = _first_clause(text)
    if len(first) > 60:
        # Leave out what the work is for: "Rollout of MFA and PAM to address the risk of ..." is about the rollout.
        cut = re.match(
            r"((?:\S+\s+){2,}?\S+?),?\s+(?:to\s+(?:address|bridge|close|cover|ensure|reduce|support|meet|improve|enable|provide|achieve|mitigate|prevent|eliminate)|"
            r"identified|that|which|in\s+order\s+to|so\s+that|by|between|using|across)\b", first, re.IGNORECASE)
        if cut and len(cut.group(1)) >= 20:
            first = cut.group(1)
    clause = first[:91].rpartition(",")[0]
    if len(first) > 90 and len(clause) >= 20:
        return clause.rstrip(" ,-")
    return first if len(first) <= 90 else first[:90].rsplit(" ", 1)[0].rstrip(" ,-") + "..."


def _restore_missing_titles(backlog: Dict[str, Any]) -> List[str]:
    """Gives items without a title the one they had in the saved version of this backlog, or else the start of their description.

    A generator that revises a saved backlog has sent every story again without its title, and rejecting
    that costs a full rewrite. Returns the IDs that were filled in."""
    items = _work_items(backlog.get("epics"))
    for item in items:
        if not str(item.get("title") or "").strip():
            _use_title_alias(item)
    missing = [i for i in items if not str(i.get("title") or "").strip()]
    if not missing:
        return []
    saved = load_portfolio_backlog()
    same = isinstance(saved, dict) and str(saved.get("name") or "").strip().lower() == str(backlog.get("name") or "").strip().lower()
    titles = {str(i.get("id")): i.get("title") for i in _work_items(saved.get("epics"))} if same else {}
    filled = []
    for item in missing:
        item_id = _normalize_id_format(str(item.get("id") or ""))
        title = titles.get(item_id) or _title_from_description(item.get("description"))
        shortened = item_id not in titles and title != _first_clause(item.get("description"))
        theme = str(item.get("strategic_theme") or "").strip()
        if shortened and theme and isinstance(item.get("features"), list):
            title = theme  # an epic's theme names it better than half a sentence
        if title:
            item["title"] = title
            filled.append(item_id or "(no id)")
    if filled:
        logger.info("save_portfolio_backlog: restored the missing titles of %s", ", ".join(filled))
    return filled


def _group_problems(errors: List[str]) -> List[str]:
    """The same problem in four or more items as one line that lists the items; the rest as they are."""
    groups: Dict[str, List[tuple]] = {}
    for error in errors:
        m = re.match(r"(epics\[\d+\](?:\.(?:features|stories)\[\d+\])*)\.(\S+ .*)$", error, re.DOTALL)
        key, where = (re.sub(r" \(fields sent: [^)]*\)", "", m.group(2)), m.group(1)) if m else (error, "")
        groups.setdefault(key, []).append((error, where))
    out = []
    for problem, found in groups.items():
        if len(found) < 4:
            out += [error for error, _ in found]
        else:
            out.append(f"{problem.rstrip('.')} in {len(found)} items: {', '.join(where for _, where in found)}.")
    return out


def _use_known_traces(work_items: list, known: Any) -> List[str]:
    """Replaces source references that are not in the assessment. An item left with none takes those of its parent.

    Returns what was changed, in words. An item is left alone when neither it nor its parents cite anything real."""
    by_id = {item["id"]: (item, parent) for item, _, parent in work_items}

    def real(item: dict) -> list[str]:
        return [t for t in (_normalize_id_format(r) for r in _trace_refs(item)) if t in known]

    changed = []
    for item, _, parent in work_items:
        refs = _trace_refs(item)
        kept = real(item)
        if len(kept) == len(refs):
            continue
        above = parent
        while not kept and above in by_id:
            kept, above = real(by_id[above][0]), by_id[above][1]
        if kept:
            unknown = [r for r in refs if _normalize_id_format(r) not in known]
            changed.append(f"{item['id']}: {', '.join(unknown)} -> {', '.join(kept)}")
            item["traces_to"] = kept
    return changed


def _decode_json_text(value: Any) -> Any:
    """An object or list that a model sent as JSON text, decoded at every level."""
    if isinstance(value, str) and value.strip()[:1] in ("{", "["):
        try:
            value = json.loads(value)
        except ValueError:
            return value
    if isinstance(value, list):
        value[:] = [_decode_json_text(v) for v in value]
    elif isinstance(value, dict):
        for key in ("features", "stories", "priority_components"):
            if key in value:
                value[key] = _decode_json_text(value[key])
    return value


def _not_objects(items: list[Any], location: str) -> Optional[str]:
    """One message for a list of the wrong kind, instead of one for each entry."""
    wrong = [i for i in items if not isinstance(i, dict)]
    if len(wrong) < 2:
        return None  # a single one is reported by its position
    return f"{location} holds {len(wrong)} entries that are not objects, such as {str(wrong[0])[:60]!r}; write each one out in full as an object."


def _fill_parent_sizes_from_children(epics: list[Any], from_assessment: bool = False) -> None:
    """Gives a feature or epic with no job_size the total of the items beneath it, on the backlog's own scale.

    In an assessment backlog, a feature sized 0 gets it too. One that holds only sign-off milestones gets the
    smallest size: their own size is 0, which a feature cannot have."""
    def fill(parent: dict, children: Any) -> None:
        zero_feature = from_assessment and parent.get("job_size") == 0 and "stories" in parent
        if (parent.get("job_size") is not None and not zero_feature) or not isinstance(children, list) or not children:
            return
        try:
            total = sum(float(c["job_size"]) for c in children)
        except (KeyError, TypeError, ValueError):
            return
        if total > 0 or (from_assessment and "stories" in parent and all(c.get("is_milestone") for c in children)):
            parent["job_size"] = min(FIBONACCI_SIZES, key=lambda x: abs(x - total))

    for epic in epics:
        if isinstance(epic, dict):
            features = epic.get("features")
            for feature in features if isinstance(features, list) else []:
                if isinstance(feature, dict):
                    fill(feature, feature.get("stories"))
            fill(epic, features)


def _flatten_backlog(backlog: Dict[str, Any]) -> list[dict[str, Any]]:
    epics = _decode_json_text(backlog.get("epics"))
    if not isinstance(epics, list) or not epics:
        raise ValueError("epics must be a non-empty list.")
    backlog["epics"] = epics

    # Normalize roles and resources up-front so FTE and capacity calculations have clean percentages
    if "roles" in backlog and isinstance(backlog["roles"], list):
        norm_roles = []
        for entry in backlog["roles"]:
            if isinstance(entry, dict):
                norm_roles.append(entry)
            elif isinstance(entry, str) and entry.strip():
                name, pct = _parse_role_string(entry)
                norm_roles.append({"name": name, "allocation_percent": pct})
        backlog["roles"] = norm_roles
        if "resources" not in backlog or any(isinstance(r, str) for r in backlog.get("resources", [])):
            backlog["resources"] = [dict(r) for r in norm_roles]

    if "resources" in backlog and isinstance(backlog["resources"], list):
        norm_resources = []
        for entry in backlog["resources"]:
            if isinstance(entry, dict):
                name = str(entry.get("name") or entry.get("role") or "").strip()
                try:
                    pct = float(entry.get("allocation_percent", 100))
                except (ValueError, TypeError):
                    pct = 100.0
                norm_resources.append({"name": name, "allocation_percent": pct})
            elif isinstance(entry, str) and entry.strip():
                name, pct = _parse_role_string(entry)
                norm_resources.append({"name": name, "allocation_percent": pct})
        backlog["resources"] = norm_resources

    available_roles: list[str] = []
    for src in (backlog.get("rate_card"), backlog.get("roles"), backlog.get("resources")):
        if isinstance(src, list):
            for r in src:
                if isinstance(r, dict):
                    name = str(r.get("role") or r.get("name") or "").strip()
                    if name and name not in available_roles:
                        available_roles.append(name)
                elif isinstance(r, str) and r.strip() and r.strip() not in available_roles:
                    available_roles.append(r.strip())

    _restore_missing_titles(backlog)
    _fill_parent_traces_from_children(epics)
    from_assessment = backlog.get("source_artifact") in ("c2m2_assessment", "nist_csf_assessment", "finops_assessment", "itsm_maturity_assessment")
    if from_assessment:
        _fill_child_traces_from_parents(epics)
    _fill_parent_sizes_from_children(epics, from_assessment)

    seen_ids: set[str] = set()
    errors: List[str] = []
    rows = []
    # Nothing below makes up a work item, reference, score or size: a missing or
    # malformed one is reported with the rest, so the backlog holds only what the
    # generator actually wrote.
    for epic_index, epic in enumerate(epics, start=1):
        epic_location = f"epics[{epic_index - 1}]"
        errors.extend(_validate_work_item(epic, "Epic", seen_ids, epic_location))
        if not isinstance(epic, dict):
            continue
        # An invalid id is already in `errors`; the fallback only lets the rest
        # of the tree be checked in the same pass.
        epic_id = str(epic.get("id") or f"EPIC-{epic_index:03d}")
        epic.setdefault("state", "In Analysis")
        rows.append((epic, "Epic", ""))

        features = epic.get("features")
        if not isinstance(features, list) or not features:
            errors.append(f"{epic_location}.features must be a non-empty list of feature objects.")
            continue
        if wrong := _not_objects(features, f"{epic_location}.features"):
            errors.append(wrong)
        for feature_index, feature in enumerate(features, start=1):
            if wrong and not isinstance(feature, dict):
                continue
            feature_location = f"{epic_location}.features[{feature_index - 1}]"
            errors.extend(_validate_work_item(feature, "Feature", seen_ids, feature_location))
            if not isinstance(feature, dict):
                continue
            feature.setdefault("state", "In Analysis")
            rows.append((feature, "Feature", epic_id))

            stories = feature.get("stories")
            if not isinstance(stories, list) or not stories:
                errors.append(f"{feature_location}.stories must be a non-empty list of story objects.")
                continue
            if wrong := _not_objects(stories, f"{feature_location}.stories"):
                errors.append(wrong)
            for story_index, story in enumerate(stories, start=1):
                if wrong and not isinstance(story, dict):
                    continue
                story_location = f"{feature_location}.stories[{story_index - 1}]"
                errors.extend(_validate_work_item(story, "Story", seen_ids, story_location))
                if not isinstance(story, dict):
                    continue
                story.setdefault("state", "In Analysis")
                story["resources"] = calculate_story_resources(story, available_roles=available_roles or None)
                rows.append((story, "Story", str(feature.get("id") or "")))

    if errors:
        raise ValueError(
            f"{len(errors)} problem(s) found; fix ALL of them before saving again: " + " | ".join(_group_problems(errors))
        )

    # Same formula as the workbook's WSJF column at its default weights of 1, so
    # anything quoting a score has a real one to quote.
    for item, _, _ in rows:
        cost_of_delay = sum(
            item["priority_components"][field]
            for field in ("user_business_value", "time_criticality", "risk_reduction")
        )
        item["wsjf_score"] = round(cost_of_delay / item["job_size"], 2) if item["job_size"] else 0.0

    # Reconcile job_size, duration_days, and effort_person_days rollups
    for epic in epics:
        if not isinstance(epic, dict):
            continue
        for feature in epic.get("features") or []:
            if not isinstance(feature, dict):
                continue
            for story in feature.get("stories") or []:
                if not isinstance(story, dict):
                    continue
                try:
                    story_points = int(story.get("job_size", 3))
                except (ValueError, TypeError):
                    story_points = 3
                explicit_days = story.get("duration_days") or story.get("duration_working_days")
                if story_points == 0:
                    story["duration_days"] = 0  # milestone: a date, not work
                elif explicit_days:
                    try:
                        story["duration_days"] = max(1, int(explicit_days))
                    except (ValueError, TypeError):
                        story["duration_days"] = max(1, story_points)
                else:
                    story["duration_days"] = max(1, story_points)

                # Compute story person-day labor effort: duration_days * sum(allocation FTE)
                story_resources = story.get("resources") or []
                story_fte = 0.0
                for r in story_resources:
                    if isinstance(r, dict):
                        try:
                            story_fte += float(r.get("allocation_percent", 100)) / 100.0
                        except (ValueError, TypeError):
                            story_fte += 1.0
                    elif isinstance(r, str) and r.strip():
                        story_fte += 1.0
                if story_fte <= 0:
                    story_fte = 1.0
                story["effort_person_days"] = round(story["duration_days"] * story_fte, 2)
                story["effort_hours"] = round(story["effort_person_days"] * 8, 1)

            feature["child_job_size_sum"] = sum(
                int(s.get("job_size", 0)) for s in (feature.get("stories") or []) if isinstance(s, dict)
            )
            feature["child_duration_days_sum"] = sum(
                int(s.get("duration_days", 0)) for s in (feature.get("stories") or []) if isinstance(s, dict)
            )
            feature["child_effort_person_days_sum"] = round(
                sum(
                    float(s.get("effort_person_days", s.get("duration_days", 0)))
                    for s in (feature.get("stories") or [])
                    if isinstance(s, dict)
                ),
                2,
            )
        epic["child_job_size_sum"] = sum(
            f.get("child_job_size_sum", 0) for f in (epic.get("features") or []) if isinstance(f, dict)
        )
        epic["child_duration_days_sum"] = sum(
            f.get("child_duration_days_sum", 0) for f in (epic.get("features") or []) if isinstance(f, dict)
        )
        epic["child_effort_person_days_sum"] = round(
            sum(
                f.get("child_effort_person_days_sum", 0.0) for f in (epic.get("features") or []) if isinstance(f, dict)
            ),
            2,
        )
    backlog["total_job_size"] = sum(e.get("child_job_size_sum", 0) for e in epics if isinstance(e, dict))
    total_duration_days = sum(e.get("child_duration_days_sum", 0) for e in epics if isinstance(e, dict))
    total_effort_days = round(sum(e.get("child_effort_person_days_sum", 0.0) for e in epics if isinstance(e, dict)), 2)
    backlog["total_duration_days"] = total_duration_days
    backlog["total_effort_person_days"] = total_effort_days
    backlog["total_effort_hours"] = round(total_effort_days * 8, 1)
    if backlog.get("timescale_weeks"):
        try:
            working_days = round(float(backlog["timescale_weeks"]) * 5)
            backlog["schedule_duration_working_days"] = working_days
            # Here, because roles sent as "IAM Engineer (20%)" and stories sent as text have been read by now.
            if backlog.get("source_artifact") in ("c2m2_assessment", "nist_csf_assessment", "finops_assessment", "itsm_maturity_assessment"):
                _raise_availability(backlog)
            team_res = backlog.get("resources") or backlog.get("roles") or []
            team_fte = 0.0
            for r in team_res:
                if isinstance(r, dict):
                    try:
                        team_fte += float(r.get("allocation_percent", 100)) / 100.0
                    except (ValueError, TypeError):
                        team_fte += 1.0
                elif isinstance(r, str) and r.strip():
                    _, pct = _parse_role_string(r)
                    team_fte += pct / 100.0
            if team_fte <= 0 and backlog.get("rate_card"):
                team_fte = float(len(backlog["rate_card"]))
            if team_fte > 0:
                total_capacity = round(working_days * team_fte, 1)
                backlog["team_fte"] = round(team_fte, 2)
                backlog["total_capacity_person_days"] = total_capacity
                backlog["total_capacity_hours"] = round(total_capacity * 8, 1)
                utilization = round((total_effort_days / total_capacity) * 100.0, 1)
                backlog["capacity_utilization_percent"] = utilization
                backlog["capacity_notes"] = (
                    f"Direct delivery tasks account for {total_effort_days} person-days ({utilization}% utilization "
                    f"of {total_capacity} person-day team capacity across {backlog['timescale_weeks']} weeks at {round(team_fte, 2)} FTE); "
                    "remaining capacity covers governance, cadence meetings, review cycles, and risk buffer."
                )
        except (ValueError, TypeError):
            pass

    # Validate dependencies, strip unresolvable IDs, and reject cycles
    dep_graph: Dict[str, List[str]] = {}
    for item, item_type, _ in rows:
        item_id = item["id"]
        deps = item.get("dependencies") or item.get("predecessors") or []
        valid_deps = []
        for d in deps:
            norm_d = _normalize_id_format(str(d).strip())
            if norm_d == item_id:
                raise ValueError(f"Work item {item_id} cannot depend on itself.")
            if norm_d in seen_ids:
                valid_deps.append(norm_d)
        item["dependencies"] = valid_deps
        if valid_deps:
            dep_graph[item_id] = valid_deps

    visited: Dict[str, int] = {}
    cycle_path: List[str] = []

    def dfs(node: str) -> Optional[List[str]]:
        visited[node] = 1
        cycle_path.append(node)
        for neighbor in dep_graph.get(node, []):
            if visited.get(neighbor) == 1:
                start_idx = cycle_path.index(neighbor)
                return cycle_path[start_idx:] + [neighbor]
            if visited.get(neighbor) != 2:
                cyc = dfs(neighbor)
                if cyc:
                    return cyc
        cycle_path.pop()
        visited[node] = 2
        return None

    for node in dep_graph:
        if visited.get(node) != 2:
            cycle = dfs(node)
            if cycle:
                raise ValueError(f"Circular dependency detected in backlog: {' -> '.join(cycle)}")

    return rows


def _copy_row_style(sheet, source_row: int, target_row: int, max_column: int) -> None:
    for column in range(1, max_column + 1):
        source = sheet.cell(source_row, column)
        target = sheet.cell(target_row, column)
        if source.has_style:
            target._style = copy.copy(source._style)
        if source.number_format:
            target.number_format = source.number_format
    if source_row in sheet.row_dimensions:
        sheet.row_dimensions[target_row].height = sheet.row_dimensions[source_row].height


def _write_epic_chart_data(sheet, rows: list[tuple[dict[str, Any], str, str]]) -> tuple[str, str]:
    chart_row = _CHART_DATA_START_ROW
    for data_offset, (item, item_type, _) in enumerate(rows):
        if item_type != "Epic":
            continue
        data_row = _DATA_START_ROW + data_offset
        sheet.cell(chart_row, _CHART_CATEGORY_COLUMN, f"=A{data_row}")
        sheet.cell(chart_row, _CHART_VALUE_COLUMN, f"=J{data_row}")
        chart_row += 1

    sheet.column_dimensions[sheet.cell(1, _CHART_CATEGORY_COLUMN).column_letter].hidden = True
    sheet.column_dimensions[sheet.cell(1, _CHART_VALUE_COLUMN).column_letter].hidden = True
    last_chart_row = chart_row - 1
    category_range = (
        f"'{sheet.title}'!${sheet.cell(1, _CHART_CATEGORY_COLUMN).column_letter}"
        f"${_CHART_DATA_START_ROW}:${sheet.cell(1, _CHART_CATEGORY_COLUMN).column_letter}${last_chart_row}"
    )
    value_range = (
        f"'{sheet.title}'!${sheet.cell(1, _CHART_VALUE_COLUMN).column_letter}"
        f"${_CHART_DATA_START_ROW}:${sheet.cell(1, _CHART_VALUE_COLUMN).column_letter}${last_chart_row}"
    )
    return category_range, value_range


def _write_assumptions_sheet(workbook, backlog: Dict[str, Any], end_role_row: int = 10) -> None:
    if "Assumptions" in workbook.sheetnames:
        del workbook["Assumptions"]
    sheet = workbook.create_sheet("Assumptions")
    sheet.merge_cells("A1:C1")
    sheet["A1"] = "Costing Assumptions & Estimate Method"
    sheet["A1"].font = Font(bold=True, size=16, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor="17365D")
    sheet["A1"].alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 30

    currency_code = backlog.get("currency") or "USD"
    currency_symbol = backlog.get("currency_symbol") or ("£" if currency_code == "GBP" else ("€" if currency_code == "EUR" else "$"))

    sheet.append([])
    sheet.append(["Assumption", "Editable Value", "Explanation"])
    assumptions = [
        ("Currency", currency_code, f"All cost estimates are illustrative planning estimates in {currency_code} ({currency_symbol})."),
        (
            "Blended fully-loaded delivery cost per person-day",
            f"=SUM('Role Rates'!E5:E{end_role_row})",
            "Weighted rate calculated from the editable people/role mix on the Role Rates tab.",
        ),
        (
            "Effort per story point (person-days)",
            1.5,
            "Editable conversion used only for indicative cost sizing; story points remain relative.",
        ),
        (
            "Contingency uplift",
            0.20,
            "Editable allowance applied to story-level labor estimates.",
        ),
        (
            "Story-level cost formula",
            "Job Size x effort per point x role-mix weighted daily rate x (1 + contingency)",
            "Features and epics roll up child costs; their costs are not estimated a second time.",
        ),
        (
            "Estimate scope",
            "Delivery labor only",
            "Licenses, cloud consumption, taxes, travel, and other non-labor costs are excluded unless explicitly priced in the source.",
        ),
        (
            "Estimate status",
            "Illustrative, not a quote or approved budget",
            "Confirm rates, velocity, scope, and delivery constraints before using for funding decisions.",
        ),
        ("Source artifact", backlog.get("source_artifact", ""), "Exactly one saved source artifact (design, requirements summary, or a FinOps, ITSM maturity, C2M2, or NIST CSF 2.0 assessment)."),
        ("Source name", backlog.get("source_name", ""), "Artifact used to ground the generated backlog."),
        (
            "User-business value weight",
            1.0,
            "Editable WSJF Cost of Delay multiplier for the score in the matching backlog column.",
        ),
        (
            "Time criticality weight",
            1.0,
            "Editable WSJF Cost of Delay multiplier for the score in the matching backlog column.",
        ),
        (
            "Risk reduction / opportunity enablement weight",
            1.0,
            "Editable WSJF Cost of Delay multiplier for the score in the matching backlog column.",
        ),
        (
            "Priority score scale",
            "Modified Fibonacci: 1, 2, 3, 5, 8, 13, 20",
            "The generator validates each component and job size against this scale.",
        ),
        (
            "Priority score basis",
            "Relative analyst judgment",
            "Scores are inputs from the generated backlog, not calculated facts or currency; reviewers should validate them.",
        ),
        (
            "Job size basis",
            "Relative size points",
            "Story points are not a direct duration measure. Cost conversion uses the editable effort-per-point assumption above.",
        ),
        (
            "Cost of Delay formula",
            "User-business value x weight + time criticality x weight + risk reduction x weight",
            "Calculated in the backlog from the three component scores and their editable weights.",
        ),
        (
            "WSJF formula",
            "Cost of Delay / job size",
            "Calculated for each work item; component scores and job size are source/agent inputs.",
        ),
        (
            "WSJF rank scope and ties",
            "Rank within work item type; ties share rank",
            "Excel competition ranking: a tie at rank 1 is followed by rank 3.",
        ),
        (
            "Default work item state",
            "In Analysis",
            "Used only when the source backlog item does not specify a state.",
        ),
        (
            "Default strategic theme",
            "Unspecified",
            "Used only when the backlog item has no strategic_theme.",
        ),
        (
            "Role mix and daily rates",
            "See Role Rates worksheet",
            f"Editable role names, effort mix, and illustrative {currency_code} daily rates are maintained only on the separate Role Rates worksheet.",
        ),
    ]
    if backlog.get("timescale_weeks") or backlog.get("total_capacity_person_days"):
        assumptions.extend([
            (
                "Schedule timescale & team capacity",
                f"{backlog.get('timescale_weeks', 12)} weeks ({backlog.get('schedule_duration_working_days', 60)} working days)",
                f"Total theoretical capacity of {backlog.get('total_capacity_person_days', '')} person-days ({backlog.get('team_fte', '')} FTE).",
            ),
            (
                "Direct task effort vs team capacity",
                f"{backlog.get('total_effort_person_days', '')} person-days ({backlog.get('capacity_utilization_percent', '')}% utilization)",
                "Direct delivery stories account for this scheduled duration_days effort (also used as the unbuffered base labor in MS Project XML); Excel cost totals price story job_size x 1.5 person-days/pt plus contingency uplift.",
            ),
        ])
    src_artifact_norm = str(backlog.get("source_artifact") or "").lower()
    if src_artifact_norm == "finops_assessment":
        assumptions.append((
            "Framework & Attribution Notice",
            "FinOps Foundation Framework & FOCUS 1.1 (CC BY 4.0) — Independent Utility",
            "Adapted from the FinOps Foundation Framework and FOCUS 1.1 under CC BY 4.0. Independent open-source utility — not affiliated with, endorsed by, or certified by the FinOps Foundation.",
        ))
    elif src_artifact_norm == "itsm_maturity_assessment":
        assumptions.append((
            "Framework & Trademark Notice",
            "Vendor-Neutral ITSM Utility — Non-Endorsement & Non-Certification",
            "Independent vendor-neutral utility informed by general service-management principles and ISO/IEC 20000-1 concepts (not a certification audit). ITIL(R) is a registered trademark of PeopleCert / AXELOS Limited; ISO(R) is a registered trademark of ISO; KCS(R) is a registered service mark of the Consortium for Service Innovation. Not affiliated with, endorsed by, or certified by PeopleCert, AXELOS Limited, ISO, or CSI.",
        ))
    elif src_artifact_norm == "c2m2_assessment":
        assumptions.append((
            "Framework & Attribution Notice",
            "C2M2 v2.1 Aligned Cybersecurity Utility — Non-Endorsement & Non-Certification",
            "Independent MIT-licensed utility aligned with U.S. DOE C2M2 v2.1 public-domain concepts (10 Domains, MIL0-MIL3). Not affiliated with, endorsed by, or certified by the U.S. Department of Energy (DOE), CESER, or Carnegie Mellon University / SEI.",
        ))
    elif src_artifact_norm == "nist_csf_assessment":
        assumptions.append((
            "Framework & Attribution Notice",
            "NIST CSF 2.0 Aligned Cybersecurity Utility — Non-Endorsement & Non-Certification",
            "Independent MIT-licensed utility aligned with NIST CSF 2.0 (NIST CSWP 29, 6 Functions, 22 Categories, Tiers 1-4). Not affiliated with, endorsed by, or certified by NIST or the U.S. Department of Commerce.",
        ))
    for assumption in assumptions:
        sheet.append(list(assumption))

    sheet["B5"].number_format = f'"{currency_symbol}"#,##0.00'
    sheet["B6"].number_format = "0.00"
    sheet["B7"].number_format = "0%"
    for cell in ("B13", "B14", "B15"):
        sheet[cell].number_format = "0.00"

    for cell in sheet[3][:3]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="4472C4")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for row in sheet.iter_rows(min_row=4, max_row=sheet.max_row, min_col=1, max_col=3):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.column_dimensions["A"].width = 45
    sheet.column_dimensions["B"].width = 55
    sheet.column_dimensions["C"].width = 90
    sheet.freeze_panes = "A4"


def _write_role_rates_sheet(
    workbook,
    rate_card: Optional[list[dict[str, Any]]] = None,
    currency_code: str = "USD",
    currency_symbol: str = "$",
) -> None:
    if "Role Rates" in workbook.sheetnames:
        del workbook["Role Rates"]
    sheet = workbook.create_sheet("Role Rates")
    sheet.merge_cells("A1:F1")
    sheet["A1"] = "Illustrative Role-Based Rate Card"
    sheet["A1"].font = Font(bold=True, size=16, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor="17365D")
    sheet["A1"].alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 30
    sheet.merge_cells("A2:F2")
    sheet["A2"] = (
        "Replace TBD names and illustrative rates/mix with approved project inputs. "
        "Story costs use this weighted role mix."
    )
    sheet["A2"].alignment = Alignment(wrap_text=True, vertical="top")
    sheet.row_dimensions[2].height = 34
    role_headers = [
        "Person",
        "Delivery Role",
        "Effort Mix",
        f"Daily Rate ({currency_code})",
        f"Weighted Rate Contribution ({currency_code}/day)",
        "Rate Basis",
    ]
    for column, header in enumerate(role_headers, start=1):
        cell = sheet.cell(4, column, header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="4472C4")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    sheet.row_dimensions[4].height = 32

    if rate_card is None:
        rate_card = [
            {
                "person": person,
                "role": role,
                "effort_mix": mix,
                "daily_rate": rate,
                "basis": basis,
            }
            for person, role, mix, rate, basis in _ROLE_COSTING_DEFAULTS
        ]

    start_row = 5
    end_row = start_row + len(rate_card) - 1
    for row_number, entry in enumerate(rate_card, start=start_row):
        sheet.cell(row_number, 1, entry["person"])
        sheet.cell(row_number, 2, entry["role"])
        sheet.cell(row_number, 3, entry["effort_mix"])
        sheet.cell(row_number, 4, entry["daily_rate"])
        sheet.cell(
            row_number,
            5,
            f"=IFERROR(C{row_number}/SUM($C${start_row}:$C${end_row})*D{row_number},0)",
        )
        sheet.cell(row_number, 6, entry["basis"])
        sheet.cell(row_number, 3).number_format = "0%"
        sheet.cell(row_number, 4).number_format = f'"{currency_symbol}"#,##0.00'
        sheet.cell(row_number, 5).number_format = f'"{currency_symbol}"#,##0.00'
        for cell in sheet[row_number][:6]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    total_row = end_row + 1
    sheet.cell(total_row, 1, "Total / Weighted Rate")
    sheet.cell(total_row, 3, f"=SUM(C{start_row}:C{end_row})")
    sheet.cell(total_row, 5, f"=SUM(E{start_row}:E{end_row})")
    sheet.cell(total_row, 3).number_format = "0%"
    sheet.cell(total_row, 5).number_format = f'"{currency_symbol}"#,##0.00'
    for cell in sheet[total_row][:6]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9EAF7")
    sheet.auto_filter.ref = f"A4:F{end_row}"
    sheet.column_dimensions["A"].width = 30
    sheet.column_dimensions["B"].width = 32
    sheet.column_dimensions["C"].width = 18
    sheet.column_dimensions["D"].width = 22
    sheet.column_dimensions["E"].width = 28
    sheet.column_dimensions["F"].width = 52
    sheet.freeze_panes = "A5"


def _render_workbook(backlog: Dict[str, Any], rows: list[tuple[dict[str, Any], str, str]], path: str) -> None:
    if not os.path.isfile(TEMPLATE_PATH):
        raise FileNotFoundError(f"Enterprise Agile Portfolio Backlog template is missing: {TEMPLATE_PATH}")

    rate_card = build_rate_card(backlog, rows)
    role_to_row = {entry["role"]: 5 + i for i, entry in enumerate(rate_card)}
    start_role_row = 5
    end_role_row = start_role_row + len(rate_card) - 1

    workbook = load_workbook(TEMPLATE_PATH)
    currency_code = backlog.get("currency") or "USD"
    currency_symbol = backlog.get("currency_symbol") or ("£" if currency_code == "GBP" else ("€" if currency_code == "EUR" else "$"))
    sheet = workbook["Enterprise Agile Backlog"]
    for row_number in range(1, 4):
        sheet.cell(row_number, 4).fill = PatternFill(fill_type=None)
    summary_styles = [
        copy.copy(sheet.cell(16, column)._style) for column in range(1, 12)
    ]
    if "A16:D16" in {str(merged) for merged in sheet.merged_cells.ranges}:
        sheet.unmerge_cells("A16:D16")

    for row_index in range(_DATA_START_ROW, max(sheet.max_row, _DATA_START_ROW + 10) + 1):
        for column in range(1, max(sheet.max_column, len(_HEADERS)) + 1):
            sheet.cell(row_index, column).value = None

    sheet["A4"] = "Backlog Item"
    sheet["E4"] = "Cost of Delay (CoD) Components (Fibonacci: 1, 2, 3, 5, 8, 13, 20)"
    sheet["I4"] = "Job Size"
    sheet["J4"] = "WSJF Output"
    sheet.merge_cells("L4:M4")
    sheet["L4"] = "Hierarchy"
    sheet.merge_cells("N4:P4")
    sheet["N4"] = "Traceability & Delivery"
    sheet.merge_cells("Q4:S4")
    sheet["Q4"] = "Planning Cost & Staffing"
    for column in (12, 14, 17):
        sheet.cell(4, column)._style = copy.copy(sheet["J4"]._style)
    headers = list(_HEADERS)
    headers[16] = f"Cost Estimate ({currency_code})"
    for column, header in enumerate(headers, start=1):
        sheet.cell(5, column).value = header
        if column > 11:
            sheet.cell(5, column)._style = copy.copy(sheet.cell(5, 11)._style)

    last_data_row = _DATA_START_ROW + len(rows) - 1
    for offset, (item, item_type, parent_id) in enumerate(rows):
        row_number = _DATA_START_ROW + offset
        if row_number > 15:
            _copy_row_style(sheet, _DATA_START_ROW, row_number, len(_HEADERS))

        components = item["priority_components"]
        criteria = item.get("acceptance_criteria", [])
        if item_type == "Story":
            story_res = item.get("resources") or calculate_story_resources(item)
            role_refs = []
            for res in story_res:
                if isinstance(res, dict):
                    r_name = str(res.get("name") or res.get("role") or "").strip()
                    try:
                        pct = float(res.get("allocation_percent", 100)) / 100.0
                    except (ValueError, TypeError):
                        pct = 1.0
                elif isinstance(res, str) and res.strip():
                    r_name = res.strip()
                    pct = 1.0
                else:
                    continue
                if not r_name:
                    continue
                row_idx = role_to_row.get(r_name)
                if row_idx:
                    role_refs.append(f"'Role Rates'!$B${row_idx}&\" (\"&TEXT({pct:g},\"0%\")&\")\"")
                else:
                    role_refs.append(f"\"{r_name} (\"&TEXT({pct:g},\"0%\")&\")\"")
            costed_roles = ("=" + '&"; "&'.join(role_refs)) if role_refs else "General Staffing"
        else:
            costed_roles = "Rolled up from child items; see story-level roles."
        values = [
            item["id"],
            item["title"],
            item.get("strategic_theme", "Unspecified"),
            item.get("state", "In Analysis"),
            components["user_business_value"],
            components["time_criticality"],
            components["risk_reduction"],
            (
                f"=E{row_number}*'Assumptions'!$B$13"
                f"+F{row_number}*'Assumptions'!$B$14"
                f"+G{row_number}*'Assumptions'!$B$15"
            ),
            item["job_size"],
            f"=IFERROR(H{row_number}/I{row_number},0)",
            f'=1+COUNTIFS($L${_DATA_START_ROW}:$L${last_data_row},L{row_number},$J${_DATA_START_ROW}:$J${last_data_row},">"&J{row_number})',
            item_type,
            parent_id,
            "; ".join(item["traces_to"]),
            item["description"],
            "\n".join(f"- {criterion}" for criterion in criteria),
            None,
            item.get("cost_notes", "Planning estimate; see editable assumptions."),
            costed_roles,
        ]
        for column, value in enumerate(values, start=1):
            sheet.cell(row_number, column).value = value
            if column in (2, 3) or column >= 14:
                sheet.cell(row_number, column).alignment = Alignment(wrap_text=True, vertical="top")
            sheet.cell(row_number, column).fill = copy.copy(_DATA_ROW_FILL)

        state_font = copy.copy(sheet.cell(row_number, 4).font)
        state_font.color = "1F1F1F"
        sheet.cell(row_number, 4).font = state_font

        if item_type == "Story":
            story_res = item.get("resources") or calculate_story_resources(item)
            rate_terms = []
            for res in story_res:
                if isinstance(res, dict):
                    r_name = str(res.get("name") or res.get("role") or "").strip()
                    try:
                        pct = float(res.get("allocation_percent", 100)) / 100.0
                    except (ValueError, TypeError):
                        pct = 1.0
                elif isinstance(res, str) and res.strip():
                    r_name = res.strip()
                    pct = 1.0
                else:
                    continue
                if not r_name:
                    continue
                row_idx = role_to_row.get(r_name)
                if row_idx:
                    rate_terms.append(f"{pct:g}*'Role Rates'!$D${row_idx}")
                else:
                    bench_rate = get_role_benchmark(r_name)[0]
                    rate_terms.append(f"{pct:g}*{bench_rate:g}")
            default_weighted = (
                f"SUMPRODUCT('Role Rates'!$C${start_role_row}:$C${end_role_row},"
                f"'Role Rates'!$D${start_role_row}:$D${end_role_row})/"
                f"SUM('Role Rates'!$C${start_role_row}:$C${end_role_row})"
            )
            rate_formula = " + ".join(rate_terms) if rate_terms else default_weighted
            sheet.cell(
                row_number,
                17,
                f"=I{row_number}*'Assumptions'!$B$6*(1+'Assumptions'!$B$7)*({rate_formula})",
            )
        else:
            sheet.cell(
                row_number,
                17,
                f"=SUMIF($M${_DATA_START_ROW}:$M${last_data_row},A{row_number},$Q${_DATA_START_ROW}:$Q${last_data_row})",
            )
            sheet.cell(row_number, 18).value = "Roll-up of child items; no separate cost added."
        sheet.cell(row_number, 17).number_format = f'"{currency_symbol}"#,##0.00'

    summary_row = last_data_row + 1
    for column, style in enumerate(summary_styles, start=1):
        sheet.cell(summary_row, column)._style = copy.copy(style)
    sheet.merge_cells(start_row=summary_row, start_column=1, end_row=summary_row, end_column=4)
    sheet.cell(summary_row, 1).value = "Portfolio Summary / Average"
    for column in range(5, 11):
        letter = sheet.cell(5, column).column_letter
        sheet.cell(summary_row, column).value = (
            f"=AVERAGE({letter}{_DATA_START_ROW}:{letter}{last_data_row})"
        )
    sheet.cell(summary_row, 17).value = (
        f'=SUMIF($L${_DATA_START_ROW}:$L${last_data_row},"Epic",$Q${_DATA_START_ROW}:$Q${last_data_row})'
    )
    sheet.cell(summary_row, 17).number_format = f'"{currency_symbol}"#,##0.00'
    sheet.cell(summary_row, 18).value = "Portfolio total sums epics only to avoid double-counting features and stories."
    sheet.cell(summary_row, 18).alignment = Alignment(wrap_text=True, vertical="center")
    sheet.cell(summary_row, 19).value = "Story costs use activity-based role allocations from the Role Rates tab."
    sheet.cell(summary_row, 19).alignment = Alignment(wrap_text=True, vertical="center")
    sheet.row_dimensions[summary_row].height = 48

    category_range, value_range = _write_epic_chart_data(sheet, rows)
    for chart in sheet._charts:
        chart.anchor = f"A{summary_row + 3}"
        chart.visible_cells_only = False
        for series in chart.series:
            if series.cat is not None:
                series.cat.numRef = None
                series.cat.strRef = StrRef(f=category_range)
            if series.val is not None and series.val.numRef is not None:
                series.val.numRef.f = value_range

    sheet.auto_filter.ref = f"A5:S{last_data_row}"
    sheet.freeze_panes = "A6"
    sheet.column_dimensions["A"].width = 16
    sheet.column_dimensions["B"].width = 42
    sheet.column_dimensions["C"].width = 30
    sheet.column_dimensions["L"].width = 15
    sheet.column_dimensions["M"].width = 16
    sheet.column_dimensions["N"].width = 32
    sheet.column_dimensions["O"].width = 55
    sheet.column_dimensions["P"].width = 55
    sheet.column_dimensions["Q"].width = 22
    sheet.column_dimensions["R"].width = 38
    sheet.column_dimensions["S"].width = 64
    wrapped_col_widths = {2: 40, 3: 28, 14: 30, 15: 52, 16: 52, 18: 36, 19: 60}
    for offset, (item, item_type, _) in enumerate(rows):
        row_number = _DATA_START_ROW + offset
        max_lines = 3
        for col_idx, char_cap in wrapped_col_widths.items():
            raw_val = sheet.cell(row_number, col_idx).value
            if col_idx == 19 and item_type == "Story":
                story_res = item.get("resources") or calculate_story_resources(item)
                display_roles = "; ".join(
                    f"{(r.get('name') or r.get('role') or '').strip()} ({r.get('allocation_percent', 100)}%)"
                    if isinstance(r, dict)
                    else str(r).strip()
                    for r in story_res
                )
                text_to_measure = display_roles
            elif isinstance(raw_val, str) and raw_val and not raw_val.startswith("="):
                text_to_measure = raw_val
            else:
                text_to_measure = ""
            if text_to_measure:
                est_lines = 0
                for para in text_to_measure.splitlines() or [""]:
                    est_lines += max(1, (len(para) + char_cap - 1) // char_cap)
                if est_lines > max_lines:
                    max_lines = est_lines
        sheet.row_dimensions[row_number].height = max(48, min(160, max_lines * 15 + 10))

    _write_assumptions_sheet(workbook, backlog, end_role_row)
    _write_role_rates_sheet(workbook, rate_card, currency_code=currency_code, currency_symbol=currency_symbol)
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    output_dir = os.path.dirname(path) or "."
    os.makedirs(output_dir, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=".portfolio_backlog_", suffix=".xlsx", dir=output_dir)
    os.close(fd)
    try:
        workbook.save(temp_path)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def save_portfolio_backlog(
    backlog: Dict[str, Any], state: Optional[StateLike] = None
) -> str:
    if not isinstance(backlog, dict):
        logger.debug("save_portfolio_backlog: backlog is not a dict (%s)", type(backlog))
        return "ERROR: backlog must be a JSON object."

    logger.info(
        "save_portfolio_backlog: starting save for name=%r (source_artifact=%s, timescale_weeks=%s)",
        backlog.get("name"), backlog.get("source_artifact"), backlog.get("timescale_weeks"),
    )

    try:
        for field in ("name", "summary", "source_name"):
            val = backlog.get(field)
            if not isinstance(val, str) or not val.strip():
                backlog[field] = str(val or field.replace("_", " ").title())

        src_art = str(backlog.get("source_artifact") or "").strip()
        src_art_lower = src_art.lower()
        src_art_norm = src_art_lower.replace("-", "_")
        if "finops" in src_art_norm:
            backlog["source_artifact"] = "finops_assessment"
        elif any(tok in src_art_norm for tok in ("itsm_maturity", "itsm maturity", "itsm_assessment", "itsm assessment")):
            backlog["source_artifact"] = "itsm_maturity_assessment"
        elif any(tok in src_art_norm for tok in ("c2m2", "c2m2_assessment", "c2m2_maturity")):
            backlog["source_artifact"] = "c2m2_assessment"
        elif any(tok in src_art_norm for tok in ("nist_csf", "nist csf", "csf_2", "csf2")):
            backlog["source_artifact"] = "nist_csf_assessment"
        elif "design" in src_art_lower:
            backlog["source_artifact"] = "design"
        elif "req" in src_art_lower or "summary" in src_art_lower:
            backlog["source_artifact"] = "requirements_summary"
        elif src_art:
            # Preserve user/LLM provided source artifact, e.g. "Inquiry Specification", "inquiry"
            backlog["source_artifact"] = src_art
        else:
            backlog["source_artifact"] = "requirements_summary"

        work_items = _flatten_backlog(backlog)
        logger.info(
            "save_portfolio_backlog: flattened backlog into %d work items across %d epics",
            len(work_items), len(backlog.get("epics") or []),
        )
        role_alloc_sums: Dict[str, float] = {}
        for item, item_type, _ in work_items:
            if item_type == "Story":
                for r in item.get("resources") or []:
                    if isinstance(r, dict):
                        r_name = r.get("name") or r.get("role")
                        try:
                            alloc = float(r.get("allocation_percent", 100))
                        except (ValueError, TypeError):
                            alloc = 100.0
                    elif isinstance(r, str) and r.strip():
                        r_name = r.strip()
                        alloc = 100.0
                    else:
                        continue
                    if r_name:
                        role_alloc_sums[r_name] = role_alloc_sums.get(r_name, 0.0) + alloc
        total_alloc = sum(role_alloc_sums.values())
        if "roles" in backlog and isinstance(backlog["roles"], list):
            norm_roles = []
            for entry in backlog["roles"]:
                if isinstance(entry, dict):
                    norm_roles.append(entry)
                elif isinstance(entry, str) and entry.strip():
                    name, pct = _parse_role_string(entry)
                    norm_roles.append({"name": name, "allocation_percent": pct})
            backlog["roles"] = norm_roles
            if "resources" not in backlog:
                backlog["resources"] = [dict(r) for r in norm_roles]

        if "resources" in backlog and isinstance(backlog["resources"], list):
            norm_resources = []
            for entry in backlog["resources"]:
                if isinstance(entry, dict):
                    name = str(entry.get("name") or entry.get("role") or "").strip()
                    try:
                        pct = float(entry.get("allocation_percent", 100))
                    except (ValueError, TypeError):
                        pct = 100.0
                    norm_resources.append({"name": name, "allocation_percent": pct})
                elif isinstance(entry, str) and entry.strip():
                    name, pct = _parse_role_string(entry)
                    norm_resources.append({"name": name, "allocation_percent": pct})
            backlog["resources"] = norm_resources
        elif total_alloc > 0 and "resources" not in backlog:
            backlog["resources"] = [
                {"name": name, "allocation_percent": round((val / total_alloc) * 100.0, 1)}
                for name, val in sorted(role_alloc_sums.items())
            ]
        backlog["rate_card"] = build_rate_card(backlog, work_items)

        # Normalize existing requirements_reference keys and ids if present
        if "requirements_reference" in backlog:
            if isinstance(backlog["requirements_reference"], dict):
                norm_ref = {}
                for k, v in backlog["requirements_reference"].items():
                    norm_k = _normalize_id_format(k)
                    if isinstance(v, dict):
                        v_copy = dict(v)
                        if "id" in v_copy:
                            v_copy["id"] = _normalize_id_format(v_copy["id"])
                        norm_ref[norm_k] = v_copy
                    else:
                        norm_ref[norm_k] = v
                backlog["requirements_reference"] = norm_ref
            elif isinstance(backlog["requirements_reference"], list):
                norm_ref_list = []
                for entry in backlog["requirements_reference"]:
                    if isinstance(entry, dict):
                        e_copy = dict(entry)
                        if "id" in e_copy:
                            e_copy["id"] = _normalize_id_format(e_copy["id"])
                        norm_ref_list.append(e_copy)
                    elif isinstance(entry, str):
                        norm_ref_list.append(_normalize_id_format(entry))
                backlog["requirements_reference"] = norm_ref_list

        # Embed canonical requirements lookup and validate traces_to if source is requirements_summary
        req_summary = None
        replaced_traces: List[str] = []
        if backlog.get("source_artifact") == "requirements_summary":
            try:
                from process_toolkit.requirements_summary import load_requirements_summary
                req_summary = load_requirements_summary(state)
                if isinstance(req_summary, dict) and req_summary.get("status") == "OK":
                    req_catalog: Dict[str, Dict[str, Any]] = {}
                    for cat in (
                        "functional_requirements", "non_functional_requirements",
                        "constraints", "inferred_requirements",
                        "business_requirements", "user_requirements", "deliverables",
                    ):
                        for req in req_summary.get(cat) or []:
                            if isinstance(req, dict) and req.get("id"):
                                rid_raw = str(req["id"]).strip()
                                rid = _normalize_id_format(rid_raw)
                                req_entry = {
                                    "id": rid,
                                    "title": req.get("title") or req.get("name") or "",
                                    "statement": req.get("statement") or req.get("description") or "",
                                    "category": cat,
                                }
                                req_catalog[rid] = req_entry
                                if rid_raw != rid:
                                    req_catalog[rid_raw] = req_entry

                    if "requirements_reference" not in backlog and req_catalog:
                        # Store canonical hyphenated keys
                        backlog["requirements_reference"] = {
                            k: v for k, v in req_catalog.items() if "_" not in k or "-" in k
                        }

                    # Validate traces_to IDs across epics, features, stories
                    invalid_traces = []
                    for item, item_type, _ in work_items:
                        traces = item.get("traces_to") or []
                        if isinstance(traces, list):
                            for tid in traces:
                                tid_clean = _normalize_id_format(str(tid).strip())
                                if req_catalog and tid_clean not in req_catalog:
                                    invalid_traces.append({"item_id": item.get("id"), "unresolved_id": tid_clean})
                    if invalid_traces:
                        backlog["unresolved_traces"] = invalid_traces
                    else:
                        backlog.pop("unresolved_traces", None)
            except Exception:
                pass
        elif backlog.get("source_artifact") in ("finops_assessment", "itsm_maturity_assessment", "c2m2_assessment", "nist_csf_assessment"):
            try:
                assessment_filename = {
                    "finops_assessment": "finops_data.json",
                    "itsm_maturity_assessment": "itsm_maturity_data.json",
                    "c2m2_assessment": "c2m2_data.json",
                    "nist_csf_assessment": "nist_csf_data.json",
                }[backlog.get("source_artifact")]
                assessment_path = paths.output_path(assessment_filename)
                if os.path.isfile(assessment_path):
                    with open(assessment_path, "r", encoding="utf-8") as af:
                        assessment_data = json.load(af)
                    if isinstance(assessment_data, dict):
                        assessment_catalog: Dict[str, Dict[str, Any]] = {}
                        for rec in assessment_data.get("actionable_recommendations") or []:
                            if isinstance(rec, dict) and rec.get("id"):
                                rid = _normalize_id_format(str(rec["id"]).strip())
                                raw_stmt = rec.get("action_plan") or rec.get("financial_impact") or ""
                                if isinstance(raw_stmt, list):
                                    stmt_text = "; ".join(str(s).strip() for s in raw_stmt if str(s).strip())
                                else:
                                    stmt_text = str(raw_stmt)
                                assessment_catalog[rid] = {
                                    "id": rid,
                                    "title": str(rec.get("title") or rec.get("recommendation") or ""),
                                    "statement": stmt_text or str(rec.get("description") or rec.get("recommendation") or ""),
                                    "category": "actionable_recommendations",
                                }
                        for finding in assessment_data.get("observations_and_findings") or []:
                            if isinstance(finding, dict) and finding.get("id"):
                                fid = _normalize_id_format(str(finding["id"]).strip())
                                assessment_catalog[fid] = {
                                    "id": fid,
                                    "title": finding.get("title") or finding.get("finding") or "",
                                    "statement": (
                                        finding.get("description") or finding.get("observation")
                                        or finding.get("finding") or finding.get("business_impact")
                                        or finding.get("impact") or ""
                                    ),
                                    "category": "observations_and_findings",
                                }
                        for risk in assessment_data.get("top_risks") or []:
                            if isinstance(risk, dict) and (risk.get("risk_id") or risk.get("id")):
                                rkid = _normalize_id_format(str(risk.get("risk_id") or risk.get("id")).strip())
                                assessment_catalog[rkid] = {
                                    "id": rkid,
                                    "title": risk.get("title") or risk.get("risk") or "",
                                    "statement": risk.get("mitigation") or risk.get("impact") or risk.get("exposure") or "",
                                    "category": "top_risks",
                                }
                        for item_list_key in ("capabilities", "practice_assessments", "category_assessments"):
                            for cap in assessment_data.get(item_list_key) or []:
                                if isinstance(cap, dict):
                                    cid_raw = cap.get("id") or cap.get("capability_id") or cap.get("practice_id") or cap.get("category_id")
                                    if cid_raw:
                                        cid = _normalize_id_format(str(cid_raw).strip())
                                        assessment_catalog[cid] = {
                                            "id": cid,
                                            "title": cap.get("name") or cap.get("capability") or cap.get("practice") or cap.get("category") or "",
                                            "statement": cap.get("recommendation") or cap.get("current_situation") or "",
                                            "category": item_list_key,
                                        }

                        # C2M2 practices and NIST CSF subcategories the client answered one by one.
                        for responses_key in ("practice_responses", "subcategory_responses"):
                            for row in assessment_data.get(responses_key) or []:
                                if isinstance(row, dict) and row.get("id"):
                                    pid = _normalize_id_format(str(row["id"]).strip())
                                    assessment_catalog.setdefault(pid, {
                                        "id": pid,
                                        "title": _practice_summary(str(row["id"]).strip()) or pid,
                                        "statement": ". ".join(str(row[k]).strip().rstrip(".") for k in ("response", "notes") if row.get(k)),
                                        "category": responses_key,
                                    })

                        for pid, title in _framework_items(assessment_data).items():
                            assessment_catalog.setdefault(pid, {
                                "id": pid, "title": title, "statement": "Not rated in the assessment.", "category": "framework",
                            })

                        if not backlog.get("currency") and not backlog.get("currency_code"):
                            stated = _assessment_currency(assessment_data)
                            if stated:
                                backlog["currency"] = stated

                        if assessment_catalog:
                            if backlog["source_artifact"] in ("c2m2_assessment", "nist_csf_assessment"):
                                replaced_traces = _use_known_traces(work_items, assessment_catalog)
                            cited_traces = set()
                            invalid_traces = []
                            for item, item_type, _ in work_items:
                                traces = item.get("traces_to") or []
                                if isinstance(traces, list):
                                    for tid in traces:
                                        tid_clean = _normalize_id_format(str(tid).strip())
                                        cited_traces.add(tid_clean)
                                        if tid_clean not in assessment_catalog:
                                            invalid_traces.append({"item_id": item.get("id"), "unresolved_id": tid_clean})
                            if invalid_traces:
                                backlog["unresolved_traces"] = invalid_traces
                            else:
                                backlog.pop("unresolved_traces", None)

                            # Populate or backfill requirements_reference strictly with cited assessment
                            # entries so unreferenced practice/capability catalog IDs are never
                            # auto-sprayed onto epics and missing cited entries are always resolved.
                            if "requirements_reference" not in backlog or not backlog["requirements_reference"]:
                                backlog["requirements_reference"] = {
                                    k: v
                                    for k, v in assessment_catalog.items()
                                    if k in cited_traces
                                }
                            elif isinstance(backlog["requirements_reference"], dict):
                                for cid in cited_traces:
                                    if cid not in assessment_catalog:
                                        continue
                                    current = backlog["requirements_reference"].get(cid)
                                    if current is None:
                                        backlog["requirements_reference"][cid] = assessment_catalog[cid]
                                    elif isinstance(current, dict):
                                        # Fill blanks only; never overwrite supplied text.
                                        for key in ("title", "statement"):
                                            if not current.get(key) and assessment_catalog[cid].get(key):
                                                current[key] = assessment_catalog[cid][key]
            except Exception:
                pass

        # Reconcile unreferenced requirements to eliminate orphaned reference IDs
        all_referenced_traces = set()
        for item, item_type, _ in work_items:
            for t in item.get("traces_to") or []:
                all_referenced_traces.add(_normalize_id_format(str(t).strip()))

        if "requirements_reference" in backlog:
            is_assessment_source = backlog.get("source_artifact") in (
                "finops_assessment",
                "itsm_maturity_assessment",
                "c2m2_assessment",
                "nist_csf_assessment",
            )
            if not is_assessment_source:
                ref_entries = (
                    list(backlog["requirements_reference"].values())
                    if isinstance(backlog["requirements_reference"], dict)
                    else backlog["requirements_reference"]
                    if isinstance(backlog["requirements_reference"], list)
                    else []
                )
                stop_words = {
                    "conduct", "assessment", "review", "analysis", "support",
                    "management", "definition", "planning", "deliverable", "objective",
                }
                for entry in ref_entries:
                    if isinstance(entry, dict) and entry.get("id"):
                        ref_id = entry["id"]
                        if ref_id not in all_referenced_traces:
                            ref_text = str(
                                entry.get("description")
                                or entry.get("title")
                                or entry.get("statement")
                                or entry.get("name")
                                or ""
                            ).lower()
                            ref_words = {w for w in re.findall(r"\b\w{4,}\b", ref_text) if w not in stop_words}
                            if ref_words:
                                for epic in backlog.get("epics") or []:
                                    epic_text = (
                                        str(epic.get("title") or "")
                                        + " "
                                        + str(epic.get("description") or "")
                                    ).lower()
                                    epic_words = {w for w in re.findall(r"\b\w{4,}\b", epic_text) if w not in stop_words}
                                    if ref_words & epic_words:
                                        epic.setdefault("traces_to", [])
                                        if ref_id not in epic["traces_to"]:
                                            epic["traces_to"].append(ref_id)
                                        all_referenced_traces.add(ref_id)

            # Prune any remaining completely untraced requirements from requirements_reference
            if isinstance(backlog["requirements_reference"], dict):
                backlog["requirements_reference"] = {
                    k: v
                    for k, v in backlog["requirements_reference"].items()
                    if (isinstance(v, dict) and v.get("id") in all_referenced_traces)
                    or k in all_referenced_traces
                }
            elif isinstance(backlog["requirements_reference"], list):
                backlog["requirements_reference"] = [
                    entry
                    for entry in backlog["requirements_reference"]
                    if (isinstance(entry, dict) and entry.get("id") in all_referenced_traces)
                    or (isinstance(entry, str) and entry in all_referenced_traces)
                ]

        holiday_note = ""
        # Reviewers have added UK bank holidays to a US dollar remediation plan that nobody asked them for.
        if (
            re.match(r"c2m2|nist_csf|finops|itsm_maturity", str(backlog.get("source_artifact") or ""), re.IGNORECASE)
            and str(backlog.get("holiday_calendar") or "").lower() == "uk" and not _mentions_uk(backlog)
            and not (isinstance(req_summary, dict) and req_summary.get("holiday_calendar"))
        ):
            logger.info("save_portfolio_backlog: dropped holiday_calendar=uk, which nothing in this backlog calls for")
            backlog.pop("holiday_calendar")
            holiday_note = (
                " UK bank holidays were left out, because nothing in this backlog mentions the UK. "
                "If the user asked for them, pass holiday_calendar=\"uk\" to the project plan export."
            )

        # Capture holiday_calendar if in requirements summary or implied by currency / UK terms
        if not backlog.get("holiday_calendar"):
            if isinstance(req_summary, dict) and req_summary.get("holiday_calendar"):
                backlog["holiday_calendar"] = req_summary["holiday_calendar"]
            else:
                corpus = " ".join([
                    str(backlog.get("name") or ""),
                    str(backlog.get("summary") or ""),
                    str(backlog.get("source_name") or ""),
                ]).lower()
                has_gbp = any(
                    isinstance(entry, dict) and ("£" in str(entry.get("daily_rate", "")) or "gbp" in str(entry).lower() or "£" in str(entry))
                    for entry in (backlog.get("rate_card") or [])
                ) or "£" in corpus or "bank holiday" in corpus or "uk " in corpus or "united kingdom" in corpus
                if has_gbp:
                    backlog["holiday_calendar"] = "uk"

        currency_code, currency_symbol = resolve_backlog_currency(backlog)
        backlog["currency"] = currency_code
        backlog["currency_symbol"] = currency_symbol
        logger.info(
            "save_portfolio_backlog: resolved currency=%s (%s), holiday_calendar=%s, total_effort=%s person-days",
            currency_code, currency_symbol, backlog.get("holiday_calendar"), backlog.get("total_effort_person_days"),
        )

        json_path = paths.output_path(PORTFOLIO_BACKLOG_FILENAME)
        workbook_path = paths.output_path(PORTFOLIO_BACKLOG_WORKBOOK_FILENAME)
        logger.info("save_portfolio_backlog: rendering Excel workbook to %s", workbook_path)
        _render_workbook(backlog, work_items, workbook_path)
        logger.info("save_portfolio_backlog: rendered Excel workbook successfully")
        fd, temp_json_path = tempfile.mkstemp(
            prefix=".portfolio_backlog_", suffix=".json", dir=os.path.dirname(json_path) or "."
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(backlog, file, indent=2, ensure_ascii=False)
            os.replace(temp_json_path, json_path)
            logger.info("save_portfolio_backlog: saved JSON backlog to %s", json_path)
        finally:
            if os.path.exists(temp_json_path):
                os.remove(temp_json_path)
        if state is not None:
            state[STATE_KEY] = backlog
        counts = {
            kind: sum(1 for _, item_type, _ in work_items if item_type == kind)
            for kind in ("Feature", "Story")
        }
        ranked_epics = "; ".join(
            f"{epic['id']} {epic['title']} (WSJF {epic['wsjf_score']}), traces to {', '.join(map(str, epic.get('traces_to') or [])) or 'nothing'}"
            for epic in sorted(backlog["epics"], key=lambda e: e["wsjf_score"], reverse=True)
        )
        return (
            f"SUCCESS: Enterprise Agile Portfolio Backlog saved to {json_path}; "
            f"workbook generated at {workbook_path} "
            f"({len(work_items)} work items, {len(backlog['epics'])} epics, "
            f"{counts['Feature']} features, {counts['Story']} stories). "
            f"Epics by WSJF: {ranked_epics}.{holiday_note}"
            + (f" Source references that are not in the assessment were replaced: {'; '.join(replaced_traces)}. Do not quote the old ones." if replaced_traces else "")
        )
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        # WARNING, not DEBUG: every rejection costs the caller a full regeneration,
        # so a run of them has to be visible in a default-level session log. The console gets
        # one line; the caller receives the details, and the log file keeps them.
        text = str(error)
        logger.warning("save_portfolio_backlog: rejected, nothing saved: %s", text if len(text) <= 160 else f"{text[:160].rsplit(' ', 1)[0]} ...")
        if len(text) > 160:
            logger.info("save_portfolio_backlog: rejection in full: %s", text)
        return f"ERROR: Could not save Enterprise Agile Portfolio Backlog: {error}"
    except (OSError, Exception) as error:
        logger.error("save_portfolio_backlog failed: %s", error, exc_info=True)
        return f"ERROR: Could not save Enterprise Agile Portfolio Backlog: {error}"


def load_portfolio_backlog(state: Optional[StateLike] = None) -> Dict[str, Any]:
    if state is not None:
        session_backlog = state.get(STATE_KEY)
        if isinstance(session_backlog, dict):
            result = dict(session_backlog)
            result.setdefault("status", "OK")
            logger.debug("load_portfolio_backlog: loaded from state dictionary")
            return result

    path = paths.output_path(PORTFOLIO_BACKLOG_FILENAME)
    if not os.path.exists(path):
        logger.debug("load_portfolio_backlog: file not found at %s", path)
        return {"status": "NOT_FOUND"}
    try:
        with open(path, "r", encoding="utf-8") as file:
            backlog = json.load(file)
        if isinstance(backlog, dict):
            backlog.setdefault("status", "OK")
        logger.debug("load_portfolio_backlog: successfully loaded from %s", path)
        return backlog
    except (OSError, json.JSONDecodeError) as error:
        logger.warning("load_portfolio_backlog: error loading %s: %s", path, error)
        return {"status": "ERROR", "error": str(error)}
