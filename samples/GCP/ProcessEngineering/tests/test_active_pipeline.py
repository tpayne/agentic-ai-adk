import asyncio
import importlib
import os
import queue
from types import SimpleNamespace

os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")

from process_agents.common.active_pipeline import AGENT_PIPELINES, PipelineTracker  # noqa: E402
from process_interface.pipelines import PIPELINE_NAMES  # noqa: E402

ROOT = "Process_Architect_Orchestrator"


def _transfer(name):
    return SimpleNamespace(name="transfer_to_agent", args={"agent_name": name})


def _ids(events):
    return [event["pipeline"] for event in events]


def test_every_agent_the_root_can_hand_over_to_is_mapped():
    agent = importlib.import_module("process_agents.common.agent")
    assert set(AGENT_PIPELINES) == {a.name for a in agent.root_agent.sub_agents}
    assert set(AGENT_PIPELINES.values()) == set(PIPELINE_NAMES)


def test_a_hand_off_names_the_pipeline_once():
    tracker = PipelineTracker()
    assert tracker.observe(ROOT, [_transfer("Full_FinOps_Pipeline")]) == [
        {"status": "pipeline", "pipeline": "finops", "label": "FinOps Assessment"},
    ]
    assert tracker.observe("FinOps_Agent", [SimpleNamespace(name="save", args={})]) == []
    assert tracker.observe(ROOT, [_transfer("FinOps_Consultant_Agent")]) == []
    assert _ids(tracker.observe(ROOT, [_transfer("CloudArch_Pipeline")])) == ["cloudarch"]


def test_a_follow_up_resumed_at_the_same_agent_is_recognised_without_a_hand_off():
    tracker = PipelineTracker()
    assert _ids(tracker.observe("ITSM_Maturity_Consultant_Agent", None)) == ["itsm_maturity"]
    assert _ids(tracker.observe("ITSM_Maturity_Consultant_Agent", [_transfer(ROOT)])) == []
    assert _ids(tracker.observe(ROOT, [_transfer("C2M2_Consultant_Agent")])) == ["c2m2"]


def test_a_shared_agent_used_as_an_inner_step_does_not_change_the_pipeline():
    tracker = PipelineTracker()
    tracker.observe(ROOT, [_transfer("Test_Specification_Pipeline")])
    assert tracker.observe("Requirements_Summary_Agent", None) == []


def test_the_root_agent_answering_by_itself_names_no_pipeline():
    tracker = PipelineTracker()
    assert tracker.observe(ROOT, [SimpleNamespace(name="download_artifact", args={}), _transfer("Nobody")]) == []


def test_stream_names_the_pipeline_before_a_text_only_agent_answers(monkeypatch):
    from google.adk.events import Event
    from google.genai import types

    agent = importlib.import_module("process_agents.common.agent")

    class _Runner:
        async def run_async(self, **kwargs):
            for partial in (True, False):
                yield Event(author="NIST_CSF_Consultant_Agent", partial=partial,
                            content=types.Content(role="model", parts=[types.Part(text="Hi")]))

    async def _no_lock(*args):
        return None

    monkeypatch.setattr(agent, "_web_runner", _Runner())
    monkeypatch.setattr(agent, "_release_any_leftover_pipeline_lock", _no_lock)
    events = queue.Queue()
    asyncio.run(agent._stream_chat_turn("u", "s", "hello", events))
    received = list(iter(events.get, None))
    assert received[0] == {"status": "pipeline", "pipeline": "nist_csf", "label": "NIST CSF Assessment"}
    assert [e["status"] for e in received].count("pipeline") == 1


def test_resumed_subagent_handing_back_to_root_emits_no_departing_pipeline(monkeypatch):
    from google.adk.events import Event
    from google.genai import types

    tracker = PipelineTracker()
    assert tracker.observe("ITSM_Maturity_Consultant_Agent", [_transfer(ROOT)]) == []
    assert _ids(tracker.observe("ITSM_Maturity_Consultant_Agent", [_transfer("FinOps_Consultant_Agent")])) == ["finops"]

    agent = importlib.import_module("process_agents.common.agent")
    fc_part = types.Part(function_call=types.FunctionCall(name="transfer_to_agent", args={"agent_name": ROOT}))

    class _Runner:
        async def run_async(self, **kwargs):
            yield Event(author="ITSM_Maturity_Consultant_Agent", partial=True, content=types.Content(role="model", parts=[fc_part]))
            yield Event(author="ITSM_Maturity_Consultant_Agent", partial=False, content=types.Content(role="model", parts=[fc_part]))
            yield Event(author=ROOT, partial=False, content=types.Content(role="model", parts=[types.Part(text="Done")]))

    async def _no_lock(*args):
        return None

    monkeypatch.setattr(agent, "_web_runner", _Runner())
    monkeypatch.setattr(agent, "_release_any_leftover_pipeline_lock", _no_lock)
    events = queue.Queue()
    asyncio.run(agent._stream_chat_turn("u", "s", "hello", events))
    received = list(iter(events.get, None))
    assert [e for e in received if e.get("status") == "pipeline"] == []
