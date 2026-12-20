"""What-if assumption overrides shared by the FinOps and ITSM maturity simulations."""

import math
from typing import Any, Dict, List, Mapping, Optional, Tuple


def resolve_assumptions(
    defaults: Mapping[str, float], overrides: Optional[Mapping[str, Any]]
) -> Tuple[Dict[str, float], Dict[str, float], List[str]]:
    """Merges `overrides` into `defaults` and returns `(effective, overridden, problems)`.

    None means "not supplied". Anything unknown, non-numeric or outside 0-100 is reported
    rather than ignored, so a scenario never silently runs on the default value.
    """
    if overrides is not None and not isinstance(overrides, Mapping):
        return dict(defaults), {}, ["assumptions must be an object of name/percentage pairs"]
    overridden: Dict[str, float] = {}
    problems: List[str] = []
    for name, raw in (overrides or {}).items():
        if raw is None:
            continue
        if name not in defaults:
            problems.append(f"'{name}' is not a supported assumption")
            continue
        try:
            value = float(str(raw).strip().rstrip("%")) if not isinstance(raw, bool) else math.nan
        except ValueError:
            value = math.nan
        if not 0.0 <= value <= 100.0:
            problems.append(f"'{name}' must be a percentage from 0 to 100 (got {raw!r})")
            continue
        overridden[name] = value
    return {**defaults, **overridden}, overridden, problems


def invalid_assumptions_result(problems: List[str], defaults: Mapping[str, float]) -> Dict[str, Any]:
    return {
        "status": "ERROR",
        "error": f"Cannot run what-if simulation: {'; '.join(problems)}.",
        "supported_assumptions": dict(defaults),
    }
