"""
Several models at the same time: a model per agent (FINANCE_MODEL_<ROLE>), and a
model per conversation picked from FINANCE_MODELS (each gets its own agent tree,
built on first use, sharing one session store). No network or API key needed.
"""
import asyncio
from typing import AsyncGenerator, List

import httpx
import pytest
from fastapi.testclient import TestClient
from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from finance_agents import config
from finance_agents.agent import agent_models, build_agent_tree


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    for v in ("FINANCE_MODEL", "FINANCE_MODELS", "FINANCE_MODEL_ROUTER",
              "FINANCE_MODEL_CALCULATION", "FINANCE_MODEL_PORTFOLIO"):
        monkeypatch.delenv(v, raising=False)


# ------------------------------------------------------------------ configuration
def test_defaults_to_one_gemini_model():
    assert config.available_models() == [config.DEFAULT_MODEL]
    assert {config.agent_model_name(r) for r in config.AGENT_ROLES} == {config.DEFAULT_MODEL}


def test_per_agent_models_mix_providers(monkeypatch):
    monkeypatch.setenv("FINANCE_MODEL", "gemini-2.5-pro")
    monkeypatch.setenv("FINANCE_MODEL_ROUTER", "anthropic/claude-haiku-5-5")
    monkeypatch.setenv("FINANCE_MODEL_PORTFOLIO", "openai/gpt-5")
    tree = build_agent_tree()
    assert agent_models(tree) == {"Finance_Router_Agent": "anthropic/claude-haiku-5-5",
                                  "Financial_Calculation_Agent": "gemini-2.5-pro",
                                  "Portfolio_Agent": "openai/gpt-5"}
    router, calc, port = tree, *tree.sub_agents
    assert isinstance(router.model, LiteLlm) and isinstance(port.model, LiteLlm)
    assert isinstance(calc.model, Gemini)


def test_conversation_model_overrides_every_agent(monkeypatch):
    monkeypatch.setenv("FINANCE_MODEL_ROUTER", "anthropic/claude-haiku-5-5")
    tree = build_agent_tree("ollama_chat/llama3.2")
    assert set(agent_models(tree).values()) == {"ollama_chat/llama3.2"}
    assert all(isinstance(a.model, LiteLlm) for a in [tree, *tree.sub_agents])


def test_available_models_lists_default_first_without_duplicates(monkeypatch):
    monkeypatch.setenv("FINANCE_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("FINANCE_MODELS", " anthropic/claude-sonnet-5-5, gemini-3.5-flash-lite,,openai/gpt-5 ")
    assert config.available_models() == ["gemini-3.5-flash-lite", "anthropic/claude-sonnet-5-5", "openai/gpt-5"]


def test_unknown_role_is_an_error():
    with pytest.raises(ValueError):
        config.agent_model_name("reviewer")


# ------------------------------------------------------------------ API
class TaggedLlm(BaseLlm):
    """Answers every message directly, naming its model and how much history it saw."""

    model: str = "tagged"
    seen: List[str] = []

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False
                                     ) -> AsyncGenerator[LlmResponse, None]:
        TaggedLlm.seen.append(self.model)
        user_turns = sum(1 for c in (llm_request.contents or []) if c.role == "user")
        await asyncio.sleep(0.05)
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(
            text=f"answered by {self.model} (user turns seen: {user_turns})")]))


def _tree(model: str):
    tree = build_agent_tree()
    for a in [tree, *tree.sub_agents]:
        object.__setattr__(a, "model", TaggedLlm(model=model))
    return tree


@pytest.fixture()
def multi(monkeypatch):
    monkeypatch.setenv("FINANCE_MODELS", "anthropic/claude-sonnet-5-5,openai/gpt-5")
    from finance_api.server import create_app

    built: List[str] = []

    def factory(model):
        built.append(model)
        return _tree(model)

    TaggedLlm.seen = []
    app = create_app(agent=_tree("gemini-3.5-flash-lite"), agent_factory=factory)
    return app, built


def test_info_lists_models_and_agent_models(multi):
    app, built = multi
    with TestClient(app) as c:
        info = c.get("/api/info").json()
    assert [m["name"] for m in info["models"]] == ["gemini-3.5-flash-lite", "anthropic/claude-sonnet-5-5", "openai/gpt-5"]
    assert [m["provider"] for m in info["models"]] == ["gemini", "anthropic", "openai"]
    assert [m["default"] for m in info["models"]] == [True, False, False]
    assert info["agent_models"]["Finance_Router_Agent"] == "gemini-3.5-flash-lite"
    assert built == []                       # other trees are built only when first used


def test_chat_uses_the_requested_model_and_builds_each_tree_once(multi):
    app, built = multi
    with TestClient(app) as c:
        r = c.post("/api/chat", json={"message": "hi", "model": "anthropic/claude-sonnet-5-5"}).json()
        assert r["reply"].startswith("answered by anthropic/claude-sonnet-5-5") and r["model"] == "anthropic/claude-sonnet-5-5"
        c.post("/api/chat", json={"message": "again", "model": "anthropic/claude-sonnet-5-5"})
        d = c.post("/api/chat", json={"message": "hi"}).json()
        assert d["reply"].startswith("answered by gemini-3.5-flash-lite") and d["model"] == "gemini-3.5-flash-lite"
    assert built == ["anthropic/claude-sonnet-5-5"]


def test_switching_model_keeps_the_conversation(multi):
    app, _ = multi
    with TestClient(app) as c:
        sid = c.post("/api/chat", json={"message": "one"}).json()["session_id"]
        r = c.post("/api/chat", json={"message": "two", "session_id": sid, "model": "openai/gpt-5"}).json()
    assert r["session_id"] == sid
    assert r["reply"] == "answered by openai/gpt-5 (user turns seen: 2)"   # saw the Gemini turn too


def test_unlisted_model_is_refused_before_anything_runs(multi):
    app, built = multi
    with TestClient(app) as c:
        for path in ("/api/chat", "/api/chat/stream"):
            r = c.post(path, json={"message": "hi", "model": "openai/o-expensive"})
            assert r.status_code == 400 and "gemini-3.5-flash-lite" in r.json()["detail"]
        assert c.get("/api/sessions", params={"user_id": "web_user"}).json().get("sessions", []) == []
    assert built == [] and TaggedLlm.seen == []


def test_stream_reports_the_model(multi):
    app, _ = multi
    with TestClient(app) as c:
        raw = c.post("/api/chat/stream", json={"message": "hi", "model": "openai/gpt-5"}).text
    assert '"model": "openai/gpt-5"' in raw.split("event: session", 1)[1].split("\n\n", 1)[0]
    assert "answered by openai/gpt-5" in raw


def test_conversations_on_different_models_run_at_the_same_time(multi):
    app, _ = multi

    async def go():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            models = ["gemini-3.5-flash-lite", "anthropic/claude-sonnet-5-5", "openai/gpt-5"]
            res = await asyncio.gather(*[c.post("/api/chat", json={"message": "hi", "model": m, "user_id": f"u{i}"})
                                         for i, m in enumerate(models)])
            return models, [r.json() for r in res]

    models, replies = asyncio.run(go())
    assert [r["model"] for r in replies] == models
    assert all(r["reply"].startswith(f"answered by {m}") for r, m in zip(replies, models))
