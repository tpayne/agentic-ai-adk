"""Process JSON persistence + structural validation.

validate_process_json runs two complementary checks: process_schema.json
(a real JSON Schema, checked via jsonschema) for structural/type shape, plus
the hand-rolled checks below for the one rule JSON Schema alone can't express
-- that every process_step's "dependencies" actually names a real
step_name elsewhere in the same document. Neither replaces the other.
"""

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit import paths
from process_toolkit.schema.template_loader import load_template_file, validate_against_schema

logger = logging.getLogger("ProcessArchitect.ProcessJson")

PROCESS_JSON_FILENAME = "process_data.json"
# Written by the design pipeline (design_json.py) -- kept here, not there,
# so detect_schema_type_from_disk below (needed regardless of which schema
# is active) has no import-cycle back into design_json.py.
DESIGN_JSON_FILENAME = "design_data.json"


def detect_schema_type_from_disk() -> str:
    """"design" only when design_data.json exists AND process_data.json
    does NOT -- i.e. an unambiguous design-only workspace. Every other
    case (only process exists, both exist, or neither exists) resolves to
    "process"."""
    design_path = paths.output_path(DESIGN_JSON_FILENAME)
    process_path = paths.output_path(PROCESS_JSON_FILENAME)
    if os.path.exists(design_path) and not os.path.exists(process_path):
        return "design"
    return "process"


# One-item example lists give the generating agent a concrete structural
# hint for every list/object field (rather than a bare `[]`/`""`), so it
# naturally lands on the keys the docgen renderers actually expect instead
# of improvising an internally-consistent but mismatched shape.
PROCESS_TEMPLATE: Dict[str, Any] = {
    "process_name": "",
    "version": "1.0",
    "introduction": "",
    "purpose": "",
    "scope": "",
    "process_owner": "",
    "industry_sector": "",
    "stakeholders": [{"stakeholder_name": "", "role": "", "responsibilities": []}],
    "process_steps": [{
        "step_name": "",
        "description": "",
        "responsible_party": "",
        "estimated_duration": "",
        "deliverables": [""],
        "inputs": [""],
        "outputs": [""],
        "dependencies": [""],
        "success_criteria": [""],
        "purpose": "",
        "scope": "",
        "process_owner": "",
        "process_triggers": [""],
        "process_end_conditions": [""],
        "step_risks_and_controls": [{"risk": "", "control": ""}],
        "governance_requirements": [""],
        "change_management": [{"change_request_process": "", "versioning_rules": ""}],
        "continuous_improvement": [{"review_frequency": "", "improvement_inputs": [""]}],
    }],
    "process_goals": [],
    "system_requirements": [{"name": "", "details": ""}],
    "tools_summary": [{"category": "", "tools": []}],
    "metrics": [{"name": "", "description": "", "measurement_frequency": "", "target": ""}],
    "critical_success_factors": [{"name": "", "description": ""}],
    "critical_failure_factors": [{"name": "", "description": ""}],
    "constraints": [],
    "assumptions": [],
    "process_triggers": [],
    "process_end_conditions": [],
    "risks_and_controls": [{"risk": "", "control": ""}],
    "governance_requirements": [],
    "change_management": [{"change_request_process": "", "versioning_rules": ""}],
    "continuous_improvement": [{"review_frequency": "", "improvement_inputs": []}],
    "reporting_and_analytics": [{"metric": "", "description": ""}],
    "requirements_register": [],
    "appendix": {},
}


def load_process_template() -> Dict[str, Any]:
    return load_template_file("process_template.json", PROCESS_TEMPLATE)


def load_master_process_json() -> Dict[str, Any]:
    """Returns the existing baseline if present, else the empty template --
    load_master_process_json ALWAYS returns a valid JSON object, the
    generator never needs to construct one from scratch."""
    path = paths.output_path(PROCESS_JSON_FILENAME)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            logger.debug("Loaded existing baseline from %s.", path)
            return data
        except Exception:
            logger.exception(
                "Existing baseline at %s exists but could not be read -- falling back to the empty "
                "template. Any un-persisted work in that file is NOT reflected in what gets returned.",
                path,
            )
    else:
        logger.debug("No baseline at %s -- falling back to the empty template.", path)
    return load_process_template()


def load_full_process_context() -> Dict[str, Any]:
    """Same content as load_master_process_json -- kept as a separate name
    for the consultant/scenario agents."""
    return load_master_process_json()


# Minimum content lengths (characters) below which a field is a bare
# placeholder-grade sentence rather than real documentation -- "required"
# alone wasn't enough: a live run persisted step_name/responsible_party/
# description=<one short clause> for every step (e.g. "Teams execute
# iterations synchronized by Scrum of Scrums...", ~115 chars) while every
# other field in the same document was fully populated, producing a
# document that reads like a summary, not a process doc. Calibrated well
# below a real, human-reviewed reference document's own shortest fields
# (its shortest process_step description was 354 chars; purpose/
# introduction/scope were all 800+) so this never rejects genuinely
# complete content, only the bare-clause failure mode actually observed.
MIN_STEP_DESCRIPTION_CHARS = 150
MIN_NARRATIVE_FIELD_CHARS = 300


def validate_process_json(json_content: Any) -> Dict[str, Any]:
    issues: List[Dict[str, str]] = []

    if not isinstance(json_content, dict):
        return {"valid": False, "issues": [{"location": "$", "issue": "Input is not a JSON object"}]}

    issues.extend(validate_against_schema(json_content, "process_schema.json"))

    for field in ("process_name", "process_steps"):
        if field not in json_content:
            issues.append({"location": field, "issue": f"Missing required field '{field}'"})

    for field in ("purpose", "introduction", "scope"):
        value = json_content.get(field)
        if isinstance(value, str) and 0 < len(value) < MIN_NARRATIVE_FIELD_CHARS:
            issues.append({
                "location": field,
                "issue": (
                    f"'{field}' is too thin ({len(value)} chars, need {MIN_NARRATIVE_FIELD_CHARS}+) -- "
                    "write several full sentences covering context, rationale, and impact, not one "
                    "short clause."
                ),
            })

    steps = json_content.get("process_steps")
    step_names = set()
    if isinstance(steps, list):
        for i, step in enumerate(steps):
            loc = f"process_steps[{i}]"
            if not isinstance(step, dict):
                issues.append({"location": loc, "issue": "Each process step must be an object"})
                continue
            if not step.get("step_name"):
                issues.append({"location": f"{loc}.step_name", "issue": "step_name is required"})
            else:
                step_names.add(step["step_name"])
            if not step.get("responsible_party"):
                issues.append({"location": f"{loc}.responsible_party", "issue": "responsible_party is required"})
            description = step.get("description")
            if not description:
                issues.append({"location": f"{loc}.description", "issue": "description is required"})
            elif not isinstance(description, str):
                issues.append({"location": f"{loc}.description", "issue": "description must be a string"})
            elif len(description) < MIN_STEP_DESCRIPTION_CHARS:
                issues.append({
                    "location": f"{loc}.description",
                    "issue": (
                        f"description is too thin ({len(description)} chars, need "
                        f"{MIN_STEP_DESCRIPTION_CHARS}+) -- explain what happens in this step, how, "
                        "and what it produces, not just a one-clause summary."
                    ),
                })
    elif "process_steps" in json_content:
        issues.append({"location": "process_steps", "issue": "process_steps must be a list"})

    if isinstance(steps, list):
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            deps = step.get("dependencies") or []
            if isinstance(deps, str):
                deps = [deps]
            for dep in deps:
                if dep not in step_names:
                    issues.append({
                        "location": f"process_steps[{i}].dependencies",
                        "issue": f"Dependency '{dep}' does not match any step_name in this document",
                    })

    # A hard validation gate (like step_name/responsible_party above), not
    # just a prose request in the generating agent's instructions -- a
    # prose-only ask was not enough to stop a live model from emitting bare
    # {"id", "<name>"} objects with no description, leaving the rendered
    # Metrics/CSF/CFF/Reporting tables with a blank Description column.
    for field, name_key in (
        ("metrics", "metric"),
        ("critical_success_factors", "factor"),
        ("critical_failure_factors", "factor"),
        ("reporting_and_analytics", "report"),
    ):
        items = json_content.get(field)
        if not isinstance(items, list):
            continue
        for i, item in enumerate(items):
            loc = f"{field}[{i}]"
            if not isinstance(item, dict):
                continue
            if not item.get(name_key) and not item.get("name"):
                issues.append({"location": loc, "issue": f"'{name_key}' (or 'name') is required"})
            if not item.get("description"):
                issues.append({"location": f"{loc}.description", "issue": "description is required"})

    # DEBUG, not just persist_final_json's own INFO-level failure log: this
    # function is also called directly in Design_Agent's own
    # validate-then-retry loop (see process.hocon's "Call validate_process_json
    # ... repeat until valid"), so every attempt in that loop needs its own
    # trace -- otherwise only the FINAL persist (or final failure) is ever
    # visible, and "why did it take 3 tries" is unanswerable after the fact.
    if issues:
        logger.debug("validate_process_json found %d issue(s): %s", len(issues), issues)
    else:
        logger.debug("validate_process_json: valid.")

    return {"valid": len(issues) == 0, "issues": issues}


def persist_final_json(json_content: Any) -> str:
    if not json_content or (isinstance(json_content, dict) and len(json_content) == 0):
        logger.debug("persist_final_json called with no content -- nothing to do.")
        return "INFO: No JSON content provided, so nothing has been done."

    if isinstance(json_content, str):
        try:
            json_content = json.loads(json_content)
        except Exception as e:
            logger.warning("persist_final_json received a string that is not valid JSON: %s", e)
            return f"ERROR: Could not parse JSON content: {e}"

    validation = validate_process_json(json_content)
    if not validation["valid"]:
        # INFO, not WARNING: this fires on every mid-process validate-and-
        # retry attempt the generating agent makes, not just a final,
        # persistent failure -- confirmed directly as real console noise
        # during normal, ultimately-successful runs (the agent typically
        # self-corrects within a few retries). Still fully captured in the
        # log file at the default LOGLEVEL (INFO) for diagnosing "why does
        # the generated document look thin/wrong" after the fact -- it's
        # only the interactive console (fixed at WARNING+ regardless of
        # LOGLEVEL) that no longer shows it on every routine retry.
        logger.info("Design_Agent's JSON failed validation, nothing persisted: %s", validation["issues"])
        return f"ERROR: JSON failed validation: {validation['issues']}"

    path = paths.output_path(PROCESS_JSON_FILENAME)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(json_content, f, indent=2, ensure_ascii=False)
        logger.info("Persisted process JSON to %s (%d process_steps).", path, len(json_content.get("process_steps") or []))
        return f"SUCCESS: The file {path} was saved successfully."
    except Exception as e:
        logger.exception("Failed to write process JSON to %s.", path)
        return f"ERROR: Could not save process JSON: {e}"


def extract_valid_json(raw: str) -> Optional[Dict[str, Any]]:
    """Brace-balanced JSON object extractor for a possibly-noisy LLM string
    (leading/trailing commentary, markdown fences, trailing commas)."""
    raw = raw.strip()
    stack = []
    start_idx = None
    candidates = []
    for i, ch in enumerate(raw):
        if ch == "{":
            if not stack:
                start_idx = i
            stack.append("{")
        elif ch == "}":
            if stack:
                stack.pop()
                if not stack and start_idx is not None:
                    candidates.append(raw[start_idx:i + 1])
                    start_idx = None

    for block in sorted(candidates, key=len, reverse=True):
        try:
            return json.loads(block)
        except Exception:
            repaired = re.sub(r",\s*([\]}])", r"\1", block).replace("﻿", "")
            try:
                return json.loads(repaired)
            except Exception:
                continue
    return None
