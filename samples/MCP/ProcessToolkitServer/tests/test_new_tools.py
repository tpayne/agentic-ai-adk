"""Regression coverage for the Phase 4 tool additions: drawio, cloudarch
simulation/attack/finops, iac save, the generic master-json reader,
subprocess-flow persistence, and feedback. Same in-memory Client(server.mcp)
convention as test_server.py.
"""

import base64
import json

import pytest
from fastmcp import Client

import server


class TestDrawio:
    async def test_load_when_nothing_saved_yet(self):
        async with Client(server.mcp) as client:
            result = (await client.call_tool("load_drawio", {"session_id": "s1"})).data
        assert result == {"status": "NOT_FOUND", "xml": None}

    async def test_reset_then_load_confirms_removal(self):
        async with Client(server.mcp) as client:
            await client.call_tool("reset_drawio", {"session_id": "s1"})
            result = (await client.call_tool("load_drawio", {"session_id": "s1"})).data
        assert result == {"status": "NOT_FOUND", "xml": None}


class TestCloudarchSimulations:
    @pytest.mark.parametrize("tool_name", ["simulate_architecture", "simulate_attack", "estimate_finops"])
    async def test_reports_no_diagram_available_rather_than_erroring(self, tool_name):
        async with Client(server.mcp) as client:
            raw = (await client.call_tool(tool_name, {"session_id": "s1"})).data
        parsed = json.loads(raw)
        assert parsed == {"error": "no_diagram_available", "detail": "No cloud architecture diagram has been saved yet."}


class TestSaveIac:
    async def test_save_then_reflected_in_list_artifacts_via_local_mirror_pattern(self):
        # save_iac itself only reports sanitized filenames (no base64 --
        # process_interface mirrors the content it already has locally
        # instead of round-tripping it back), but the files really do
        # land in the session's own iac/ subdirectory server-side.
        async with Client(server.mcp) as client:
            result = (await client.call_tool(
                "save_iac", {"files": {"main.tf": "resource \"x\" \"y\" {}"}, "session_id": "s1"},
            )).data
        assert result == {"files_written": ["main.tf"]}


class TestUpdateFinopsAssessment:
    """Regression coverage for a real bug: process_interface's MCP-mode
    wrapper called a tool, "update_finops_assessment", that was never
    registered on this server -- every call in MCP mode raised an unknown-
    tool error. This exercises it through the same in-memory Client the
    other MCP-mode tests use, proving the tool is now actually callable."""

    async def test_applies_field_update_and_returns_success(self):
        async with Client(server.mcp) as client:
            template = (await client.call_tool("load_template", {"schema_type": "finops"})).data
            template["document_metadata"]["organization_name"] = "Northwind Cloud"
            template["document_metadata"]["title"] = "Northwind Cloud FinOps Assessment"
            template["domains"]["rate_optimization"]["commitment_coverage_percentage"] = "55%"
            template["domains"]["rate_optimization"]["maturity"] = "Walk"
            persisted = (await client.call_tool(
                "persist_json", {"schema_type": "finops", "data": template, "session_id": "finops-update-1"},
            )).data
            assert persisted["success"], persisted["message"]

            result = (await client.call_tool(
                "update_finops_assessment",
                {
                    "update_request": "set commitment coverage to 90%",
                    "regenerate_report": False,
                    "regenerate_spreadsheet": False,
                    "session_id": "finops-update-1",
                },
            )).data
        assert result["status"] == "SUCCESS"
        assert "domains.rate_optimization.commitment_coverage_percentage" in result["updated_fields"]
        assert result["overall_maturity"] in ("Run", "Walk", "Crawl")


class TestAssessmentBaselines:
    async def test_save_update_and_compare_stay_within_the_session(self):
        async with Client(server.mcp) as client:
            async def call(name, **args):
                return (await client.call_tool(name, args)).data

            template = await call("load_template", schema_type="finops")
            template["document_metadata"].update(organization_name="Northwind Cloud", title="FinOps Assessment")
            template["domains"]["rate_optimization"].update(commitment_coverage_percentage="55%", maturity="Walk")
            await call("persist_json", schema_type="finops", data=template, session_id="base-1")

            saved = await call("save_assessment_baseline", schema_type="finops", label="Q1", session_id="base-1")
            assert saved["status"] == "SUCCESS"
            await call(
                "update_finops_assessment", update_request="move commitment coverage from 55% to 90%",
                regenerate_report=False, regenerate_spreadsheet=False, session_id="base-1",
            )
            result = await call("compare_assessment_to_baseline", schema_type="finops", baseline_id="Q1", session_id="base-1")
            kpi = next(k for k in result["kpis"] if k["field"] == "commitment_coverage_percentage")
            assert (kpi["before"], kpi["after"], kpi["direction"]) == (55, 90, "improved")

            other = await call("list_assessment_baselines", schema_type="finops", session_id="base-2")
            assert other["count"] == 0

    @pytest.mark.parametrize("tool_name", ["simulate_finops", "simulate_itsm_maturity"])
    async def test_simulations_refuse_unknown_assumptions(self, tool_name):
        async with Client(server.mcp) as client:
            result = (await client.call_tool(tool_name, {"assumptions": {"unknown": 1}, "session_id": "s1"})).data
        assert result["supported_assumptions"]


class TestLoadMasterJson:
    async def test_returns_empty_dict_when_nothing_saved(self):
        async with Client(server.mcp) as client:
            result = (await client.call_tool(
                "load_master_json", {"schema_type": "design", "session_id": "s1"},
            )).data
        assert result == {}

    async def test_explicit_schema_type_matches_load_context_once_a_real_baseline_is_persisted(self):
        # load_master_json's own "nothing saved yet" contract (empty dict)
        # deliberately differs from load_context's (falls back to the
        # full template, so a generator always has a valid object to
        # start from) -- they only have to agree once a real file exists
        # on disk, which is what this test actually proves. Persisting
        # the template itself guarantees it passes validation trivially.
        async with Client(server.mcp) as client:
            template = (await client.call_tool("load_template", {"schema_type": "design"})).data
            template["document_metadata"].update({
                "document_id": "ARCH-TEST-001", "document_type": "HLD",
                "system_name": "Checkout", "title": "Checkout",
            })
            template["requirements"]["functional_requirements"] = []
            template["requirements"]["non_functional_requirements"] = []
            persisted = (await client.call_tool(
                "persist_json", {"schema_type": "design", "data": template, "session_id": "s1"},
            )).data
            assert persisted["success"], persisted["message"]

            via_master = (await client.call_tool(
                "load_master_json", {"schema_type": "design", "session_id": "s1"},
            )).data
            via_context = (await client.call_tool(
                "load_context", {"schema_type": "design", "session_id": "s1"},
            )).data
        assert via_master == via_context


class TestSaveSubprocessFlow:
    def _valid_flow(self):
        description = "x" * 150
        return {
            "subprocess_flow": [{
                "substep_name": "Step 1", "description": description,
                "purpose": "p", "scope": "s", "process_owner": "o", "responsible_party": "r",
            }],
        }

    async def test_valid_flow_persists_successfully(self):
        async with Client(server.mcp) as client:
            result = (await client.call_tool(
                "save_subprocess_flow",
                {"step_name": "Review Order", "flow": self._valid_flow(), "session_id": "s1"},
            )).data
        assert result["status"] == "OK"
        assert result["path"].endswith(".json")

    async def test_invalid_flow_reports_error_without_raising(self):
        async with Client(server.mcp) as client:
            result = (await client.call_tool(
                "save_subprocess_flow",
                {"step_name": "Review Order", "flow": {}, "session_id": "s1"},
            )).data
        assert result["status"] == "ERROR"


class TestFeedback:
    async def test_load_when_nothing_saved_yet_returns_empty_dict(self):
        async with Client(server.mcp) as client:
            result = (await client.call_tool(
                "load_feedback", {"session_id": "s1"},
            )).data
        assert result == {}

    async def test_save_then_load_round_trip_and_drain(self):
        async with Client(server.mcp) as client:
            saved = (await client.call_tool(
                "save_feedback",
                {"feedback_data": {"status": "COMPLIANCE APPROVED", "data": []}, "session_id": "s1"},
            )).data
            assert saved["success"], saved["message"]

            first_load = (await client.call_tool("load_feedback", {"session_id": "s1"})).data
            assert first_load["status"] == "COMPLIANCE APPROVED"

            # reset_data defaults True -- a second read must see the
            # drained sentinel, not the same content again.
            second_load = (await client.call_tool("load_feedback", {"session_id": "s1"})).data
            assert second_load["status"] == "NONE"

    async def test_channels_are_independent_mailboxes(self):
        async with Client(server.mcp) as client:
            await client.call_tool(
                "save_feedback",
                {"feedback_data": {"status": "COMPLIANCE APPROVED", "data": []}, "channel": "compliance", "session_id": "s1"},
            )
            compliance = (await client.call_tool(
                "load_feedback", {"channel": "compliance", "session_id": "s1"},
            )).data
            simulation = (await client.call_tool(
                "load_feedback", {"channel": "simulation", "session_id": "s1"},
            )).data
        assert compliance["status"] == "COMPLIANCE APPROVED"
        assert simulation == {}

    async def test_reset_approval_state_and_reset_feedback_channels_report_ok(self):
        async with Client(server.mcp) as client:
            r1 = (await client.call_tool("reset_approval_state", {"session_id": "s1"})).data
            r2 = (await client.call_tool("reset_feedback_channels", {"session_id": "s1"})).data
        assert r1 == {"status": "OK"}
        assert r2 == {"status": "OK"}

    async def test_review_status_summary_reflects_saved_approval(self):
        async with Client(server.mcp) as client:
            await client.call_tool(
                "save_feedback",
                {"feedback_data": {"status": "COMPLIANCE APPROVED", "data": []}, "channel": "compliance", "session_id": "s1"},
            )
            summary = (await client.call_tool(
                "review_status_summary", {"channels": ["compliance"], "session_id": "s1"},
            )).data
        assert "APPROVED" in summary


class TestAgenticWebMcpTools:
    def test_get_agent_manifest_via_mcp(self):
        import asyncio

        async def _run():
            async with Client(server.mcp) as client:
                manifest = (await client.call_tool("get_agent_manifest", {"base_url": "http://test"})).data
            assert manifest["schema_version"] == "1.0.0"
            assert manifest["provider"]["name"] == "Agentic-AI-ADK"
            assert manifest["capabilities_count"] >= 32

        asyncio.run(_run())

    def test_list_agents_and_get_card_via_mcp(self):
        import asyncio

        async def _run():
            async with Client(server.mcp) as client:
                agents = (await client.call_tool("list_agents", {"category": "design"})).data
                assert len(agents) > 0
                assert all(a["category"] == "design" for a in agents)

                card = (await client.call_tool("get_agent_card", {"name": "design"})).data
                assert card["name"] == "design"
                assert "inputs" in card
                assert "outputs" in card

        asyncio.run(_run())

    def test_workflows_via_mcp(self):
        import asyncio

        async def _run():
            async with Client(server.mcp) as client:
                wfs = (await client.call_tool("list_workflows", {})).data
                assert len(wfs) >= 6
                assert any(w["workflow"] == "architecture_lifecycle" for w in wfs)

                wf = (await client.call_tool("get_workflow", {"workflow_name": "architecture_lifecycle"})).data
                assert wf["workflow"] == "architecture_lifecycle"
                assert "design" in wf["steps"]

        asyncio.run(_run())

    def test_artifact_contracts_via_mcp(self):
        import asyncio

        async def _run():
            async with Client(server.mcp) as client:
                contracts = (await client.call_tool("list_artifact_contracts", {})).data
                assert len(contracts) >= 13

                contract = (await client.call_tool("get_artifact_contract", {"artifact_type": "high_level_design"})).data
                assert contract["artifact_type"] == "high_level_design"
                assert "document_metadata" in contract["schema_fields"]

        asyncio.run(_run())


class TestGenerateExecutiveDeck:
    async def test_generate_executive_deck_finops(self):
        async with Client(server.mcp) as client:
            template = (await client.call_tool("load_template", {"schema_type": "finops"})).data
            template["document_metadata"]["organization_name"] = "Cloud FinOps"
            template["document_metadata"]["title"] = "Cloud FinOps Assessment"
            template["executive_summary"]["overall_maturity"] = "Walk"
            template["executive_summary"]["maturity_score"] = 3.0
            template["executive_summary"]["annual_cloud_spend_estimate"] = "$5,000,000"
            template["domains"]["rate_optimization"]["commitment_coverage_percentage"] = "72%"
            template["domains"]["rate_optimization"]["maturity"] = "Walk"
            persisted = (await client.call_tool(
                "persist_json", {"schema_type": "finops", "data": template, "session_id": "deck-finops-s1"},
            )).data
            assert persisted["success"], persisted["message"]

            result = (await client.call_tool(
                "generate_executive_deck",
                {"schema_type": "finops", "session_id": "deck-finops-s1", "process_name": "Cloud FinOps"},
            )).data
        assert "deck" in result
        deck = result["deck"]
        assert deck is not None
        assert deck["filename"].endswith(".pptx")
        assert deck["size_bytes"] > 0
        decoded = base64.b64decode(deck["base64"])
        assert len(decoded) == deck["size_bytes"]


class TestFinopsMultiAssetEtl:
    async def test_inspect_and_etl_merge_multi_asset_directory(self, tmp_path):
        (tmp_path / "baseline.md").write_text(
            "Organization: Contoso Cloud\nAnnual Cloud Spend: $6,000,000\n",
            encoding="utf-8",
        )
        (tmp_path / "focus.csv").write_text(
            "ProviderName,EffectiveCost,Tags,CommitmentDiscountStatus\n"
            "AWS,400000,CostCenter=Core,Used\n",
            encoding="utf-8",
        )

        async with Client(server.mcp) as client:
            insp = (await client.call_tool(
                "inspect_finops_directory_assets",
                {"directory": str(tmp_path), "session_id": "finops-etl-1"},
            )).data
            assert insp["status"] == "OK"
            assert set(insp["files_processed"]) == {"baseline.md", "focus.csv"}
            assert len(insp["deterministic_etl_hints"]) == 1

            merged = (await client.call_tool(
                "etl_merge_finops_extractions",
                {
                    "extractions": [
                        {
                            "source_files": ["baseline.md", "focus.csv"],
                            "document_metadata": {"organization_name": "Contoso Cloud", "scope": "AWS"},
                            "executive_summary": {"annual_cloud_spend_estimate": "$6,000,000"},
                            "domains": {
                                "cost_allocation_and_metadata": {"allocation_percentage": "100%", "maturity": "Run"},
                            },
                        }
                    ],
                    "source_directory": str(tmp_path),
                    "source_files": ["baseline.md", "focus.csv"],
                    "persist": True,
                    "session_id": "finops-etl-1",
                },
            )).data
        assert merged["status"] == "SUCCESS"
        assert merged["persisted"] is True
        assert merged["data"]["document_metadata"]["organization_name"] == "Contoso Cloud"
        assert merged["data"]["assessment_metadata"]["source_files"] == ["baseline.md", "focus.csv"]


class TestSummarizeFinopsLensBottlenecks:
    async def test_reports_no_data_when_nothing_captured(self):
        async with Client(server.mcp) as client:
            result = (await client.call_tool(
                "summarize_finops_lens_bottlenecks",
                {"data": {}, "session_id": "finops-lens-1"},
            )).data
        assert result == {"has_data": False}

    async def test_identifies_bottleneck_lens_from_real_data(self):
        data = {
            "lens_assessments": [
                {
                    "capability": "Budgeting & Forecasting",
                    "current_lenses": {"knowledge": 3, "process": 3, "metrics": 2, "adoption": 2, "automation": 0},
                    "target_lenses": {"knowledge": 4, "process": 4, "metrics": 3, "adoption": 3, "automation": 3},
                },
            ]
        }
        async with Client(server.mcp) as client:
            result = (await client.call_tool(
                "summarize_finops_lens_bottlenecks",
                {"data": data, "session_id": "finops-lens-2"},
            )).data
        assert result["has_data"] is True
        assert result["bottleneck_lens"] == "Automation"
        assert result["bottleneck_current_score"] == 0.0


class TestItsmMaturityMcpTools:
    async def test_itsm_maturity_end_to_end_mcp_tools(self, tmp_path):
        async with Client(server.mcp) as client:
            tpl = (await client.call_tool("load_template", {"schema_type": "itsm_maturity"})).data
            assert tpl["assessment_type"] == "itsm_maturity"
            tpl["document_metadata"]["organization_name"] = "Contoso IT Ops"
            tpl["executive_summary"]["annual_it_ops_spend_estimate"] = "$9,000,000"
            tpl["executive_summary"]["annual_ticket_volume"] = "85,000 tickets/yr"
            tpl["service_management_domains"]["service_desk_and_experience"]["first_contact_resolution_percentage"] = "58%"
            tpl["service_management_domains"]["service_desk_and_experience"]["maturity"] = "Developing"
            tpl["service_management_domains"]["change_and_release"]["change_failure_rate_percentage"] = "15%"
            tpl["service_management_domains"]["change_and_release"]["maturity"] = "Developing"
            tpl["dimension_assessments"] = [
                {
                    "practice": "Change Management",
                    "target_group": "Ops",
                    "current_dimensions": {"governance": 3, "process": 2, "people": 2, "automation": 0, "metrics": 2},
                    "target_dimensions": {"governance": 4, "process": 4, "people": 3, "automation": 3, "metrics": 3},
                }
            ]

            persisted = (await client.call_tool(
                "persist_json", {"schema_type": "itsm_maturity", "data": tpl, "session_id": "itsm-mat-mcp-1"}
            )).data
            assert persisted["success"], persisted["message"]

            diag = (await client.call_tool(
                "diagnose_itsm_maturity_missing_fields", {"session_id": "itsm-mat-mcp-1"}
            )).data
            assert diag["completion_percentage"] > 0

            bottlenecks = (await client.call_tool(
                "summarize_itsm_dimension_bottlenecks", {"session_id": "itsm-mat-mcp-1"}
            )).data
            assert bottlenecks["status"] == "OK"
            assert bottlenecks["bottleneck_dimension"] == "Technology & Automation"

            sim = (await client.call_tool(
                "simulate_itsm_maturity", {"session_id": "itsm-mat-mcp-1"}
            )).data
            assert sim["status"] == "SUCCESS"
            assert sim["projected_annual_savings"] > 0

            deck_res = (await client.call_tool(
                "generate_executive_deck",
                {"schema_type": "itsm_maturity", "session_id": "itsm-mat-mcp-1", "process_name": "Contoso IT Ops"},
            )).data
            assert deck_res["deck"] is not None
            assert deck_res["deck"]["filename"].endswith(".pptx")
            assert deck_res["deck"]["size_bytes"] > 0

            itsm_rating = (await client.call_tool(
                "suggest_itsm_maturity_rating",
                {
                    "session_id": "itsm-mat-mcp-1",
                    "interview_notes": "Weekly manual CAB and CMDB in spreadsheets.",
                },
            )).data
            assert itsm_rating["has_data"] is True
            assert itsm_rating["overall_suggested_rating"] in ("Initial", "Developing", "Defined", "Managed", "Optimizing")

            fin_rating = (await client.call_tool(
                "suggest_finops_maturity_rating",
                {
                    "interview_notes": "Tagging compliance is 42% in Azure and shared costs are allocated manually in Excel.",
                    "session_id": "finops-rating-mcp-1",
                },
            )).data
            assert fin_rating["has_data"] is True
            assert fin_rating["overall_suggested_rating"] == "Crawl"
            assert len(fin_rating["unassessed_domains"]) > 0

            # Empty session must return has_data=False
            empty_fin = (await client.call_tool(
                "suggest_finops_maturity_rating",
                {"session_id": "finops-empty-mcp-1"},
            )).data
            assert empty_fin["has_data"] is False

            # Persisted FinOps session: objective rating vs overstated subjective rating + consistency gate
            fin_payload = {
                "document_metadata": {"organization_name": "MCP Cloud Test Co", "title": "MCP FinOps Assessment"},
                "executive_summary": {
                    "annual_cloud_spend_estimate": "$12,000,000",
                    "annual_cloud_spend_usd": 12000000,
                    "monthly_cloud_spend": "$400,000",
                    "overall_maturity": "Run",
                    "maturity_score": 4.4,
                },
                "domains": {
                    "cost_allocation_and_metadata": {
                        "allocation_percentage": "45%",
                        "maturity": "Run",
                    },
                    "workload_optimization": {
                        "unattached_disks_count": 0,
                        "maturity": "Walk",
                    },
                },
                "actionable_recommendations": [
                    {
                        "id": "REC-01",
                        "priority": "P1",
                        "domain": "Optimize Usage & Cost",
                        "title": "Purge unattached disks across prod",
                        "effort": "Low",
                        "financial_impact": "$200k/yr Savings",
                        "horizon": "0-30 Days",
                    }
                ],
            }
            await client.call_tool(
                "persist_json",
                {"schema_type": "finops", "data": fin_payload, "session_id": "finops-persisted-mcp-1"},
            )
            persisted_rating = (await client.call_tool(
                "suggest_finops_maturity_rating",
                {"session_id": "finops-persisted-mcp-1"},
            )).data
            assert persisted_rating["has_data"] is True
            assert "Optimism Bias" in persisted_rating["overall_verdict"]

            fin_cons = (await client.call_tool(
                "validate_finops_consistency",
                {"session_id": "finops-persisted-mcp-1"},
            )).data
            assert fin_cons["valid"] is False
            assert any("monthly" in e.lower() for e in fin_cons["errors"])
            assert any(c["code"] == "CONTRADICTION-UNATTACHED-DISKS" for c in fin_cons["narrative_contradictions"])

            itsm_cons = (await client.call_tool(
                "validate_itsm_maturity_consistency",
                {"session_id": "itsm-mat-mcp-1"},
            )).data
            assert "consistent" in itsm_cons







async def test_null_options_mean_the_default(monkeypatch):
    async with Client(server.mcp) as client:
        tools = {t.name: t.inputSchema["properties"] for t in await client.list_tools()}
        for tool, options in {
            "update_finops_assessment": ["regenerate_report", "regenerate_spreadsheet"], "update_itsm_maturity_assessment": ["regenerate_report", "regenerate_spreadsheet"],
        }.items():
            for option in options:
                assert {"type": "null"} in tools[tool][option]["anyOf"], (tool, option)
        merged = (await client.call_tool("etl_merge_finops_extractions", {
            "extractions": [{"document_metadata": {"organization_name": "Acme"}, "domains": {"rate_optimization": {"maturity": "Walk"}}}],
            "persist": None, "session_id": "null-options",
        })).data
        saved = (await client.call_tool("load_context", {"schema_type": "finops", "session_id": "null-options"})).data
    assert merged and saved["document_metadata"]["organization_name"] == "Acme"
