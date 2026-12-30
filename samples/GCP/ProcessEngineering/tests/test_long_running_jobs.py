import asyncio
import importlib
import json
import os
import queue
from types import SimpleNamespace

import pytest
from process_toolkit import paths

os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")

from process_agents.common import long_running_jobs as jobs  # noqa: E402


@pytest.fixture(autouse=True)
def _output(monkeypatch, tmp_path):
    (tmp_path / "output").mkdir()
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path / "output"))
    return tmp_path / "output"


def _transfer(name):
    return SimpleNamespace(name="transfer_to_agent", args={"agent_name": name})


def _clock(monkeypatch, *times):
    ticks = iter(times)
    monkeypatch.setattr(jobs.time, "monotonic", lambda: next(ticks))


def test_a_transfer_to_a_pipeline_is_announced_and_timed(monkeypatch, _output):
    _clock(monkeypatch, 0.0, 120.0)
    tracker = jobs.JobTracker()
    (event,) = tracker.observe([_transfer("Portfolio_Backlog_Pipeline")])
    assert (event["status"], event["estimate_basis"]) == ("job_started", "default")
    tracker.finish()
    assert json.loads((_output / "job_durations.json").read_text()) == {"Portfolio_Backlog_Pipeline": [120.0]}


def test_a_second_transfer_finishes_the_first_job(monkeypatch):
    _clock(monkeypatch, 0.0, 60.0, 60.0)
    tracker = jobs.JobTracker()
    tracker.observe([_transfer("Requirements_Doc_Pipeline")])
    events = tracker.observe([_transfer("Portfolio_Backlog_Pipeline")])
    assert [(e["status"], e["job"]) for e in events] == [
        ("job_finished", "Requirements_Doc_Pipeline"), ("job_started", "Portfolio_Backlog_Pipeline"),
    ]


def test_ordinary_tools_and_quick_agents_are_not_announced():
    tracker = jobs.JobTracker()
    assert tracker.observe([SimpleNamespace(name="download_artifact", args={})]) == []
    assert tracker.observe([_transfer("FinOps_Consultant_Agent")]) == []
    assert tracker.observe(None) == []


def test_every_labelled_agent_is_a_real_top_level_agent():
    agent = importlib.import_module("process_agents.common.agent")
    assert agent.root_agent.name == jobs.ROOT_AGENT_NAME
    assert set(jobs.PIPELINE_LABELS) <= {a.name for a in agent.root_agent.sub_agents}


def test_every_top_level_pipeline_is_labelled():
    agent = importlib.import_module("process_agents.common.agent")
    pipelines = {a.name for a in agent.root_agent.sub_agents if a.name.endswith("_Pipeline")}
    assert pipelines <= set(jobs.PIPELINE_LABELS)


def test_stream_turn_emits_the_announcement(monkeypatch):
    from google.adk.events import Event
    from google.genai import types

    agent = importlib.import_module("process_agents.common.agent")

    class _Runner:
        async def run_async(self, **kwargs):
            yield Event(author=jobs.ROOT_AGENT_NAME, content=types.Content(role="model", parts=[types.Part(
                function_call=types.FunctionCall(name="transfer_to_agent", args={"agent_name": "Portfolio_Backlog_Pipeline"}),
            )]))
            yield Event(author="x", content=types.Content(role="model", parts=[types.Part(text="Done")]))

    async def _no_lock(*args):
        return None

    monkeypatch.setattr(agent, "_web_runner", _Runner())
    monkeypatch.setattr(agent, "_release_any_leftover_pipeline_lock", _no_lock)
    events = queue.Queue()
    asyncio.run(agent._stream_chat_turn("u", "s", "hello", events))
    statuses = [e["status"] for e in iter(events.get, None)]
    assert statuses == ["pipeline", "job_started", "progress", "delta", "done"]


def test_missing_gantt_is_built_from_the_saved_backlog(monkeypatch):
    from process_interface.portfolio_backlog.portfolio_backlog import save_portfolio_backlog

    agent = importlib.import_module("process_agents.common.agent")
    monkeypatch.setattr(agent, "getProperty", lambda name, section="SETTINGS", default=None: {
        "webApiKey": "k", "webRateLimitPerMinute": 100}.get(name, default))
    client = agent.build_web_app(https=False).test_client()
    url, headers = "/artifacts/portfolio_backlog_project_plan", {"X-API-Key": "k"}
    assert client.get(url, headers=headers).status_code == 404

    common = {"description": "d", "traces_to": ["REQ-1"], "job_size": 3, "priority_components": {
        "user_business_value": 5, "time_criticality": 3, "risk_reduction": 2}}
    assert save_portfolio_backlog({"name": "B", "summary": "s", "source_name": "x", "source_artifact": "design", "epics": [
        {"id": "EPIC-1", "title": "E", **common, "features": [{"id": "FEAT-1", "title": "F", **common, "stories": [
            {"id": "STORY-1", "title": "S", "acceptance_criteria": ["works"], **common}]}]}]}).startswith("SUCCESS")
    response = client.get(url, headers=headers)
    assert response.status_code == 200
    assert "S" in {task["name"] for task in response.get_json()["data"]["tasks"]}
