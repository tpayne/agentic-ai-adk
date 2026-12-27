"""Checks that keep a saved assessment right, shared by the FinOps, ITSM, C2M2 and NIST CSF 2.0 assessments."""

from __future__ import annotations

import functools
import json
import logging
import os
import re
import shutil
from typing import Any, Callable, Dict, Iterable, List, Optional

logger = logging.getLogger("process_toolkit.assessment.guards")

_PRESET_FIELDS = {"preset", "weights", "weighting", "weight_preset", "weights_preset", "weighting_preset", "weighting_profile", "weight_profile"}


def restored_content(json_content: Any, is_saved_assessment: Callable[[Dict[str, Any]], bool], label: str) -> Any:
    """The saved assessment in the file that {"literal_json_path": ...} names, or json_content itself when it names none.

    An agent that typed a saved assessment again lost a rated area, so a restore passes only the file's path."""
    content = json_content
    if isinstance(content, str) and "literal_json_path" in content:
        try:
            content = json.loads(content)
        except ValueError:
            return json_content
    path = content.get("literal_json_path") if isinstance(content, dict) else None
    if not path:
        return json_content
    try:
        with open(str(path), "r", encoding="utf-8-sig") as f:
            saved = json.load(f)
    except (OSError, ValueError) as exc:
        raise ValueError(f"could not read {path}: {exc}") from exc
    if not isinstance(saved, dict) or not is_saved_assessment(saved):
        raise ValueError(f"{path} is not a saved {label} assessment")
    return saved


MERGE_AGAIN = "Nothing was saved. Correct the extractions that the message names and call the merge again with persist=True. Never save a version of your own."


def restore_only(persist: Callable[[Any], str]) -> Callable[[Any], str]:
    """The save tool of an import agent, which may only restore a saved file: what it imports is saved by the merge.

    CONFIRMED AS A REAL PRODUCTION BUG: an import agent typed the assessment itself, which skipped every check of the merge."""

    @functools.wraps(persist)
    def save(json_content: Any) -> str:
        content = json_content
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except ValueError:
                content = None
        path = content.get("literal_json_path") if isinstance(content, dict) else None
        if not isinstance(path, str) or not path.strip():
            logger.warning("%s: an import agent's own version was refused", persist.__name__)
            return f"ERROR: This tool only restores a saved file named by literal_json_path. {MERGE_AGAIN}"
        return persist({"literal_json_path": path})

    save.__doc__ = 'Restores a saved assessment file. json_content is only {"literal_json_path": "<path>"}, as next_step gives it.'
    return save


def saved_first(check: Callable[[Any], Dict[str, Any]], load: Callable[[], Any]) -> Callable[..., Dict[str, Any]]:
    """A check that agents may call, which reads the saved assessment whenever there is one.

    A reviewer passed a copy it had typed, and asked twice for a rating of 2.56 that the saved assessment does not have."""

    def run(json_content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        saved = load()
        named = isinstance(saved, dict) and (saved.get("document_metadata") or {}).get("organization_name")
        return check(saved if named or not isinstance(json_content, dict) or not json_content else json_content)

    run.__name__, run.__doc__ = check.__name__, check.__doc__
    return run


def restore_next_step(path: str, persist_tool: str) -> str:
    return f"Call {persist_tool} with json_content={json.dumps({'literal_json_path': path})}. It saves the file as it is; never type its content."


def _words(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def is_other_organization(saved: Any, new: Any) -> bool:
    old, now = _words(saved), _words(new)
    return bool(old and now) and old not in now and now not in old


def set_other_assessment_aside(schema_type: str, saved_organization: Any, organization_name: Any, reason: str) -> Optional[Dict[str, Any]]:
    """Keeps the saved assessment as a baseline when a new one is for another organization, which would inherit its data.

    None when it is the same organization or there is nothing to keep."""
    if not is_other_organization(saved_organization, organization_name):
        return None
    from .baselines import save_assessment_baseline

    kept = save_assessment_baseline(schema_type, f"{saved_organization} before {str(organization_name).strip()} {reason}")
    if kept.get("status") != "SUCCESS":
        return None
    return {
        "organization": saved_organization, "baseline_id": kept.get("baseline_id"), "label": kept.get("label"),
        "message": f"The saved assessment of {saved_organization} was kept as a baseline. Tell the user.",
    }


_ORGANIZATION_LABELS = {"organisation", "organization", "organisation name", "organization name"}


def other_organization_in_workbook(wb: Any, saved_organization: Any) -> str:
    """The organization an assessment workbook names on its cover or first question, when it is not the saved one."""
    if not saved_organization:
        return ""
    for ws in wb.worksheets:
        title = ws.title.lower()
        if "cover" not in title and "overview" not in title:
            continue
        answers: Optional[int] = None
        for row in ws.iter_rows(max_row=40, values_only=True):
            cells = [str(c).strip() if c is not None else "" for c in row]
            if answers is None and cells and cells[0].upper() in ("ID", "Q-ID"):
                answers = next((i for i, c in enumerate(cells) if re.match(r"client metric|(?:client\s+)?(?:response|answer)(?!\s*type)", c, re.IGNORECASE)), None)
            named = ""
            label = next((i for i, c in enumerate(cells[:2]) if c.rstrip(":").lower() in _ORGANIZATION_LABELS), None) if "cover" in title else None
            if label is not None:
                named = cells[label + 1] if label + 1 < len(cells) else ""
            elif answers is not None and cells and re.fullmatch(r"(?:[A-Z0-9]+-)?OV-01", cells[0]):
                named = cells[answers] if answers < len(cells) else ""
            if not named.startswith("<") and is_other_organization(saved_organization, named):  # "<Enter Organization>" is a blank
                return named
    return ""


def is_preset_field(path: str, weights_key: str) -> bool:
    """Whether a field update names the weighting preset, under whichever name an agent gave it."""
    root, _, rest = path.partition(".")
    return path in _PRESET_FIELDS or path in (weights_key, f"{weights_key}_preset") or (root == weights_key and rest in _PRESET_FIELDS)


def unused_field_problems(field_paths: Iterable[str], template: Dict[str, Any], data: Dict[str, Any], domains_key: str, known_paths: Iterable[str]) -> List[str]:
    """What is wrong with paths that no part of the assessment reads. Saving one would look like success and change nothing."""
    template_domains = template.get(domains_key) if isinstance(template.get(domains_key), dict) else {}
    saved_domains = data.get(domains_key) if isinstance(data.get(domains_key), dict) else {}
    known = sorted(set(known_paths))
    problems = []
    for path in field_paths:
        parts = str(path).split(".")
        if parts[0] in template or parts[0] in data:
            if parts[0] != domains_key or len(parts) < 2 or parts[1] in template_domains or parts[1] in saved_domains:
                continue
        near = [k for k in known if k.split(".")[-1] == parts[-1]]
        problems.append(f"'{path}' is not a field of this assessment" + (f"; use '{near[0]}'" if near else ""))
    return problems


def merged_value(saved: Any, new: Any) -> Any:
    """A section sent with only some of its fields updates those and keeps the rest."""
    if not isinstance(saved, dict) or not isinstance(new, dict):
        return new
    return {**saved, **{k: merged_value(saved.get(k), v) for k, v in new.items()}}


def flatten_sections(field_updates: Any, data: Dict[str, Any]) -> Any:
    """Field updates with a section sent as one value split into its fields.

    CONFIRMED AS A REAL PRODUCTION BUG: {"domains": {"rate_optimization": {...}}} replaced every domain, so a one-figure
    update erased the rest of the evidence and lowered the score."""
    if not isinstance(field_updates, dict):
        return field_updates
    flat: Dict[str, Any] = {}

    def _add(path: str, value: Any, saved: Any) -> None:
        # Names such as "GV.OC" hold dots themselves and cannot be part of a path.
        if isinstance(value, dict) and value and isinstance(saved, dict) and not any("." in str(k) for k in value):
            for key, inner in value.items():
                _add(f"{path}.{key}", inner, saved.get(key))
        else:
            flat[path] = value

    for path, value in field_updates.items():
        saved: Any = data
        for part in str(path).split("."):
            saved = saved.get(part) if isinstance(saved, dict) else None
        _add(str(path), value, saved)
    return flat


def drop_unknown_levels(merged: Dict[str, Any], domains_key: str, levels: Iterable[str]) -> None:
    """Clears ratings that name no level of the framework, such as "Basic", before they are checked or compared."""
    known = {str(level).lower(): str(level) for level in levels}
    summary = merged.get("executive_summary")
    if isinstance(summary, dict) and summary.get("overall_maturity") and str(summary["overall_maturity"]).strip().lower() not in known:
        summary["overall_maturity"], summary["maturity_score"] = "", None
    for domain in (merged.get(domains_key) if isinstance(merged.get(domains_key), dict) else {}).values():
        for field in ("maturity", "maturity_level"):
            if isinstance(domain, dict) and domain.get(field) and str(domain[field]).strip().lower() not in known:
                domain[field] = ""


def drop_unsupported_levels(merged: Dict[str, Any], domains_key: str, source_directory: str, rated_otherwise: Iterable[str] = ()) -> List[str]:
    """Clears the level of an area for which nothing was imported, unless the documents state such a level. Returns the areas.
    An area in `rated_otherwise` has figures of its own to be rated from.

    An extractor rated strategy "Defined" and suppliers "Initial" for a client whose files say nothing about either."""
    source = _files_text(source_directory).lower() if source_directory else ""
    if not source:
        return []
    dropped = []
    for key, domain in (merged.get(domains_key) if isinstance(merged.get(domains_key), dict) else {}).items():
        level = str((domain.get("maturity") or domain.get("maturity_level") or "") if isinstance(domain, dict) else "").strip().lower()
        if not level or re.search(rf"\b{re.escape(level)}\b", source):
            continue
        if key not in rated_otherwise and any(v not in (None, "", [], {}) for k, v in domain.items() if k not in ("maturity", "maturity_level", "recommendations", "evidence_confidence", "findings")):
            continue
        domain["maturity"] = ""
        domain.pop("maturity_level", None)
        dropped.append(key)
    return dropped


def dimension_scores_in(directory: str, labels: Dict[str, str]) -> List[Dict[str, Any]]:
    """Rows such as "Change (Platform team): Governance & Policy=2, Process & Workflow=1, ..." exactly as the documents give them.

    `labels` maps each dimension's name to its key. Extractors have dropped these rows or saved them in another shape."""
    rows = []
    for line in (_files_text(directory) if directory else "").splitlines():
        found = {key: re.search(rf"{re.escape(label)}\s*[=:]\s*([0-4](?:\.\d+)?)\b", line, re.IGNORECASE) for label, key in labels.items()}
        head = re.match(r"[\s*\-•]*([^:=(]+?)\s*(?:\(([^)]*)\))?\s*\**:", line)
        if head and all(found.values()):
            rows.append({"practice": head.group(1), "target_group": head.group(2) or "", "current_dimensions": {k: float(m.group(1)) for k, m in found.items()}})
    return rows


def _files_text(directory: str) -> str:
    """The words of the text and Word files in a folder, or "" when it holds others that this cannot read."""
    parts: List[str] = []
    try:
        for name in sorted(os.listdir(directory)):
            path, ext = os.path.join(directory, name), os.path.splitext(name)[1].lower()
            if name.startswith((".", "~$")) or not os.path.isfile(path):
                continue
            if ext in (".md", ".txt", ".csv", ".json"):
                with open(path, encoding="utf-8", errors="replace") as f:
                    parts.append(f.read())
            elif ext == ".docx":
                import docx
                document = docx.Document(path)
                parts += [p.text for p in document.paragraphs] + [c.text for t in document.tables for r in t.rows for c in r.cells]
            elif ext == ".pptx":
                from pptx import Presentation
                parts += [
                    shape.text_frame.text for slide in Presentation(path).slides for shape in slide.shapes if shape.has_text_frame
                ] + [c.text for slide in Presentation(path).slides for shape in slide.shapes if shape.has_table for r in shape.table.rows for c in r.cells]
            elif ext != ".xlsx":
                return ""
    except Exception:  # an unreadable file only means that the claim cannot be checked
        return ""
    return "\n".join(parts)


def record_self_assessment(
    merged: Dict[str, Any], extractions: Iterable[Any], domains_key: str, levels: Iterable[str] = (), source_directory: str = "",
) -> None:
    """Keeps the ratings the client's own documents state, which recalculating the scores replaces.

    Without them a suggested rating was compared with our own calculated one, so every claim came out as confirmed.
    A workbook's ratings are calculated from its answers, so they are not a claim. Nor is a level the framework does not have, or one the
    documents never mention: an agent wrote "Basic, 1.5" for a client that had not rated itself."""
    known = {str(level).lower() for level in levels}
    source = _files_text(source_directory).lower() if source_directory else ""

    def is_claim(label: Any) -> bool:
        word = str(label or "").strip().lower()
        return bool(word) and (not known or word in known) and (not source or bool(re.search(rf"\b{re.escape(word)}\b", source)))

    overall: Any = None
    score: Any = None
    domains: Dict[str, str] = {}
    for ext in extractions:
        if not isinstance(ext, dict) or '"metric_raw"' in json.dumps(ext, default=str):
            continue
        summary = ext.get("executive_summary") if isinstance(ext.get("executive_summary"), dict) else {}
        label, number = summary.get("overall_maturity"), summary.get("maturity_score")
        stated = number is not None and (not source or bool(re.search(rf"(?<![\d.]){re.escape(str(number))}(?![\d%]|\.\d)", source)))
        if is_claim(label) or (not label and stated):
            overall, score = overall or label, score or (number if stated else None)
        for key, domain in (ext.get(domains_key) if isinstance(ext.get(domains_key), dict) else {}).items():
            label = (domain.get("maturity") or domain.get("maturity_level")) if isinstance(domain, dict) else None
            if is_claim(label):
                domains.setdefault(key, str(label))
    if overall or score or domains:
        meta = merged["assessment_metadata"] = merged.get("assessment_metadata") if isinstance(merged.get("assessment_metadata"), dict) else {}
        meta["self_assessment"] = {"overall_maturity": overall or "", "maturity_score": score, "domains": domains}


def self_assessment(data: Dict[str, Any]) -> Dict[str, Any]:
    meta = data.get("assessment_metadata") if isinstance(data.get("assessment_metadata"), dict) else {}
    own = meta.get("self_assessment") if isinstance(meta.get("self_assessment"), dict) else {}
    return {**own, "domains": own.get("domains") if isinstance(own.get("domains"), dict) else {}}


def files_note(asked: Dict[str, bool], made: Dict[str, Any], folder_has: Callable[[str], bool]) -> str:
    """Which files an update wrote, in words. An agent named a report and a scorecard that nobody had generated."""
    names = {"docx": "Word report", "pptx": "PowerPoint deck", "xlsx": "Excel workbook"}
    ok = {k: str(v) for k, v in made.items() if asked.get(k) and v and not re.match(r"\s*error", str(v), re.IGNORECASE)}
    written = [f"{names[k]} ({re.split(r'[\\/]', m.group(0))[-1] if (m := re.search(r'[^:]*[.]' + k, v)) else k})" for k, v in ok.items()]
    failed = [names[k] for k in names if asked.get(k) and k not in ok]
    stale = [names[k] for k in names if not asked.get(k) and folder_has(k)]
    absent = [names[k] for k in names if not asked.get(k) and k not in ok and not folder_has(k)]
    return " ".join(filter(None, [
        f"Files written: {', '.join(written)}. Name only these." if written else "No file was written. Do not say that any was.",
        f"Could not be written: {', '.join(failed)}." if failed else "",
        f"Not requested, so not written: {', '.join(absent)}." if absent else "",
        f"Not rebuilt, so it still shows the earlier values: {', '.join(stale)}." if stale else "",
    ]))


def with_both_percent_signs(text: str) -> str:
    """"10-15%" as "10% - 15%". Read as written, the range came out as a flat 15%."""
    return re.sub(r"(?<![\w$.,-])(\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(?=\d+(?:\.\d+)?\s*%)", r"\1% - ", text)


def issue_text(issue: Any) -> str:
    return f"{issue.get('location') or '$'}: {issue.get('issue')}" if isinstance(issue, dict) else str(issue)


def delete_chart_folder(folder: Any) -> None:
    if folder:
        shutil.rmtree(str(folder), ignore_errors=True)
