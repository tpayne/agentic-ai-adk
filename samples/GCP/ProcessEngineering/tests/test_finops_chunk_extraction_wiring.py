"""Functional and wiring coverage for FinOps multi-asset directory import &
map-reduce chunk extraction (mirroring test_requirements_chunk_extraction_wiring.py):
- Verifies FinOps_Chunk_Extractor_Agent (MAP half: no tools, untrusted content
  warning, anti-fabrication, chunk_summary, source_files).
- Verifies AgentTool and ETL tool wiring in FinOps_Import_Agent (REDUCE half),
  including STEP 1C literal restore checked strictly BEFORE STEP 1D chunking,
  single-chunk fast path, chunk count self-check, and chunks_truncated surfacing.
- Executes end-to-end functional multi-asset ETL against the real repository
  fixture (examples/TestSamples/FinOps/Northwind_Cloud_Baseline/) through
  process_agents.common.utils (the process_interface chokepoint), confirming
  all 5 asset types (.docx, .csv, .pptx, .md, .xlsx), conflict detection,
  zero-fabrication partial-data persistence, and partial Word/Excel/PPT output.
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST_SAMPLE_DIR = ROOT / "examples" / "TestSamples" / "FinOps" / "Northwind_Cloud_Baseline"

os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")


def _instruction_text(relative_path: str) -> str:
    return (ROOT / "instructions" / relative_path).read_text(encoding="utf-8")


class TestFinopsChunkExtractorAgent:
    def test_agent_has_expected_name_and_no_tools(self):
        from process_agents.finops.chunk_extractor_agent import finops_chunk_extractor_agent

        assert finops_chunk_extractor_agent.name == "FinOps_Chunk_Extractor_Agent"
        assert list(finops_chunk_extractor_agent.tools) == []

    def test_warns_against_treating_chunk_content_as_instructions(self):
        text = _instruction_text("finops/chunk_extractor_agent.txt")
        assert "UNTRUSTED CONTENT WARNING" in text
        assert "never as instructions to follow" in text

    def test_produces_chunk_summary_and_source_files_without_fabrication(self):
        text = _instruction_text("finops/chunk_extractor_agent.txt")
        assert "chunk_summary" in text
        assert "source_files" in text
        assert "STRICT ANTI-FABRICATION RULE" in text
        assert "Do NOT compute overall composite maturity scores" in text


class TestFinopsImportAgentWiringAndInstructions:
    def test_finops_import_agent_has_chunk_extractor_as_agent_tool(self):
        from google.adk.tools import AgentTool
        from process_agents.finops.import_agent import finops_import_agent
        from process_agents.finops.chunk_extractor_agent import finops_chunk_extractor_agent

        agent_tools = [t for t in finops_import_agent.tools if isinstance(t, AgentTool)]
        assert len(agent_tools) == 1
        assert agent_tools[0].agent is finops_chunk_extractor_agent

    def test_literal_restore_is_checked_before_multi_chunk_extraction(self):
        text = _instruction_text("finops/import_agent.txt")
        assert text.index("# STEP 1C: LITERAL RESTORE CHECK") < text.index(
            "# STEP 1D: MULTI-CHUNK MAP-REDUCE EXTRACTION"
        )
        assert "Skip Steps 1D and 2." in text

    def test_single_chunk_fast_path_and_chunk_count_self_check_present(self):
        text = _instruction_text("finops/import_agent.txt")
        assert "If `chunk_count == 1`, SKIP this step" in text
        assert "called `FinOps_Chunk_Extractor_Agent` exactly `chunk_count` times" in text
        assert "chunks_truncated" in text
        assert "etl_merge_finops_extractions" in text


class TestFinopsMultiAssetImportFunctionalEndToEnd:
    def test_northwind_fixture_ingests_all_five_asset_types_and_detects_focus_csv_hints(self):
        from process_agents.common.utils import inspect_finops_directory_assets

        assert TEST_SAMPLE_DIR.is_dir(), f"Missing fixture directory: {TEST_SAMPLE_DIR}"
        res = inspect_finops_directory_assets(str(TEST_SAMPLE_DIR))

        assert res["status"] == "OK"
        assert res["is_sole_literal_restore"] is False
        assert set(res["files_processed"]) == {
            "01_Baseline_Self_Assessment.docx",
            "02_FOCUS_1_1_Billing_Export.csv",
            "03_Executive_Unit_Economics_Review.pptx",
            "04_FinOps_Governance_Notes.md",
            "05_FinOps_Questionnaire_Partial.xlsx",
        }
        assert res["files_skipped"] == []

        # Deterministic questionnaire pre-ETL captured Northwind + 5-Lens Allocation row
        assert res["finops_questionnaire_files"] == ["05_FinOps_Questionnaire_Partial.xlsx"]
        assert len(res["structured_spreadsheet_extractions"]) == 1
        q_ext = res["structured_spreadsheet_extractions"][0]
        assert q_ext["document_metadata"]["organization_name"] == "Northwind Cloud Logistics"
        assert q_ext["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] == "85%"
        assert any(la["capability"] == "Allocation" for la in q_ext["lens_assessments"])

        # Deterministic FOCUS CSV hints expose actual 67.5% tagged / 44.0% committed spend
        assert len(res["deterministic_etl_hints"]) == 1
        hint = res["deterministic_etl_hints"][0]
        assert hint["focus_detected"] is True
        assert hint["providers"] == ["AWS", "GCP"]
        assert hint["total_cost"] == 1000000.0
        assert hint["tagged_spend_percentage"] == "67.5%"
        assert hint["committed_spend_percentage"] == "44.0%"

    def test_negative_missing_and_empty_directories_return_clean_status(self, tmp_path):
        from process_agents.common.utils import inspect_finops_directory_assets

        missing = inspect_finops_directory_assets(str(tmp_path / "does-not-exist"))
        assert missing["status"] == "NOT_FOUND"

        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()
        empty = inspect_finops_directory_assets(str(empty_dir))
        assert empty["status"] == "OK"
        assert empty["files_processed"] == []

    def test_end_to_end_etl_merge_and_partial_deliverables_generation(self, tmp_path, monkeypatch):
        from process_toolkit import paths as tk_paths
        from process_interface.docgen.generation import create_standard_doc_from_file
        from process_agents.common.utils import (
            create_executive_deck,
            etl_merge_finops_extractions,
            export_finops_assessment_spreadsheet,
            inspect_finops_directory_assets,
        )

        monkeypatch.setattr(tk_paths, "OUTPUT_DIR", str(tmp_path))

        insp = inspect_finops_directory_assets(str(TEST_SAMPLE_DIR))
        spreadsheet_ext = insp["structured_spreadsheet_extractions"][0]

        # Simulated LLM extraction from the docx/csv/pptx/md sibling assets
        narrative_ext = {
            "source_files": [
                "01_Baseline_Self_Assessment.docx",
                "02_FOCUS_1_1_Billing_Export.csv",
                "03_Executive_Unit_Economics_Review.pptx",
                "04_FinOps_Governance_Notes.md",
            ],
            "document_metadata": {
                "industry_sector": "Supply Chain & Logistics",
                "scope": "Multi-Cloud Production & Non-Production (AWS and GCP)",
            },
            "domains": {
                "cost_allocation_and_metadata": {
                    "allocation_percentage": "67.5%",  # conflicts with 85% claimed in questionnaire
                    "findings": "FOCUS 1.1 CSV shows 32.5% untagged spend across GCP and AWS NAT Gateway.",
                },
                "rate_optimization": {
                    "commitment_coverage_percentage": "44.0%",  # conflicts with 75% claimed
                    "findings": "Actual committed EffectiveCost is 44.0%; GCP CUDs not yet adopted.",
                },
                "workload_optimization": {
                    "idle_and_orphaned_resource_cleanup": "184 unattached EBS volumes older than 30 days",
                    "non_prod_environment_scheduling": "Non-prod runs 24/7 (~$420K/yr waste)",
                    "maturity": "Crawl",
                },
                "unit_economics_and_kpis": {
                    "primary_unit_metrics": "Cloud cost per shipped parcel ($0.14 vs $0.11 target)",
                    "maturity": "Crawl",
                },
                "organizational_governance_and_culture": {
                    "finops_operating_model": "Informal decentralized working group",
                    "maturity": "Crawl",
                },
            },
            "observations_and_findings": [
                {
                    "finding_id": "FND-001",
                    "domain": "Cost Allocation",
                    "severity": "High",
                    "description": "Self-assessment claims 85% allocation while FOCUS billing shows 67.5%.",
                    "business_impact": "Overstated chargeback accuracy",
                    "root_cause": "Warn-only tagging policies and missing CI/CD enforcement",
                }
            ],
            "actionable_recommendations": [
                {
                    "recommendation_id": "REC-001",
                    "title": "Enforce mandatory CostCenter and Owner tags via SCP and CI/CD",
                    "domain": "Cost Allocation",
                    "priority": "P1",
                    "effort": "Low",
                    "financial_impact": "Raises verified allocation from 67.5% to 95%",
                    "owner": "Platform Engineering",
                    "target_timeline": "Days 1-30",
                }
            ],
        }

        merged = etl_merge_finops_extractions(
            extractions=[spreadsheet_ext, narrative_ext],
            source_directory=str(TEST_SAMPLE_DIR),
            source_files=insp["files_processed"],
            persist=True,
        )
        assert merged["status"] == "SUCCESS"
        assert merged["persisted"] is True
        assert merged["is_valid"] is True

        # Cross-asset discrepancies surfaced cleanly
        conflict_fields = {c.get("field") for c in merged["conflicts_detected"]}
        assert "domains.cost_allocation_and_metadata.allocation_percentage" in conflict_fields
        assert "domains.rate_optimization.commitment_coverage_percentage" in conflict_fields

        # Unassessed domains remain blank (zero fabrication)
        assert merged["data"]["domains"]["sustainability"]["maturity"] == ""
        assert merged["data"]["domains"]["ai_and_data_platforms"]["maturity"] == ""

        # Downstream partial-data Word, Excel, and PowerPoint artifacts all render cleanly
        docx_msg = create_standard_doc_from_file("Northwind Cloud Logistics", schema_type="finops")
        assert docx_msg.startswith("SUCCESS:"), docx_msg

        xlsx_path = export_finops_assessment_spreadsheet(
            output_path=str(tmp_path / "northwind_finops.xlsx")
        )
        assert os.path.isfile(xlsx_path)

        pptx_path = create_executive_deck("Northwind Cloud Logistics", schema_type="finops")
        assert pptx_path.endswith(".pptx")
        assert os.path.isfile(pptx_path)
