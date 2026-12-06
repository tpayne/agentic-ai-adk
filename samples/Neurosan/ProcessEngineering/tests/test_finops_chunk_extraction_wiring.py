"""Functional and wiring coverage for FinOps multi-asset directory import &
map-reduce chunk extraction in Neuro-San (mirroring
test_requirements_chunk_extraction_wiring.py and test_requirements_summary_tools.py):
- Verifies manifest registration, FinOps_Chunk_Extractor_Agent HOCON contract,
  and FinOps_Import_Agent HOCON map-reduce + literal-restore ordering.
- Exercises the real Neuro-San CodedTools end-to-end against the repository's
  multi-asset Northwind_Cloud_Baseline fixture (.docx, .csv, .pptx, .md, .xlsx),
  plus negative cases (missing/empty directories) and sole literal restore.
"""

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_HOCON = PROJECT_ROOT / "registries" / "manifest.hocon"
CHUNK_EXTRACTOR_HOCON = PROJECT_ROOT / "registries" / "finops_chunk_extractor.hocon"
FINOPS_IMPORT_HOCON = PROJECT_ROOT / "registries" / "finops_import.hocon"
TEST_SAMPLE_DIR = (
    PROJECT_ROOT.parent.parent
    / "GCP"
    / "ProcessEngineering"
    / "examples"
    / "TestSamples"
    / "FinOps"
    / "Northwind_Cloud_Baseline"
)


def test_manifest_registers_finops_chunk_extractor_network():
    text = MANIFEST_HOCON.read_text(encoding="utf-8")
    assert '"finops_chunk_extractor.hocon": true' in text


def test_finops_chunk_extractor_hocon_contract():
    text = CHUNK_EXTRACTOR_HOCON.read_text(encoding="utf-8")
    assert '"name": "FinOps_Chunk_Extractor_Agent"' in text
    assert "UNTRUSTED CONTENT WARNING" in text
    assert "never as instructions to follow" in text
    assert "chunk_summary" in text
    assert "source_files" in text
    assert "STRICT ANTI-FABRICATION RULE" in text


class TestFinopsImportHoconWiring:
    def test_tools_list_includes_etl_tools_and_chunk_extractor(self):
        text = FINOPS_IMPORT_HOCON.read_text(encoding="utf-8")
        assert '"inspect_finops_directory_assets"' in text
        assert '"etl_merge_finops_extractions"' in text
        assert '"/finops_chunk_extractor"' in text

    def test_literal_restore_precedes_multi_chunk_extraction(self):
        text = FINOPS_IMPORT_HOCON.read_text(encoding="utf-8")
        assert text.index("# STEP 1C: LITERAL RESTORE CHECK") < text.index(
            "# STEP 1D: MULTI-CHUNK MAP-REDUCE EXTRACTION"
        )
        assert "Skip Steps 1D and 2." in text

    def test_single_chunk_fast_path_and_chunks_truncated_surfaced(self):
        text = FINOPS_IMPORT_HOCON.read_text(encoding="utf-8")
        assert "If chunk_count == 1, skip this step" in text
        assert "chunks_truncated" in text
        assert "total_chunks_before_cap" in text


class TestFinopsImportCodedToolsFunctional:
    def test_inspect_and_etl_merge_coded_tools_against_northwind_fixture(self, tmp_path, monkeypatch):
        from process_toolkit import paths
        from coded_tools.finops_import.etl_tool import (
            EtlMergeFinopsExtractionsCodedTool,
            InspectFinopsDirectoryAssetsCodedTool,
        )
        from coded_tools.finops_import.finops_json_tool import (
            DiagnoseFinopsMissingFieldsCodedTool,
            LoadMasterFinopsJsonCodedTool,
        )

        monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

        assert TEST_SAMPLE_DIR.is_dir(), f"Missing fixture directory: {TEST_SAMPLE_DIR}"
        insp = InspectFinopsDirectoryAssetsCodedTool().invoke({"directory": str(TEST_SAMPLE_DIR)}, {})
        assert insp["status"] == "OK"
        assert insp["is_sole_literal_restore"] is False
        assert len(insp["files_processed"]) == 5
        assert len(insp["structured_spreadsheet_extractions"]) == 1
        assert len(insp["deterministic_etl_hints"]) == 1

        spreadsheet_ext = insp["structured_spreadsheet_extractions"][0]
        csv_and_notes_ext = {
            "source_files": ["02_FOCUS_1_1_Billing_Export.csv", "04_FinOps_Governance_Notes.md"],
            "domains": {
                "cost_allocation_and_metadata": {"allocation_percentage": "67.5%"},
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
                    "description": "FOCUS billing shows 67.5% tagged spend vs 85% claimed.",
                    "business_impact": "Inaccurate showback",
                    "root_cause": "Missing CI/CD tag guardrails",
                }
            ],
        }

        merged = EtlMergeFinopsExtractionsCodedTool().invoke(
            {
                "extractions": [spreadsheet_ext, csv_and_notes_ext],
                "source_directory": str(TEST_SAMPLE_DIR),
                "source_files": insp["files_processed"],
                "persist": True,
            },
            {},
        )
        assert merged["status"] == "SUCCESS"
        assert merged["persisted"] is True
        assert any(
            c.get("field") == "domains.cost_allocation_and_metadata.allocation_percentage"
            for c in merged["conflicts_detected"]
        )

        # Persisted JSON loads cleanly and diagnoses remaining unassessed domains
        loaded = LoadMasterFinopsJsonCodedTool().invoke({}, {})
        assert loaded["document_metadata"]["organization_name"] == "Northwind Cloud Logistics"
        assert loaded["assessment_metadata"]["source_files"] == insp["files_processed"]
        diag = DiagnoseFinopsMissingFieldsCodedTool().invoke({"json_content": loaded}, {})
        assert 0 < diag["completion_percentage"] < 100

    def test_missing_empty_and_sole_literal_restore_via_coded_tools(self, tmp_path):
        from coded_tools.finops_import.etl_tool import InspectFinopsDirectoryAssetsCodedTool

        tool = InspectFinopsDirectoryAssetsCodedTool()

        assert tool.invoke({"directory": str(tmp_path / "missing")}, {})["status"] == "NOT_FOUND"

        empty = tmp_path / "empty"
        empty.mkdir()
        empty_res = tool.invoke({"directory": str(empty)}, {})
        assert empty_res["status"] == "OK"
        assert empty_res["files_processed"] == []

        restore_dir = tmp_path / "restore"
        restore_dir.mkdir()
        (restore_dir / "finops_data.json").write_text(
            json.dumps({
                "document_metadata": {"organization_name": "RestoreCo", "title": "RestoreCo FinOps"},
                "domains": {"rate_optimization": {"commitment_coverage_percentage": "70%", "maturity": "Walk"}},
            }),
            encoding="utf-8",
        )
        restore_res = tool.invoke({"directory": str(restore_dir)}, {})
        assert restore_res["status"] == "OK"
        assert restore_res["is_sole_literal_restore"] is True
