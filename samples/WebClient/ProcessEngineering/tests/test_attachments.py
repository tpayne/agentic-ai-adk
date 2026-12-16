"""Regression tests for WebClient attachment file-type support and MIME guessing."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_EXTENSIONS = [
    ".xlsx",
    ".xls",
    ".pptx",
    ".docx",
    ".pdf",
    ".eml",
    ".msg",
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".tsv",
    ".xml",
    ".json",
    ".vsdx",
    ".vsdm",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".tiff",
    ".tif",
]


def test_attach_file_input_accepts_office_email_data_diagram_and_image_formats():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    match = re.search(
        r'<input[^>]*id="attachFileInput"[^>]*accept="([^"]+)"',
        html,
        flags=re.DOTALL,
    )
    assert match is not None, "Could not locate #attachFileInput accept attribute in index.html"
    tokens = {tok.strip().lower() for tok in match.group(1).split(",") if tok.strip()}
    missing = [ext for ext in REQUIRED_EXTENSIONS if ext not in tokens]
    assert not missing, f"#attachFileInput accept is missing extensions: {missing}"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_guess_mime_type_maps_office_email_data_and_ignores_generic_octet_stream():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    start = app.index("  function guessMimeType(file)")
    end = app.index("  function fileToBase64(file)", start)
    guess_code = app[start:end]

    driver = f"""
{guess_code}

const cases = [
  ["budget.xlsx", "", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],
  ["budget.xlsx", "application/octet-stream", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],
  ["legacy.xls", "", "application/vnd.ms-excel"],
  ["deck.pptx", "", "application/vnd.openxmlformats-officedocument.presentationml.presentation"],
  ["deck.pptx", "application/octet-stream", "application/vnd.openxmlformats-officedocument.presentationml.presentation"],
  ["report.docx", "", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
  ["spec.pdf", "", "application/pdf"],
  ["thread.eml", "", "message/rfc822"],
  ["thread.eml", "application/octet-stream", "message/rfc822"],
  ["mail.msg", "", "application/vnd.ms-outlook"],
  ["notes.txt", "", "text/plain"],
  ["readme.md", "", "text/markdown"],
  ["notes.markdown", "", "text/markdown"],
  ["billing.csv", "", "text/csv"],
  ["metrics.tsv", "", "text/tab-separated-values"],
  ["diagram.vsdx", "", "application/vnd.ms-visio.drawing"],
  ["diagram.vsdm", "", "application/vnd.ms-visio.drawing.macroEnabled.12"],
  ["data.json", "", "application/json"],
  ["plan.xml", "", "application/xml"],
  ["scan.tif", "", "image/tiff"],
  ["photo.png", "image/png", "image/png"],
  ["unknown.bin", "", "application/octet-stream"],
];

for (const [name, type, expected] of cases) {{
  const actual = guessMimeType({{ name, type }});
  if (actual !== expected) {{
    throw new Error(`guessMimeType({{name: "${{name}}", type: "${{type}}"}}) = "${{actual}}", expected "${{expected}}"`);
  }}
}}
"""
    proc = subprocess.run(["node", "-e", driver], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
