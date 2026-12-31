"""Regression tests for SequentialToolCallsMiddleware and chained-pipeline lock races.

Reproduces the live failure observed when Process_Architect_Orchestrator emitted
/portfolio_backlog and /project_plan_export in parallel in one LLM response:
ToolNode ran both concurrently via asyncio.gather(), causing them to race on the
session's pipeline lock (and leaving no lock behind afterwards once the winner
exited, so clear_pipeline_lock reported "no lock held" while every retry hit the
exact same self-collision).
"""

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("AGENT_MANIFEST_FILE", os.path.join(os.getcwd(), "registries", "manifest.hocon"))
os.environ.setdefault("AGENT_TOOL_PATH", os.path.join(os.getcwd(), "coded_tools"))
os.environ["PYTHONPATH"] = os.getcwd()

from neuro_san.internals.graph.persistence.agent_network_restorer import AgentNetworkRestorer  # noqa: E402
from process_toolkit import paths, run_lock  # noqa: E402

from coded_tools.portfolio_backlog.reset_loop_state_tool import (  # noqa: E402
    ResetLoopStateCodedTool as PortfolioBacklogReset,
)
from coded_tools.project_plan_export.reset_loop_state_tool import (  # noqa: E402
    ResetLoopStateCodedTool as ProjectPlanExportReset,
)
from middleware.sequential_tool_calls_middleware import SequentialToolCallsMiddleware  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[4]
NS_ROUTER = REPO_ROOT / "samples" / "Neurosan" / "ProcessEngineering" / "registries" / "process_architect.hocon"
GCP_ROUTER = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "instructions" / "common" / "agent.txt"


@pytest.fixture(autouse=True)
def _isolated_output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    run_lock.force_clear_pipeline_lock()
    yield
    run_lock.force_clear_pipeline_lock()


def test_process_architect_wires_sequential_tool_calls_middleware(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key-not-a-real-credential")
    network = AgentNetworkRestorer().restore(file_reference="registries/process_architect.hocon")
    front_man = network.get_config()["tools"][0]

    middleware = front_man.get("middleware")
    assert middleware, "Process_Architect_Orchestrator must configure SequentialToolCallsMiddleware"
    classes = [entry.get("class") for entry in middleware]
    assert "middleware.sequential_tool_calls_middleware.SequentialToolCallsMiddleware" in classes


def test_parallel_gather_calls_run_strictly_sequentially_without_lock_collision():
    mw = SequentialToolCallsMiddleware()
    events = []

    async def run_both():
        async def handler_first(req):
            events.append("backlog:start")
            token = run_lock.acquire_pipeline_lock("a neuro-san pipeline (portfolio_backlog)")
            await asyncio.sleep(0.03)
            run_lock.release_pipeline_lock(token)
            events.append("backlog:end")
            return "backlog-ok"

        async def handler_second(req):
            events.append("plan:start")
            # Would raise PipelineLockedError if handler_first were still running.
            token = run_lock.acquire_pipeline_lock("a neuro-san pipeline (project_plan_export)")
            await asyncio.sleep(0.01)
            run_lock.release_pipeline_lock(token)
            events.append("plan:end")
            return "plan-ok"

        req1 = SimpleNamespace(tool_call={"name": "__portfolio_backlog", "id": "c1"})
        req2 = SimpleNamespace(tool_call={"name": "__project_plan_export", "id": "c2"})
        return await asyncio.gather(
            mw.awrap_tool_call(req1, handler_first),
            mw.awrap_tool_call(req2, handler_second),
        )

    results = asyncio.run(run_both())
    assert results == ["backlog-ok", "plan-ok"]
    assert events == ["backlog:start", "backlog:end", "plan:start", "plan:end"]


def test_leaked_lock_from_finished_stage_is_released_before_next_stage():
    mw = SequentialToolCallsMiddleware()

    async def run_both():
        async def leaky_stage(req):
            token = run_lock.acquire_pipeline_lock("a neuro-san pipeline (portfolio_backlog)")
            run_lock.start_pipeline_lock_heartbeat("a neuro-san pipeline (portfolio_backlog)", token)
            await asyncio.sleep(0.01)
            # Intentionally return WITHOUT releasing the lock (simulates early-stop leak).
            return "early-return"

        async def next_stage(req):
            token = run_lock.acquire_pipeline_lock("a neuro-san pipeline (project_plan_export)")
            run_lock.release_pipeline_lock(token)
            return "next-ok"

        req1 = SimpleNamespace(tool_call={"name": "__portfolio_backlog", "id": "c1"})
        req2 = SimpleNamespace(tool_call={"name": "__project_plan_export", "id": "c2"})
        return await asyncio.gather(
            mw.awrap_tool_call(req1, leaky_stage),
            mw.awrap_tool_call(req2, next_stage),
        )

    results = asyncio.run(run_both())
    assert results == ["early-return", "next-ok"]
    assert run_lock.peek_pipeline_lock() is None


def test_preexisting_lock_held_before_call_is_not_cleared():
    mw = SequentialToolCallsMiddleware()
    preexisting_token = run_lock.acquire_pipeline_lock("unrelated external run")

    async def run_one():
        async def noop_handler(req):
            return "refused"

        req = SimpleNamespace(tool_call={"name": "__portfolio_backlog", "id": "c1"})
        return await mw.awrap_tool_call(req, noop_handler)

    assert asyncio.run(run_one()) == "refused"
    held = run_lock.peek_pipeline_lock()
    assert held is not None
    assert held["token"] == preexisting_token


def test_reset_loop_state_includes_pipeline_name_in_lock_label():
    first = ProjectPlanExportReset().invoke({}, {})
    assert first == {"status": "OK"}

    second = PortfolioBacklogReset().invoke({}, {})
    assert second["status"] == "ERROR"
    assert "a neuro-san pipeline (project_plan_export)" in second["error"]


def test_both_routers_forbid_parallel_pipeline_tool_calls():
    for path in (NS_ROUTER, GCP_ROUTER):
        text = path.read_text(encoding="utf-8")
        assert "ONE STAGE PER MODEL RESPONSE (NEVER PARALLEL)" in text
        assert "NEVER emit multiple pipeline tool calls in parallel" in text
