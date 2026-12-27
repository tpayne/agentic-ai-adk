"""The creation pipeline's front-man learns the saved ratings from the document tool, with official names."""

import importlib
import json

import pytest


@pytest.mark.parametrize("framework, cls, items_key, item, name", [
    ("nist_csf", "GenerateNistCsfDocumentCodedTool", "category_assessments", "DE.CM", "Continuous Monitoring"),
    ("c2m2", "GenerateC2m2DocumentCodedTool", "practice_assessments", "ASSET-1", None),
])
def test_document_result_names_what_is_rated(tmp_path, monkeypatch, framework, cls, items_key, item, name):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    (tmp_path / f"{framework}_data.json").write_text(json.dumps({
        "document_metadata": {"organization_name": "Acme"}, items_key: [{"id": item, "current_score": 2.0, "assessed": True}],
    }))
    module = importlib.import_module(f"coded_tools.{framework}.doc_generation_tool")
    monkeypatch.setattr(module, "create_standard_doc_from_file", lambda *a, **k: "SUCCESS: saved.")
    result = getattr(module, cls)().invoke({}, {})
    assert result.startswith("SUCCESS: saved.") and f"{item} {name or ''}" in result and ": 2, " in result
    assert "never put it in a chart" in result
    monkeypatch.setattr(module, "create_standard_doc_from_file", lambda *a, **k: "ERROR: no data")
    assert getattr(module, cls)().invoke({}, {}) == "ERROR: no data"


@pytest.mark.parametrize("package", ["nist_csf", "nist_csf_update", "c2m2", "c2m2_update"])
def test_loop_control_knows_its_approval_when_the_model_sends_none(tmp_path, monkeypatch, package):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    from process_toolkit.feedback.iteration_feedback import save_iteration_feedback

    framework = package.removesuffix("_update")
    tool = importlib.import_module(f"coded_tools.{package}.loop_control_tool").LoopControlCodedTool()
    save_iteration_feedback({"status": "REVISION REQUIRED", "issues": [{"instruction": "Fix it"}]}, channel=f"{framework}_review")
    assert tool.invoke({"required": {}}, {})["verdict"] == "CONTINUE"
    save_iteration_feedback({"status": f"{framework.upper()}_REVIEW_APPROVED"}, channel=f"{framework}_review")
    assert tool.invoke({"required": {}}, {}) == {"verdict": "STOP", "reason": "APPROVED"}


@pytest.mark.parametrize("framework", ["finops", "itsm_maturity", "c2m2", "nist_csf"])
def test_a_review_that_was_not_saved_is_asked_for_once(tmp_path, monkeypatch, framework):
    """A live ITSM run ended with "no review has run yet", because the reviewer never saved its verdict."""
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    tool = importlib.import_module(f"coded_tools.{framework}.loop_control_tool").LoopControlCodedTool()
    args = {"required": {f"{framework}_review_status": "APPROVED"}, "max_iterations": 2}
    first = tool.invoke(args, {})
    assert first["verdict"] == "REVIEW_NOT_SAVED" and f"{framework}_review" in first["next_step"]
    assert tool.invoke(args, {}) == {"verdict": "CONTINUE", "iteration": 1, "max_iterations": 2}  # asked once, and not counted
    assert tool.invoke(args, {})["verdict"] == "REVIEW_NOT_SAVED"
    assert tool.invoke(args, {}) == {"verdict": "STOP", "reason": "MAX_ITERATIONS"}


@pytest.mark.parametrize("package", ["nist_csf", "nist_csf_update", "c2m2", "c2m2_update"])
def test_feedback_without_a_channel_reaches_the_right_mailbox(tmp_path, monkeypatch, package):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    framework = package.removesuffix("_update")
    tool = importlib.import_module(f"coded_tools.{package}.save_iteration_feedback_tool").SaveIterationFeedbackCodedTool()
    tool.invoke({"feedback": {"status": "REVISION REQUIRED", "issues": [{"instruction": "Fix it"}]}}, {})
    assert "Fix it" in (tmp_path / f"iteration_feedback_{framework}_review.json").read_text()
    tool.invoke({"feedback": {"issues": [{"metadata": {"extracted_requirements": {"organization_name": "Acme"}}}]}}, {})
    assert "Acme" in (tmp_path / f"iteration_feedback_{framework}_analysis.json").read_text()


def test_a_gemini_call_that_gets_no_reply_is_given_up(monkeypatch):
    """A live run froze for good on a request that was accepted and never answered."""
    import socket
    import time
    from pathlib import Path

    from langchain_google_genai import ChatGoogleGenerativeAI
    from pyhocon import ConfigFactory

    monkeypatch.delenv("MODEL_TIMEOUT_SECONDS", raising=False)
    config = Path(__file__).resolve().parents[1] / "config" / "llm_config.hocon"
    assert ConfigFactory.parse_file(str(config))["llm_config"]["timeout"] == 420

    with socket.create_server(("127.0.0.1", 0)) as silent:
        llm = ChatGoogleGenerativeAI(
            model="gemini-3-flash-preview", google_api_key="unused", timeout=1, max_retries=1, base_url=f"http://127.0.0.1:{silent.getsockname()[1]}",
        )
        started = time.monotonic()
        with pytest.raises(Exception, match="(?i)time"):
            llm.invoke("hello")
        assert time.monotonic() - started < 20


def test_note_carries_the_table_the_charts_and_the_real_file_names(tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    from coded_tools.common.saved_ratings import saved_ratings_note

    (tmp_path / "Acme_C2M2_Executive_Deck.pptx").write_text("x")
    note = saved_ratings_note({"rated_items": [], "domain_ratings_table": "| Domain | Score |", "chart_blocks": {"gauge": "```diagram\n{}\n```"}}, "objectives")
    assert "exactly like this: Acme_C2M2_Executive_Deck.pptx." in note and "| Domain | Score |" in note and "```diagram" in note


def test_reviewer_validates_the_saved_file_and_not_a_typed_copy(monkeypatch):
    from coded_tools.c2m2 import c2m2_json_tool
    from coded_tools.nist_csf import nist_csf_json_tool

    for module, fw, cls in ((c2m2_json_tool, "c2m2", "ValidateSavedC2m2JsonCodedTool"), (nist_csf_json_tool, "nist_csf", "ValidateSavedNistCsfJsonCodedTool")):
        monkeypatch.setattr(module, f"load_master_{fw}_json", lambda: {"saved": True})
        monkeypatch.setattr(module, f"validate_{fw}_json", lambda data: data)
        assert getattr(module, cls)().invoke({"json_content": {f"{fw}_domains": 1}}, {}) == {"saved": True}


def test_regenerate_names_the_cyber_report_without_its_disk_path(monkeypatch, tmp_path):
    from coded_tools.regenerate_document import doc_generation_tool as tool

    monkeypatch.setattr(tool.paths, "output_path", lambda name="": str(tmp_path / name) if name else f"{tmp_path}/")
    monkeypatch.setattr(tool, "create_standard_doc_from_file", lambda *a, **k: f"SUCCESS: saved at {tmp_path}/Acme.docx")
    assert tool.RegenerateDocumentCodedTool().invoke({"schema_type": "c2m2"}, {}) == "SUCCESS: saved at Acme.docx"
    assert str(tmp_path) in tool.RegenerateDocumentCodedTool().invoke({"schema_type": "finops"}, {})
