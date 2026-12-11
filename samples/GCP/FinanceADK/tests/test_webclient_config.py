"""The web client's Docker start-up hook writes config.js from FINANCE_API_URL."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "webclient" / "write-config.sh"
pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX shell")


def run(tmp_path, url):
    out = tmp_path / "config.js"
    env = {**os.environ, "FINANCE_CONFIG_JS": str(out)}
    if url is not None:
        env["FINANCE_API_URL"] = url
    else:
        env.pop("FINANCE_API_URL", None)
    p = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True)
    return p, (out.read_text() if out.exists() else None)


def test_writes_the_api_url(tmp_path):
    p, js = run(tmp_path, "https://finance-api.example.com")
    assert p.returncode == 0 and 'apiBase: "https://finance-api.example.com"' in js


@pytest.mark.parametrize("unset", [None, ""])
def test_default_url(tmp_path, unset):
    p, js = run(tmp_path, unset)
    assert p.returncode == 0 and 'apiBase: "http://127.0.0.1:8080"' in js


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "ftp://x", "localhost:8080",
                                 "http://x/\nalert(1)", "http://x y"])
def test_rejects_non_http_urls(tmp_path, bad):
    p, js = run(tmp_path, bad)
    assert p.returncode != 0 and js is None


def test_quotes_cannot_break_out_of_the_string(tmp_path):
    p, js = run(tmp_path, 'http://x/";alert(1);"')
    assert p.returncode == 0
    assert 'apiBase: "http://x/\\";alert(1);\\""' in js
    node = shutil.which("node")
    if node:   # the generated file is valid JS with exactly that string
        r = subprocess.run([node, "-e", f"globalThis.window={{}};{js};console.log(window.FINANCE_CONFIG.apiBase)"],
                           capture_output=True, text=True)
        assert r.stdout.strip() == 'http://x/";alert(1);"'


def test_docker_image_copies_every_site_file():
    """The nginx image copies an explicit file list: a new .js/.css/.html must be added to it."""
    web = SCRIPT.parent
    copy = " ".join(line for line in (web / "Dockerfile").read_text().replace("\\\n", " ").splitlines()
                    if line.startswith("COPY") and "/usr/share/nginx/html" in line)
    site = sorted(p.name for p in web.iterdir() if p.suffix in (".js", ".css", ".html"))
    missing = [f for f in site if f not in copy.split()]
    assert site and not missing, f"add {missing} to the COPY line in webclient/Dockerfile"
