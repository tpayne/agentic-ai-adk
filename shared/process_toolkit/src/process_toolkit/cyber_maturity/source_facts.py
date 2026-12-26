"""Keeps new ratings tied to what the client actually said.

A client who asks for a new assessment often names areas to cover without
saying anything about them. Author agents have scored those areas anyway
("GV.SC: 1.2, no vendor data supplied"), and a reviewer agent does not
reliably catch it. The intake facts are kept while the assessment is being
written, and a score they do not support is not saved.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from process_toolkit import paths

from .areas import find_item, step_item_ids
from .practice_evaluation import evaluate_practices, item_scores_from_text
from .spec import CyberFrameworkSpec

logger = logging.getLogger("ProcessArchitect.CyberMaturitySourceFacts")

FACTS_FILENAME = "cyber_source_facts.json"
_FRAMEWORK_VERSION = re.compile(r"\b(?:c2m2|csf)[\s_]*v?(?:ersion)?\s*\d(?:\.\d)?", re.IGNORECASE)
_SELF_RATING = re.compile(
    r"self[\s_-]*(?:rat|assess|scor|report)[^\n%]{0,60}?(?:\b(?:mil|tier)[\s_-]*[0-4]\b|(?<![\w.$])[0-4](?:\.\d+)?(?![\w%]|\.\d|\s*(?:%|percent|hours?|hrs?|days?)))",
    re.IGNORECASE,
)
_SCOPE_KEY = re.compile(r"scope|focus|requested|omit|exclu|area|goal|instruction", re.IGNORECASE)


def _plain(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _organization(data: Any) -> str:
    return _plain(((data or {}).get("document_metadata") or {}).get("organization_name")) if isinstance(data, dict) else ""


def remember_source_facts(spec: CyberFrameworkSpec, feedback: Any) -> None:
    """Stores the intake facts of a new assessment. An update of a saved one, or an imported workbook, needs no check."""
    from .json_store import load_master_json

    workbook = (_kept() or {}).get("workbook")
    if not workbook:
        forget_source_facts()
    meta, facts = _intake_facts(feedback)
    if not facts:
        logger.info("%s intake: no facts to check the new assessment against", spec.short_name)
        return
    if workbook:  # what the other files say about areas the workbook leaves open
        _keep({**(_kept() or {}), "facts": facts})
        return
    if meta.get("workbook_imported"):
        return
    org = _organization_in(facts) or _organization_in(meta)
    saved = _organization(load_master_json(spec))
    if saved and (not org or saved == org):
        return  # an update of the saved assessment
    # Without a name they still belong to the assessment that is written next: the next intake replaces them.
    _keep({"schema_type": spec.schema_type, "organization": org, "facts": facts})
    logger.info("%s intake: kept the facts to check the new assessment against (%s)", spec.short_name, ", ".join(sorted(map(str, facts))))


def _without_empty(value: Any) -> Any:
    """The value without empty fields: an empty "dimension_assessments" list says nothing about dimensions."""
    if isinstance(value, dict):
        kept = {k: _without_empty(v) for k, v in value.items()}
        return {k: v for k, v in kept.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [v for v in map(_without_empty, value) if v not in (None, "", [], {})]
    return value


def _intake_facts(feedback: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The metadata and the facts of an intake message. Agents nest them differently, or send the facts as text."""
    if isinstance(feedback, str) and feedback.strip():
        return {}, {"notes": feedback}
    if isinstance(feedback, list):
        found = [_intake_facts(f) for f in feedback if isinstance(f, (dict, list))]
        return next((f for f in found if f[1]), ({}, {}))
    if not isinstance(feedback, dict):
        return {}, {}
    if "extracted_requirements" in feedback:
        facts = _without_empty(feedback["extracted_requirements"])
        if isinstance(facts, str):
            try:
                parsed = json.loads(facts)
            except ValueError:
                parsed = None
            facts = _without_empty(parsed) if isinstance(parsed, dict) else {"notes": facts}
        return feedback, facts if isinstance(facts, dict) else {"facts": facts} if facts else {}
    return _intake_facts([v for v in feedback.values() if isinstance(v, (dict, list))])


def _organization_in(facts: Dict[str, Any]) -> str:
    for key in ("organization_name", "organization", "company", "client"):
        value = facts.get(key)
        if isinstance(value, dict):
            value = value.get("name") or value.get("organization_name")
        if _plain(value):
            return _plain(value)
    return _organization(facts)


def _keep(kept: Dict[str, Any]) -> None:
    with open(paths.output_path(FACTS_FILENAME), "w", encoding="utf-8") as f:
        json.dump(kept, f, ensure_ascii=False)


def _kept() -> Optional[Dict[str, Any]]:
    try:
        with open(paths.output_path(FACTS_FILENAME), encoding="utf-8") as f:
            kept = json.load(f)
    except (OSError, ValueError):
        return None
    return kept if isinstance(kept, dict) else None


_WORKBOOK_SECTIONS = ("dimension_assessments", "operational_kpis")


def remember_workbook_ratings(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> None:
    """Keeps the ratings a new assessment got from completed workbooks, so that the author agent cannot replace them."""
    ratings = {k: data.get(k) for k in (spec.items_key, spec.domains_key, spec.responses_key, *_WORKBOOK_SECTIONS)}
    _keep({"schema_type": spec.schema_type, "organization": _organization(data), "facts": {}, "workbook": ratings})


def forget_source_facts() -> None:
    path = paths.output_path(FACTS_FILENAME)
    if os.path.exists(path):
        os.remove(path)


def _flatten(spec: CyberFrameworkSpec, value: Any, key: str, words: List[str], stated: set) -> None:
    """Collects what the facts say, without empty fields and without lists of areas to cover."""
    if value in (None, "", [], {}):
        return
    if isinstance(value, dict):
        for k, v in value.items():
            item = find_item(spec, k)
            if item and v not in (None, "", [], {}):
                stated.add(item.id)
            _flatten(spec, v, str(k), words, stated)
    elif isinstance(value, list):
        for v in value:
            _flatten(spec, v, key, words, stated)
    elif not _SCOPE_KEY.search(key):
        words.append(f"{key} {value}")


def _supported_items(spec: CyberFrameworkSpec, facts: Dict[str, Any]) -> set:
    words: List[str] = []
    supported: set = set()
    _flatten(spec, facts, "", words, supported)
    raw = "\n".join(words)
    supported |= set(item_scores_from_text(spec, raw))
    text = f" {_plain(raw)} "
    # The name of an area is not a fact about it.
    names = [n for p in spec.practices for n in (p.id, p.name)] + [n for d in spec.domains for n in (d.display_name, d.code, d.key)]
    for name in sorted({_plain(n) for n in names}, key=len, reverse=True):
        if name:
            text = text.replace(f" {name} ", " ")
    codes = {_plain(n) for n in names}
    for step in spec.interview_steps:
        domain = spec.domain_by_key.get(step.get("area_key"))
        covered = step_item_ids(spec, step) or ([p.id for p in spec.practices if p.domain_key == domain.key] if domain else [])
        keywords = [k for k in map(_plain, step.get("keywords") or ()) if k and k not in codes and len(k) > 1]
        if any(re.search(rf" {re.escape(k)}{'[a-z]*' if len(k) > 3 else ''} ", text) for k in keywords):
            supported.update(covered)
    return supported


def _facts_for(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The intake facts kept for this new assessment, or None when there are none to check against."""
    kept = _kept()
    if not kept or kept.get("workbook") or not _is_for(spec, kept, data):
        return None
    return kept.get("facts") or {}


def _is_for(spec: CyberFrameworkSpec, kept: Dict[str, Any], data: Dict[str, Any]) -> bool:
    """Whether the facts belong to this assessment. The author may shorten the name: "GridCore Energy" for "GridCore Energy Systems"."""
    ours, theirs = f" {_organization(data)} ", f" {kept.get('organization') or ''} "
    if kept.get("schema_type") != spec.schema_type:
        return False
    if not theirs.strip():
        return not kept.get("workbook")
    return bool(ours.strip()) and (ours in theirs or theirs in ours)


def restore_workbook_ratings(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> bool:
    """Puts the ratings and measurements of the imported workbooks back. The author adds only what the other files state.

    Returns whether anything the author wrote was replaced or left out."""
    from .update import parse_metrics_from_text

    kept = _kept()
    if not kept or not kept.get("workbook") or not _is_for(spec, kept, data):
        return False
    workbook = kept["workbook"]
    words: List[str] = []
    stated: set = set()
    _flatten(spec, kept.get("facts") or {}, "", words, stated)
    raw = "\n".join(words)
    stated |= set(item_scores_from_text(spec, raw))
    changed = False

    saved = {r["id"]: r for r in workbook.get(spec.items_key) or [] if isinstance(r, dict) and r.get("id")}
    rated = {i for i, r in saved.items() if r.get("current_score") is not None}
    rows: Dict[str, Dict[str, Any]] = {}
    for row in data.get(spec.items_key) or []:
        item = find_item(spec, row.get("id") or row.get(spec.item_name_field)) if isinstance(row, dict) else None
        if item is None:
            continue
        if item.id in rated:
            ours = saved[item.id]
            changed = changed or row.get("current_score") != ours["current_score"]
            row = {**row, **{k: v for k, v in ours.items() if v not in (None, "", [], {})}}
            if not ours.get("score_source"):  # says that the score comes from practice answers
                row.pop("score_source", None)
        elif item.id not in stated and row.get("current_score") not in (None, ""):
            changed = True
            row = {**row, "assessed": False, "current_score": None, "current_maturity": ""}
            for field in ("current_dimensions", "score_source"):
                row.pop(field, None)
        rows[item.id] = row
    changed = changed or bool(rated - set(rows))
    data[spec.items_key] = [*rows.values(), *(r for i, r in saved.items() if i not in rows)]
    data[spec.responses_key] = workbook.get(spec.responses_key) or []

    if not _DIMENSION_FACT.search(json.dumps(kept.get("facts") or {}, ensure_ascii=False)):
        changed = changed or bool(data.get("dimension_assessments")) != bool(workbook.get("dimension_assessments"))
        data["dimension_assessments"] = workbook.get("dimension_assessments") or []

    measured = {k: v for k, v in (workbook.get("operational_kpis") or {}).items() if v not in (None, "")}
    from_files = {k.split(".", 1)[1] for k in parse_metrics_from_text(spec, raw.replace("_", " ")) if k.startswith("operational_kpis.")}
    known = set(spec.operational_kpis())
    written = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    data["operational_kpis"] = {**{k: v for k, v in written.items() if k not in known or k in from_files}, **measured}
    changed = changed or bool({k for k, v in written.items() if v not in (None, "")} - set(data["operational_kpis"]))

    domains = data.get(spec.domains_key) if isinstance(data.get(spec.domains_key), dict) else {}
    ours_by_key = workbook.get(spec.domains_key) or {}
    for key, block in domains.items():
        if not isinstance(block, dict):
            continue
        ours = ours_by_key.get(key) if isinstance(ours_by_key.get(key), dict) else {}
        for field in known & set(block):
            if field not in data["operational_kpis"]:
                block.pop(field)
        block.update({k: v for k, v in ours.items() if k in known and v not in (None, "")})
        level = ours.get("maturity") or ""
        if block.get("maturity") and block["maturity"] != level:
            changed = changed or not level
            block["maturity"] = level  # an area without a level gets one from its rated items
        block.pop("suggested_score", None)
    if changed:
        logger.info("%s: kept the ratings of the imported workbooks instead of the ones the author wrote", spec.short_name)
    return changed


_NOT_ASSESSED = re.compile(r"\bnot (?:been )?(?:assessed|rated|evaluated|covered)\b|\bunassessed\b|\bno (?:evidence|data|information)\b", re.IGNORECASE)


def clear_levels_of_unassessed_areas(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> List[str]:
    """Takes the lowest level away from areas whose own text says that they were not assessed. Unrated is not zero."""
    domains = data.get(spec.domains_key) if isinstance(data.get(spec.domains_key), dict) else {}
    rated = set()
    for row in data.get(spec.items_key) or []:
        item = find_item(spec, row.get("id") or row.get(spec.item_name_field)) if isinstance(row, dict) else None
        if item and row.get("current_score") not in (None, ""):
            rated.add(item.domain_key)
    kpis = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    lowest = spec.score_to_level_fn(spec.score_min)
    cleared: List[str] = []
    for key, block in domains.items():
        if not isinstance(block, dict) or key in rated or block.get("maturity") not in (lowest, "", None) or not _NOT_ASSESSED.match(str(block.get("findings") or "").strip()):
            continue
        had_level = bool(block.get("maturity"))
        block.update(maturity="", findings="")
        for field in set(spec.operational_kpis()) & set(block):
            if re.fullmatch(r"0+(?:\.0+)?\s*%?", str(block[field]).strip()):
                block.pop(field)
                kpis.pop(field, None)
        if had_level:
            cleared.append(spec.domain_display_names.get(key, key))
    return cleared


_DIMENSION_FACT = re.compile(r"dimension|\b(?:governance|process|people|automation|metrics)\b\W{0,3}(?:(?:score|rating|is|at|of)\W+)*[0-4](?:\.\d+)?\b(?!\s*%)", re.IGNORECASE)


def drop_invented_dimensions(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> bool:
    """Leaves out five-dimension scores when the intake facts state none. They also set the score that unrated items of the area inherit."""
    facts = _facts_for(spec, data)
    if facts is None or _DIMENSION_FACT.search(json.dumps(facts, ensure_ascii=False)):
        return False
    found = bool(data.get("dimension_assessments"))
    data["dimension_assessments"] = []
    for row in data.get(spec.items_key) or []:
        if isinstance(row, dict):
            for field in ("current_dimensions", "target_dimensions"):
                found = bool(row.pop(field, None)) or found
    return found


def _client_measurements(spec: CyberFrameworkSpec, facts: Dict[str, Any]) -> Dict[str, Any]:
    """The operational KPIs the intake facts state, under this tool's own names. Goals and target figures are left out."""
    from .field_names import use_standard_field_names
    from .parsing import kpi_range_issue, parse_kpi_value
    from .update import parse_metrics_from_text

    pairs: Dict[str, Any] = {}
    words: List[str] = []

    def walk(value: Any, key: str) -> None:
        if value in (None, "", [], {}) or _SCOPE_KEY.search(key) or re.search(r"target|benchmark", key, re.IGNORECASE):
            return
        if isinstance(value, dict):
            name = value.get("name") or value.get("metric") or value.get("kpi")
            if isinstance(name, str) and value.get("value") not in (None, ""):
                walk(value["value"], name)
                return
            for k, v in value.items():
                walk(v, str(k))
        elif isinstance(value, list):
            for v in value:
                walk(v, key)
        elif not isinstance(value, bool):
            if len(re.findall(r"\d+(?:\.\d+)?", str(value))) == 1:  # a text with several figures says itself what each one is
                pairs.setdefault(re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_"), value)
            # A sentence is read as it is: a label in front of "68% MFA coverage" hides which figure is whose.
            sentence = isinstance(value, str) and re.search(r"[a-z]{3,}.*\s", value.strip(), re.IGNORECASE) and re.search(r"\d", value)
            words.append(value if sentence else f"{key.replace('_', ' ')} {value}")

    walk(facts, "")
    named = {"operational_kpis": pairs}
    use_standard_field_names(spec, named)
    known = set(spec.operational_kpis())
    from_text = {k.split(".", 1)[1]: v for k, v in parse_metrics_from_text(spec, "\n".join(words)).items() if k.startswith("operational_kpis.")}
    found = {**from_text, **{k: v for k, v in named["operational_kpis"].items() if k in known}}
    return {
        k: f"{v:g}%" if isinstance(v, (int, float)) and k.endswith("_percentage") else v
        for k, v in found.items() if parse_kpi_value(k, v) is not None and not kpi_range_issue(k, v)
    }


def add_client_measurements(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> List[str]:
    """Saves the client's own figures that the author left out. Without them, that area's score was checked against nothing."""
    from .parsing import parse_kpi_value
    from .update import set_kpi_value

    facts = _facts_for(spec, data)
    if not facts:
        return []
    saved = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    added = []
    for kpi, value in _client_measurements(spec, facts).items():
        block = (data.get(spec.domains_key) or {}).get(spec.kpi_domain_map.get(kpi, ("", ""))[0])
        in_block = block.get(kpi) if isinstance(block, dict) else None
        if parse_kpi_value(kpi, saved.get(kpi)) is None and parse_kpi_value(kpi, in_block) is None:
            set_kpi_value(spec, data, kpi, value)
            added.append(kpi)
    if added:
        logger.info("%s: added the client's figures that the author left out: %s", spec.short_name, ", ".join(added))
    return added


def _items_rated_by_client(spec: CyberFrameworkSpec, value: Any) -> set:
    """Items the facts give a score or level under their own ID or name. "mfa: 78%" is a measurement, not a rating of ACCESS-1."""
    rated: set = set()
    if isinstance(value, list):
        for v in value:
            rated |= _items_rated_by_client(spec, v)
    elif isinstance(value, dict):
        for k, v in value.items():
            item = find_item(spec, k)
            text = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
            if item and _plain(k) in (_plain(item.id), _plain(item.name)) and "%" not in text and re.search(r"\d", text):
                rated.add(item.id)
            rated |= _items_rated_by_client(spec, v)
    return rated


def _client_gave_a_rating(spec: CyberFrameworkSpec, facts: Dict[str, Any]) -> bool:
    """Whether the client stated a rating of their own, not just the words "C2M2 v2.1 Self-Assessment" in the scope or a file name."""
    words: List[str] = []
    _flatten(spec, facts, "", words, set())
    return bool(_SELF_RATING.search(_FRAMEWORK_VERSION.sub("", "\n".join(words))))


def align_scores_with_evidence(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> List[str]:
    """Lowers an author's score to what the client's measurements suggest, where it is clearly above that.

    The client gave measurements and no rating, so the score is this tool's own. It must not be MIL2 in the report and MIL0
    when the user then asks for an objective rating of the same figures. A rating the client stated is never changed."""
    from .validation import evaluate_operational_kpis, has_captured_value, suggest_rating

    facts = _facts_for(spec, data)
    if facts is None:
        return []
    words: List[str] = []
    _flatten(spec, facts, "", words, set())
    stated = _items_rated_by_client(spec, facts)
    raw = "\n".join(words)
    if _client_gave_a_rating(spec, facts):
        logger.info("%s: the client gave a rating of their own, so the scores are left as they are", spec.short_name)
        return []
    stated |= set(item_scores_from_text(spec, raw)) | set(evaluate_practices(spec, data)["items"])
    # Only the measurements, each in its own domain, so that no score of the author's takes part.
    measured: Dict[str, Dict[str, Any]] = {}
    for row in evaluate_operational_kpis(spec, data):
        if row.get("domain_data_key"):
            measured.setdefault(row["domain_data_key"], {})[row["field"]] = row["raw_value"]
    if not measured:
        return []
    only_kpis = {"document_metadata": data.get("document_metadata") or {}, spec.domains_key: measured}
    suggested = {r["domain_key"]: r["suggested_score"] for r in suggest_rating(spec, json_content=only_kpis)["area_ratings"] if r["confidence"] == "Medium"}
    lowered: List[str] = []
    for row in data.get(spec.items_key) or []:
        item = find_item(spec, row.get("id") or row.get(spec.item_name_field)) if isinstance(row, dict) else None
        score = row.get("current_score") if item else None
        if item and score is None and has_captured_value(row.get("current_maturity")):
            score = spec.label_to_score_fn(str(row["current_maturity"]), spec.score_min)  # a level without a score counts as one in the report
        if not item or item.id in stated or not isinstance(score, (int, float)) or isinstance(score, bool):
            continue
        limit = suggested.get(item.domain_key)
        if limit is not None and score - limit >= 0.4:
            row.update(current_score=limit, current_maturity=spec.score_to_level_fn(limit))
            lowered.append(f"{item.id} {score:g} -> {limit:g}")
    items_lowered = {spec.practice_by_id[i.split(" ")[0]].domain_key for i in lowered}
    for domain_key, limit in suggested.items():
        block = (data.get(spec.domains_key) or {}).get(domain_key)
        if not isinstance(block, dict):
            continue
        if domain_key in items_lowered:
            block["maturity"] = ""  # worked out again from the items
            block.pop("suggested_score", None)
        elif has_captured_value(block.get("maturity")):
            # Items without a rating of their own take the domain's level, so it is held to the same limit.
            score = spec.domain_rating_score(block)
            if score is not None and score - limit >= 0.4:
                block.update(maturity=spec.score_to_level_fn(limit), suggested_score=limit)
                lowered.append(f"{domain_key} {score:g} -> {limit:g}")
            elif not block.get("suggested_score") and block["maturity"] == spec.score_to_level_fn(limit):
                block["suggested_score"] = limit  # an agent that sends the assessment again leaves it out, and 1.45 became 1.00
    if lowered:
        logger.info("%s: scores lowered to what the measurements suggest: %s", spec.short_name, ", ".join(lowered))
    return lowered


def drop_invented_responses(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> List[str]:
    """Leaves out practice answers the client never gave. "MFA is at 70%" is a measurement, not "ACCESS-1a: Largely Implemented"."""
    facts = _facts_for(spec, data)
    responses = data.get(spec.responses_key)
    if facts is None or not responses:
        return []
    given = json.dumps(facts, ensure_ascii=False).lower()

    def invented(item_id: Any) -> bool:
        return not re.search(rf"(?<![a-z0-9]){re.escape(str(item_id or '').lower())}(?![a-z0-9])", given)

    if isinstance(responses, dict):
        dropped = [str(k) for k in responses if invented(k)]
        data[spec.responses_key] = {k: v for k, v in responses.items() if str(k) not in dropped}
    elif isinstance(responses, list):
        dropped = [str(r.get("id")) for r in responses if isinstance(r, dict) and invented(r.get("id"))]
        data[spec.responses_key] = [r for r in responses if not (isinstance(r, dict) and invented(r.get("id")))]
    else:
        return []
    if dropped:
        for row in data.get(spec.items_key) or []:
            if isinstance(row, dict):
                row.pop("score_source", None)
        logger.info("%s: not saving practice answers the client did not give: %s", spec.short_name, ", ".join(dropped))
    return dropped


def drop_unsupported_scores(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """The assessment without scores for items the intake facts say nothing about, and the IDs of those items."""
    facts = _facts_for(spec, data)
    if facts is None:
        return data, []
    supported = _supported_items(spec, facts)
    supported |= set(evaluate_practices(spec, data)["items"])  # answered subcategory by subcategory
    dropped: List[str] = []
    for row in data.get(spec.items_key) or []:
        item = find_item(spec, row.get("id") or row.get(spec.item_name_field)) if isinstance(row, dict) else None
        if item is None or item.id in supported or row.get("current_score") in (None, ""):
            continue
        row.update(assessed=False, current_score=None, current_maturity="", current_situation="")
        for field in ("current_dimensions", "evidence", "confidence"):
            row.pop(field, None)
        dropped.append(item.id)
    if not _client_gave_a_rating(spec, facts):
        # A level left on the area itself would still be scored: "Tier 1" for a function whose only category is unrated.
        with_facts = {spec.practice_by_id[i].domain_key for i in supported if i in spec.practice_by_id}
        for key, block in (data.get(spec.domains_key) or {}).items():
            if isinstance(block, dict) and key in spec.domain_by_key and key not in with_facts and block.get("maturity"):
                block["maturity"] = ""
                block.pop("suggested_score", None)
                dropped.append(spec.domain_display_names.get(key, key))
    if dropped:
        logger.info("%s: not saving scores without a source fact: %s", spec.short_name, ", ".join(dropped))
    return data, dropped
