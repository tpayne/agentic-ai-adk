"""A reviewer or intake agent that names no mailbox still reaches its own pipeline. In a live ITSM run both verdicts were lost."""

import importlib
import os

import pytest
from process_interface import paths


@pytest.mark.parametrize("name", ["finops", "itsm_maturity", "c2m2", "nist_csf"])
@pytest.mark.parametrize("suffix", ["", "_update"])
def test_a_message_without_a_mailbox_reaches_its_pipeline(name, suffix, tmp_path, monkeypatch):
    from process_toolkit import paths as shared_paths
    monkeypatch.setattr(shared_paths, "OUTPUT_DIR", str(tmp_path))
    tool = importlib.import_module(f"coded_tools.{name}{suffix}.save_iteration_feedback_tool").SaveIterationFeedbackCodedTool()
    tool.invoke({"feedback": {"status": "REVISION REQUIRED", "issues": [{"instruction": "Fix it"}]}}, {})
    tool.invoke({"feedback": {"issues": [{"metadata": {"extracted_requirements": {"organization_name": "Acme"}}}]}, "channel": None}, {})
    for kind in ("review", "analysis"):
        assert os.path.exists(paths.output_path(f"iteration_feedback_{name}_{kind}.json"))
    assert not os.path.exists(paths.output_path("iteration_feedback.json"))
