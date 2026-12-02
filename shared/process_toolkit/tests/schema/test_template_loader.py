"""Tests verifying that all domain JSON templates and schemas are properly externalized
into the templates directory and loaded through the unified template loader."""

import pytest

from process_toolkit.schema.template_loader import load_template_file, load_schema_file
from process_toolkit.schema.process_json import load_process_template
from process_toolkit.schema.design_json import load_design_template
from process_toolkit.schema.finops_json import load_finops_template
from process_toolkit.schema.itsm_json import load_itsm_template
from process_toolkit.schema.proposal_response_json import load_proposal_response_template
from process_toolkit.schema.requirements_json import load_requirements_summary_template
from process_toolkit.schema.test_specification_json import load_test_specification_template
from process_toolkit.schema.ea_json import load_ea_template


def test_load_all_domain_templates_from_external_files():
    # 1. Process
    process_tpl = load_process_template()
    assert isinstance(process_tpl, dict)
    assert "process_name" in process_tpl
    assert "process_steps" in process_tpl

    # 2. Design
    design_tpl = load_design_template()
    assert isinstance(design_tpl, dict)
    assert "document_metadata" in design_tpl
    assert "business_context" in design_tpl
    assert "architecture_description" in design_tpl

    # 3. FinOps
    finops_tpl = load_finops_template()
    assert isinstance(finops_tpl, dict)
    assert "document_metadata" in finops_tpl
    assert "executive_summary" in finops_tpl
    assert "domains" in finops_tpl

    # 4. ITSM
    itsm_tpl = load_itsm_template()
    assert isinstance(itsm_tpl, dict)
    assert "document_metadata" in itsm_tpl
    assert "service_catalog" in itsm_tpl

    # 5. Proposal Response
    proposal_tpl = load_proposal_response_template()
    assert isinstance(proposal_tpl, dict)
    assert "name" in proposal_tpl
    assert "summary" in proposal_tpl

    # 6. Requirements Summary
    req_tpl = load_requirements_summary_template()
    assert isinstance(req_tpl, dict)
    assert "name" in req_tpl

    # 7. Test Specification
    test_tpl = load_test_specification_template()
    assert isinstance(test_tpl, dict)
    assert "name" in test_tpl

    # 8. Enterprise Architecture (ADM Phase A-G)
    ea_tpl = load_ea_template()
    assert isinstance(ea_tpl, dict)
    assert "document_metadata" in ea_tpl
    assert "architecture_vision" in ea_tpl


def test_load_all_domain_schemas_from_external_files():
    schemas = [
        "process_schema.json",
        "design_document_schema.json",
        "finops_assessment_schema.json",
        "itsm_schema.json",
        "proposal_response_schema.json",
        "requirements_summary_schema.json",
        "test_specification_schema.json",
        "ea_schema.json",
    ]
    for s_name in schemas:
        schema = load_schema_file(s_name)
        assert isinstance(schema, dict), f"Schema {s_name} failed to load as dict"
        assert len(schema) > 0, f"Schema {s_name} is empty"
        assert any(
            k in schema
            for k in ("$schema", "properties", "title", "process_name", "document_metadata")
        ), f"Schema {s_name} missing identifying schema or root keys"
