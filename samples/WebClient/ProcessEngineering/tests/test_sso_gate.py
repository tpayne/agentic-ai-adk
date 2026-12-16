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
    style: {{}},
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
