"""Wiring coverage for the FinOps assessment pipeline family in Neurosan:
registries/finops.hocon (create/conduct), registries/finops_update.hocon (update),
and the standalone networks (finops_import, finops_consultant, finops_reviewer).
"""

from pathlib import Path
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REGISTRIES = PROJECT_ROOT / "registries"


def test_manifest_registers_all_five_finops_networks():
    text = (REGISTRIES / "manifest.hocon").read_text(encoding="utf-8")
    for name in (
        "finops.hocon",
        "finops_update.hocon",
        "finops_import.hocon",
        "finops_consultant.hocon",
        "finops_reviewer.hocon",
        "finops_simulation_query.hocon",
    ):
        assert f'"{name}": true' in text


def test_router_routes_and_enables_every_finops_network():
    text = (REGISTRIES / "process_architect.hocon").read_text(encoding="utf-8")
    orchestrator_start = text.index('"name": "Process_Architect_Orchestrator"')
    tools_start = text.index('"tools": [', orchestrator_start)
    tools_text = text[tools_start:text.index("]", tools_start)]

    for route in (
        "/finops",
        "/finops_update",
        "/finops_import",
        "/finops_consultant",
        "/finops_reviewer",
        "/finops_simulation_query",
    ):
        assert f'"{route}"' in tools_text

    assert "### 1j. FINOPS ASSESSMENT GENERATION OR UPDATE" in text
    assert "### 3h. FINOPS COST OPTIMIZATION & COMMITMENT SIMULATION" in text
    assert "### 4p. FINOPS ASSESSMENT GUIDANCE, PLANNING, INTERVIEW & Q&A" in text
    assert "### 4q. FINOPS ASSESSMENT QUALITY AUDIT & IMPROVEMENT SUGGESTIONS" in text


def test_finops_coded_tools_importable():
    from coded_tools.finops.finops_json_tool import (
        LoadMasterFinopsJsonCodedTool,
        LoadFullFinopsContextCodedTool,
        LoadFinopsTemplateCodedTool,
        ValidateFinopsJsonCodedTool,
        PersistFinalFinopsJsonCodedTool,
        DiagnoseFinopsMissingFieldsCodedTool,
    )
    from coded_tools.finops.doc_generation_tool import GenerateFinopsDocumentCodedTool
    from coded_tools.finops.load_directory_context_tool import LoadDirectoryContextCodedTool
    from coded_tools.finops.format_review_status_tool import FormatReviewStatusCodedTool
    from coded_tools.finops.simulation_tool import SimulateFinopsSavingsCodedTool
    from coded_tools.finops.spreadsheet_tool import (
        ExportFinopsSpreadsheetCodedTool,
        ImportFinopsSpreadsheetCodedTool,
    )

    assert LoadMasterFinopsJsonCodedTool is not None
    assert GenerateFinopsDocumentCodedTool is not None
    assert DiagnoseFinopsMissingFieldsCodedTool is not None
    assert SimulateFinopsSavingsCodedTool is not None
    assert ExportFinopsSpreadsheetCodedTool is not None
    assert ImportFinopsSpreadsheetCodedTool is not None

    from coded_tools.finops_simulation_query.simulation_tool import (
        SimulateFinopsSavingsCodedTool as SimTool,
    )
    from coded_tools.finops_simulation_query.finops_json_tool import (
        LoadFullFinopsContextCodedTool as LoadContextTool,
    )
    assert SimTool is not None
    assert LoadContextTool is not None


def test_finops_consultant_deck_generation_tool_resolves_at_its_declared_class_path():
    """Regression coverage for a real bug: finops_consultant.hocon declares
    "class": "deck_generation_tool.GenerateExecutiveDeckCodedTool", which
    Neuro-San resolves relative to coded_tools/finops_consultant/ (this
    network's own name) -- the exact same convention finops_json_tool.py
    and spreadsheet_tool.py already use correctly in this same hocon file.
    The module was mistakenly created under coded_tools/finops/ instead,
    where nothing in finops.hocon/finops_update.hocon ever referenced it,
    so the tool silently failed to resolve for FinOps_Consultant_Agent."""
    from coded_tools.finops_consultant.deck_generation_tool import (
        GenerateExecutiveDeckCodedTool,
    )

    assert GenerateExecutiveDeckCodedTool is not None


def test_cli_artifacts_route_recognizes_finops():
    cli_text = (PROJECT_ROOT / "cli.py").read_text(encoding="utf-8")
    assert '"finops": "finops_data.json"' in cli_text


def test_finops_update_spreadsheet_tool_resolves_at_its_declared_class_path():
    from coded_tools.finops_update.spreadsheet_tool import (
        ExportFinopsSpreadsheetCodedTool,
        ImportFinopsSpreadsheetCodedTool,
    )

    assert ExportFinopsSpreadsheetCodedTool is not None
    assert ImportFinopsSpreadsheetCodedTool is not None


def test_finops_and_finops_update_hocon_follow_standard_review_iteration_protocol():
    create_text = (REGISTRIES / "finops.hocon").read_text(encoding="utf-8")
    update_text = (REGISTRIES / "finops_update.hocon").read_text(encoding="utf-8")

    for label, text in (("finops.hocon", create_text), ("finops_update.hocon", update_text)):
        assert 'required={"finops_review_status": "APPROVED"}' in text, label
        assert 'If "verdict" is "CONTINUE": go back to step 3' in text, label
        assert 'If "verdict" is "STOP": proceed to step 6' in text, label
        assert "MANDATORY, NO EXCEPTIONS" in text, label
        assert 'channel="finops_analysis"' in text, label
        assert 'channel="finops_review"' in text, label
        assert "FINOPS_REVIEW_APPROVED" in text, label
        assert "REVISION REQUIRED" in text, label
        assert 'channels=["finops_review"]' in text, label

    assert "REQUIREMENTS EXTRACTION FAILED" in create_text
    assert "NO BASELINE TO UPDATE" in update_text


def test_router_and_consultant_hocon_prioritize_advisory_planning_over_import():
    router_text = (REGISTRIES / "process_architect.hocon").read_text(encoding="utf-8")
    consultant_text = (REGISTRIES / "finops_consultant.hocon").read_text(encoding="utf-8")

    assert 'ADVISORY / PLANNING / "HOW DO I..." QUESTIONS vs. EXECUTION' in router_text
    assert "BACKGROUND CONTEXT IS NOT AN EXECUTION COMMAND" in router_text
    assert "### 1j. FINOPS ASSESSMENT GENERATION OR UPDATE" in router_text
    assert router_text.count("### 4p.") == 1
    assert router_text.count("### 4q.") == 1
    assert "ASSESSMENT PLANNING & ENGAGEMENT APPROACH" in consultant_text


def test_finops_import_multi_asset_etl_tools_and_chunk_extractor_wired():
    from coded_tools.finops_import.etl_tool import (
        EtlMergeFinopsExtractionsCodedTool,
        InspectFinopsDirectoryAssetsCodedTool,
    )

    assert InspectFinopsDirectoryAssetsCodedTool is not None
    assert EtlMergeFinopsExtractionsCodedTool is not None

    manifest_text = (REGISTRIES / "manifest.hocon").read_text(encoding="utf-8")
    assert '"finops_chunk_extractor.hocon": true' in manifest_text

    import_text = (REGISTRIES / "finops_import.hocon").read_text(encoding="utf-8")
    assert "inspect_finops_directory_assets" in import_text
    assert "etl_merge_finops_extractions" in import_text
    assert '"/finops_chunk_extractor"' in import_text
    assert "NEVER write \"NOT evaluated\"" in import_text


def test_router_routes_5_lens_bottlenecks_and_weights_to_consultant_and_update_preserves_lenses():
    router_text = (REGISTRIES / "process_architect.hocon").read_text(encoding="utf-8")
    update_text = (REGISTRIES / "finops_update.hocon").read_text(encoding="utf-8")

    # 3h explicitly defers 5-Lens bottlenecks to 4p (/finops_consultant)
    s3h = router_text.index("### 3h. FINOPS COST OPTIMIZATION & COMMITMENT SIMULATION")
    s4a = router_text.index("### 4a. PROCESS EXPLANATION / REVIEW", s3h)
    sec_3h = router_text[s3h:s4a]
    assert "5-Lens bottlenecks" in sec_3h
    assert "/finops_consultant" in sec_3h

    # 1j explicitly defers capability weighting preset updates to 4p (/finops_consultant)
    s1j = router_text.index("### 1j. FINOPS ASSESSMENT GENERATION OR UPDATE")
    s2 = router_text.index("## 2. MODIFICATION REQUESTS", s1j)
    sec_1j = router_text[s1j:s2]
    assert "capability weighting preset" in sec_1j
    assert "update_finops_assessment" in sec_1j

    # finops_update explicitly preserves lens_assessments and forbids quoted CAP keys
    assert "PRESERVATION RULE" in update_text
    assert "lens_assessments" in update_text
    assert "CAP-001" in update_text


def test_finops_consultant_registers_and_grounds_lens_bottleneck_tool():
    text = (REGISTRIES / "finops_consultant.hocon").read_text(encoding="utf-8")
    assert '"summarize_finops_lens_bottlenecks"' in text
    assert "finops_json_tool.SummarizeFinopsLensBottlenecksCodedTool" in text
    assert "never estimate, average, or invent lens scores" in text.lower()
    assert "has_data" in text



