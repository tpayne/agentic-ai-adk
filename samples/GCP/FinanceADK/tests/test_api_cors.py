"""The web client is a separate app on its own origin: the API is API-only and allows CORS."""
import pytest
from fastapi.testclient import TestClient

from finance_api import server
from finance_agents.agent import root_agent


def _client(monkeypatch, origins=None):
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    if origins is None:
        monkeypatch.delenv("CORS_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("CORS_ORIGINS", origins)
    return TestClient(server.create_app(agent=root_agent))


def test_root_describes_the_api_and_serves_no_web_client(monkeypatch):
    with _client(monkeypatch) as c:
        r = c.get("/")
        assert r.status_code == 200 and r.json()["health"] == "/api/health"
        assert "webclient" in r.json()["web_client"]
        assert c.get("/static/app.js").status_code == 404
        assert c.get("/index.html").status_code == 404


@pytest.mark.parametrize("origin", ["http://localhost:8081", "http://127.0.0.1:5500", "http://[::1]:3000",
                                    "http://localhost"])
def test_local_clients_are_allowed_by_default(monkeypatch, origin):
    with _client(monkeypatch) as c:
        pre = c.options("/api/portfolio/report.pptx", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-api-key"})
        assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == origin
        assert "x-api-key" in pre.headers["access-control-allow-headers"].lower()
        r = c.get("/api/health", headers={"Origin": origin})
        assert r.headers["access-control-allow-origin"] == origin
        assert "content-disposition" in r.headers["access-control-expose-headers"].lower()
        assert "access-control-allow-credentials" not in r.headers


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost.evil.example", "null"])
def test_other_origins_are_refused_by_default(monkeypatch, origin):
    with _client(monkeypatch) as c:
        r = c.get("/api/health", headers={"Origin": origin})
        assert "access-control-allow-origin" not in r.headers


def test_configured_origins(monkeypatch):
    with _client(monkeypatch, "https://finance.example.com") as c:
        ok = c.get("/api/health", headers={"Origin": "https://finance.example.com"})
        assert ok.headers["access-control-allow-origin"] == "https://finance.example.com"
        local = c.get("/api/health", headers={"Origin": "http://localhost:8081"})
        assert "access-control-allow-origin" not in local.headers     # explicit list replaces the default
    with _client(monkeypatch, "*") as c:
        assert c.get("/api/health", headers={"Origin": "https://any.example"}).headers["access-control-allow-origin"] == "*"
