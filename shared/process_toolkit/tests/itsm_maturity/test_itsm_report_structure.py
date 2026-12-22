"""The ITSM maturity Word report follows the FinOps report's structure and evidence rules."""

import copy
import json
import re
from pathlib import Path

import docx
import pytest

from process_toolkit import paths
from process_toolkit.docgen import finops_charts
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.itsm_maturity_charts import resolve_itsm_maturity_profile
from process_toolkit.docgen.itsm_maturity_sections import _roadmap_line
from process_toolkit.docgen.structure import lint_standard_docx
from process_toolkit.itsm_maturity.validation import (
    build_executive_top_10_qa,
    build_itsm_traceability,
    compute_efficiency_position,
)

SAMPLE = Path(__file__).resolve().parents[4] / "samples/GCP/ProcessEngineering/examples/ITSM_Maturity/itsm_maturity_data.json"


@pytest.fixture()
def sample():
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def _report(data, tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    (tmp_path / "itsm_maturity_data.json").write_text(json.dumps(data), encoding="utf-8")
    result = create_standard_doc_from_file(process_name="Test", schema_type="itsm_maturity")
    assert result.startswith("SUCCESS:"), result
    path = next(tmp_path.glob("*.docx"))
    return path, docx.Document(str(path))


def _headings(doc, level):
    return [p.text for p in doc.paragraphs if p.style.name == f"Heading {level}"]


def _text(doc):
    return "\n".join(
        [p.text for p in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells]
    )


def _table(doc, first_header, second_header):
    return next(t for t in doc.tables if [c.text for c in t.rows[0].cells][:2] == [first_header, second_header])


def test_full_report_mirrors_the_finops_structure(sample, tmp_path, monkeypatch):
    path, doc = _report(sample, tmp_path, monkeypatch)
    assert lint_standard_docx(str(path)) == []

    h1 = _headings(doc, 1)
    assert h1[:3] == ["Document Control", "Framework & Trademark Notice", "Table of Contents"]
    order = ["Executive Summary", "Dashboard", "Assessment Detail", "Service Area Evaluations", "5-Dimension",
             "Observations", "Recommendations", "Roadmap", "Playbook", "Glossary"]
    positions = [next(i for i, h in enumerate(h1) if word in h) for word in order]
    assert positions == sorted(positions)

    # Every main section starts a page; every domain opens with its dashboard card
    numbered = [p for p in doc.paragraphs if p.style.name == "Heading 1" and re.match(r"\d", p.text)]
    assert all(p.paragraph_format.page_break_before for p in numbered)
    paragraphs = doc.paragraphs
    for i, p in enumerate(paragraphs):
        if p.style.name == "Heading 2" and re.match(r"3\.\d Domain", p.text):
            assert "<pic:pic" in paragraphs[i + 1]._p.xml
    assert len([h for h in _headings(doc, 3) if "(Practice " in h]) == 24

    section = doc.sections[0]
    assert section.different_first_page_header_footer and not section.first_page_header.paragraphs[0].text
    assert "PeopleCert" in "\n".join(p.text for p in section.footer.paragraphs)

    # Narrative tables have at most four columns
    assert len(_table(doc, "Rec ID", "Recommendation").columns) == 4
    assert len(_table(doc, "Finding ID", "Finding").columns) == 4


def _tables_with_nothing_between(doc):
    """Header text of every table that follows another with no text, heading or picture between them."""
    found, after_table = [], False
    for element in doc.element.body:
        if element.tag.endswith("}tbl"):
            if after_table:
                found.append("".join(t.text or "" for t in element.xpath("./w:tr[1]//w:t")))
            after_table = True
        elif element.xpath(".//w:t[normalize-space()] | .//w:drawing"):
            after_table = False
    return found


def test_tables_never_directly_follow_each_other(sample, tmp_path, monkeypatch):
    assert _tables_with_nothing_between(_report(sample, tmp_path, monkeypatch)[1]) == []

    finops = SAMPLE.parents[1] / "FinOps"
    finops_dir = tmp_path / "finops"
    finops_dir.mkdir()
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(finops_dir))
    (finops_dir / "finops_data.json").write_text((finops / "finops_data.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert create_standard_doc_from_file(process_name="Test", schema_type="finops").startswith("SUCCESS:")
    assert _tables_with_nothing_between(docx.Document(str(next(finops_dir.glob("*.docx"))))) == []


def test_benefits_are_split_and_never_projected_onto_spend(sample, tmp_path, monkeypatch):
    position = compute_efficiency_position(sample)
    assert position["quantified_usd"] == 2_750_000
    assert position["unscoped_high_usd"] == 0
    assert position["overlapping_recommendation_ids"] == ["REC-02", "REC-05"]

    text = _text(_report(sample, tmp_path, monkeypatch)[1])
    assert "Net of overlap" in text and "Not yet calculated" in text
    assert "$11.45M" not in text and "peer benchmark" not in text.lower()

    partial = copy.deepcopy(sample)
    partial["actionable_recommendations"] = partial["actionable_recommendations"][:1]
    assert compute_efficiency_position(partial)["unscoped_high_usd"] == 3_400_000 - 550_000


def test_executive_answer_names_the_recommendations_behind_the_benefit(sample):
    answers = build_executive_top_10_qa(sample, resolve_itsm_maturity_profile(sample), bridge={"baseline_m": 14.2})
    roi = next(a["answer"] for a in answers if a["num"] == "8")
    assert "REC-03 ($650k) and REC-02 ($525k)" in roi and "not validated" in roi


def test_traceability_shows_gaps_instead_of_filling_them(sample):
    del sample["actionable_recommendations"][0]["owner"]
    sample["observations_and_findings"].append({"id": "FIND-99", "title": "Nobody acts on this", "severity": "Low"})
    rows = build_itsm_traceability(sample)
    first = next(r for r in rows if r["recommendation_id"] == "REC-01")
    assert (first["finding_id"], first["phase"], first["owner"]) == ("FIND-01", "Phase 1, Phase 2", "")
    assert rows[-1]["finding_id"] == "FIND-99" and rows[-1]["recommendation_id"] == ""


def test_roadmap_lines_carry_reference_and_owner():
    owners = {"REC-01": "Change Manager", "REC-02": ""}
    assert _roadmap_line("[P1 | REC-01 / R1] Launch it", owners, True) == "• Launch it [REC-01, R1, Owner: Change Manager]"
    assert _roadmap_line("[P3 | Governance] Review", owners, True) == "• Review [Governance]"
    assert _roadmap_line("Do more", owners, True) == "• Do more [No linked recommendation]"
    assert _roadmap_line("Do more", {}, False) == "• Do more"


def test_ratings_taken_from_a_service_area_make_the_score_provisional(tmp_path, monkeypatch):
    data = {
        "assessment_type": "itsm_maturity",
        "document_metadata": {"organization_name": "Inherit Ltd"},
        "executive_summary": {"key_strengths": ["Clear ownership"]},
        "service_management_domains": {
            "change_and_release": {"maturity": "Developing", "findings": "CAB meets weekly."},
        },
        "custom_notes": {"follow_up": "Ask about the freeze calendar"},
    }
    practices = [p for d in resolve_itsm_maturity_profile(data)["domains"] for p in d["practices"] if p["assessed"]]
    assert practices and all(p["rating_inherited"] for p in practices)

    text = _text(_report(data, tmp_path, monkeypatch)[1])
    assert "provisional" in text and "Rated from Their Wider Service Area" in text
    # The shared evidence is not repeated as if each practice had been assessed
    assert "(Practice 3.2)" not in text
    # Data no section covers is kept, not dropped
    assert "Ask about the freeze calendar" in text


def test_sections_with_nothing_captured_leave_no_blank_page(tmp_path, monkeypatch):
    data = {
        "assessment_type": "itsm_maturity",
        "document_metadata": {"organization_name": "Only Findings Ltd"},
        "observations_and_findings": [{"id": "FIND-01", "title": "No CMDB", "severity": "High"}],
    }
    path, doc = _report(data, tmp_path, monkeypatch)
    assert lint_standard_docx(str(path)) == []
    assert not any("Dashboard" in h or "Roadmap" in h for h in _headings(doc, 1))
    breaks = [p for p in doc.paragraphs if 'w:type="page"' in p._p.xml]
    assert all(b._p.getnext().tag.endswith("}p") and b._p.getnext().xpath(".//w:t") for b in breaks)


@pytest.mark.parametrize("chart_title", ["Savings opportunity", "Efficiency opportunity"])
def test_savings_chart_title_is_not_replaced_by_a_recommendation(chart_title, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(finops_charts.plt.Figure, "text", lambda self, x, y, s, **kw: seen.append(s))
    finops_charts.render_savings_breakdown(
        [("REC-1", "First", 1.0), ("REC-2", "Second", 0.5)], 1.5, 1.0, 2.0, 10.0, str(tmp_path / "c.png"), chart_title=chart_title,
    )
    assert seen[0].startswith(f"{chart_title}: ")


def _deck_text(data, tmp_path, monkeypatch):
    from pptx import Presentation

    from process_toolkit.docgen.presentation import generate_itsm_maturity_deck

    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    parts = []
    for slide in Presentation(generate_itsm_maturity_deck(data)).slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
            elif shape.has_table:
                parts += [c.text for r in shape.table.rows for c in r.cells]
    return "\n".join(parts)


def test_deck_and_workbook_tell_the_same_story_as_the_report(sample, tmp_path, monkeypatch):
    import openpyxl

    from process_toolkit.itsm_maturity.spreadsheet import export_itsm_maturity_spreadsheet

    text = _deck_text(sample, tmp_path, monkeypatch)
    assert "$2.75M/yr gross" in text and "(unvalidated)" in text.lower()
    assert "Owner: Knowledge Manager" in text and "provisional" not in text.lower()

    book = openpyxl.load_workbook(export_itsm_maturity_spreadsheet(str(tmp_path / "w.xlsx"), data=sample))
    text += "\n".join(str(c.value) for s in book for r in s.iter_rows() for c in r if c.value)
    assert "Efficiency Opportunity by Recommendation (Gross, Unvalidated)" in text
    for stale in ("11.45", "19.4%", "peer benchmark", "Waterfall", "cash savings"):
        assert stale.lower() not in text.lower(), stale


def test_deck_marks_a_score_built_on_inherited_ratings_as_provisional(tmp_path, monkeypatch):
    data = {
        "assessment_type": "itsm_maturity",
        "document_metadata": {"organization_name": "Inherit Ltd"},
        "executive_summary": {"key_strengths": ["Clear ownership"]},
        "service_management_domains": {
            "change_and_release": {"maturity": "Developing", "findings": "CAB meets weekly."},
        },
    }
    assert "weighted score (provisional)" in _deck_text(data, tmp_path, monkeypatch).lower()
