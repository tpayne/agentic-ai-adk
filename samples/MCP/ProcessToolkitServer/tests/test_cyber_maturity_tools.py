"""End-to-end tests for all 24 C2M2 v2.1 and NIST CSF 2.0 MCP tools in ProcessToolkitServer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastmcp import Client

import dispatch
import server

REPO_ROOT = Path(__file__).resolve().parents[4]
C2M2_EXAMPLE = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "C2M2" / "c2m2_data.json"
NIST_EXAMPLE = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "NIST_CSF" / "nist_csf_data.json"
C2M2_SAMPLE_DIR = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "TestSamples" / "C2M2" / "GridCore_Energy_Baseline"
NIST_SAMPLE_DIR = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "TestSamples" / "NIST_CSF" / "Northstar_Financial_Baseline"


def _payload(res) -> dict:
    return json.loads(res.content[0].text)


class TestCyberMaturityDispatchAndMcpTools:
    def test_c2m2_and_nist_csf_registered_in_dispatch(self):
        assert "c2m2" in dispatch.DOMAINS
        assert "nist_csf" in dispatch.DOMAINS
        assert dispatch.resolve_schema_type("c2m2_assessment") == "c2m2"
        assert dispatch.resolve_schema_type("cyber_c2m2") == "c2m2"
        assert dispatch.resolve_schema_type("nist_csf_2") == "nist_csf"
        assert dispatch.resolve_schema_type("nist_csf_assessment") == "nist_csf"
        assert dispatch.resolve_schema_type("csf") == "nist_csf"

    @pytest.mark.asyncio
    async def test_mcp_exposes_and_executes_all_cyber_tools_and_error_guards(self):
        async with Client(server.mcp) as client:
            tools = await client.list_tools()
            names = {t.name for t in tools}

            expected_tools = {
                "diagnose_c2m2_missing_fields",
                "summarize_c2m2_dimension_bottlenecks",
                "suggest_c2m2_rating",
                "validate_c2m2_consistency",
                "export_c2m2_spreadsheet",
                "import_c2m2_spreadsheet",
                "simulate_c2m2",
                "update_c2m2_assessment",
                "inspect_c2m2_directory_assets",
                "etl_merge_c2m2_extractions",
                "next_c2m2_assessment_question",
                "record_c2m2_interview_response",
                "diagnose_nist_csf_missing_fields",
                "summarize_nist_csf_dimension_bottlenecks",
                "suggest_nist_csf_rating",
                "validate_nist_csf_consistency",
                "export_nist_csf_spreadsheet",
                "import_nist_csf_spreadsheet",
                "simulate_nist_csf",
                "update_nist_csf_assessment",
                "inspect_nist_csf_directory_assets",
                "etl_merge_nist_csf_extractions",
                "next_nist_csf_assessment_question",
                "record_nist_csf_interview_response",
            }
            missing = expected_tools - names
            assert not missing, f"Missing MCP tools: {sorted(missing)}"

            # 1. Missing-baseline export & executive deck return clean ERROR dict (never unhandled exception)
            for schema_type, tool_name, sid in (
                ("c2m2", "export_c2m2_spreadsheet", "empty-c2m2-sess"),
                ("nist_csf", "export_nist_csf_spreadsheet", "empty-nist-sess"),
            ):
                err_res = _payload(await client.call_tool(tool_name, {"data": {}, "session_id": sid}))
                assert err_res["status"] == "ERROR"
                deck_err = _payload(await client.call_tool("generate_executive_deck", {"schema_type": schema_type, "session_id": sid}))
                assert deck_err["deck"] is None and deck_err["message"].startswith("ERROR:")

            # 2. Full end-to-end execution for both C2M2 and NIST CSF 2.0
            for schema_type, alias, example_path, sample_dir, sid in (
                ("c2m2", "cyber_c2m2", C2M2_EXAMPLE, C2M2_SAMPLE_DIR, "mcp-c2m2-e2e"),
                ("nist_csf", "nist_csf_assessment", NIST_EXAMPLE, NIST_SAMPLE_DIR, "mcp-nist-e2e"),
            ):
                data = json.loads(example_path.read_text(encoding="utf-8"))
                saved = _payload(await client.call_tool("persist_json", {"schema_type": schema_type, "data": data, "session_id": sid}))
                assert saved["success"] is True, saved

                diag = _payload(await client.call_tool(f"diagnose_{schema_type}_missing_fields", {"session_id": sid}))
                assert diag["completion_percentage"] > 50

                dims = _payload(await client.call_tool(f"summarize_{schema_type}_dimension_bottlenecks", {"session_id": sid}))
                assert dims.get("has_data") or "dimension_averages" in dims or "averages" in dims, dims

                sug = _payload(await client.call_tool(f"suggest_{schema_type}_rating", {"interview_notes": None, "session_id": sid}))
                assert sug["status"] == "SUCCESS"

                val = _payload(await client.call_tool(f"validate_{schema_type}_consistency", {"session_id": sid}))
                assert "valid" in val or "status" in val

                sim = _payload(await client.call_tool(f"simulate_{schema_type}", {"session_id": sid, "assumptions": {"target_mfa_coverage_pct": 98}}))
                assert sim["status"] == "SUCCESS"

                # data={} falls back to saved baseline cleanly
                exp = _payload(await client.call_tool(f"export_{schema_type}_spreadsheet", {"data": {}, "session_id": sid}))
                assert exp["status"] == "SUCCESS"
                imp = _payload(await client.call_tool(
                    f"import_{schema_type}_spreadsheet",
                    {"file_path": exp["file_path"], "persist": None, "seed_from_baseline": None, "session_id": sid},
                ))
                assert imp["status"] == "SUCCESS"

                insp = _payload(await client.call_tool(f"inspect_{schema_type}_directory_assets", {"directory": str(sample_dir), "session_id": sid}))
                assert insp["status"] == "READY_FOR_ETL"

                etl = _payload(await client.call_tool(
                    f"etl_merge_{schema_type}_extractions",
                    {
                        "extractions": [{"document_metadata": {"organization_name": "ETL Test Org"}}],
                        "source_directory": None,
                        "persist": False,
                        "session_id": sid,
                    },
                ))
                assert etl["status"] == "SUCCESS"

                upd = _payload(await client.call_tool(
                    f"update_{schema_type}_assessment",
                    {
                        "update_request": "Update MFA coverage to 95%",
                        "interview_notes": None,
                        "regenerate_report": False,
                        "regenerate_deck": False,
                        "regenerate_spreadsheet": False,
                        "session_id": sid,
                    },
                ))
                assert upd["status"] == "SUCCESS"

                # Baselines
                bs = _payload(await client.call_tool("save_assessment_baseline", {"schema_type": schema_type, "label": "Q4_MCP", "session_id": sid}))
                assert bs["status"] == "SUCCESS"
                bl = _payload(await client.call_tool("list_assessment_baselines", {"schema_type": schema_type, "session_id": sid}))
                assert bl["count"] >= 1
                bc = _payload(await client.call_tool("compare_assessment_to_baseline", {"schema_type": schema_type, "baseline_id": "Q4_MCP", "session_id": sid}))
                assert bc["status"] == "SUCCESS"

                # Document & executive deck via alias
                doc_res = _payload(await client.call_tool("generate_document", {"schema_type": alias, "process_name": "MCP Alias", "session_id": sid}))
                assert doc_res["message"].startswith("SUCCESS"), doc_res
                deck_res = _payload(await client.call_tool("generate_executive_deck", {"schema_type": alias, "process_name": "MCP Alias", "session_id": sid}))
                assert deck_res["deck"] is not None

                # Guided interview next_question (with inline data) + record_response (with null optional strings)
                iv_sid = f"{sid}-interview"
                nq = _payload(await client.call_tool(
                    f"next_{schema_type}_assessment_question",
                    {"data": {"document_metadata": {"organization_name": "Inline MCP"}}, "session_id": iv_sid},
                ))
                assert nq["status"] == "QUESTION_READY"
                rec = _payload(await client.call_tool(
                    f"record_{schema_type}_interview_response",
                    {"response_status": "start", "organization_name": None, "answer_text": None, "session_id": iv_sid},
                ))
                assert rec["status"] in ("QUESTION_READY", "COMPLETE")

    @pytest.mark.asyncio
    async def test_individual_practices_and_subcategories_over_mcp(self):
        async with Client(server.mcp) as client:
            for schema_type, key, first, total in (("c2m2", "practice_responses", "ASSET-1a", 36), ("nist_csf", "subcategory_responses", "GV.OC-01", 31)):
                sid = f"mcp-{schema_type}-responses"
                record, following = f"record_{schema_type}_interview_response", f"next_{schema_type}_assessment_question"
                await client.call_tool(record, {"response_status": "start", "organization_name": "Acme", "session_id": sid})
                question = _payload(await client.call_tool(following, {"session_id": sid}))["next_question"]
                while not question.get("practices"):
                    await client.call_tool(record, {"step_id": question["step_id"], "answer_text": "Acme, all sites", "session_id": sid})
                    question = _payload(await client.call_tool(following, {"session_id": sid}))["next_question"]
                assert question["practices"][0]["id"] == first and len(question["practices"]) == total
                saved = _payload(await client.call_tool(record, {"step_id": question["step_id"], "answer_text": f"{first} is largely implemented", "session_id": sid}))
                assert saved["saved"] is True
                res = _payload(await client.call_tool(f"update_{schema_type}_assessment", {
                    "field_updates": {f"{key}.{first}": "Fully Implemented"}, "session_id": sid,
                    "regenerate_report": False, "regenerate_deck": False, "regenerate_spreadsheet": False,
                }))
                assert res["status"] == "SUCCESS" and f"{key}.{first}" in res["updated_fields"]
