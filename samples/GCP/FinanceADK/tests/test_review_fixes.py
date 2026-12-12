"""Regression tests for review findings: maths, session cap, trusted hosts, symbol-directory retry."""
import importlib

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

calc = importlib.import_module("finance_agents.calculation_agent")
pa = importlib.import_module("finance_agents.portfolio_agent")
server = importlib.import_module("finance_api.server")


def _prices(n=600, vol=0.6, seed=1):
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0004, vol / np.sqrt(252), n)
    return pd.Series(100 * np.cumprod(1 + r), index=pd.bdate_range("2022-01-03", periods=n))


def test_sharpe_uses_simple_returns(monkeypatch):
    px = _prices()
    monkeypatch.setattr(calc, "close_series", lambda *a, **k: px)
    out = calc.calculate_sharpe_ratio("TSLA", 4.0)
    r = px.pct_change().dropna()
    want = (r.mean() * 252 - 0.04) / (r.std(ddof=1) * np.sqrt(252))
    assert abs(out["sharpe_ratio"] - want) < 1e-3


def test_rsi_of_a_flat_series_is_neutral(monkeypatch):
    px = pd.Series(50.0, index=pd.bdate_range("2024-01-01", periods=80))
    monkeypatch.setattr(calc, "close_series", lambda *a, **k: px)
    assert calc.get_technical_indicators("X", "6mo")["latest_rsi_14"] == 50.0


def test_drawdown_counts_a_fall_on_day_one():
    idx = pd.bdate_range("2024-01-01", periods=5)
    r = pd.Series([-0.2, 0.05, 0.05, 0.05, 0.05], index=idx)
    out = pa._perf(r, r, 0.0)
    assert out["max_drawdown"] == -0.2 and out["total_return"] == round(0.8 * 1.05 ** 4 - 1, 4)


def _client(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from finance_agents.agent import root_agent
    return TestClient(server.create_app(agent=root_agent, webclient_dir=""))


def test_in_memory_sessions_are_capped(monkeypatch):
    with _client(monkeypatch, MAX_SESSIONS="2") as c:
        ids = [c.post("/api/sessions", json={}).json()["session_id"] for _ in range(3)]
        assert c.get(f"/api/sessions/{ids[0]}").status_code == 404          # least recently used: dropped
        assert c.get(f"/api/sessions/{ids[2]}").status_code == 200
        assert len(c.app.state.recent_sessions) == 2


def test_chat_session_id_length_is_limited(monkeypatch):
    with _client(monkeypatch) as c:
        assert c.post("/api/chat", json={"message": "hi", "session_id": "x" * 200}).status_code == 422


def test_unknown_host_is_refused_without_an_api_key(monkeypatch):
    monkeypatch.delenv("FINANCE_API_KEY", raising=False)
    monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("K_SERVICE", raising=False)
    with _client(monkeypatch) as c:
        assert c.get("/api/health").status_code == 400          # TestClient's "testserver" isn't local
        assert c.get("/api/health", headers={"host": "localhost:8080"}).status_code == 200
        assert c.get("/api/health", headers={"host": "evil.example"}).status_code == 400
    with _client(monkeypatch, ALLOWED_HOSTS="*") as c:
        assert c.get("/api/health", headers={"host": "evil.example"}).status_code == 200


def test_failed_symbol_directory_load_is_retried_soon(monkeypatch):
    ss = importlib.import_module("finance_agents.symbol_search")
    monkeypatch.setattr(ss, "_fetch_html", lambda url: (_ for _ in ()).throw(ConnectionError("down")))
    monkeypatch.setattr(ss, "_dir_loading", True)
    ss._load_directory()
    age_when_retried = ss._DIR_TTL - (ss.time.monotonic() - ss._dir_loaded_at)
    assert age_when_retried <= ss.FAILURE_CACHE_TTL_SECONDS + 1
