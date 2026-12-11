"""
The Finance server hosts the web client (samples/WebClient/FinanceADK/public) at / next to
the API; a copy served elsewhere can call it via CORS; its socket is set on the command line.
"""
import pytest
from fastapi.testclient import TestClient

from finance_api import server
from finance_agents.agent import root_agent


def _client(monkeypatch, origins=None, **kw):
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    monkeypatch.delenv("WEBCLIENT_DIR", raising=False)
    if origins is None:
        monkeypatch.delenv("CORS_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("CORS_ORIGINS", origins)
    return TestClient(server.create_app(agent=root_agent, **kw))


# ------------------------------------------------------------------ hosted web client
def test_default_web_client_is_the_shared_webclient_folder():
    d = server.DEFAULT_WEBCLIENT_DIR
    assert d.parts[-3:] == ("WebClient", "FinanceADK", "public") and (d / "index.html").is_file()


def test_default_web_client_dir_survives_a_shallow_install(monkeypatch):
    # In the Docker image the server is /app/finance_api/server.py: too shallow for the
    # repo-relative default. Importing must not crash (WEBCLIENT_DIR points at the real folder).
    monkeypatch.setattr(server, "__file__", "/app/finance_api/server.py")
    assert isinstance(server._default_webclient_dir(), server.Path)


def test_web_client_files_are_revalidated_not_cached_stale(monkeypatch):
    # A stale styles.css next to a fresh index.html broke the layout in Safari.
    with _client(monkeypatch) as c:
        for path in ("/", "/styles.css", "/app.js"):
            r = c.get(path)
            assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path
            assert c.get(path, headers={"If-None-Match": r.headers["etag"]}).status_code == 304


def test_serves_the_web_client_and_its_files(monkeypatch):
    with _client(monkeypatch) as c:
        page = c.get("/")
        assert page.status_code == 200 and "<title>Finance Agent</title>" in page.text
        assert 'src="app.js"' in page.text                       # assets are relative to /
        for f in ("app.js", "charts.js", "markdown.js", "trends.js", "portfolio.js", "styles.css"):
            r = c.get(f"/{f}")
            assert r.status_code == 200 and r.content, f
        assert c.get("/app.js").headers["content-type"].startswith(("text/javascript", "application/javascript"))


def test_api_routes_take_precedence_over_static_files(monkeypatch):
    with _client(monkeypatch) as c:
        assert c.get("/api/health").json()["status"] == "ok"
        assert c.get("/openapi.json").status_code == 200
        assert c.get("/api/no-such-endpoint").status_code == 404


def test_only_the_web_client_folder_is_served(monkeypatch):
    with _client(monkeypatch) as c:
        for path in ("/../finance_api/server.py", "/%2e%2e/finance_api/server.py", "/../README.md",
                     "/missing.js"):
            r = c.get(path)
            assert r.status_code == 404 or "def create_app" not in r.text, path


def test_api_only_mode(monkeypatch):
    with _client(monkeypatch, webclient_dir="") as c:
        r = c.get("/")
        assert r.json()["web_client"] is None and r.json()["health"] == "/api/health"
        assert c.get("/app.js").status_code == 404


def test_custom_web_client_folder(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<title>Custom</title>")
    with _client(monkeypatch, webclient_dir=tmp_path) as c:
        assert "Custom" in c.get("/").text


def test_missing_web_client_folder_is_a_clear_error(monkeypatch, tmp_path):
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    with pytest.raises(RuntimeError, match="no-webclient"):
        server.create_app(agent=root_agent, webclient_dir=tmp_path / "nope")


# ------------------------------------------------------------------ CORS (a copy of the client served elsewhere)
@pytest.mark.parametrize("origin", ["http://localhost:5500", "http://127.0.0.1:5500", "http://[::1]:3000",
                                    "http://localhost"])
def test_locally_served_client_copies_are_allowed_by_default(monkeypatch, origin):
    with _client(monkeypatch) as c:
        pre = c.options("/api/chat/stream", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-api-key"})
        assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == origin
        assert "access-control-allow-credentials" not in c.get("/api/health", headers={"Origin": origin}).headers


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost.evil.example", "null"])
def test_other_origins_are_refused_by_default(monkeypatch, origin):
    with _client(monkeypatch) as c:
        r = c.get("/api/health", headers={"Origin": origin})
        assert "access-control-allow-origin" not in r.headers


def test_configured_origins_may_call_the_api(monkeypatch):
    with _client(monkeypatch, "https://finance.example.com") as c:
        pre = c.options("/api/portfolio/report.pptx", headers={
            "Origin": "https://finance.example.com", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-api-key"})
        assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == "https://finance.example.com"
        r = c.get("/api/health", headers={"Origin": "https://finance.example.com"})
        assert "content-disposition" in r.headers["access-control-expose-headers"].lower()
        assert "access-control-allow-credentials" not in r.headers
        for other in ("https://evil.example", "http://localhost:5500"):   # the list replaces the local default
            assert "access-control-allow-origin" not in c.get("/api/health", headers={"Origin": other}).headers


# ------------------------------------------------------------------ command line
def test_cli_defaults(monkeypatch):
    for v in ("HOST", "PORT", "UNIX_SOCKET", "SSL_CERTFILE", "SSL_KEYFILE", "WEBCLIENT_DIR"):
        monkeypatch.delenv(v, raising=False)
    a = server.parse_args([])
    assert (a.host, a.port, a.uds, a.certfile, a.no_webclient) == ("127.0.0.1", 8080, None, None, False)
    assert a.webclient_dir == str(server.DEFAULT_WEBCLIENT_DIR)


def test_cli_options_override_environment(monkeypatch):
    monkeypatch.setenv("HOST", "127.0.0.1")
    monkeypatch.setenv("PORT", "8080")
    a = server.parse_args(["--host", "0.0.0.0", "--port", "9000", "--no-webclient",
                           "--certfile", "c.pem", "--keyfile", "k.pem"])
    assert (a.host, a.port, a.no_webclient, a.certfile, a.keyfile) == ("0.0.0.0", 9000, True, "c.pem", "k.pem")


def test_cli_short_flags_match_the_process_engineering_backend():
    a = server.parse_args(["-s", "0.0.0.0", "-p", "9001"])
    assert (a.host, a.port) == ("0.0.0.0", 9001)
    assert server.parse_args(["--server", "10.0.0.5"]).host == "10.0.0.5"


def test_cli_environment_defaults(monkeypatch):
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("PORT", "7070")
    monkeypatch.setenv("UNIX_SOCKET", "/tmp/finance.sock")
    a = server.parse_args([])
    assert (a.host, a.port, a.uds) == ("0.0.0.0", 7070, "/tmp/finance.sock")


@pytest.mark.parametrize("argv", [["--port", "0"], ["--port", "70000"], ["--port", "http"],
                                  ["--certfile", "c.pem"], ["--keyfile", "k.pem"]])
def test_cli_rejects_bad_options(argv, monkeypatch):
    for v in ("SSL_CERTFILE", "SSL_KEYFILE"):
        monkeypatch.delenv(v, raising=False)
    with pytest.raises(SystemExit):
        server.parse_args(argv)
