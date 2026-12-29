"""Tests for ITSM Maturity partial-data generation, missing-item filtering,
explicit scope exclusion, and critical-data validation across Excel, Word,
Charts, and PowerPoint.

Mirrors `shared/process_toolkit/tests/finops/test_partial_generation.py`:
1. Missing critical data (no organization_name or no captured assessment sections)
   raises `ItsmMaturityMissingCriticalDataError` across all three generators.
2. Partial single-domain payloads produce lean Excel, Word, Chart, and PowerPoint
   outputs containing ONLY captured domains, practices, tabs, rows, charts, and
   slides — with ZERO fabricated defaults, ZERO "Not Assessed" placeholders, and
   ZERO uncaptured evidence/confidence filler.
3. Explicit filtering via `prune_uncovered_itsm_maturity_areas` and
   `update_itsm_maturity_assessment` (both structured args and natural language
   like "exclude CMDB and SIAM and filter out uncovered areas") cleanly removes
   excluded/uncovered areas across JSON, Excel, Word, Charts, and PowerPoint.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import docx
import openpyxl
import pytest
from pptx import Presentation

from process_toolkit import paths
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.itsm_maturity_charts import generate_itsm_maturity_chart_bundle
from process_toolkit.docgen.presentation import generate_itsm_maturity_deck
from process_toolkit.itsm_maturity.spreadsheet import export_itsm_maturity_spreadsheet
from process_toolkit.itsm_maturity.update import update_itsm_maturity_assessment
from process_toolkit.itsm_maturity.validation import (
    ItsmMaturityMissingCriticalDataError,
    compute_assessment_confidence,
    extract_top_risks,
    prune_uncovered_itsm_maturity_areas,
)
from process_toolkit.schema.itsm_maturity_json import (
    load_itsm_maturity_template,
    persist_final_itsm_maturity_json,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
CANONICAL_EXAMPLE_JSON = (
    REPO_ROOT
    / "samples"
    / "GCP"
    / "ProcessEngineering"
    / "examples"
    / "ITSM_Maturity"
    / "itsm_maturity_data.json"
)


def _load_canonical() -> Dict[str, Any]:
    return json.loads(CANONICAL_EXAMPLE_JSON.read_text(encoding="utf-8"))


# Minimal partial payload: ONLY organization name + Change & Release domain (no exec summary,
# no 5-Dimension, no findings, no recommendations, no stakeholder interviews, no evidence metadata).
SINGLE_DOMAIN_PARTIAL_DATA: Dict[str, Any] = {
    "schema_version": "2.0.0",
    "assessment_type": "itsm_maturity",
    "document_metadata": {
        "organization_name": "Northstar Retail Systems",
        "title": "Targeted Change & Release Assessment",
    },
    "service_management_domains": {
        "change_and_release": {
            "maturity": "Developing",
            "change_failure_rate_percentage": "14.5%",
            "cab_risk_governance_model": "Weekly manual CAB for all changes",
        }
    },
}


# ---------------------------------------------------------------------------
# 1. Critical-data validation across Excel, Word, and PowerPoint
# ---------------------------------------------------------------------------


def test_empty_template_blocked_across_all_generators(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    empty = load_itsm_maturity_template()

    with pytest.raises(ItsmMaturityMissingCriticalDataError) as exc_xlsx:
        export_itsm_maturity_spreadsheet(
            output_path=str(tmp_path / "blocked.xlsx"),
            data=empty,
            blank_template=False,
        )
    assert "organization name" in str(exc_xlsx.value).lower()

    with pytest.raises(ItsmMaturityMissingCriticalDataError) as exc_pptx:
        generate_itsm_maturity_deck(data=empty, process_name="Blocked")
    assert "organization name" in str(exc_pptx.value).lower()

    (tmp_path / "itsm_maturity_data.json").write_text(json.dumps(empty), encoding="utf-8")
    res = create_standard_doc_from_file(process_name="Blocked", schema_type="itsm_maturity")
    assert res.startswith("ERROR:")
    assert "organization name" in res.lower()


def test_org_only_without_assessment_sections_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    org_only = {"document_metadata": {"organization_name": "Orphan Org"}}

    with pytest.raises(ItsmMaturityMissingCriticalDataError) as exc_xlsx:
        export_itsm_maturity_spreadsheet(
            output_path=str(tmp_path / "org_only.xlsx"),
            data=org_only,
            blank_template=False,
        )
    assert "at least one captured assessment section" in str(exc_xlsx.value).lower()

    with pytest.raises(ItsmMaturityMissingCriticalDataError):
        generate_itsm_maturity_deck(data=org_only, process_name="Orphan Org")


# ---------------------------------------------------------------------------
# 2. Single-domain partial generation (mirrors FinOps partial-data behavior)
# ---------------------------------------------------------------------------


def test_partial_excel_omits_uncovered_tabs_rows_and_fabricated_confidence(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    out_xlsx = str(tmp_path / "partial_itsm.xlsx")
    export_itsm_maturity_spreadsheet(output_path=out_xlsx, data=SINGLE_DOMAIN_PARTIAL_DATA, blank_template=False)

    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    # Only captured domain tab + Cover Page + Scorecard + Weights + Visual Analytics (NO Instructions,
    # NO Strategy & Governance, NO Service Ops & Response, NO Assurance & Resilience, NO 5-Dim, NO Interviews)
    assert wb.sheetnames == [
        "Cover Page",
        "Overview & Scope",
        "Transition, Change & CMDB",
        "Maturity Scorecard & Grading",
        "Practice Weights & Config",
        "Visual Analytics & Results",
    ]

    # Transition, Change & CMDB tab should have ONLY the 2 captured rows (CFR + Change Approval Governance)
    ws_tc = wb["Transition, Change & CMDB"]
    captured_ids = [
        ws_tc.cell(row=r, column=1).value
        for r in range(5, ws_tc.max_row + 1)
        if str(ws_tc.cell(row=r, column=1).value or "").startswith("TC-")
    ]
    assert len(captured_ids) == 2

    # Uncaptured Evidence, Evidence Quality, and Data Confidence MUST remain blank (zero fabrication!)
    for r in range(5, 5 + len(captured_ids)):
        assert (ws_tc.cell(row=r, column=11).value or "") == ""
        assert (ws_tc.cell(row=r, column=12).value or "") == ""
        assert (ws_tc.cell(row=r, column=13).value or "") == ""

    # Scorecard should have ONLY 1 active area row (SMM-004 Change & Release) + COMPOSITE on row 11
    ws_sc = wb["Maturity Scorecard & Grading"]
    assert ws_sc["A10"].value == "SMM-004"
    assert ws_sc["A11"].value == "COMPOSITE"

    # Practice Weights & Config should be filtered ONLY to covered Change & Release practices (3.1, 3.2, 3.3)
    ws_pw = wb["Practice Weights & Config"]
    pw_ids = [
        ws_pw.cell(row=r, column=1).value
        for r in range(6, ws_pw.max_row + 1)
        if str(ws_pw.cell(row=r, column=1).value or "") not in ("", "TOTAL")
    ]
    assert set(pw_ids) == {"3.1", "3.2", "3.3"}

    # Visual Analytics must NOT contain a 5-Dimension chart
    ws_va = wb["Visual Analytics & Results"]
    assert len(ws_va._charts) == 1


def test_partial_charts_word_and_pptx_omit_uncovered_areas(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))

    # Confidence & Top Risks must NOT fabricate data when evidence & findings are absent
    conf = compute_assessment_confidence(SINGLE_DOMAIN_PARTIAL_DATA)
    assert conf["has_data"] is False
    assert extract_top_risks(SINGLE_DOMAIN_PARTIAL_DATA) == []

    # Charts bundle: only assessed charts rendered, zero fabricated waterfall/radar/roi/confidence/playbook
    bundle = generate_itsm_maturity_chart_bundle(SINGLE_DOMAIN_PARTIAL_DATA, out_dir=str(tmp_path / "charts"))
    assert bundle["savings_by_recommendation"] is None
    assert bundle["dimension_radar"] is None
    assert bundle["roi_matrix"] is None
    assert bundle["adoption_playbook"] is None
    assert bundle["confidence_summary"] is None
    assert list(bundle["domain_charts"].keys()) == ["service_transition_and_change"]

    # Word report
    (tmp_path / "itsm_maturity_data.json").write_text(json.dumps(SINGLE_DOMAIN_PARTIAL_DATA), encoding="utf-8")
    res = create_standard_doc_from_file(process_name="Northstar Retail Systems", schema_type="itsm_maturity")
    assert res.startswith("SUCCESS:"), res
    docx_files = list(tmp_path.glob("*.docx"))
    assert len(docx_files) == 1

    doc = docx.Document(str(docx_files[0]))
    # A real contents table that already shows page numbers, and numbered pages to match
    toc = [p for p in doc.paragraphs if p.style.name.startswith("toc ")]
    assert toc and " TOC " in toc[0]._p.xml
    assert all(int(p.text.rsplit("\t", 1)[1]) > 1 for p in toc)
    assert " PAGE " in doc.sections[0].footer._element.xml
    full_text = "\n".join(
        [p.text for p in doc.paragraphs]
        + [cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells]
    )
    assert "Northstar Retail Systems" in full_text
    assert "14.5%" in full_text
    # Sections with zero captured data MUST be omitted (matching FinOps!)
    assert "Executive Summary" not in full_text
    assert "Top 5 Enterprise ITSM Operational Risks" not in full_text
    assert "Assessment Confidence & Evidence Quality Summary" not in full_text
    assert "Stakeholder & Cultural Adoption Interviews" not in full_text
    assert "5-Dimension Orthogonal Diagnostic Assessment" not in full_text
    assert "Observations & Operational Gap Analysis" not in full_text
    assert "Prioritized Modernization Recommendations" not in full_text
    assert "Phased 180-Day Implementation Roadmap" not in full_text
    assert "Operating Model & Organizational Change Playbook" not in full_text
    assert "Not Assessed" not in full_text

    # PowerPoint deck
    pptx_path = generate_itsm_maturity_deck(data=SINGLE_DOMAIN_PARTIAL_DATA, process_name="Northstar Retail Systems")
    prs = Presentation(pptx_path)
    # Lean partial deck: Cover, Agenda, Maturity Overview, Weighting Model, Practice Breakdown, Domain Eval, Summary
    assert 5 <= len(prs.slides) <= 8
    deck_parts = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                deck_parts.append(shape.text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    for cell in row.cells:
                        deck_parts.append(cell.text)
    deck_text = "\n".join(deck_parts)
    assert "Northstar Retail Systems" in deck_text
    assert "14.5% CFR" in deck_text
    assert "Executive Summary & Service Operations Baseline" not in deck_text
    assert "5-Dimension" not in deck_text
    assert "Top 5 Enterprise ITSM Operational Risks" not in deck_text
    assert "Assessment Confidence & Capability vs. KPI Correlation" not in deck_text
    assert "Assessment Confidence, Assumptions & Evidence Gaps" in deck_text
    assert "CMDB & IT Asset Mgmt" not in deck_text


# ---------------------------------------------------------------------------
# 3. Explicit user-requested filtering ("filter out uncovered / exclude X")
# ---------------------------------------------------------------------------


def test_prune_uncovered_areas_filters_excluded_domains_and_unassessed_practices():
    data = _load_canonical()
    # Mark one practice as unassessed to verify drop_unassessed_practices=True removes it
    data["practice_assessments"][-1]["assessed"] = False
    data["practice_assessments"][-1]["current_score"] = None

    filtered, summary = prune_uncovered_itsm_maturity_areas(
        data,
        exclude_areas=["CMDB", "SIAM"],
        drop_unassessed_practices=True,
    )
    assert "cmdb_and_asset_mgmt" in summary["removed_domains"]
    assert "supplier_and_security_ops" in summary["removed_domains"]
    assert "cmdb_and_asset_mgmt" not in filtered["service_management_domains"]
    assert "supplier_and_security_ops" not in filtered["service_management_domains"]
    assert "cmdb_accuracy_percentage" not in filtered.get("operational_kpis", {})
    kept_pids = {p["id"] for p in filtered["practice_assessments"]}
    assert "3.4" not in kept_pids  # CMDB
    assert "3.5" not in kept_pids  # ITAM
    assert "4.5" not in kept_pids  # Supplier / SIAM
    assert "3.2" in kept_pids      # Change Management kept
    # Confidence summary & findings for CMDB/SIAM are filtered out too
    conf_areas = [c["area"].lower() for c in filtered["assessment_confidence"]["by_area"]]
    assert not any("cmdb" in a or "supplier" in a or "siam" in a for a in conf_areas)


def test_update_itsm_maturity_assessment_filters_out_excluded_areas_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    data = _load_canonical()
    persist_final_itsm_maturity_json(data)

    res = update_itsm_maturity_assessment(
        update_request="Exclude CMDB and SIAM from the assessment and filter out uncovered areas.",
        regenerate_report=True,
        regenerate_spreadsheet=True,
    )
    assert res["status"] == "SUCCESS"
    assert res["scope_filter_summary"] is not None
    assert "cmdb_and_asset_mgmt" in res["scope_filter_summary"]["removed_domains"]
    assert "supplier_and_security_ops" in res["scope_filter_summary"]["removed_domains"]
    assert res["report_result"] and res["report_result"].startswith("SUCCESS:")
    assert res["spreadsheet_path"]

    # Verify regenerated Excel workbook omits CMDB & SIAM scorecard rows and weights
    wb = openpyxl.load_workbook(res["spreadsheet_path"], data_only=False)
    ws_sc = wb["Maturity Scorecard & Grading"]
    sc_ids = [ws_sc.cell(row=r, column=1).value for r in range(10, 20)]
    assert "SMM-005" not in sc_ids  # CMDB
    assert "SMM-008" not in sc_ids  # Supplier/SIAM
    assert "SMM-004" in sc_ids      # Change & Release kept

    ws_pw = wb["Practice Weights & Config"]
    pw_ids = {str(ws_pw.cell(row=r, column=1).value or "") for r in range(6, ws_pw.max_row + 1)}
    assert "3.4" not in pw_ids  # CMDB
    assert "3.5" not in pw_ids  # ITAM
    assert "4.5" not in pw_ids  # Supplier / SIAM
    assert "2.1" in pw_ids

    # Verify regenerated PowerPoint deck also omits CMDB & SIAM
    updated_data = json.loads((tmp_path / "itsm_maturity_data.json").read_text(encoding="utf-8"))
    pptx_path = generate_itsm_maturity_deck(data=updated_data, process_name="Meridian Filtered")
    prs = Presentation(pptx_path)
    deck_parts = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                deck_parts.append(shape.text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    for cell in row.cells:
                        deck_parts.append(cell.text)
    deck_text = "\n".join(deck_parts)
    assert "CMDB & IT Asset Mgmt" not in deck_text
    assert "Supplier/SIAM" not in deck_text
