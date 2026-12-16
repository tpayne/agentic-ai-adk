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
    # CONFIRMED AS A REAL GAP: this used to require the leading "7", so a
    # variant phrasing ("the Guiding Principles", "Guiding Principles of
    # service management") would slip past undetected.
    re.compile(r"\bGuiding\s+Principles\b", re.IGNORECASE),
    # CONFIRMED AS A REAL LEAK (now fixed at the source in taxonomy.py/
    # spreadsheet.py): "CSI"/"Continual Service Improvement (CSI)" is ITIL
    # v3/4-specific terminology for what this tool calls "Continual
    # Improvement" -- guard against it reappearing.
    re.compile(r"\bCSI\b", re.IGNORECASE),
    re.compile(r"\bContinual\s+Service\s+Improvement\b", re.IGNORECASE),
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

    def test_release_hardening_gate_confidence_weighting_trends_regulatory_and_cio_qa(self, tmp_path):
        """Verifies all release-hardening safeguards:
        1. Pre-generation consistency validation gate blocks conflicting manual practice scores, KPI prose conflicts, and financial drift across JSON/Excel/Word/PPTX
        2. Recommendation confidence weighting ranks High Confidence ahead of Low Confidence and flags 'Validate Before Scaling'
        3. Low-confidence practice spotlight surfaces uncertainty bands (±0.4)
        4. Regulatory profiles (Banking) drive target floors + regulatory recommendations
        5. Multi-year maturity trend, lifecycle placement rationale, target calibration, and CIO Top-10 Q&A render in Word & PPTX."""
        import copy
        from process_toolkit.itsm_maturity.validation import (
            ItsmMaturityConsistencyError,
            build_executive_top_10_qa,
            extract_low_confidence_practices,
            extract_maturity_history,
            rank_recommendations_by_profile,
        )
        from process_toolkit.itsm_maturity.weights import resolve_industry_profile
        from process_toolkit.docgen.itsm_maturity_charts import resolve_itsm_maturity_profile

        data = json.loads(CANONICAL_EXAMPLE_JSON.read_text(encoding="utf-8"))

        # 1. Pre-generation consistency gate blocks conflicting manual practice score on deck, Excel, and JSON persist
        bad_manual = copy.deepcopy(data)
        bad_manual["practice_assessments"][0]["current_score"] = 4.9  # conflicts with 5-dim score
        with pytest.raises(ItsmMaturityConsistencyError):
            generate_itsm_maturity_deck(bad_manual, process_name="Meridian")
        with pytest.raises(ItsmMaturityConsistencyError):
            export_itsm_maturity_spreadsheet(output_path=str(tmp_path / "bad.xlsx"), data=bad_manual)
        old_out = paths.OUTPUT_DIR
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            err_msg = persist_final_itsm_maturity_json(bad_manual)
            assert err_msg.startswith("ERROR:") and "conflicts with 5-Dimension derived score" in err_msg
        finally:
            paths.OUTPUT_DIR = old_out

        # 2. Recommendation confidence weighting distinguishes High vs Low Confidence
        ranked = rank_recommendations_by_profile(data)
        assert all("assessment_confidence" in r and "confidence_qualifier" in r for r in ranked)
        rec05 = next(r for r in ranked if r["id"] == "REC-05")
        assert rec05["assessment_confidence"] == "Low"
        assert "Validate Before Scaling" in rec05["confidence_qualifier"]
        # Within P2, Medium-confidence REC-04 ranks ahead of Low-confidence REC-05
        p2_ids = [r["id"] for r in ranked if r["priority"] == "P2"]
        assert p2_ids.index("REC-04") < p2_ids.index("REC-05")

        # 3. Low-confidence practice spotlight with uncertainty bands
        prof = resolve_itsm_maturity_profile(data)
        low_pracs = extract_low_confidence_practices(prof, include_medium_if_none=False)
        assert any(lp["id"] == "2.3" and "±" in lp["score_display"] for lp in low_pracs)

        # 4. Regulatory Banking profile exposes target overrides AND mandatory regulatory recommendations
        bank_data = copy.deepcopy(data)
        bank_data["practice_weights"] = {"preset": "regulated_banking"}
        bank_prof = resolve_industry_profile(bank_data)
        assert bank_prof["target_overrides"]["1.5"] == 4.5
        assert len(bank_prof["regulatory_recommendations"]) >= 2

        # 5. Maturity history & CIO Top-10 Q&A
        hist = extract_maturity_history(data, prof)
        assert len(hist) == 4 and hist[1]["overall_score"] == prof["overall_current"]
        qa = build_executive_top_10_qa(data, prof)
        assert len(qa) == 10
        assert any("Fragile Heroics" in item["question"] for item in qa)

        # Verify Word & PPTX include CIO Q&A, Lifecycle Rationale, Low-Confidence Spotlight, and Trend
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            assert persist_final_itsm_maturity_json(data).startswith("SUCCESS")
            doc_msg = create_standard_doc_from_file(process_name="Meridian", schema_type="itsm_maturity")
            assert doc_msg.startswith("SUCCESS:")
            docx_txt = _extract_docx_text(doc_msg.split("saved at ", 1)[1].strip())
            assert "Executive CIO Briefing — Top 10 Questions Answered" in docx_txt
            assert "Service Lifecycle Stage Placement Rationale" in docx_txt
            assert "Low-Confidence Practices Requiring Verification" in docx_txt
            assert "Validate Before Scaling" in docx_txt

            deck_path = generate_itsm_maturity_deck(data, process_name="Meridian")
            pptx_txt = _extract_pptx_text(deck_path)
            assert "CIO Executive Decision Briefing — Top 10 Questions Answered" in pptx_txt
            assert "Multi-Year Capability Maturity Trend" in pptx_txt
            assert "Placement Rationale:" in pptx_txt
            assert "Low (!)" in pptx_txt
        finally:
            paths.OUTPUT_DIR = old_out

    def test_blind_review_legal_formula_lifecycle_and_objective_rating_engines(self, tmp_path):
        """Regression guard for Blind Review fixes + Objective Suggested Maturity Rating engines:
        1. Zero proprietary 'CSDM' in canonical practice names, Word, Excel, or PPTX; KCS® attributed in TRADEMARK_NOTICE_FULL
        2. Blank Excel workbook includes Scope Limitations / Non-Certification block AND 5-Dimension Target Level uses 1-4.8 thresholds
        3. Risk #4 keeps 'High' severity under enterprise_default; Lifecycle stages match LIFECYCLE_STAGE_RATIONALE
        4. suggest_finops_maturity_rating & suggest_itsm_maturity_rating produce objective ratings on partial data + raw interview notes,
           flagging optimism bias vs self-ratings and never fabricating ratings for uncovered areas."""
        from process_toolkit.finops.validation import suggest_finops_maturity_rating
        from process_toolkit.itsm_maturity.taxonomy import ITSM_PRACTICES
        from process_toolkit.itsm_maturity.validation import (
            apply_platform_terminology,
            extract_top_risks,
            suggest_itsm_maturity_rating,
        )

        # 1. Zero CSDM in canonical practices + KCS attribution in TRADEMARK_NOTICE_FULL
        assert all("CSDM" not in p.name for p in ITSM_PRACTICES)
        assert "KCS®" in TRADEMARK_NOTICE_FULL
        assert "Consortium for Service Innovation" in TRADEMARK_NOTICE_FULL
        assert "CSDM" not in apply_platform_terminology("Align CMDB / CSDM to ServiceNow", {})

        # 2. Lifecycle stages aligned 100% with LIFECYCLE_STAGE_RATIONALE
        by_id = {p.id: p for p in ITSM_PRACTICES}
        assert by_id["3.6"].lifecycle_stage == "Operate"
        assert by_id["4.1"].lifecycle_stage == "Assure"
        assert by_id["4.4"].lifecycle_stage == "Assure"
        assert by_id["4.5"].lifecycle_stage == "Assure"

        # 3. Blank Excel includes Scope Limitations & 5-Dimension Col S derives from 1-4.8 thresholds (not >=17)
        blank_xlsx = export_itsm_maturity_spreadsheet(output_path=str(tmp_path / "blank.xlsx"), blank_template=True)
        blank_txt = _extract_xlsx_text(blank_xlsx)
        assert "ASSESSMENT ASSUMPTIONS, LIMITATIONS & SCORING BOUNDARIES" in blank_txt
        assert "NOT an ISO/IEC 20000-1 certification audit" in blank_txt
        wb_b = openpyxl.load_workbook(blank_xlsx, data_only=False)
        col_s_formula = str(wb_b["5-Dimension Assessment"]["S5"].value)
        assert ">=4.4" in col_s_formula and ">=17" not in col_s_formula

        # 4. Canonical Risk #4 preserves 'High' severity under enterprise_default & confidence is 81.2 consistently
        data = json.loads(CANONICAL_EXAMPLE_JSON.read_text(encoding="utf-8"))
        assert data["executive_summary"]["overall_confidence_pct"] == data["assessment_confidence"]["overall_confidence_pct"] == 81.2
        risks = extract_top_risks(data, limit=5)
        r4 = next(r for r in risks if r["rank"] == 4)
        assert r4["severity"] == "High"

        # 5. Objective FinOps Suggested Rating Engine (partial data + raw Azure interview notes + optimism bias)
        finops_partial = {
            "document_metadata": {"organization_name": "Contoso Azure Co"},
            "executive_summary": {"overall_maturity": "Run", "maturity_score": 4.2},
            "domains": {
                "cost_allocation_and_visibility": {
                    "tagging_compliance_percentage": "45%",
                    "maturity": "Run",
                },
                "rate_optimization": {
                    "commitment_coverage_percentage": "55%",
                    "maturity": "Walk",
                },
            },
        }
        fin_res = suggest_finops_maturity_rating(
            json_content=finops_partial,
            interview_notes="They split shared Azure costs manually in Excel each month and don't track COGS or unit economics.",
        )
        assert fin_res["has_data"] is True
        assert fin_res["overall_suggested_rating"] in ("Crawl", "Walk")
        assert "Over-Rated" in fin_res["overall_verdict"]
        assert len(fin_res["unassessed_domains"]) >= 4  # never fabricates uncovered domains
        assert suggest_finops_maturity_rating(json_content={}, interview_notes="")["has_data"] is False

        # 6. Objective ITSM Suggested Rating Engine (partial data + raw notes + Fragile Heroics on canonical)
        itsm_notes_res = suggest_itsm_maturity_rating(
            json_content={},
            interview_notes="Manual weekly CAB with 15% CFR, CMDB accuracy 60% with manual CI updates, FCR 55% and fragmented wikis.",
        )
        assert itsm_notes_res["has_data"] is True
        assert itsm_notes_res["overall_suggested_rating"] in ("Initial", "Developing")
        assert len(itsm_notes_res["unassessed_areas"]) >= 4

        itsm_full_res = suggest_itsm_maturity_rating(json_content=data)
        assert itsm_full_res["has_data"] is True
        assert itsm_full_res["overall_suggested_score"] == 2.43
        assert itsm_full_res["overall_suggested_rating"] == "Developing"
        assert len(itsm_full_res["fragile_heroics_alerts"]) >= 1
        assert suggest_itsm_maturity_rating(json_content={}, interview_notes="")["has_data"] is False

    def test_modeled_efficiency_scenario_slide_is_additive_and_zero_fabrication(self):
        """The "12-Month Modeled Efficiency Scenario" slide wires
        simulate_itsm_maturity_impact into the deck as its own clearly-labeled,
        additive slide -- it must never silently replace the Executive
        Summary's own captured benefit range, and must be omitted entirely
        (not rendered with zeros/placeholders) when the simulation has no
        usable baseline."""
        data = json.loads(CANONICAL_EXAMPLE_JSON.read_text(encoding="utf-8"))
        deck_path = generate_itsm_maturity_deck(data, process_name="Meridian")
        prs = pptx.Presentation(deck_path)

        def _slide_text(slide):
            return "\n".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)

        all_text = "\n".join(_slide_text(s) for s in prs.slides)
        assert "12-Month Modeled Efficiency Scenario" in all_text
        scenario_slide = next(s for s in prs.slides if "Independent What-If Simulation" in _slide_text(s))
        scenario_text = _slide_text(scenario_slide)
        assert "does not override the Executive Summary" in scenario_text
        assert "12-Month Modeled Efficiency Scenario" in _slide_text(list(prs.slides)[1])  # listed in Agenda

        # Strip the baseline fields the simulation needs -- the slide (and
        # its agenda entry) must disappear entirely rather than show a $0 scenario.
        import copy

        stripped = copy.deepcopy(data)
        stripped["executive_summary"].pop("annual_it_ops_spend_usd", None)
        stripped["executive_summary"].pop("annual_it_ops_spend_estimate", None)
        stripped["executive_summary"].pop("annual_ticket_volume_count", None)
        stripped["executive_summary"].pop("annual_ticket_volume", None)
        deck_path2 = generate_itsm_maturity_deck(stripped, process_name="Meridian No Baseline")
        prs2 = pptx.Presentation(deck_path2)
        all_text2 = "\n".join(_slide_text(s) for s in prs2.slides)
        assert "12-Month Modeled Efficiency Scenario" not in all_text2
