"""Guided, Agent-Driven Turn-by-Turn Self-Assessment Engine for Cybersecurity Maturity
Assessments (C2M2 v2.1 & NIST CSF 2.0).

Drives a structured SME self-assessment one question at a time across the full framework or a
user-selected subset of domains/functions, persisting every turn to master JSON, honestly
recording `"not_known"` and `"not_applicable"` without fabrication, enforcing strict score
ranges, supporting cross-session resume, and regenerating Word/PowerPoint/Excel on finalize.
"""

from __future__ import annotations

import datetime
import logging
import json
import os
import re
from typing import Any, Dict, List, Optional, Set

from process_toolkit import paths

from .areas import find_item, item_ids_in, record_area, resolve_areas, step_item_ids
from .json_store import load_master_json, load_template, persist_final_json, validate_json
from .parsing import kpi_range_issue, parse_kpi_value, parse_money_to_usd
from .practice_evaluation import RESPONSE_OPTIONS, find_practice, item_scores_from_text, practices_for_items, responses_from_text, unknown_ids_in_text
from .spec import CYBER_OPERATIONAL_KPI_BENCHMARKS, CyberFrameworkSpec
from .spreadsheet import get_nested_val, set_nested_val
from .update import (
    _rating_rows,
    _validate_field_updates,
    parse_metrics_from_text,
    rate_answered_items,
    recalculate_maturities_and_score,
    set_field,
    snapshot_cyber_ratings,
    sort_field_updates,
    sync_typed_executive_fields,
    update_assessment,
)
from .validation import (
    get_captured_organization_name,
    has_any_captured_assessment_data,
    has_captured_value,
    suggest_rating,
)


def _normalize_scope_text(text: str) -> str:
    """Collapses non-alphanumeric runs to single spaces so punctuation differences never break matching."""
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _resolve_active_steps(spec: CyberFrameworkSpec, scope_areas: Optional[List[str]]) -> List[Dict[str, Any]]:
    steps = list(spec.interview_steps)
    if not scope_areas:
        return steps
    if not any(_normalize_scope_text(t) for t in scope_areas):
        return steps
    # Names of areas are matched exactly; whatever is left ("vendor", "backup") by whole words.
    domains, items, unresolved = resolve_areas(spec, scope_areas)
    item_domains = {spec.practice_by_id[i].domain_key for i in items}
    norm_terms = [_normalize_scope_text(t) for t in unresolved]
    selected: List[Dict[str, Any]] = []
    for st in steps:
        if st.get("always_include"):
            selected.append(st)
            continue
        covers = step_item_ids(spec, st)
        if st.get("area_key") in domains or (set(covers) & items if covers else st.get("area_key") in item_domains):
            selected.append(st)
            continue
        haystack = set(_normalize_scope_text(
            f"{st.get('step_id', '')} {st.get('area_key', '')} {st.get('area_label', '')} {' '.join(st.get('keywords') or ())}"
        ).split())
        if any(set(term.split()) <= haystack for term in norm_terms):
            selected.append(st)
    return selected if len(selected) > 1 else steps


def _unrecognized_scope(spec: CyberFrameworkSpec, scope_areas: Optional[List[str]]) -> List[str]:
    """Scope names that match no interview topic, so the client can be asked what they meant."""
    return [
        str(name) for name in scope_areas or []
        if _normalize_scope_text(name) and not _is_full_scope(name) and len(_resolve_active_steps(spec, [name])) == len(spec.interview_steps)
    ]


def _scope_not_recognized(spec: CyberFrameworkSpec, scope_areas: Optional[List[str]]) -> Optional[Dict[str, Any]]:
    """The answer to a scope of which no name is known: the interview waits instead of guessing what was meant."""
    unknown = _unrecognized_scope(spec, scope_areas)
    if not unknown or len(unknown) < len([n for n in scope_areas or [] if _normalize_scope_text(n)]):
        return None
    return {
        "status": "SCOPE_NOT_RECOGNIZED",
        "unrecognized_scope_areas": unknown,
        "available_areas": [f"{d.display_name} ({d.code})" for d in spec.domains],
        "message": (
            f"No {spec.short_name} area is called {', '.join(unknown)}, so no question was asked and no scope was saved. "
            "Tell the user, and ask which of the available areas they mean. Do not choose areas for them."
        ),
        "question_text": (
            f"{', '.join(unknown)} is not the name of a {spec.short_name} area, so nothing has been started or saved yet. "
            f"Which of these do you mean?\n" + "\n".join(f"- {d.display_name} ({d.code})" for d in spec.domains)
        ),
        "next_question": None,
    }


def _is_full_scope(name: Any) -> bool:
    return bool(re.search(r"\b(?:full|all|entire|whole|complete|everything)\b", _normalize_scope_text(name)))


def _step_has_captured_data(spec: CyberFrameworkSpec, step: Dict[str, Any], data: Dict[str, Any]) -> bool:
    sid = step["step_id"]
    if sid == "org_and_scope":
        return bool(get_captured_organization_name(data))
    if sid == "culture_interviews":
        return bool(data.get("stakeholder_interviews"))
    # Imported ratings answer the question about those categories; asking it again looks like the import was lost.
    covered = set(step_item_ids(spec, step)) or {p.id for p in spec.practices if p.domain_key == step.get("area_key")}
    rated = {
        item.id for row in data.get(spec.items_key) or []
        if isinstance(row, dict) and row.get("assessed") is not False and isinstance(row.get("current_score"), (int, float))
        for item in [find_item(spec, row.get("id") or row.get(spec.item_name_field))] if item
    }
    if covered and covered <= rated:
        return True
    for tf in step.get("target_fields") or ():
        val = get_nested_val(data, tf)
        if has_captured_value(val):
            return True
    return False


def _save_raw_interview_state(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> None:
    """Persists incremental guided-interview state even before full assessment validation passes."""
    out_path = paths.output_path(spec.json_filename)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _step_practices(
    spec: CyberFrameworkSpec,
    step: Dict[str, Any],
    data: Dict[str, Any],
    *,
    scoped_domains: Optional[set] = None,
    scoped_items: Optional[set] = None,
) -> Dict[str, Any]:
    """The practices behind a domain's question, for a client who wants to answer one by one."""
    area_key = step.get("area_key")
    if scoped_items and area_key not in (scoped_domains or set()):
        ids = [p.id for p in spec.practices if p.domain_key == area_key and p.id in scoped_items]
        if not ids:
            ids = [p.id for p in spec.practices if p.domain_key == area_key]
    else:
        ids = [p.id for p in spec.practices if p.domain_key == area_key]
    practices = practices_for_items(spec, data, ids)
    return {"response_options": list(RESPONSE_OPTIONS), "practices": practices} if practices else {}


_MAX_LISTED_PRACTICES = 12


def _question_text(spec: CyberFrameworkSpec, question: Dict[str, Any], number: int, total: int) -> str:
    """The question ready to show. Agents that rewrite it have left it out, or made up what the subcategories say."""
    lines = [f"**Question {number} of {total}: {question['area_label']}**", "", question["question"]]
    if question.get("why_it_matters"):
        lines += ["", f"*Why it matters:* {question['why_it_matters']}"]
    if question.get("answer_examples"):
        lines += ["", f"*Example answers:* {question['answer_examples']}"]
    practices = question.get("practices") or []
    label = f"{spec.sub_practice_label.lower()} by {spec.sub_practice_label.lower()}"
    if 0 < len(practices) <= _MAX_LISTED_PRACTICES:
        lines += ["", f"You can also answer {label} ({', '.join(RESPONSE_OPTIONS)}):"]
        lines += [f"- {p['id']}: {p['practice']}" + (f" (recorded: {p['response']})" if p.get("response") else "") for p in practices]
    elif practices:
        lines += ["", f"You can also answer {label} ({practices[0]['id']} to {practices[-1]['id']})."]
    return "\n".join(lines)


def _step_labels(spec: CyberFrameworkSpec, step_ids: Any) -> List[str]:
    labels = {st["step_id"]: st["area_label"] for st in spec.interview_steps}
    return [labels.get(s, s) for s in step_ids or []]


def interview_overview(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Where a guided interview stands within its own scope, or None when none was started."""
    state = data.get("guided_interview_state")
    if not isinstance(state, dict) or not state.get("started_at"):
        return None
    nxt = next_assessment_question(spec, data=data)
    return {
        "scope": state.get("scope_areas") or ["full framework"],
        "complete": nxt["status"] == "COMPLETE",
        "finalized": bool(state.get("finalized_at")),
        "total_topics": nxt.get("total_steps") or 0,
        "remaining_areas": nxt.get("remaining_areas") or [],
        "answered": _step_labels(spec, state.get("answered_steps")),
        "not_known": _step_labels(spec, state.get("not_known_steps")),
        "not_applicable": _step_labels(spec, state.get("not_applicable_steps")),
    }


def _set_other_assessment_aside(spec: CyberFrameworkSpec, data: Dict[str, Any], organization_name: str) -> Optional[Dict[str, Any]]:
    """Starts from an empty assessment when the saved one belongs to another organization, and keeps that one as a baseline.

    Otherwise the new organization would inherit the other one's KPIs, ratings and findings."""
    saved = get_captured_organization_name(data)
    old, new = _normalize_scope_text(saved), _normalize_scope_text(organization_name)
    if not old or not new or old in new or new in old or not has_any_captured_assessment_data(spec, data):
        return None
    from process_toolkit.assessment.baselines import save_assessment_baseline

    kept = save_assessment_baseline(spec.schema_type, f"{saved} before {organization_name.strip()} interview")
    if kept.get("status") != "SUCCESS":
        return None
    return {"organization": saved, "baseline_id": kept.get("baseline_id"), "label": kept.get("label")}


def next_assessment_question(
    spec: CyberFrameworkSpec,
    scope_areas: Optional[List[str]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Returns the single next outstanding guided-interview question for `spec`."""
    data = data if isinstance(data, dict) and data else load_master_json(spec)
    state = data.get("guided_interview_state") if isinstance(data.get("guided_interview_state"), dict) else {}
    effective_scope = scope_areas if scope_areas else state.get("scope_areas")
    if scope_areas and list(scope_areas) != list(state.get("scope_areas") or []):
        refused = _scope_not_recognized(spec, scope_areas)
        if refused:
            return refused
    scoped_domains, scoped_items, _ = resolve_areas(spec, effective_scope) if effective_scope else (set(), set(), [])
    active_steps = _resolve_active_steps(spec, effective_scope)
    unrecognized = _unrecognized_scope(spec, effective_scope)
    scope_note: Dict[str, Any] = {}
    if unrecognized:
        asked = "the full framework" if len(active_steps) == len(spec.interview_steps) else "the areas that were recognized"
        scope_note = {
            "unrecognized_scope_areas": unrecognized,
            "scope_warning": f"No {spec.short_name} area matches {', '.join(unrecognized)}; this interview covers {asked}. Confirm the intended areas.",
        }

    answered_ids = set(state.get("answered_steps") or [])
    not_known_ids = set(state.get("not_known_steps") or [])
    na_ids = set(state.get("not_applicable_steps") or [])

    resolved_count = 0
    next_step: Optional[Dict[str, Any]] = None
    remaining: List[str] = []

    for st in active_steps:
        sid = st["step_id"]
        is_done = (
            sid in answered_ids
            or sid in not_known_ids
            or sid in na_ids
            or _step_has_captured_data(spec, st, data)
        )
        if is_done:
            resolved_count += 1
        else:
            remaining.append(st["area_label"])
            if next_step is None:
                next_step = st

    total = len(active_steps)
    # The organization is usually named in the request, so nobody was asked: the first question shown is number 1.
    unasked = int(any(st["step_id"] == "org_and_scope" for st in active_steps) and (next_step or {}).get("step_id") != "org_and_scope"
                  and "org_and_scope" not in answered_ids | not_known_ids | na_ids)
    if next_step is None:
        resolved_count, total = resolved_count - unasked, total - unasked
        return {
            "status": "COMPLETE",
            "framework": spec.display_name,
            "completed_steps": resolved_count,
            "total_steps": total,
            "progress_pct": 100.0,
            "not_known_steps": sorted(not_known_ids),
            "not_applicable_steps": sorted(na_ids),
            "not_known_areas": _step_labels(spec, sorted(not_known_ids)),
            "not_applicable_areas": _step_labels(spec, sorted(na_ids)),
            "message": (
                f"Nothing is left to ask: all {total} topics in this interview's scope ({', '.join(map(str, effective_scope or [])) or 'full framework'}) "
                "are answered, not known or N/A. Tell the user that, list the not known and N/A areas, and offer to finalize. "
                "Do not ask about areas outside the scope."
            ),
            "next_question": None,
            **scope_note,
        }

    question = {
        "step_id": next_step["step_id"],
        "area_key": next_step["area_key"],
        "area_label": next_step["area_label"],
        "question": next_step["question"],
        "why_it_matters": next_step.get("why_it_matters", ""),
        "target_fields": list(next_step.get("target_fields") or ()),
        "answer_examples": next_step.get("answer_examples", ""),
        **_step_practices(spec, next_step, data, scoped_domains=scoped_domains, scoped_items=scoped_items),
    }
    return {
        "status": "QUESTION_READY",
        "question_text": _question_text(spec, question, resolved_count + 1 - unasked, total - unasked),
        "framework": spec.display_name,
        "completed_steps": resolved_count,
        "total_steps": total,
        "progress_pct": round((resolved_count / total) * 100.0, 1) if total else 0.0,
        **({"reminder": _NOTHING_RECORDED} if state.get("started_at") else {}),
        "remaining_areas": remaining,
        "not_known_steps": sorted(not_known_ids),
        "not_applicable_steps": sorted(na_ids),
        "next_question": question,
        **scope_note,
    }


logger = logging.getLogger("ProcessArchitect.CyberMaturityInterview")

_NOTHING_RECORDED = (
    "This call recorded nothing. If the user's message answered a question, call the record tool now with their words in "
    "answer_text and response_status answered, not_known or not_applicable, before you reply."
)

# How an answer opens when it declines the question, whatever response_status came with it.
_NOT_KNOWN_RE = re.compile(r"\s*(?:not\s+known|unknown|not\s+sure|no\s+idea|(?:i|we)\s+(?:do\s+not|don['’]?t)\s+know)\b", re.IGNORECASE)
_NOT_APPLICABLE_RE = re.compile(r"\s*(?:n\s*/\s*a|not\s+applicable|out\s+of\s+scope)\b", re.IGNORECASE)
# A request about the interview itself, which is not an answer to one of its questions.
_REQUEST_RE = re.compile(
    r"\s*(?:please\s+)?(?:start|begin|resume|continue|restart|drive|conduct|run|walk\s+me|guide\s+me|let['’]?s\s+(?:start|begin|go|continue))\b"
    r"|\bguided\s+(?:\S+\s+){0,5}(?:interview|self-assessment)\b|\bself-assessment\s+interview\b",
    re.IGNORECASE,
)


# A wish about what the interview covers. Recorded as an answer, it became the annual security spend.
_SCOPE_CHANGE_RE = re.compile(
    r"\s*(?:(?:please|actually|instead|ok(?:ay)?|no|yes)[\s,]+)*(?:(?:can|could)\s+(?:you|we)\s+|let['’]?s\s+|i(?:['’]d|\s+would)?\s+(?:want|like)\s+(?:you\s+)?to\s+)?"
    r"(?:also\s+)?(?:cover|include|add|switch|change|extend|expand|widen|broaden|narrow|limit|assess|do|use)\b",
    re.IGNORECASE,
)


def _changes_scope(text: str, scope_areas: Optional[List[str]]) -> bool:
    if not _SCOPE_CHANGE_RE.match(text) or re.search(r"\d\s*%|[$£€]", text):
        return False
    return bool(scope_areas) or bool(re.search(
        r"\b(?:full|entire|whole|complete|all)\b[^.]*\b(?:framework|scope|assessment|domains|functions|areas|c2m2|csf)\b|\b(?:cover|assess|include)\s+everything\b", text, re.IGNORECASE,
    ))


# The line an orchestrating agent puts in front of a relayed reply; it is not part of the answer.
_RELAY_RE = re.compile(r"\s*(?:reply\s+in\s+the\s+guided\s+interview\s+in\s+progress|(?:the\s+)?user\s+(?:replied|answered|said))\s*:\s*", re.IGNORECASE)


def _status_in_words(text: str) -> str:
    if _NOT_KNOWN_RE.match(text):
        return "not_known"
    return "not_applicable" if _NOT_APPLICABLE_RE.match(text) else "answered"


def _question_after(spec: CyberFrameworkSpec, state: Dict[str, Any]) -> Dict[str, Any]:
    """The next question, to go with a result that says itself what was recorded."""
    nxt = next_assessment_question(spec, scope_areas=state.get("scope_areas") or None)
    nxt.pop("reminder", None)
    return nxt


_STATUS_SYNONYMS = {
    "answer": "answered",
    "unknown": "not_known", "dont_know": "not_known", "don_t_know": "not_known", "unsure": "not_known",
    "na": "not_applicable", "n_a": "not_applicable", "out_of_scope": "not_applicable",
    "begin": "start", "started": "start", "complete": "finalize", "finish": "finalize", "finalise": "finalize",
}
_STEP_LISTS = ("answered_steps", "not_known_steps", "not_applicable_steps")


def _mark_step(state: Dict[str, Any], step_id: str, list_name: str) -> None:
    """Records the step's latest status; a step answered later is no longer unknown or out of scope."""
    state.pop("finalized_at", None)
    for name in _STEP_LISTS:
        steps = [s for s in state.get(name) or [] if s != step_id]
        state[name] = [*steps, step_id] if name == list_name and step_id else steps


def _organization_from_answer(text: str) -> str:
    """The organization's name out of an answer such as "We are Acme Power, covering IT and OT"."""
    first = re.split(r"[,;\n]|\.(?:\s|$)|\s+[-–—]\s+", text.strip(), maxsplit=1)[0]
    lead = r"^(?:we\s+are|we're|this\s+is|it\s+is|(?:the\s+|our\s+)?(?:organi[sz]ation|company|legal)(?:\s+name)?(?:\s+is|\s*:)|the\s+name\s+is)\s+"
    return re.sub(lead, "", first, flags=re.IGNORECASE).strip()


def _names_an_organization(text: str) -> bool:
    """False for a sentence about something else, such as "Vendor reviews happen at onboarding via questionnaires"."""
    words = re.findall(r"[A-Za-z][\w'’-]*", _organization_from_answer(text))
    return bool(words) and (len(words) <= 6 or sum(w[0].isupper() for w in words) * 2 >= len(words))


def _topic_hits(spec: CyberFrameworkSpec, step: Dict[str, Any], text: str) -> int:
    """How many of the step's keywords, or IDs of the items it covers, the text mentions."""
    words = f" {_normalize_scope_text(text)} "
    hits = 0
    for keyword in step.get("keywords") or ():
        kw = _normalize_scope_text(keyword)
        # "patch" also stands for "patched"; short codes such as "ot" must match exactly.
        hits += bool(re.search(rf" {re.escape(kw.rstrip('y') if len(kw) > 4 else kw)}{'[a-z]*' if len(kw) > 3 else ''} ", words))
    return hits + 3 * len(set(item_ids_in(spec, text)) & set(step_item_ids(spec, step)))


def _step_the_answer_is_about(
    spec: CyberFrameworkSpec, step: Dict[str, Any], text: str, data: Dict[str, Any], state: Dict[str, Any], status: str,
    named: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """The open step an answer belongs to when it plainly skips the question asked and answers another one."""
    sid = step["step_id"]
    # Named subcategories say exactly which question an answer belongs to, also when that one was not asked yet.
    named = named or {p.item_id for p in spec.sub_practices if p.id in responses_from_text(spec, text)} | set(item_scores_from_text(spec, text))
    if named and status == "answered":
        about = [
            st for st in _resolve_active_steps(spec, state.get("scope_areas") or None)
            if named & (set(step_item_ids(spec, st)) or {p.id for p in spec.practices if p.domain_key == st.get("area_key")})
        ]
        return step if step in about or not about else about[0]
    if not text or sid == "culture_interviews" or (sid != "org_and_scope" and _topic_hits(spec, step, text)):
        return step
    setup = sid in ("org_and_scope", "spend_and_exposure")
    if (sid == "org_and_scope" and status == "answered" and _names_an_organization(text)) or (sid == "spend_and_exposure" and parse_money_to_usd(text)):
        return step
    done = {s for name in _STEP_LISTS for s in state.get(name) or []}
    scores = {
        st["step_id"]: _topic_hits(spec, st, text) for st in _resolve_active_steps(spec, state.get("scope_areas") or None)
        if st["step_id"] not in done | {sid, "org_and_scope", "culture_interviews"} and not _step_has_captured_data(spec, st, data)
    }
    best = max(scores.values(), default=0)
    leaders = [s for s, n in scores.items() if n == best]
    # Declining a question takes one clear mention of another topic; moving a real answer takes two.
    if len(leaders) != 1 or best < (1 if setup or status != "answered" else 2):
        return step
    return next(st for st in spec.interview_steps if st["step_id"] == leaders[0])


def _unknown_areas_finding(spec: CyberFrameworkSpec, state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    unknown = set(state.get("not_known_steps") or [])
    labels = [st["area_label"] for st in spec.interview_steps if st["step_id"] in unknown]
    if not labels:
        return None
    return {
        "id": "FIND-UNKNOWN-GAPS",
        "domain": "Assessment Coverage",
        "severity": "Medium",
        "title": "Areas the interviewees could not answer",
        "description": "No answer was available during the guided interview for: " + "; ".join(labels) + ". These areas are not rated from it.",
    }


def _stated_observations(spec: CyberFrameworkSpec, data: Dict[str, Any], state: Dict[str, Any], given: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """What interviewees said about an area that has no value or finding yet, quoted and unrated, so it reaches the report."""
    covered = {record_area(spec, f)[0] for f in [*(data.get("observations_and_findings") or []), *(given or [])] if isinstance(f, dict)}
    said: Dict[str, List[str]] = {}
    for note in state.get("notes_log") or []:
        if isinstance(note, dict) and note.get("status") == "answered" and note.get("text"):
            said.setdefault(note.get("step_id"), []).append(str(note["text"]).strip())
    return [
        {
            "domain": spec.domain_display_names[st["area_key"]],
            "title": f"Stated in the interview: {st['area_label'].split(' — ')[-1]}",
            "description": " ".join(said[st["step_id"]]),
            "evidence_sources": ["Guided interview answer, not verified"],
        }
        for st in spec.interview_steps
        if st["step_id"] in said and st["step_id"] in (state.get("answered_steps") or []) and st["area_key"] in spec.domain_by_key
        and st["area_key"] not in covered and not _step_has_captured_data(spec, st, data)
    ]


_KPI_WORDS = {
    "critical_vuln_patch_sla_percentage": r"patch|vulnerabilit|\bkev\b|\bcves?\b",
    "asset_inventory_completeness_percentage": r"inventor|\bcmdb\b",
    "mfa_coverage_percentage": r"\bmfa\b|multi-?factor",
    "privileged_access_pam_percentage": r"\bpam\b|privileged|vault",
    "phishing_simulation_click_rate_percentage": r"phish|click",
    "edr_siem_asset_coverage_percentage": r"\bedr\b|\bsiem\b|endpoint|telemetry",
    "mttd_hours": r"\bmttd\b|detect",
    "mttr_containment_hours": r"\bmttr\b|contain",
    "backup_recovery_test_success_percentage": r"backup|restor|recover",
    "third_party_tier1_assessed_percentage": r"vendor|supplier|third[\s-]part",
}


def _kpi_statements(target_fields: List[str], text: str) -> List[tuple]:
    """(field, words) for each KPI of this question that the answer gives, so a patching figure is not saved as inventory coverage."""
    paths = [tf for tf in target_fields if tf.split(".")[-1] in CYBER_OPERATIONAL_KPI_BENCHMARKS]

    def about(path: str, words: str) -> bool:
        return bool(re.search(_KPI_WORDS.get(path.split(".")[-1], r"(?!)"), words, re.IGNORECASE))

    named = [p for p in paths if about(p, text)]
    if not named:
        return [(target_fields[0], text)]
    if len(named) == 1:
        return [(named[0], text)]
    clauses = re.split(r"[;,]\s|\.\s|\band\b", text)
    return [(p, c) for p in named for c in clauses if about(p, c)]


def record_interview_response(
    spec: CyberFrameworkSpec,
    *,
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    item_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    scope_areas: Optional[List[str]] = None,
    organization_name: str = "",
    finalize_and_generate: bool = False,
) -> Dict[str, Any]:
    """Records one guided interview turn and returns the next question — or finalizes
    objective ratings and regenerates Word/PowerPoint/Excel deliverables."""
    status_norm = re.sub(r"[^a-z]+", "_", str(response_status or "answered").strip().lower()).strip("_")
    status_norm = _STATUS_SYNONYMS.get(status_norm, status_norm)
    if status_norm not in ("start", "answered", "not_known", "not_applicable", "finalize"):
        return {"status": "ERROR", "error": f"Unsupported response_status '{response_status}'."}

    data = load_master_json(spec)
    if not isinstance(data, dict):
        data = load_template(spec)

    answer_text = _RELAY_RE.sub("", answer_text or "", count=1) if _RELAY_RE.match(answer_text or "") else (answer_text or "")
    if (
        status_norm == "answered" and "guided_interview_state" not in data and not (scope_areas or organization_name or step_id or finalize_and_generate)
        and get_captured_organization_name(data) and (responses_from_text(spec, answer_text) or item_scores_from_text(spec, answer_text))
    ):
        # Ratings sent for a saved assessment, with no interview to be an answer to.
        res = update_assessment(
            spec, answer_text, parse_scope=False, field_updates=field_updates, item_updates=item_updates, dimension_updates=dimension_updates,
            findings_to_add=findings_to_add, interview_updates=interview_updates,
        )
        return {**res, "message": " ".join(filter(None, [res.get("message"), "No guided interview is in progress: report item_ratings and any warnings, and do not ask an interview question."]))}
    refused = _scope_not_recognized(spec, scope_areas)
    set_aside = _set_other_assessment_aside(spec, data, organization_name) if status_norm == "start" and organization_name and not refused else None
    if set_aside:
        data = load_template(spec)
    under_way = bool((data.get("guided_interview_state") or {}).get("started_at"))
    saved_org = get_captured_organization_name(data)
    state = data.setdefault("guided_interview_state", {
        "scope_areas": [],
        "answered_steps": [],
        "not_known_steps": [],
        "not_applicable_steps": [],
        "notes_log": [],
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })

    logger.info(
        "%s interview call: response_status=%s, organization=%r, scope=%s, answer=%r, structured=%s", spec.short_name, response_status, organization_name,
        scope_areas or [], answer_text[:200], bool(field_updates or item_updates or dimension_updates),
    )
    if refused:
        logger.info("%s interview: scope not recognized, nothing saved", spec.short_name)
        return {**refused, "saved": False}
    if (
        status_norm == "answered" and not (organization_name or scope_areas or step_id or field_updates or item_updates)
        and _REQUEST_RE.match(answer_text) and re.search(r"\b(?:interview|self-assessment)\b", answer_text, re.IGNORECASE)
    ):
        return {
            "status": "ERROR",
            "error": (
                "This is a request to start or resume an interview, not an answer, so nothing was recorded. Call again with response_status='start' and "
                "the organization_name and scope_areas from the user's message, in the user's own words."
            ),
            "saved": False,
        }
    rescoped = status_norm in ("answered", "start") and under_way and not (field_updates or item_updates or dimension_updates) and _changes_scope(answer_text, scope_areas)
    if rescoped:
        scope_areas, status_norm, answer_text = scope_areas or ["full framework"], "start", ""
    # An answer may also arrive as another "start"; it is taken as an answer below.
    is_answer = status_norm in ("answered", "not_known", "not_applicable") or (status_norm == "start" and bool(answer_text.strip()) and not _REQUEST_RE.search(answer_text))
    if scope_areas and under_way and is_answer and not rescoped and not _changes_scope(answer_text, scope_areas):
        # The area an answer is about, sent as the scope, ended a full-framework interview after one answer.
        open_step = (next_assessment_question(spec, scope_areas=state.get("scope_areas") or None).get("next_question") or {}).get("step_id")
        if open_step != "org_and_scope" and not re.search(r"\b(?:only|just|scope|focus)\b", answer_text, re.IGNORECASE):
            scope_areas = None
    if scope_areas and {d.key for d in spec.domains} <= set(resolve_areas(spec, scope_areas)[0]):
        scope_areas = ["full framework"]  # every area by name is the full framework, with its questions about the organization
    if scope_areas:
        state["scope_areas"] = list(scope_areas)
    if organization_name and organization_name.strip():
        set_nested_val(data, "document_metadata.organization_name", organization_name.strip())

    # An agent that cannot see earlier turns may send an answer as another "start". Losing it would be silent.
    same_org = not organization_name or not saved_org or organization_name.strip().lower() == saved_org.strip().lower()
    if status_norm == "start" and under_way and same_org and answer_text.strip() and not _REQUEST_RE.search(answer_text):
        status_norm = "answered"
    if status_norm == "answered" and answer_text and not (item_updates or dimension_updates or field_updates) and not parse_metrics_from_text(spec, answer_text):
        status_norm = _status_in_words(answer_text)
    logger.info("%s interview: response_status=%s taken as %s, step_id=%s", spec.short_name, response_status, status_norm, step_id or "(next open)")

    # 1. Start mode
    if status_norm == "start":
        if answer_text:
            inferred = parse_metrics_from_text(spec, answer_text)
            for p, v in inferred.items():
                set_field(spec, data, p, v)
        if field_updates:
            field_errs = _validate_field_updates(spec, field_updates)
            if field_errs:
                return {"status": "ERROR", "error": "; ".join(field_errs), "saved": False}
            for p, v in field_updates.items():
                set_field(spec, data, p, v)
        sync_typed_executive_fields(data, field_updates or ())
        _save_raw_interview_state(spec, data)
        nxt = _question_after(spec, state)
        return {**nxt, "action_status": "STARTED", "organization_name": get_captured_organization_name(data),
                **({"previous_assessment_kept": {**set_aside, "message": f"The saved assessment of {set_aside['organization']} was kept as a baseline. Tell the user."}} if set_aside else {}),
                **({"message": f"The scope is now: {', '.join(map(str, state['scope_areas']))}. Earlier answers are kept, and this was not an answer to a question."} if rescoped
                   else {"reminder": _NOTHING_RECORDED} if under_way else {})}

    # 2. Finalize mode
    if status_norm == "finalize" or finalize_and_generate:
        findings_to_add = [*(findings_to_add or []), *_stated_observations(spec, data, state, findings_to_add)]
        if not has_any_captured_assessment_data(spec, data) and not (field_updates or item_updates or dimension_updates or findings_to_add):
            return {
                "status": "INSUFFICIENT_DATA",
                "error": f"Cannot finalize {spec.display_name} guided interview: no assessment answers have been captured yet.",
                "message": (
                    "Tell the user that no rating or files were produced, because every area so far is open, not known or N/A. "
                    "Report the lists below, then ask only the next_question, if there is one. Do not start a warm-up."
                ),
                **{k: v for k, v in _question_after(spec, state).items() if k not in ("status", "message", "framework")},
            }
        all_notes = "\n".join(str(x.get("text") or "") for x in (state.get("notes_log") or []) if isinstance(x, dict) and x.get("status") == "answered")
        if answer_text:
            all_notes = (all_notes + "\n" + answer_text).strip()
        suggested = suggest_rating(spec, json_content=data, interview_notes=all_notes)
        na_step_ids = set(state.get("not_applicable_steps") or [])
        exclude_na: List[str] = []
        for st in spec.interview_steps:
            if st["step_id"] in na_step_ids:
                # Two steps can share a function, so name only the categories this one covers.
                exclude_na.extend(step_item_ids(spec, st) or ([st["area_key"]] if st.get("area_key") in spec.domain_by_key else []))
        unknown_finding = _unknown_areas_finding(spec, state)
        if unknown_finding:
            findings_to_add = [*(findings_to_add or []), unknown_finding]
        else:
            data["observations_and_findings"] = [
                f for f in data.get("observations_and_findings") or [] if not (isinstance(f, dict) and f.get("id") == "FIND-UNKNOWN-GAPS")
            ]
        state["finalized_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        _save_raw_interview_state(spec, data)
        upd_res = update_assessment(
            spec,
            update_request=answer_text,
            parse_scope=False,
            field_updates=field_updates,
            item_updates=item_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            interview_updates=interview_updates,
            apply_suggested_ratings=True,
            interview_notes=all_notes,
            exclude_areas=exclude_na or None,
            regenerate_report=True,
            regenerate_deck=True,
            regenerate_spreadsheet=True,
        )
        if upd_res.get("status") != "SUCCESS":
            unsaved = load_master_json(spec)
            if isinstance(unsaved.get("guided_interview_state"), dict) and unsaved["guided_interview_state"].pop("finalized_at", None):
                _save_raw_interview_state(spec, unsaved)
            return {"status": "ERROR", "error": upd_res.get("error", "Finalize save failed.")}
        return {
            "status": "FINALIZED",
            "framework": spec.display_name,
            "organization_name": get_captured_organization_name(data),
            "suggested_rating": suggested,
            "not_known_steps": state.get("not_known_steps") or [],
            "not_applicable_steps": state.get("not_applicable_steps") or [],
            "not_known_areas": _step_labels(spec, state.get("not_known_steps")),
            "not_applicable_areas": _step_labels(spec, state.get("not_applicable_steps")),
            "regenerated_artifacts": upd_res.get("regenerated_artifacts") or {},
            "maturity_score": upd_res.get("maturity_score"),
            "overall_maturity": upd_res.get("overall_maturity"),
            "domain_ratings_table": upd_res.get("domain_ratings_table"),
            "chart_blocks": upd_res.get("chart_blocks") or {},
            "chart_note": "Copy the chart_blocks as they are, and write no other chart.",
            **({"rating_note": (
                "The suggested rating comes from the interview wording alone. The report, deck and workbook quote the answers and show no overall "
                "score. Tell the user both, and which figures would make it a rating."
            )} if upd_res.get("maturity_score") is None and suggested.get("overall_suggested_score") is not None else {}),
        }

    # Resolve current step_id if omitted
    step_by_id = {st["step_id"]: st for st in spec.interview_steps}
    if not step_id:
        nxt_probe = next_assessment_question(spec, scope_areas=state.get("scope_areas") or None)
        nq = nxt_probe.get("next_question")
        if nq:
            step_id = nq["step_id"]
    step = step_by_id.get(step_id)
    if step_id and step is None:
        return {"status": "ERROR", "error": f"Unknown step_id '{step_id}'. Use one of: {', '.join(step_by_id)}.", "saved": False}

    # One rating sent as a field path becomes a row, as in update_assessment, so it cannot replace the other ratings.
    field_updates, given_rows, field_problems = sort_field_updates(spec, data, field_updates)
    if field_problems:
        return {"status": "ERROR", "error": "; ".join(field_problems), "recorded_step_id": None, "saved": False}
    item_updates = [*(item_updates or []), *given_rows.get("item_updates", [])]
    dimension_updates = [*(dimension_updates or []), *given_rows.get("dimension_updates", [])]
    findings_to_add = [*(findings_to_add or []), *given_rows.get("findings_to_add", [])]
    interview_updates = [*(interview_updates or []), *given_rows.get("interview_updates", [])]

    unknown = unknown_ids_in_text(spec, answer_text)
    structured = field_updates or item_updates or dimension_updates or findings_to_add or interview_updates
    if unknown and not structured and not responses_from_text(spec, answer_text):
        return {"status": "ERROR", "error": " ".join(unknown), "recorded_step_id": None, "saved": False}

    routed: Dict[str, Any] = {}
    sent = {p.item_id for p in spec.sub_practices if f"{spec.responses_key}.{p.id}" in (field_updates or {})}
    for row in item_updates:
        rid = row.get("id") or row.get(spec.item_name_field) if isinstance(row, dict) else None
        found = find_practice(spec, rid) if rid else None
        item = None if found or not rid else find_item(spec, rid)
        sent |= {found.item_id} if found else {item.id} if item else set()
    if step and structured and sent:
        about = _step_the_answer_is_about(spec, step, "", data, state, status_norm, named=sent)
        if about is not step:
            routed = {"routing_note": f"The answer was about {about['area_label']}, so it was recorded there. {step['area_label']} is still open."}
            step, step_id = about, about["step_id"]
    if step and not structured:
        about = _step_the_answer_is_about(spec, step, answer_text, data, state, status_norm)
        if about is not step:
            routed = {"routing_note": f"The answer was about {about['area_label']}, so it was recorded there. {step['area_label']} is still open."}
            step, step_id = about, about["step_id"]
        elif step_id == "org_and_scope" and status_norm == "answered" and answer_text and not get_captured_organization_name(data) and not _names_an_organization(answer_text):
            return {
                "status": "ORGANIZATION_NEEDED",
                "message": "This answer does not name the organization, so nothing was recorded. Ask for its name, or send it as organization_name with this answer.",
                "recorded_step_id": None,
                "saved": False,
            }
    if not get_captured_organization_name(data) and step_id != "org_and_scope":
        routed["setup_note"] = (
            "No organization is recorded. If the user already named it, or a scope, call again now with response_status='start', "
            "organization_name and scope_areas; earlier answers are kept."
        )

    # 3. Not known — honestly record gap, never fabricate
    if status_norm == "not_known":
        _mark_step(state, step_id, "not_known_steps")
        if answer_text:
            state["notes_log"].append({"step_id": step_id, "status": "not_known", "text": answer_text})
        _save_raw_interview_state(spec, data)
        nxt = _question_after(spec, state)
        return {
            **nxt,
            "action_status": "RECORDED_NOT_KNOWN",
            "recorded_step_id": step_id,
            "message": f"Recorded '{step['area_label'] if step else step_id}' as Not Known (gap flagged, zero fabrication).",
            **routed,
        }

    # 4. Not applicable — exclude from scope
    if status_norm == "not_applicable":
        _mark_step(state, step_id, "not_applicable_steps")
        if answer_text:
            state["notes_log"].append({"step_id": step_id, "status": "not_applicable", "text": answer_text})
        _save_raw_interview_state(spec, data)
        nxt = _question_after(spec, state)
        return {
            **nxt,
            "action_status": "RECORDED_NOT_APPLICABLE",
            "recorded_step_id": step_id,
            "message": f"Marked '{step['area_label'] if step else step_id}' as N/A (excluded from scoring).",
            **routed,
        }

    # 5. Answered — validate & save via update_assessment if scores/structured updates present
    if item_updates or dimension_updates or findings_to_add or interview_updates:
        _save_raw_interview_state(spec, data)
        chk = update_assessment(
            spec,
            update_request=answer_text,
            parse_scope=False,
            field_updates=field_updates,
            item_updates=item_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            interview_updates=interview_updates,
            regenerate_report=False,
            regenerate_deck=False,
            regenerate_spreadsheet=False,
        )
        if chk.get("status") == "NOT_APPLIED":
            unknown = [*unknown, *chk["warnings"]]
        elif chk.get("status") != "SUCCESS":
            return {
                "status": "ERROR",
                "error": chk.get("error", "Failed to save interview response."),
                "recorded_step_id": step_id,
                "saved": False,
            }
        data = load_master_json(spec)
        state = data.setdefault("guided_interview_state", state)
    else:
        before = snapshot_cyber_ratings(spec, data)
        updated_fields: List[str] = []
        if answer_text:
            inferred = parse_metrics_from_text(spec, answer_text)
            for p, v in inferred.items():
                set_field(spec, data, p, v)
                updated_fields.append(p)
            has_sub_responses = any(k.startswith(f"{spec.responses_key}.") for k in inferred)
            if step and step.get("target_fields") and not has_sub_responses:
                primary_tf = step["target_fields"][0]
                kpi = primary_tf.split(".")[-1]
                if not has_captured_value(get_nested_val(data, primary_tf)):
                    if primary_tf == "stakeholder_interviews":
                        data.setdefault("stakeholder_interviews", []).append({
                            "id": "SI-01",
                            "topic": "Culture & Executive Sponsorship",
                            "notes": answer_text.strip(),
                        })
                    elif primary_tf == "document_metadata.organization_name":
                        set_nested_val(data, primary_tf, _organization_from_answer(answer_text) or answer_text.strip())
                    elif kpi in CYBER_OPERATIONAL_KPI_BENCHMARKS:
                        # A KPI holds a measurement; an answer without one stays in the notes only.
                        for path, said in _kpi_statements(step["target_fields"], answer_text):
                            name = path.split(".")[-1]
                            num = parse_kpi_value(name, said)
                            if num is not None and not kpi_range_issue(name, said) and not has_captured_value(get_nested_val(data, path)):
                                unit = CYBER_OPERATIONAL_KPI_BENCHMARKS[name]["unit"]
                                set_field(spec, data, path, f"{num:g}%" if unit == "%" else f"{num:g} {unit}")
                                updated_fields.append(path)
                    elif step_id != "spend_and_exposure" or re.search(r"\d|\b(?:hundred|thousand|million|billion)\b", answer_text, re.IGNORECASE):
                        # An amount has to be in the answer; without one it stays in the notes only.
                        set_nested_val(data, primary_tf, answer_text.strip())
                    updated_fields.append(primary_tf)
        if field_updates:
            field_errs = _validate_field_updates(spec, field_updates)
            if field_errs:
                return {
                    "status": "ERROR",
                    "error": "; ".join(field_errs),
                    "recorded_step_id": step_id,
                    "saved": False,
                }
            for p, v in field_updates.items():
                set_field(spec, data, p, v)
                updated_fields.append(p)
            rate_answered_items(spec, data, field_updates)
        sync_typed_executive_fields(data, updated_fields)
        recalculate_maturities_and_score(spec, data, before=before, updated_fields=updated_fields)

    _mark_step(state, step_id, "answered_steps")
    if answer_text:
        state["notes_log"].append({"step_id": step_id, "status": "answered", "text": answer_text})

    # Early turns have no ratings or organization yet; that is progress, not an error.
    blocking = [i for i in validate_json(spec, data).get("issues") or [] if not i.startswith("Missing required")]
    if blocking:
        return {
            "status": "ERROR",
            "error": "; ".join(blocking),
            "recorded_step_id": step_id,
            "saved": False,
        }

    if get_captured_organization_name(data) and has_any_captured_assessment_data(spec, data):
        persist_res = persist_final_json(spec, data)
        if isinstance(persist_res, str) and not persist_res.startswith("SUCCESS"):
            return {
                "status": "ERROR",
                "error": persist_res,
                "recorded_step_id": step_id,
                "saved": False,
            }
    else:
        _save_raw_interview_state(spec, data)

    nxt = _question_after(spec, state)
    given = {*responses_from_text(spec, answer_text), *(p.split(".", 1)[1] for p in field_updates if p.startswith(f"{spec.responses_key}."))}
    answered_ids = {p.item_id for p in spec.sub_practices if p.id in given} | {
        i.id for u in item_updates for i in [find_item(spec, u.get("id") or u.get(spec.item_name_field))] if i
    }
    item_ratings = _rating_rows(spec, data, answered_ids)
    return {
        **nxt,
        "action_status": "RECORDED_ANSWER",
        "recorded_step_id": step_id,
        "saved": True,
        **({"item_ratings": item_ratings} if item_ratings else {}),
        **routed,
        **({"warnings": unknown} if unknown else {}),
    }
