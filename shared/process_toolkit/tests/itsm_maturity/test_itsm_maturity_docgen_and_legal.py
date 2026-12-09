"""Docgen (Word, PPTX, Charts) and Legal/Trademark Compliance tests for
Vendor-Neutral Enterprise ITSM Maturity Assessments.
"""

import json
import os
import re
from pathlib import Path

import docx
import openpyxl
import pptx
import pytest

from process_toolkit import paths
from process_toolkit.docgen.edge_inference import generate_clean_diagram
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import (
    SUPPORTED_DECK_SCHEMA_TYPES,
    create_executive_deck,
    generate_itsm_maturity_deck,
)
from process_toolkit.itsm_maturity.spreadsheet import export_itsm_maturity_spreadsheet
from process_toolkit.itsm_maturity.taxonomy import TRADEMARK_NOTICE_FOOTER, TRADEMARK_NOTICE_FULL, TRADEMARK_NOTICE_SHORT
from process_toolkit.schema.itsm_maturity_json import persist_final_itsm_maturity_json

REPO_ROOT = Path(__file__).resolve().parents[4]
EXAMPLES_DIR = (
    REPO_ROOT
    / "samples"
    / "GCP"
    / "ProcessEngineering"
    / "examples"
    / "ITSM_Maturity"
)
CANONICAL_EXAMPLE_JSON = EXAMPLES_DIR / "itsm_maturity_data.json"

# Forbidden unauthorized trademark/certification claims and proprietary ITIL(R) 4 headings
FORBIDDEN_TRADEMARK_PATTERNS = (
    re.compile(r"\bITIL\s*v?4\b", re.IGNORECASE),
    re.compile(r"\bOfficial\s+ITIL\b", re.IGNORECASE),
    re.compile(r"\bITIL[-\s]+Compliant\b", re.IGNORECASE),
    re.compile(r"\bITIL[-\s]+Certified\b", re.IGNORECASE),
    re.compile(r"\bAXELOS[-\s]+Certified\b", re.IGNORECASE),
    re.compile(r"\bPeopleCert[-\s]+Certified\b", re.IGNORECASE),
    re.compile(r"\bISO\s*(?:/IEC\s*)?20000(?:-1)?\s+Certified\b", re.IGNORECASE),
    re.compile(r"\bService\s+Value\s+System\b", re.IGNORECASE),
    re.compile(r"\bService\s+Value\s+Chain\b", re.IGNORECASE),
    re.compile(r"\bFour\s+Dimensions\s+of\s+Service\s+Management\b", re.IGNORECASE),
    re.compile(r"\b7\s+Guiding\s+Principles\b", re.IGNORECASE),
)


def _extract_docx_text(path: str) -> str:
    d = docx.Document(path)
    parts = [p.text for p in d.paragraphs]
    for tbl in d.tables:
        for row in tbl.rows:
            parts.extend(c.text for c in row.cells)
    for sec in d.sections:
        parts.extend(p.text for p in sec.header.paragraphs)
        parts.extend(p.text for p in sec.footer.paragraphs)
    return "\n".join(parts)


def _extract_pptx_text(path: str) -> str:
    prs = pptx.Presentation(path)
    parts = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
            if shape.has_table:
                for row in shape.table.rows:
                    parts.extend(c.text for c in row.cells)
    return "\n".join(parts)


def _extract_xlsx_text(path: str) -> str:
    wb = openpyxl.load_workbook(path, data_only=False)
    parts = []
    for ws in wb.worksheets:
        if ws.oddFooter.left.text:
            parts.append(ws.oddFooter.left.text)
        for row in ws.iter_rows(values_only=True):
            for val in row:
                if isinstance(val, str):
                    parts.append(val)
    return "\n".join(parts)


def _assert_trademark_compliant(text: str, label: str) -> None:
    for pat in FORBIDDEN_TRADEMARK_PATTERNS:
        m = pat.search(text)
        assert m is None, f"{label} contains forbidden trademark/proprietary claim: {m.group(0)!r}"
    assert "PeopleCert" in text and "AXELOS" in text, f"{label} missing PeopleCert/AXELOS non-endorsement notice"
    assert "ISO" in text, f"{label} missing ISO trademark/non-endorsement notice"


class TestItsmMaturityDocgenAndLegalCompliance:
    def test_supported_deck_schema_types_and_edge_inference_skip(self):
        assert "itsm_maturity" in SUPPORTED_DECK_SCHEMA_TYPES
        assert "smm" in SUPPORTED_DECK_SCHEMA_TYPES
        skip_msg = generate_clean_diagram(schema_type="itsm_maturity")
        assert skip_msg.startswith("SKIPPED:")

    def test_full_word_pptx_and_xlsx_generation_and_trademark_compliance(self, tmp_path):
        old_out = paths.OUTPUT_DIR
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            data = json.loads(CANONICAL_EXAMPLE_JSON.read_text(encoding="utf-8"))
            assert persist_final_itsm_maturity_json(data).startswith("SUCCESS")

            doc_msg = create_standard_doc_from_file(process_name="Meridian", schema_type="itsm_maturity")
            assert doc_msg.startswith("SUCCESS:"), doc_msg
            docx_path = doc_msg.split("saved at ", 1)[1].strip()
            assert os.path.isfile(docx_path)
            docx_text = _extract_docx_text(docx_path)
            assert "Meridian Global Services Ltd" in docx_text
            _assert_trademark_compliant(docx_text, "Word report")

            deck_path = create_executive_deck(process_name="Meridian", schema_type="itsm_maturity")
            assert deck_path and os.path.isfile(deck_path)
            prs = pptx.Presentation(deck_path)
            assert len(prs.slides) >= 12
            pptx_text = _extract_pptx_text(deck_path)
            assert "Meridian Global Services Ltd" in pptx_text
            _assert_trademark_compliant(pptx_text, "PowerPoint executive deck")
            for idx, slide in enumerate(prs.slides, 1):
                sl_txt = "\n".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)
                _assert_trademark_compliant(sl_txt, f"PowerPoint slide {idx}")

            xlsx_path = export_itsm_maturity_spreadsheet(output_path=str(tmp_path / "wb.xlsx"), data=data)
            assert os.path.isfile(xlsx_path)
            xlsx_text = _extract_xlsx_text(xlsx_path)
            _assert_trademark_compliant(xlsx_text, "Excel workbook")
        finally:
            paths.OUTPUT_DIR = old_out

    def test_trademark_constants_and_committed_example_binaries(self):
        for label, txt in (
            ("TRADEMARK_NOTICE_FULL", TRADEMARK_NOTICE_FULL),
            ("TRADEMARK_NOTICE_FOOTER", TRADEMARK_NOTICE_FOOTER),
            ("TRADEMARK_NOTICE_SHORT", TRADEMARK_NOTICE_SHORT),
        ):
            _assert_trademark_compliant(txt, label)

        _assert_trademark_compliant(_extract_docx_text(str(EXAMPLES_DIR / "itsm_maturity_assessment_report.docx")), "Committed Word report")
        _assert_trademark_compliant(_extract_pptx_text(str(EXAMPLES_DIR / "itsm_maturity_assessment_executive_deck.pptx")), "Committed PowerPoint deck")
        _assert_trademark_compliant(_extract_xlsx_text(str(EXAMPLES_DIR / "itsm_maturity_questionnaire.xlsx")), "Committed Blank Excel workbook")
        _assert_trademark_compliant(_extract_xlsx_text(str(EXAMPLES_DIR / "itsm_maturity_example_populated.xlsx")), "Committed Populated Excel workbook")

    def test_partial_assessment_omits_uncaptured_slides_without_fabrication(self, tmp_path):
        old_out = paths.OUTPUT_DIR
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            partial = {
                "assessment_type": "itsm_maturity",
                "document_metadata": {"organization_name": "Partial Ops Corp"},
                "service_management_domains": {
                    "service_desk_and_experience": {
                        "first_contact_resolution_percentage": "60%",
                        "maturity": "Developing",
                    }
                },
            }
            deck_path = generate_itsm_maturity_deck(partial, process_name="Partial Ops Corp")
            prs = pptx.Presentation(deck_path)
            # Cover, Agenda, Benchmarking, Weighting Model, Practice Breakdown, Domain
            # Eval, Summary -- exactly 7, no fabricated waterfall, 5-dim, gaps, roadmap,
            # or playbook slides. Pinned exactly (not a loose upper bound) so an extra
            # fabricated slide sneaking in for partial data would actually fail this test.
            assert len(prs.slides) == 7
            text = _extract_pptx_text(deck_path)
            assert "Partial Ops Corp" in text
            assert "Operational Efficiency & Cost Avoidance Waterfall" not in text
            _assert_trademark_compliant(text, "Partial PowerPoint deck")
        finally:
            paths.OUTPUT_DIR = old_out

    def test_financial_reconciliation_find05_visibility_and_zero_slide15_truncation(self, tmp_path):
        """Regression guard:
        - Actionable recommendation benefit sums reconcile identically with executive_summary AND waterfall bridge
        - Top 5 Risks slide has zero '...' truncation and includes FIND-01..FIND-05 traceability
        - Critical Gaps slide visibly displays FIND-05 (all 5 findings, not sliced to [:4])
        - Every non-cover slide footer enables word_wrap and fits inside slide width
        - Consistency validator catches both financial drift and broken finding_id references."""
        import copy
        from process_toolkit.docgen.itsm_maturity_charts import compute_operational_efficiency_bridge
        from process_toolkit.itsm_maturity.validation import validate_itsm_maturity_consistency

        data = json.loads(CANONICAL_EXAMPLE_JSON.read_text(encoding="utf-8"))
        res = validate_itsm_maturity_consistency(data)
        assert res["consistent"] is True, res["issues"]

        # Exact 3-way financial reconciliation: recs == executive_summary == waterfall bridge
        recs = data["actionable_recommendations"]
        es = data["executive_summary"]
        assert sum(r["benefit_low_usd"] for r in recs) == es["estimated_annual_savings_usd_min"] == 2_100_000
        assert sum(r["benefit_expected_usd"] for r in recs) == es["estimated_annual_savings_usd_expected"] == 2_750_000
        assert sum(r["benefit_high_usd"] for r in recs) == es["estimated_annual_savings_usd_max"] == 3_400_000

        bridge = compute_operational_efficiency_bridge(data)
        assert bridge is not None
        assert bridge["baseline_m"] == 14.20
        assert bridge["total_savings_m"] == 2.75
        assert bridge["optimized_m"] == 11.45
        assert bridge["realized_pct"] == 19.4
        assert round(sum(v for _, v in bridge["levers"]), 2) == 2.75

        # Negative consistency checks
        bad_fin = copy.deepcopy(data)
        bad_fin["actionable_recommendations"][0]["benefit_expected_usd"] = 999_000
        res_fin = validate_itsm_maturity_consistency(bad_fin)
        assert not res_fin["consistent"]
        assert any("Financial mismatch (Expected)" in i for i in res_fin["issues"])

        bad_fk = copy.deepcopy(data)
        bad_fk["top_risks"][0]["finding_id"] = "FIND-99"
        res_fk = validate_itsm_maturity_consistency(bad_fk)
        assert not res_fk["consistent"]
        assert any("FIND-99" in i for i in res_fk["issues"])

        # PowerPoint visual/layout checks
        old_out = paths.OUTPUT_DIR
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            deck_path = generate_itsm_maturity_deck(data, process_name="Meridian")
            prs = pptx.Presentation(deck_path)
            slide_texts = []
            for sl in prs.slides:
                parts = []
                for sh in sl.shapes:
                    if sh.has_text_frame:
                        parts.append(sh.text_frame.text)
                    if sh.has_table:
                        for row in sh.table.rows:
                            parts.extend(c.text for c in row.cells)
                slide_texts.append("\n".join(parts))

            # Top 5 Risks slide (skip Cover & Agenda): no '...' truncation
            content_slide_texts = slide_texts[2:]
            risk_slides = [t for t in content_slide_texts if "Top 5 Enterprise ITSM Operational Risks" in t]
            assert len(risk_slides) == 1
            assert "..." not in risk_slides[0], f"Slide 15 still truncates text with '...': {risk_slides[0]}"
            assert "FIND-05" in risk_slides[0]

            # Critical Gaps slide: FIND-01..FIND-05 ALL visible!
            gap_slides = [t for t in content_slide_texts if "Critical Operational Gaps & Service Risks" in t]
            assert len(gap_slides) == 1
            for fid in ("FIND-01", "FIND-02", "FIND-03", "FIND-04", "FIND-05"):
                assert fid in gap_slides[0], f"{fid} missing from Critical Operational Gaps slide"

            # Every non-cover slide footer wraps cleanly inside slide width
            for idx_s, sl in enumerate(list(prs.slides)[1:], start=2):
                footer_shapes = [
                    sh for sh in sl.shapes
                    if sh.has_text_frame and "PeopleCert" in sh.text_frame.text
                ]
                assert footer_shapes, f"Slide {idx_s} missing footer"
                fsh = footer_shapes[0]
                assert fsh.text_frame.word_wrap is True
                assert fsh.left + fsh.width <= prs.slide_width
        finally:
            paths.OUTPUT_DIR = old_out
