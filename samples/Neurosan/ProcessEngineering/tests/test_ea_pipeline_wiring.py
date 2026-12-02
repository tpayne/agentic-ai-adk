from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REGISTRIES = PROJECT_ROOT / "registries"


def test_manifest_registers_togaf_networks():
    text = (REGISTRIES / "manifest.hocon").read_text(encoding="utf-8")
    assert '"enterprise_architecture.hocon": true' in text
    assert '"ea_scenario_tester.hocon": true' in text


def test_router_routes_and_enables_togaf_network():
    text = (REGISTRIES / "process_architect.hocon").read_text(encoding="utf-8")
    orchestrator_start = text.index('"name": "Process_Architect_Orchestrator"')
    tools_start = text.index('"tools": [', orchestrator_start)
    tools_text = text[tools_start:text.index("]", tools_start)]

    assert '"/enterprise_architecture"' in tools_text
    assert '"/ea_scenario_tester"' in tools_text
    assert "### 1h. ENTERPRISE ARCHITECTURE (ADM PHASE A-G) GENERATION OR UPDATE" in text
    assert "Enterprise Architecture artifact creation or update -> EA_Pipeline" in text
    assert "### 5c. ENTERPRISE ARCHITECTURE WHAT-IF SCENARIOS" in text
    assert "-> Call: EA_Scenario_Tester" in text


def test_togaf_network_loads_one_source_and_runs_a_compliance_loop():
    text = (REGISTRIES / "enterprise_architecture.hocon").read_text(encoding="utf-8")

    assert '"name": "EA_Pipeline"' in text
    assert '"name": "EA_Architect_Agent"' in text
    assert '"name": "EA_Governance_Agent"' in text
    assert "design document exists, use it as the SOLE source" in text
    assert "EA GENERATION STOPPED" in text
    assert "load_requirements_summary" in text
    assert "design_json_tool" in text
    assert "persist_final_ea_json" in text
    assert "ea_governance_status" in text
    assert "format_review_status_summary" in text
    assert "release_pipeline_lock_for_turn" in text


def test_router_sends_bare_togaf_regenerate_requests_to_regenerate_document_agent():
    # Regression for a real live-run bug: "Please regenerate just the TOGAF architecture vision
    # document" matched 1h's own TOGAF signal words ("TOGAF", "architecture vision document") and
    # got routed to TOGAF_Pipeline, which rebuilt the entire artifact set from source and ran a
    # full compliance loop instead of just re-rendering the already-saved JSON -- several times
    # more expensive than intended, and liable to produce a worse result than the already-approved
    # saved content.
    text = (REGISTRIES / "process_architect.hocon").read_text(encoding="utf-8")

    section_9_start = text.index("## 9. STANDALONE DOCUMENT REGENERATION")
    section_9_text = text[section_9_start:text.index("## 10.", section_9_start)]
    assert "ENTERPRISE ARCHITECTURE VISION/" in section_9_text
    assert '"Regenerate the Enterprise Architecture documents."' in section_9_text
    assert '"Please regenerate just the Enterprise Architecture Vision document."' in section_9_text
    assert "CONFIRMED AS A REAL PRODUCTION BUG" in section_9_text

    section_1h_start = text.index("### 1h. ENTERPRISE ARCHITECTURE (ADM PHASE A-G) GENERATION OR UPDATE")
    section_1h_text = text[section_1h_start:section_9_start]
    assert "is Section 9 (STANDALONE DOCUMENT REGENERATION) instead" in section_1h_text


def test_togaf_pipeline_answers_pure_scope_questions_without_attempting_generation():
    # Regression for a real live-run bug: a pure "does this cover Phase H?" question still ran the
    # full REQUIRED SEQUENCE and tacked on an unprompted "EA GENERATION STOPPED: no saved
    # source" result for a generation attempt nobody asked for in that turn.
    text = (REGISTRIES / "enterprise_architecture.hocon").read_text(encoding="utf-8")
    assert "# PURE SCOPE/COVERAGE QUESTIONS (no generation needed)" in text
    assert "do not proceed to the REQUIRED SEQUENCE below and do not call any tool" in text
    assert "CONFIRMED AS A REAL BUG" in text


def test_togaf_scope_documents_phase_h_exclusion():
    # The scope decision (which ADM phases are covered vs. deliberately
    # excluded) must be stated plainly where a user would actually see
    # it, not just in a code comment -- both in the router's own routing
    # section and in the pipeline's own final-report instruction.
    router_text = (REGISTRIES / "process_architect.hocon").read_text(encoding="utf-8")
    assert "Phase H" in router_text and "deliberately out of" in router_text

    pipeline_text = (REGISTRIES / "enterprise_architecture.hocon").read_text(encoding="utf-8")
    assert "Phase H and full" in pipeline_text


def test_togaf_agent_carries_the_naming_hygiene_and_anti_fabrication_rules():
    text = (REGISTRIES / "enterprise_architecture.hocon").read_text(encoding="utf-8")
    assert "NEVER embed \"Architecture Vision Document\"" in text
    assert "NEVER add a date, budget figure, team-capacity number" in text


def test_togaf_compliance_agent_has_the_four_item_checklist():
    text = (REGISTRIES / "enterprise_architecture.hocon").read_text(encoding="utf-8")
    assert "TRACEABILITY CHAIN INTEGRITY" in text
    assert "GROUNDED GAPS" in text
    assert "ANTI-FABRICATION ON MIGRATION PLANNING" in text
    assert "DOCUMENT METADATA NAMING HYGIENE" in text
    assert "EA_GOVERNANCE_APPROVED" in text


def test_manifest_registers_togaf_consultant_network():
    text = (REGISTRIES / "manifest.hocon").read_text(encoding="utf-8")
    assert '"ea_consultant.hocon": true' in text


def test_router_routes_and_enables_togaf_consultant_network():
    text = (REGISTRIES / "process_architect.hocon").read_text(encoding="utf-8")
    orchestrator_start = text.index('"name": "Process_Architect_Orchestrator"')
    tools_start = text.index('"tools": [', orchestrator_start)
    tools_text = text[tools_start:text.index("]", tools_start)]

    assert '"/ea_consultant"' in tools_text
    assert "### 4l. ENTERPRISE ARCHITECTURE (ADM PHASE A-G) EXPLANATION, REVIEW, OR GENERAL QUESTION" in text
    assert "-> Call: EA_Consultant_Agent" in text
    # The whole point of this network: a general TOGAF question must route here even with
    # nothing saved -- CONFIRMED AS A REAL GAP every other saved-document consultant agent on
    # this port had before this pattern existed (see test_consultant_dual_mode_pattern.py).
    assert "EVEN IF nothing has ever been saved" in text


def test_togaf_consultant_answers_general_questions_without_requiring_a_saved_artifact_set():
    text = (REGISTRIES / "ea_consultant.hocon").read_text(encoding="utf-8")
    assert "GENERAL: asks about Enterprise Architecture (ADM Phase A-G) concepts" in text
    assert "SPECIFIC: references the user's OWN saved artifact set" in text
    assert "Do NOT call load_full_ea_context for a purely general question" in text
    assert '"class": "ea_json_tool.LoadFullEAContextCodedTool"' in text


def test_togaf_scenario_tester_network_has_no_save_tool_at_all():
    # Structural guarantee against mutation -- same convention as
    # design_scenario_tester.hocon: no save/write tool exists on this
    # network, so it cannot persist a change even if asked to.
    text = (REGISTRIES / "ea_scenario_tester.hocon").read_text(encoding="utf-8")
    assert '"name": "EA_Scenario_Tester"' in text
    assert "save_" not in text
    assert "persist_" not in text


def test_coded_tool_delegates_to_shared_togaf_persistence():
    text = (
        PROJECT_ROOT / "coded_tools" / "enterprise_architecture" / "ea_json_tool.py"
    ).read_text(encoding="utf-8")
    # Delegates through process_interface (the compliance chokepoint), not
    # process_toolkit directly -- see test_portfolio_backlog_wiring.py's
    # matching assertion for the same reasoning.
    assert "process_interface.schema.ea_json" in text
    assert "persist_final_ea_json" in text


def test_doc_generation_tool_releases_the_pipeline_lock_unconditionally():
    text = (
        PROJECT_ROOT / "coded_tools" / "enterprise_architecture" / "doc_generation_tool.py"
    ).read_text(encoding="utf-8")
    assert 'schema_type="enterprise_architecture"' in text
    assert "finally:" in text
    assert "release_pipeline_lock(token)" in text


def test_load_coded_tool_returns_the_empty_template_when_nothing_is_saved():
    from coded_tools.enterprise_architecture.ea_json_tool import LoadFullEAContextCodedTool

    result = LoadFullEAContextCodedTool().invoke({}, {})

    assert "document_metadata" in result
    assert "architecture_vision" in result


def test_scenario_tester_re_exports_the_canonical_togaf_loader():
    from coded_tools.enterprise_architecture.ea_json_tool import LoadFullEAContextCodedTool as Canonical
    from coded_tools.ea_scenario_tester.ea_json_tool import LoadFullEAContextCodedTool as ReExported

    assert ReExported is Canonical


def test_regenerate_document_network_knows_about_togaf():
    text = (REGISTRIES / "regenerate_document.hocon").read_text(encoding="utf-8")
    assert '"enterprise_architecture"' in text
    assert "ea_variant" in text
    # Never auto-detected, same as requirements/proposal_response/test_specification --
    # confirmed by NOT being in regenerate_flow_diagram's own schema_type enum.
    flow_diagram_start = text.index('"name": "regenerate_flow_diagram"')
    flow_diagram_enum_line = text[flow_diagram_start:text.index("\n", text.index("enum", flow_diagram_start))]
    assert "enterprise_architecture" not in flow_diagram_enum_line


def test_web_artifact_routes_expose_ea_json():
    text = (PROJECT_ROOT / "cli.py").read_text(encoding="utf-8")
    assert '"enterprise_architecture": "ea_data.json"' in text


def test_togaf_format_review_status_defaults_to_togaf_compliance_channel():
    from coded_tools.enterprise_architecture.format_review_status_tool import FormatReviewStatusCodedTool
    from process_toolkit.feedback.iteration_feedback import save_iteration_feedback

    save_iteration_feedback({"status": "EA_GOVERNANCE_APPROVED", "data": []}, channel="ea_governance")
    result = FormatReviewStatusCodedTool().invoke({}, {})

    assert "Enterprise Architecture Governance: APPROVED." in result
