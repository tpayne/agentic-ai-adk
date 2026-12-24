"""Resolves the names people use for domains/functions and practices/categories.

Matching is by whole name, code, ID or alias. Substring matching is not safe here: "DE" is
inside "Identify", and "Risk Management" is inside "Third-Party Risk Management".
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .spec import CyberFrameworkSpec, PracticeSpec

_GENERIC_WORDS_RE = re.compile(r"^(?:the|our|all)\s+|\s+(?:domains?|functions?|categor(?:y|ies)|objectives?|areas?)$")


def norm(text: Any) -> str:
    """Lower-cased words joined by single spaces, with "&" read as "and"."""
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower().replace("&", " and ")).strip()


def _strip_generic(text: str) -> str:
    return _GENERIC_WORDS_RE.sub("", text).strip()


def _domain_names(spec: CyberFrameworkSpec) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for d in spec.domains:
        for label in (d.key, d.code, d.display_name, d.short_name, re.sub(r"\s*\([^)]*\)", "", d.short_name)):
            out.setdefault(norm(label), d.key)
    return out


def _item_names(spec: CyberFrameworkSpec) -> Dict[str, PracticeSpec]:
    out: Dict[str, PracticeSpec] = {}
    for p in spec.practices:
        for label in (p.id, p.name, p.short_name):
            out[norm(label)] = p
    for p in spec.practices:
        for alias in p.aliases:
            out.setdefault(norm(alias), p)
    return out


def item_ids_in(spec: CyberFrameworkSpec, text: Any) -> List[str]:
    """IDs such as "GV.SC" or "ACCESS-2" written in `text`, including sub-IDs such as "PR.AA-01"."""
    s = str(text or "")
    return [
        p.id for p in spec.practices
        if re.search(rf"(?<![A-Za-z0-9.\-]){re.escape(p.id)}(?:-\d+)?[a-z]?(?![A-Za-z0-9]|-\d)", s, re.IGNORECASE)
    ]


def find_item(spec: CyberFrameworkSpec, raw: Any) -> Optional[PracticeSpec]:
    """The practice/category meant by `raw`, or None when nothing or more than one fits."""
    names = _item_names(spec)
    text = _strip_generic(norm(raw))
    if not text:
        return None
    if text in names:
        return names[text]
    ids = item_ids_in(spec, raw)
    if ids:
        return spec.practice_by_id[ids[0]] if len(ids) == 1 else None
    if len(text) < 4 or norm(raw) in _domain_names(spec):
        return None  # "Threat and Vulnerability Management" is a domain, not its Vulnerability Management item
    padded = f" {text} "
    for hits in (
        {p.id for label, p in names.items() if f" {label} ".startswith(padded)},
        {p.id for label, p in names.items() if padded in f" {label} "},
        {p.id for label, p in names.items() if " " in label and f" {label} " in padded},
    ):
        if len(hits) == 1:
            return spec.practice_by_id[hits.pop()]
    return None


def find_domain(spec: CyberFrameworkSpec, raw: Any) -> Optional[str]:
    """The key of the domain/function meant by `raw`, e.g. "RISK", "Risk Management" or "Protect (PR)"."""
    names = _domain_names(spec)
    text = norm(raw)
    for candidate in (text, _strip_generic(text), norm(re.sub(r"\([^)]*\)", " ", str(raw or "")))):
        if candidate in names:
            return names[candidate]
    for inner in re.findall(r"\(([^)]*)\)", str(raw or "")):
        if norm(inner) in names:
            return names[norm(inner)]
    m = re.match(r"\s*([A-Za-z][A-Za-z-]*)\s*(?:—|–|:|\s-\s)", str(raw or ""))
    return names.get(norm(m.group(1))) if m else None


def resolve_areas(spec: CyberFrameworkSpec, terms: Optional[Iterable[Any]]) -> Tuple[Set[str], Set[str], List[str]]:
    """Splits `terms` into domain keys, practice/category IDs, and the terms that match neither."""
    domains: Set[str] = set()
    items: Set[str] = set()
    unresolved: List[str] = []
    for term in terms or ():
        if not norm(term):
            continue
        d_key = find_domain(spec, term)
        if d_key:
            domains.add(d_key)
            continue
        item = find_item(spec, term)
        if item:
            items.add(item.id)
        else:
            unresolved.append(str(term).strip())
    return domains, items, unresolved


def record_area(spec: CyberFrameworkSpec, rec: Dict[str, Any]) -> Tuple[Optional[str], Set[str]]:
    """The (domain key, practice/category IDs) a finding, recommendation, risk or dimension row is about."""
    items: Set[str] = set()
    for key in (spec.item_name_field, "practice", "category", "practice_id", "category_id"):
        item = find_item(spec, rec.get(key)) if rec.get(key) else None
        if item:
            items.add(item.id)
    if not items:
        items.update(item_ids_in(spec, rec.get("title")))
    for key in ("domain_key", "domain", "function", "area"):
        d_key = find_domain(spec, rec.get(key)) if rec.get(key) else None
        if d_key:
            return d_key, items
    parents = {spec.practice_by_id[i].domain_key for i in items}
    return (parents.pop() if len(parents) == 1 else None), items


def step_item_ids(spec: CyberFrameworkSpec, step: Dict[str, Any]) -> List[str]:
    """Categories an interview step covers when it covers only part of its function, e.g. GV.SC."""
    return item_ids_in(spec, step.get("area_label"))
