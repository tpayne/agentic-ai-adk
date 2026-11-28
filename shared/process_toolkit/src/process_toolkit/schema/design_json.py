"""Design-document JSON persistence + lightweight structural validation.
Design-schema counterpart to process_json.py -- same save/load/template-
fallback shape, validating against the structural essentials (document_
metadata's required fields, document_type enum, the conditional high_level_
design/low_level_design requirement) rather than a full JSON-Schema document.
"""

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit import paths
from process_toolkit.schema.process_json import DESIGN_JSON_FILENAME
from process_toolkit.schema.template_loader import load_template_file, validate_against_schema

logger = logging.getLogger("ProcessArchitect.DesignJson")

# One-item example shapes restore real key names/types (rather than a bare
# `{}`/`[]`) so the generating agent naturally lands on what the docgen
# renderers actually expect, instead of improvising an internally-
# consistent but mismatched shape (confirmed against real generated
# documents: "context_statement" instead of business_context's own
# "purpose", "strategic_objectives" instead of "objectives",
# "hld_component_name" instead of low_level_design.components[]'s own
# "component_name", a dict-of-categories instead of governance_
# requirements'/continuous_improvement's own flat-list shapes, and a bare
# string instead of an array for architecture_analysis's strengths/
# weaknesses/risks -- none harmless; compliance_and_standards rendered
# nothing at all under the mismatched shape). The docgen renderers were
# separately hardened to also tolerate the divergent shapes already
# observed, so a document generated under the old template improves too,
# without needing to regenerate.
DESIGN_TEMPLATE: Dict[str, Any] = {
    "document_metadata": {
        "document_id": "",
        "document_type": "",
        "system_name": "",
        "title": "",
        "version": "1.0",
        "status": "draft",
    },
    "business_context": {
        "purpose": "",
        "scope": "",
        "objectives": [],
        "business_drivers": [],
        "assumptions": [],
        "constraints": [],
    },
    "architecture_description": {
        "stakeholders": [{"stakeholder_name": "", "role": "", "concerns": [], "responsibilities": []}],
        "concerns": [],
        "viewpoints": [
            {
                "viewpoint_name": "", "description": "", "stakeholders_addressed": [],
                "concerns_addressed": [], "modeling_conventions": "", "applicable_standard": "",
            }
        ],
        "views": [{"view_name": "", "viewpoint_ref": "", "description": "", "diagrams": [], "elements": []}],
        "architecture_analysis": [
            {
                "title": "",
                "description": "",
                "strengths": [],
                "weaknesses": [],
                "risks": [],
                "alternatives": [],
                "recommendation": "",
            }
        ],
    },
    # A numbered, traceable record of each major architectural choice --
    # distinct from architecture_analysis above, which is the REASONING
    # (strengths/weaknesses/alternatives/recommendation for one approach);
    # an entry here is the actual DECISION that reasoning led to, so a
    # later reader can find "why does this design use X" by id ("see
    # ADR-002") instead of re-reading prose to reconstruct it.
    # "alternatives_considered" pulls directly from the corresponding
    # architecture_analysis entry's own "alternatives"/"strengths"/
    # "weaknesses" -- this is persisting a decision already being
    # reasoned about, not a new reasoning step.
    #
    # Deliberately has NO "status" or "date" field -- the GCP port's own
    # design_document_schema.json documents EXACTLY this shape being
    # removed once already (id/title/status/context/decision/
    # consequences/alternatives_considered/date/decided_by), because
    # framing this as a record of a decision MEETING produced fabricated
    # dates and approvers: the generating agent has no such meeting to
    # draw on. This is the agent's own analysis-turned-decision, not a
    # minuted one, so it carries only fields the agent can actually know.
    "architecture_decisions": [
        {
            "id": "ADR-001", "title": "", "context": "", "decision": "",
            "alternatives_considered": [{"option": "", "rejected_because": ""}],
            "consequences": "",
        }
    ],
    "requirements": {
        "functional_requirements": [
            {"id": "", "description": "", "priority": "", "source": "", "acceptance_criteria": [], "status": ""}
        ],
        "non_functional_requirements": [
            {
                "id": "", "characteristic": "", "sub_characteristic": "", "description": "",
                "metric": "", "target": "", "measurement_method": "", "priority": "",
                "acceptance_criteria": [],
            }
        ],
        # Matches the GCP port's own design_document_schema.json exactly
        # (process_agents/templates/design_document_schema.json) -- that
        # port's own generation agents have instructed populating this for
        # some time, but the shared renderer never had a section for it,
        # so every real traceability_matrix entry a live run produced was
        # silently dropped. Confirmed directly against the GCP schema
        # file and its own agent instructions, not assumed. Distinct from
        # each component's own "satisfies_requirements" (added above) --
        # that's a lightweight inline cross-reference on the component
        # itself; this is the dedicated Requirement -> Design Element ->
        # Verification Method matrix, carrying the verification_method
        # nuance satisfies_requirements alone can't express.
        "traceability_matrix": [
            {"requirement_id": "", "design_element_id": "", "verification_method": "test"}
        ],
    },
    "system_context": {
        "actors": [{"name": "", "type": "", "description": ""}],
        "external_systems": [{"name": "", "description": "", "interface_type": "", "data_exchanged": "", "owner": ""}],
        "context_diagram": {
            "diagram_id": "", "diagram_type": "context", "notation_standard": "", "title": "", "description": "",
        },
    },
    "high_level_design": {
        "solution_overview": "",
        "architecture_style": "",
        "components": [
            {
                "component_name": "", "description": "", "dependencies": [], "type": "",
                "technology_stack": [], "interfaces": [], "owner": "",
                # Which functional_requirements[]/non_functional_requirements[]
                # id(s) this component exists to satisfy, e.g. ["FR-001",
                # "NFR-003"] -- the one field that makes requirement ->
                # architecture traceability possible at all. Empty is valid
                # for a purely structural/supporting component with no
                # direct requirement of its own.
                "satisfies_requirements": [],
            }
        ],
        "integration_points": [{"source": "", "target": "", "integration_pattern": "", "protocol": "", "description": ""}],
        "data_flow_overview": "",
        "technology_stack": [{"category": "", "technology": "", "version": "", "justification": "", "license": ""}],
        "deployment_topology": {
            "environments": [{"name": "", "description": "", "infrastructure": ""}],
            "diagram": {"diagram_id": "", "diagram_type": "deployment", "notation_standard": "", "title": "", "description": ""},
        },
        "security_architecture": {
            "authentication_mechanism": "", "authorization_model": "",
            "data_protection_measures": [], "threat_model_reference": "",
        },
        "scalability_and_performance": {"expected_load": "", "scaling_strategy": "", "performance_targets": []},
        "availability_and_resilience": {
            "availability_target": "", "redundancy_strategy": "",
            "disaster_recovery_plan": "", "backup_strategy": "", "rto": "", "rpo": "",
        },
        "risks_and_mitigations": [
            {"id": "", "description": "", "category": "", "likelihood": "", "impact": "", "mitigation": "", "owner": "", "status": ""}
        ],
    },
    # "sequence_flows"/"class_design" specifically are what let
    # _render_diagram_descriptor -> generate_uml_diagram actually draw a
    # real UML sequence/class diagram instead of a "[Diagram not yet
    # generated]" placeholder note.
    "low_level_design": {
        "components": [
            {
                "component_name": "", "description": "", "responsibilities": [],
                # These four were already named in both ports' LLD/combined
                # agent instructions (dependencies/key_design_decisions/
                # scope_and_operational_boundaries/technology_stack) and
                # already rendered by _add_low_level_design_section's own
                # Component Design subsection -- but were missing from this
                # schema entirely. Confirmed as a real bug: on GCP, where
                # low_level_design.components[] carries "additionalProperties":
                # false, an agent actually following those instructions would
                # have had validate_design_json reject the document outright,
                # forcing this exact content -- the decision-grade reasoning a
                # reviewer most needs from an LLD -- to be stripped before it
                # could ever persist.
                "dependencies": [],
                "key_design_decisions": [],
                "scope_and_operational_boundaries": "",
                "technology_stack": [],
                # Same field, same purpose as high_level_design.components[]'s
                # own satisfies_requirements -- repeated here (not just
                # inherited from the matching HLD component) since an LLD
                # component can be elaborated with its own, more granular
                # requirement mapping than its HLD counterpart had.
                "satisfies_requirements": [],
                "configuration_parameters": [{"name": "", "type": "", "default_value": "", "description": ""}],
                "api_specifications": [
                    {
                        "interface_name": "", "protocol": "REST", "contract_reference": "",
                        "request_schema": "", "response_schema": "", "authentication": "",
                        "versioning_strategy": "", "error_handling": "",
                    }
                ],
                "sequence_flows": [
                    {
                        "diagram_id": "", "diagram_type": "sequence", "notation_standard": "UML",
                        "title": "", "description": "",
                        "participants": ["", ""],
                        "steps": [
                            {
                                "step_number": 1, "from_participant": "", "to_participant": "",
                                "message": "", "is_async": False, "is_return": False, "notes": "",
                            }
                        ],
                    }
                ],
                "class_design": {
                    "classes": [{"class_name": "", "attributes": [], "methods": [], "design_patterns_used": []}],
                },
                "logging_and_monitoring": {"log_levels": [], "monitored_metrics": [], "alerting_rules": []},
                "algorithm_details": "",
                "error_handling_strategy": "",
                "unit_test_strategy": "",
            }
        ],
        "database_design": [
            {
                "schema_name": "", "database_technology": "",
                "entities": [{"entity_name": "", "attributes": [{"name": "", "type": "", "constraints": [], "description": ""}]}],
                "indexes": [], "partitioning_strategy": "",
            }
        ],
        "interface_contracts": [
            {
                "interface_name": "", "protocol": "REST", "contract_reference": "",
                "authentication": "", "versioning_strategy": "", "error_handling": "",
            }
        ],
        "detailed_sequence_flows": [
            {
                "diagram_id": "", "diagram_type": "sequence", "notation_standard": "UML",
                "title": "", "description": "", "participants": ["", ""],
                "steps": [
                    {
                        "step_number": 1, "from_participant": "", "to_participant": "",
                        "message": "", "is_async": False, "is_return": False, "notes": "",
                    }
                ],
            }
        ],
        "exception_handling_strategy": "",
    },
    "quality_attributes": [
        {"characteristic": "", "sub_characteristic": "", "description": "", "metric": "", "target": "", "measurement_method": ""}
    ],
    "compliance_and_standards": {
        "applicable_standards": [
            {"standard_name": "", "standard_body": "", "clause_reference": "", "applicability": "", "compliance_status": ""}
        ],
        "regulatory_requirements": [
            {"regulation_name": "", "jurisdiction": "", "requirement_description": "", "compliance_status": ""}
        ],
    },
    "risk_register": [
        {"id": "", "description": "", "category": "", "likelihood": "", "impact": "", "mitigation": "", "owner": "", "status": ""}
    ],
    "governance_requirements": [],
    "continuous_improvement": [{"review_frequency": "", "improvement_inputs": []}],
    # Who runs this once it's live -- distinct from risk_register (which
    # names failure modes) and from continuous_improvement (which is
    # periodic review cadence, not day-to-day operation). Without this, a
    # design can name a risk ("cross-account copy failure") with no
    # corresponding response model (who gets paged, how it's escalated,
    # what the runbook says to do).
    "operational_readiness": {
        "ownership": {"team": "", "contact": ""},
        "support_model": "",
        "escalation_path": "",
        "monitoring_strategy": "",
        "alerting_strategy": "",
        "maintenance_activities": [],
        # "steps" closes a real gap: without it, "reference" (meant to be
        # a LOCATION, e.g. "Internal Wiki") was the only place for actual
        # procedure content, so every runbook rendered as a title/trigger/
        # location with no real response steps at all -- confirmed
        # directly from real reviewer feedback ("TBD entries for failover
        # recovery or snapshot restoration" instead of "concrete, step-by-
        # step procedures containing exact CLI commands... or console
        # execution paths"). An ordered list of strings, each a concrete
        # action (a real AWS CLI command pattern where one genuinely
        # exists, or a specific console navigation path) -- not prose.
        "runbooks": [{"title": "", "trigger": "", "reference": "", "steps": []}],
    },
    # Present in the ADK original's own template but missing from this
    # port's version until now -- restored for parity.
    "review_and_governance": {
        "review_history": [
            {"reviewer": "", "role": "", "date": "", "comments": "", "status": "approved"}
        ],
        "change_log": [
            {"version": "", "date": "", "author": "", "description_of_change": "", "change_type": "major"}
        ],
        "approval_workflow": {
            "current_status": "draft",
            "required_approvers": [""],
            "approvers": [{"name": "", "role": "", "organization": "", "contact": ""}],
            "approval_date": "",
        },
        # What a reviewer actually checks before signing off, and what
        # would trigger reopening an already-approved design -- without
        # these, "approved" has no stated basis and can't be challenged
        # or revisited on principled grounds later.
        "sign_off_criteria": [],
        "reconsideration_triggers": [],
    },
    "glossary_and_references": {
        "glossary": [{"term": "", "definition": ""}],
        "references": [{"title": "", "source": "", "url": "", "version": ""}],
    },
    "appendix": {},
}

_VALID_DOCUMENT_TYPES = {"HLD", "LLD", "Combined"}


def load_design_template() -> Dict[str, Any]:
    return load_template_file("design_document_template.json", DESIGN_TEMPLATE)


def load_master_design_json() -> Dict[str, Any]:
    """Returns the existing baseline if present, else the empty template --
    ALWAYS returns a valid JSON object, the generator never needs to
    construct one from scratch."""
    path = paths.output_path(DESIGN_JSON_FILENAME)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            logger.debug("Loaded existing design baseline from %s.", path)
            return data
        except Exception:
            logger.exception(
                "Existing design baseline at %s exists but could not be read -- falling back to the "
                "empty template. Any un-persisted work in that file is NOT reflected in what gets returned.",
                path,
            )
    else:
        logger.debug("No design baseline at %s -- falling back to the empty template.", path)
    return load_design_template()


def load_full_design_context() -> Dict[str, Any]:
    """Same content as load_master_design_json -- kept as a separate name
    for the consultant/scenario-tester/simulation-query agents."""
    return load_master_design_json()


def validate_design_json(json_content: Any) -> Dict[str, Any]:
    issues: List[Dict[str, str]] = []

    if not isinstance(json_content, dict):
        return {"valid": False, "issues": [{"location": "$", "issue": "Input is not a JSON object"}]}

    issues.extend(validate_against_schema(json_content, "design_document_schema.json"))

    metadata = json_content.get("document_metadata")
    if not isinstance(metadata, dict):
        issues.append({
            "location": "document_metadata",
            "issue": (
                "document_metadata is required and must be an object. If this document has very "
                "few top-level keys, you may have submitted only a delta instead of the full "
                "merged document -- always load the baseline and persist the whole thing."
            ),
        })
        return {"valid": False, "issues": issues}

    for field in ("document_id", "document_type", "system_name", "title", "version", "status"):
        if not metadata.get(field):
            issues.append({"location": f"document_metadata.{field}", "issue": f"'{field}' is required"})

    document_type = metadata.get("document_type")
    if document_type and document_type not in _VALID_DOCUMENT_TYPES:
        issues.append({
            "location": "document_metadata.document_type",
            "issue": f"document_type must be one of {sorted(_VALID_DOCUMENT_TYPES)}, got '{document_type}'",
        })

    if document_type in ("HLD", "Combined") and not isinstance(json_content.get("high_level_design"), dict):
        issues.append({
            "location": "high_level_design",
            "issue": f"high_level_design is required when document_type is '{document_type}'",
        })
    if document_type in ("LLD", "Combined") and not isinstance(json_content.get("low_level_design"), dict):
        issues.append({
            "location": "low_level_design",
            "issue": f"low_level_design is required when document_type is '{document_type}'",
        })

    requirements = json_content.get("requirements")
    if isinstance(requirements, dict):
        for requirement_type in ("functional_requirements", "non_functional_requirements"):
            items = requirements.get(requirement_type)
            if not isinstance(items, list):
                continue
            for index, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                # design_document_schema.json's own "requirement"/
                # "nonFunctionalRequirement" defs both list "id" as
                # required ("e.g. FR-001"/"e.g. NFR-001" respectively),
                # but nothing here actually enforced that until now --
                # confirmed directly against a real generated design
                # document whose non_functional_requirements were
                # missing it entirely, with nothing catching it before
                # persistence.
                if not str(item.get("id") or "").strip():
                    issues.append({
                        "location": f"requirements.{requirement_type}[{index}].id",
                        "issue": "A stable identifier is required, e.g. 'FR-001' or 'NFR-001'",
                    })
                criteria = item.get("acceptance_criteria")
                if not isinstance(criteria, list) or not any(
                    isinstance(criterion, str) and criterion.strip() for criterion in criteria
                ):
                    issues.append({
                        "location": f"requirements.{requirement_type}[{index}].acceptance_criteria",
                        "issue": "At least one concrete, verifiable acceptance criterion is required",
                    })

    return {"valid": len(issues) == 0, "issues": issues}


def persist_final_design_json(json_content: Any) -> str:
    if not json_content or (isinstance(json_content, dict) and len(json_content) == 0):
        logger.debug("persist_final_design_json called with no content -- nothing to do.")
        return "INFO: No JSON content provided, so nothing has been done."

    if isinstance(json_content, str):
        try:
            json_content = json.loads(json_content)
        except Exception as e:
            logger.warning("persist_final_design_json received a string that is not valid JSON: %s", e)
            return f"ERROR: Could not parse JSON content: {e}"

    validation = validate_design_json(json_content)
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
        logger.info("Design_Agent's design JSON failed validation, nothing persisted: %s", validation["issues"])
        return f"ERROR: JSON failed validation: {validation['issues']}"

    path = paths.output_path(DESIGN_JSON_FILENAME)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(json_content, f, indent=2, ensure_ascii=False)
        logger.info("Persisted design JSON to %s.", path)
        return f"SUCCESS: The file {path} was saved successfully."
    except Exception as e:
        logger.exception("Failed to write design JSON to %s.", path)
        return f"ERROR: Could not save design JSON: {e}"


def extract_valid_json(raw: str) -> Optional[Dict[str, Any]]:
    """Brace-balanced JSON object extractor for a possibly-noisy LLM
    string -- identical algorithm to process_json.py's extract_valid_json."""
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
