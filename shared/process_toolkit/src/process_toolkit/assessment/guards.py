"""Checks that keep a saved assessment right, shared by the FinOps, ITSM, C2M2 and NIST CSF 2.0 assessments."""

from __future__ import annotations

import json
import logging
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


def issue_text(issue: Any) -> str:
    return f"{issue.get('location') or '$'}: {issue.get('issue')}" if isinstance(issue, dict) else str(issue)


def delete_chart_folder(folder: Any) -> None:
    if folder:
        shutil.rmtree(str(folder), ignore_errors=True)
