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
    assert tool.invoke({"required": {}}, {})["verdict"] == "CONTINUE"
    save_iteration_feedback({"status": f"{framework.upper()}_REVIEW_APPROVED"}, channel=f"{framework}_review")
    assert tool.invoke({"required": {}}, {}) == {"verdict": "STOP", "reason": "APPROVED"}
