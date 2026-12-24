"""Tests for C2M2 v2.1 and NIST CSF 2.0 MCP tools in ProcessToolkitServer."""

from __future__ import annotations

import json
import pytest
from fastmcp import Client

import dispatch
import server


class TestCyberMaturityDispatchAndMcpTools:
    def test_c2m2_and_nist_csf_registered_in_dispatch(self):
        assert "c2m2" in dispatch.DOMAINS
        assert "nist_csf" in dispatch.DOMAINS
        assert dispatch.resolve_schema_type("c2m2_assessment") == "c2m2"
        assert dispatch.resolve_schema_type("nist_csf_2") == "nist_csf"
        assert dispatch.resolve_schema_type("csf") == "nist_csf"

    @pytest.mark.asyncio
    async def test_mcp_exposes_and_executes_c2m2_and_nist_csf_tools(self):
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

            # Smoke-test rating suggestion over MCP client
            res_c2m2 = await client.call_tool(
                "suggest_c2m2_rating",
                {"interview_notes": "Critical patch SLA is 55%, MFA coverage is 70%, MTTD is 24 hours."},
            )
            payload_c2m2 = json.loads(res_c2m2.content[0].text)
            assert payload_c2m2["status"] == "SUCCESS"
            assert 0.0 <= payload_c2m2["overall_suggested_score"] <= 3.0

            res_nist = await client.call_tool(
                "suggest_nist_csf_rating",
                {"interview_notes": "Critical patch SLA is 62%, MFA coverage is 85%, backup restore verification is 78%."},
            )
            payload_nist = json.loads(res_nist.content[0].text)
            assert payload_nist["status"] == "SUCCESS"
            assert 1.0 <= payload_nist["overall_suggested_score"] <= 4.0
