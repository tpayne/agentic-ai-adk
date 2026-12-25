"""The C2M2 and NIST CSF 2.0 report, deck and workbook follow the FinOps and ITSM pattern."""

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import docx
import openpyxl
import pytest
from pptx import Presentation

from process_toolkit import paths
from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity.areas import find_domain
from process_toolkit.cyber_maturity.charts import generate_chart_bundle, resolve_profile
from process_toolkit.cyber_maturity.deck import generate_cyber_deck
from process_toolkit.cyber_maturity.spreadsheet import export_spreadsheet, import_spreadsheet
from process_toolkit.cyber_maturity.validation import build_executive_top_10_qa, compute_assessment_confidence
from process_toolkit.cyber_maturity.workbook_tabs import ANALYTICS_TAB, INSTRUCTIONS_TAB, READ_ONLY_TABS, RUBRIC_TAB
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

EXAMPLES = Path(__file__).resolve().parents[4] / "samples" / "GCP" / "ProcessEngineering" / "examples"
FILES = {"c2m2": "C2M2/c2m2_data.json", "nist_csf": "NIST_CSF/nist_csf_data.json"}
both = pytest.mark.parametrize("spec", [C2M2_SPEC, NIST_CSF_SPEC], ids=lambda s: s.schema_type)


@pytest.fixture(autouse=True)
def output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    return tmp_path


def example(spec):
    return json.loads((EXAMPLES / FILES[spec.schema_type]).read_text(encoding="utf-8"))


def minimal(spec):
    """An organization and one rating: the least an assessment can hold."""
    item = spec.practices[0]
    return {
        "assessment_type": spec.schema_type,
        "document_metadata": {"organization_name": "Acme Power"},
        spec.items_key: [{"id": item.id, spec.item_name_field: item.name, "current_score": 2.0, "target_score": 3.0}],
    }


def _qa(spec, data):
    return build_executive_top_10_qa(spec, data, resolve_profile(spec, data), compute_assessment_confidence(spec, data))


def slide_titles(path):
    titles = []
    for slide in Presentation(path).slides:
        text = [s.text_frame.text for s in slide.shapes if s.has_text_frame and s.text_frame.text.strip()]
        titles.append(text)
    return titles


def report(spec, data, output_dir):
    Path(paths.output_path(spec.json_filename)).write_text(json.dumps(data), encoding="utf-8")
    message = create_standard_doc_from_file("Acme", schema_type=spec.schema_type)
    assert message.startswith("SUCCESS"), message
    return docx.Document(str(next(output_dir.glob("*.docx"))))


class TestReport:
    def test_report_module_imports_on_its_own(self):
        subprocess.run([sys.executable, "-c", "import process_toolkit.cyber_maturity.docgen_sections"], check=True)

    @both
    def test_has_the_fifteen_chapters_in_order(self, spec, output_dir):
        doc = report(spec, example(spec), output_dir)
        chapters = [p.text for p in doc.paragraphs if p.style.name == "Heading 1" and re.match(r"\d+\.0 ", p.text)]
        assert [int(c.split(".")[0]) for c in chapters] == list(range(1, 16))
        assert len(doc.inline_shapes) >= 15
        text = "\n".join(p.text for p in doc.paragraphs)
        assert "csf categor" not in text
        assert "No linked recommendation" not in text  # every example action names its REC
        assert spec.scale_label in next(p.text for p in doc.paragraphs if p.text.startswith("5-Dimension Formula"))
        assert "Appendix A" not in text  # nothing is left over, so there is no empty appendix

    @both
    def test_leaves_out_chapters_with_nothing_captured(self, spec, output_dir):
        text = "\n".join(p.text for p in report(spec, minimal(spec), output_dir).paragraphs)
        for absent in ("Stakeholder & Cultural Interviews", "Adoption Playbook", "Modeled Scenario"):
            assert absent not in text


class TestDeck:
    @both
    def test_follows_the_agenda(self, spec):
        slides = slide_titles(generate_cyber_deck(spec, example(spec)))
        assert len(slides) >= 24
        agenda = " ".join(slides[1])
        for wanted in ("Heatmap", "Maturity Dashboard", "Evidence Confidence", "Modeled Scenario", "Implementation Effort", "Adoption Playbook", "Next Steps"):
            assert wanted in agenda, wanted
        for texts in slides[2:]:
            assert any(t in agenda for t in texts), texts[:3]

    @both
    def test_minimal_assessment_still_builds(self, spec):
        slides = slide_titles(generate_cyber_deck(spec, minimal(spec)))
        assert 3 <= len(slides) < 15
        assert "Top 5" not in " ".join(slides[1])

    def test_each_area_shows_its_own_recommendation(self):
        # "Risk" is also a word in "Third-Party Risk Management".
        data = example(C2M2_SPEC)
        assert not any(find_domain(C2M2_SPEC, r["domain"]) == "risk_management" for r in data["actionable_recommendations"])
        rows = {
            row.cells[0].text: row.cells[5].text
            for slide in Presentation(generate_cyber_deck(C2M2_SPEC, data)).slides for shape in slide.shapes if shape.has_table
            if shape.table.cell(0, 5 if len(shape.table.columns) == 6 else 0).text == "Priority Action" for row in shape.table.rows
        }
        assert rows["Risk Management"] == "—"
        assert "Vendor" in rows["Third-Party Risk Management"]


class TestWorkbook:
    @both
    def test_reference_and_results_tabs(self, spec, tmp_path):
        data = example(spec)
        filled = openpyxl.load_workbook(export_spreadsheet(spec, data, str(tmp_path / "filled.xlsx"))["file_path"])
        blank = openpyxl.load_workbook(export_spreadsheet(spec, None, str(tmp_path / "blank.xlsx"), blank_template=True)["file_path"])
        assert {RUBRIC_TAB, ANALYTICS_TAB} <= set(filled.sheetnames) and INSTRUCTIONS_TAB not in filled.sheetnames
        assert {RUBRIC_TAB, ANALYTICS_TAB, INSTRUCTIONS_TAB} <= set(blank.sheetnames)
        assert len(filled[ANALYTICS_TAB]._images) >= 7 and not blank[ANALYTICS_TAB]._images
        assert set(READ_ONLY_TABS) <= set(blank.sheetnames)

    @both
    def test_every_tab_has_the_finops_and_itsm_style(self, spec, tmp_path):
        itsm = openpyxl.load_workbook(EXAMPLES / "ITSM_Maturity" / "itsm_maturity_questionnaire.xlsx")
        banner, asked = itsm["Strategy & Governance"]["A1"], itsm["Strategy & Governance"]["A4"]
        for blank in (False, True):
            wb = openpyxl.load_workbook(export_spreadsheet(spec, None if blank else example(spec), str(tmp_path / f"{blank}.xlsx"), blank_template=blank)["file_path"])
            for ws in wb.worksheets:
                title = ws["A1"]
                assert (title.font.name, title.font.color.rgb, title.alignment.horizontal) == (banner.font.name, banner.font.color.rgb, "center"), ws.title
                assert title.font.sz == (15 if ws.title == "Cover & Guide" else banner.font.sz), ws.title
                assert title.fill.fill_type == "solid" and ws["A2"].fill.fgColor.rgb == title.fill.fgColor.rgb, ws.title
            for tab in spec.questionnaire_tabs:
                assert wb[tab["title"][:31]]["A3"].fill.fgColor.rgb == asked.fill.fgColor.rgb

    @both
    def test_new_tabs_are_not_read_back(self, spec, tmp_path):
        data = example(spec)
        Path(paths.output_path(spec.json_filename)).write_text(json.dumps(data), encoding="utf-8")
        path = export_spreadsheet(spec)["file_path"]
        plain = import_spreadsheet(spec, path, persist=False)
        wb = openpyxl.load_workbook(path)
        for tab in (RUBRIC_TAB, ANALYTICS_TAB):
            for row in range(6, 12):
                if type(wb[tab].cell(row, 6)).__name__ != "MergedCell":
                    wb[tab].cell(row, 6).value = "edited"
        wb.save(path)
        edited = import_spreadsheet(spec, path, persist=False)
        assert edited["status"] == "SUCCESS"
        assert edited["extracted_fields_count"] == plain["extracted_fields_count"]
        for key in (spec.items_key, spec.domains_key, "operational_kpis"):
            assert edited["data"].get(key) == plain["data"].get(key)

    @both
    def test_level_formula_uses_the_scoring_boundaries(self, spec, tmp_path):
        wb = openpyxl.load_workbook(export_spreadsheet(spec, example(spec), str(tmp_path / "w.xlsx"))["file_path"])
        steps = re.findall(r'>=([\d.]+),"([^"]+)"', wb[ANALYTICS_TAB]["A5"].value)
        assert [name for _, name in reversed(steps)] == list(spec.maturity_levels)[1:]
        for score, name in steps:
            assert spec.score_to_level_fn(float(score)) == name
            assert spec.score_to_level_fn(round(float(score) - 0.01, 2)) != name


class TestCharts:
    @both
    def test_bundle_covers_the_shared_chart_set(self, spec, tmp_path):
        bundle = generate_chart_bundle(spec, example(spec), str(tmp_path))
        for key in ("executive_overview", "practice_heatmap", "maturity_journey", "confidence_summary", "impact_scenario", "roi_matrix",
                    "dimension_radar", "weighting_model", "benefits_by_recommendation", "maturity_trend", "domains_map"):
            assert Path(bundle[key]).is_file(), key
        assert bundle["dashboard"] and bundle["dashboard_wide"]
        assert set(bundle["domain_cards"]) == {d.key for d in spec.domains}

    @both
    def test_questions_answer_value_and_accountability_only_when_captured(self, spec):
        data = example(spec)
        asked = " ".join(q["question"] for q in _qa(spec, data))
        assert "worth" in asked and "accountable" in asked
        bare = copy.deepcopy(data)
        for rec in bare["actionable_recommendations"]:
            rec.pop("owner", None)
        assert "Every recommendation has a named owner" not in str(_qa(spec, bare))
