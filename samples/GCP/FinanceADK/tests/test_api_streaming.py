"""
End-to-end API tests with a scripted fake LLM (no network, no API key):
routing via the real agent tree, per-turn re-routing (no sticky specialist),
SSE event stream shape, non-streaming endpoint, history and API-key auth.
"""
import json
import sys
from typing import AsyncGenerator, List

import pytest
from fastapi.testclient import TestClient
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types


class ScriptedLlm(BaseLlm):
    """Decides what to do from the agent's system instruction and the conversation."""

    model: str = "scripted"
    calls: List[str] = []

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False
                                     ) -> AsyncGenerator[LlmResponse, None]:
        sysi = str(llm_request.config.system_instruction or "")
        contents = llm_request.contents or []
        last = contents[-1] if contents else None
        last_user = next((p.text for c in reversed(contents) if c.role == "user"
                          for p in (c.parts or []) if p.text), "") or ""
        has_fn_response = bool(last and any(p.function_response for p in (last.parts or [])))

        if "front-door router" in sysi:
            ScriptedLlm.calls.append("router")
            if "hello" in last_user.lower():
                yield self._text("I can analyse stocks and build portfolios.", stream)
                return
            target = "Portfolio_Agent" if "portfolio" in last_user.lower() else "Financial_Calculation_Agent"
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(
                function_call=types.FunctionCall(id="t1", name="transfer_to_agent",
                                                 args={"agent_name": target}))]))
            return

        if "Senior Portfolio Manager" in sysi:
            ScriptedLlm.calls.append("portfolio")
            async for r in self._stream_text("Portfolio ready.", stream):
                yield r
            return

        ScriptedLlm.calls.append("calc")
        if has_fn_response:
            async for r in self._stream_text("BP.L last traded at 570.1 GBp.", stream):
                yield r
        else:
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(
                function_call=types.FunctionCall(id="c1", name="get_last_stock_price",
                                                 args={"symbol": "BP.L"}))]))

    @staticmethod
    def _text(text, stream):
        return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))

    async def _stream_text(self, text, stream):
        if stream:
            words = text.split(" ")
            for i, w in enumerate(words):
                yield LlmResponse(partial=True, content=types.Content(
                    role="model", parts=[types.Part(text=w + (" " if i < len(words) - 1 else ""))]))
        yield self._text(text, stream)


def _set_model(agent, model):
    object.__setattr__(agent, "model", model)
    for a in agent.sub_agents:
        _set_model(a, model)


@pytest.fixture()
def client(monkeypatch):
    calc_mod = sys.modules.get("finance_agents.calculation_agent")
    if calc_mod is None:
        import importlib
        calc_mod = importlib.import_module("finance_agents.calculation_agent")
    monkeypatch.setattr(calc_mod, "ticker_info",
                        lambda s: {"regularMarketPrice": 570.1, "regularMarketTime": 1, "currency": "GBp"})
    from finance_agents.agent import root_agent
    from finance_api.server import create_app

    _set_model(root_agent, ScriptedLlm())
    ScriptedLlm.calls = []
    with TestClient(create_app(agent=root_agent)) as c:
        yield c


def parse_sse(raw: str):
    events = []
    for block in raw.split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            events.append((name, data))
    return events


def stream(client, message, session_id=None):
    body = {"message": message, **({"session_id": session_id} if session_id else {})}
    with client.stream("POST", "/api/chat/stream", json=body) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        return parse_sse("".join(r.iter_text()))


def test_stream_routes_to_calculation_agent_and_streams_text(client):
    ev = stream(client, "Get the stock price for BP")
    kinds = [k for k, _ in ev]
    assert kinds[0] == "session"
    assert ("transfer", {"from": "Finance_Router_Agent", "to": "Financial_Calculation_Agent"}) in ev
    call = next(d for k, d in ev if k == "tool_call")
    assert call["name"] == "get_last_stock_price" and call["args"] == {"symbol": "BP.L"}
    res = next(d for k, d in ev if k == "tool_result")
    assert res["ok"] and res["data"]["price"] == 570.1
    deltas = "".join(d["text"] for k, d in ev if k == "text_delta")
    assert deltas == "BP.L last traded at 570.1 GBp."
    assert any(k == "message" and d["text"] == deltas for k, d in ev)
    done = ev[-1]
    assert done[0] == "done" and done[1]["final_agent"] == "Financial_Calculation_Agent"
    assert "error" not in kinds


def test_each_turn_starts_at_router_no_sticky_specialist(client):
    first = stream(client, "Get the stock price for BP")
    sid = first[0][1]["session_id"]
    ScriptedLlm.calls = []
    second = stream(client, "Now build a portfolio from the FTSE 100", session_id=sid)
    # The router must run first on the new turn and hand off to the portfolio specialist.
    assert ScriptedLlm.calls[0] == "router"
    assert ("transfer", {"from": "Finance_Router_Agent", "to": "Portfolio_Agent"}) in second
    assert second[-1][1]["final_agent"] == "Portfolio_Agent"


def test_router_answers_greeting_itself(client):
    ev = stream(client, "hello there")
    assert not any(k == "transfer" for k, _ in ev)
    assert ev[-1][1]["final_text"].startswith("I can analyse")


def test_non_streaming_chat_and_history(client):
    r = client.post("/api/chat", json={"message": "price of BP please"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"] == "BP.L last traded at 570.1 GBp."
    assert body["agent"] == "Financial_Calculation_Agent"
    assert body["tool_calls"][0]["name"] == "get_last_stock_price"
    h = client.get(f"/api/sessions/{body['session_id']}").json()
    assert [m["role"] for m in h["messages"]] == ["user", "assistant"]


def test_validation_and_info(client):
    assert client.post("/api/chat/stream", json={"message": ""}).status_code == 422
    assert client.post("/api/chat", json={"message": "x" * 5000}).status_code == 413
    info = client.get("/api/info").json()
    assert {a["name"] for a in info["agents"]} == {
        "Finance_Router_Agent", "Financial_Calculation_Agent", "Portfolio_Agent"}
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/").status_code == 200


def test_api_key_required_when_configured(monkeypatch):
    monkeypatch.setenv("FINANCE_API_KEY", "s3cret")
    from finance_agents.agent import root_agent
    from finance_api.server import create_app

    with TestClient(create_app(agent=root_agent)) as c:
        assert c.get("/api/info").status_code == 401
        assert c.get("/api/info", headers={"X-API-Key": "s3cret"}).status_code == 200
        assert c.get("/api/info", headers={"Authorization": "Bearer s3cret"}).status_code == 200
        assert c.get("/api/health").status_code == 200  # health stays open for probes


class RateLimitedLlm(BaseLlm):
    model: str = "rate-limited"

    async def generate_content_async(self, llm_request, stream=False):
        class QuotaError(Exception):
            code = 429
        raise QuotaError("429 RESOURCE_EXHAUSTED: quota exceeded")
        yield  # pragma: no cover  (makes this an async generator)


def test_rate_limit_surfaces_one_friendly_error_then_done(client):
    from finance_agents.agent import root_agent
    _set_model(root_agent, RateLimitedLlm())
    ev = stream(client, "price of BP")
    errors = [d for k, d in ev if k == "error"]
    assert len(errors) == 1 and errors[0]["code"] == "rate_limited", errors
    assert ev[-1][0] == "done"
    r = client.post("/api/chat", json={"message": "price of BP"})
    assert r.status_code == 429


def test_sync_tools_run_off_the_event_loop(client, monkeypatch):
    """Blocking tools must not freeze other requests / pings / health checks."""
    import asyncio
    import importlib
    seen = {}

    def ticker_info(symbol):
        try:
            asyncio.get_running_loop()
            seen["on_loop"] = True
        except RuntimeError:
            seen["on_loop"] = False
        return {"regularMarketPrice": 1.0, "regularMarketTime": 1}

    monkeypatch.setattr(importlib.import_module("finance_agents.calculation_agent"), "ticker_info", ticker_info)
    stream(client, "price of BP")
    assert seen == {"on_loop": False}


def test_session_locks_do_not_accumulate(client):
    for _ in range(3):
        stream(client, "price of BP")  # a new session each time
    assert client.app.state.session_locks == {}
