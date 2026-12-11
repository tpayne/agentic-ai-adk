"""API tests for the no-LLM market endpoints: /api/markets/options, /api/trends, /api/portfolio/recommend."""
import importlib
import logging

import pytest
from fastapi.testclient import TestClient

from fakes import FakeMarket, SymbolSpec

md = importlib.import_module("finance_agents.market_data")
server = importlib.import_module("finance_api.server")


@pytest.fixture()
def client(monkeypatch):
    m = FakeMarket({"^GSPC": SymbolSpec(), "^IRX": SymbolSpec(constant=4.0), "AAA": SymbolSpec(beta=1.3)})
    monkeypatch.setattr(md.yf, "download", m)
    from finance_agents.agent import root_agent
    with TestClient(server.create_app(agent=root_agent)) as c:
        c.market = m
        yield c


def test_options(client):
    o = client.get("/api/markets/options").json()
    assert len(o["frequencies"]) == 5 and o["max_symbols"] == 8
    assert {r["key"] for r in o["risk_levels"]} == {"low", "medium", "high"}
    assert {i["key"] for i in o["indices"]} == {"SP500", "NASDAQ100", "FTSE100", "DOWJONES"}


def test_trends_ok(client):
    r = client.post("/api/trends", json={"symbols": ["AAA", "^GSPC"], "frequency": "weekly",
                                         "indicators": ["price", "beta"], "periods": 5})
    assert r.status_code == 200
    body = r.json()
    assert [s["symbol"] for s in body["symbols"]] == ["AAA", "^GSPC"]
    assert len(body["symbols"][0]["rows"]) == 5


@pytest.mark.parametrize("payload, code", [
    ({"symbols": ["AAA"], "frequency": "hourly"}, 400),
    ({"symbols": ["A B"]}, 400),
    ({"symbols": []}, 422),
    ({"symbols": [f"S{i}" for i in range(9)]}, 422),
    ({"symbols": ["AAA"], "periods": 1}, 422),
])
def test_trends_validation(client, payload, code):
    assert client.post("/api/trends", json=payload).status_code == code


def test_trends_no_data_is_404(client):
    client.market.missing.add("GHOST")
    r = client.post("/api/trends", json={"symbols": ["GHOST"]})
    assert r.status_code == 404


def test_trends_internal_error_is_generic(client, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("secret path /srv/keys/token=abc123")
    monkeypatch.setattr(server.trends, "trend_report", boom)
    with caplog.at_level(logging.ERROR):
        r = client.post("/api/trends", json={"symbols": ["AAA"]})
    assert r.status_code == 502
    assert "abc123" not in r.text and "ref" in r.json()["detail"]
    assert "abc123" in caplog.text            # full detail stays in the server log


def test_portfolio_success_and_cache(client, monkeypatch):
    calls = []

    def fake(index, level, period, holdings, fund, rf, points):
        calls.append((index, level, period, holdings, fund, points))
        return {"index": "FTSE100", "holdings": [{"symbol": "X", "weight": 1.0}], "review": {"review_status": "Accepted"}}
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__", fake)
    body = {"index": "FTSE 100", "risk_level": "low", "period": "2y", "holdings": 8}
    a = client.post("/api/portfolio/recommend", json=body).json()
    b = client.post("/api/portfolio/recommend", json=body).json()
    assert a["holdings"][0]["symbol"] == "X" and "cached" not in a and b["cached"] is True
    assert calls == [("FTSE 100", "low", "2y", 8, True, 260)]


def test_portfolio_errors(client, monkeypatch):
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__",
                        lambda *a: {"error": "risk_level must be 'low', 'medium' or 'high'."})
    r = client.post("/api/portfolio/recommend", json={"index": "SP500", "risk_level": "yolo"})
    assert r.status_code == 400 and "risk_level" in r.json()["detail"]
    assert client.post("/api/portfolio/recommend", json={"index": "SP500", "holdings": 50}).status_code == 422

    def boom(*a):
        raise ValueError("internal detail token=xyz")
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__", boom)
    r = client.post("/api/portfolio/recommend", json={"index": "SP500", "risk_level": "high"})
    assert r.status_code == 502 and "xyz" not in r.text


def test_endpoints_require_key_when_configured(monkeypatch):
    monkeypatch.setenv("FINANCE_API_KEY", "k")
    from finance_agents.agent import root_agent
    with TestClient(server.create_app(agent=root_agent)) as c:
        assert c.get("/api/markets/options").status_code == 401
        assert c.post("/api/trends", json={"symbols": ["AAA"]}).status_code == 401
        assert c.post("/api/portfolio/recommend", json={"index": "SP500"}).status_code == 401


def test_risk_portfolio_payload_in_chat_stream():
    from google.adk.events import Event
    from google.genai import types
    tr = server.TurnTranslator()
    ev = Event(author="Portfolio_Agent", invocation_id="i", content=types.Content(role="user", parts=[
        types.Part(function_response=types.FunctionResponse(id="x", name="recommend_portfolio",
                                                            response={"holdings": [{"symbol": "A"}]}))]))
    (_, payload), = [e for e in tr.translate(ev) if e[0] == "tool_result"]
    assert payload["risk_portfolio"] == {"holdings": [{"symbol": "A"}]} and "data" not in payload


def test_trends_internal_value_error_is_not_echoed(client, monkeypatch):
    def boom(*a, **k):
        raise KeyError("internal column 'secret_col'")   # a LookupError from pandas-land
    monkeypatch.setattr(server.trends, "trend_report", boom)
    r = client.post("/api/trends", json={"symbols": ["AAA"]})
    assert r.status_code == 502 and "secret_col" not in r.text


def test_identical_concurrent_portfolio_requests_share_one_build(client, monkeypatch):
    import threading
    import time as _t
    calls = []

    def slow(*a):
        calls.append(a)
        _t.sleep(0.3)
        return {"index": "SP500", "holdings": [{"symbol": "X", "weight": 1.0}]}
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__", slow)
    body = {"index": "SP500", "risk_level": "high"}
    out = []
    ts = [threading.Thread(target=lambda: out.append(client.post("/api/portfolio/recommend", json=body).status_code))
          for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out == [200, 200, 200] and len(calls) == 1


def test_tool_errors_in_chat_stream_have_no_exception_text():
    from google.adk.events import Event
    from google.genai import types
    from finance_agents.market_data import tool_guard

    @tool_guard
    def get_trend_report():
        raise RuntimeError("token=leaky")
    tr = server.TurnTranslator()
    ev = Event(author="Financial_Calculation_Agent", invocation_id="i", content=types.Content(role="user", parts=[
        types.Part(function_response=types.FunctionResponse(id="x", name="get_trend_report",
                                                            response=get_trend_report()))]))
    (_, payload), = [e for e in tr.translate(ev) if e[0] == "tool_result"]
    assert payload["ok"] is False and "leaky" not in payload["error"]


# ---------------------------------------------------------------- executive-summary PowerPoint
def test_portfolio_report_pptx_reuses_the_cached_build(client, monkeypatch):
    calls = []
    res = {"index": "FTSE100", "risk_level": "low", "holdings": [{"symbol": "X", "weight": 1.0}], "why": {}}
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__", lambda *a: calls.append(a) or res)
    seen = []
    monkeypatch.setattr(server.report_pptx, "build_executive_summary", lambda r: seen.append(r) or b"PK\x03\x04deck")
    body = {"index": "FTSE100", "risk_level": "low"}
    assert client.post("/api/portfolio/recommend", json=body).status_code == 200
    r = client.post("/api/portfolio/report.pptx", json=body)
    assert r.status_code == 200 and r.content == b"PK\x03\x04deck"
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.presentationml")
    assert 'attachment; filename="portfolio_ftse100_low_' in r.headers["content-disposition"]
    assert len(calls) == 1 and seen[0]["index"] == "FTSE100"     # one build for both requests


def test_portfolio_report_errors_are_generic(client, monkeypatch):
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__",
                        lambda *a: {"index": "SP500", "holdings": [], "why": {}})

    def boom(r):
        raise KeyError("internal_field_name")
    monkeypatch.setattr(server.report_pptx, "build_executive_summary", boom)
    r = client.post("/api/portfolio/report.pptx", json={"index": "SP500", "risk_level": "high"})
    assert r.status_code == 502 and "internal_field_name" not in r.text
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__", lambda *a: {"error": "Unsupported index 'X'."})
    assert client.post("/api/portfolio/report.pptx", json={"index": "X"}).status_code == 400


def test_portfolio_report_needs_the_api_key(monkeypatch):
    monkeypatch.setenv("FINANCE_API_KEY", "k")
    from fastapi.testclient import TestClient
    with TestClient(server.create_app()) as c:
        assert c.post("/api/portfolio/report.pptx", json={"index": "SP500"}).status_code == 401


def test_portfolio_cache_key_includes_risk_free_rate(client, monkeypatch):
    calls = []
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__",
                        lambda *a: calls.append(a) or {"index": "SP500", "holdings": []})
    body = {"index": "SP500", "risk_level": "low"}
    client.post("/api/portfolio/recommend", json=body)
    client.post("/api/portfolio/recommend", json={**body, "risk_free_rate_percent": 5})
    client.post("/api/portfolio/recommend", json={**body, "risk_free_rate_percent": 5})
    assert len(calls) == 2 and calls[1][5] == 5                  # rf reaches recommend_portfolio
    r = client.post("/api/portfolio/recommend", json=body).json()
    assert r["cached"] is True and "request" not in r


def test_failed_concurrent_builds_reach_every_waiter(client, monkeypatch):
    import threading
    import time as _t

    def slow_fail(*a):
        _t.sleep(0.2)
        raise RuntimeError("secret")
    monkeypatch.setattr(server.recommend_portfolio, "__wrapped__", slow_fail)
    out = []
    ts = [threading.Thread(target=lambda: out.append(client.post(
        "/api/portfolio/recommend", json={"index": "SP500", "risk_level": "medium"}))) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [r.status_code for r in out] == [502] * 3 and not any("secret" in r.text for r in out)
