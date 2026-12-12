"""
Runs the web client's Markdown renderer under Node (skipped if Node is not
installed; GitHub's ubuntu runners have it). Guards XSS-safety and the
link/emphasis interaction fixed after review.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MD = Path(__file__).resolve().parents[3] / "WebClient" / "FinanceADK" / "public" / "markdown.js"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node not installed")


def render(*docs: str):
    script = (f"import {{ renderMarkdown }} from {json.dumps(MD.as_uri())};\n"
              f"const docs = {json.dumps(list(docs))};\n"
              "console.log(JSON.stringify(docs.map(renderMarkdown)));")
    out = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_links_are_not_corrupted_by_emphasis():
    a, b, c = render("[a](https://a.com)_", "**[a](https://x.com/**y)", "see [**bold link**](https://e.com)")
    assert '<a href="https://a.com" target="_blank" rel="noopener noreferrer">a</a>_' in a
    assert 'href="https://x.com/**y"' in b
    assert "<strong>bold link</strong></a>" in c


@pytest.mark.parametrize("payload", [
    "<img src=x onerror=alert(1)>",
    "[x](javascript:alert(1))",
    '[x](https://e.com" onmouseover="alert(1))',
    "| a |\n|---|\n| <script>alert(1)</script> |",
    "\u00010\u0001 and \u00000\u0000",
])
def test_no_markup_injection(payload):
    (html,) = render(payload)
    assert "<img" not in html and "<script" not in html
    assert 'href="javascript' not in html and "<a " not in html  # none of these may become a link
    assert 'onmouseover="' not in html and "undefined" not in html


def test_tables_lists_and_code():
    (html,) = render("## T\n\n| Sym | Beta |\n|---|---:|\n| AAPL | 1.20 |\n\n- one\n- `two`\n\n```\nx < y\n```")
    assert "<h3>T</h3>" in html and '<td class="num" style="text-align:right">1.20</td>' in html
    assert "<li><code>two</code></li>" in html and "x &lt; y" in html


def test_table_divider_cells_may_be_a_single_dash():
    # A model's holdings table ended its divider row with "|-|", which GFM allows; it was shown as text.
    md = ("| Symbol | Weight % | Why |\n|:---|---:|-|\n"
          "| **NG.L** | 7.66% | Defensive beta 0.72 |\n| SHEL.L | 7.04% | Low correlation |")
    single, bare = render(md, "| a | b |\n|-|:-:|\n| 1 | 2 |")
    assert single.count("<tr>") == 3 and "<strong>NG.L</strong>" in single and "|-|" not in single
    assert '<th class="num" style="text-align:right">Weight %</th>' in single
    assert '<td class="wrap">Defensive beta 0.72</td>' not in single     # short text: no wrap class
    (long,) = render("| S | Why |\n|---|-|\n| A | " + "a reason that is long enough to need wrapping in the bubble |")
    assert '<td class="wrap">a reason' in long
    assert bare.count("<td") == 2 and 'style="text-align:center"' in bare


def test_a_lone_dash_after_a_pipe_line_is_not_a_table():
    (out,) = render("a | b\n-\nnext")
    assert "<table>" not in out
