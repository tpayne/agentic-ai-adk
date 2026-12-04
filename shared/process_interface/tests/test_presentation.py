import base64
import os
import pytest

from process_interface import config, _transport
from process_interface.docgen.presentation import create_executive_deck
from process_toolkit import paths
from process_toolkit.schema.finops_json import FINOPS_TEMPLATE, persist_final_finops_json


class TestPresentationLocalMode:
    def test_local_mode_generates_deck(self, tmp_path, monkeypatch):
        monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
        monkeypatch.setenv("PROCESS_TOOLKIT_MODE", "local")

        import copy

        sample = copy.deepcopy(FINOPS_TEMPLATE)
        sample["document_metadata"]["organization_name"] = "Test Corp"
        sample["document_metadata"]["title"] = "Test Corp FinOps Assessment"
        sample["executive_summary"]["overall_maturity"] = "Walk"
        sample["executive_summary"]["maturity_score"] = 3.0
        sample["executive_summary"]["annual_cloud_spend_estimate"] = "$5,000,000"
        sample["domains"]["rate_optimization"]["commitment_coverage_percentage"] = "72%"
        sample["domains"]["rate_optimization"]["maturity"] = "Walk"
        assert persist_final_finops_json(sample).startswith("SUCCESS:")

        result = create_executive_deck("Test Corp", schema_type="finops")
        assert result.endswith(".pptx")
        assert os.path.isfile(result)
        assert os.path.getsize(result) > 0


class TestPresentationMcpMode:
    def test_mcp_mode_calls_transport_and_materializes(self, tmp_path, monkeypatch):
        monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
        monkeypatch.setenv("PROCESS_TOOLKIT_MODE", "mcp")
        monkeypatch.setenv("PROCESS_TOOLKIT_MCP_URL", "http://127.0.0.1:8765/mcp")

        calls = []
        fake_bytes = b"fake pptx bytes"
        fake_b64 = base64.b64encode(fake_bytes).decode("ascii")

        def fake_call(tool_name, arguments):
            calls.append((tool_name, arguments))
            return {
                "message": "SUCCESS: generated deck",
                "deck": {
                    "filename": "Test_Corp_Executive_Deck.pptx",
                    "base64": fake_b64,
                    "size_bytes": len(fake_bytes),
                },
            }

        monkeypatch.setattr(_transport, "call", fake_call)

        msg = create_executive_deck("Test Corp", schema_type="finops")
        assert msg == "SUCCESS: generated deck"
        assert len(calls) == 1
        assert calls[0][0] == "generate_executive_deck"
        assert calls[0][1]["schema_type"] == "finops"
        assert calls[0][1]["process_name"] == "Test Corp"

        # Check materialized file
        local_path = paths.output_path("Test_Corp_Executive_Deck.pptx")
        assert os.path.isfile(local_path)
        with open(local_path, "rb") as f:
            assert f.read() == fake_bytes
