"""Regression tests ensuring the SSO login gate only appears when explicitly
configured by backend environment variables — never on default startup, backend
offline/timeout, or stale cached HTML."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]


def test_login_screen_and_provider_buttons_start_hidden_in_html():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")

    login_match = re.search(r'<div[^>]+id="loginScreen"[^>]*>', html)
    assert login_match is not None
    assert "hidden" in login_match.group(0)

    for btn_id in ("loginBtnGoogle", "loginBtnGitHub", "loginBtnMicrosoft", "loginBtnOutlook"):
        m = re.search(rf'<button[^>]+id="{btn_id}"[^>]*>', html)
        assert m is not None, f"Missing {btn_id}"
        assert "hidden" in m.group(0), f"{btn_id} must start hidden by default"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
@pytest.mark.parametrize(
    "scenario,providers_payload,drop_theme_select,expect_login_hidden,expect_app_hidden,expect_visible_btns",
    [
        ("sso_disabled", {"status": "ok", "sso_enabled": False, "providers": []}, False, True, False, []),
        ("backend_offline", None, False, True, False, []),
        ("stale_html_no_theme_select", {"status": "ok", "sso_enabled": False, "providers": []}, True, True, False, []),
        (
            "sso_github_only",
            {
                "status": "ok",
                "sso_enabled": True,
                "providers": [
                    {"id": "google", "configured": False},
                    {"id": "github", "configured": True},
                    {"id": "microsoft", "configured": False},
                    {"id": "outlook", "configured": False},
                ],
            },
            False,
            False,
            True,
            ["loginBtnGitHub"],
        ),
    ],
)
def test_sso_gate_startup_behavior_in_node(
    scenario,
    providers_payload,
    drop_theme_select,
    expect_login_hidden,
    expect_app_hidden,
    expect_visible_btns,
):
    html_path = WEBCLIENT_ROOT / "public" / "index.html"
    app_path = WEBCLIENT_ROOT / "public" / "app.js"

    driver = f"""
const fs = require("fs");
const html = fs.readFileSync({json.dumps(str(html_path))}, "utf8");
const appJs = fs.readFileSync({json.dumps(str(app_path))}, "utf8");
const ids = new Set([...html.matchAll(/\\bid="([^"]+)"/g)].map((m) => m[1]));
if ({json.dumps(drop_theme_select)}) ids.delete("themeSelect");

const startHidden = new Set(["loginScreen", "app", "markersPanel", "loginBtnGoogle", "loginBtnGitHub", "loginBtnMicrosoft", "loginBtnOutlook"]);
const makeEl = (id) => {{
  const attrs = {{}};
  const classSet = new Set();
  const node = {{
    id,
    hidden: startHidden.has(id),
    value: "",
    textContent: "",
    innerHTML: "",
    style: {{ setProperty() {{}} }},
    dataset: {{}},
    disabled: false,
    open: false,
    returnValue: "",
    children: [],
    classList: {{
      add: (...c) => c.forEach((x) => classSet.add(x)),
      remove: (...c) => c.forEach((x) => classSet.delete(x)),
      toggle: (c, f) => (f === undefined ? (classSet.has(c) ? classSet.delete(c) : classSet.add(c)) : (f ? classSet.add(c) : classSet.delete(c))),
      contains: (c) => classSet.has(c),
    }},
    setAttribute: (k, v) => {{ attrs[k] = v; }},
    getAttribute: (k) => attrs[k] || null,
    removeAttribute: (k) => {{ delete attrs[k]; }},
    addEventListener: () => {{}},
    removeEventListener: () => {{}},
    querySelector: (sel) => (sel === ".status-text" ? makeEl("status-text") : null),
    querySelectorAll: () => [],
    appendChild: (c) => {{ node.children.push(c); return c; }},
    insertBefore: (c) => {{ node.children.push(c); return c; }},
    replaceChildren: () => {{ node.children = []; }},
    remove: () => {{}},
    focus: () => {{}},
    closest: () => null,
    contains: () => false,
    getBoundingClientRect: () => ({{ left: 0, right: 100, top: 0, bottom: 100, width: 100, height: 100 }}),
    showModal: () => {{ node.open = true; }},
    close: () => {{ node.open = false; }},
    setCustomValidity: () => {{}},
    reportValidity: () => true,
    scrollTop: 0, scrollHeight: 0, clientHeight: 0,
  }};
  return node;
}};
const elMap = new Map();
for (const id of ids) elMap.set(id, makeEl(id));

const store = {{}};
global.localStorage = {{
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => {{ store[k] = String(v); }},
  removeItem: (k) => {{ delete store[k]; }},
}};
global.sessionStorage = {{ clear: () => {{}} }};
global.HTMLDialogElement = function() {{}};
global.HTMLDialogElement.prototype = {{}};
global.window = {{
  location: {{ href: "http://127.0.0.1:8080/index.html", origin: "http://127.0.0.1:8080", protocol: "http:", hostname: "127.0.0.1", port: "8080", pathname: "/index.html", search: "", hash: "" }},
  history: {{ replaceState: () => {{}} }},
  matchMedia: () => ({{ matches: false, addEventListener: () => {{}} }}),
  addEventListener: () => {{}},
  setTimeout,
  clearTimeout,
  confirm: () => true,
  devicePixelRatio: 1,
}};
global.document = {{
  documentElement: makeEl("html"),
  body: makeEl("body"),
  title: "PA",
  activeElement: null,
  getElementById: (id) => elMap.get(id) || null,
  querySelector: () => null,
  querySelectorAll: () => [],
  createElement: (tag) => makeEl("created:" + tag),
  createElementNS: (ns, tag) => makeEl("svg:" + tag),
  addEventListener: () => {{}},
}};
const payload = {json.dumps(providers_payload)};
global.fetch = async (url) => {{
  if (url.includes("/auth/providers")) {{
    if (payload === null) throw new Error("Connection refused");
    return {{ ok: true, json: async () => payload }};
  }}
  return {{ ok: true, json: async () => ({{ status: "live" }}) }};
}};
global.navigator = {{ clipboard: {{ writeText: async () => {{}} }} }};
global.URL = URL;
global.URLSearchParams = URLSearchParams;
global.Event = function(t) {{ this.type = t; }};

eval(appJs);
setTimeout(() => {{
  const visibleBtns = ["loginBtnGoogle", "loginBtnGitHub", "loginBtnMicrosoft", "loginBtnOutlook"]
    .filter((id) => !elMap.get(id).hidden);
  console.log(JSON.stringify({{
    scenario: {json.dumps(scenario)},
    loginHidden: elMap.get("loginScreen").hidden,
    appHidden: elMap.get("app").hidden,
    visibleBtns,
  }}));
}}, 120);
"""
    proc = subprocess.run(["node", "-e", driver], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, f"Node test failed ({scenario}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["loginHidden"] is expect_login_hidden
    assert out["appHidden"] is expect_app_hidden
    assert out["visibleBtns"] == expect_visible_btns


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_sso_gate_fail_closed_on_5xx_timeout_and_preserves_sso_error_and_session_param():
    html_path = WEBCLIENT_ROOT / "public" / "index.html"
    app_path = WEBCLIENT_ROOT / "public" / "app.js"

    def _run_case(url_search: str, fetch_body: str):
        driver = f"""
const fs = require("fs");
const html = fs.readFileSync({json.dumps(str(html_path))}, "utf8");
const appJs = fs.readFileSync({json.dumps(str(app_path))}, "utf8");
const ids = new Set([...html.matchAll(/\\bid="([^"]+)"/g)].map((m) => m[1]));
const startHidden = new Set(["loginScreen", "app", "markersPanel", "loginErrorMsg", "loginBtnGoogle", "loginBtnGitHub", "loginBtnMicrosoft", "loginBtnOutlook"]);
const makeEl = (id) => {{
  const attrs = {{}};
  const classSet = new Set();
  const node = {{
    id, hidden: startHidden.has(id), value: "", textContent: "", innerHTML: "",
    style: {{ setProperty() {{}} }}, dataset: {{}}, disabled: false, open: false, returnValue: "", children: [],
    classList: {{
      add: (...c) => c.forEach((x) => classSet.add(x)),
      remove: (...c) => c.forEach((x) => classSet.delete(x)),
      toggle: (c, f) => (f === undefined ? (classSet.has(c) ? classSet.delete(c) : classSet.add(c)) : (f ? classSet.add(c) : classSet.delete(c))),
      contains: (c) => classSet.has(c),
    }},
    setAttribute: (k, v) => {{ attrs[k] = v; }},
    getAttribute: (k) => attrs[k] || null,
    removeAttribute: (k) => {{ delete attrs[k]; }},
    addEventListener: () => {{}}, removeEventListener: () => {{}},
    querySelector: (sel) => (sel === ".status-text" ? makeEl("status-text") : null),
    querySelectorAll: () => [],
    appendChild: (c) => {{ node.children.push(c); return c; }},
    insertBefore: (c) => {{ node.children.push(c); return c; }},
    replaceChildren: () => {{ node.children = []; }},
    remove: () => {{}}, focus: () => {{}}, closest: () => null, contains: () => false,
    getBoundingClientRect: () => ({{ left: 0, right: 100, top: 0, bottom: 100, width: 100, height: 100 }}),
    showModal: () => {{ node.open = true; }}, close: () => {{ node.open = false; }},
    setCustomValidity: () => {{}}, reportValidity: () => true,
    scrollTop: 0, scrollHeight: 0, clientHeight: 0,
  }};
  return node;
}};
const elMap = new Map();
for (const id of ids) elMap.set(id, makeEl(id));
const store = {{}};
global.localStorage = {{ getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => {{ store[k] = String(v); }}, removeItem: (k) => {{ delete store[k]; }} }};
global.sessionStorage = {{ clear: () => {{}} }};
global.HTMLDialogElement = function() {{}};
global.HTMLDialogElement.prototype = {{}};
let lastReplacedUrl = null;
global.window = {{
  location: {{ href: "http://127.0.0.1:8080/index.html{url_search}", origin: "http://127.0.0.1:8080", protocol: "http:", hostname: "127.0.0.1", port: "8080", pathname: "/index.html", search: "{url_search}", hash: "" }},
  history: {{ replaceState: (_s, _t, u) => {{ lastReplacedUrl = u; }} }},
  matchMedia: () => ({{ matches: false, addEventListener: () => {{}} }}),
  addEventListener: () => {{}},
  setTimeout, clearTimeout, confirm: () => true, devicePixelRatio: 1,
}};
global.document = {{
  documentElement: makeEl("html"), body: makeEl("body"), title: "PA", activeElement: null,
  getElementById: (id) => elMap.get(id) || null,
  querySelector: () => null, querySelectorAll: () => [],
  createElement: (tag) => makeEl("created:" + tag),
  createElementNS: (ns, tag) => makeEl("svg:" + tag),
  addEventListener: () => {{}},
}};
global.fetch = async (url) => {{ {fetch_body} }};
global.navigator = {{ clipboard: {{ writeText: async () => {{}} }} }};
global.URL = URL;
global.URLSearchParams = URLSearchParams;
global.Event = function(t) {{ this.type = t; }};
eval(appJs);
setTimeout(() => {{
  console.log(JSON.stringify({{
    loginHidden: elMap.get("loginScreen").hidden,
    appHidden: elMap.get("app").hidden,
    errorHidden: elMap.get("loginErrorMsg").hidden,
    errorText: elMap.get("loginErrorMsg").textContent,
    lastReplacedUrl,
  }}));
}}, 120);
"""
        proc = subprocess.run(["node", "-e", driver], capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, f"Node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        return json.loads(proc.stdout.strip().splitlines()[-1])

    # 1. HTTP 503 on /auth/providers must fail CLOSED (loginScreen shown, app stays hidden)
    out_503 = _run_case("", 'if (url.includes("/auth/providers")) return { ok: false, status: 503 }; return { ok: true, json: async () => ({ status: "live" }) };')
    assert out_503["loginHidden"] is False
    assert out_503["appHidden"] is True
    assert out_503["errorHidden"] is False
    assert "503" in out_503["errorText"]

    # 2. AbortError timeout on /auth/providers must fail CLOSED
    out_timeout = _run_case("", 'if (url.includes("/auth/providers")) { const e = new Error("Aborted"); e.name = "AbortError"; throw e; } return { ok: true, json: async () => ({ status: "live" }) };')
    assert out_timeout["loginHidden"] is False
    assert out_timeout["appHidden"] is True
    assert "timed out" in out_timeout["errorText"].lower()

    # 3. ?sso_error=... must remain visibly displayed on loginErrorMsg and preserve ?session=
    out_err = _run_case(
        "?session=sess-42&sso_error=Access+denied",
        'if (url.includes("/auth/providers")) return { ok: true, json: async () => ({ sso_enabled: true, providers: [{ id: "github", configured: true }] }) }; '
        'if (url.includes("/auth/session")) return { ok: false, status: 401 }; '
        'return { ok: true, json: async () => ({ status: "live" }) };',
    )
    assert out_err["loginHidden"] is False
    assert out_err["appHidden"] is True
    assert out_err["errorHidden"] is False
    assert "Access denied" in out_err["errorText"]
    assert "session=sess-42" in (out_err["lastReplacedUrl"] or "")
    assert "sso_error" not in (out_err["lastReplacedUrl"] or "")
