"""Practice-by-practice self-evaluation, for frameworks that break their items into practices.

Responses use the four-point scale of the C2M2 self-evaluation. A practice counts as performed when it
is Fully or Largely Implemented, and levels are cumulative: MIL2 needs every MIL1 and MIL2 practice.
A missing response is never read as "Not Implemented"; it leaves the level open unless a practice at
a lower level already settles it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from .areas import find_item
from .spec import CyberFrameworkSpec, SubPracticeSpec

RESPONSES_KEY = "practice_responses"
RESPONSE_OPTIONS = ("Fully Implemented", "Largely Implemented", "Partially Implemented", "Not Implemented")
PERFORMED = RESPONSE_OPTIONS[:2]
SCORE_SOURCE = "practices"

_SHORT = {"fi": 0, "fully": 0, "li": 1, "largely": 1, "pi": 2, "partially": 2, "ni": 3}


def normalize_response(value: Any) -> Optional[str]:
    """The response option meant by "LI", "largely" or "Largely implemented"; None when it is not one."""
    text = re.sub(r"[^a-z]+", " ", str(value or "").lower()).strip()
    index = _SHORT.get(text)
    if index is not None:
        return RESPONSE_OPTIONS[index]
    return next((o for o in RESPONSE_OPTIONS if o.lower() == text), None)


def find_practice(spec: CyberFrameworkSpec, raw: Any) -> Optional[SubPracticeSpec]:
    key = re.sub(r"\s+", "", str(raw or "")).lower()
    return next((p for p in spec.sub_practices if p.id.lower() == key), None) if key else None


def _rows(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = data.get(RESPONSES_KEY)
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def captured_responses(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Practice ID -> its row, for every row with a usable response."""
    if not spec.sub_practices:
        return {}
    by_id = {p.id.lower(): p.id for p in spec.sub_practices}
    out: Dict[str, Dict[str, Any]] = {}
    for row in _rows(data):
        practice_id = by_id.get(str(row.get("id") or "").strip().lower())
        response = normalize_response(row.get("response"))
        if practice_id and response:
            out[practice_id] = {**row, "id": practice_id, "response": response}
    return out


def response_issues(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> List[str]:
    """Rows that name no practice or give no valid response."""
    issues: List[str] = []
    if not spec.sub_practices:
        return issues
    seen: Dict[str, str] = {}
    for row in _rows(data):
        practice = find_practice(spec, row.get("id"))
        if practice is None:
            issues.append(f"{RESPONSES_KEY}: {row.get('id')!r} is not a {spec.short_name} practice ID.")
            continue
        response = normalize_response(row.get("response"))
        if response is None:
            if str(row.get("response") or "").strip():
                issues.append(f"{RESPONSES_KEY} {practice.id}: {row.get('response')!r} is not one of {', '.join(RESPONSE_OPTIONS)}.")
        elif seen.setdefault(practice.id, response) != response:
            issues.append(f"{RESPONSES_KEY} {practice.id}: has two different responses.")
    return issues


def set_response(spec: CyberFrameworkSpec, data: Dict[str, Any], practice_id: str, response: Any, notes: str = "") -> None:
    """Records one response; an empty one removes it."""
    practice = find_practice(spec, practice_id)
    if practice is None:
        return
    old = next((r for r in _rows(data) if find_practice(spec, r.get("id")) == practice), {})
    kept = [r for r in _rows(data) if find_practice(spec, r.get("id")) != practice]
    value = normalize_response(response)
    if value:
        row = {**old, "id": practice.id, "response": value}
        if notes:
            row["notes"] = notes
        kept.append(row)
    order = {p.id: n for n, p in enumerate(spec.sub_practices)}
    data[RESPONSES_KEY] = sorted(kept, key=lambda r: order.get(str(r.get("id")), len(order)))


def _achieved_level(practices: Iterable[SubPracticeSpec], responses: Dict[str, Dict[str, Any]], top: int) -> Optional[int]:
    """The level reached, or None while missing responses leave it open."""
    practices = list(practices)
    for level in range(1, top + 1):
        at_level = [p for p in practices if p.level == level]
        answers = [responses[p.id]["response"] for p in at_level if p.id in responses]
        if any(a not in PERFORMED for a in answers):
            return level - 1
        if len(answers) < len(at_level):
            return None
    return top


def evaluate_practices(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Any]:
    """Levels, counts and open practices per item and per domain."""
    responses = captured_responses(spec, data)
    top = int(spec.score_max)
    items: Dict[str, Dict[str, Any]] = {}
    domains: Dict[str, Dict[str, Any]] = {}

    def _summary(practices: List[SubPracticeSpec], level: Optional[int]) -> Dict[str, Any]:
        answered = [p for p in practices if p.id in responses]
        return {
            "total": len(practices),
            "answered": len(answered),
            "performed": sum(responses[p.id]["response"] in PERFORMED for p in answered),
            "counts": {o: sum(responses[p.id]["response"] == o for p in answered) for o in RESPONSE_OPTIONS},
            "level": level,
            "level_label": spec.maturity_levels[level] if level is not None else "",
            # What stands between this result and the next level up.
            "gaps": [
                {"id": p.id, "level": p.level, "summary": p.summary, "response": responses[p.id]["response"], "notes": str(responses[p.id].get("notes") or "")}
                for p in answered
                if level is not None and p.level <= level + 1 and responses[p.id]["response"] not in PERFORMED
            ],
        }

    if not responses:
        return {"answered": 0, "total": len(spec.sub_practices), "items": items, "domains": domains}

    excluded = set((data.get("assessment_metadata") or {}).get("excluded_items") or [])
    for item in spec.practices:
        practices = [p for p in spec.sub_practices if p.item_id == item.id]
        if not any(p.id in responses for p in practices):
            continue
        level = _achieved_level(practices, responses, top)
        if level == 1 and not any(p.level == 1 for p in practices):
            # Nothing is asked at MIL1 here, so reaching it takes at least one performed practice.
            if not any(responses[p.id]["response"] in PERFORMED for p in practices if p.id in responses):
                level = 0 if all(p.id in responses for p in practices) else None
        items[item.id] = _summary(practices, level)
    for domain in spec.domains:
        ids = {p.id for p in spec.practices if p.domain_key == domain.key}
        practices = [p for p in spec.sub_practices if p.item_id in ids]
        if any(p.id in responses for p in practices):
            # A domain level covers all of its practices, so it stays open while part of the domain is out of scope.
            domains[domain.key] = _summary(practices, None if ids & excluded else _achieved_level(practices, responses, top))
    return {"answered": len(responses), "total": len(spec.sub_practices), "items": items, "domains": domains}


def apply_practice_ratings(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> None:
    """Writes the scores that follow from the responses into the item rows, in-place."""
    if not spec.sub_practices:
        return
    results = evaluate_practices(spec, data)["items"]
    rows = data.get(spec.items_key)
    if not isinstance(rows, list):
        if not results:
            return
        rows = data[spec.items_key] = []
    by_id: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        item = find_item(spec, row.get("id")) or find_item(spec, row.get(spec.item_name_field)) if isinstance(row, dict) else None
        if item:
            by_id.setdefault(item.id, row)
    excluded = set((data.get("assessment_metadata") or {}).get("excluded_items") or [])
    for item in spec.practices:
        row, result = by_id.get(item.id), results.get(item.id)
        level = result["level"] if result else None
        if level is None:
            if row and row.get("score_source") == SCORE_SOURCE:
                for key in ("score_source", "current_score", "current_maturity"):
                    row.pop(key, None)
            continue
        if item.id in excluded or (row and row.get("assessed") is False):
            continue
        if row is None:
            row = {"id": item.id, spec.item_name_field: item.name, "name": item.name, "domain": spec.domain_display_names.get(item.domain_key, "")}
            rows.append(row)
        row.update({"assessed": True, "current_score": float(level), "current_maturity": spec.maturity_levels[level], "score_source": SCORE_SOURCE})


def overridden_scores(spec: CyberFrameworkSpec, data: Dict[str, Any], stated: Dict[str, float]) -> List[str]:
    """Warnings for scores given for an item whose practice responses say otherwise."""
    results = evaluate_practices(spec, data)["items"] if stated and spec.sub_practices else {}
    return [
        f"{item_id}: the score {score:g} was not used, because its practice responses give {results[item_id]['level_label']}. Change those responses instead."
        for item_id, score in stated.items()
        if item_id in results and results[item_id]["level"] is not None and results[item_id]["level"] != score
    ]


def responses_from_text(spec: CyberFrameworkSpec, text: str) -> Dict[str, str]:
    """Responses stated as "ASSET-1a and ASSET-1b are largely implemented" or "ASSET-1c: PI"."""
    if not spec.sub_practices or not text:
        return {}
    one = "(?:" + "|".join(re.escape(p.id) for p in sorted(spec.practices, key=lambda p: -len(p.id))) + r")[a-z](?![A-Za-z0-9])"
    word = r"(?:(?:fully|largely|partially)(?:\s+implemented)?|not\s+implemented|FI|LI|PI|NI)\b"
    pattern = re.compile(
        rf"(?<![A-Za-z0-9-])((?:{one}(?:\s*(?:,|&|\band\b)\s*)*)+)\s*(?:is|are|was|were)?\s*(?:now|only)?\s*(?:[:=–-]|to\b|from\s+{word}\s+to\b)?\s*({word})",
        re.IGNORECASE,
    )
    out: Dict[str, str] = {}
    for m in pattern.finditer(text):
        response = normalize_response(m.group(2))
        for practice_id in re.findall(one, m.group(1), re.IGNORECASE):
            practice = find_practice(spec, practice_id)
            if practice and response:
                out[practice.id] = response
    return out


def practices_for_items(spec: CyberFrameworkSpec, data: Dict[str, Any], item_ids: Iterable[str]) -> List[Dict[str, Any]]:
    """The practices to ask about for these items, with any response already given."""
    wanted, responses = set(item_ids), captured_responses(spec, data)
    return [
        {"id": p.id, "level": spec.maturity_levels[p.level], "practice": p.summary, "response": (responses.get(p.id) or {}).get("response", "")}
        for p in spec.sub_practices if p.item_id in wanted
    ]
