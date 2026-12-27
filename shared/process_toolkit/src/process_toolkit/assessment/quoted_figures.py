"""Marks text that quotes a figure an update has replaced.

After a change failure rate went from 20% to 7.5%, the findings still said 20%. The text is evidence of its time, so the old figure stays
and the new one is put next to it: "20% (now 7.5%)"."""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

_NOT_NARRATIVE = {
    "document_metadata", "assessment_metadata", "assessment_interview_state", "questionnaire_responses", "stakeholder_interviews", "maturity_history",
    "benchmark_metadata", "source_files", "evidence", "evidence_source", "glossary_and_references",
}
_UNIT_WORDS = {"percentage", "percent", "pct", "minutes", "hours", "days", "usd", "estimate", "rate", "annual", "average", "avg", "count", "total", "current"}
_TIME = {"minutes": r"min(?:ute)?s?", "hours": r"h(?:ou)?rs?", "days": r"days?"}
_SCALE = {"k": 1e3, "m": 1e6, "b": 1e9}
_MONEY = r"\$\s?(\d[\d,]*(?:\.\d+)?)(?:\s*(k|m|b|thousand|million|billion)\b)?"


class _Change(NamedTuple):
    words: Tuple[str, ...]
    short: str  # "cfr" for change_failure_rate
    unit: str
    old: float
    new: float
    shown: str


def _amount(match: "re.Match[str]") -> float:
    return float(match.group(1).replace(",", "")) * _SCALE.get((match.group(2) or " ")[0].lower(), 1)


def _measure(leaf: str, value: Any) -> Optional[Tuple[str, float]]:
    """The unit and number of a saved figure, or None when it is not one single figure."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    text = str(value)
    observed = re.search(r"vs\.?\s*(.+?)\s*\(\s*observed", text, re.IGNORECASE)
    text = observed.group(1) if observed else text
    money = re.findall(_MONEY, text, re.IGNORECASE)
    if money:
        return ("money", _amount(re.search(_MONEY, text, re.IGNORECASE))) if len(money) == 1 else None  # type: ignore[arg-type]
    numbers = re.findall(r"\d[\d,]*(?:\.\d+)?", text)
    if len(numbers) != 1:
        return None
    number = float(numbers[0].replace(",", ""))
    if "%" in text or re.search(r"percent|_pct", leaf):
        return "percent", number
    for unit, pattern in _TIME.items():
        if leaf.endswith(unit) or re.search(rf"\d\s*-?{pattern}\b", text, re.IGNORECASE):
            return unit, number
    return ("count", number) if number >= 100 and not leaf.endswith("usd") else None


def _figures(section: Any) -> Dict[Tuple[str, ...], Any]:
    found: Dict[Tuple[str, ...], Any] = {}
    for key, value in (section.items() if isinstance(section, dict) else ()):
        if isinstance(value, dict):
            found.update({(str(key), *path): v for path, v in _figures(value).items()})
        elif not isinstance(value, list):
            found[(str(key),)] = value
    return found


def _names(leaf: str) -> Tuple[Tuple[str, ...], str]:
    parts = [p for p in leaf.lower().split("_") if p]
    named = [p for p in parts if p not in _UNIT_WORDS - {"rate"}]
    words = tuple(p for p in parts if p not in _UNIT_WORDS and len(p) > 2) or tuple(parts)
    return words, "".join(p[0] for p in named) if len(named) >= 3 else ""


def _shown(unit: str, value: float) -> str:
    if unit == "money":
        size, suffix = next(((s, x) for s, x in ((1e9, "B"), (1e6, "M"), (1e3, "K")) if value >= s), (1, ""))
        return f"${value / size:.4g}{suffix}"
    return f"{value:g}%" if unit == "percent" else f"{value:,.10g}" if unit == "count" else f"{value:g} {unit}"


def _has(word: str, text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(word[:-1] if len(word) > 5 else word)}", text))


def _about(words: Tuple[str, ...], short: str, sentence: str, context: str) -> bool:
    """Whether the sentence names the measure. Part of its name is enough where the rest of the entry completes it."""
    low = sentence.lower()
    if short and re.search(rf"\b{re.escape(short)}\b", low):
        return True
    return any(_has(w, low) for w in words) and all(_has(w, context) for w in words)


def _names_other(words: Tuple[str, ...], short: str, own: Tuple[str, ...], sentence: str) -> bool:
    """Whether the sentence may be about another measure. One word that is only in the other's name is enough, so a doubtful quote stays as it is."""
    low = sentence.lower()
    return words != own and (bool(short and re.search(rf"\b{re.escape(short)}\b", low)) or any(_has(w, low) for w in words if w not in own))


def _pattern(change: _Change) -> str:
    if change.unit == "money":
        return _MONEY
    number = rf"(?<![\d.,$]){re.escape(f'{change.old:g}' if change.unit != 'count' else f'{change.old:.10g}')}(?:\.0+)?"
    if change.unit == "percent":
        return number + r"\s*(?:%|percent\b)"
    if change.unit == "count":
        return rf"(?<![\d.,$])(?:{re.escape(f'{change.old:,.10g}')}|{re.escape(f'{change.old:.10g}')})(?![\d%]|[.,]\d)"
    return number + rf"[\s-]*{_TIME[change.unit]}\b"


def _is_figure(text: str, change: _Change, value: float) -> bool:
    found = re.fullmatch(_pattern(change._replace(old=value)), text, re.IGNORECASE)
    return bool(found) and (change.unit != "money" or abs(_amount(found) - value) <= 0.005 * value)


def _mark(sentence: str, change: _Change) -> str:
    def replace(match: "re.Match[str]") -> str:
        if change.unit == "money" and abs(_amount(match) - change.old) > 0.005 * change.old:
            return match.group(0)
        return f"{match.group(0)} (now {change.shown})"

    pattern = _pattern(change)
    marks = [m for m in re.finditer(r" \(now ([^)]*)\)", sentence) if _is_figure(m.group(1), change, change.old)]
    if marks:
        # An earlier update marked it already: bring the mark up to date, or drop it when the text is right again.
        for m in reversed(marks):
            quoted = next((q.group(0) for q in re.finditer(rf"(?:{_pattern(change._replace(old=change.new))})", sentence[:m.start()], re.IGNORECASE) if q.end() == m.start()), "")
            mark = "" if quoted and _is_figure(quoted, change, change.new) else f" (now {change.shown})"
            sentence = sentence[:m.start()] + mark + sentence[m.end():]
        return sentence
    if change.unit != "money" and re.search(_pattern(change._replace(old=change.new)), sentence, re.IGNORECASE):
        return sentence  # it tells of the change already
    # Figures with a mark, and those inside one, belong to another measure.
    return re.sub(rf"(?<!\(now ){pattern}(?! \(now )", replace, sentence, flags=re.IGNORECASE)


def mark_replaced_figures(before: Dict[str, Any], data: Dict[str, Any], sections: Iterable[str]) -> str:
    """Marks, in `data`, each quote of a figure that differs from `before`. Returns what to tell the user, or ""."""
    changes: List[_Change] = []
    saved: List[Tuple[Tuple[str, ...], str, str, float]] = []
    for section in sections:
        old = _figures(before.get(section))
        for path, value in _figures(data.get(section)).items():
            leaf = path[-1]
            now, was = _measure(leaf, value), _measure(leaf, old.get(path))
            words, short = _names(leaf)
            if now and was and now[0] == was[0] and now[1] != was[1]:
                change = _Change(words, short, now[0], was[1], now[1], _shown(*now))
                if change not in changes:
                    changes.append(change)
            elif now:
                saved.append((words, short, *now))
    if not changes:
        return ""
    leaves = {path[-1] for section in sections for path in _figures(data.get(section)) if _measure(path[-1], _figures(data.get(section))[path])}
    leaves -= {"findings", "recommendations", "executive_takeaway"}
    count = 0
    replaced: Set[str] = set()

    def rewrite(text: str, context: str) -> str:
        nonlocal count
        parts = re.split(r"((?<=[.!?;])\s+|\n)", text)
        for i, sentence in enumerate(parts):
            for change in changes:
                if not _about(change.words, change.short, sentence, context):
                    continue
                # The same number may belong to another measure that the sentence names: then nobody can tell which one it is.
                if any(u == change.unit and n == change.old and _names_other(w, s, change.words, sentence) for w, s, u, n in saved):
                    continue
                marked = _mark(sentence, change)
                if marked != sentence:
                    parts[i] = sentence = marked
                    count += 1
                    replaced.add(f"{_shown(change.unit, change.old)} (now {change.shown})")
        return "".join(parts)

    def walk(node: Any, key: str, context: str) -> Any:
        if isinstance(node, dict):
            own = " ".join([context, *(str(v) for v in node.values() if isinstance(v, str))]).lower()
            for k, v in node.items():
                if k not in _NOT_NARRATIVE:
                    node[k] = walk(v, str(k), f"{own} {str(k).replace('_', ' ')}" if isinstance(v, (dict, list)) else own)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                node[i] = walk(v, key, context)
        elif isinstance(node, str) and len(node.split()) >= 3 and key not in leaves:
            return rewrite(node, f"{context} {node.lower()}")
        return node

    walk(data, "", "")
    if not count:
        return ""
    return f"Text that quoted the earlier value is marked in {count} place{'s' if count > 1 else ''}: {', '.join(sorted(replaced))}."
