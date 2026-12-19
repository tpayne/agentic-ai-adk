"""Offline tests: every LLM agent runs on a scripted fake model, so no API key
or GCP project is needed. Run with `uv run pytest` from samples/GCP/EmailProcessing."""

import asyncio
import json
from collections.abc import AsyncGenerator

import pytest
from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from adk import agent as email_agent
from adk import adkCloudRunService, utils


class ScriptedLlm(BaseLlm):
    """Answers from the system instruction, recording which agents ran."""

    model: str = "scripted"
    intention: str = "Hardware Issue"
    approve_after: int = 1  # reviewer approves on this (1-based) review
    calls: list[str] = []
    instructions: dict[str, str] = {}

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False
                                     ) -> AsyncGenerator[LlmResponse, None]:
        sysi = str(llm_request.config.system_instruction or "")
        if "analyzing email sentiment" in sysi:
            name, text = "sentiment", json.dumps({"sentiment": "Negative", "intention": self.intention,
                                                  "urgency": "High", "keystatement": "Laptop will not start."})
        elif "analyzing email contents" in sysi:
            name, text = "parser", json.dumps({"customer_name": "unknown", "customer_id": "unknown",
                                               "date_range": "unknown", "meter_reading": "unknown"})
        elif "Agentspace AI apps" in sysi:
            name, text = "rewriter", "What should I do if my laptop does not turn on?"
        elif "expert email reviewer" in sysi:
            name = "reviewer"
            reviews = self.calls.count("reviewer") + 1
            text = email_agent.NO_FURTHER_COMMENTS if reviews >= self.approve_after else "Add a greeting."
        elif "expert email reviser" in sysi:
            name, text = "reviser", "```html\n<html><body><p>Dear John, revised.</p></body></html>\n```"
        elif "You are HelpBot" in sysi:
            name, text = "generator", "```html\n<html><body><p>Dear John, try a different charger.</p></body></html>\n```"
        else:
            raise AssertionError(f"Unexpected instruction: {sysi[:80]}")
        self.calls.append(name)
        self.instructions[name] = sysi
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))


@pytest.fixture
def fake_llm(monkeypatch):
    llm = ScriptedLlm(calls=[], instructions={})
    for a in email_agent.root_agent.graph.nodes:
        if isinstance(a, LlmAgent):
            monkeypatch.setattr(a, "model", llm)
    # No knowledge base configured: tool agents must not need GCP credentials.
    monkeypatch.setenv("AGENTSPACE_AI_URL", "")
    return llm


def run(text: str) -> dict:
    return json.loads(asyncio.run(email_agent.call_agent_async(text)))


def test_json_email_end_to_end(fake_llm):
    result = run(json.dumps({"fromEmailAddress": "johndoe@example.com", "subject": "Laptop dead",
                             "body": "My laptop will not turn on.", "dateTime": None}))
    # dateTime: null used to fail validation and the whole JSON became the "body".
    assert result["email_data"] == {"fromEmailAddress": "johndoe@example.com", "subject": "Laptop dead",
                                    "body": "My laptop will not turn on."}
    assert result["metadata"]["email_intention"] == "Hardware Issue"
    assert result["metadata"]["email_review_comments"] == email_agent.NO_FURTHER_COMMENTS
    # Code fences are stripped, and an approved draft is not revised again.
    assert result["answer"]["email_draft"] == "<html><body><p>Dear John, try a different charger.</p></body></html>"
    assert fake_llm.calls == ["sentiment", "parser", "rewriter", "generator", "reviewer"]
    # State templating filled the prompts.
    assert "My laptop will not turn on." in fake_llm.instructions["sentiment"]
    assert "johndoe@example.com" in fake_llm.instructions["generator"]


def test_plain_text_and_review_loop(fake_llm):
    fake_llm.approve_after = 2
    result = run("My mouse isn't working at all.")
    assert result["email_data"]["fromEmailAddress"] == "a customer"
    assert result["email_data"]["body"] == "My mouse isn't working at all."
    assert fake_llm.calls == ["sentiment", "parser", "rewriter", "generator", "reviewer", "reviser", "reviewer"]
    assert result["answer"]["email_draft"] == "<html><body><p>Dear John, revised.</p></body></html>"


def test_review_loop_is_bounded(fake_llm):
    fake_llm.approve_after = 99
    result = run("Printer is jammed.")
    assert fake_llm.calls.count("reviewer") == email_agent.MAX_REVIEWS
    assert result["metadata"]["email_review_comments"] == "Add a greeting."


def test_meter_request_without_details(fake_llm):
    fake_llm.intention = "Customer Meter Request"
    result = run("Please update my meter reading.")
    assert result["answer"]["tool_results"].startswith("You have not specified")


def test_agentspace_used_when_configured(fake_llm, monkeypatch):
    seen = {}

    async def fake_query(query):
        seen["query"] = query
        return "Check the power adapter."

    monkeypatch.setattr(email_agent, "query_agentspace", fake_query)
    result = run("My laptop will not turn on.")
    assert seen["query"] == "What should I do if my laptop does not turn on?"
    assert result["answer"]["tool_results"] == "Check the power adapter."
    assert "Check the power adapter." in fake_llm.instructions["generator"]


def test_agentspace_unconfigured_needs_no_credentials(monkeypatch):
    monkeypatch.setenv("AGENTSPACE_AI_URL", email_agent.AGENTSPACE_URL_PLACEHOLDER)
    monkeypatch.setattr(email_agent, "get_authenticated_client", lambda: pytest.fail("should not authenticate"))
    assert asyncio.run(email_agent.query_agentspace("anything")) == ""


def test_url_parsing(monkeypatch):
    class FakeResponse:
        def __init__(self, data):
            self._data = data
        def raise_for_status(self):
            pass
        def json(self):
            return self._data

    class FakeClient:
        def __init__(self):
            self.urls = []
        async def post(self, url, json):
            self.urls.append(url)
            if url.endswith(":search"):
                return FakeResponse({"sessionInfo": {"name": "s1", "queryId": "q1"}})
            return FakeResponse({"answer": {"answerText": "Use the policy."}})

    client = FakeClient()
    url = ("https://eu-discoveryengine.googleapis.com/v1alpha/projects/p1/locations/eu/collections/"
           "default_collection/engines/e1/servingConfigs/default_search:search")
    assert asyncio.run(email_agent.run_agentspace_url_query(client, url, "q")) == "Use the policy."
    assert client.urls[1] == ("https://eu-discoveryengine.googleapis.com/v1alpha/projects/p1/locations/eu/"
                              "collections/default_collection/engines/e1/servingConfigs/default_search:answer")


def test_empty_input_stops_early(fake_llm):
    assert asyncio.run(email_agent.call_agent_async("   ")) == "Please provide the email text to process."
    assert fake_llm.calls == []


def test_unknown_intention_falls_back_to_generic(fake_llm, monkeypatch):
    fake_llm.intention = "Something New"
    seen = []

    async def fake_query(query):
        seen.append(query)
        return "generic answer"

    monkeypatch.setattr(email_agent, "query_agentspace", fake_query)
    result = run("Odd request.")
    assert result["answer"]["tool_results"] == "generic answer" and len(seen) == 1


def test_workflow_replaces_deprecated_agents():
    from google.adk.agents import LoopAgent, SequentialAgent
    assert not any(isinstance(n, (LoopAgent, SequentialAgent)) for n in email_agent.root_agent.graph.nodes)


def test_strip_code_fences():
    assert email_agent.strip_code_fences("```html\n<p>x</p>\n```") == "<p>x</p>"
    assert email_agent.strip_code_fences("<p>x</p>") == "<p>x</p>"
    assert email_agent.strip_code_fences(None) is None


def test_env_overrides_properties(monkeypatch):
    assert utils.getValue("port") == "8080"
    monkeypatch.setenv("port", "9000")
    assert utils.getValue("port") == "9000"
    assert utils.getValue("does_not_exist", "dflt") == "dflt"


@pytest.fixture
def client():
    return adkCloudRunService.app.test_client()


def test_service_query(fake_llm, client):
    resp = client.post("/query", json={"query": {"subject": "Help", "body": "VPN keeps dropping.",
                                                 "dateTime": None}})
    assert resp.status_code == 200, resp.json
    assert resp.json["response"]["email_data"]["body"] == "VPN keeps dropping."


@pytest.mark.parametrize("body", [None, {}, {"query": {"subject": "no body"}}, {"query": ""}])
def test_service_rejects_bad_input(client, body):
    resp = client.post("/query", json=body) if body is not None else client.post("/query", data="nope")
    assert resp.status_code == 400


def test_service_reports_agent_failure(client, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(adkCloudRunService, "call_agent_async", boom)
    resp = client.post("/query", json={"query": "hello"})
    assert resp.status_code == 500 and "model unavailable" in resp.json["details"]
