"""How a guided interview turn is read, shared by the FinOps, ITSM, C2M2 and NIST CSF 2.0 assessments."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional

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


def repeats_introduction(text: Any, organization: Any) -> bool:
    """Whether a reply only introduces the organization and the scope, sent again after both were saved.

    It was recorded as the answer to the next question, so the annual spend was never asked for."""
    name = str(organization or "").strip().lower()
    words = str(text or "").lower()
    return bool(name) and words.strip().startswith(name) and not re.search(r"\d", words.replace(name, "")) and bool(
        re.search(r"\b(?:full|entire|whole|complete)\b[^.]*\b(?:framework|scope|assessment)\b", words)
    )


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


SCOPE_KEPT = (
    "The interview was resumed with its saved scope. Only if the user asked to change the scope, call again with their words as answer_text, "
    "for example 'Change the scope to the full framework'."
)


def keeps_scope(state: Dict[str, Any], asked: Optional[List[str]]) -> bool:
    """Whether an empty or full scope came for an interview about some areas only, so that the saved scope stays.

    CONFIRMED AS A REAL PRODUCTION BUG: "what is left to ask?" on a finished interview about three areas listed six more."""
    saved = state.get("scope_areas") or []
    return bool(state.get("started_at") and saved) and asked is not None and not asked and not any(is_full_scope(s) for s in saved)


class Turn(NamedTuple):
    status: str
    answer: str
    scope_areas: Optional[List[str]]
    rescoped: bool
    kept_scope: bool = False  # a resumed interview was sent an empty or full scope that the user did not ask for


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
    if status == "start" and under_way and not is_answer and scope_areas is not None and not scope_areas:
        # CONFIRMED AS A REAL PRODUCTION BUG: resuming an interview about three areas turned it into the full framework.
        return Turn(status, answer, None, False, True)
    if status == "start" and under_way and is_answer:
        status = "answered"
    if status == "answered" and answer.strip() and not structured and not has_metrics:
        status = status_in_words(answer)
    return Turn(status, answer, scope_areas, False)


def organization_from_answer(text: str) -> str:
    """The organization's name out of an answer such as "We are Acme Power, covering IT and OT"."""
    first = re.split(r"[,;\n]|\.(?:\s|$)|\s+[-–—]\s+", text.strip(), maxsplit=1)[0]
    lead = r"^(?:we\s+are|we're|this\s+is|it\s+is|(?:the\s+|our\s+)?(?:organi[sz]ation|company|legal)(?:\s+name)?(?:\s+is|\s*:)|the\s+name\s+is)\s+"
    return re.sub(lead, "", first, flags=re.IGNORECASE).strip()


def names_an_organization(text: str) -> bool:
    """False for a sentence about something else, such as "Vendor reviews happen at onboarding via questionnaires"."""
    words = re.findall(r"[A-Za-z][\w'’-]*", organization_from_answer(text))
    return bool(words) and (len(words) <= 6 or sum(w[0].isupper() for w in words) * 2 >= len(words))


def topic_hits(keywords: Iterable[str], text: str) -> int:
    """How many of the keywords the text mentions."""
    words = f" {_plain_words(text)} "
    hits = 0
    for keyword in keywords:
        kw = _plain_words(keyword)
        # "patch" also stands for "patched"; short codes such as "ot" must match exactly.
        hits += bool(re.search(rf" {re.escape(kw.rstrip('y') if len(kw) > 4 else kw)}{'[a-z]*' if len(kw) > 3 else ''} ", words))
    return hits


def _plain_words(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


_STATES_VOLUME_RE = re.compile(r"[$£€]\s*\d|\b\d[\d,.]*\s*(?:k|m|million|thousand)?\s*(?:incidents|tickets|requests)\b", re.IGNORECASE)


def step_answered(
    asked: Optional[str], text: str, status: str, open_steps: List[str], keywords: Dict[str, Iterable[str]], baseline_step: str,
) -> Optional[str]:
    """The open question an answer belongs to when it plainly skips the one asked and answers another.

    "N/A, we have no external MSPs" was taken as "the Service Desk is not applicable", because that question came first."""
    if not asked or not text or status not in ("answered", "not_known", "not_applicable") or topic_hits(keywords.get(asked, ()), text):
        return asked
    if status == "answered" and (
        (asked == "org_and_scope" and names_an_organization(text)) or (asked == baseline_step and _STATES_VOLUME_RE.search(text))
    ):
        return asked
    scores = {s: topic_hits(keywords[s], text) for s in open_steps if s != asked and s in keywords}
    best = max(scores.values(), default=0)
    leaders = [s for s, n in scores.items() if n == best]
    # Declining a question takes one clear mention of another topic; moving a real answer takes two.
    needed = 1 if status != "answered" or asked in ("org_and_scope", baseline_step) else 2
    return leaders[0] if len(leaders) == 1 and best >= needed else asked


def question_text(question: Dict[str, Any]) -> str:
    """The question ready to show."""
    lines = [f"**Question {question['step_number']} of {question['total_steps']}: {question['area_label']}**", "", question["question"]]
    lines += ["", f"*Why it matters:* {question['why_it_matters']}", "", f"*Example answers:* {question['answer_examples']}"]
    return "\n".join(lines)


def setup_note(organization: str, started: bool) -> Dict[str, str]:
    """Says that an answer arrived before the interview was set up, so that the organization and scope are not lost."""
    if organization and started:
        return {}
    missing = "No organization is recorded." if not organization else f"No interview had been started, so this went into the saved assessment of {organization}."
    return {"setup_note": (
        f"{missing} If the user already named the organization or a scope for this interview, call again now with response_status='start', "
        "organization_name and scope_areas, before you ask the question; answers recorded without an organization are kept."
    )}


ORGANIZATION_NEEDED = {
    "status": "ORGANIZATION_NEEDED",
    "message": "This answer does not name the organization, so nothing was recorded. Ask for its name, or send it as organization_name with this answer.",
    "recorded_fields": [],
    "saved": False,
}


_AMOUNT_RE = re.compile(r"[$£€]\s*\d[\d,.]*\s*(?:k|m|mm|b|bn|thousand|million|billion)?\b(?!\s*(?:per|/|a)\s*(?:ticket|incident|request|month))", re.IGNORECASE)
_TICKETS_RE = re.compile(r"\b\d[\d,.]*\s*(?:k|m|million|thousand)?(?=\s*(?:(?:incidents|service|support)(?:\s+and)?\s+)?(?:incidents|tickets|requests)\b)", re.IGNORECASE)


def baseline_answer(text: str) -> Dict[str, str]:
    """The yearly spend and ticket volume in an answer to the question about them. A monthly amount is left to the agent."""
    if re.search(r"\b(?:per|a|each)\s+month\b|\bmonthly\b", text, re.IGNORECASE):
        return {}
    amount, tickets = _AMOUNT_RE.search(text), _TICKETS_RE.search(text)
    return {k: m.group(0).strip().rstrip(".,") for k, m in (("spend", amount), ("tickets", tickets)) if m}
