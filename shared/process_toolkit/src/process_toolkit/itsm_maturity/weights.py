"""Configurable Percentage Weighting Model for Vendor-Neutral ITSM Maturity Assessments.

Mirrors the FinOps percentage-normalized weighting model:
- All 20 canonical ITSM practices carry percentage weights summing to 100.0%.
- All 4 domains automatically roll up from their constituent practices.
- All 8 Scorecard areas (SMM-001..SMM-008) normalize to 100.0%.
- Supports industry presets (`enterprise_default`, `regulated_banking`,
  `high_velocity_devops`, `equal`) and custom per-practice/domain/scorecard overrides.
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .taxonomy import (
    DEFAULT_PRACTICE_WEIGHTS,
    DEFAULT_SCORECARD_AREA_WEIGHTS,
    DOMAIN_DISPLAY_NAMES,
    DOMAIN_TO_PRACTICES,
    ITSM_SCORECARD_AREAS,
    PRACTICE_ALIASES,
    SCORECARD_AREA_LABELS,
    _EQUAL_SCORECARD_AREA_WEIGHT,
    canonical_practice_lookup,
)


def _normalize_weights(raw: Mapping[str, float], keys: List[str]) -> Dict[str, float]:
    """Normalizes non-negative weights across `keys` so they sum to exactly 100.0."""
    cleaned: Dict[str, float] = {}
    for k in keys:
        try:
            v = float(raw.get(k, 0.0))
        except (TypeError, ValueError):
            v = 0.0
        if not math.isfinite(v):
            v = 0.0
        cleaned[k] = max(0.0, v)

    total = sum(cleaned.values())
    if total <= 0.0:
        eq = round(100.0 / len(keys), 2) if keys else 0.0
        out = {k: eq for k in keys}
        if keys:
            diff = round(100.0 - sum(out.values()), 2)
            out[keys[0]] = round(out[keys[0]] + diff, 2)
        return out

    out = {k: round((cleaned[k] / total) * 100.0, 2) for k in keys}
    diff = round(100.0 - sum(out.values()), 2)
    if abs(diff) > 0.0 and keys:
        max_k = max(keys, key=lambda x: out[x])
        out[max_k] = round(out[max_k] + diff, 2)
    return out


def _rollup_domain_weights(practice_weights: Mapping[str, float]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for d_key, practices in DOMAIN_TO_PRACTICES.items():
        out[d_key] = round(sum(float(practice_weights.get(p, 0.0)) for p in practices), 2)
    return out


def _rollup_scorecard_weights(practice_weights: Mapping[str, float]) -> Dict[str, float]:
    raw: Dict[str, float] = {}
    for area in ITSM_SCORECARD_AREAS:
        raw[area.id] = sum(float(practice_weights.get(p, 0.0)) for p in area.practice_names)
    return _normalize_weights(raw, list(DEFAULT_SCORECARD_AREA_WEIGHTS.keys()))


def _make_preset(
    name: str,
    rationale: str,
    practice_weights: Dict[str, float],
    scorecard_weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    norm_p = _normalize_weights(practice_weights, list(DEFAULT_PRACTICE_WEIGHTS.keys()))
    norm_d = _rollup_domain_weights(norm_p)
    norm_s = (
        _normalize_weights(scorecard_weights, list(DEFAULT_SCORECARD_AREA_WEIGHTS.keys()))
        if scorecard_weights
        else _rollup_scorecard_weights(norm_p)
    )
    return {
        "preset": name,
        "rationale": rationale,
        "practice_weights": norm_p,
        "domain_weights": norm_d,
        "scorecard_area_weights": norm_s,
    }


WEIGHTING_PRESETS: Dict[str, Dict[str, Any]] = {
    "enterprise_default": _make_preset(
        "enterprise_default",
        "Balanced enterprise IT Service Management weighting prioritizing operational stability (Service Operations 30%), change & CMDB discipline (Transition 25%), resilience & SLAs (Assurance 25%), and strategic value (Governance 20%).",
        DEFAULT_PRACTICE_WEIGHTS,
        DEFAULT_SCORECARD_AREA_WEIGHTS,
    ),
    "regulated_banking": _make_preset(
        "regulated_banking",
        "Regulated financial services / public-sector weighting emphasizing Change Enablement, Service Continuity & DR, GRC & Audit, CMDB accuracy, and Security & Access Operations.",
        {
            "Service Strategy & Portfolio Governance": 4.0,
            "Service Catalog & Demand Management": 4.0,
            "Service Financial & Value Management": 3.0,
            "Governance, Risk & Compliance (GRC)": 7.0,
            "Organizational Change & Continual Improvement": 3.0,
            "Service Desk & Omnichannel Experience": 5.0,
            "Incident Management & Major Incident Response": 8.0,
            "Problem Management & Root-Cause Elimination": 6.0,
            "Request Fulfillment & Self-Service Automation": 3.0,
            "Monitoring, Event Management & AIOps": 4.0,
            "Change Enablement & Risk Governance": 10.0,
            "Release & Deployment Management": 4.0,
            "Service Configuration & CMDB / CSDM": 7.0,
            "IT Asset Management (ITAM / HAM / SAM)": 4.0,
            "Knowledge Management & Shift-Left Deflection": 2.0,
            "Service Level & Experience Management (SLA / XLA)": 5.0,
            "Availability, Capacity & Performance Management": 5.0,
            "Service Continuity & Disaster Recovery": 7.0,
            "Supplier, SIAM & Vendor Ecosystem Management": 4.0,
            "Information Security & Access Operations": 5.0,
        },
    ),
    "high_velocity_devops": _make_preset(
        "high_velocity_devops",
        "High-velocity digital & SRE-aligned weighting prioritizing AIOps event correlation, automated Change Enablement, Release & Deployment pipelines, Self-Service automation, and Availability/SLO engineering.",
        {
            "Service Strategy & Portfolio Governance": 4.0,
            "Service Catalog & Demand Management": 4.0,
            "Service Financial & Value Management": 3.0,
            "Governance, Risk & Compliance (GRC)": 2.0,
            "Organizational Change & Continual Improvement": 4.0,
            "Service Desk & Omnichannel Experience": 5.0,
            "Incident Management & Major Incident Response": 8.0,
            "Problem Management & Root-Cause Elimination": 6.0,
            "Request Fulfillment & Self-Service Automation": 7.0,
            "Monitoring, Event Management & AIOps": 7.0,
            "Change Enablement & Risk Governance": 9.0,
            "Release & Deployment Management": 8.0,
            "Service Configuration & CMDB / CSDM": 5.0,
            "IT Asset Management (ITAM / HAM / SAM)": 2.0,
            "Knowledge Management & Shift-Left Deflection": 5.0,
            "Service Level & Experience Management (SLA / XLA)": 6.0,
            "Availability, Capacity & Performance Management": 6.0,
            "Service Continuity & Disaster Recovery": 4.0,
            "Supplier, SIAM & Vendor Ecosystem Management": 2.0,
            "Information Security & Access Operations": 3.0,
        },
    ),
    "equal": _make_preset(
        "equal",
        "Equal unweighted baseline giving every one of the 20 ITSM practices an identical 5.0% share.",
        {p: 5.0 for p in DEFAULT_PRACTICE_WEIGHTS},
        {k: _EQUAL_SCORECARD_AREA_WEIGHT for k in DEFAULT_SCORECARD_AREA_WEIGHTS},
    ),
}


def default_practice_weights_block(preset: str = "enterprise_default") -> Dict[str, Any]:
    """Returns a fresh normalized `practice_weights` JSON block for the requested preset."""
    p = WEIGHTING_PRESETS.get(preset, WEIGHTING_PRESETS["enterprise_default"])
    return {
        "weighting_method": "percentage_normalized",
        "preset": p["preset"],
        "is_custom": False,
        "is_scorecard_custom": False,
        "rationale": p["rationale"],
        "domain_weights": copy.deepcopy(p["domain_weights"]),
        "practice_weights": copy.deepcopy(p["practice_weights"]),
        "scorecard_area_weights": copy.deepcopy(p["scorecard_area_weights"]),
    }


def resolve_weights(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Resolves active percentage weights from `data['practice_weights']`, normalizing safely to 100.0%."""
    raw_block = (data or {}).get("practice_weights") if isinstance(data, dict) else None
    if not isinstance(raw_block, dict) or not raw_block:
        return default_practice_weights_block("enterprise_default")

    preset_name = str(raw_block.get("preset") or "enterprise_default").strip().lower()
    base = default_practice_weights_block(preset_name if preset_name in WEIGHTING_PRESETS else "enterprise_default")

    lookup = canonical_practice_lookup()
    raw_pw = raw_block.get("practice_weights")
    if isinstance(raw_pw, dict) and raw_pw:
        merged_pw = dict(base["practice_weights"])
        for k, v in raw_pw.items():
            canon = lookup.get(str(k).strip().lower())
            if canon:
                try:
                    merged_pw[canon] = max(0.0, float(v))
                except (TypeError, ValueError):
                    pass
        base["practice_weights"] = _normalize_weights(merged_pw, list(DEFAULT_PRACTICE_WEIGHTS.keys()))
        base["domain_weights"] = _rollup_domain_weights(base["practice_weights"])
        base["scorecard_area_weights"] = _rollup_scorecard_weights(base["practice_weights"])

    raw_sc = raw_block.get("scorecard_area_weights")
    if isinstance(raw_sc, dict) and raw_sc and raw_block.get("is_scorecard_custom"):
        # Only re-layer a previously PINNED scorecard override on top of the fresh
        # practice-weight rollup above; otherwise scorecard_area_weights is just a
        # derived value and should track whatever practice_weights currently says.
        merged_sc = dict(base["scorecard_area_weights"])
        for k, v in raw_sc.items():
            if k in DEFAULT_SCORECARD_AREA_WEIGHTS:
                try:
                    merged_sc[k] = max(0.0, float(v))
                except (TypeError, ValueError):
                    pass
        base["scorecard_area_weights"] = _normalize_weights(merged_sc, list(DEFAULT_SCORECARD_AREA_WEIGHTS.keys()))

    if raw_block.get("rationale"):
        base["rationale"] = str(raw_block["rationale"])
    if "is_custom" in raw_block:
        base["is_custom"] = bool(raw_block["is_custom"])
    if "is_scorecard_custom" in raw_block:
        base["is_scorecard_custom"] = bool(raw_block["is_scorecard_custom"])
    if preset_name:
        base["preset"] = preset_name
    return base


def compute_weighted_average(pairs: List[Tuple[float, float]]) -> Optional[float]:
    """Computes weighted average of `(score, weight)` pairs, returning None if no valid pairs."""
    valid: List[Tuple[float, float]] = []
    for s, w in pairs:
        if s is None or isinstance(s, bool):
            continue
        try:
            sf = float(s)
            wf = float(w)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(sf) or not math.isfinite(wf):
            continue
        valid.append((sf, max(0.0, wf)))
    if not valid:
        return None
    w_sum = sum(w for _, w in valid)
    if w_sum <= 0.0:
        return round(sum(s for s, _ in valid) / len(valid), 2)
    return round(sum(s * w for s, w in valid) / w_sum, 2)


def apply_weight_updates(
    data: Dict[str, Any],
    *,
    preset: Optional[str] = None,
    practice_updates: Optional[Mapping[str, float]] = None,
    domain_updates: Optional[Mapping[str, float]] = None,
    scorecard_updates: Optional[Mapping[str, float]] = None,
    rationale: Optional[str] = None,
) -> Dict[str, Any]:
    """Applies preset or custom percentage weight updates to `data['practice_weights']`."""
    if preset and preset in WEIGHTING_PRESETS:
        current = default_practice_weights_block(preset)
    else:
        current = resolve_weights(data)

    modified = False
    lookup = canonical_practice_lookup()

    if domain_updates:
        pw = dict(current["practice_weights"])
        for dom_key, target_dom_w in domain_updates.items():
            if dom_key not in DOMAIN_TO_PRACTICES:
                continue
            practices = DOMAIN_TO_PRACTICES[dom_key]
            cur_dom_sum = sum(pw.get(p, 0.0) for p in practices)
            try:
                t_w = float(target_dom_w)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(t_w):
                continue
            t_w = max(0.0, t_w)
            if cur_dom_sum > 0:
                scale = t_w / cur_dom_sum
                for p in practices:
                    pw[p] = round(pw[p] * scale, 4)
            else:
                share = t_w / len(practices)
                for p in practices:
                    pw[p] = round(share, 4)
            modified = True
        current["practice_weights"] = _normalize_weights(pw, list(DEFAULT_PRACTICE_WEIGHTS.keys()))
        current["domain_weights"] = _rollup_domain_weights(current["practice_weights"])
        # Don't clobber a previously PINNED scorecard override with a fresh rollup --
        # CONFIRMED AS A REAL BUG: this used to unconditionally overwrite
        # scorecard_area_weights here, so a custom scorecard override set in an
        # earlier call was silently wiped the next time only domain/practice
        # weights were touched.
        if not current.get("is_scorecard_custom"):
            current["scorecard_area_weights"] = _rollup_scorecard_weights(current["practice_weights"])

    if practice_updates:
        pw = dict(current["practice_weights"])
        for k, v in practice_updates.items():
            canon = lookup.get(str(k).strip().lower())
            if canon:
                try:
                    vf = float(v)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(vf):
                    continue
                pw[canon] = max(0.0, vf)
                modified = True
        current["practice_weights"] = _normalize_weights(pw, list(DEFAULT_PRACTICE_WEIGHTS.keys()))
        current["domain_weights"] = _rollup_domain_weights(current["practice_weights"])
        if not current.get("is_scorecard_custom"):
            current["scorecard_area_weights"] = _rollup_scorecard_weights(current["practice_weights"])

    if scorecard_updates:
        sc = dict(current["scorecard_area_weights"])
        for k, v in scorecard_updates.items():
            if k in DEFAULT_SCORECARD_AREA_WEIGHTS:
                try:
                    vf = float(v)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(vf):
                    continue
                sc[k] = max(0.0, vf)
                modified = True
        current["scorecard_area_weights"] = _normalize_weights(sc, list(DEFAULT_SCORECARD_AREA_WEIGHTS.keys()))
        current["is_scorecard_custom"] = True

    if modified:
        current["is_custom"] = True
        # Any applied override -- even layered on top of a named preset in the
        # same call -- means the result is no longer that preset's pure
        # defaults. CONFIRMED AS A REAL BUG: this used to only relabel as
        # "custom" when no preset was given, so e.g. "use regulated banking
        # weighting and set Incident Management to 10%" left current["preset"]
        # claiming "regulated_banking" even though the weights were hand-tuned.
        current["preset"] = "custom"
    if rationale:
        current["rationale"] = str(rationale)

    data["practice_weights"] = current
    return current


def format_domain_weights_note(weights: Dict[str, Any]) -> str:
    """Formats a concise human-readable disclosure string of active domain percentage weights."""
    dw = weights.get("domain_weights") or {}
    preset = str(weights.get("preset") or "enterprise_default").replace("_", " ").title()
    parts = [
        f"{DOMAIN_DISPLAY_NAMES[k]} {float(dw.get(k, 0.0)):.0f}%"
        for k in DOMAIN_DISPLAY_NAMES
    ]
    return f"Percentage-weighted ({preset}): " + ", ".join(parts)
