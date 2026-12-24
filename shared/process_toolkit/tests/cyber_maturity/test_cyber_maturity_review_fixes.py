"""Regressions for scope matching, KPI units, workbook round trips, the guided interview and ETL
merging. Each case runs against both frameworks wherever the behaviour is shared."""

import copy
import json
from pathlib import Path

import openpyxl
import pytest

from process_toolkit import paths
from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity import json_store, weights
from process_toolkit.cyber_maturity.areas import find_domain, find_item
from process_toolkit.cyber_maturity.charts import generate_chart_bundle, resolve_profile
from process_toolkit.cyber_maturity.etl import etl_merge_extractions, extract_csv_cyber_telemetry_hints, inspect_directory_assets
from process_toolkit.cyber_maturity.interview import next_assessment_question, record_interview_response
from process_toolkit.cyber_maturity.parsing import parse_incident_count, parse_kpi_value, parse_money_to_usd
from process_toolkit.cyber_maturity.spreadsheet import export_spreadsheet, import_spreadsheet
from process_toolkit.cyber_maturity.update import parse_metrics_from_text, update_assessment
from process_toolkit.cyber_maturity.validation import (
    evaluate_operational_kpis,
    extract_maturity_history,
    prune_uncovered_areas,
    rank_recommendations_by_profile,
    suggest_rating,
    validate_consistency,
)
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

EXAMPLES = Path(__file__).resolve().parents[4] / "samples" / "GCP" / "ProcessEngineering" / "examples"
EXAMPLE_FILES = {"c2m2": "C2M2/c2m2_data.json", "nist_csf": "NIST_CSF/nist_csf_data.json"}
NO_FILES = {"regenerate_report": False, "regenerate_deck": False, "regenerate_spreadsheet": False}
ORG = {"document_metadata": {"organization_name": "Acme Power"}}

both = pytest.mark.parametrize("spec", [C2M2_SPEC, NIST_CSF_SPEC], ids=lambda s: s.schema_type)


@pytest.fixture(autouse=True)
def output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    return tmp_path


def example(spec):
    return json.loads((EXAMPLES / EXAMPLE_FILES[spec.schema_type]).read_text(encoding="utf-8"))


def save(spec, data):
    Path(paths.output_path(spec.json_filename)).write_text(json.dumps(data), encoding="utf-8")
    return data


def item_of(spec, data, item_id):
    return next(p for d in resolve_profile(spec, data)["domains"] for p in d["practices"] if p["id"] == item_id)


def edit_workbook(path, tab, match, column, value, number_format=None):
    wb = openpyxl.load_workbook(path)
    row = next(r for r in wb[tab].iter_rows(min_row=4) if r[0].value == match)
    cell = row[column]
    cell.value = value
    if number_format:
        cell.number_format = number_format
    wb.save(path)


class TestAreaMatching:
    @both
    def test_every_name_code_and_alias_resolves_to_its_own_area(self, spec):
        for p in spec.practices:
            for label in (p.id, p.name, p.short_name, *p.aliases, f"{p.id}: {p.name}"):
                assert find_item(spec, label) == p, label
        for d in spec.domains:
            for label in (d.key, d.code, d.display_name, d.short_name, f"{d.code} — {d.display_name}"):
                assert find_domain(spec, label) == d.key, label

    @pytest.mark.parametrize("raw", ["a", "security", "Banana", "Vendor Policy Management", ""])
    def test_ambiguous_or_unknown_names_match_nothing(self, raw):
        assert weights.canonical_practice_lookup(NIST_CSF_SPEC, raw) is None

    def test_subcategory_resolves_to_its_category(self):
        assert find_item(NIST_CSF_SPEC, "PR.AA-01").id == "PR.AA"

    @pytest.mark.parametrize("spec, term, domain", [
        (NIST_CSF_SPEC, "DE", "detect"), (NIST_CSF_SPEC, "ID", "identify"), (NIST_CSF_SPEC, "RS", "respond"),
        (C2M2_SPEC, "RISK", "risk_management"), (C2M2_SPEC, "Risk Management", "risk_management"),
    ])
    def test_excluding_one_domain_leaves_the_others(self, spec, term, domain):
        data = example(spec)
        before = set(data[spec.domains_key])
        n_dims = len(data["dimension_assessments"])
        res = prune_uncovered_areas(spec, data, exclude_areas=[term])
        assert res["removed_domains"] == [domain]
        assert set(data[spec.domains_key]) == before - {domain}
        assert sorted(res["removed_items"]) == sorted(p.name for p in spec.practices if p.domain_key == domain)
        assert len(data["dimension_assessments"]) == n_dims - 1
        for field, (d_key, _) in spec.kpi_domain_map.items():
            assert (field in data["operational_kpis"]) is (d_key != domain)

    def test_excluding_a_category_removes_its_records_and_does_not_inherit_a_rating(self):
        save(NIST_CSF_SPEC, example(NIST_CSF_SPEC))
        assert update_assessment(NIST_CSF_SPEC, exclude_areas=["GV.SC"], **NO_FILES)["status"] == "SUCCESS"
        data = json_store.load_master_json(NIST_CSF_SPEC)
        assert "govern" in data["csf_functions"]
        assert item_of(NIST_CSF_SPEC, data, "GV.SC")["assessed"] is False
        assert "REC-01" not in json.dumps(data["roadmap"])
        assert "FIND-01" not in [f["id"] for f in data["observations_and_findings"]]
        update_assessment(NIST_CSF_SPEC, item_updates=[{"category": "GV.SC", "current_score": 2.0}], **NO_FILES)
        assert item_of(NIST_CSF_SPEC, json_store.load_master_json(NIST_CSF_SPEC), "GV.SC")["current_score"] == 2.0

    @both
    def test_unrecognized_scope_terms_remove_nothing_and_are_reported(self, spec):
        data = example(spec)
        before = copy.deepcopy(data[spec.domains_key])
        res = prune_uncovered_areas(spec, data, include_areas=["nonsense"])
        assert res["unresolved_areas"] == ["nonsense"] and data[spec.domains_key] == before

    def test_scope_is_read_from_the_update_request(self):
        save(C2M2_SPEC, example(C2M2_SPEC))
        res = update_assessment(C2M2_SPEC, "Please exclude WORKFORCE and Asset, Change, and Configuration Management.", **NO_FILES)
        assert set(res["pruned"]["removed_domains"]) == {"workforce_management", "asset_change_config"}
        res = update_assessment(C2M2_SPEC, "We should remove the shared admin accounts.", **NO_FILES)
        assert res["pruned"]["removed_domains"] == []


class TestParsing:
    @pytest.mark.parametrize("raw, hours", [
        ("45 mins", 0.75), ("2 days", 48), ("3 weeks", 504), ("1.5 hours", 1.5), ("MTTD 24h", 24), (26.0, 26), ("< 4 hrs", 4),
    ])
    def test_durations_become_hours(self, raw, hours):
        assert parse_kpi_value("mttd_hours", raw) == hours

    @pytest.mark.parametrize("raw, value", [
        ("target 99%, current 80%", 80), ("95% (target 99%)", 95), ("from 60% to 75%", 75),
        ("88% (Claimed) vs 50.0% (Observed in x.csv)", 50), ("target 95%", 95),
    ])
    def test_the_current_value_is_used(self, raw, value):
        assert parse_kpi_value("mfa_coverage_percentage", raw) == value

    def test_impossible_percentage_is_refused(self):
        data = {**copy.deepcopy(ORG), "operational_kpis": {"mfa_coverage_percentage": "150%"}}
        assert evaluate_operational_kpis(C2M2_SPEC, data) == []
        assert any("150%" in i for i in validate_consistency(C2M2_SPEC, data)["issues"])

    @pytest.mark.parametrize("raw, usd", [
        ("FY2026 budget: $3M", 3e6), ("12% of $50M", 50e6), ("$4M - $6M", 5e6), ("$4-6M", 5e6), ("1.2 million USD", 1.2e6),
        ("$540,000", 540000), ("8500000", 8.5e6), ("none", None),
    ])
    def test_money(self, raw, usd):
        assert parse_money_to_usd(raw) == usd

    @pytest.mark.parametrize("raw, count", [("12 months: 140", 140), ("3 major incidents", 3), ("~1.2k per year", 1200), ("140 in 2025", 140)])
    def test_incident_count(self, raw, count):
        assert parse_incident_count(raw) == count

    def test_time_kpis_in_free_text(self):
        got = parse_metrics_from_text(C2M2_SPEC, "MTTR about 45 minutes; MTTD is 3 days")
        assert got["operational_kpis.mttr_containment_hours"] == "0.75 hrs"
        assert got["operational_kpis.mttd_hours"] == "72 hrs"
        rated = suggest_rating(C2M2_SPEC, json_content={}, interview_notes="MTTR about 45 minutes; MTTD is 3 days")
        assert "72.0 hrs" in str(rated["area_ratings"]) and "0.75 hrs" in str(rated["area_ratings"])


class TestWeights:
    def test_stated_weights_are_held(self):
        out = weights.apply_weight_updates(C2M2_SPEC, {}, practice_updates={"MFA": 20})
        assert out["practice_weights"][find_item(C2M2_SPEC, "MFA").name] == 20.0
        assert sum(out["practice_weights"].values()) == pytest.approx(100)
        out = weights.apply_weight_updates(NIST_CSF_SPEC, {}, domain_updates={"govern": 40})
        assert out["domain_weights"]["govern"] == pytest.approx(40)
        assert sum(out["practice_weights"].values()) == pytest.approx(100)

    @pytest.mark.parametrize("text, preset", [
        ("Our risk profile changed: we are a healthcare company", None),
        ("Update the profile for our cloud-native platform", None),
        ("Set the weight for OT asset inventory to 10%", None),
        ("Use the healthcare weighting preset", "healthcare"),
        ("Switch to the banking profile", "regulated_banking"),
        ("Use equal weights", "equal"),
    ])
    def test_a_sector_selects_a_preset_only_when_weighting_is_meant(self, text, preset):
        assert weights.parse_weight_updates_from_text(C2M2_SPEC, text)["preset"] == preset

    def test_unknown_preset_is_refused(self):
        with pytest.raises(ValueError, match="nonsense"):
            weights.apply_weight_updates(C2M2_SPEC, {}, preset="nonsense")
        save(C2M2_SPEC, example(C2M2_SPEC))
        assert update_assessment(C2M2_SPEC, field_updates={"practice_weights.preset": "nonsense"}, **NO_FILES)["status"] == "ERROR"


class TestProfile:
    @both
    def test_items_and_dimension_rows_may_use_ids_or_aliases(self, spec):
        p = spec.practices[0]
        dims = {f"{k}_current": 2 for k in ("governance", "process", "people", "automation", "metrics")}
        by_id = resolve_profile(spec, {"dimension_assessments": [{spec.item_name_field: p.id, **dims}]})
        assert by_id["overall_current"] == pytest.approx(spec.score_min + (spec.score_max - spec.score_min) / 2)
        by_alias = resolve_profile(spec, {spec.items_key: [{spec.item_name_field: p.aliases[0], "current_score": 2.0}]})
        assert by_alias["overall_current"] == 2.0

    @both
    def test_item_target_dimensions_and_benchmark_are_used(self, spec):
        full = dict.fromkeys(("governance", "process", "people", "automation", "metrics"), 4)
        row = {"id": spec.practices[0].id, "current_score": 1.5, "target_dimensions": full, "industry_benchmark": 2.9}
        got = item_of(spec, {spec.items_key: [row]}, spec.practices[0].id)
        assert (got["target_score"], got["benchmark_score"]) == (spec.score_max, 2.9)

    def test_maturity_history_reaches_the_report(self, output_dir):
        import docx

        from process_toolkit.docgen.generation import create_standard_doc_from_file

        data = example(NIST_CSF_SPEC)
        data.pop("maturity_history", None)
        assert extract_maturity_history(NIST_CSF_SPEC, data) == []
        data["maturity_history"] = [{"period": "2024", "score": 2.1}, {"period": "2025", "score": 0, "status": "current"}]
        data["maturity_history"][1]["score"] = 2.3
        save(NIST_CSF_SPEC, data)
        bundle = generate_chart_bundle(NIST_CSF_SPEC, data)
        assert Path(bundle["maturity_trend"]).is_file()
        history = extract_maturity_history(NIST_CSF_SPEC, data, bundle["profile"])
        assert history[1]["overall_score"] == bundle["profile"]["overall_current"]
        create_standard_doc_from_file("Acme", schema_type="nist_csf")
        text = "\n".join(p.text for p in docx.Document(str(next(output_dir.glob("*.docx")))).paragraphs)
        assert "Maturity Journey & Trend" in text


class TestWorkbook:
    @both
    def test_unedited_round_trip_changes_nothing(self, spec):
        data = save(spec, example(spec))
        saved = copy.deepcopy(data)
        res = import_spreadsheet(spec, export_spreadsheet(spec)["file_path"])
        assert res["persisted"], res["persist_message"]
        out = res["data"]
        before, after = resolve_profile(spec, saved), resolve_profile(spec, out)
        assert [(p["id"], p["current_score"], p["target_score"], p["confidence_label"]) for d in before["domains"] for p in d["practices"]] == \
               [(p["id"], p["current_score"], p["target_score"], p["confidence_label"]) for d in after["domains"] for p in d["practices"]]
        for key in ("observations_and_findings", "actionable_recommendations", "stakeholder_interviews", "roadmap"):
            assert out[key] == saved[key], key
        assert len(out["dimension_assessments"]) == len(saved["dimension_assessments"])
        assert all(not q["evidence_quality"] for q in out["questionnaire_responses"]), "evidence quality was never recorded"

    @both
    @pytest.mark.parametrize("tab_kind", ["questionnaire", "kpi"])
    def test_a_kpi_edited_on_either_tab_is_kept(self, spec, tab_kind):
        save(spec, example(spec))
        path = export_spreadsheet(spec)["file_path"]
        if tab_kind == "kpi":
            edit_workbook(path, "Security KPIs & Risks", "KPI-MFA", 2, 0.99, "0%")
        else:
            tab, qid = next(
                (t["title"], q["id"]) for t in spec.questionnaire_tabs for q in t["items"]
                if q["target_field"].endswith("mfa_coverage_percentage")
            )
            edit_workbook(path, tab[:31], qid, 5, 99)
        out = import_spreadsheet(spec, path)["data"]
        d_key = spec.kpi_domain_map["mfa_coverage_percentage"][0]
        for value in (out["operational_kpis"]["mfa_coverage_percentage"], out[spec.domains_key][d_key]["mfa_coverage_percentage"]):
            assert parse_kpi_value("mfa_coverage_percentage", value) == 99

    @both
    def test_an_edited_score_beats_the_item_dimensions(self, spec):
        save(spec, {**example(spec), "practice_responses": []})  # responses would settle the score
        path = export_spreadsheet(spec)["file_path"]
        p = spec.practices[0]
        edit_workbook(path, "Weights & Practices", p.id, 4, spec.score_max)
        assert item_of(spec, import_spreadsheet(spec, path)["data"], p.id)["current_score"] == spec.score_max

    @both
    @pytest.mark.parametrize("seeded", [True, False])
    def test_inherited_ratings_stay_provisional(self, spec, seeded):
        level = spec.maturity_levels[2]
        save(spec, {**copy.deepcopy(ORG), spec.domains_key: {spec.domains[0].key: {"maturity": level}}})
        out = import_spreadsheet(spec, export_spreadsheet(spec)["file_path"], seed_from_baseline=seeded)["data"]
        rated = [p for p in resolve_profile(spec, out)["domains"][0]["practices"] if p["assessed"]]
        assert rated and all(p["rating_inherited"] for p in rated)

    @both
    def test_dimension_targets_and_target_groups_survive_without_the_saved_file(self, spec):
        keys = ("governance", "process", "people", "automation", "metrics")
        rows = [
            {spec.item_name_field: spec.practices[0].name, "target_group": g, **{f"{k}_current": c for k in keys}, **{f"{k}_target": t for k in keys}}
            for g, c, t in (("SOC", 1.0, 2.0), ("OT", 3.0, 4.0))
        ]
        save(spec, {**copy.deepcopy(ORG), "dimension_assessments": rows})
        out = import_spreadsheet(spec, export_spreadsheet(spec)["file_path"], seed_from_baseline=False)["data"]["dimension_assessments"]
        assert [(r["target_group"], r["people_current"], r["people_target"]) for r in out] == [("SOC", 1.0, 2.0), ("OT", 3.0, 4.0)]

    def test_domain_level_dimension_rows_can_be_edited(self):
        save(NIST_CSF_SPEC, example(NIST_CSF_SPEC))
        path = export_spreadsheet(NIST_CSF_SPEC)["file_path"]
        edit_workbook(path, "5-Dimension Diagnostics", "Govern", 2, 4)
        rows = import_spreadsheet(NIST_CSF_SPEC, path)["data"]["dimension_assessments"]
        assert len(rows) == 6 and rows[0]["current_dimensions"]["governance"] == 4

    @both
    def test_records_are_edited_and_added(self, spec):
        save(spec, example(spec))
        path = export_spreadsheet(spec)["file_path"]
        edit_workbook(path, "Findings", "FIND-01", 2, "Low")
        wb = openpyxl.load_workbook(path)
        ws = wb["Findings"]
        ws.cell(row=ws.max_row, column=4, value="A new finding")
        rm = wb["Roadmap"]
        rm.cell(row=rm.max_row, column=1, value="Phase 1 - Quick Wins (0-90 days)")
        rm.cell(row=rm.max_row, column=2, value="Do the new thing")
        wb["Cover & Guide"]["B9"] = "New Assessor"
        assert wb["Cover & Guide"]["A9"].value == "Assessor"
        wb.save(path)
        out = import_spreadsheet(spec, path)["data"]
        assert out["observations_and_findings"][0]["severity"] == "Low"
        assert (out["observations_and_findings"][-1]["title"], out["observations_and_findings"][-1]["id"]) == ("A new finding", "FIND-06")
        assert out["roadmap"]["phase_1_quick_wins"][-1] == "Do the new thing"
        assert out["document_metadata"]["assessor"] == "New Assessor"

    @both
    def test_new_spend_text_replaces_the_typed_amount(self, spec):
        save(spec, example(spec))
        path = export_spreadsheet(spec)["file_path"]
        qid = next(q["id"] for q in spec.questionnaire_tabs[0]["items"] if q["target_field"].endswith("annual_security_spend_estimate"))
        edit_workbook(path, spec.questionnaire_tabs[0]["title"], qid, 5, "$20M")
        assert import_spreadsheet(spec, path)["data"]["executive_summary"]["annual_security_spend_usd"] == 20_000_000


class TestUpdate:
    @both
    def test_typed_spend_is_not_overwritten_by_the_old_text(self, spec):
        save(spec, example(spec))
        update_assessment(spec, field_updates={"executive_summary.annual_security_spend_usd": 5_000_000}, **NO_FILES)
        es = json_store.load_master_json(spec)["executive_summary"]
        assert (es["annual_security_spend_usd"], es["annual_security_spend_estimate"]) == (5_000_000, "$5,000,000")

    @both
    def test_unknown_item_is_refused_without_saving(self, spec):
        save(spec, example(spec))
        res = update_assessment(spec, item_updates=[{spec.item_name_field: "Banana", "current_score": 2}], **NO_FILES)
        assert res["status"] == "ERROR" and "Banana" in res["error"]
        assert "Banana" not in json.dumps(json_store.load_master_json(spec))

    @both
    def test_dimension_update_moves_the_item_score(self, spec):
        save(spec, {**example(spec), "practice_responses": []})  # responses would settle the score
        p = spec.practices[0]
        dims = dict.fromkeys(("governance", "process", "people", "automation", "metrics"), 4)
        update_assessment(spec, dimension_updates=[{spec.item_name_field: p.id, **dims}], **NO_FILES)
        assert item_of(spec, json_store.load_master_json(spec), p.id)["current_score"] == spec.score_max

    @both
    def test_kpi_set_by_domain_path_updates_both_copies(self, spec):
        save(spec, example(spec))
        d_key = spec.kpi_domain_map["mfa_coverage_percentage"][0]
        update_assessment(spec, field_updates={f"{spec.domains_key}.{d_key}.mfa_coverage_percentage": "97%"}, **NO_FILES)
        assert json_store.load_master_json(spec)["operational_kpis"]["mfa_coverage_percentage"] == "97%"

    def test_level_names_are_normalized_and_used_ids_are_not_repeated(self):
        save(C2M2_SPEC, example(C2M2_SPEC))
        update_assessment(
            C2M2_SPEC,
            field_updates={"c2m2_domains.risk_management.maturity": "mil3"},
            findings_to_add=[{"id": "FIND-01", "title": "Something else"}, {"id": "FIND-02", "severity": "Low"}],
            **NO_FILES,
        )
        data = json_store.load_master_json(C2M2_SPEC)
        ids = [f["id"] for f in data["observations_and_findings"]]
        assert data["c2m2_domains"]["risk_management"]["maturity"] == "MIL3"
        assert len(ids) == len(set(ids)) == 6
        assert data["observations_and_findings"][1]["severity"] == "Low"

    @both
    def test_schema_violation_is_reported_not_raised(self, spec):
        msg = json_store.persist_final_json(spec, {**copy.deepcopy(ORG), "scopes": "not a list", "executive_summary": {"executive_takeaway": "x"}})
        assert msg.startswith("ERROR") and "scopes" in msg

    def test_disclaimer_is_not_an_endorsement_claim(self):
        def issues(text):
            return validate_consistency(NIST_CSF_SPEC, {**ORG, "executive_summary": {"executive_takeaway": text}})["issues"]

        assert issues("We are not NIST Certified and make no such claim.") == []
        assert issues("This is not a draft. We are NIST Certified.") != []

    def test_text_benefits_are_ranked(self):
        recs = [{"id": "A", "priority": "P1", "benefit_expected_usd": 1000}, {"id": "B", "priority": "P1", "benefit_expected_usd": "$540,000"}]
        assert [r["id"] for r in rank_recommendations_by_profile(C2M2_SPEC, {"actionable_recommendations": recs})] == ["B", "A"]


class TestInterview:
    @both
    def test_first_answer_is_saved(self, spec):
        res = record_interview_response(spec, step_id="org_and_scope", answer_text="We are Acme Power, covering IT and OT.")
        assert res.get("action_status") == "RECORDED_ANSWER", res
        assert json_store.load_master_json(spec)["document_metadata"]["organization_name"] == "Acme Power"

    @both
    def test_a_later_answer_replaces_not_known(self, spec):
        record_interview_response(spec, response_status="start", organization_name="Acme")
        record_interview_response(spec, step_id="spend_and_exposure", response_status="unknown")
        assert next_assessment_question(spec)["not_known_steps"] == ["spend_and_exposure"]
        record_interview_response(spec, step_id="spend_and_exposure", answer_text="About $9M a year")
        assert next_assessment_question(spec)["not_known_steps"] == []

    @both
    def test_unknown_step_is_refused(self, spec):
        assert record_interview_response(spec, step_id="bogus", answer_text="x")["status"] == "ERROR"

    @pytest.mark.parametrize("spec, term, steps", [
        (NIST_CSF_SPEC, "DE", 1), (NIST_CSF_SPEC, "ID", 1), (NIST_CSF_SPEC, "Protect", 2), (NIST_CSF_SPEC, "GV.SC", 1),
        (C2M2_SPEC, "RISK", 1), (C2M2_SPEC, "ot", 1), (C2M2_SPEC, "backup", 1),
    ])
    def test_scope_selects_only_the_named_areas(self, spec, term, steps):
        assert next_assessment_question(spec, scope_areas=[term])["total_steps"] == steps + 1  # plus organization

    def test_not_applicable_step_removes_only_the_categories_it_covers(self):
        save(NIST_CSF_SPEC, example(NIST_CSF_SPEC))
        record_interview_response(NIST_CSF_SPEC, step_id="protect_data_platform", response_status="n/a")
        record_interview_response(NIST_CSF_SPEC, step_id="recover_resilience", response_status="not_known")
        assert record_interview_response(NIST_CSF_SPEC, response_status="finalize")["status"] == "FINALIZED"
        data = json_store.load_master_json(NIST_CSF_SPEC)
        ids = {c["id"] for c in data["category_assessments"]}
        assert {"PR.AA", "PR.AT"} <= ids and not ids & {"PR.DS", "PR.PS", "PR.IR"}
        gaps = next(f for f in data["observations_and_findings"] if f["id"] == "FIND-UNKNOWN-GAPS")
        assert "RECOVER" in gaps["description"]

    def test_an_answer_that_says_exclude_does_not_change_the_scope(self):
        save(NIST_CSF_SPEC, example(NIST_CSF_SPEC))
        record_interview_response(
            NIST_CSF_SPEC, step_id="detect_monitoring", answer_text="Board reports exclude Protect and Detect.",
            findings_to_add=[{"title": "Reporting gap"}],
        )
        assert set(json_store.load_master_json(NIST_CSF_SPEC)["csf_functions"]) == {d.key for d in NIST_CSF_SPEC.domains}


class TestEtl:
    @both
    def test_records_sharing_an_id_across_chunks_stay_linked(self, spec):
        def chunk(n):
            return {
                "observations_and_findings": [{"id": "FIND-01", "title": f"Finding {n}"}],
                "actionable_recommendations": [{"id": "REC-01", "title": f"Fix {n}", "finding_id": "FIND-01"}],
                "roadmap": {"phase_1_quick_wins": [f"REC-01: Fix {n}"]},
            }

        res = etl_merge_extractions(spec, [copy.deepcopy(ORG), chunk(1), chunk(2), chunk(2)], expected_chunk_count=6)
        data = res["data"]
        assert [(f["id"], f["title"]) for f in data["observations_and_findings"]] == [("FIND-01", "Finding 1"), ("FIND-02", "Finding 2")]
        assert [(r["id"], r["finding_id"]) for r in data["actionable_recommendations"]] == [("REC-01", "FIND-01"), ("REC-02", "FIND-02")]
        assert data["roadmap"]["phase_1_quick_wins"] == ["REC-01: Fix 1", "REC-02: Fix 2"]
        assert "4 of 6" in res["chunk_coverage_warning"]

    @both
    def test_null_sections_are_treated_as_empty(self, spec):
        frag = {**copy.deepcopy(ORG), "executive_summary": None, spec.domains_key: None, "roadmap": None}
        base = {**frag, "observations_and_findings": [{"title": "Gap"}]}
        assert etl_merge_extractions(spec, [frag], base_data=base)["status"] == "SUCCESS"

    def test_csv_rates_count_only_relevant_rows(self, tmp_path):
        vulns = tmp_path / "v.csv"
        vulns.write_text("cve_id,severity,within_sla\n1,Critical,No\n2,Critical,No\n3,Low,Yes\n4,Low,Yes\n")
        assert extract_csv_cyber_telemetry_hints(str(vulns))["observed_critical_vuln_patch_sla_pct"] == 0.0
        users = tmp_path / "u.csv"
        users.write_text("user,mfa_enabled\na,Yes\nb,Yes\nc,N/A\n")
        assert extract_csv_cyber_telemetry_hints(str(users))["observed_mfa_coverage_pct"] == 100.0

    def test_two_exports_that_disagree_are_not_called_narrative(self):
        hints = {"a.csv": {"observed_mfa_coverage_pct": 80.0}, "b.csv": {"observed_mfa_coverage_pct": 60.0}}
        res = etl_merge_extractions(C2M2_SPEC, [copy.deepcopy(ORG)], csv_telemetry_hints=hints, persist=False)
        assert "exports disagree" in res["conflicts_detected"][0]
        assert parse_kpi_value("mfa_coverage_percentage", res["data"]["operational_kpis"]["mfa_coverage_percentage"]) == 80

    def test_files_that_do_not_fit_are_named(self, tmp_path):
        source = tmp_path / "in"
        source.mkdir()
        (source / "a.txt").write_text("x" * 9000)
        (source / "b.txt").write_text("y" * 100)
        res = inspect_directory_assets(NIST_CSF_SPEC, str(source), max_chars=5000)
        assert res["files_not_fully_read"] == ["a.txt", "b.txt"] and "b.txt" in res["message"]


class TestDeck:
    @both
    def test_everything_stays_on_the_slide_and_the_trend_is_included(self, spec):
        from pptx import Presentation

        from process_toolkit.docgen.presentation import create_executive_deck

        data = example(spec)
        data["maturity_history"] = [{"period": "2024", "score": 1.5}, {"period": "2025", "score": 2.0}]
        save(spec, data)
        prs = Presentation(create_executive_deck("Acme", schema_type=spec.schema_type))
        texts = []
        for slide in prs.slides:
            for shape in slide.shapes:
                assert shape.left >= 0 and shape.left + shape.width <= prs.slide_width + 10
                assert shape.top >= 0 and shape.top + shape.height <= prs.slide_height + 10
                if shape.has_text_frame:
                    texts.append(shape.text_frame.text)
            radar = [s for s in slide.shapes if s.shape_type == 13]
            tables = [s for s in slide.shapes if s.has_table]
            assert not (radar and tables) or radar[0].left + radar[0].width <= tables[0].left
        assert "Maturity Trend" in texts

    @both
    def test_sample_summary_quotes_the_computed_scores(self, spec):
        data = example(spec)
        profile, summary = resolve_profile(spec, data), data["executive_summary"]
        for key in ("current", "target", "benchmark"):
            assert f"{profile[f'overall_{key}']:.2f}/" in summary["executive_takeaway"]
        assert summary["industry_benchmark_score"] == profile["overall_benchmark"]


@pytest.mark.parametrize("framework, unknown, known", [("c2m2", "TVM", "THREAT"), ("nist_csf", "Zebra", "Protect (PR.AA)")])
def test_interview_reports_scope_names_it_does_not_recognise(framework, unknown, known):
    from process_toolkit.c2m2.taxonomy import C2M2_SPEC
    from process_toolkit.cyber_maturity.interview import _unrecognized_scope
    from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

    spec = C2M2_SPEC if framework == "c2m2" else NIST_CSF_SPEC
    assert _unrecognized_scope(spec, [unknown]) == [unknown]
    assert _unrecognized_scope(spec, [known, unknown]) == [unknown]
    assert _unrecognized_scope(spec, [known]) == []
    assert _unrecognized_scope(spec, ["Full framework"]) == _unrecognized_scope(spec, None) == []


def test_practice_self_evaluation_sample_saves_responses_without_a_score():
    from pathlib import Path
    from process_toolkit.c2m2.spreadsheet import import_c2m2_spreadsheet

    package = Path(__file__).resolve().parents[4] / "samples/GCP/ProcessEngineering/examples/TestSamples/C2M2/GridCore_Energy_Baseline"
    result = import_c2m2_spreadsheet(str(package / "06_practice_self_evaluation.xlsx"), persist=False, seed_from_baseline=False)
    assert [r["id"] for r in result["data"]["practice_responses"]] == ["ASSET-1a", "THREAT-1a", "ACCESS-2a"]
    assert not any(row.get("current_score") for row in result["data"]["practice_assessments"])
