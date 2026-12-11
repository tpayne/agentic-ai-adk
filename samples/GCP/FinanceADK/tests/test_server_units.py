"""Unit tests for the server's event translation/error mapping and the model config factory."""
import asyncio
import json
import logging

import pytest
from google.adk.events import Event, EventActions
from google.genai import types

from finance_agents import config
from finance_api import server


def _ev(author="Financial_Calculation_Agent", parts=None, partial=None, role="model", **kw):
    return Event(author=author, partial=partial, invocation_id="i",
                 content=types.Content(role=role, parts=parts or []), **kw)


def test_partial_text_becomes_delta_and_final_becomes_message():
    tr = server.TurnTranslator()
    out = tr.translate(_ev(parts=[types.Part(text="Hel")], partial=True))
    assert out == [("agent", {"name": "Financial_Calculation_Agent"}),
                   ("text_delta", {"agent": "Financial_Calculation_Agent", "text": "Hel"})]
    out = tr.translate(_ev(parts=[types.Part(text="Hello")]))
    assert out == [("message", {"agent": "Financial_Calculation_Agent", "text": "Hello"})]
    assert tr.final_text == ["Hello"] and tr.llm_calls == 1


def test_thought_parts_are_not_shown():
    tr = server.TurnTranslator()
    out = tr.translate(_ev(parts=[types.Part(text="secret plan", thought=True), types.Part(text="Answer")]))
    assert ("message", {"agent": "Financial_Calculation_Agent", "text": "Answer"}) in out


def test_transfer_and_tool_events():
    tr = server.TurnTranslator()
    out = tr.translate(_ev(author="Finance_Router_Agent", parts=[types.Part(function_call=types.FunctionCall(
        id="1", name="transfer_to_agent", args={"agent_name": "Portfolio_Agent"}))]))
    assert ("transfer", {"from": "Finance_Router_Agent", "to": "Portfolio_Agent"}) in out
    out = tr.translate(_ev(parts=[types.Part(function_call=types.FunctionCall(
        id="2", name="get_pe_ratio", args={"symbol": "MSFT"}))]))
    assert ("tool_call", {"id": "2", "name": "get_pe_ratio", "args": {"symbol": "MSFT"},
                          "agent": "Financial_Calculation_Agent"}) in out
    assert tr.final_text == []  # a function-call turn is not a final answer


def _resp(name, response):
    return _ev(role="user", parts=[types.Part(function_response=types.FunctionResponse(
        id="x", name=name, response=response))])


def test_tool_result_variants():
    tr = server.TurnTranslator()
    (_, err), = tr.translate(_resp("get_pe_ratio", {"error": "P/E missing"}))[-1:]
    assert err["ok"] is False and err["error"] == "P/E missing"
    chart = tr.translate(_resp("generate_time_series_chart_data", {
        "title": "T", "metric": "Close", "symbol": "M", "data_points": [{"date": "d", "value": 1}]}))[-1][1]
    assert chart["chart"]["points"] == [{"date": "d", "value": 1}] and "data" not in chart
    port = tr.translate(_resp("build_index_portfolio", {"portfolio": {"x": 1}}))[-1][1]
    assert port["portfolio"] == {"portfolio": {"x": 1}}
    plain = tr.translate(_resp("get_pe_ratio", {"price_to_earnings_ratio": 20}))[-1][1]
    assert plain["ok"] and plain["data"] == {"price_to_earnings_ratio": 20}


def test_error_event_is_held_back_for_friendly_message():
    tr = server.TurnTranslator()
    ev = Event(author="Finance_Router_Agent", invocation_id="i", error_code="429",
               error_message="quota for project secret-proj-123")
    assert tr.translate(ev) == [("agent", {"name": "Finance_Router_Agent"})]
    assert tr.pending_error["code"] == "rate_limited"
    assert "secret-proj-123" not in tr.pending_error["message"]


def test_unknown_model_error_event_is_generic():
    tr = server.TurnTranslator()
    tr.translate(Event(author="A", invocation_id="i", error_code="SAFETY", error_message="internal detail"))
    assert tr.pending_error["code"] == "model_error"
    assert "internal detail" not in tr.pending_error["message"]


def test_clip_large_payloads():
    small = {"a": 1}
    assert server._clip(small) is small
    big = server._clip({"x": "y" * 100}, limit=50)
    assert big["truncated"] is True and big["size_chars"] > 50


class _Coded(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


@pytest.mark.parametrize("exc,code", [
    (_Coded("RESOURCE_EXHAUSTED", 429), "rate_limited"),
    (_Coded("quota hit 429"), "rate_limited"),
    (_Coded("API key not valid", 400), "auth"),
    (_Coded("denied", 403), "auth"),
    # LiteLLM providers (Anthropic, OpenAI, …)
    (type("InternalServerError", (Exception,), {})(
        "OpenAIException - Missing credentials. Please pass an `api_key` or set OPENAI_API_KEY"), "auth"),
    (type("AuthenticationError", (Exception,), {})("AnthropicException - invalid x-api-key"), "auth"),
    (type("APIError", (Exception,), {"status_code": 401})("Unauthorized"), "auth"),
    (type("RateLimitError", (Exception,), {})("anthropic overloaded"), "rate_limited"),
    # Retired / unknown model (Gemini 404 NOT_FOUND, LiteLLM NotFoundError)
    (_Coded("404 Not Found. models/gemini-2.5-flash is no longer available to new users", 404),
     "model_unavailable"),
    (_Coded("{'status': 'NOT_FOUND'}"), "model_unavailable"),
    (type("NotFoundError", (Exception,), {})("model: claude-x"), "model_unavailable"),
    (asyncio.TimeoutError(), "timeout"),
    (type("LlmCallsLimitExceededError", (Exception,), {})("too many"), "llm_call_limit"),
    (ValueError("boom"), "internal"),
])
def test_friendly_error_mapping(exc, code):
    assert server._friendly_error(exc)["code"] == code


def test_exception_text_never_reaches_the_client(caplog):
    secret = "Traceback /srv/app/x.py line 3 key=AIzaSECRET"
    for exc in (ValueError(secret), _Coded(f"API key not valid {secret}", 400), _Coded(f"429 {secret}", 429)):
        with caplog.at_level(logging.ERROR, logger="finance_api"):
            payload = server._friendly_error(exc)
        assert secret not in payload["message"] and "AIza" not in payload["message"]
        assert payload["ref"] in payload["message"]
        # ...but the details are logged server-side under the same reference
        assert any(payload["ref"] in r.getMessage() and secret in r.getMessage() for r in caplog.records)


def test_sse_framing():
    raw = server.sse("message", {"text": "a\nb"}).decode()
    assert raw.startswith("event: message\ndata: ") and raw.endswith("\n\n")
    assert json.loads(raw.split("data: ", 1)[1]) == {"text": "a\nb"}  # newline stays escaped in JSON


# ---------------------------------------------------------------- config
def test_build_model_gemini_has_retry(monkeypatch):
    monkeypatch.setenv("LLM_RETRY_ATTEMPTS", "7")
    m = config.build_model("gemini-2.5-flash")
    assert m.model == "gemini-2.5-flash"
    assert m.retry_options.attempts == 7 and 429 in m.retry_options.http_status_codes


def test_build_model_litellm_for_prefixed_names():
    m = config.build_model("anthropic/some-model")
    assert type(m).__name__ == "LiteLlm" and m.model == "anthropic/some-model"


def test_model_name_env(monkeypatch):
    monkeypatch.setenv("FINANCE_MODEL", "gemini-2.5-pro")
    assert config.model_name() == "gemini-2.5-pro"
    monkeypatch.setenv("FINANCE_MODEL", "  ")
    assert config.model_name() == config.DEFAULT_MODEL


def test_env_helpers_fall_back_on_bad_values(monkeypatch):
    monkeypatch.setenv("X_INT", "abc")
    monkeypatch.setenv("X_FLOAT", "nope")
    assert config.env_int("X_INT", 3) == 3 and config.env_float("X_FLOAT", 1.5) == 1.5


def test_logger_has_single_handler(monkeypatch):
    monkeypatch.setenv("LOGLEVEL", "debug")
    a = config.get_logger("finance_test_logger")
    b = config.get_logger("finance_test_logger")
    assert a is b and len(a.handlers) == 1 and a.level == logging.DEBUG
