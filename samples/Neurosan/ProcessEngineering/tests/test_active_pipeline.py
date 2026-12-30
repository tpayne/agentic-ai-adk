import re
from pathlib import Path

from coded_tools.common.active_pipeline import NETWORK_PIPELINES, PipelineTracker
from process_interface.pipelines import PIPELINE_NAMES

REGISTRIES = Path(__file__).resolve().parents[1] / "registries"


def _invoke(tool):
    return {"origin": [{"tool": "Orchestrator"}], "structure": {"invoking_start": True, "invoked_agent_name": tool}}


def test_every_network_the_front_man_can_call_is_mapped():
    router = (REGISTRIES / "process_architect.hocon").read_text(encoding="utf-8")
    assert set(NETWORK_PIPELINES) == set(re.findall(r'^\s*"/(\w+)",?$', router, re.M))
    assert set(NETWORK_PIPELINES.values()) == set(PIPELINE_NAMES)


def test_a_call_names_the_pipeline_once_and_a_new_one_when_it_changes():
    tracker = PipelineTracker()
    assert tracker.observe(_invoke("__finops")) == {
        "status": "pipeline", "pipeline": "finops", "label": "FinOps Assessment",
    }
    assert tracker.observe(_invoke("__finops_reviewer")) is None
    assert tracker.observe(_invoke("/cloudarch_consultant"))["pipeline"] == "cloudarch"


def test_inner_networks_plain_tools_and_other_messages_are_ignored():
    tracker = PipelineTracker()
    for message in (
        _invoke("__requirements_chunk_extractor"), _invoke("download_artifact"), _invoke(None),
        {"text": "finops", "origin": []}, {"structure": {"total_tokens": 1}},
    ):
        assert tracker.observe(message) is None


def test_stream_carries_the_pipeline_event():
    from tests.test_cli import _make_streaming_session

    class _Session:
        def streaming_chat(self, chat_request):
            yield {"response": _invoke("__design_consultant")}
            yield {"response": {"type": "answer", "origin": [{"tool": "x"}], "text": "Answer"}}

    session = _make_streaming_session()
    session.session = _Session()
    events = list(session.send_streaming("hello"))
    assert events[0] == {"status": "pipeline", "pipeline": "design", "label": "Design Document"}
    assert events[-1]["status"] == "done"
