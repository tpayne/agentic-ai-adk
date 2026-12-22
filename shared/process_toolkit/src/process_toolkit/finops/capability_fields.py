"""Maps capability ratings onto the field and capability names the assessment uses.

CONFIRMED AS A REAL PRODUCTION BUG: chat updates saved ratings as
``{"capability": "Cloud Rate Optimization", "score": 1.2, "details": "..."}``. Everything
downstream reads ``current_score`` / ``current_situation`` and the 22 framework names, so
the ratings were silently left out of the score, coverage, report and deck.

Loading and rendering use ``with_standard_capability_fields``, which maps what it can and
never fails. Saving also rejects what cannot be mapped. Values only move between names:
no score or text is ever filled in.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Set, Tuple

from .taxonomy import CAPABILITY_BY_ID, FINOPS_CAPABILITIES, CapabilitySpec
from .validation import has_captured_value

# Each rating group: score field, Crawl/Walk/Run field, other names seen for either.
_RATING_GROUPS: Tuple[Tuple[str, Optional[str], Tuple[str, ...]], ...] = (
    ("current_score", "current_maturity", (
        "score", "maturity_score", "current_maturity_score", "rating", "current_rating",
        "maturity", "maturity_level", "current_level",
    )),
    ("target_score", "target_maturity", (
        "target", "target_maturity_score", "target_rating", "target_maturity_level", "target_level",
    )),
    ("industry_benchmark", None, ("benchmark", "benchmark_score")),
)
_TEXT_ALIASES: Dict[str, Tuple[str, ...]] = {
    "current_situation": ("details", "detail", "observation", "current_state", "description"),
    "recommendation": ("recommendations",),
}
# The rating scale is 1-5. Files saved earlier may hold 0-1, so those still load; a chat
# update below 1 is refused (see _upsert_finops_capabilities).
_LABELS = {"crawl": "Crawl", "walk": "Walk", "run": "Run"}
_NOT_APPLICABLE = ("n/a", "na", "not applicable")
_IDENTITY_KEYS = ("id", "capability", "name", "domain", "assessed")


class FinOpsCapabilityError(ValueError):
    """Capability rows that cannot be matched to the framework or read as a rating."""

    def __init__(self, issues: List[str]):
        self.issues = list(issues)
        super().__init__("; ".join(self.issues))


def _norm(text: Any) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower().replace("&", " and ")).split())


@lru_cache(maxsize=1)
def _name_index() -> Dict[str, Set[str]]:
    """Every name the report recognises for a capability -> the capability ids it may mean."""
    # Imported here because finops_charts imports this package.
    from ..docgen.finops_charts import FINOPS_FRAMEWORK_DOMAINS

    index: Dict[str, Set[str]] = {}
    for spec in FINOPS_CAPABILITIES:
        for name in (spec.former_name, *spec.legacy_aliases):
            index.setdefault(_norm(name), set()).add(spec.id)
    for domain in FINOPS_FRAMEWORK_DOMAINS:
        for cap in domain["capabilities"]:
            for alias in cap["aliases"]:
                index.setdefault(_norm(alias), set()).add(cap["id"])
    # An official name always means that capability, whatever else lists it as an alias.
    index.update({_norm(spec.name): {spec.id} for spec in FINOPS_CAPABILITIES})
    return index


def match_capability_name(name: Any) -> Optional[CapabilitySpec]:
    """The framework capability ``name`` means, or None if it is unknown or ambiguous."""
    text = re.sub(r"^\s*\d\.\d\s+", "", str(name or ""))
    key = _norm(text)
    if not key:
        return CAPABILITY_BY_ID.get(str(name or "").strip())
    if str(name).strip() in CAPABILITY_BY_ID:
        return CAPABILITY_BY_ID[str(name).strip()]
    ids = _name_index().get(key)
    if ids is None:
        # "Cloud Rate Optimization" -> "Rate Optimization". A lone generic word such as
        # "strategy" must be the official name, or "Cloud Strategy" would match too.
        stripped = re.sub(r"^(?:(?:cloud|finops) )+", "", key)
        if stripped != key:
            official = {_norm(spec.name) for spec in FINOPS_CAPABILITIES}
            if " " in stripped or stripped in official:
                ids = _name_index().get(stripped)
    return CAPABILITY_BY_ID[next(iter(ids))] if ids and len(ids) == 1 else None


def is_questionnaire_row(row: Any) -> bool:
    """Excel question rows share ``capabilities`` and have their own ``score``: one answer,
    not a capability rating."""
    return isinstance(row, dict) and ("target_field" in row or "metric_raw" in row)


def has_current_rating(row: Any) -> bool:
    return isinstance(row, dict) and any(
        has_captured_value(row.get(k)) for k in ("current_score", "current_maturity", "assessor_override_maturity")
    )


def _match_row(row: Dict[str, Any]) -> Tuple[Optional[CapabilitySpec], Optional[str]]:
    name = str(row.get("capability") or row.get("name") or "").strip()
    by_name = match_capability_name(name)
    by_id = CAPABILITY_BY_ID.get(str(row.get("id") or "").strip())
    if by_name and by_id and by_name.id != by_id.id:
        return None, f"id {by_id.id} is '{by_id.name}' but the row is named '{name}'. Correct one of them"
    spec = by_name or by_id
    if spec:
        return spec, None
    label = name or str(row.get("id") or "").strip()
    return None, (
        (f"'{label}' does not match one FinOps Framework capability" if label else "a row names no capability")
        + ". Use one of: " + "; ".join(s.name for s in FINOPS_CAPABILITIES)
    )


def _as_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def standardize_capability_row(row: Any) -> Tuple[Any, Optional[CapabilitySpec], List[str]]:
    """``(row, capability, problems)``. With a problem the row comes back unchanged."""
    if not isinstance(row, dict):
        return row, None, ["each capability must be an object naming the capability and its rating"]
    if is_questionnaire_row(row):
        return row, None, []
    spec, problem = _match_row(row)
    if spec is None:
        return row, None, [str(problem)]

    out = dict(row)
    out.pop("name", None)
    out["capability"] = spec.name
    problems: List[str] = []

    for score_field, label_field, aliases in _RATING_GROUPS:
        score = out.get(score_field)
        if has_captured_value(score):
            number = _as_number(score)
            if number is None or not 0.0 <= number <= 5.0:
                problems.append(f"{spec.name}: {score_field} is '{score}', which is not a score from 1 to 5")
                continue
            out[score_field] = number
        for alias in aliases:
            value = out.get(alias)
            if not has_captured_value(value) or str(value).strip().lower() in _NOT_APPLICABLE:
                continue
            number = _as_number(value)
            label = _LABELS.get(str(value).strip().lower()) if label_field else None
            if label:
                field, mapped = str(label_field), label
            elif number is not None and 0.0 <= number <= 5.0:
                field, mapped = score_field, number
            else:
                expected = "a score from 1 to 5" + (" or Crawl, Walk or Run" if label_field else "")
                problems.append(f"{spec.name}: {alias} is '{value}', which is not {expected}")
                continue
            existing = out.get(field)
            if has_captured_value(existing) and existing != mapped and _as_number(existing) != mapped:
                problems.append(f"{spec.name}: {field} is '{existing}' but {alias} is '{value}'. Send one value")
                continue
            if not has_captured_value(existing):
                out[field] = mapped
            del out[alias]

    for field, text_aliases in _TEXT_ALIASES.items():
        for alias in text_aliases:
            value = out.get(alias)
            if isinstance(value, str) and has_captured_value(value) and not has_captured_value(out.get(field)):
                out[field] = out.pop(alias)

    return (row, spec, problems) if problems else (out, spec, [])


def with_standard_capability_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    """Copy of ``data`` whose capability ratings use the standard names. Rows that cannot
    be mapped are left exactly as saved, as is a row for a capability already rated
    under its official name."""
    rows = data.get("capabilities") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        return data
    official = {
        str(r.get("capability") or r.get("name") or "").strip().lower(): i
        for i, r in enumerate(rows) if has_current_rating(r)
    }
    out: List[Any] = []
    for i, row in enumerate(rows):
        new_row, spec, _ = standardize_capability_row(row)
        rated_at = official.get(spec.name.lower()) if spec else None
        out.append(row if rated_at is not None and rated_at != i else new_row)
    return {**data, "capabilities": out}


def prepare_capabilities_for_save(
    data: Dict[str, Any], saved: Optional[Dict[str, Any]] = None
) -> Tuple[Dict[str, Any], List[str]]:
    """Standardizes capability rows and lists every row that would be left out of the
    report. Rows already in ``saved`` are not reported again, so an old file with a bad
    row still accepts unrelated updates."""
    out = with_standard_capability_fields(data)
    if out is data:
        return data, []
    saved_rows = [
        r for r in (with_standard_capability_fields(saved or {}).get("capabilities") or []) if isinstance(r, dict)
    ]
    saved_repeats = _capabilities_rated_twice(saved_rows)

    issues: List[str] = []
    for row in out["capabilities"]:
        if row in saved_rows or (isinstance(row, dict) and (
            row.get("assessed") is False
            or not has_captured_value({k: v for k, v in row.items() if k not in _IDENTITY_KEYS})
        )):
            continue
        issues.extend(standardize_capability_row(row)[2])
    for name in _capabilities_rated_twice(out["capabilities"]):
        if name not in saved_repeats:
            issues.append(f"{name} is rated more than once with different values. Send one rating")
    return out, [f"capabilities: {issue}" for issue in dict.fromkeys(issues)]


def _capabilities_rated_twice(rows: List[Any]) -> List[str]:
    """Capabilities with more than one row whose current ratings differ."""
    ratings: Dict[str, List[Any]] = {}
    for row in rows:
        new_row, spec, problems = standardize_capability_row(row)
        if spec and not problems and has_current_rating(new_row) and new_row.get("assessed") is not False:
            rating = (new_row.get("current_score"), new_row.get("current_maturity"))
            if rating not in ratings.setdefault(spec.name, []):
                ratings[spec.name].append(rating)
    return [name for name, found in ratings.items() if len(found) > 1]
