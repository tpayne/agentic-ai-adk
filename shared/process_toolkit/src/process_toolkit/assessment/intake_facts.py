"""Keeps the ratings of a new FinOps or ITSM assessment tied to what the client said, as for C2M2 and NIST CSF 2.0.

An author agent rated Service Strategy and Assurance for a client that had given no facts about them, and left the areas that
the client's own figures describe unrated."""

from __future__ import annotations

import copy
import json
import logging
import re
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

from process_toolkit.assessment.interview_rules import topic_hits
from process_toolkit.cyber_maturity.source_facts import (
    _DIMENSION_FACT, _SCOPE_KEY, _intake_facts, _keep, _kept, _organization, _organization_in, forget_source_facts,
)

logger = logging.getLogger("ProcessArchitect.IntakeFacts")


class Framework(NamedTuple):
    schema_type: str
    domains_key: str
    rows_key: str  # the list that rates single practices or capabilities
    dimensions_key: str
    areas_of: Callable[[Dict[str, Any]], Set[str]]  # the areas a row of either list belongs to
    keywords: Dict[str, Iterable[str]]  # words that show a fact is about an area
    signals: Callable[[Dict[str, Any], str, Set[float]], Dict[str, List[Dict[str, Any]]]]
    level: Callable[[float], str]
    dimension_score: Optional[Callable[[Dict[str, Any]], Optional[float]]] = None  # a row's score from its dimensions, where those are never estimated


def remember_intake_facts(schema_type: str, feedback: Any, saved: Dict[str, Any]) -> None:
    """Stores the intake facts of a new assessment. An update of the saved one needs no check."""
    forget_source_facts()
    meta, facts = _intake_facts(feedback)
    org = _organization_in(facts) or _organization_in(meta)
    if not facts or not org or org == _organization(saved):
        return
    _keep({"schema_type": schema_type, "organization": org, "facts": facts})
    logger.info("%s intake: kept the facts to check the new assessment against (%s)", schema_type, ", ".join(sorted(map(str, facts))))


def _words(value: Any, key: str = "") -> List[str]:
    """What the facts say, without the areas the client only asked to cover."""
    if isinstance(value, dict):
        return [w for k, v in value.items() for w in _words(v, str(k))]
    if isinstance(value, list):
        return [w for v in value for w in _words(v, key)]
    if value in (None, "") or _SCOPE_KEY.search(key):
        return []
    return [f"{key.replace('_', ' ')} {value}"]


def _is_rated(row: Dict[str, Any]) -> bool:
    return row.get("assessed") is not False and any(
        row.get(k) not in (None, "", {}) for k in ("current_score", "current_maturity", "current_dimensions", "assessor_override_maturity")
    )


def _drop_dimension_scores(framework: Framework, data: Dict[str, Any], rows: List[Dict[str, Any]]) -> bool:
    """Leaves out dimension scores that the client did not give; a row keeps the score they stand for.

    CONFIRMED AS A REAL PRODUCTION BUG: an author made them up on a 0-20 scale instead of 0-4, and the review never passed."""
    found = bool(data.get(framework.dimensions_key))
    data[framework.dimensions_key] = []
    for row in rows:
        current = row.get("current_dimensions")
        if row.get("current_score") is None and isinstance(current, dict) and framework.dimension_score:
            values = [v for v in current.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
            score = framework.dimension_score(current) if values and all(0 <= v <= 4 for v in values) else None
            if score is not None:
                row["current_score"] = score
        for field in ("current_dimensions", "target_dimensions", "dimension_scores"):
            found = bool(row.pop(field, None)) or found
    return found


def areas_follow_rows(framework: Framework, data: Dict[str, Any]) -> None:
    """Gives each area the level of its own scored rows. An author scored Incident Management 2.2 and called its area Defined."""
    scores: Dict[str, List[float]] = {}
    for row in data.get(framework.rows_key) or []:
        score = row.get("current_score") if isinstance(row, dict) and row.get("assessed") is not False else None
        areas = framework.areas_of(row) if isinstance(score, (int, float)) and not isinstance(score, bool) and 1 <= score <= 5 else set()
        if len(areas) == 1:
            scores.setdefault(next(iter(areas)), []).append(float(score))
    domains = data.get(framework.domains_key)
    for area, found in scores.items():
        domain = domains.get(area) if isinstance(domains, dict) else None
        if isinstance(domain, dict) and (domain.get("maturity") or domain.get("maturity_level")):
            domain["maturity"] = framework.level(sum(found) / len(found))
            domain.pop("maturity_level", None)


def _facts_about(framework: Framework, data: Any) -> Optional[Dict[str, Any]]:
    """The intake facts behind this assessment, or None when it is not the new one they were kept for."""
    kept = _kept()
    ours = f" {_organization(data)} " if isinstance(data, dict) else ""
    if not kept or kept.get("schema_type") != framework.schema_type or not ours.strip():
        return None
    theirs = f" {kept.get('organization') or ''} "
    return (kept.get("facts") or {}) if ours in theirs or theirs in ours else None


def _support(framework: Framework, data: Dict[str, Any], text: str) -> Tuple[Dict[str, List[Dict[str, Any]]], Set[str]]:
    """What the client's figures suggest per area, and every area the client gave a figure or fact for."""
    numbers = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    signals = framework.signals(data, text, numbers)
    return signals, set(signals) | {area for area, words in framework.keywords.items() if topic_hits(words, text)}


_UNITS = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}
_AMOUNT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|mn|million|m|bn|billion|b)?\b", re.IGNORECASE)
_PROMISES = ("owner", "success_measure")
_BENEFIT_FIELD = re.compile(r"benefit|saving|financial_impact|efficiency")


def _amounts(value: Any) -> Set[float]:
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, (int, float)):
        return {round(float(value), 2)}
    if isinstance(value, (dict, list)):
        return {n for v in (value.values() if isinstance(value, dict) else value) for n in _amounts(v)}
    return {round(float(n.replace(",", "")) * _UNITS.get(unit.lower(), 1), 2) for n, unit in _AMOUNT.findall(str(value))}


def _rows(data: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    rows = data.get(key)
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _drop_invented_details(data: Dict[str, Any], facts: Dict[str, Any]) -> List[str]:
    """Leaves out owners, success measures, savings, dates and benchmark sources that the client did not give.

    CONFIRMED AS A REAL PRODUCTION BUG: an author named owners and a $1.088M saving, and did not remove them when the review asked for it."""
    text = json.dumps(facts, ensure_ascii=False).lower()
    amounts = _amounts(facts)
    dropped: Set[str] = set()

    def said(value: Any) -> bool:
        return str(value).strip().lower() in text

    for rec in _rows(data, "actionable_recommendations"):
        for field in _PROMISES:
            if rec.get(field) not in (None, "") and not said(rec[field]):
                rec.pop(field)
                dropped.add(field.replace("_", " ") + "s")
    summary = data.get("executive_summary")
    for block in (*_rows(data, "actionable_recommendations"), summary if isinstance(summary, dict) else {}):
        for field in [f for f in block if _BENEFIT_FIELD.search(f)]:
            if _amounts(block[field]) - amounts:
                block.pop(field)
                dropped.add("savings figures")
    meta = data.get("document_metadata")
    for field in ("assessment_date", "assessor") if isinstance(meta, dict) else ():
        if meta.get(field) and not said(meta[field]):
            meta[field] = ""
            dropped.add(field.replace("_", " "))
    benchmark = data.get("benchmark_metadata")
    if isinstance(benchmark, dict) and benchmark.get("source") and not said(benchmark["source"]):
        data.pop("benchmark_metadata")
        dropped.add("benchmark source")
    return [f"{', '.join(sorted(dropped))} removed, the client gave none"] if dropped else []


_ASKS_REMOVAL = re.compile(r"\b(?:remov|omit|exclud|drop|delet|fabricat|invent|focus only|focus exclusively)", re.IGNORECASE)
# "Omit the ratings for Service Desk" asks for the area to go; "remove the term 'Enablement' from Change Management" does not.
_REMOVE_AREA = (
    r"\b(?:remov|omit|exclud|drop|delet)\w*[\s:\"'`]+(?:(?:the|all|any|fabricated|invented|unassessed|unsupported|out[- ]of[- ]scope|practices?|domains?|"
    r"areas?|capabilit(?:y|ies)|assessments?|ratings?|scores?|of|for)\b[\s:,\"'`]*)*"
)
_FOCUS_ONLY = re.compile(r"\bfocus(?:es|ed)?\s+(?:only|exclusively|solely)", re.IGNORECASE)
_ABOUT_DETAILS = re.compile(r"\b(?:owners?|success measures?|savings?|benefits?|dollar)\b", re.IGNORECASE)


def _is_answered(framework: Framework, data: Dict[str, Any], supported: Set[str], issue: Any) -> bool:
    """True when the saved assessment or the client's facts show that a review issue is wrong."""
    if not isinstance(issue, dict):
        return False
    place, ask = str(issue.get("location") or "").replace("_", " "), str(issue.get("instruction") or "").replace("_", " ")
    recs = _rows(data, "actionable_recommendations")
    if re.search(r"dimension|\blens", place, re.IGNORECASE):
        return not data.get(framework.dimensions_key) and not any(r.get("current_dimensions") for r in _rows(data, framework.rows_key))
    if not _ASKS_REMOVAL.search(ask):
        return False
    if _ABOUT_DETAILS.search(ask):
        summary = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
        return bool(re.search(r"recommend|summary", place, re.IGNORECASE)) and not any(
            block[f] not in (None, "") if f in _PROMISES else _BENEFIT_FIELD.search(f) and _amounts(block[f]) - {0.0}
            for block in (*recs, summary) for f in block
        )
    if not re.search(r"practice|capabilit|domain|rating", place, re.IGNORECASE) or re.search(r"recommend|finding|roadmap|risk", place, re.IGNORECASE):
        return False
    named, removed = [], False
    for row in _rows(data, framework.rows_key):
        names = [re.escape(str(row[k]).strip()) for k in ("name", "practice", "capability") if str(row.get(k) or "").strip()]
        if any(re.search(name, ask, re.IGNORECASE) for name in names):
            named.append(row)
            removed = removed or any(re.search(_REMOVE_AREA + name, ask, re.IGNORECASE) for name in names)
    if not removed and not (_FOCUS_ONLY.search(ask) and re.search(r"\binclud", ask, re.IGNORECASE)):
        return False
    return bool(named) and all(framework.areas_of(row) & supported for row in named)


def settle_review(framework: Framework, feedback: Any, approved: str, data: Dict[str, Any]) -> Any:
    """Takes out review issues that the saved new assessment proves wrong, and approves it when no other is left.

    CONFIRMED AS A REAL PRODUCTION BUG: a reviewer rejected dimension totals that did not exist, and areas the client had given figures for,
    on every pass. An issue that cannot be checked here stays."""
    if not isinstance(feedback, dict) or "REVISION" not in str(feedback.get("status") or "").upper():
        return feedback
    key = "issues" if isinstance(feedback.get("issues"), list) else "data"
    issues = feedback.get(key)
    facts = _facts_about(framework, data)
    if not isinstance(issues, list) or not issues or facts is None:
        return feedback
    supported = _support(framework, copy.deepcopy(data), "\n".join(_words(facts)))[1]
    left = [i for i in issues if not _is_answered(framework, data, supported, i)]
    if len(left) == len(issues):
        return feedback
    logger.info("%s review: left out %d issue(s) that the saved assessment proves wrong: %s", framework.schema_type, len(issues) - len(left),
                "; ".join(str(i.get("instruction"))[:200] for i in issues if i not in left))
    return {**feedback, key: left} if left else {"status": approved}


def ground_new_assessment(framework: Framework, data: Dict[str, Any]) -> List[str]:
    """Clears ratings that the intake facts do not support and rates the areas that the client's figures describe. Returns what changed."""
    facts = _facts_about(framework, data)
    if facts is None:
        return []
    text = "\n".join(_words(facts))
    signals, supported = _support(framework, data, text)
    changes: List[str] = _drop_invented_details(data, facts)
    rated: Set[str] = set()
    rows = [r for r in data.get(framework.rows_key) or [] if isinstance(r, dict)]
    for row in rows:
        areas = framework.areas_of(row)
        if not areas or not _is_rated(row):
            continue
        if areas & supported:
            rated |= areas & supported
            continue
        row["assessed"] = False
        # Removed, not blanked: the FinOps schema refuses an empty rating.
        for field in ("current_score", "target_score", "current_maturity", "target_maturity", "current_dimensions", "assessor_override_maturity"):
            row.pop(field, None)
        changes.append(f"{row.get('practice') or row.get('capability') or row.get('name') or row.get('id')}: rating removed, no captured fact")
    if framework.dimension_score and not _DIMENSION_FACT.search(json.dumps(facts, ensure_ascii=False)):
        if _drop_dimension_scores(framework, data, rows):
            changes.append("5-Dimension scores removed, the client gave none")
    dimensions = data.get(framework.dimensions_key)
    if isinstance(dimensions, list):
        kept_rows = []
        for row in dimensions:
            areas = framework.areas_of(row) if isinstance(row, dict) else set()
            if not areas or areas & supported:
                kept_rows.append(row)
                rated |= areas & supported
        data[framework.dimensions_key] = kept_rows
    domains = data.setdefault(framework.domains_key, {})
    if not isinstance(domains, dict):
        return changes
    for area, domain in domains.items():
        if isinstance(domain, dict) and area in framework.keywords and area not in supported and (domain.get("maturity") or domain.get("maturity_level")):
            domain["maturity"] = ""
            domain.pop("maturity_level", None)
            changes.append(f"{area}: level removed, no captured fact")
    for area, found in signals.items():
        domain = domains.setdefault(area, {})
        if area in rated or not isinstance(domain, dict) or domain.get("maturity") or domain.get("maturity_level"):
            continue
        level = framework.level(sum(float(s["score"]) for s in found) / len(found))
        domain.update({"maturity": level, "evidence_confidence": "Low"})
        # A row that says "not assessed" would hide the level.
        for row in rows:
            if row.get("assessed") is False and framework.areas_of(row) == {area}:
                row.update({"assessed": True, "current_maturity": level})
        changes.append(f"{area}: rated {level} from {'; '.join(s['reason'] for s in found)}")
    for area, domain in domains.items():
        level = str((domain.get("maturity") or "") if isinstance(domain, dict) else "")
        if level and area in framework.keywords and not re.search(rf"\b{re.escape(level)}\b", text, re.IGNORECASE):
            domain.setdefault("evidence_confidence", "Medium")  # the author's rating, not one that the client gave itself
    summary = data.get("executive_summary")
    if changes and not signals and not rated and isinstance(summary, dict) and (summary.get("maturity_score") or summary.get("overall_maturity")):
        summary.pop("maturity_score", None)
        summary.pop("overall_maturity", None)
        changes.append("overall rating removed, no area is rated")
    if changes:
        logger.info("%s ratings changed to match the intake facts: %s", framework.schema_type, "; ".join(changes))
    return changes


def tidy_authored_areas(data: Dict[str, Any], domains_key: str, areas: Iterable[str], level: Callable[[float], str], levels: Iterable[str]) -> None:
    """Makes each area's level agree with its score, and drops the rating of an area the framework does not have.

    An author wrote "Defined" next to a score of 1.8, "Defined, score: 2.3" as a level, and rated an area of its own."""
    domains = data.get(domains_key)
    for key, domain in (domains if isinstance(domains, dict) else {}).items():
        if not isinstance(domain, dict):
            continue
        score = domain.get("score")
        if key not in areas:
            for field in ("maturity", "maturity_level", "score"):
                domain.pop(field, None)
        elif isinstance(score, (int, float)) and not isinstance(score, bool) and 1 <= score <= 5:
            domain["maturity"] = level(float(score))
            domain.pop("maturity_level", None)
        elif domain.get("maturity") and domain["maturity"] not in levels:
            domain["maturity"] = next((name for name in levels if re.match(rf"\s*{re.escape(name)}\b", str(domain["maturity"]), re.IGNORECASE)), "")


_REC_ID_RE = re.compile(r"\bR(?:EC)?-?\d+\b", re.IGNORECASE)


def recommendations_from_roadmap(data: Dict[str, Any]) -> None:
    """Lists the recommendations that a roadmap refers to when the author left the list out, in the roadmap's own words.

    CONFIRMED AS A REAL PRODUCTION BUG: new assessments cited REC-01 to REC-04 and held no recommendation, so the review asked for priorities
    that nobody could set. The phase an item starts in gives its priority."""
    roadmap = data.get("roadmap")
    if data.get("actionable_recommendations") or not isinstance(roadmap, dict):
        return
    found: Dict[str, Dict[str, Any]] = {}
    for phase in sorted(roadmap):
        number = re.match(r"phase_([1-3])", phase)
        for item in roadmap[phase] if number and isinstance(roadmap[phase], list) else []:
            text = str(item.get("action") or item.get("title") or "") if isinstance(item, dict) else str(item)
            ref = str(item.get("recommendation_id") or "") if isinstance(item, dict) else ""
            match = _REC_ID_RE.search(ref) or _REC_ID_RE.match(text.strip())
            title = _REC_ID_RE.sub("", text, count=1).strip(" :-–—") if not ref else text.strip()
            if match and title and match.group(0) not in found:
                found[match.group(0)] = {"id": match.group(0), "title": title, "priority": f"P{number.group(1)}"}
    if found:
        data["actionable_recommendations"] = list(found.values())


def authored_message(message: str, changes: List[str]) -> str:
    """The save message, with the changes an author agent must keep."""
    if not changes or not message.startswith("SUCCESS"):
        return message
    return f"{message} Ratings changed to match what the client said, do not change them back: {'; '.join(changes)}."
