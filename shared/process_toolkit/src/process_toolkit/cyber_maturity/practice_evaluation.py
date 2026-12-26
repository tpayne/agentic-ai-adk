"""Practice-by-practice self-evaluation, for frameworks that break their items into practices.

Responses use the four-point scale of the C2M2 self-evaluation. A practice counts as performed when it
is Fully or Largely Implemented.

- C2M2 levels are cumulative: MIL2 needs every MIL1 and MIL2 practice.
- NIST CSF 2.0 defines no rule for rating a category from its subcategories. This utility averages the
  responses once all of them are given: Not = 1, Partially = 2, Largely = 3 and Fully = 4.

A missing response is never read as "Not Implemented"; it leaves the rating open unless a C2M2 practice
at a lower level already settles it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from .areas import find_item
from .spec import CyberFrameworkSpec, SubPracticeSpec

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


def _rows(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = data.get(spec.responses_key)
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def captured_responses(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Practice ID -> its row, for every row with a usable response."""
    if not spec.sub_practices:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for row in _rows(spec, data):
        practice = find_practice(spec, row.get("id"))
        response = normalize_response(row.get("response"))
        if practice and response:
            out[practice.id] = {**row, "id": practice.id, "response": response}
    return out


def response_issues(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> List[str]:
    """Rows that name no practice or give no valid response."""
    issues: List[str] = []
    if not spec.sub_practices:
        return issues
    seen: Dict[str, str] = {}
    for row in _rows(spec, data):
        practice = find_practice(spec, row.get("id"))
        if practice is None:
            issues.append(f"{spec.responses_key}: {row.get('id')!r} is not a {spec.short_name} {spec.sub_practice_label.lower()} ID.")
            continue
        response = normalize_response(row.get("response"))
        if response is None:
            if str(row.get("response") or "").strip():
                issues.append(f"{spec.responses_key} {practice.id}: {row.get('response')!r} is not one of {', '.join(RESPONSE_OPTIONS)}.")
        elif seen.setdefault(practice.id, response) != response:
            issues.append(f"{spec.responses_key} {practice.id}: has two different responses.")
    return issues


def set_response(spec: CyberFrameworkSpec, data: Dict[str, Any], practice_id: str, response: Any, notes: Optional[str] = None) -> None:
    """Records one response; an empty one removes it. Passing notes='' explicitly clears saved notes."""
    practice = find_practice(spec, practice_id)
    if practice is None:
        return
    old = next((r for r in _rows(spec, data) if find_practice(spec, r.get("id")) == practice), {})
    kept = [r for r in _rows(spec, data) if find_practice(spec, r.get("id")) != practice]
    value = normalize_response(response)
    if value:
        row = {**old, "id": practice.id, "response": value}
        if notes is not None:
            if notes:
                row["notes"] = notes
            else:
                row.pop("notes", None)
        kept.append(row)
    order = {p.id: n for n, p in enumerate(spec.sub_practices)}
    data[spec.responses_key] = sorted(kept, key=lambda r: order.get(str(r.get("id")), len(order)))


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


def _average_score(spec: CyberFrameworkSpec, practices: List[SubPracticeSpec], responses: Dict[str, Dict[str, Any]]) -> Optional[float]:
    """The mean response on the framework's scale, or None while any response is missing."""
    if not practices or any(p.id not in responses for p in practices):
        return None
    worst = len(RESPONSE_OPTIONS) - 1
    points = sum(worst - RESPONSE_OPTIONS.index(responses[p.id]["response"]) for p in practices)
    return round(spec.score_min + points / (worst * len(practices)) * (spec.score_max - spec.score_min), 2)


def evaluate_practices(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Any]:
    """Levels, counts and open practices per item and per domain."""
    responses = captured_responses(spec, data)
    top = int(spec.score_max)
    items: Dict[str, Dict[str, Any]] = {}
    domains: Dict[str, Dict[str, Any]] = {}

    def _summary(practices: List[SubPracticeSpec], level: Optional[int], score: Optional[float] = None) -> Dict[str, Any]:
        answered = [p for p in practices if p.id in responses]
        if spec.cumulative_levels:
            score = None if level is None else float(level)
            label = spec.maturity_levels[level] if level is not None else ""
        else:
            label = spec.score_to_level_fn(score) if score is not None else ""
        return {
            "total": len(practices),
            "answered": len(answered),
            "performed": sum(responses[p.id]["response"] in PERFORMED for p in answered),
            "counts": {o: sum(responses[p.id]["response"] == o for p in answered) for o in RESPONSE_OPTIONS},
            "level": level,
            "score": score,
            "level_label": label,
            # What stands between this result and the next level up, or everything not performed where there are no levels.
            "gaps": [
                {"id": p.id, "level": p.level, "summary": p.summary, "response": responses[p.id]["response"], "notes": str(responses[p.id].get("notes") or "")}
                for p in answered
                if (not spec.cumulative_levels or (level is not None and p.level <= level + 1)) and responses[p.id]["response"] not in PERFORMED
            ],
        }

    if not responses:
        return {"answered": 0, "total": len(spec.sub_practices), "items": items, "domains": domains}

    excluded = set((data.get("assessment_metadata") or {}).get("excluded_items") or [])
    for item in spec.practices:
        practices = [p for p in spec.sub_practices if p.item_id == item.id]
        if not any(p.id in responses for p in practices):
            continue
        if not spec.cumulative_levels:
            items[item.id] = _summary(practices, None, _average_score(spec, practices, responses))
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
            level = None if ids & excluded or not spec.cumulative_levels else _achieved_level(practices, responses, top)
            domains[domain.key] = _summary(practices, level)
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
        score = result["score"] if result else None
        if score is None:
            if row and row.get("score_source") == SCORE_SOURCE:
                for key in ("score_source", "current_score", "current_maturity"):
                    row.pop(key, None)
            continue
        if item.id in excluded or (row and row.get("assessed") is False):
            continue
        if row is None:
            row = {"id": item.id, spec.item_name_field: item.name, "name": item.name, "domain": spec.domain_display_names.get(item.domain_key, "")}
            rows.append(row)
        row.update({"assessed": True, "current_score": score, "current_maturity": result["level_label"], "score_source": SCORE_SOURCE})


def overridden_scores(spec: CyberFrameworkSpec, data: Dict[str, Any], stated: Dict[str, float]) -> List[str]:
    """Warnings for scores given for an item whose practice responses say otherwise."""
    results = evaluate_practices(spec, data)["items"] if stated and spec.sub_practices else {}
    return [
        f"{item_id}: the score {score:g} was not used, because its {spec.sub_practice_label.lower()} responses give {results[item_id]['score']:g} ({results[item_id]['level_label']}). Change those responses instead."
        for item_id, score in stated.items()
        if item_id in results and results[item_id]["score"] is not None and results[item_id]["score"] != score
    ]


def responses_from_text(spec: CyberFrameworkSpec, text: str) -> Dict[str, str]:
    """Responses stated as "ASSET-1a and ASSET-1b are largely implemented" or "GV.OC-01: PI"."""
    if not spec.sub_practices or not text:
        return {}
    one = "(?:" + "|".join(re.escape(p.id) for p in sorted(spec.practices, key=lambda p: -len(p.id))) + r")(?:[a-z]|-\d{2})(?![A-Za-z0-9])"
    word = r"(?:(?:fully|largely|partially)(?:\s+implemented)?|not\s+implemented|FI|LI|PI|NI)\b"
    pattern = re.compile(
        rf"(?<![A-Za-z0-9-])((?:{one}(?:\s*(?:,|&|\band\b)\s*)*)+)\s*(?:is|are|was|were|as)?\s*(?:now|only)?\s*(?:[:=–-]|to\b|from\s+{word}\s+to\b)?\s*({word})",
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


def unknown_ids_in_text(spec: CyberFrameworkSpec, text: str) -> List[str]:
    """Warnings for practice-style IDs in the text that the framework does not have, such as ASSET-9z or ID.AM-06."""
    if not spec.sub_practices or not text:
        return []
    codes = "|".join(re.escape(d.code) for d in spec.domains)
    found = re.findall(rf"(?<![A-Za-z0-9.-])((?:{codes})(?:\.[A-Z]{{2}}-\d{{2}}|-\d+[a-z]))(?![A-Za-z0-9])", text, re.IGNORECASE)

    def options(raw: str) -> str:
        item_id = raw.rsplit("-", 1)[0].upper() if "." in raw else re.sub(r"[a-z]$", "", raw, flags=re.IGNORECASE).upper()
        valid = [f"{p.id} ({p.summary.rstrip('.')})" for p in spec.sub_practices if p.item_id == item_id]
        return f" The IDs in {item_id} are: {'; '.join(valid)}." if valid else ""

    return [
        f"{raw} is not a {spec.short_name} {spec.sub_practice_label.lower()} ID, so nothing was recorded for it.{options(raw)}"
        for raw in dict.fromkeys(found) if find_practice(spec, raw) is None
    ]


def item_scores_from_text(spec: CyberFrameworkSpec, text: str) -> Dict[str, float]:
    """Current scores stated for whole items, such as "set PR.AT to a score of 2.0", "PR.AT category score 2.0" or "ASSET-3 is MIL2"."""
    ids = "|".join(re.escape(p.id) for p in sorted(spec.practices, key=lambda p: -len(p.id)))
    item = rf"(?<![A-Za-z0-9.-])(?P<id>{ids})(?![A-Za-z0-9]|-\d|\.\d)(?:\s*\([^)]*\))?"
    noun = r"(?:(?:csf|practice|current|maturity)[\s_]+)*(?:category|objective|practice)"
    scale = r"(?:(?:current|maturity)[\s_]+)*(?:score|rating|maturity|tier|mil|level)"
    # A bare number is a score only at the end of its phrase: not "92%", "3 years" or "2.0.1".
    number = r"(?P<score>\d+(?:\.\d+)?)(?!\d|\.\d|\s*(?:%|(?!(?:and|but|with|for|in|on|because|since|based)\b)[A-Za-z]))"
    link = r"(?:to|at|is|as|of|=|:)"
    value = rf"(?:an?\s+)?(?:{scale}\s*(?:of\s+)?)?[\s-]*{number}"
    patterns = (
        rf"{item}(?:\s+{noun})?(?:\s+{scale})?(?:\s+from\s+(?:{scale}\s*)?\d+(?:\.\d+)?)?\s*{link}\s*{value}",
        rf"{item}(?:\s+{noun})?\s+{scale}\s*{number}",
        rf"\b(?:rate|score)\s+(?:{noun}\s+)?{item}\s+{number}",
        rf"\bgive\s+(?:{noun}\s+)?{item}\s+{value}",
        rf"\b{scale}\s+(?:of\s+)?{number}\s+(?:for|to|on)\s+(?:{noun}\s+)?{item}",
    )
    known = {p.id.lower(): p.id for p in spec.practices}
    out: Dict[str, float] = {}
    for pattern in patterns:
        for m in re.finditer(pattern, text or "", re.IGNORECASE):
            out.setdefault(known[m.group("id").lower()], float(m.group("score")))
    return out


def practices_for_items(spec: CyberFrameworkSpec, data: Dict[str, Any], item_ids: Iterable[str]) -> List[Dict[str, Any]]:
    """The practices to ask about for these items, with any response already given."""
    wanted, responses = set(item_ids), captured_responses(spec, data)
    return [
        {"id": p.id, **({"level": spec.maturity_levels[p.level]} if spec.cumulative_levels else {}), "practice": p.summary, "response": (responses.get(p.id) or {}).get("response", "")}
        for p in spec.sub_practices if p.item_id in wanted
    ]
