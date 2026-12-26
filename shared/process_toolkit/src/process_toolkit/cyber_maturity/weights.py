"""Configurable Percentage Weighting Model for Cybersecurity Maturity Frameworks."""

from __future__ import annotations

import copy
import math
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .areas import find_item
from .spec import CyberFrameworkSpec


def normalize_weights(raw: Mapping[str, float], keys: List[str]) -> Dict[str, float]:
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


def rollup_domain_weights(spec: CyberFrameworkSpec, practice_weights: Mapping[str, float]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for d_key, practices in spec.domain_to_practices.items():
        out[d_key] = round(sum(float(practice_weights.get(p, 0.0)) for p in practices), 2)
    return out


def rollup_scorecard_weights(spec: CyberFrameworkSpec, practice_weights: Mapping[str, float]) -> Dict[str, float]:
    raw: Dict[str, float] = {}
    for area in spec.scorecard_areas:
        raw[area.id] = sum(float(practice_weights.get(p, 0.0)) for p in area.practice_names)
    return normalize_weights(raw, list(spec.default_scorecard_area_weights.keys()))


def make_preset(
    spec_domains_to_practices: Mapping[str, List[str]],
    scorecard_areas: Tuple[Any, ...],
    default_practice_keys: List[str],
    default_scorecard_keys: List[str],
    name: str,
    rationale: str,
    practice_weights: Dict[str, float],
    scorecard_weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    norm_p = normalize_weights(practice_weights, default_practice_keys)
    norm_d = {
        d_key: round(sum(float(norm_p.get(p, 0.0)) for p in practices), 2)
        for d_key, practices in spec_domains_to_practices.items()
    }
    if scorecard_weights:
        norm_s = normalize_weights(scorecard_weights, default_scorecard_keys)
    else:
        raw_s = {a.id: sum(float(norm_p.get(p, 0.0)) for p in a.practice_names) for a in scorecard_areas}
        norm_s = normalize_weights(raw_s, default_scorecard_keys)
    return {
        "preset": name,
        "rationale": rationale,
        "practice_weights": norm_p,
        "domain_weights": norm_d,
        "scorecard_area_weights": norm_s,
    }


def canonical_practice_lookup(spec: CyberFrameworkSpec, raw_name: str) -> Optional[str]:
    """The canonical practice/category name for a name, ID or alias; None when unknown or ambiguous."""
    item = find_item(spec, raw_name)
    return item.name if item else None


def preset_key(spec: CyberFrameworkSpec, preset: Any) -> Optional[str]:
    """The canonical weighting preset for a name or alias, or None when there is no such preset."""
    key = re.sub(r"[\s-]+", "_", str(preset or "").strip().lower())
    key = spec.preset_aliases.get(key, key)
    return key if key in spec.weighting_presets else None


def _rescale_around(weights: Dict[str, float], fixed: Dict[str, float]) -> Dict[str, float]:
    """Holds `fixed` weights at their stated value and shares the rest of 100% among the others."""
    others = [k for k in weights if k not in fixed]
    room = 100.0 - sum(fixed.values())
    rest = sum(weights[k] for k in others)
    if not others or room < 0:
        return {**weights, **fixed}  # nothing left to adjust: the caller normalizes the whole set
    share = {k: round(weights[k] * room / rest if rest > 0 else room / len(others), 2) for k in others}
    largest = max(others, key=lambda k: share[k])
    share[largest] = round(share[largest] + room - sum(share.values()), 2)  # rounding must not move a stated weight
    return {**share, **fixed}


def compute_weighted_average(pairs: List[Tuple[float, float]]) -> Optional[float]:
    valid = [(float(val), float(w)) for val, w in pairs if val is not None and w is not None and float(w) > 0]
    if not valid:
        return None
    tot_w = sum(w for _, w in valid)
    if tot_w <= 0:
        return None
    return round(sum(v * w for v, w in valid) / tot_w, 2)


def resolve_weights(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Resolves active practice, domain, and scorecard weights normalized to 100.0%."""
    default_preset = spec.weighting_presets["enterprise_default"]
    raw_cfg = (data or {}).get(spec.weights_key) if isinstance(data, dict) else None
    if not isinstance(raw_cfg, dict) or not raw_cfg:
        return {
            "preset": "enterprise_default",
            "is_custom": False,
            "weighting_method": "weighted",
            "rationale": default_preset["rationale"],
            "practice_weights": copy.deepcopy(default_preset["practice_weights"]),
            "domain_weights": copy.deepcopy(default_preset["domain_weights"]),
            "scorecard_area_weights": copy.deepcopy(default_preset["scorecard_area_weights"]),
        }

    base = spec.weighting_presets.get(preset_key(spec, raw_cfg.get("preset")) or "", default_preset)
    actual_preset = base["preset"]

    p_weights = copy.deepcopy(base["practice_weights"])
    is_custom = bool(raw_cfg.get("is_custom", False))

    raw_pw = raw_cfg.get("practice_weights") or raw_cfg.get("category_weights")
    if isinstance(raw_pw, dict) and raw_pw:
        for k, v in raw_pw.items():
            canon = canonical_practice_lookup(spec, k)
            if canon:
                try:
                    fv = float(v)
                    if math.isfinite(fv) and fv >= 0:
                        if abs(p_weights.get(canon, 0.0) - fv) > 0.05:
                            is_custom = True
                        p_weights[canon] = fv
                except (TypeError, ValueError):
                    pass

    norm_p = normalize_weights(p_weights, list(spec.default_practice_weights.keys()))
    norm_d = rollup_domain_weights(spec, norm_p)

    raw_sc = raw_cfg.get("scorecard_area_weights")
    if isinstance(raw_sc, dict) and raw_sc:
        sc_copy = copy.deepcopy(base["scorecard_area_weights"])
        for k, v in raw_sc.items():
            if k in sc_copy:
                try:
                    fv = float(v)
                    if math.isfinite(fv) and fv >= 0:
                        sc_copy[k] = fv
                except (TypeError, ValueError):
                    pass
        norm_s = normalize_weights(sc_copy, list(spec.default_scorecard_area_weights.keys()))
    else:
        norm_s = rollup_scorecard_weights(spec, norm_p)

    return {
        "preset": actual_preset,
        "is_custom": is_custom,
        "weighting_method": "equal" if actual_preset == "equal" and not is_custom else "weighted",
        "rationale": str(raw_cfg.get("rationale") or base["rationale"]).strip(),
        "practice_weights": norm_p,
        "domain_weights": norm_d,
        "scorecard_area_weights": norm_s,
    }


def apply_weight_updates(
    spec: CyberFrameworkSpec,
    data: Dict[str, Any],
    *,
    preset: Optional[str] = None,
    domain_updates: Optional[Mapping[str, float]] = None,
    practice_updates: Optional[Mapping[str, float]] = None,
    scorecard_updates: Optional[Mapping[str, float]] = None,
    rationale: Optional[str] = None,
) -> Dict[str, Any]:
    """Applies preset and/or custom weight updates into `data[spec.weights_key]` normalized to 100.0%."""
    if preset:
        p_key = preset_key(spec, preset)
        if p_key is None:
            raise ValueError(f"Unknown weighting preset {preset!r}. Choose one of: {', '.join(spec.weighting_presets)}.")
        base = spec.weighting_presets[p_key]
        resolved = {
            "preset": base["preset"],
            "is_custom": False,
            "weighting_method": "equal" if base["preset"] == "equal" else "weighted",
            "rationale": rationale or base["rationale"],
            "practice_weights": copy.deepcopy(base["practice_weights"]),
            "domain_weights": copy.deepcopy(base["domain_weights"]),
            "scorecard_area_weights": copy.deepcopy(base["scorecard_area_weights"]),
        }
    else:
        resolved = resolve_weights(spec, data)
        if rationale:
            resolved["rationale"] = rationale

    p_weights = dict(resolved["practice_weights"])
    is_custom = bool(resolved["is_custom"])

    pinned: Dict[str, float] = {}
    for raw_k, val in (practice_updates or {}).items():
        canon = canonical_practice_lookup(spec, raw_k)
        if canon:
            pinned[canon] = max(0.0, float(val))
            if abs(p_weights.get(canon, 0.0) - pinned[canon]) > 0.05:
                is_custom = True

    fixed = dict(pinned)
    for d_key, target_pct in (domain_updates or {}).items():
        practices = spec.domain_to_practices.get(d_key)
        if not practices:
            continue
        free = [p for p in practices if p not in pinned]
        room = max(0.0, max(0.0, float(target_pct)) - sum(pinned.get(p, 0.0) for p in practices))
        current = sum(p_weights.get(p, 0.0) for p in free)
        for p in free:
            fixed[p] = round(p_weights.get(p, 0.0) * room / current if current > 0 else room / len(free), 2)
        if free:
            fixed[free[0]] = round(fixed[free[0]] + room - sum(fixed[p] for p in free), 2)
        is_custom = True
    if fixed:
        p_weights = _rescale_around(p_weights, fixed)

    norm_p = normalize_weights(p_weights, list(spec.default_practice_weights.keys()))
    norm_d = rollup_domain_weights(spec, norm_p)

    sc_weights = dict(resolved["scorecard_area_weights"])
    if scorecard_updates:
        for sc_id, val in scorecard_updates.items():
            if sc_id in sc_weights:
                sc_weights[sc_id] = max(0.0, float(val))
                is_custom = True
        norm_s = normalize_weights(sc_weights, list(spec.default_scorecard_area_weights.keys()))
    else:
        norm_s = rollup_scorecard_weights(spec, norm_p)

    result = {
        "preset": resolved["preset"],
        "is_custom": is_custom,
        "weighting_method": "equal" if resolved["preset"] == "equal" and not is_custom else "weighted",
        "rationale": resolved["rationale"],
        "practice_weights": norm_p,
        "domain_weights": norm_d,
        "scorecard_area_weights": norm_s,
    }
    data[spec.weights_key] = result
    return result


def resolve_industry_profile(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    weights = resolve_weights(spec, data)
    sector = str(((data or {}).get("document_metadata") or {}).get("industry_sector") or "").strip()
    return {
        "canonical_profile": weights["preset"],
        "industry_sector": sector or "General Enterprise",
        "weights": weights,
        "target_overrides": {},
    }


def format_domain_weights_note(spec: CyberFrameworkSpec, weights: Mapping[str, Any]) -> str:
    dom_w = weights.get("domain_weights") or {}
    parts = [f"{d.short_name}: {float(dom_w.get(d.key, 0.0)):.1f}%" for d in spec.domains if d.key in dom_w]
    preset_lbl = str(weights.get("preset") or "enterprise_default").replace("_", " ").title().replace(" Ot", " OT")
    return f"Weights ({preset_lbl}): " + ", ".join(parts)


# A sector only selects a preset when the text talks about weighting; "our cloud risk profile" does not.
_PRESET_NOUN = r"(?:weight(?:s|ing|ings|ed)?|presets?|unweighted|(?:weighting|industry|sector|scoring)\s+profile)\b"
_PRESET_VERB = r"\b(?:use|apply|adopt|select|choose|set|switch\s+to|change\s+to)\s+(?:the\s+|an?\s+)?"
_PRESET_WORDS = (
    ("critical_infrastructure_ot", r"critical[\s_-]+infra\w*(?:[\s_-]+ot)?|energy|utility|utilities|ot|ics|manufacturing"),
    ("regulated_banking", r"(?:regulated[\s_-]+)?(?:bank(?:ing)?|financial(?:[\s_-]+services)?)"),
    ("healthcare", r"healthcare|clinical|hipaa|hospital"),
    ("cloud_saas_digital", r"cloud[\s_-]+(?:native|saas(?:[\s_-]+digital)?)|cloud|saas|digital[\s_-]+native"),
    ("public_sector", r"public[\s_-]+sector|government|federal|defen[cs]e"),
    ("equal", r"equal(?:ly)?"),
    ("enterprise_default", r"default|reset|enterprise[\s_-]+default"),
)


def parse_weight_updates_from_text(spec: CyberFrameworkSpec, text: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "preset": None,
        "domain_updates": {},
        "practice_updates": {},
        "scorecard_updates": {},
    }
    if not text or not re.search(r"weight|preset|profile|equal|unweighted", text, re.IGNORECASE):
        return result

    # Only sentences about weighting count: "MFA is 80%" next to one is a KPI, not a weight.
    text = ". ".join(
        part for part in re.split(r"[;\n]+|\.(?!\d)", text)
        if re.search(r"weight|preset|profile|equal|unweighted", part, re.IGNORECASE)
    )

    for key, sector in _PRESET_WORDS:
        named = rf"\b(?:{sector})\b"
        if re.search(rf"{named}(?:[\s_-]+\w+){{0,2}}[\s_-]+{_PRESET_NOUN}|{_PRESET_NOUN}\s*(?::|=|to|for|as|using|with|is)?\s*(?:the\s+|an?\s+)?{named}|{_PRESET_VERB}{named}(?:[\s_-]+\w+){{0,2}}[\s_-]+profile", text, re.IGNORECASE):
            result["preset"] = key
            break

    if result["preset"] is None and re.search(r"\bunweighted\b", text, re.IGNORECASE):
        result["preset"] = "equal"

    for d in spec.domains:
        for label in (d.display_name, d.short_name, d.code):
            pat = rf"(?:weight\s+(?:of\s+|for\s+)?)?\b{re.escape(label)}\b(?:[\s\w]{{0,20}})?(?:weight|at|to|=|:)\s*(?:to\s+|at\s+)?(\d+(?:\.\d+)?)\s*%"
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                result["domain_updates"][d.key] = float(m.group(1))
                break

    for p in spec.practices:
        for alias in (p.name, p.short_name, p.id, *p.aliases):
            pat = rf"(?:weight\s+(?:of\s+|for\s+)?)?\b{re.escape(alias)}\b(?:\s+weight)?\s*(?:to|at|=|:|is)\s*(\d+(?:\.\d+)?)\s*%"
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                result["practice_updates"][p.name] = float(m.group(1))
                break

    for area in spec.scorecard_areas:
        pat = rf"\b{re.escape(area.id)}\b(?:\s+weight)?\s*(?:to|at|=|:|is)\s*(\d+(?:\.\d+)?)\s*%"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            result["scorecard_updates"][area.id] = float(m.group(1))

    if result["preset"] and any(result[k] for k in ("domain_updates", "practice_updates", "scorecard_updates")):
        # "Set the weight for OT asset inventory to 10%" names an item, not the OT preset.
        if not re.search(r"\b(?:weights|weightings?|presets?|profile)\b", text, re.IGNORECASE):
            result["preset"] = None

    return result
