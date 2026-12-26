"""Parsing of captured KPI values, money and incident counts for cybersecurity maturity assessments."""

from __future__ import annotations

import math
import re
from typing import Any, Optional

from .spec import CYBER_OPERATIONAL_KPI_BENCHMARKS

_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
_EVIDENCE_WORDS = r"(?:observed|actual|telemetry|csv|empirical|scan)"
TIME_UNIT = r"(?:minutes?|mins?|min|hours?|hrs?|hr|h|days?|d|weeks?|wks?|m)\b"
_HOURS_PER_UNIT = {"m": 1 / 60, "h": 1.0, "d": 24.0, "w": 168.0}
_STATED_TARGET_RE = re.compile(
    rf"\b(?:target|goal|benchmark|objective)\b(?:\s+(?:is|of|was|for))?\s*[:=]?\s*(?:<=?|>=?|≤|≥)?\s*{_NUMBER}\s*(?:%|{TIME_UNIT})?",
    re.IGNORECASE,
)


def to_hours(value: float, unit: Optional[str]) -> float:
    """Converts `value` to hours; a missing unit means the value is already in hours."""
    return round(value * _HOURS_PER_UNIT.get((unit or "h").strip().lower()[:1], 1.0), 2)


def parse_numeric_kpi(val: Any, unit: str = "") -> Optional[float]:
    """The current value stated in a KPI answer. With `unit="hrs"`, minutes, days and weeks become hours."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else None
    s = str(val).strip()
    if not s:
        return None

    # "target 99%, current 80%" means 80. A stated target only counts when it is the sole number.
    without_target = _STATED_TARGET_RE.sub(" ", s)
    if re.search(r"\d", without_target):
        s = without_target

    m = None
    if re.search(rf"\b{_EVIDENCE_WORDS}\b", s, re.IGNORECASE):
        m = re.search(
            rf"({_NUMBER})\s*(?:%|({TIME_UNIT}))?\s*\(\s*{_EVIDENCE_WORDS}", s, re.IGNORECASE
        ) or re.search(rf"\b{_EVIDENCE_WORDS}[^0-9]{{0,24}}({_NUMBER})\s*(?:%|({TIME_UNIT}))?", s, re.IGNORECASE)
    if m is None and unit == "%" and not re.search(rf"\bfrom\s+{_NUMBER}\s*%?\s*(?:to|->|→)", s, re.IGNORECASE):
        # "Patched within 14 days about 60% of the time" is 60. A length of time or "7 of 10" is not a percentage.
        m = re.search(rf"((?<!\d)-?{_NUMBER})\s*(?:%|per\s?cent\b)()", s, re.IGNORECASE)
        if m is None:
            s = re.sub(rf"{_NUMBER}[\s-]*{TIME_UNIT}|{_NUMBER}\s*(?:times\s+)?(?:out\s+)?of\s+(?:the\s+)?{_NUMBER}", " ", s, flags=re.IGNORECASE)
    if m is None:
        m = re.search(
            rf"\bfrom\s+{_NUMBER}\s*(?:%|{TIME_UNIT})?\s*(?:to|->|→)\s*({_NUMBER})\s*(?:%|({TIME_UNIT}))?", s, re.IGNORECASE
        ) or re.search(rf"((?<!\d)-?{_NUMBER})\s*(?:%|({TIME_UNIT}))?", s, re.IGNORECASE)
    if m is None:
        return None
    value = float(m.group(1).replace(",", ""))
    if not math.isfinite(value):
        return None
    return to_hours(value, m.group(2)) if unit == "hrs" else value


def parse_kpi_value(field: str, val: Any) -> Optional[float]:
    """`parse_numeric_kpi` in the unit the named operational KPI is measured in."""
    return parse_numeric_kpi(val, unit=str((CYBER_OPERATIONAL_KPI_BENCHMARKS.get(field) or {}).get("unit") or ""))


def kpi_range_issue(field: str, val: Any) -> Optional[str]:
    """Why a captured KPI value cannot be right (a percentage above 100, a negative time), or None."""
    meta = CYBER_OPERATIONAL_KPI_BENCHMARKS.get(field)
    num = parse_kpi_value(field, val) if meta else None
    if num is None:
        return None
    if meta["unit"] == "%" and not 0.0 <= num <= 100.0:
        return f"operational KPI {field} is {val!r}, which is not a percentage from 0 to 100"
    if num < 0:
        return f"operational KPI {field} is {val!r}, which cannot be negative"
    return None


_MAGNITUDES = {"b": 1_000_000_000.0, "m": 1_000_000.0, "t": 1_000.0, "k": 1_000.0}
_MAGNITUDE = r"(?:\s*(billion|bn|b|million|mn|mm|m|thousand|k)\b)?"
_AMOUNT = r"(\d[\d,]*(?:\.\d+)?)"
_CURRENCY = r"(?:US\$|USD\s*|\$|€|£|EUR\s*|GBP\s*)"
_RANGE_SEP = r"\s*(?:-|–|—|to)\s*"


def _amount(number: str, magnitude: Optional[str]) -> float:
    return float(number.replace(",", "")) * _MAGNITUDES.get((magnitude or "")[:1].lower(), 1.0)


def parse_money_to_usd(val: Any) -> Optional[float]:
    """The amount stated in `val`; the midpoint when it states a range such as "$4M - $6M"."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) and float(val) >= 0 else None
    s = str(val).strip()
    # An amount with a currency sign beats a bare number, so "FY2026 budget: $3M" is 3M.
    m = re.search(rf"{_CURRENCY}\s*{_AMOUNT}{_MAGNITUDE}(?:{_RANGE_SEP}{_CURRENCY}?\s*{_AMOUNT}{_MAGNITUDE})?", s, re.IGNORECASE)
    if m is None:
        # Then a number with a magnitude, then any plain number that is neither a percentage nor a year.
        m = re.search(rf"(?<![\w.]){_AMOUNT}\s*(billion|bn|b|million|mn|mm|m|thousand|k)\b", s, re.IGNORECASE)
        if m:
            return round(_amount(m.group(1), m.group(2)), 2)
        for m in re.finditer(rf"(?<![\w.]){_AMOUNT}(?!\s*%)(?![\d.,]*\d)", s):
            if not (re.fullmatch(r"(?:19|20)\d\d", m.group(1)) and m.group(1) != s):
                return round(_amount(m.group(1), None), 2)
        return None
    low = _amount(m.group(1), m.group(2))
    if m.group(3) is None:
        return round(low, 2)
    high = _amount(m.group(3), m.group(4))
    if m.group(2) is None and m.group(4) and low < high:
        low = _amount(m.group(1), m.group(4))  # "$4-6M"
    return round((low + high) / 2, 2) if high >= low else round(low, 2)


def parse_incident_count(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return int(round(val)) if math.isfinite(float(val)) and float(val) > 0 else None
    # A period ("12 months", "FY2026") is not a count.
    s = re.sub(r"\b\d+[\s-]*(?:months?|mos?|years?|yrs?|days?|weeks?|quarters?)\b|\bFY\s*\d+\b", " ", str(val), flags=re.IGNORECASE)
    s = re.sub(r"\b(?:in|during|for|since)\s+(?:19|20)\d\d\b|\b(?:19|20)\d\d\s*:", " ", s, flags=re.IGNORECASE)
    m = re.search(rf"{_AMOUNT}(?:\s*(k|thousand|m|million)\b)?", s, re.IGNORECASE)
    if not m:
        return None
    num = _amount(m.group(1), m.group(2))
    return int(round(num)) if num > 0 else None
