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


def test_every_finops_hocon_coded_tool_class_resolves():
    """Regression guard: dynamically verifies EVERY `"class": "..."` reference in
    all `registries/finops*.hocon` networks resolves to a real class under
    `coded_tools.<network>.<module>` (catches missing re-exports like
    `UpdateFinopsAssessmentCodedTool` or `SummarizeFinopsLensBottlenecksCodedTool`)."""
    import importlib
    import re

    hocon_files = sorted(REGISTRIES.glob("finops*.hocon"))
    assert len(hocon_files) >= 6

    checked = 0
    for hocon in hocon_files:
        net = hocon.stem
        text = hocon.read_text(encoding="utf-8")
        for cls_ref in re.findall(r'"class"\s*:\s*"([^"]+)"', text):
            mod_name, cls_name = cls_ref.rsplit(".", 1)
            mod = importlib.import_module(f"coded_tools.{net}.{mod_name}")
            assert hasattr(mod, cls_name), f"{hocon.name} references missing class {mod.__name__}.{cls_name}"
            checked += 1
    assert checked > 20


def test_consultant_diagnostic_and_lens_tools_auto_load_saved_baseline(tmp_path, monkeypatch):
    from process_toolkit import paths
    from process_toolkit.schema.finops_json import load_finops_template, persist_final_finops_json
    from coded_tools.finops_consultant.finops_json_tool import (
        DiagnoseFinopsMissingFieldsCodedTool,
        SummarizeFinopsLensBottlenecksCodedTool,
        UpdateFinopsAssessmentCodedTool,
    )

    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    doc = load_finops_template()
    doc["document_metadata"].update({"organization_name": "Northwind Cloud Logistics", "scope": "AWS & GCP"})
    doc["executive_summary"]["annual_cloud_spend_estimate"] = "$9,400,000"
    for dk in (
        "cost_allocation_and_metadata",
        "budgeting_and_forecasting",
        "rate_optimization",
        "workload_optimization",
        "unit_economics_and_kpis",
        "organizational_governance_and_culture",
    ):
        doc["domains"][dk]["maturity"] = "Crawl"
        doc["domains"][dk]["findings"] = f"Captured baseline evidence for {dk}."
    doc["lens_assessments"] = [
        {
            "capability": "Allocation",
            "target_group": "Engineering",
            "current_lenses": {"knowledge": 2, "process": 2, "metrics": 1, "adoption": 1, "automation": 0, "total": 6},
            "target_lenses": {"knowledge": 3, "process": 3, "metrics": 3, "adoption": 3, "automation": 3, "total": 15},
        }
    ]
    assert persist_final_finops_json(doc).startswith("SUCCESS:")

    # Even if called with no json_content or a truncated dict missing domains, reads saved baseline
    diag_tool = DiagnoseFinopsMissingFieldsCodedTool()
    assert diag_tool.invoke({}, {})["completion_percentage"] == 100
    assert diag_tool.invoke({"json_content": {"document_metadata": {"organization_name": "Northwind"}}}, {})["completion_percentage"] == 100

    lens_tool = SummarizeFinopsLensBottlenecksCodedTool()
    lens_res = lens_tool.invoke({}, {})
    assert lens_res["has_data"] is True
    assert lens_res["bottleneck_lens"] == "Automation"

    # UpdateFinopsAssessmentCodedTool is live and updates both weights and commitment coverage
    upd_tool = UpdateFinopsAssessmentCodedTool()
    upd_res = upd_tool.invoke(
        {
            "update_request": "Apply regulated banking weights to our FinOps assessment and update commitment coverage to 72%.",
            "regenerate_report": False,
            "regenerate_spreadsheet": False,
        },
        {},
    )
    assert upd_res["status"] == "SUCCESS"
    assert "capability_weights" in upd_res["updated_fields"]
    assert "domains.rate_optimization.commitment_coverage_percentage" in upd_res["updated_fields"]


def test_finops_consultant_registers_and_grounds_lens_bottleneck_tool():
    text = (REGISTRIES / "finops_consultant.hocon").read_text(encoding="utf-8")
    assert '"summarize_finops_lens_bottlenecks"' in text
    assert "finops_json_tool.SummarizeFinopsLensBottlenecksCodedTool" in text
    assert '"suggest_finops_maturity_rating"' in text
    assert "finops_json_tool.SuggestFinopsMaturityRatingCodedTool" in text
    assert "PRACTICAL CLIENT INTERVIEW PREP" in text
    assert "never estimate, average, or invent lens scores" in text.lower()
    assert "has_data" in text

    from coded_tools.finops_consultant.finops_json_tool import SuggestFinopsMaturityRatingCodedTool
    res = SuggestFinopsMaturityRatingCodedTool().invoke(
        {"interview_notes": "Tagging is 45% in Azure and shared costs are split manually in Excel."},
        {},
    )
    assert res["has_data"] is True
    assert res["overall_suggested_rating"] == "Crawl"
    assert len(res["unassessed_domains"]) > 0


def test_finops_import_and_chunk_extractor_shape_lens_assessments_entries():
    # Regression: both registries' canonical schema mapping used to omit
    # lens_assessments entirely, so explicit per-stakeholder-cohort 5-Lens
    # scores in source documents were silently dropped during import despite
    # being correctly narrated in the chat response -- confirmed via a live
    # CLI functional test against the Northwind_Cloud_Baseline fixture.
    import_text = (REGISTRIES / "finops_import.hocon").read_text(encoding="utf-8")
    assert "lens_assessments" in import_text
    assert "current_lenses" in import_text
    assert "target_group" in import_text
    assert "SEPARATE" in import_text

    chunk_text = (REGISTRIES / "finops_chunk_extractor.hocon").read_text(encoding="utf-8")
    assert "current_lenses" in chunk_text
    assert "target_group" in chunk_text
    assert "SEPARATE" in chunk_text


def test_finops_what_if_and_baselines_are_wired(monkeypatch):
    import importlib

    from pyhocon import ConfigFactory

    registries = Path(__file__).resolve().parents[1] / "registries"
    monkeypatch.chdir(registries.parent)
    consultant = ConfigFactory.parse_file(str(registries / "finops_consultant.hocon"))
    tools = {t["name"]: t for t in consultant["tools"]}
    front_man = consultant["tools"][0]
    baselines = importlib.import_module("coded_tools.finops_consultant.assessment_baseline_tool")
    for name in ("save_finops_baseline", "list_finops_baselines", "compare_finops_to_baseline"):
        assert name in front_man["tools"] and name in front_man["instructions"]
        assert getattr(baselines, tools[name]["class"].rsplit(".", 1)[1]).SCHEMA_TYPE == "finops"

    # Every percentage offered to the model is one the coded tool passes on.
    module = importlib.import_module("coded_tools.finops.simulation_tool")
    query = ConfigFactory.parse_file(str(registries / "finops_simulation_query.hocon"))
    simulate = next(t for t in query["tools"] if t["name"].startswith("simulate_"))
    assert set(simulate["function"]["parameters"]["properties"]) == set(module._ASSUMPTION_ARGS)
    sent = []
    monkeypatch.setattr(module, "simulate_finops_savings_and_risk", lambda assumptions: sent.append(assumptions) or {})
    tool = next(v for v in vars(module).values() if isinstance(v, type) and v.__module__ == module.__name__)
    tool().invoke({"target_commitment_coverage_pct": 90, "other": 1}, {})
    assert sent == [{"target_commitment_coverage_pct": 90}]


def test_both_ports_tell_the_author_that_capability_details_are_lists():
    # Named without a format, "benefits" was written as plain text and the save was rejected.
    gcp = PROJECT_ROOT.parents[1] / "GCP/ProcessEngineering/instructions/finops/finops_agent.txt"
    for prompt in (REGISTRIES / "finops.hocon", gcp):
        text = prompt.read_text(encoding="utf-8").replace("`", "")
        for field in ("action_items", "benefits"):
            assert f"{field} ([{{title, detail}}])" in text, (prompt.name, field)
