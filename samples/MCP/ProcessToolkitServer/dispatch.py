"""Per-domain lookup tables for server.py's generic, schema_type-dispatched
tools. Keeps the domain-specific wiring (which process_toolkit function
backs "load template" for enterprise_architecture vs. requirements, which domains have a
native persist_final vs. only a bare save_*, which have a document-variant
knob, which have a whole-document diagram) out of the tool functions
themselves and out of process_toolkit (which stays framework/MCP-agnostic).

Every entry's `load_context`/`persist` callables already take no `state`
argument (or default it to None) -- this server is disk-only, scoped per
request via process_toolkit.paths.use_session, never an ADK ToolContext.state
or neuro-san sly_data object, since it has no such concept of its own.
"""

from dataclasses import dataclass
from typing import Any, Callable, Optional

from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import create_executive_deck
from process_toolkit.proposal_response.proposal_response import (
    load_proposal_response,
    save_proposal_response,
)
from process_toolkit.requirements_summary.requirements_summary import (
    load_requirements_summary,
    save_requirements_summary,
)
from process_toolkit.schema.design_json import (
    load_design_template,
    load_full_design_context,
    persist_final_design_json,
    validate_design_json,
)
from process_toolkit.schema.process_json import (
    load_process_template,
    load_full_process_context,
    persist_final_json as persist_final_process_json,
    validate_process_json,
)
from process_toolkit.schema.proposal_response_json import (
    load_proposal_response_template,
    validate_proposal_response,
)
from process_toolkit.schema.requirements_json import (
    load_requirements_summary_template,
    validate_requirements_summary,
)
from process_toolkit.schema.test_specification_json import (
    load_test_specification_template,
    validate_test_specification,
)
from process_toolkit.schema.ea_json import (
    load_full_ea_context,
    load_ea_template,
    persist_final_ea_json,
    validate_ea_json,
)
from process_toolkit.schema.itsm_json import (
    load_full_itsm_context,
    load_itsm_template,
    persist_final_itsm_json,
    validate_itsm_json,
)
from process_toolkit.schema.finops_json import (
    load_finops_template,
    load_full_finops_context,
    persist_authored_finops_json,
    validate_finops_json,
)
from process_toolkit.schema.itsm_maturity_json import (
    load_itsm_maturity_template,
    load_full_itsm_maturity_context,
    persist_authored_itsm_maturity_json,
    validate_itsm_maturity_json,
)
from process_toolkit.schema.c2m2_json import (
    load_c2m2_template,
    load_full_c2m2_context,
    persist_final_c2m2_json,
    validate_c2m2_json,
)
from process_toolkit.schema.nist_csf_json import (
    load_nist_csf_template,
    load_full_nist_csf_context,
    persist_final_nist_csf_json,
    validate_nist_csf_json,
)
from process_toolkit.test_specification.test_specification import (
    load_test_specification,
    save_test_specification,
)


@dataclass(frozen=True)
class DomainOps:
    load_template: Callable[[], dict]
    load_context: Callable[[], dict]
    validate: Optional[Callable[[Any], dict]]
    persist: Callable[[dict], str]
    persist_is_native: bool  # False => persist is our own validate-then-save composition, not process_toolkit's
    doc_variant_kwarg: Optional[str]  # e.g. "design_variant", or None if this schema_type takes no variant
    has_diagram: bool  # whether generate_document (via generate_clean_diagram) should also be tried for a flow diagram


DOMAINS: dict[str, DomainOps] = {
    "design": DomainOps(
        load_template=load_design_template,
        load_context=load_full_design_context,
        validate=validate_design_json,
        persist=persist_final_design_json,
        persist_is_native=True,
        doc_variant_kwarg="design_variant",
        has_diagram=True,
    ),
    "enterprise_architecture": DomainOps(
        load_template=load_ea_template,
        load_context=load_full_ea_context,
        validate=validate_ea_json,
        persist=persist_final_ea_json,
        persist_is_native=True,
        doc_variant_kwarg="ea_variant",
        has_diagram=False,  # EA's diagrams are per-section, rendered inline by the document build itself
    ),
    "itsm": DomainOps(
        load_template=load_itsm_template,
        load_context=load_full_itsm_context,
        validate=validate_itsm_json,
        persist=persist_final_itsm_json,
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=False,  # ITSM's diagrams are per-process, rendered inline by the document build itself
    ),
    "finops": DomainOps(
        load_template=load_finops_template,
        load_context=load_full_finops_context,
        validate=validate_finops_json,
        persist=persist_authored_finops_json,
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=False,  # FinOps report has structured data tables, matrix, roadmap
    ),
    "itsm_maturity": DomainOps(
        load_template=load_itsm_maturity_template,
        load_context=load_full_itsm_maturity_context,
        validate=validate_itsm_maturity_json,
        persist=persist_authored_itsm_maturity_json,
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=False,  # ITSM maturity report renders maturity charts and dashboards inline
    ),
    "c2m2": DomainOps(
        load_template=load_c2m2_template,
        load_context=load_full_c2m2_context,
        validate=validate_c2m2_json,
        persist=persist_final_c2m2_json,
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=False,  # C2M2 report renders maturity charts and dashboards inline
    ),
    "nist_csf": DomainOps(
        load_template=load_nist_csf_template,
        load_context=load_full_nist_csf_context,
        validate=validate_nist_csf_json,
        persist=persist_final_nist_csf_json,
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=False,  # NIST CSF 2.0 report renders maturity charts and dashboards inline
    ),
    "process": DomainOps(
        load_template=load_process_template,
        load_context=load_full_process_context,
        validate=validate_process_json,
        persist=persist_final_process_json,
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=True,
    ),
    "requirements": DomainOps(
        load_template=load_requirements_summary_template,
        load_context=lambda: load_requirements_summary(None),
        validate=validate_requirements_summary,
        # Plain save, not validate-then-save: process_toolkit's own
        # save_requirements_summary is INTENTIONALLY zero-validation (its
        # own docstring says so -- callers can save an in-progress draft
        # that doesn't yet pass validate_requirements_summary's structural
        # checks). This server now backs process_interface's MCP mode as
        # well as third-party MCP clients, and process_interface needs
        # exact behavioral parity with local mode -- forcing validation
        # here that local mode doesn't have would make MCP mode strictly
        # stricter, silently breaking saves that work fine locally.
        # validate_json remains available as its own, separate tool call.
        persist=lambda data: save_requirements_summary(data, None),
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=False,
    ),
    "proposal_response": DomainOps(
        load_template=load_proposal_response_template,
        load_context=lambda: load_proposal_response(None),
        validate=validate_proposal_response,
        persist=lambda data: save_proposal_response(data, None),
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=False,
    ),
    "test_specification": DomainOps(
        load_template=load_test_specification_template,
        load_context=lambda: load_test_specification(None),
        validate=validate_test_specification,
        persist=lambda data: save_test_specification(data, None),
        persist_is_native=True,
        doc_variant_kwarg=None,
        has_diagram=False,
    ),
}


SCHEMA_TYPE_ALIASES: dict[str, str] = {
    "finops_assessment": "finops",
    "ea": "enterprise_architecture",
    "togaf": "enterprise_architecture",
    "smm": "itsm_maturity",
    "itsm_assessment": "itsm_maturity",
    "c2m2_maturity": "c2m2",
    "c2m2_assessment": "c2m2",
    "cyber_c2m2": "c2m2",
    "nist_csf_2": "nist_csf",
    "nist_csf_2_0": "nist_csf",
    "csf": "nist_csf",
    "csf_2": "nist_csf",
    "nist_csf_maturity": "nist_csf",
    "nist_csf_assessment": "nist_csf",
}


def resolve_schema_type(schema_type: str) -> str:
    """Resolve legacy/shorthand schema_type aliases to their canonical DOMAINS key."""
    return SCHEMA_TYPE_ALIASES.get(schema_type, schema_type)


def generate_document_for(schema_type: str, process_name: str, variant: Optional[str]) -> str:
    """Thin pass-through to the shared dispatcher in docgen/generation.py --
    kept here (rather than inlined in server.py) only so every domain's
    quirk (which variant kwarg name applies) is resolved in one place."""
    canonical = resolve_schema_type(schema_type)
    ops = DOMAINS[canonical]
    kwargs: dict[str, Any] = {}
    if ops.doc_variant_kwarg and variant:
        kwargs[ops.doc_variant_kwarg] = variant
    return create_standard_doc_from_file(process_name=process_name, schema_type=canonical, **kwargs)


def generate_executive_deck_for(schema_type: Optional[str], process_name: str) -> str:
    """Pass-through to presentation deck generation in docgen/presentation.py."""
    canonical = resolve_schema_type(schema_type) if schema_type else None
    return create_executive_deck(process_name=process_name, schema_type=canonical)

