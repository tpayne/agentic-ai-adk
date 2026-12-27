"""In a live FinOps run the author saved nothing, so both reviews read an empty assessment and the facts were already gone."""

import importlib
import json

import pytest
from process_interface.feedback.iteration_feedback import load_iteration_feedback, save_iteration_feedback


@pytest.mark.parametrize("name", ["finops", "itsm_maturity", "c2m2", "nist_csf"])
def test_the_author_is_asked_once_per_pass_and_gets_the_facts_back(name, tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    tool = importlib.import_module(f"coded_tools.{name}.loop_control_tool").LoopControlCodedTool()
    args = {"required": {f"{name}_review_status": "APPROVED"}, "max_iterations": 2}
    facts = {"organization_name": "Harborlight Retail", "notes": "58% cost allocation"}
    save_iteration_feedback({"issues": [{"metadata": {"extracted_requirements": facts}}]}, channel=f"{name}_analysis")
    load_iteration_feedback(channel=f"{name}_analysis")
    save_iteration_feedback({"status": f"{name.upper()}_REVIEW_APPROVED"}, channel=f"{name}_review")

    assert tool.invoke(args, {})["verdict"] == "ASSESSMENT_NOT_SAVED"
    assert "58% cost allocation" in str(load_iteration_feedback(channel=f"{name}_analysis"))
    assert tool.invoke(args, {})["verdict"] == "REVIEW_NOT_SAVED"  # the approval of nothing was dropped, and the author is not asked twice

    (tmp_path / f"{name}_data.json").write_text(json.dumps({"document_metadata": {"organization_name": "Harborlight Retail"}}))
    save_iteration_feedback({"status": f"{name.upper()}_REVIEW_APPROVED"}, channel=f"{name}_review")
    assert tool.invoke(args, {}) == {"verdict": "STOP", "reason": "APPROVED"}
