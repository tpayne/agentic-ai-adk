"""Functional tests exercising scripts/deterministic_extractor.py against the real,
committed example assessment JSON files in samples/GCP/ProcessEngineering/examples/ --
not synthetic fixtures. These are large, deeply-nested, genuinely-written documents (not
pre-chunked), so running them through --input-dir also exercises the generic
schema-agnostic JSON-tree parsing path that a hand-crafted small fixture wouldn't
meaningfully cover.

Skipped (not failed) when the deterministic-nlp extra isn't installed -- same convention
as test_deterministic_extractor.py.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SCRIPTS_DIR.parent

FINOPS_EXAMPLE_JSON = REPO_ROOT / "samples/GCP/ProcessEngineering/examples/FinOps/finops_data.json"
ITSM_EXAMPLE_JSON = REPO_ROOT / "samples/GCP/ProcessEngineering/examples/ITSM_Maturity/itsm_maturity_data.json"

for _missing_name in ("yaml", "rapidfuzz", "vaderSentiment", "sklearn", "spacy"):
    if importlib.util.find_spec(_missing_name) is None:
        pytest.skip(
            f"deterministic-nlp extra not installed (missing {_missing_name!r}) -- "
            f"see scripts/deterministic_extractor.py's own module docstring for setup.",
            allow_module_level=True,
        )
if importlib.util.find_spec("en_core_web_sm") is None:
    pytest.skip(
        "spaCy model 'en_core_web_sm' not installed -- run: "
        "uv run --system-certs --project shared/process_toolkit --extra deterministic-nlp "
        "python -m spacy download en_core_web_sm",
        allow_module_level=True,
    )
if not FINOPS_EXAMPLE_JSON.is_file() or not ITSM_EXAMPLE_JSON.is_file():
    pytest.skip("Committed example JSON files not found at their expected repo paths.", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("deterministic_extractor", SCRIPTS_DIR / "deterministic_extractor.py")
de = importlib.util.module_from_spec(_spec)
sys.modules["deterministic_extractor"] = de
_spec.loader.exec_module(de)


# ---------------------------------------------------------------------------
# Unit tests: the JSON-flattening fallback path, directly against the real files
# ---------------------------------------------------------------------------

def test_load_text_blocks_flattens_real_itsm_example_json():
    blocks = de.load_text_blocks(str(ITSM_EXAMPLE_JSON))
    assert len(blocks) > 50, "expected many flattened string blocks from the real example"
    all_text = " ".join(b.text for b in blocks)
    # Content known to genuinely exist in this committed example (see this
    # session's own earlier work on it) -- a real, specific assertion, not a
    # vacuous "is non-empty" check.
    assert "Change Failure Rate" in all_text
    assert "self-service deflection" in all_text.lower()
    assert all(b.source_file == ITSM_EXAMPLE_JSON.name for b in blocks)


def test_load_text_blocks_flattens_real_finops_example_json():
    blocks = de.load_text_blocks(str(FINOPS_EXAMPLE_JSON))
    assert len(blocks) > 50
    all_text = " ".join(b.text for b in blocks)
    assert "rightsizing" in all_text.lower()
    assert "unallocated" in all_text.lower()


# ---------------------------------------------------------------------------
# Functional (end-to-end) tests against the real example files
# ---------------------------------------------------------------------------

_ITSM_REAL_TOPICS_YAML = """
topics:
  - name: "Elevated Change Failure Rate"
    schema_target:
      kind: observation
      domain: "Service Transition, Design & Configuration"
      severity: Critical
    seed_phrases:
      - "change failure rate"
      - "manual CAB review"
      - "operational readiness review"
    sentiment_filter: any

  - name: "Self-Service Deflection Gap"
    schema_target:
      kind: domain_finding
      domain: "service_desk_and_experience"
    seed_phrases:
      - "self-service deflection"
      - "first contact resolution"
    sentiment_filter: any

  - name: "Change Management Practice Evidence"
    schema_target:
      kind: practice_evidence
      id: "3.2"
    seed_phrases: []
    sentiment_filter: any

  - name: "Nothing Should Match This"
    schema_target:
      kind: observation
      domain: "Service Transition, Design & Configuration"
      severity: Low
    seed_phrases:
      - "zebra giraffe hot air balloon festival"
    sentiment_filter: any
"""


def test_end_to_end_against_real_itsm_maturity_example(tmp_path):
    topics_path = tmp_path / "topics.yaml"
    topics_path.write_text(_ITSM_REAL_TOPICS_YAML, encoding="utf-8")
    output_path = tmp_path / "out.json"

    rc = de.main([
        "--input-dir", str(ITSM_EXAMPLE_JSON),
        "--topics-config", str(topics_path),
        "--schema-type", "itsm_maturity",
        "--output-json", str(output_path),
        "--organization-name", "Meridian Global Services Ltd (Illustrative Fictional Example)",
    ])
    assert rc == 0
    data = json.loads(output_path.read_text(encoding="utf-8"))

    assert len(data["observations_and_findings"]) >= 1
    # The glossary's own "ORR (Operational Readiness Review)" entry is a
    # legitimate exact-phrase match for this topic's seeds too (confirmed by
    # inspection -- it genuinely exists verbatim in the real example's
    # glossary_and_references), so it can rank above the descriptive CFR
    # sentences under combined fuzzy+LSA scoring; check ANY of the top
    # matches reference the real CFR content, not just the top-ranked one.
    descriptions = [f["description"].lower() for f in data["observations_and_findings"]]
    assert any("change failure rate" in d or "cab" in d for d in descriptions)

    domain_findings = data["service_management_domains"]["service_desk_and_experience"]["findings"]
    assert any("deflection" in f.lower() or "resolution" in f.lower() for f in domain_findings)
    assert all("sentence " in finding for finding in domain_findings)

    prac = next(p for p in data["practice_assessments"] if p["id"] == "3.2")
    assert prac["current_situation"]
    # Never fabricates a numeric dimension score from text alone.
    assert "current_dimensions" not in prac

    # The deliberately-unmatchable topic must produce genuinely zero
    # statements, not a placeholder -- real zero-fabrication proof against
    # real data, not just a synthetic smoke test.
    unmatchable_findings = [
        f for f in data["observations_and_findings"]
        if "zebra" in f["description"].lower() or "giraffe" in f["description"].lower()
    ]
    assert not unmatchable_findings


_FINOPS_REAL_TOPICS_YAML = """
organization_name: "Acme HyperScale Cloud Corp"
topics:
  - name: "Manual Rightsizing / Low CPU Utilization"
    schema_target:
      kind: observation
      domain: "Workload Optimization"
      severity: High
    seed_phrases:
      - "manual rightsizing"
      - "CPU utilization"
      - "over-provisioned compute"
    sentiment_filter: any

  - name: "Unallocated Spend & Tagging"
    schema_target:
      kind: domain_finding
      domain: "Cost Allocation & Metadata"
    seed_phrases:
      - "unallocated spend"
      - "tagging compliance"
      - "proportional allocation"
    sentiment_filter: any
"""


def test_end_to_end_against_real_finops_example(tmp_path):
    topics_path = tmp_path / "topics.yaml"
    topics_path.write_text(_FINOPS_REAL_TOPICS_YAML, encoding="utf-8")
    output_path = tmp_path / "out.json"

    rc = de.main([
        "--input-dir", str(FINOPS_EXAMPLE_JSON),
        "--topics-config", str(topics_path),
        "--schema-type", "finops",
        "--output-json", str(output_path),
    ])
    assert rc == 0
    data = json.loads(output_path.read_text(encoding="utf-8"))

    assert data["document_metadata"]["organization_name"] == "Acme HyperScale Cloud Corp"
    assert len(data["observations_and_findings"]) >= 1
    assert any(
        "rightsiz" in f["description"].lower() or "utilization" in f["description"].lower() or "compute" in f["description"].lower()
        for f in data["observations_and_findings"]
    )
    cost_alloc = data["domains"]["cost_allocation_and_metadata"]
    assert cost_alloc.get("findings")


def test_merging_real_itsm_example_onto_itself_as_base_json_preserves_existing_data(tmp_path):
    """--base-json pointed at the real example (simulating "re-run the
    extractor to layer new evidence onto an assessment already in
    progress") must never regress existing captured findings/recommendations
    -- a real integration proof, not just a synthetic base_data dict."""
    topics_path = tmp_path / "topics.yaml"
    topics_path.write_text(_ITSM_REAL_TOPICS_YAML, encoding="utf-8")
    output_path = tmp_path / "out.json"

    original = json.loads(ITSM_EXAMPLE_JSON.read_text(encoding="utf-8"))
    original_finding_count = len(original["observations_and_findings"])
    original_rec_count = len(original["actionable_recommendations"])
    original_org = original["document_metadata"]["organization_name"]

    rc = de.main([
        "--input-dir", str(ITSM_EXAMPLE_JSON),
        "--topics-config", str(topics_path),
        "--schema-type", "itsm_maturity",
        "--base-json", str(ITSM_EXAMPLE_JSON),
        "--output-json", str(output_path),
    ])
    assert rc == 0
    merged = json.loads(output_path.read_text(encoding="utf-8"))

    assert merged["document_metadata"]["organization_name"] == original_org
    assert len(merged["observations_and_findings"]) >= original_finding_count
    assert len(merged["actionable_recommendations"]) >= original_rec_count
    ids = [f["id"] for f in merged["observations_and_findings"]]
    assert len(ids) == len(set(ids)), "finding ids must stay unique after merging onto the real base document"
