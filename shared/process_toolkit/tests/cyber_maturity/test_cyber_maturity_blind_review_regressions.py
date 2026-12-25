"""Regression tests for C2M2 v2.1 and NIST CSF 2.0 blind-review fixes."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import openpyxl
import pytest
from pptx import Presentation

from process_toolkit import paths
from process_toolkit.agentic_web import get_agent_manifest, search_capabilities
from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity.areas import resolve_areas
from process_toolkit.cyber_maturity.deck import generate_cyber_deck
from process_toolkit.cyber_maturity.interview import _resolve_active_steps, next_assessment_question
from process_toolkit.cyber_maturity.spreadsheet import export_spreadsheet, import_spreadsheet
from process_toolkit.cyber_maturity.update import parse_metrics_from_text
from process_toolkit.cyber_maturity.validation import suggest_rating
from process_toolkit.cyber_maturity.weights import parse_weight_updates_from_text, resolve_weights
from process_toolkit.cyber_maturity.workbook_tabs import SCORECARD_TAB
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import SUPPORTED_DECK_SCHEMA_TYPES, create_executive_deck
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

EXAMPLES = Path(__file__).resolve().parents[4] / "samples" / "GCP" / "ProcessEngineering" / "examples"


@pytest.fixture(autouse=True)
def output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    return tmp_path


class TestWeightAliasesAndMetricParsing:
    def test_underscore_preset_aliases_resolve_and_parse(self):
        c2_alias = resolve_weights(C2M2_SPEC, {"practice_weights": {"preset": "critical_infrastructure"}})
        assert c2_alias["preset"] == "critical_infrastructure_ot"

        csf_alias = resolve_weights(NIST_CSF_SPEC, {"category_weights": {"preset": "regulated_financial"}})
        assert csf_alias["preset"] == "regulated_banking"

        parsed_c2 = parse_weight_updates_from_text(
            C2M2_SPEC,
            "Apply critical_infrastructure weights to our C2M2 assessment and update MFA coverage to 91%.",
        )
        assert parsed_c2["preset"] == "critical_infrastructure_ot"

        parsed_csf = parse_weight_updates_from_text(
            NIST_CSF_SPEC,
            "Apply regulated_financial weights to our NIST CSF 2.0 assessment and update SIEM log source coverage to 92%.",
        )
        assert parsed_csf["preset"] == "regulated_banking"

    def test_siem_log_source_and_backup_restore_phrasing_parse(self):
        metrics = parse_metrics_from_text(
            NIST_CSF_SPEC,
            "Update SIEM log source coverage to 92% and verified backup restore rate to 96%.",
        )
        assert metrics["operational_kpis.edr_siem_asset_coverage_percentage"] == "92%"
        assert metrics["operational_kpis.backup_recovery_test_success_percentage"] == "96%"


class TestScopedAreaResolution:
    def test_parenthetical_category_id_does_not_swallow_whole_function(self):
        domains, items, unresolved = resolve_areas(
            NIST_CSF_SPEC,
            ["Govern (GV.SC)", "Protect (PR.AA)", "Recover (RC.RP)"],
        )
        assert domains == set()
        assert items == {"GV.SC", "PR.AA", "RC.RP"}
        assert unresolved == []

        steps = _resolve_active_steps(
            NIST_CSF_SPEC,
            ["Govern (GV.SC)", "Protect (PR.AA)", "Recover (RC.RP)"],
        )
        step_ids = [s["step_id"] for s in steps]
        assert step_ids == ["org_and_scope", "govern_supply_chain", "protect_identity", "recover_resilience"]

    def test_next_assessment_question_accepts_inline_data(self):
        res = next_assessment_question(
            NIST_CSF_SPEC,
            scope_areas=["Govern (GV.SC)"],
            data={"document_metadata": {"organization_name": "Inline Org"}},
        )
        assert res["status"] == "QUESTION_READY"
        assert res["next_question"]["step_id"] == "govern_supply_chain"


class TestNistCsfQuestionnaireAndExcelFormulas:
    def test_nist_csf_questionnaire_covers_all_22_categories_with_item_ids(self):
        bound_ids = {
            item["item_id"]
            for tab in NIST_CSF_SPEC.questionnaire_tabs
            for item in tab["items"]
            if item.get("item_id")
        }
        expected_ids = {c.id for c in NIST_CSF_SPEC.practices}
        assert len(expected_ids) == 22
        assert "PR.AT" in bound_ids
        assert bound_ids == expected_ids

    def test_nist_csf_workbook_tier_choice_rates_category_explicitly(self, tmp_path):
        blank_path = export_spreadsheet(NIST_CSF_SPEC, None, str(tmp_path / "blank_csf.xlsx"), blank_template=True)["file_path"]
        wb = openpyxl.load_workbook(blank_path)
        wb["Cover & Guide"]["B4"] = "Northstar Financial"
        ws_pd = wb["Protect & Detect"]
        for row in range(4, ws_pd.max_row + 1):
            if ws_pd.cell(row=row, column=1).value == "CSF-PR-06":
                ws_pd.cell(row=row, column=6).value = "Tier 3 - Repeatable"
        wb.save(blank_path)

        imported = import_spreadsheet(NIST_CSF_SPEC, blank_path, persist=False, seed_from_baseline=False)
        assert imported["status"] == "SUCCESS"
        pr_at = next(
            (r for r in imported["data"].get("category_assessments", []) if r.get("id") == "PR.AT"),
            None,
        )
        assert pr_at is not None
        assert pr_at["current_score"] == 3.0
        assert pr_at["current_maturity"] == "Tier 3"

    def test_c2m2_questionnaire_tab_titles_fit_within_31_chars(self):
        for tab in C2M2_SPEC.questionnaire_tabs:
            assert len(tab["title"]) <= 31, f"Tab title exceeds 31 chars: {tab['title']!r}"

    @pytest.mark.parametrize("spec", [C2M2_SPEC, NIST_CSF_SPEC], ids=lambda s: s.schema_type)
    @pytest.mark.parametrize("blank", [False, True])
    def test_executive_scorecard_uses_live_excel_formulas(self, spec, blank, tmp_path):
        example_file = EXAMPLES / ("C2M2/c2m2_data.json" if spec.schema_type == "c2m2" else "NIST_CSF/nist_csf_data.json")
        data = None if blank else json.loads(example_file.read_text(encoding="utf-8"))
        out = export_spreadsheet(spec, data, str(tmp_path / f"{spec.schema_type}_{blank}.xlsx"), blank_template=blank)
        wb = openpyxl.load_workbook(out["file_path"])
        ws = wb[SCORECARD_TAB]
        last_dom_row = 5 + len(spec.domains) - 1
        tot_row = last_dom_row + 1

        for r in range(5, last_dom_row + 1):
            assert str(ws.cell(row=r, column=3).value).startswith("=IF(SUMIFS('Weights & Practices'!")
            assert str(ws.cell(row=r, column=4).value).startswith("=IF(SUMIFS('Weights & Practices'!")
            assert str(ws.cell(row=r, column=5).value).startswith(f"=IF(ISNUMBER(D{r}),")
            assert str(ws.cell(row=r, column=6).value).startswith("=IF(SUMIFS('Weights & Practices'!")

        assert str(ws.cell(row=tot_row, column=5).value).startswith(f"=IF(ISNUMBER(D{tot_row}),")
        assert str(ws.cell(row=tot_row, column=6).value).startswith("=IF(SUMIF(")
        assert str(ws.cell(row=tot_row, column=8).value).startswith("=IF(AND(ISNUMBER(")


class TestSuggestRatingAndDeckWeightNormalization:
    def test_suggest_rating_parses_decimal_self_rating_and_backup_kpi(self):
        c2_notes = (
            "GridCore Energy self-rated MIL2 (2.2/3.0). "
            "Critical patch SLA 54%, MFA coverage 68%, backup restore testing succeeds 75%."
        )
        c2_res = suggest_rating(C2M2_SPEC, interview_notes=c2_notes)
        assert c2_res["self_reported_score"] == 2.2
        assert any("backup" in ev.lower() for a in c2_res["area_ratings"] for ev in a["evidence"])

        csf_notes = (
            "Northstar Financial reported a self-rating of Tier 3 Repeatable (3.2/4.0). "
            "MFA coverage 85%, backup restore verification is 78%."
        )
        csf_res = suggest_rating(NIST_CSF_SPEC, interview_notes=csf_notes)
        assert csf_res["self_reported_score"] == 3.2
        assert any("backup" in ev.lower() for a in csf_res["area_ratings"] for ev in a["evidence"])

    def test_deck_normalizes_weights_on_partial_scope(self, tmp_path):
        partial = {
            "assessment_type": "nist_csf",
            "document_metadata": {"organization_name": "Scoped Corp"},
            "category_assessments": [
                {"id": "GV.OC", "category": "Organizational Context", "current_score": 2.0, "target_score": 3.0},
                {"id": "PR.AA", "category": "Identity Management, Authentication, and Access Control", "current_score": 2.5, "target_score": 3.5},
            ],
        }
        deck_path = generate_cyber_deck(NIST_CSF_SPEC, partial, "Scoped Corp")
        prs = Presentation(deck_path)
        weight_cells = []
        for slide in prs.slides:
            for shape in slide.shapes:
                if shape.has_table and shape.table.cell(0, 1).text == "Weight":
                    for row in list(shape.table.rows)[1:]:
                        weight_cells.append(int(row.cells[1].text.rstrip("%")))
        assert weight_cells
        assert 99 <= sum(weight_cells) <= 101


class TestAliasesAndDiscovery:
    @pytest.mark.parametrize("alias", ["nist_csf_assessment", "nist_csf_maturity", "csf_2", "cyber_c2m2"])
    def test_docgen_and_deck_accept_all_cyber_aliases(self, alias, output_dir):
        assert alias in SUPPORTED_DECK_SCHEMA_TYPES
        spec = C2M2_SPEC if "c2m2" in alias else NIST_CSF_SPEC
        example_file = EXAMPLES / ("C2M2/c2m2_data.json" if spec.schema_type == "c2m2" else "NIST_CSF/nist_csf_data.json")
        Path(paths.output_path(spec.json_filename)).write_text(example_file.read_text(encoding="utf-8"), encoding="utf-8")

        doc_msg = create_standard_doc_from_file("Alias Test", schema_type=alias)
        assert doc_msg.startswith("SUCCESS"), doc_msg
        deck_path = create_executive_deck("Alias Test", schema_type=alias)
        assert deck_path and Path(deck_path).is_file()

    def test_agent_cards_categories_and_manifest_description(self):
        assert len(search_capabilities(category="c2m2")) == 6
        assert len(search_capabilities(category="nist_csf")) == 6
        assert len(search_capabilities(category="cybersecurity")) == 12
        desc = get_agent_manifest()["description"]
        assert "C2M2" in desc and "NIST CSF 2.0" in desc


class TestRound3BlindReviewRegressions:
    def test_guided_interview_state_and_scopes_do_not_leak_to_appendix_a(self, output_dir):
        import docx
        from process_toolkit.cyber_maturity.interview import record_interview_response

        record_interview_response(NIST_CSF_SPEC, response_status="start", scope_areas=["GV.SC"], organization_name="NoLeak Corp")
        record_interview_response(
            NIST_CSF_SPEC,
            step_id="govern_supply_chain",
            response_status="answered",
            answer_text="Tier-1 vendors assessed is 70%.",
            item_updates=[{"id": "GV.SC", "current_score": 2.5}],
        )
        msg = create_standard_doc_from_file("NoLeak Corp", schema_type="nist_csf")
        assert msg.startswith("SUCCESS"), msg
        doc = docx.Document(str(next(output_dir.glob("*.docx"))))
        headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
        assert not any("Appendix A" in h or "Guided Interview State" in h for h in headings), headings

    def test_subcategory_only_interview_answer_does_not_pollute_maturity_field(self):
        from process_toolkit.cyber_maturity.interview import record_interview_response
        from process_toolkit.cyber_maturity.json_store import load_master_json

        record_interview_response(NIST_CSF_SPEC, response_status="start", scope_areas=["Govern"], organization_name="SubOnly Corp")
        res = record_interview_response(
            NIST_CSF_SPEC,
            step_id="govern_strategy_policy",
            response_status="answered",
            answer_text="GV.OC-01 is largely implemented and GV.OC-02 is fully implemented.",
        )
        assert res["status"] != "ERROR"
        saved = load_master_json(NIST_CSF_SPEC)
        assert {r["id"] for r in saved.get("subcategory_responses", [])} == {"GV.OC-01", "GV.OC-02"}
        assert not (saved.get("csf_functions") or {}).get("govern", {}).get("risk_strategy_maturity")

    def test_category_scoped_interview_lists_only_scoped_subcategories(self):
        res = next_assessment_question(
            NIST_CSF_SPEC,
            scope_areas=["GV.SC"],
            data={"document_metadata": {"organization_name": "Scoped GVSC"}},
        )
        assert res["status"] == "QUESTION_READY"
        assert res["next_question"]["step_id"] == "govern_supply_chain"
        ids = [p["id"] for p in res["next_question"]["practices"]]
        assert len(ids) == 10 and all(i.startswith("GV.SC-") for i in ids)

    def test_partial_domain_weight_consistency(self):
        from process_toolkit.cyber_maturity.charts import resolve_profile

        partial = {
            "document_metadata": {"organization_name": "Partial Weight Corp"},
            "category_assessments": [
                {"id": "GV.OC", "category": "Organizational Context", "current_score": 4.0},
                {"id": "ID.AM", "category": "Asset Management", "current_score": 2.0},
            ],
        }
        profile = resolve_profile(NIST_CSF_SPEC, partial)
        by_key = {d["key"]: d for d in profile["domains"] if d["assessed"]}
        assert by_key["govern"]["weight"] == 2.5
        assert by_key["identify"]["weight"] == 6.0
        assert profile["overall_current"] == 2.59

    def test_baseline_comparison_converts_time_units_for_mttd_mttr(self, output_dir):
        from process_toolkit.assessment.baselines import compare_assessment_to_baseline, save_assessment_baseline
        from process_toolkit.cyber_maturity.json_store import persist_final_json

        base = {
            "document_metadata": {"organization_name": "Unit Corp"},
            "operational_kpis": {"mttd_hours": "30 minutes"},
            "category_assessments": [{"id": "DE.AE", "category": "Adverse Event Analysis", "current_score": 3.0}],
        }
        persist_final_json(NIST_CSF_SPEC, base)
        save_assessment_baseline("nist_csf", label="Before")

        after = copy.deepcopy(base)
        after["operational_kpis"]["mttd_hours"] = "2 hrs"
        persist_final_json(NIST_CSF_SPEC, after)
        diff = compare_assessment_to_baseline("nist_csf", baseline_id="Before")
        mttd = next(k for k in diff["kpis"] if k["field"] == "mttd_hours")
        assert (mttd["before"], mttd["after"], mttd["delta"], mttd["direction"]) == (0.5, 2.0, 1.5, "declined")

    def test_workbook_clearing_subcategory_response_and_notes_persists(self, tmp_path):
        from process_toolkit.cyber_maturity.json_store import persist_final_json

        persist_final_json(NIST_CSF_SPEC, {
            "document_metadata": {"organization_name": "Clear Corp"},
            "subcategory_responses": [
                {"id": "PR.AT-01", "response": "Fully Implemented", "notes": "Old note"},
                {"id": "PR.AT-02", "response": "Largely Implemented", "notes": "Role training"},
            ],
        })
        path = export_spreadsheet(NIST_CSF_SPEC, output_path=str(tmp_path / "clear.xlsx"))["file_path"]
        wb = openpyxl.load_workbook(path)
        ws = wb["Subcategory Self-Evaluation"]
        for row in ws.iter_rows(min_row=4):
            if row[0].value == "PR.AT-01":
                row[6].value = None  # clear notes
            elif row[0].value == "PR.AT-02":
                row[4].value = None  # clear response
                row[6].value = None
        wb.save(path)

        imported = import_spreadsheet(NIST_CSF_SPEC, path, persist=True, seed_from_baseline=True)
        assert imported["status"] == "SUCCESS"
        subs = imported["data"]["subcategory_responses"]
        assert subs == [{"id": "PR.AT-01", "response": "Fully Implemented"}]

    def test_captured_responses_handles_whitespace_and_empty_dict_fallback(self):
        from process_toolkit.cyber_maturity.json_store import diagnose_missing_fields
        from process_toolkit.cyber_maturity.practice_evaluation import captured_responses

        got = captured_responses(NIST_CSF_SPEC, {"subcategory_responses": [{"id": "GV.OC - 01", "response": "Fully Implemented"}]})
        assert "GV.OC-01" in got

        Path(paths.output_path(NIST_CSF_SPEC.json_filename)).write_text(
            json.dumps({
                "document_metadata": {"organization_name": "Fallback Corp", "scope": "Global"},
                "operational_kpis": {"mfa_coverage_percentage": "95%"},
                "csf_functions": {"protect": {"mfa_coverage_percentage": "95%"}},
            }),
            encoding="utf-8",
        )
        assert diagnose_missing_fields(NIST_CSF_SPEC, {})["completion_percentage"] > 0
        assert suggest_rating(NIST_CSF_SPEC, {})["status"] == "SUCCESS"
