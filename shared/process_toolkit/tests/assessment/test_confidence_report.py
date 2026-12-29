"""Tests for Assessment Confidence, Assumptions & Evidence Gaps across FinOps,
ITSM Maturity, C2M2 v2.1, and NIST CSF 2.0 (engine, DOCX, PPTX, saved session)."""

from __future__ import annotations

import glob
import json
import os
import shutil
from pathlib import Path

import docx
import pptx
from pptx.enum.text import PP_ALIGN
import pytest

from process_toolkit.assessment.confidence_report import (
    build_assessment_confidence_profile,
    get_saved_assessment_confidence_report,
    resolve_assessment_schema_type,
)
from process_toolkit.docgen.finops_sections import lint_finops_docx
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import (
    _EMU_PER_PT,
    _count_wrapped_lines,
    _estimate_shape_text_height_pt,
    _split_sentences,
    _summarize_for_slide,
    create_executive_deck,
)
from process_toolkit.docgen.structure import lint_standard_docx


REPO_ROOT = Path(__file__).resolve().parents[4]
EXAMPLES_DIR = REPO_ROOT / "samples/GCP/ProcessEngineering/examples"

EXAMPLES = {
    "finops": ("finops_data.json", EXAMPLES_DIR / "FinOps/finops_data.json"),
    "itsm_maturity": ("itsm_maturity_data.json", EXAMPLES_DIR / "ITSM_Maturity/itsm_maturity_data.json"),
    "c2m2": ("c2m2_data.json", EXAMPLES_DIR / "C2M2/c2m2_data.json"),
    "nist_csf": ("nist_csf_data.json", EXAMPLES_DIR / "NIST_CSF/nist_csf_data.json"),
}


def test_schema_alias_resolution():
    assert resolve_assessment_schema_type("finops") == "finops"
    assert resolve_assessment_schema_type("finops_assessment") == "finops"
    assert resolve_assessment_schema_type("smm") == "itsm_maturity"
    assert resolve_assessment_schema_type("itsm_assessment") == "itsm_maturity"
    assert resolve_assessment_schema_type("c2m2_maturity") == "c2m2"
    assert resolve_assessment_schema_type("cyber_c2m2") == "c2m2"
    assert resolve_assessment_schema_type("nist_csf_2_0") == "nist_csf"
    assert resolve_assessment_schema_type("nist_csf_maturity") == "nist_csf"
    assert resolve_assessment_schema_type("csf_2") == "nist_csf"
    assert resolve_assessment_schema_type("csf") == "nist_csf"
    assert resolve_assessment_schema_type("process") is None


@pytest.mark.parametrize("kind", list(EXAMPLES))
def test_confidence_profile_invariants_on_examples(kind: str):
    _, path = EXAMPLES[kind]
    data = json.loads(path.read_text(encoding="utf-8"))
    report = build_assessment_confidence_profile(kind, data)

    cur = report["current_confidence"]
    proj = report["projected_confidence"]
    gaps = report["confidence_gaps"]
    assumptions = report["assumptions"]

    assert cur["pct"] > 0
    assert cur["label"] in ("High", "Medium", "Low", "Assumed")
    assert cur["assessed_items_count"] > 0
    assert cur["rationale"], f"{kind} should explain why this confidence level applies"
    assert assumptions, f"{kind} should list assumptions made during assessment"
    assert proj["pct"] >= cur["pct"]
    assert proj["pct"] <= 100.0
    assert proj["summary"]
    assert report["markdown_summary"]

    if gaps:
        assert len(gaps) <= 5
        total_gain = sum(g["confidence_gain_pct"] for g in gaps)
        assert total_gain == proj["delta_pct"]
        assert cur["pct"] + total_gain == proj["pct"]
        prev = cur["pct"]
        for g in gaps:
            assert g["id"].startswith("CG-")
            assert g["area"] and g["gap"] and g["action_to_close"]
            assert g["resulting_confidence_pct"] >= prev
            prev = g["resulting_confidence_pct"]
        assert gaps[-1]["resulting_confidence_pct"] == proj["pct"]


def test_confidence_profile_dict_custom_assumptions_and_priority_retention():
    finops = json.loads(EXAMPLES["finops"][1].read_text(encoding="utf-8"))
    finops["assumptions_and_limitations"] = [
        {"category": "Cloud Scope", "assumption": "Azure subscriptions excluded pending Q3 onboarding.", "impact": "Covers AWS and GCP only."},
        {"text": "CUR exports cover trailing 90 days."},
    ]
    finops["guided_interview_state"] = {
        "unknown_steps": ["Licensing & SaaS", "Sustainability"],
    }
    report = build_assessment_confidence_profile("finops", finops)
    assumptions = report["assumptions"]
    assert any("Azure subscriptions excluded" in a["assumption"] for a in assumptions)
    assert any("CUR exports cover trailing 90 days." in a["assumption"] for a in assumptions)
    # No raw dict reprs leaked into assumption text
    assert all("{" not in a["assumption"] for a in assumptions)
    # Run-specific deferred topics retained ahead of generic defaults
    assert any("Not known" in a["assumption"] for a in assumptions)
    assert len(report["confidence_gaps"]) <= 5
    if report["confidence_gaps"]:
        assert (
            report["current_confidence"]["pct"]
            + sum(g["confidence_gain_pct"] for g in report["confidence_gaps"])
            == report["projected_confidence"]["pct"]
        )


def test_confidence_profile_100_pct_partial_scope_and_low_override_edge_cases():
    from process_toolkit.assessment.confidence_report import _allocate_gap_uplifts

    # Edge case 1: 100% verified partial scope -> projected stays 100%, delta 0, scope gap has 0 gain
    partial_verified = {
        "document_metadata": {"organization_name": "Scoped Corp"},
        "executive_summary": {"overall_maturity": "Run", "annual_cloud_spend_usd": 5000000},
        "capabilities": [
            {
                "name": "Data Ingestion",
                "domain": "Understand Cloud Usage & Cost",
                "maturity_level": "Run",
                "confidence": "High",
                "evidence": "Automated CUR pipeline verified.",
            }
        ],
    }
    r_100 = build_assessment_confidence_profile("finops", partial_verified)
    assert r_100["current_confidence"]["pct"] == 100.0
    assert r_100["projected_confidence"]["pct"] == 100.0
    assert r_100["projected_confidence"]["delta_pct"] == 0.0
    assert all(g["confidence_gain_pct"] == 0.0 for g in r_100["confidence_gaps"])

    # Edge case 2: <80% confidence with zero natural gaps still emits a verification gap raising confidence
    gaps_60, cur_60, proj_60 = _allocate_gap_uplifts(60.0, [], "finops")
    assert cur_60 == 60
    assert proj_60 > 60
    assert len(gaps_60) == 1
    assert cur_60 + sum(g["confidence_gain_pct"] for g in gaps_60) == proj_60


def test_slide_sentence_summary_handles_abbreviations_without_ellipses():
    # Abbreviations, decimals, versions, numbered prefixes, and parentheticals must never split mid-sentence
    cases = [
        ("The U.S. government requires continuous monitoring across critical systems. Follow up quarterly.", 80, "The U.S. government requires continuous monitoring across critical systems."),
        ("Validate controls across key platforms (e.g. AWS, GCP, Azure) before Phase 2.", 50, "Validate controls across key platforms before Phase 2."),
        ("Validate controls across key platforms (e.g. AWS, GCP, Azure) before Phase 2.", 60, "Validate controls across key platforms (e.g. AWS, GCP, Azure) before Phase 2."),
        ("Collect logs from core tools, e.g. Splunk and Sentinel, for 90 days.", 60, "Collect logs from core tools, e.g. Splunk and Sentinel, for 90 days."),
        ("Enforce least privilege, i.e. zero standing admin access, on Tier-0.", 60, "Enforce least privilege, i.e. zero standing admin access, on Tier-0."),
        ("Meridian Global Services Ltd. operates 24/7 global service desks.", 60, "Meridian Global Services Ltd. operates 24/7 global service desks."),
        ("Compare current vs. target maturity across all domains.", 50, "Compare current vs. target maturity across all domains."),
        ("1. Deploy automated cloud asset discovery across production accounts.", 55, "1. Deploy automated cloud asset discovery across production accounts."),
    ]
    for raw, limit, expected in cases:
        res = _summarize_for_slide(raw, max_chars=limit)
        assert "..." not in res and "…" not in res
        assert res == expected, f"Unexpected summary for {raw!r}: got {res!r}"
    assert len(_split_sentences("U.S. DOE C2M2 v2.1 score is 2.4. Target is 3.0.")) == 2


def test_saved_assessment_confidence_report_corrupted_json(tmp_path):
    (tmp_path / "finops_data.json").write_text("{not valid json", encoding="utf-8")
    res = get_saved_assessment_confidence_report("finops")
    assert res["status"] == "error"
    assert "corrupt" in res["error"].lower() or "could not" in res["error"].lower() or "invalid" in res["error"].lower()


@pytest.mark.parametrize("kind", list(EXAMPLES))
def test_confidence_profile_handles_minimal_unverified_draft(kind: str):
    draft = {
        "document_metadata": {"organization_name": "Acme Draft Co"},
        "executive_summary": {"overall_maturity": "Developing", "assumptions": ["Initial discovery interview only."]},
    }
    report = build_assessment_confidence_profile(kind, draft)
    cur = report["current_confidence"]
    proj = report["projected_confidence"]
    gaps = report["confidence_gaps"]

    assert report["has_explicit_evidence"] is False
    assert cur["pct"] <= 35.0
    assert cur["label"] in ("Low", "Assumed")
    assert any("Initial discovery interview only." in a["assumption"] for a in report["assumptions"])
    assert len(gaps) >= 1
    assert proj["pct"] > cur["pct"]
    assert proj["label"] in ("High", "Medium")


def test_saved_assessment_confidence_report_session_roundtrip(tmp_path):
    missing = get_saved_assessment_confidence_report("finops")
    assert missing["status"] == "not_found"

    shutil.copy2(EXAMPLES["finops"][1], tmp_path / "finops_data.json")
    found = get_saved_assessment_confidence_report("finops")
    assert found["status"] == "ok"
    assert found["schema_type"] == "finops"
    assert found["current_confidence"]["pct"] == pytest.approx(82.0, abs=0.5)
    assert found["projected_confidence"]["pct"] > found["current_confidence"]["pct"]


@pytest.mark.parametrize("kind", list(EXAMPLES))
def test_docx_and_pptx_include_confidence_assumptions_and_gaps(kind: str, tmp_path):
    fname, ex_path = EXAMPLES[kind]
    shutil.copy2(ex_path, tmp_path / fname)

    create_standard_doc_from_file(process_name=f"Test_{kind}", schema_type=kind)
    pptx_path = create_executive_deck(process_name=f"Test_{kind}", schema_type=kind)

    docx_files = sorted(glob.glob(str(tmp_path / "*.docx")))
    assert docx_files, f"No DOCX generated for {kind}"
    docx_path = docx_files[0]

    d = docx.Document(docx_path)
    para_text = "\n".join(p.text for p in d.paragraphs)
    table_text = "\n".join(c.text for t in d.tables for r in t.rows for c in r.cells)

    assert "Assessment Confidence, Assumptions & Evidence Gaps" in para_text
    assert "Assumption Made" in table_text
    assert "Action to Close Gap" in table_text
    assert "Resulting Confidence" in table_text

    issues = lint_finops_docx(docx_path) if kind == "finops" else lint_standard_docx(docx_path, require_numbered_h2=True)
    assert issues == [], f"{kind} DOCX lint issues: {issues}"

    prs = pptx.Presentation(pptx_path)
    slide_texts = ["\n".join(sh.text for sh in s.shapes if sh.has_text_frame) for s in prs.slides]
    assert "Assessment Confidence, Assumptions & Evidence Gaps" in slide_texts[1]
    matching_slides = [
        idx for idx, txt in enumerate(slide_texts)
        if "Assessment Confidence, Assumptions & Evidence Gaps" in txt and "WHY THIS CONFIDENCE LEVEL" in txt
    ]
    assert len(matching_slides) == 1
    slide = prs.slides[matching_slides[0]]
    all_slide_text = slide_texts[matching_slides[0]] + "\n" + "\n".join(
        cell.text for sh in slide.shapes if sh.has_table for row in sh.table.rows for cell in row.cells
    )
    assert "KEY ASSUMPTIONS MADE" in all_slide_text
    assert "Resulting" in all_slide_text
    assert slide.has_notes_slide and "Current Confidence:" in slide.notes_slide.notes_text_frame.text

    # Visual layout, zero-ellipsis & overflow checks across the entire deck and confidence slide
    import re as _re
    for s_idx, sl in enumerate(prs.slides, 1):
        for sh in sl.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                assert "..." not in sh.text_frame.text, f"{kind} slide {s_idx} has '...' truncation: {sh.text_frame.text[:100]!r}"
                assert "…" not in sh.text_frame.text, f"{kind} slide {s_idx} has '…' truncation: {sh.text_frame.text[:100]!r}"
                assert not _re.search(r"\+\d+ more area", sh.text_frame.text), f"{kind} slide {s_idx} mangled prose: {sh.text_frame.text[:100]!r}"
            if sh.has_table:
                for row in sh.table.rows:
                    for cell in row.cells:
                        assert "..." not in cell.text, f"{kind} slide {s_idx} table has '...' truncation: {cell.text[:100]!r}"
                        assert "…" not in cell.text, f"{kind} slide {s_idx} table has '…' truncation: {cell.text[:100]!r}"
                        assert not _re.search(r"\+\d+ more area", cell.text), f"{kind} slide {s_idx} table mangled prose: {cell.text[:100]!r}"

    table_shape = None
    banner_shape = None
    for sh in slide.shapes:
        if sh.has_table:
            table_shape = sh
            row_sum = sum(r.height for r in sh.table.rows)
            assert row_sum <= sh.height * 1.05, f"{kind} confidence table rows overflow shape height"
            # Also verify estimated wrapped cell text height fits inside table height and stays legible (>= 7.0pt)
            col_w = [max(24.0, (c.width / _EMU_PER_PT) - 10.0) for c in sh.table.columns]
            est_tbl_h = 0.0
            for r_i, row in enumerate(sh.table.rows):
                max_rh = 0.0
                for c_i, cell in enumerate(row.cells):
                    p = cell.text_frame.paragraphs[0]
                    pt = (p.font.size / _EMU_PER_PT) if p.font.size else 8.0
                    if r_i > 0:
                        assert pt >= 7.0, f"{kind} confidence table body font too small: {pt:.1f}pt"
                    lines = _count_wrapped_lines(cell.text, col_w[c_i], pt, bool(p.font.bold))
                    max_rh = max(max_rh, lines * pt * 1.28 + (8.0 if r_i == 0 else 7.0))
                est_tbl_h += max_rh
            assert est_tbl_h <= (sh.height / _EMU_PER_PT) * 1.0, (
                f"{kind} confidence table wrapped height ({est_tbl_h:.1f}pt) exceeds shape ({sh.height / _EMU_PER_PT:.1f}pt)"
            )
        elif sh.has_text_frame and sh.text_frame.text.strip():
            est_h, avail_h = _estimate_shape_text_height_pt(sh, scale=1.0)
            if avail_h > 0:
                assert est_h <= avail_h * 1.08, f"{kind} shape text overflows ({est_h:.1f}pt > {avail_h:.1f}pt): {sh.text[:50]!r}"
            if "WHY THIS CONFIDENCE LEVEL" in sh.text:
                for p in sh.text_frame.paragraphs:
                    if p.text.strip():
                        assert p.alignment == PP_ALIGN.LEFT, f"{kind} left_card paragraph not left-aligned: {p.text!r}"
            if "CONFIDENCE UPLIFT" in sh.text or "EVIDENCE CONFIDENCE" in sh.text or "SCOPE & MAINTENANCE" in sh.text:
                banner_shape = sh
    assert table_shape is not None
    assert banner_shape is not None
    assert table_shape.top + table_shape.height <= banner_shape.top + 45720  # <= 0.05 in tolerance
