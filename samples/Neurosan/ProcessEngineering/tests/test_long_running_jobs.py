import json

import pytest
from process_toolkit import paths

from coded_tools.common import long_running_jobs as jobs
from process_interface import job_estimates


@pytest.fixture(autouse=True)
def _output(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path / "output"))


def _invoke(tool):
    return {"origin": [{"tool": "Orchestrator"}], "structure": {"invoking_start": True, "invoked_agent_name": tool}}


def _result(tool, error=False):
    return {
        "origin": [{"tool": "Orchestrator"}, {"tool": tool}],
        "structure": {"tool_end": True, "tool_error": error, "tool_output": "x"},
    }


def _run(monkeypatch, tool, seconds, error=False):
    clock = iter([100.0, 100.0 + seconds])
    monkeypatch.setattr(jobs.time, "monotonic", lambda: next(clock))
    tracker = jobs.JobTracker()
    return tracker.observe(_invoke(tool)), tracker.observe(_result(tool, error))


def test_first_pipeline_run_is_announced_with_a_rough_estimate():
    event = jobs.JobTracker().observe(_invoke("__portfolio_backlog"))
    assert event["status"] == "job_started"
    assert event["estimate_basis"] == "default"
    assert "rough guess" in event["text"]


def test_estimate_is_the_median_of_real_runs_and_shared_across_sessions(monkeypatch):
    for session, seconds in (("s1", 100), ("s2", 200), ("s3", 900)):
        with paths.use_session(session):
            _, finished = _run(monkeypatch, "__portfolio_backlog", seconds)
            assert finished == {"status": "job_finished", "job": "portfolio_backlog"}
    with paths.use_session("s4"):
        event = jobs.job_started_event("portfolio_backlog", "x")
    assert (event["estimated_seconds"], event["estimate_basis"]) == (200, "history")
    assert "about 3 minutes" in event["text"]


def test_any_network_is_announced_once_its_history_is_slow(monkeypatch):
    started, _ = _run(monkeypatch, "__finops_consultant", 75)
    assert started is None  # not known to be slow yet
    assert jobs.job_started_event("finops_consultant")["estimated_seconds"] == 75


def test_a_pipeline_that_proves_quick_stops_being_announced(monkeypatch):
    _run(monkeypatch, "__itsm_update", 12)
    assert jobs.job_started_event("itsm_update", "x") is None


def test_early_exits_and_errors_do_not_skew_the_estimate(monkeypatch):
    _run(monkeypatch, "__finops", 2)
    _run(monkeypatch, "__finops", 60, error=True)
    assert job_estimates._load_history() == {}


def test_plain_tools_and_unrelated_messages_are_ignored():
    tracker = jobs.JobTracker()
    assert tracker.observe(_invoke("save_portfolio_backlog")) is None
    assert tracker.observe({"text": "hello", "origin": []}) is None
    assert tracker.observe({"structure": {"total_tokens": 1}}) is None


def test_every_update_pipeline_is_announced_on_its_first_run():
    for name in ("process", "design", "itsm", "finops", "itsm_maturity"):
        assert f"{name}_update" in jobs.PIPELINE_LABELS


def test_corrupt_history_falls_back_to_the_default(tmp_path):
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / job_estimates.HISTORY_FILENAME).write_text("{not json")
    assert jobs.job_started_event("finops", "x")["estimate_basis"] == "default"
    jobs.record_duration("finops", 50)
    assert json.loads((tmp_path / "output" / job_estimates.HISTORY_FILENAME).read_text()) == {"finops": [50]}


def test_every_labelled_pipeline_is_a_real_network():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "registries" / "process_architect.hocon").read_text()
    for name in jobs.PIPELINE_LABELS:
        assert f'"/{name}"' in text, name
