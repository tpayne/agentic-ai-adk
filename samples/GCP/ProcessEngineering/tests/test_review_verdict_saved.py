"""A reviewer that only answered its verdict, without saving it, no longer costs an approved assessment another revision."""

import types

import pytest
from process_agents.c2m2.reviewer_agent import c2m2_loop_reviewer_agent
from process_agents.common import utils_agent
from process_agents.finops.reviewer_agent import finops_loop_reviewer_agent
from process_agents.itsm_maturity.reviewer_agent import itsm_maturity_loop_reviewer_agent
from process_agents.nist_csf.reviewer_agent import nist_csf_loop_reviewer_agent
from process_interface import paths

REVIEWERS = {
    "finops": finops_loop_reviewer_agent, "itsm_maturity": itsm_maturity_loop_reviewer_agent,
    "c2m2": c2m2_loop_reviewer_agent, "nist_csf": nist_csf_loop_reviewer_agent,
}


@pytest.fixture(autouse=True)
def _output(tmp_path, monkeypatch):
    from process_toolkit import paths as shared_paths
    monkeypatch.setattr(shared_paths, "OUTPUT_DIR", str(tmp_path))
    assert paths.output_path("x").startswith(str(tmp_path))


@pytest.mark.parametrize("name", REVIEWERS)
@pytest.mark.parametrize("spoken, stops", [("{}_REVIEW_APPROVED", True), ("REVISION REQUIRED", False), ("Looks fine to me", False)])
def test_a_spoken_verdict_is_saved(name, spoken, stops):
    key = f"{name}_review_verdict"
    assert REVIEWERS[name].output_key == key
    context = types.SimpleNamespace(actions=types.SimpleNamespace(escalate=False), state={key: spoken.format(name.upper())})
    getattr(utils_agent, f"{name}_stop_if_ready")(context)
    assert context.actions.escalate is stops
    assert context.state[key] == ""  # it counts for one pass only


@pytest.mark.parametrize("name", REVIEWERS)
def test_a_message_without_a_mailbox_reaches_its_pipeline(name, tmp_path):
    save = next(t for t in REVIEWERS[name].tools if getattr(t, "__name__", "") == "save_iteration_feedback")
    save({"status": "REVISION REQUIRED", "issues": [{"instruction": "Fix it"}]})
    save({"issues": [{"metadata": {"extracted_requirements": {"organization_name": "Acme"}}}]})
    assert (tmp_path / f"iteration_feedback_{name}_review.json").exists() and (tmp_path / f"iteration_feedback_{name}_analysis.json").exists()
    assert not (tmp_path / "iteration_feedback.json").exists()


@pytest.mark.parametrize("name", REVIEWERS)
def test_an_author_that_saved_nothing_is_asked_again_with_the_facts(name, tmp_path):
    from process_interface.feedback.iteration_feedback import load_iteration_feedback, save_iteration_feedback

    facts = {"organization_name": "Harborlight Retail", "notes": "58% cost allocation"}
    save_iteration_feedback({"issues": [{"metadata": {"extracted_requirements": facts}}]}, channel=f"{name}_analysis")
    load_iteration_feedback(channel=f"{name}_analysis")  # the author read it, and saved nothing
    save_iteration_feedback({"status": f"{name.upper()}_REVIEW_APPROVED"}, channel=f"{name}_review")
    context = types.SimpleNamespace(actions=types.SimpleNamespace(escalate=False), state={})
    assert "saved no assessment" in getattr(utils_agent, f"{name}_stop_if_ready")(context)
    assert context.actions.escalate is False  # approving an empty assessment does not end the loop
    assert "58% cost allocation" in str(load_iteration_feedback(channel=f"{name}_analysis"))


@pytest.mark.parametrize("name", REVIEWERS)
def test_an_import_agents_own_version_is_refused(name, tmp_path):
    import importlib

    module = importlib.import_module(f"process_agents.{name}.import_agent")
    agent = getattr(module, f"{name}_import_agent")
    save = next(t for t in agent.tools if getattr(t, "__name__", "") == f"persist_final_{name}_json")
    assert "only restores" in save({"document_metadata": {"organization_name": "Apex"}})


@pytest.mark.parametrize("name", REVIEWERS)
def test_an_old_spoken_approval_does_not_count_for_a_later_pass(name):
    from process_interface.feedback.iteration_feedback import load_iteration_feedback, save_iteration_feedback

    key, stop = f"{name}_review_verdict", getattr(utils_agent, f"{name}_stop_if_ready")
    context = types.SimpleNamespace(actions=types.SimpleNamespace(escalate=False), state={key: f"{name.upper()}_REVIEW_APPROVED"})
    save_iteration_feedback({"status": "REVISION REQUIRED", "issues": [{"location": "a", "instruction": "Correct the takeaway."}]}, channel=f"{name}_review")
    stop(context)  # the reviewer saved its review, so what it said is not needed
    assert context.state[key] == ""
    load_iteration_feedback(channel=f"{name}_review")
    utils_agent._save_spoken_verdict(context, {f"{name}_review_status": "APPROVED"})
    assert load_iteration_feedback(reset_data=False, channel=f"{name}_review")["status"] == "NONE"


@pytest.mark.parametrize("name", REVIEWERS)
def test_the_create_loop_has_a_spare_pass(name):
    import importlib

    module = importlib.import_module(f"process_agents.{name}.create_{name}_agent")
    assert getattr(module, f"{name}_review_loop").max_iterations == module.SAFE_LOOP_ITERS + 1


def test_a_finished_assessment_report_comes_with_its_ratings(monkeypatch):
    from process_agents.common import doc_generation_agent
    from process_interface.schema.finops_json import persist_final_finops_json

    monkeypatch.setattr(doc_generation_agent, "_shared_create_standard_doc_from_file", lambda *a: "SUCCESS: saved")
    persist_final_finops_json({"document_metadata": {"organization_name": "Acme"}, "domains": {"rate_optimization": {"maturity": "Walk"}}})
    assert "| Domain | Score (1-5) | Level |" in doc_generation_agent.create_standard_doc_from_file("Acme", "finops")
    assert doc_generation_agent.create_standard_doc_from_file("Acme", "process") == "SUCCESS: saved"


def test_itsm_export_passes_the_areas_on(monkeypatch):
    from process_agents.common import utils

    seen = {}
    monkeypatch.setattr(utils, "_shared_export_itsm_maturity_spreadsheet", lambda *a, **k: seen.update(k) or "ok")
    utils.export_itsm_maturity_spreadsheet(exclude_areas=["CMDB"], include_areas=None)
    assert seen["exclude_areas"] == ["CMDB"]
