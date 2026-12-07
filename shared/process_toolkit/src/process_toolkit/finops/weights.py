"""FinOps Capability & Domain Percentage Weighting Model.

Provides a transparent, percentage-normalized weighting system (summing to 100%)
across:
- The 4 official FinOps Foundation Domains
- The 22 FinOps Foundation Capabilities
- The 8 Scorecard Capability Areas (used in Excel Scorecard & legacy domain scoring)

Supports:
- Sensible enterprise default weights (25% Understand, 30% Optimize, 25% Value, 20% Practice)
- Industry presets (`enterprise_default`, `regulated_banking`, `cost_reduction_sprint`, `equal`)
- Automatic normalization whenever individual weights are edited in JSON, Excel, or by the
  FinOps Consulting Agent so weighted maturity scores always remain mathematically valid.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple


# Official 4 FinOps Foundation Domains -> 22 Capabilities mapping (2026 FinOps Framework)
DOMAIN_TO_CAPABILITIES: Dict[str, List[str]] = {
    "understand_usage_and_cost": [
        "Data Ingestion",
        "Allocation",
        "Reporting & Analytics",
        "Anomaly Management",
    ],
    "optimize_usage_and_cost": [
        "Architecting & Workload Placement",
        "Usage Optimization",
        "Licensing & SaaS",
        "Rate Optimization",
        "Sustainability",
    ],
    "quantify_business_value": [
        "Planning & Estimating",
        "Forecasting",
        "Budgeting",
        "KPIs & Benchmarking",
        "Unit Economics",
    ],
    "manage_finops_practice": [
        "Executive Strategy Alignment",
        "FinOps Practice Operations",
        "FinOps Education & Enablement",
        "Governance, Policy & Risk",
        "Invoicing & Chargeback",
        "FinOps Assessment",
        "Automation, Tools & Services",
        "Intersecting Disciplines",
    ],
}

# Backwards-compatibility aliases mapping legacy 2024 FinOps Framework capability names
# to their official 2026 FinOps Foundation Framework canonical names.
LEGACY_CAPABILITY_ALIASES: Dict[str, str] = {
    "architecting for cloud": "Architecting & Workload Placement",
    "workload optimization": "Usage Optimization",
    "cloud sustainability": "Sustainability",
    "benchmarking": "KPIs & Benchmarking",
    "cloud policy & governance": "Governance, Policy & Risk",
    "finops tools & services": "Automation, Tools & Services",
    # "Onboarding Workloads" folds into Planning & Estimating (pre-deployment cost
    # modeling / workload onboarding readiness), not Executive Strategy Alignment
    # (a distinct, new 2026 capability about C-suite investment alignment).
    "onboarding workloads": "Planning & Estimating",
}

DOMAIN_DISPLAY_NAMES: Dict[str, str] = {
    "understand_usage_and_cost": "Understand Usage & Cost",
    "optimize_usage_and_cost": "Optimize Usage & Cost",
    "quantify_business_value": "Quantify Business Value",
    "manage_finops_practice": "Manage the FinOps Practice",
}

# Sensible Enterprise Default Capability Weights (exact sum = 100.0%)
DEFAULT_CAPABILITY_WEIGHTS: Dict[str, float] = {
    # 1.0 Understand Usage & Cost (25.0%)
    "Data Ingestion": 5.0,
    "Allocation": 9.0,
    "Reporting & Analytics": 6.0,
    "Anomaly Management": 5.0,
    # 2.0 Optimize Usage & Cost (30.0%)
    "Architecting & Workload Placement": 5.0,
    "Usage Optimization": 9.0,
    "Licensing & SaaS": 5.0,
    "Rate Optimization": 9.0,
    "Sustainability": 2.0,
    # 3.0 Quantify Business Value (25.0%)
    "Planning & Estimating": 5.0,
    "Forecasting": 7.0,
    "Budgeting": 5.0,
    "KPIs & Benchmarking": 3.0,
    "Unit Economics": 5.0,
    # 4.0 Manage the FinOps Practice (20.0%)
    "Executive Strategy Alignment": 1.5,
    "FinOps Practice Operations": 5.0,
    "FinOps Education & Enablement": 2.0,
    "Governance, Policy & Risk": 4.0,
    "Invoicing & Chargeback": 3.0,
    "FinOps Assessment": 1.5,
    "Automation, Tools & Services": 1.5,
    "Intersecting Disciplines": 1.5,
}

# Default 8 Scorecard Area Weights (aligned to CAP-001..CAP-008 in Excel Scorecard, exact sum = 100.0%)
DEFAULT_SCORECARD_AREA_WEIGHTS: Dict[str, float] = {
    "CAP-001": 15.0,  # Understand Usage & Cost: Cost Allocation & Tagging
    "CAP-002": 10.0,  # Understand Usage & Cost: FOCUS 1.1 & Billing Reconciliation
    "CAP-003": 15.0,  # Quantify Business Value: Budgeting & Forecasting
    "CAP-004": 10.0,  # Quantify Business Value: Unit Economics & KPIs
    "CAP-005": 12.0,  # Optimize Usage & Cost: Rate Optimization & Commitments
    "CAP-006": 11.0,  # Optimize Usage & Cost: Usage Optimization, Waste & Sustainability
    "CAP-007": 7.0,   # Optimize Usage & Cost: Architecting & Workload Placement
    "CAP-008": 20.0,  # Manage the FinOps Practice: Governance, Operations & Chargeback
}

SCORECARD_AREA_LABELS: Dict[str, str] = {
    "CAP-001": "Understand Usage & Cost: Cost Allocation & Tagging",
    "CAP-002": "Understand Usage & Cost: FOCUS 1.1 Ingestion & Anomaly Management",
    "CAP-003": "Quantify Business Value: Planning, Budgeting & Forecasting",
    "CAP-004": "Quantify Business Value: Unit Economics & KPIs",
    "CAP-005": "Optimize Usage & Cost: Rate Optimization & Licensing",
    "CAP-006": "Optimize Usage & Cost: Usage Optimization, Waste & Sustainability",
    "CAP-007": "Optimize Usage & Cost: Architecting & Workload Placement",
    "CAP-008": "Manage the FinOps Practice: Governance, Operations & Chargeback",
}

# Map legacy 9 domain keys -> scorecard / domain weight keys for weighted composite calculation.
# CAP-001 and CAP-006 are now shared buckets under the 2026 reclassification: CAP-001
# absorbed the AI spend-tracking question (OPT-TECH-03 -> domains.ai_and_data_platforms),
# and CAP-006 absorbed Sustainability (MGT-08 -> domains.sustainability). CAP-007 and
# CAP-008 are no longer shared (AI and Sustainability moved out of them, respectively).
LEGACY_DOMAIN_WEIGHT_KEYS: Dict[str, Tuple[str, float]] = {
    "cost_allocation_and_metadata": ("CAP-001", 13.2),
    "ai_and_data_platforms": ("CAP-001", 1.8),
    "budgeting_and_forecasting": ("CAP-003", 15.0),
    "unit_economics_and_kpis": ("CAP-004", 10.0),
    "rate_optimization": ("CAP-005", 12.0),
    "workload_optimization": ("CAP-006", 9.9),
    "sustainability": ("CAP-006", 1.1),
    "network_and_data_transfer": ("CAP-007", 7.0),
    "organizational_governance_and_culture": ("CAP-008", 20.0),
}

# Named Weighting Presets (each sums to 100.0%)
WEIGHTING_PRESETS: Dict[str, Dict[str, Any]] = {
    "enterprise_default": {
        "name": "Enterprise Default (Balanced)",
        "rationale": (
            "Default enterprise percentage weighting prioritizing direct financial levers "
            "(Allocation 9%, Rate Optimization 9%, Usage Optimization 9%, Forecasting 7%) "
            "across Optimize (30%), Understand (25%), Business Value (25%), and Practice Governance (20%)."
        ),
        "capability_weights": dict(DEFAULT_CAPABILITY_WEIGHTS),
        "scorecard_area_weights": dict(DEFAULT_SCORECARD_AREA_WEIGHTS),
    },
    "regulated_banking": {
        "name": "Regulated Banking & Public Sector",
        "rationale": (
            "Regulated financial-services weighting elevating Governance, Policy & Risk (8%), "
            "Allocation (10%), Invoicing & Chargeback (6%), and FinOps Practice Operations (7%) "
            "to reflect auditability, compliance, and P&L attribution priorities."
        ),
        "capability_weights": {
            "Data Ingestion": 5.0, "Allocation": 10.0, "Reporting & Analytics": 5.0, "Anomaly Management": 5.0,
            "Architecting & Workload Placement": 4.0, "Usage Optimization": 7.0, "Licensing & SaaS": 5.0, "Rate Optimization": 7.0, "Sustainability": 2.0,
            "Planning & Estimating": 4.0, "Forecasting": 6.0, "Budgeting": 5.0, "KPIs & Benchmarking": 2.0, "Unit Economics": 3.0,
            "Executive Strategy Alignment": 1.5, "FinOps Practice Operations": 7.0, "FinOps Education & Enablement": 3.0, "Governance, Policy & Risk": 8.0,
            "Invoicing & Chargeback": 6.0, "FinOps Assessment": 1.5, "Automation, Tools & Services": 1.5, "Intersecting Disciplines": 1.5,
        },
        "scorecard_area_weights": {
            "CAP-001": 16.0, "CAP-002": 9.0, "CAP-003": 14.0, "CAP-004": 6.0,
            "CAP-005": 10.0, "CAP-006": 9.0, "CAP-007": 6.0, "CAP-008": 30.0,
        },
    },
    "cost_reduction_sprint": {
        "name": "Cost-Reduction Sprint (Optimization Focus)",
        "rationale": (
            "Short-horizon cost-recapture weighting concentrating 45% of composite score on "
            "Optimize Usage & Cost (Rate Optimization 15%, Usage Optimization 15%, Licensing & SaaS 7%)."
        ),
        "capability_weights": {
            "Data Ingestion": 4.0, "Allocation": 7.0, "Reporting & Analytics": 4.0, "Anomaly Management": 5.0,
            "Architecting & Workload Placement": 6.0, "Usage Optimization": 15.0, "Licensing & SaaS": 7.0, "Rate Optimization": 15.0, "Sustainability": 2.0,
            "Planning & Estimating": 4.0, "Forecasting": 6.0, "Budgeting": 4.0, "KPIs & Benchmarking": 2.0, "Unit Economics": 4.0,
            "Executive Strategy Alignment": 1.0, "FinOps Practice Operations": 4.0, "FinOps Education & Enablement": 1.5, "Governance, Policy & Risk": 3.0,
            "Invoicing & Chargeback": 2.0, "FinOps Assessment": 1.0, "Automation, Tools & Services": 1.5, "Intersecting Disciplines": 1.0,
        },
        "scorecard_area_weights": {
            "CAP-001": 12.0, "CAP-002": 8.0, "CAP-003": 12.0, "CAP-004": 8.0,
            "CAP-005": 20.0, "CAP-006": 18.0, "CAP-007": 7.0, "CAP-008": 15.0,
        },
    },
    "equal": {
        "name": "Equal Weighting (Unweighted Baseline)",
        "rationale": "Equal percentage weight across all 4 FinOps Foundation Domains (25% each) and equal capability shares.",
        "capability_weights": {
            cap: round(25.0 / len(caps), 2)
            for dom, caps in DOMAIN_TO_CAPABILITIES.items()
            for cap in caps
        },
        "scorecard_area_weights": {f"CAP-00{i}": 12.5 for i in range(1, 9)},
    },
}


def canonical_capability_lookup() -> Dict[str, str]:
    """Returns a case-insensitive lookup mapping any current canonical capability name
    (lowercased) or legacy 2024 alias (already lowercased in LEGACY_CAPABILITY_ALIASES)
    to its current canonical 2026 capability name."""
    lookup = {c.lower(): c for c in DEFAULT_CAPABILITY_WEIGHTS}
    lookup.update(LEGACY_CAPABILITY_ALIASES)
    return lookup


def _clean_weight_key(key: Any) -> str:
    """Strips whitespace and accidental surrounding single/double quotes from weight keys
    (e.g., `"'CAP-001'"` -> `"CAP-001"`)."""
    cleaned = str(key or "").strip()
    while len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def sanitize_capability_weights_block(block: Any) -> Any:
    """Returns a copy of a `capability_weights` dict with stray surrounding quotes
    stripped from keys in `scorecard_area_weights`, `capability_weights`, and
    `domain_weights` (e.g., `"'CAP-001'"` -> `"CAP-001"`)."""
    if not isinstance(block, dict):
        return block
    cleaned = dict(block)
    for sub_key in ("scorecard_area_weights", "capability_weights", "domain_weights"):
        sub = cleaned.get(sub_key)
        if isinstance(sub, dict):
            cleaned[sub_key] = {_clean_weight_key(k): v for k, v in sub.items()}
    return cleaned


def _normalize_weights_dict(raw: Dict[str, float]) -> Tuple[Dict[str, float], float]:
    """Normalizes a numeric weights dict to percentage values summing to 100.0%.
    Returns (normalized_dict, raw_sum)."""
    cleaned = {k: max(0.0, float(v)) for k, v in raw.items()}
    total = sum(cleaned.values())
    if total <= 0:
        n = max(1, len(cleaned))
        return {k: round(100.0 / n, 2) for k in cleaned}, 0.0
    norm = {k: round((v / total) * 100.0, 2) for k, v in cleaned.items()}
    # Correct rounding drift on the largest entry so display sum is cleanly 100.0
    drift = round(100.0 - sum(norm.values()), 2)
    if abs(drift) > 0 and norm:
        max_k = max(norm, key=lambda k: norm[k])
        norm[max_k] = round(norm[max_k] + drift, 2)
    return norm, round(total, 2)


def _apply_pinned_overrides(base: Dict[str, float], overrides: Dict[str, float]) -> Dict[str, float]:
    """Applies `overrides` as FIXED percentages against `base` (whose values
    are expected to already sum to ~100.0%), redistributing the remainder
    proportionally across the un-overridden entries so the result still
    sums to 100.0% with every override landing exactly on its requested
    value.

    CONFIRMED AS A REAL BUG: callers used to merge an override directly
    into the same pool that got globally renormalized afterward (e.g.
    `cap_raw[canon] = fval` followed by `_normalize_weights_dict(cap_raw)`),
    which divides the override itself by the new, larger raw total --
    requesting 25% on a capability that previously had 9% (raising the
    pool's raw sum from 100 to 116) actually landed at 25/116*100 = 21.57%,
    not 25%. Pinning the override and redistributing only the remainder
    among the OTHER entries keeps the requested value exact.
    """
    overridden = {k: max(0.0, float(v)) for k, v in overrides.items() if k in base}
    if not overridden:
        norm, _ = _normalize_weights_dict(base)
        return norm
    overridden_total = sum(overridden.values())
    remaining_keys = [k for k in base if k not in overridden]

    if overridden_total >= 100.0 or not remaining_keys:
        # Degenerate: the override(s) alone already consume the full 100%
        # (or there is nothing left to redistribute into) -- scale the
        # overrides down proportionally to fit and zero out the rest.
        scale = 100.0 / overridden_total if overridden_total > 0 else 0.0
        result = {k: round(v * scale, 2) for k, v in overridden.items()}
        for k in remaining_keys:
            result[k] = 0.0
        return result

    remainder_target = 100.0 - overridden_total
    remainder_raw_sum = sum(base[k] for k in remaining_keys)
    result = {k: round(v, 2) for k, v in overridden.items()}
    if remainder_raw_sum > 0:
        for k in remaining_keys:
            result[k] = round((base[k] / remainder_raw_sum) * remainder_target, 2)
    else:
        share = remainder_target / len(remaining_keys)
        for k in remaining_keys:
            result[k] = round(share, 2)

    # Correct rounding drift on the largest un-overridden entry (never an
    # overridden one -- those must stay exactly at the requested value).
    drift = round(100.0 - sum(result.values()), 2)
    if abs(drift) > 0 and remaining_keys:
        max_k = max(remaining_keys, key=lambda k: result[k])
        result[max_k] = round(result[max_k] + drift, 2)
    return result


# CONFIRMED AS A REAL BUG: the "equal" preset's capability_weights literal
# above is built from `round(25.0 / len(caps), 2)` per capability, which
# sums to 99.96%, not the 100.0% every preset's own file-level comment
# ("each sums to 100.0%") promises. It self-heals today only because every
# real consumer passes it through resolve_weights()'s own normalization
# before display/use -- fixing it at the source here removes that latent
# trap for any future direct reader of WEIGHTING_PRESETS.
WEIGHTING_PRESETS["equal"]["capability_weights"], _ = _normalize_weights_dict(
    WEIGHTING_PRESETS["equal"]["capability_weights"]
)


def default_capability_weights_block() -> Dict[str, Any]:
    """Returns a fresh copy of the default capability_weights JSON block."""
    dom_weights = {
        dom: round(sum(DEFAULT_CAPABILITY_WEIGHTS[c] for c in caps), 1)
        for dom, caps in DOMAIN_TO_CAPABILITIES.items()
    }
    return {
        "weighting_method": "percentage_normalized",
        "preset": "enterprise_default",
        "is_custom": False,
        "rationale": WEIGHTING_PRESETS["enterprise_default"]["rationale"],
        "domain_weights": dom_weights,
        "capability_weights": dict(DEFAULT_CAPABILITY_WEIGHTS),
        "scorecard_area_weights": dict(DEFAULT_SCORECARD_AREA_WEIGHTS),
    }


def resolve_weights(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolves normalized percentage weights (summing to 100%) from `finops_data.json`.

    Gracefully handles:
    - Missing `capability_weights` block (falls back to enterprise defaults)
    - Partial overrides (e.g., user edited 2 capability weights -> keeps remaining defaults and normalizes)
    - Domain-only overrides (scales capabilities inside each domain proportionally to match domain weight)
    - Non-100% manual sums (auto-normalizes effective weights while reporting `configured_total`)
    """
    raw_block = (data or {}).get("capability_weights")
    if not isinstance(raw_block, dict) or not raw_block:
        base = default_capability_weights_block()
        base["configured_total"] = 100.0
        base["scorecard_configured_total"] = 100.0
        return base

    preset_name = str(raw_block.get("preset") or "enterprise_default")
    preset_def = WEIGHTING_PRESETS.get(preset_name, WEIGHTING_PRESETS["enterprise_default"])

    # 1. Start from preset capability weights and apply any explicit per-capability overrides.
    # CONFIRMED AS A REAL BUG: this used to write overrides directly into
    # cap_raw and let the single global _normalize_weights_dict call below
    # renormalize everything together, diluting the requested override --
    # see _apply_pinned_overrides's own docstring. Overrides are now pinned
    # and the remainder is redistributed among the un-overridden capabilities
    # BEFORE normalization, so the global normalize below is a no-op on an
    # already-100%-summing dict (kept for rounding-drift safety only).
    cap_raw = dict(preset_def["capability_weights"])
    explicit_caps = raw_block.get("capability_weights")
    cap_overrides_present = isinstance(explicit_caps, dict) and len(explicit_caps) > 0
    if cap_overrides_present:
        # Case-insensitive matching against canonical 2026 names + legacy 2024 aliases
        canon_lookup = canonical_capability_lookup()
        cap_overrides: Dict[str, float] = {}
        for k, v in explicit_caps.items():
            if v is None:
                continue
            try:
                fval = max(0.0, float(v))
            except (TypeError, ValueError):
                continue
            canon = canon_lookup.get(_clean_weight_key(k).lower())
            if canon:
                cap_overrides[canon] = fval
        if cap_overrides:
            cap_raw = _apply_pinned_overrides(cap_raw, cap_overrides)

    # 2. If domain_weights were explicitly set AND no individual capability overrides contradict them,
    #    pin the requested domain(s) and redistribute the remainder across the OTHER domains
    #    proportionally (same pinning discipline as step 1), then scale each domain's own
    #    capabilities proportionally to hit that domain's resolved target.
    explicit_doms = raw_block.get("domain_weights")
    if isinstance(explicit_doms, dict) and explicit_doms and not cap_overrides_present:
        cleaned_doms = {_clean_weight_key(k): v for k, v in explicit_doms.items()}
        dom_overrides: Dict[str, float] = {}
        for dom_key in DOMAIN_TO_CAPABILITIES:
            if dom_key in cleaned_doms and cleaned_doms[dom_key] is not None:
                try:
                    dom_overrides[dom_key] = max(0.0, float(cleaned_doms[dom_key]))
                except (TypeError, ValueError):
                    continue
        if dom_overrides:
            preset_dom_sums = {
                dom: sum(cap_raw[c] for c in caps) for dom, caps in DOMAIN_TO_CAPABILITIES.items()
            }
            dom_targets = _apply_pinned_overrides(preset_dom_sums, dom_overrides)
            for dom_key, caps in DOMAIN_TO_CAPABILITIES.items():
                target_dom_w = dom_targets[dom_key]
                cur_sum = sum(cap_raw[c] for c in caps)
                if cur_sum > 0:
                    for c in caps:
                        cap_raw[c] = (cap_raw[c] / cur_sum) * target_dom_w
                elif caps:
                    for c in caps:
                        cap_raw[c] = target_dom_w / len(caps)

    cap_norm, cap_raw_total = _normalize_weights_dict(cap_raw)
    dom_norm = {
        dom: round(sum(cap_norm[c] for c in caps), 1)
        for dom, caps in DOMAIN_TO_CAPABILITIES.items()
    }
    # Fix domain rounding drift to 100.0
    dom_drift = round(100.0 - sum(dom_norm.values()), 1)
    if abs(dom_drift) > 0 and dom_norm:
        max_d = max(dom_norm, key=lambda d: dom_norm[d])
        dom_norm[max_d] = round(dom_norm[max_d] + dom_drift, 1)

    # 3. Resolve 8 scorecard area weights
    sc_raw = dict(preset_def["scorecard_area_weights"])
    explicit_sc = raw_block.get("scorecard_area_weights")
    if isinstance(explicit_sc, dict) and explicit_sc:
        for k, v in explicit_sc.items():
            clean_k = _clean_weight_key(k).upper()
            if clean_k in sc_raw and v is not None:
                try:
                    sc_raw[clean_k] = max(0.0, float(v))
                except (TypeError, ValueError):
                    continue
    else:
        # Derive scorecard area weights consistently from capability weights
        sc_raw = {
            "CAP-001": cap_norm["Allocation"] + cap_norm["Reporting & Analytics"],
            "CAP-002": cap_norm["Data Ingestion"] + cap_norm["Anomaly Management"],
            "CAP-003": cap_norm["Planning & Estimating"] + cap_norm["Forecasting"] + cap_norm["Budgeting"],
            "CAP-004": cap_norm["KPIs & Benchmarking"] + cap_norm["Unit Economics"],
            "CAP-005": cap_norm["Rate Optimization"] + cap_norm["Licensing & SaaS"],
            "CAP-006": cap_norm["Usage Optimization"] + cap_norm["Sustainability"],
            "CAP-007": cap_norm["Architecting & Workload Placement"],
            "CAP-008": sum(cap_norm[c] for c in DOMAIN_TO_CAPABILITIES["manage_finops_practice"]),
        }
    sc_norm, sc_raw_total = _normalize_weights_dict(sc_raw)

    # CONFIRMED AS A REAL BUG: this compared against the hardcoded
    # enterprise_default weights regardless of which preset is actually
    # active, so every named preset other than enterprise_default (whose
    # weights differ from the default by construction) was always
    # reported as "custom" even with zero manual edits on top of it.
    # Compare against the ACTIVE preset's own normalized weights instead.
    preset_cap_norm, _ = _normalize_weights_dict(dict(preset_def["capability_weights"]))
    is_custom = bool(raw_block.get("is_custom")) or any(
        abs(cap_norm[c] - preset_cap_norm.get(c, 0.0)) > 0.15 for c in cap_norm
    )
    rationale = str(raw_block.get("rationale") or "").strip()
    if not rationale:
        if is_custom:
            rationale = (
                "Custom percentage weighting configured for this assessment (auto-normalized to 100%) "
                "to emphasize the organization's highest-priority FinOps capability areas."
            )
        else:
            rationale = WEIGHTING_PRESETS["enterprise_default"]["rationale"]

    return {
        "weighting_method": str(raw_block.get("weighting_method") or "percentage_normalized"),
        "preset": preset_name,
        "is_custom": is_custom,
        "rationale": rationale,
        "domain_weights": dom_norm,
        "capability_weights": cap_norm,
        "scorecard_area_weights": sc_norm,
        "configured_total": cap_raw_total,
        "scorecard_configured_total": sc_raw_total,
    }


def compute_weighted_average(pairs: List[Tuple[float, float]]) -> Optional[float]:
    """Computes weighted average from list of (value, weight) tuples, safely ignoring <=0 weights."""
    valid = [(v, w) for v, w in pairs if w > 0]
    if not valid:
        if not pairs:
            return None
        return round(sum(v for v, _ in pairs) / len(pairs), 2)
    w_sum = sum(w for _, w in valid)
    return round(sum(v * w for v, w in valid) / w_sum, 2)


def apply_weight_updates(
    data: Dict[str, Any],
    capability_updates: Optional[Dict[str, float]] = None,
    domain_updates: Optional[Dict[str, float]] = None,
    scorecard_updates: Optional[Dict[str, float]] = None,
    preset: Optional[str] = None,
    rationale: Optional[str] = None,
) -> Dict[str, Any]:
    """Applies weighting changes to `data['capability_weights']`, normalizes to 100.0%,
    and returns the resolved normalized weighting block."""
    if preset and preset in WEIGHTING_PRESETS:
        p = WEIGHTING_PRESETS[preset]
        data["capability_weights"] = {
            "weighting_method": "percentage_normalized",
            "preset": preset,
            # CONFIRMED AS A REAL BUG: selecting a named preset verbatim
            # (with zero manual edits) is not "custom" -- this used to mark
            # every non-"enterprise_default" preset as custom regardless,
            # mislabeling e.g. a cleanly-applied "equal" preset in report
            # banners as manually tailored.
            "is_custom": False,
            "rationale": rationale or p["rationale"],
            "capability_weights": dict(p["capability_weights"]),
            "scorecard_area_weights": dict(p["scorecard_area_weights"]),
        }
        resolved = resolve_weights(data)
        data["capability_weights"] = {
            "weighting_method": resolved["weighting_method"],
            "preset": resolved["preset"],
            "is_custom": resolved["is_custom"],
            "rationale": resolved["rationale"],
            "domain_weights": resolved["domain_weights"],
            "capability_weights": resolved["capability_weights"],
            "scorecard_area_weights": resolved["scorecard_area_weights"],
        }
        return resolved

    current = resolve_weights(data)
    cap_w = dict(current["capability_weights"])
    sc_w = dict(current["scorecard_area_weights"])
    dom_w = dict(current["domain_weights"])

    canon_cap = canonical_capability_lookup()

    # CONFIRMED AS A REAL BUG: both branches below used to overwrite the
    # requested key directly into the already-100%-summing current weights
    # and then renormalize the WHOLE dict (including the just-set value),
    # diluting the requested percentage -- see _apply_pinned_overrides's
    # own docstring for the exact failure mode. Both now pin the request
    # and redistribute only the remainder across the other entries.
    if domain_updates:
        dom_overrides = {
            d_key: max(0.0, float(val))
            for d_key, val in domain_updates.items()
            if d_key in DOMAIN_TO_CAPABILITIES and val is not None
        }
        if dom_overrides:
            dom_norm = _apply_pinned_overrides(dom_w, dom_overrides)
            for d_key, caps in DOMAIN_TO_CAPABILITIES.items():
                cur_d_sum = sum(cap_w[c] for c in caps)
                target_d = dom_norm[d_key]
                for c in caps:
                    cap_w[c] = (cap_w[c] / cur_d_sum) * target_d if cur_d_sum > 0 else target_d / len(caps)

    if capability_updates:
        cap_overrides = {}
        for k, val in capability_updates.items():
            if val is None:
                continue
            canon = canon_cap.get(str(k).strip().lower())
            if canon:
                cap_overrides[canon] = max(0.0, float(val))
        if cap_overrides:
            cap_w = _apply_pinned_overrides(cap_w, cap_overrides)

    if scorecard_updates:
        for k, val in scorecard_updates.items():
            clean_k = _clean_weight_key(k).upper()
            if clean_k in sc_w and val is not None:
                sc_w[clean_k] = max(0.0, float(val))

    # Persist into data and normalize cleanly
    block: Dict[str, Any] = {
        "weighting_method": "percentage_normalized",
        "preset": "custom",
        "is_custom": True,
        "rationale": rationale or (
            "Custom percentage weighting configured via FinOps Consultant / Scorecard "
            "(auto-normalized to 100%) to align maturity scoring with organizational priorities."
        ),
        "capability_weights": cap_w,
    }
    if scorecard_updates:
        block["scorecard_area_weights"] = sc_w

    data["capability_weights"] = block
    resolved = resolve_weights(data)
    data["capability_weights"] = {
        "weighting_method": resolved["weighting_method"],
        "preset": resolved["preset"],
        "is_custom": resolved["is_custom"],
        "rationale": resolved["rationale"],
        "domain_weights": resolved["domain_weights"],
        "capability_weights": resolved["capability_weights"],
        "scorecard_area_weights": resolved["scorecard_area_weights"],
    }
    return resolved


def format_domain_weights_note(resolved_weights: Dict[str, Any]) -> str:
    """Returns a concise single-line weighting disclosure suitable for PPT banners & Word notes."""
    dw = resolved_weights.get("domain_weights") or {}
    tag = "Custom" if resolved_weights.get("is_custom") else "Default"
    return (
        f"Weighted Composite Scoring ({tag}, Normalized 100%): "
        f"Optimize {dw.get('optimize_usage_and_cost', 30.0):.0f}% | "
        f"Understand {dw.get('understand_usage_and_cost', 25.0):.0f}% | "
        f"Business Value {dw.get('quantify_business_value', 25.0):.0f}% | "
        f"FinOps Practice {dw.get('manage_finops_practice', 20.0):.0f}%"
    )
