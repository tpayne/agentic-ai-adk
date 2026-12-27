"""How a guided interview turn is read, shared by the FinOps, ITSM, C2M2 and NIST CSF 2.0 assessments."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, NamedTuple, Optional

# How an answer opens when it declines the question, whatever response_status came with it.
NOT_KNOWN_RE = re.compile(r"\s*(?:not\s+known|unknown|not\s+sure|no\s+idea|(?:i|we)\s+(?:do\s+not|don['’]?t)\s+know)\b", re.IGNORECASE)
NOT_APPLICABLE_RE = re.compile(r"\s*(?:n\s*/\s*a|not\s+applicable|out\s+of\s+scope)\b", re.IGNORECASE)
# A request about the interview itself, which is not an answer to one of its questions.
REQUEST_RE = re.compile(
    r"\s*(?:please\s+)?(?:start|begin|resume|continue|restart|drive|conduct|run|walk\s+me|guide\s+me|let['’]?s\s+(?:start|begin|go|continue))\b"
    r"|\bguided\s+(?:\S+\s+){0,5}(?:interview|self-assessment)\b|\bself-assessment\s+interview\b",
    re.IGNORECASE,
)
# A wish about what the interview covers. Recorded as an answer, it became the annual security spend.
SCOPE_CHANGE_RE = re.compile(
    r"\s*(?:(?:please|actually|instead|ok(?:ay)?|no|yes)[\s,]+)*(?:(?:can|could)\s+(?:you|we)\s+|let['’]?s\s+|i(?:['’]d|\s+would)?\s+(?:want|like)\s+(?:you\s+)?to\s+)?"
    r"(?:also\s+)?(?:cover|include|add|switch|change|extend|expand|widen|broaden|narrow|limit|assess|do|use)\b",
    re.IGNORECASE,
)
# The line an orchestrating agent puts in front of a relayed reply; it is not part of the answer.
RELAY_RE = re.compile(r"\s*(?:reply\s+in\s+the\s+guided\s+interview\s+in\s+progress|(?:the\s+)?user\s+(?:replied|answered|said))\s*:\s*", re.IGNORECASE)

STATUS_SYNONYMS = {
    "answer": "answered",
    "unknown": "not_known", "dont_know": "not_known", "don_t_know": "not_known", "unsure": "not_known", "skip": "not_known",
    "na": "not_applicable", "n_a": "not_applicable", "out_of_scope": "not_applicable", "exclude": "not_applicable",
    "begin": "start", "started": "start",
    "complete": "finalize", "finish": "finalize", "finalise": "finalize", "done": "finalize",
}
STATUSES = ("start", "answered", "not_known", "not_applicable", "finalize")


def normalize_status(response_status: Any) -> str:
    status = re.sub(r"[^a-z]+", "_", str(response_status or "answered").strip().lower()).strip("_")
    return STATUS_SYNONYMS.get(status, status)


def status_in_words(text: str) -> str:
    if NOT_KNOWN_RE.match(text):
        return "not_known"
    return "not_applicable" if NOT_APPLICABLE_RE.match(text) else "answered"


def changes_scope(text: str, scope_areas: Optional[List[str]]) -> bool:
    if not SCOPE_CHANGE_RE.match(text) or re.search(r"\d\s*%|[$£€]", text):
        return False
    return bool(scope_areas) or bool(re.search(
        r"\b(?:full|entire|whole|complete|all)\b[^.]*\b(?:framework|scope|assessment|domains|functions|areas|c2m2|csf|finops|itsm)\b|\b(?:cover|assess|include)\s+everything\b",
        text, re.IGNORECASE,
    ))


def is_full_scope(name: Any) -> bool:
    words = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower())
    return bool(re.search(r"\b(?:full|all|entire|whole|complete|everything)\b", words))


def strip_relay(text: Any) -> str:
    return RELAY_RE.sub("", str(text or ""), count=1) if RELAY_RE.match(str(text or "")) else str(text or "")


class Scope(NamedTuple):
    areas: Optional[List[str]]  # what to ask about; [] is the full framework, None leaves the saved scope alone
    unknown: List[str]          # names that match no topic


def read_scope(scope_areas: Optional[List[str]], matches: Callable[[str], bool]) -> Scope:
    """Splits scope names into the ones that match a topic and the ones that do not. "Full framework" is no topic's name."""
    if scope_areas is None:
        return Scope(None, [])
    names = [str(n).strip() for n in ([scope_areas] if isinstance(scope_areas, str) else scope_areas) if str(n or "").strip()]
    known = [n for n in names if matches(n)]
    unmatched = [n for n in names if n not in known]
    if any(is_full_scope(n) for n in unmatched):
        return Scope([], [])
    return Scope(known if known or not names else None, unmatched)


def scope_not_recognized(framework: str, unknown: List[str], available: List[str]) -> Dict[str, Any]:
    """The answer to a scope of which no name is known: the interview waits instead of guessing what was meant."""
    return {
        "status": "SCOPE_NOT_RECOGNIZED",
        "unrecognized_scope_areas": unknown,
        "available_areas": available,
        "message": (
            f"No {framework} area is called {', '.join(unknown)}, so no question was asked and no scope was saved. "
            "Tell the user, and ask which of the available areas they mean. Do not choose areas for them."
        ),
        "next_question": None,
    }


class Turn(NamedTuple):
    status: str
    answer: str
    scope_areas: Optional[List[str]]
    rescoped: bool


def read_turn(status: str, answer_text: Any, scope_areas: Optional[List[str]], *, under_way: bool, asking_organization: bool, structured: bool, has_metrics: bool) -> Turn:
    """What a turn means, when an agent labelled it wrongly: a new scope, a declined question, or an answer sent as another "start".

    `under_way` says that questions have been asked, `structured` that ratings or fields came with the words, and `has_metrics`
    that the words hold a figure to save."""
    answer = strip_relay(answer_text)
    if status in ("answered", "start") and under_way and not structured and changes_scope(answer, scope_areas):
        return Turn("start", "", scope_areas or [], True)
    is_answer = status in ("answered", "not_known", "not_applicable") or (status == "start" and bool(answer.strip()) and not REQUEST_RE.search(answer))
    if scope_areas and under_way and is_answer and not asking_organization and not re.search(r"\b(?:only|just|scope|focus)\b", answer, re.IGNORECASE):
        scope_areas = None  # the area an answer is about, not a new scope
    if status == "start" and under_way and is_answer:
        status = "answered"
    if status == "answered" and answer.strip() and not structured and not has_metrics:
        status = status_in_words(answer)
    return Turn(status, answer, scope_areas, False)
