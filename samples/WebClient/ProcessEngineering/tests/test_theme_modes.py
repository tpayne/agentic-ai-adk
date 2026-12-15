"""Regression tests for automatic and explicit web-client theme modes."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]


def test_theme_selector_defaults_to_system_and_offers_light_and_dark():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    css = (WEBCLIENT_ROOT / "public" / "style.css").read_text(encoding="utf-8")

    assert '<select id="themeSelect"' in html
    assert '<option value="system">Automatic (system setting)</option>' in html
    assert '<option value="light">Light</option>' in html
    assert '<option value="dark">Dark</option>' in html
    assert 'theme: "system"' in app
    assert 'prefers-color-scheme: dark' in css


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_theme_control_applies_explicit_modes_and_returns_invalid_choice_to_system():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    start = app.index("  function applyTheme()")
    end = app.index("  // ---------------------------------------------------------------\n  // Voice output", start)
    theme_code = app[start:end]

    driver = f"""
const root = {{
  attributes: {{}},
  setAttribute(name, value) {{ this.attributes[name] = value; }},
  removeAttribute(name) {{ delete this.attributes[name]; }},
}};
const document = {{ documentElement: root }};
const state = {{ theme: "system" }};
const el = {{
  themeSelect: {{
    value: "",
    addEventListener(event, handler) {{ this.onChange = handler; }},
  }},
}};
let saved;
function saveState(patch) {{ saved = patch; }}
{theme_code}

applyTheme();
if (el.themeSelect.value !== "system" || "data-theme" in root.attributes) {{
  throw new Error("System mode should leave the theme to the browser");
}}
el.themeSelect.value = "light";
el.themeSelect.onChange();
if (root.attributes["data-theme"] !== "light" || saved.theme !== "light") {{
  throw new Error("Light mode was not applied and persisted");
}}
el.themeSelect.value = "dark";
el.themeSelect.onChange();
if (root.attributes["data-theme"] !== "dark" || saved.theme !== "dark") {{
  throw new Error("Dark mode was not applied and persisted");
}}
el.themeSelect.value = "invalid";
el.themeSelect.onChange();
if (state.theme !== "system" || "data-theme" in root.attributes) {{
  throw new Error("Invalid theme selection should fall back to system mode");
}}
"""
    proc = subprocess.run(["node", "-e", driver], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
