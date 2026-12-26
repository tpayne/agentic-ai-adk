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
_SCOPE_KEY = re.compile(r"scope|focus|requested|omit|exclu|area|goal|instruction", re.IGNORECASE)


def _plain(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _organization(data: Any) -> str:
    return _plain(((data or {}).get("document_metadata") or {}).get("organization_name")) if isinstance(data, dict) else ""


def remember_source_facts(spec: CyberFrameworkSpec, feedback: Any) -> None:
    """Stores the intake facts of a new assessment. An update of a saved one, or an imported workbook, needs no check."""
    from .json_store import load_master_json

    forget_source_facts()
    issues = feedback.get("issues") or feedback.get("data") if isinstance(feedback, dict) else feedback
    for issue in issues if isinstance(issues, list) else []:
        meta = issue.get("metadata") if isinstance(issue, dict) else None
        facts = meta.get("extracted_requirements") if isinstance(meta, dict) else None
        if not isinstance(facts, dict) or not facts or meta.get("workbook_imported"):
            continue
        org = _plain(facts.get("organization_name")) or _organization(facts)
        if not org or _organization(load_master_json(spec)) == org:
            return
        with open(paths.output_path(FACTS_FILENAME), "w", encoding="utf-8") as f:
            json.dump({"schema_type": spec.schema_type, "organization": org, "facts": facts}, f, ensure_ascii=False)
        return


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


def drop_unsupported_scores(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """The assessment without scores for items the intake facts say nothing about, and the IDs of those items."""
    try:
        with open(paths.output_path(FACTS_FILENAME), encoding="utf-8") as f:
            kept: Optional[Dict[str, Any]] = json.load(f)
    except (OSError, ValueError):
        return data, []
    if not isinstance(kept, dict) or kept.get("schema_type") != spec.schema_type or kept.get("organization") != _organization(data):
        return data, []
    supported = _supported_items(spec, kept.get("facts") or {})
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
    if dropped:
        logger.info("%s: not saving scores without a source fact: %s", spec.short_name, ", ".join(dropped))
    return data, dropped
