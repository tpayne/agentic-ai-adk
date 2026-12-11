"""Runs the web client's trend-report alignment (samples/WebClient/FinanceADK/public/trends.js) under Node; skipped without Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[3] / "WebClient" / "FinanceADK" / "public" / "trends.js"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node not installed")


def align(symbols, n):
    script = (f"import {{ alignReport }} from {json.dumps(JS.as_uri())};\n"
              f"const syms = {json.dumps(symbols)};\n"
              f"const a = alignReport(syms, {n});\n"
              "console.log(JSON.stringify({labels: a.labels, base: a.baseIndex,"
              " values: Object.fromEntries(syms.map(s => [s.symbol, a.valuesFor(s.symbol, 'price')]))}));")
    out = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def rows(*pairs):
    return [{"period": p, "price": v} for p, v in pairs]


def test_union_axis_keeps_other_symbols_periods():
    # BP.L trades on a UK holiday, AAPL on a US one; AAPL also has a newer day than BP.L.
    bp = {"symbol": "BP.L", "rows": rows(("2026-12-01", 1), ("2026-12-02", 2), ("2026-12-03", 3))}
    aapl = {"symbol": "AAPL", "rows": rows(("2026-12-01", 10), ("2026-12-03", 30), ("2026-12-04", 40))}
    a = align([bp, aapl], 4)
    assert a["labels"] == ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    assert a["values"]["AAPL"] == [10, None, 30, 40]          # AAPL's newest period is not dropped
    assert a["values"]["BP.L"] == [1, 2, 3, None]
    assert align([bp, aapl], 2)["labels"] == ["2026-12-03", "2026-12-04"]


def test_common_rebase_index():
    late = {"symbol": "IPO", "rows": rows(("2026-03", 5), ("2026-04", 6))}
    old = {"symbol": "OLD", "rows": rows(("2026-01", 1), ("2026-02", 1), ("2026-03", 1), ("2026-04", 1))}
    a = align([old, late], 4)
    assert a["labels"][a["base"]] == "2026-03"                 # first period where both have a price
