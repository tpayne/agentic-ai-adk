"""Natural-language metric parsing shared by the FinOps and ITSM maturity assessments.

A consultant typing "coverage went from 60% to 75%" means 75, "$18.5M" is one
number rather than two clauses, and "the target FCR is 80%" is not an observed
value. Each of those has to be right, because the result is written straight into
the saved assessment.
"""

import re
from typing import Any, Iterable, List, Optional

# Sentence punctuation only: a "." or "," between two digits belongs to the number.
_CLAUSE_SPLIT_RE = re.compile(r"(?<!\d)[.,]+|[.,]+(?!\d)|[;\n]+|\b(?:and|then)\b", re.IGNORECASE)
_WEIGHT_RE = re.compile(r"\bweight(?:s|ed|ing)?\b", re.IGNORECASE)

_NUM = r"\d+(?:\.\d+)?"
_MONEY = r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s*(?:billion|million|thousand|bn|mn|[kmb])\b)?"
_TRANSITION = r"\s*(?:(?:up|down)\s+)?(?:to|->|→)\s*"
_TARGET_BEFORE_RE = re.compile(
    r"\b(?:target|goal|benchmark)\s+(?:(?:for|of|is)\s+)?(?:(?:our|the|a)\s+)?$", re.IGNORECASE
)
_TARGET_AFTER_RE = re.compile(r"\s+(?:target|goal|benchmark)\b", re.IGNORECASE)


def metric_clauses(text: str) -> str:
    """Returns `text` as "; "-joined clauses, without those that set scoring weights."""
    clauses = (c.strip() for c in _CLAUSE_SPLIT_RE.split(text or "") if c)
    return "; ".join(c for c in clauses if c and not _WEIGHT_RE.search(c))


def _search_value(
    label: str, value: str, unit: str, filler: str, text: str, not_after: Optional[str]
) -> Optional[str]:
    pattern = re.compile(
        rf"\b(?P<label>{label}){filler}"
        rf"(?:(?:{value})\s*(?:{unit})?{_TRANSITION}(?P<new>{value})\s*{unit}|(?P<only>{value})\s*{unit})",
        re.IGNORECASE,
    )
    pos = 0
    while True:
        m = pattern.search(text, pos)
        if not m:
            return None
        before = text[:m.start()]
        is_target = _TARGET_BEFORE_RE.search(before) or _TARGET_AFTER_RE.match(text, m.end("label"))
        is_other_metric = not_after and re.search(rf"\b(?:{not_after})\s+$", before, re.IGNORECASE)
        if not is_target and not is_other_metric:
            return m.group("new") or m.group("only")
        pos = m.end("label")


def find_metric(label: str, text: str, unit: str = "%", not_after: Optional[str] = None) -> Optional[str]:
    """Finds the current value stated for `label` (a regex), e.g. "75" in "from 60% to 75%".

    Stated targets, goals and benchmarks are ignored. `not_after` is a regex of words that,
    directly before the label, make it a different metric ("CPU" utilization).
    """
    return _search_value(label, _NUM, unit, r"[\s\w]*?", text, not_after)


def leading_value(label: str, text: str, unit: str = "%") -> Optional["re.Match[str]"]:
    """A value written in front of its own label: "78% MFA coverage" in "64% patch SLA, 78% MFA coverage and 65% PAM".

    Group 1 is the number. Only a phrase that starts with the number counts, so that a label never takes the value of the phrase before it."""
    pattern = re.compile(rf"\W*(?:(?:about|around|roughly|approximately|only|just|now|currently|we|our|a|an|the|with|have|has)\s+)*({_NUM})\s*-?\s*(?:{unit})(?![a-z])[^%]*?\b(?:{label})(?P<rest>[^%]*)$", re.IGNORECASE)
    for clause in _CLAUSE_SPLIT_RE.split(re.sub(r"(\d),(\d)", r"\1\2", text or "")):
        m = pattern.match(clause or "")
        if m and not re.search(r"\b(?:target|goal|benchmark|of\s+the\s+time)\b", clause, re.IGNORECASE):
            return m
    return None


def find_money(label: str, text: str) -> Optional[str]:
    """Finds the current dollar amount stated for `label`, keeping its magnitude suffix."""
    found = _search_value(label, _MONEY, "", r"[\s\w:]*?", text, None)
    if found is None:
        return None
    found = re.sub(r"\s*bn$", "B", found.strip(), flags=re.IGNORECASE)
    return re.sub(r"\s*mn$", "M", found, flags=re.IGNORECASE)


def latest_value(m: "re.Match[str]", unit: str = "%") -> float:
    """The number captured by `m`, or the one it changed to ("40% to 78%" gives 78)."""
    follow = re.compile(rf"{_TRANSITION}({_NUM})\s*{unit}", re.IGNORECASE).match(m.string, m.end())
    return float(follow.group(1) if follow else m.group(1))


def next_record_id(records: Iterable[Any], prefix: str) -> str:
    """Next free `PREFIX-NN` id. Counting rows instead would reuse an id after a deletion."""
    numbers: List[int] = [0]
    for rec in records:
        m = re.fullmatch(rf"{re.escape(prefix)}-(\d+)", str(rec.get("id") or "").strip(), re.IGNORECASE) if isinstance(rec, dict) else None
        if m:
            numbers.append(int(m.group(1)))
    return f"{prefix}-{max(numbers) + 1:02d}"
