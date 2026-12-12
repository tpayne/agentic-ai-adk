"""Chat-box helpers in the web client (samples/WebClient/FinanceADK/public/composer.js) under Node:
sent-message history (Up / Down) and predictive text. Skipped without Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[3] / "WebClient" / "FinanceADK" / "public" / "composer.js"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node not installed")


def run(body):
    script = (f"import {{ SentHistory, predict, shortName }} from {json.dumps(JS.as_uri())};\n"
              f"const out = (() => {{ {body} }})();\nconsole.log(JSON.stringify(out));")
    p = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_history_navigation_keeps_the_draft():
    out = run("""
      const h = new SentHistory(["first", "second"]);
      const seq = [h.up("my draft"), h.up("x"), h.up("x"), h.down(), h.down(), h.down()];
      return seq;""")
    # newest first going up; null at the oldest; down returns to the draft, then null
    assert out == ["second", "first", None, "second", "my draft", None]


def test_history_dedupes_caps_and_resets():
    out = run("""
      const h = new SentHistory([], 3);
      ["a", "b", "a", "c", "d", "  "].forEach((t) => h.add(t));
      const entries = [...h.entries];
      h.up(""); const browsing = h.browsing; h.add("e");
      return {entries, browsing, after: h.browsing, next: h.up("")};""")
    assert out["entries"] == ["a", "c", "d"]       # repeat moved to the end, blank ignored, capped at 3
    assert out["browsing"] is True and out["after"] is False and out["next"] == "e"


def test_empty_history_does_nothing():
    assert run('const h = new SentHistory(); return [h.up("draft"), h.down()];') == [None, None]


def test_sentence_prediction_prefers_your_own_history():
    out = run("""
      const opts = {history: ["What is the beta of TSLA vs the S&P 500?"], samples: ["What can you do?"]};
      return [predict("what is the b", opts), predict("What c", opts), predict("Recommend a lo", opts), predict("Wh", opts)];""")
    assert out[0] == "eta of TSLA vs the S&P 500?"          # history beats the built-in starter
    assert out[1] == "an you do?"                          # sample prompt
    assert out[2] == "w-risk portfolio from the FTSE 100"  # built-in starter
    assert out[3] == ""                                    # sentences need 3+ characters


def test_word_and_term_prediction():
    out = run("""
      const opts = {vocabulary: ["Coca-Cola HBC", "Coca-Cola"]};
      return [predict("Show the Shar", opts), predict("price of Coca", opts), predict("use Bollinger B", opts),
              predict("Tell me about x", opts), predict("ratio ", opts), predict("line one\\nline two", opts)];""")
    assert out[0] == "pe ratio"
    assert out[1] == "-Cola"                               # learnt names, shortest (most general) first
    assert out[2] == "ands"                                # multi-word terms match on the last words
    assert out[3] == "" and out[4] == "" and out[5] == ""  # 1 letter, trailing space, multi-line


def test_short_company_names():
    out = run('return ["Coca-Cola Company (The)", "Apple Inc.", "Barclays PLC", "BP", "Microsoft Corporation"].map(shortName);')
    assert out == ["Coca-Cola", "Apple", "Barclays", "BP", "Microsoft"]
