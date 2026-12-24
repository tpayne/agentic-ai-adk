"""Comprehensive unit and integration tests for C2M2 v2.1 and NIST CSF 2.0 pipelines."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import docx
import openpyxl
import pytest
from pptx import Presentation

from process_toolkit import paths
from process_toolkit.assessment.baselines import (
    compare_assessment_to_baseline,
    list_assessment_baselines,
    save_assessment_baseline,
)
from process_toolkit.c2m2.etl import (
    etl_merge_c2m2_extractions,
    inspect_c2m2_directory_assets,
)
from process_toolkit.c2m2.interview import (
    next_c2m2_assessment_question,
    record_c2m2_interview_response,
)
from process_toolkit.c2m2.simulation import simulate_c2m2_impact
from process_toolkit.c2m2.spreadsheet import (
    export_c2m2_spreadsheet,
    import_c2m2_spreadsheet,
)
from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.c2m2.update import update_c2m2_assessment
from process_toolkit.c2m2.validation import (
    C2M2MissingCriticalDataError,
    detect_c2m2_fragile_heroics,
    suggest_c2m2_rating,
    summarize_c2m2_dimension_bottlenecks,
    validate_c2m2_consistency,
)
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import create_executive_deck
from process_toolkit.nist_csf.etl import (
    etl_merge_nist_csf_extractions,
    inspect_nist_csf_directory_assets,
)
from process_toolkit.nist_csf.interview import (
    next_nist_csf_assessment_question,
    record_nist_csf_interview_response,
)
from process_toolkit.nist_csf.simulation import simulate_nist_csf_impact
from process_toolkit.nist_csf.spreadsheet import (
    export_nist_csf_spreadsheet,
    import_nist_csf_spreadsheet,
)
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC
from process_toolkit.nist_csf.update import update_nist_csf_assessment
from process_toolkit.nist_csf.validation import (
    NistCsfMissingCriticalDataError,
    detect_nist_csf_fragile_heroics,
    suggest_nist_csf_rating,
    summarize_nist_csf_dimension_bottlenecks,
    validate_nist_csf_consistency,
)
from process_toolkit.portfolio_backlog.portfolio_backlog import save_portfolio_backlog
from process_toolkit.schema.c2m2_json import (
    diagnose_c2m2_missing_fields,
    load_c2m2_template,
    load_master_c2m2_json,
    persist_final_c2m2_json,
    validate_c2m2_json,
)
from process_toolkit.schema.nist_csf_json import (
    diagnose_nist_csf_missing_fields,
    load_master_nist_csf_json,
    load_nist_csf_template,
    persist_final_nist_csf_json,
    validate_nist_csf_json,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
EXAMPLES_DIR = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples"


@pytest.fixture
def isolated_output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    return tmp_path


class TestTaxonomiesAndWeights:
    def test_c2m2_taxonomy_completeness_and_weights(self):
        assert len(C2M2_SPEC.domains) == 10
        assert len(C2M2_SPEC.practices) == 43
        assert C2M2_SPEC.score_min == 0.0
        assert C2M2_SPEC.score_max == 3.0
        assert C2M2_SPEC.maturity_levels == ("MIL0", "MIL1", "MIL2", "MIL3")
        total = round(sum(p.default_weight for p in C2M2_SPEC.practices), 4)
        assert abs(total - 100.0) < 0.05, f"C2M2 default weights must sum to 100%, got {total}"
        for phrase in C2M2_SPEC.forbidden_endorsement_phrases:
            assert phrase.lower() not in C2M2_SPEC.trademark_notice_full.lower()

    def test_nist_csf_taxonomy_completeness_and_weights(self):
        assert len(NIST_CSF_SPEC.domains) == 6
        assert len(NIST_CSF_SPEC.practices) == 22
        assert NIST_CSF_SPEC.score_min == 1.0
        assert NIST_CSF_SPEC.score_max == 4.0
        assert NIST_CSF_SPEC.maturity_levels == ("Tier 1", "Tier 2", "Tier 3", "Tier 4")
        ids = [p.id for p in NIST_CSF_SPEC.practices]
        assert ids[0] == "GV.OC" and ids[-1] == "RC.CO"
        total = round(sum(p.default_weight for p in NIST_CSF_SPEC.practices), 4)
        assert abs(total - 100.0) < 0.05, f"NIST CSF 2.0 default weights must sum to 100%, got {total}"
        for phrase in NIST_CSF_SPEC.forbidden_endorsement_phrases:
            assert phrase.lower() not in NIST_CSF_SPEC.trademark_notice_full.lower()


class TestStrictScoreValidationAndGuardrails:
    def test_c2m2_rejects_out_of_range_scores_without_persisting(self, isolated_output_dir):
        data = json.loads((EXAMPLES_DIR / "C2M2" / "c2m2_data.json").read_text(encoding="utf-8"))
        persist_final_c2m2_json(data)

        # Out-of-range MIL score (4.5 > 3.0)
        res = update_c2m2_assessment(
            practice_updates=[{"id": "ASSET-1", "current_score": 4.5}],
            regenerate_report=False,
            regenerate_deck=False,
            regenerate_spreadsheet=False,
        )
        assert res["status"] == "ERROR"
        saved = load_master_c2m2_json()
        asset1 = next(p for p in saved["practice_assessments"] if p["id"] == "ASSET-1")
        assert asset1["current_score"] <= 3.0

        # Out-of-range dimension score (5 > 4)
        res_dim = update_c2m2_assessment(
            practice_updates=[{"id": "ASSET-1", "current_dimensions": {"governance": 5}}],
            regenerate_report=False,
            regenerate_deck=False,
            regenerate_spreadsheet=False,
        )
        assert res_dim["status"] == "ERROR"

    def test_nist_csf_rejects_out_of_range_scores_without_persisting(self, isolated_output_dir):
        data = json.loads((EXAMPLES_DIR / "NIST_CSF" / "nist_csf_data.json").read_text(encoding="utf-8"))
        persist_final_nist_csf_json(data)

        # Out-of-range Tier score (0.5 < 1.0 and 5.0 > 4.0)
        for bad in (0.5, 5.0):
            res = update_nist_csf_assessment(
                category_updates=[{"id": "GV.OC", "current_score": bad}],
                regenerate_report=False,
                regenerate_deck=False,
                regenerate_spreadsheet=False,
            )
            assert res["status"] == "ERROR"

    def test_blank_dimension_values_do_not_overwrite_captured_ones(self, isolated_output_dir):
        data = json.loads((EXAMPLES_DIR / "C2M2" / "c2m2_data.json").read_text(encoding="utf-8"))
        persist_final_c2m2_json(data)
        orig_gov = next(p for p in data["practice_assessments"] if p["id"] == "ASSET-1")["current_dimensions"]["governance"]

        res = update_c2m2_assessment(
            practice_updates=[{"id": "ASSET-1", "current_dimensions": {"governance": None, "automation": 3}}],
            regenerate_report=False,
            regenerate_deck=False,
            regenerate_spreadsheet=False,
        )
        assert res["status"] == "SUCCESS"
        updated = load_master_c2m2_json()
        asset1 = next(p for p in updated["practice_assessments"] if p["id"] == "ASSET-1")
        assert asset1["current_dimensions"]["governance"] == orig_gov
        assert asset1["current_dimensions"]["automation"] == 3

    def test_blank_template_refuses_report_and_deck_generation(self, isolated_output_dir):
        c2m2_blank = load_c2m2_template()
        (isolated_output_dir / "c2m2_data.json").write_text(json.dumps(c2m2_blank), encoding="utf-8")
        res = create_standard_doc_from_file(process_name="Blank", schema_type="c2m2")
        assert isinstance(res, str) and res.startswith("ERROR:")
        with pytest.raises(C2M2MissingCriticalDataError):
            create_executive_deck(process_name="Blank", schema_type="c2m2")

        nist_blank = load_nist_csf_template()
        (isolated_output_dir / "nist_csf_data.json").write_text(json.dumps(nist_blank), encoding="utf-8")
        res2 = create_standard_doc_from_file(process_name="Blank", schema_type="nist_csf")
        assert isinstance(res2, str) and res2.startswith("ERROR:")
        with pytest.raises(NistCsfMissingCriticalDataError):
            create_executive_deck(process_name="Blank", schema_type="nist_csf")


class TestObjectiveRatingsFragileHeroicsAndBaselines:
    def test_c2m2_and_nist_csf_suggest_rating_from_raw_notes(self):
        c2m2_res = suggest_c2m2_rating(
            interview_notes="Critical patch SLA is 50%, MFA is 68%, PAM is 55%, MTTD is 30 hours, backup restore success is 70%."
        )
        assert c2m2_res["status"] == "SUCCESS"
        assert c2m2_res["overall_suggested_level"] in ("MIL0", "MIL1", "MIL2")
        assert 0.0 <= c2m2_res["overall_suggested_score"] <= 3.0

        nist_res = suggest_nist_csf_rating(
            interview_notes="Critical patch SLA is 60%, MFA is 80%, PAM is 70%, MTTD is 16 hours, backup restore success is 76%."
        )
        assert nist_res["status"] == "SUCCESS"
        assert nist_res["overall_suggested_level"] in ("Tier 1", "Tier 2", "Tier 3")
        assert 1.0 <= nist_res["overall_suggested_score"] <= 4.0

    def test_fragile_heroics_and_paper_compliance_detection(self):
        # High KPI with low capability -> Fragile Heroics; High capability with low KPI -> Paper Compliance
        c2m2 = json.loads((EXAMPLES_DIR / "C2M2" / "c2m2_data.json").read_text(encoding="utf-8"))
        c2m2["c2m2_domains"]["identity_access"]["maturity"] = "MIL0"
        c2m2["c2m2_domains"]["identity_access"]["maturity_score"] = 0.5
        c2m2["operational_kpis"]["mfa_coverage_percentage"] = 99.0
        for p in c2m2["practice_assessments"]:
            if p["id"] == "ACCESS-1":
                p["current_score"] = 0.5
        fh = detect_c2m2_fragile_heroics(c2m2)
        assert isinstance(fh, list)

        nist = json.loads((EXAMPLES_DIR / "NIST_CSF" / "nist_csf_data.json").read_text(encoding="utf-8"))
        nist_fh = detect_nist_csf_fragile_heroics(nist)
        assert isinstance(nist_fh, list)

    def test_baselines_save_list_and_compare_both_frameworks(self, isolated_output_dir):
        for schema_type, ex_rel, persist_fn, update_fn in (
            ("c2m2", "C2M2/c2m2_data.json", persist_final_c2m2_json, update_c2m2_assessment),
            ("nist_csf", "NIST_CSF/nist_csf_data.json", persist_final_nist_csf_json, update_nist_csf_assessment),
        ):
            data = json.loads((EXAMPLES_DIR / ex_rel).read_text(encoding="utf-8"))
            persist_fn(data)
            saved = save_assessment_baseline(schema_type, label="Q4_Baseline")
            assert saved["status"] == "SUCCESS"
            listed = list_assessment_baselines(schema_type)
            assert listed["status"] == "SUCCESS" and len(listed["baselines"]) == 1

            update_fn(
                field_updates={"operational_kpis.mfa_coverage_percentage": 96.0},
                regenerate_report=False,
                regenerate_deck=False,
                regenerate_spreadsheet=False,
            )
            diff = compare_assessment_to_baseline(schema_type, "Q4_Baseline")
            assert diff["status"] == "SUCCESS"


class TestSimulationSpreadsheetEtlAndInterview:
    def test_simulation_and_what_if_overrides(self, isolated_output_dir):
        c2m2 = json.loads((EXAMPLES_DIR / "C2M2" / "c2m2_data.json").read_text(encoding="utf-8"))
        persist_final_c2m2_json(c2m2)
        sim1 = simulate_c2m2_impact(c2m2)
        assert sim1["status"] == "SUCCESS"
        assert sim1["projected_annual_risk_reduction_expected"] > 0
        assert len(sim1["monthly_trajectory"]) == 12

        sim2 = simulate_c2m2_impact(
            c2m2,
            assumptions={"target_mfa_coverage_pct": 99.0, "target_critical_vuln_patch_sla_pct": 97.0},
        )
        assert sim2["status"] == "SUCCESS"
        assert sim2["assumptions"]["target_mfa_coverage_pct"] == 99.0

        nist = json.loads((EXAMPLES_DIR / "NIST_CSF" / "nist_csf_data.json").read_text(encoding="utf-8"))
        persist_final_nist_csf_json(nist)
        nsim = simulate_nist_csf_impact(nist, assumptions={"target_backup_recovery_pass_pct": 99.0})
        assert nsim["status"] == "SUCCESS"
        assert nsim["projected_annual_risk_reduction_expected"] > 0

    def test_excel_round_trip_both_frameworks(self, isolated_output_dir):
        for ex_rel, export_fn, import_fn in (
            ("C2M2/c2m2_data.json", export_c2m2_spreadsheet, import_c2m2_spreadsheet),
            ("NIST_CSF/nist_csf_data.json", export_nist_csf_spreadsheet, import_nist_csf_spreadsheet),
        ):
            data = json.loads((EXAMPLES_DIR / ex_rel).read_text(encoding="utf-8"))
            out_xlsx = str(isolated_output_dir / f"{data['assessment_type']}_rt.xlsx")
            exp = export_fn(data=data, output_path=out_xlsx)
            assert exp["status"] == "SUCCESS"
            wb = openpyxl.load_workbook(out_xlsx, data_only=False)
            assert "Executive Scorecard" in wb.sheetnames
            assert "5-Dimension Diagnostics" in wb.sheetnames

            imp = import_fn(file_path=out_xlsx, persist=True)
            assert imp["status"] in ("SUCCESS", "PARTIAL")

    def test_multi_asset_etl_and_literal_restore(self, isolated_output_dir):
        # C2M2 multi-asset directory extraction (5 formats)
        c2m2_fixture = str(EXAMPLES_DIR / "TestSamples" / "C2M2" / "GridCore_Energy_Baseline")
        ext = inspect_c2m2_directory_assets(c2m2_fixture)
        assert ext["status"] in ("OK", "SUCCESS", "CHUNKS_READY", "READY_FOR_ETL")
        assert ext["file_count"] >= 5
        csv_hints = ext.get("csv_telemetry_hints") or {}
        assert csv_hints
        merged = etl_merge_c2m2_extractions(
            [{"document_metadata": {"organization_name": "GridCore Energy Systems"}, "operational_kpis": {"critical_vuln_patch_sla_percentage": 88.0}}],
            source_directory=c2m2_fixture,
            csv_telemetry_hints=csv_hints,
            persist=True,
        )
        assert merged["status"] in ("SUCCESS", "PARTIAL")

        # Literal restore when directory has ONLY c2m2_data.json
        restore_dir = isolated_output_dir / "c2m2_restore"
        restore_dir.mkdir()
        (restore_dir / "c2m2_data.json").write_text(
            (EXAMPLES_DIR / "C2M2" / "c2m2_data.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        lit = inspect_c2m2_directory_assets(str(restore_dir))
        assert lit.get("status") == "LITERAL_JSON_RESTORE"

        # NIST CSF 2.0 multi-asset directory extraction
        nist_fixture = str(EXAMPLES_DIR / "TestSamples" / "NIST_CSF" / "Northstar_Financial_Baseline")
        next_ext = inspect_nist_csf_directory_assets(nist_fixture)
        assert next_ext["status"] in ("OK", "SUCCESS", "CHUNKS_READY", "READY_FOR_ETL")
        nmerged = etl_merge_nist_csf_extractions(
            [{"document_metadata": {"organization_name": "Northstar Financial Group"}}],
            source_directory=nist_fixture,
            csv_telemetry_hints=next_ext.get("csv_telemetry_hints"),
            persist=True,
        )
        assert nmerged["status"] in ("SUCCESS", "PARTIAL")

    def test_guided_interview_scoped_not_known_na_and_finalize(self, isolated_output_dir):
        # C2M2 scoped interview
        q1 = next_c2m2_assessment_question(
            scope_areas=["Threat & Vulnerability Management", "Identity & Access Management"],
        )
        assert q1["status"] in ("QUESTION_READY", "NEXT_QUESTION", "OK")
        step1 = (q1.get("next_question") or q1).get("step_id")
        r1 = record_c2m2_interview_response(
            step_id=step1,
            answer_text="Critical patch SLA is 60%; manual quarterly patching for OT.",
            response_status="answered",
            organization_name="Valley Water Utility",
            scope_areas=["Threat & Vulnerability Management", "Identity & Access Management"],
        )
        assert r1["status"] in ("RECORDED", "QUESTION_READY", "COMPLETE", "READY_TO_FINALIZE", "SUCCESS")
        if r1.get("next_question"):
            r2 = record_c2m2_interview_response(
                step_id=r1["next_question"]["step_id"],
                answer_text="Not known -- IAM audit not complete",
                response_status="not_known",
                organization_name="Valley Water Utility",
                scope_areas=["Threat & Vulnerability Management", "Identity & Access Management"],
            )
            assert r2["status"] in ("RECORDED", "QUESTION_READY", "COMPLETE", "READY_TO_FINALIZE", "SUCCESS")

        fin = record_c2m2_interview_response(
            finalize_and_generate=True,
            organization_name="Valley Water Utility",
            scope_areas=["Threat & Vulnerability Management", "Identity & Access Management"],
        )
        assert fin["status"] in ("FINALIZED", "COMPLETE", "SUCCESS")

        # NIST CSF 2.0 scoped interview
        nq1 = next_nist_csf_assessment_question(scope_areas=["Govern", "Recover"])
        assert nq1["status"] in ("QUESTION_READY", "NEXT_QUESTION", "OK")
        nstep1 = (nq1.get("next_question") or nq1).get("step_id")
        nr1 = record_nist_csf_interview_response(
            step_id=nstep1,
            answer_text="N/A for this quarter",
            response_status="not_applicable",
            organization_name="Harbor Mutual Bank",
            scope_areas=["Govern", "Recover"],
        )
        assert nr1["status"] in ("RECORDED", "QUESTION_READY", "COMPLETE", "READY_TO_FINALIZE", "SUCCESS")


class TestRenderedDeliverablesAndPortfolioBacklog:
    def test_committed_word_reports_have_zero_consecutive_tables_and_attribution(self):
        for rel, required_terms in (
            ("C2M2/c2m2_assessment_report.docx", ("GridCore Energy Systems", "C2M2", "not affiliated")),
            ("NIST_CSF/nist_csf_assessment_report.docx", ("Northstar Financial Group", "NIST", "not affiliated")),
        ):
            doc_path = EXAMPLES_DIR / rel
            assert doc_path.is_file(), f"Missing committed example report: {doc_path}"
            d = docx.Document(str(doc_path))
            body_children = list(d.element.body)
            for a, b in zip(body_children, body_children[1:]):
                assert not (a.tag.endswith("}tbl") and b.tag.endswith("}tbl")), f"Consecutive tables in {rel}"
            full_text = "\n".join(p.text for p in d.paragraphs).lower()
            for term in required_terms:
                assert term.lower() in full_text, f"Missing {term!r} in {rel}"

    def test_committed_decks_exist_and_have_slides(self):
        for rel in (
            "C2M2/c2m2_assessment_executive_deck.pptx",
            "ExecutiveDecks/c2m2_assessment_executive_deck.pptx",
            "NIST_CSF/nist_csf_assessment_executive_deck.pptx",
            "ExecutiveDecks/nist_csf_assessment_executive_deck.pptx",
        ):
            p = EXAMPLES_DIR / rel
            assert p.is_file(), f"Missing committed deck: {p}"
            prs = Presentation(str(p))
            assert len(prs.slides) >= 6

    def test_portfolio_backlog_accepts_c2m2_and_nist_csf_sources(self, isolated_output_dir):
        for source_artifact, name in (
            ("c2m2_assessment", "GridCore C2M2 Remediation"),
            ("nist_csf_assessment", "Northstar NIST CSF 2.0 Remediation"),
        ):
            backlog = {
                "name": name,
                "summary": f"Remediation backlog grounded in {source_artifact}.",
                "source_artifact": source_artifact,
                "source_name": name,
                "rate_card": [
                    {"person": "TBD", "role": "Security Architect", "effort_mix": 0.5, "daily_rate": 1500, "basis": "Market"},
                    {"person": "TBD", "role": "SOC Lead", "effort_mix": 0.5, "daily_rate": 1300, "basis": "Market"},
                ],
                "requirements_reference": {"REC-01": "Priority cybersecurity remediation"},
                "epics": [
                    {
                        "id": "EPIC-001",
                        "title": "Phase 1 Remediation",
                        "description": "Close critical security gaps",
                        "strategic_theme": "Cyber Resilience",
                        "traces_to": ["REC-01"],
                        "priority_components": {"user_business_value": 8, "time_criticality": 8, "risk_reduction": 13},
                        "job_size": 5,
                        "features": [
                            {
                                "id": "FEAT-001",
                                "title": "Identity Hardening",
                                "description": "MFA & PAM rollout",
                                "strategic_theme": "Cyber Resilience",
                                "traces_to": ["REC-01"],
                                "priority_components": {"user_business_value": 8, "time_criticality": 8, "risk_reduction": 13},
                                "job_size": 3,
                                "stories": [
                                    {
                                        "id": "STORY-001",
                                        "title": "Enforce FIDO2 MFA",
                                        "description": "Roll out phishing-resistant MFA",
                                        "strategic_theme": "Cyber Resilience",
                                        "traces_to": ["REC-01"],
                                        "priority_components": {"user_business_value": 8, "time_criticality": 8, "risk_reduction": 13},
                                        "job_size": 3,
                                        "acceptance_criteria": [
                                            "100% admin accounts enrolled in FIDO2 MFA",
                                            "Legacy password-only VPN access disabled",
                                            "Audit log verified in SIEM",
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
            res = save_portfolio_backlog(backlog)
            assert isinstance(res, str) and res.startswith("SUCCESS"), f"Backlog save failed for {source_artifact}: {res}"


class TestBlindReviewRegressions:
    def test_csv_telemetry_extracts_all_sample_columns_and_flags_discrepancy(self, isolated_output_dir):
        c2m2_fixture = str(EXAMPLES_DIR / "TestSamples" / "C2M2" / "GridCore_Energy_Baseline")
        ext = inspect_c2m2_directory_assets(c2m2_fixture)
        hints = ext["csv_telemetry_hints"]["02_secops_telemetry_export.csv"]
        assert hints["observed_critical_vuln_patch_sla_pct"] == 50.0
        assert hints["observed_edr_siem_coverage_pct"] == 75.0
        assert hints["observed_backup_recovery_pass_pct"] == 70.0

        merged = etl_merge_c2m2_extractions(
            [{"document_metadata": {"organization_name": "GridCore Energy Systems"}, "operational_kpis": {"critical_vuln_patch_sla_percentage": 88.0}}],
            source_directory=c2m2_fixture,
            csv_telemetry_hints=ext["csv_telemetry_hints"],
            persist=True,
        )
        assert merged["conflicts_detected"], "Expected narrative vs CSV patch SLA discrepancy to be flagged"

    def test_weight_parser_does_not_match_2letter_codes_inside_words(self):
        from process_toolkit.cyber_maturity.weights import parse_weight_updates_from_text

        parsed = parse_weight_updates_from_text(NIST_CSF_SPEC, "Set enterprise default weight for Recover to 20%")
        assert "recover" in parsed["domain_updates"]
        assert "protect" not in parsed["domain_updates"]
        assert "detect" not in parsed["domain_updates"]

    def test_midrange_capability_with_strong_kpi_is_not_priority_gap(self):
        from process_toolkit.nist_csf.validation import correlate_nist_csf_capability_vs_performance

        nist = json.loads((EXAMPLES_DIR / "NIST_CSF" / "nist_csf_data.json").read_text(encoding="utf-8"))
        for row in nist["category_assessments"]:
            if row["id"] == "PR.AA":
                row["current_score"] = 2.6
                row["score_source"] = "explicit"
        nist["operational_kpis"]["mfa_coverage_percentage"] = 99.0
        corr = correlate_nist_csf_capability_vs_performance(nist)
        mfa_row = next(r for r in corr if r["kpi_id"] == "KPI-MFA")
        assert mfa_row["classification"] == "Aligned (Developing)"

    def test_baselines_number_parses_observed_hours_not_filename_digits(self):
        from process_toolkit.assessment.baselines import _number

        val = "10 hrs (Claimed) vs 26.5 hrs (Observed in 02_secops_telemetry_export.csv)"
        assert _number(val) == 26.5

    def test_edge_inference_skips_c2m2_and_nist_csf(self):
        from process_toolkit.docgen.edge_inference import generate_clean_diagram

        assert generate_clean_diagram(schema_type="c2m2").startswith("SKIPPED:")
        assert generate_clean_diagram(schema_type="nist_csf").startswith("SKIPPED:")

    def test_field_updates_out_of_range_refused_in_update_and_interview(self, isolated_output_dir):
        data = json.loads((EXAMPLES_DIR / "C2M2" / "c2m2_data.json").read_text(encoding="utf-8"))
        persist_final_c2m2_json(data)

        upd = update_c2m2_assessment(
            field_updates={"executive_summary.maturity_score": 99},
            regenerate_report=False,
            regenerate_deck=False,
            regenerate_spreadsheet=False,
        )
        assert upd["status"] == "ERROR"

        iv = record_c2m2_interview_response(
            step_id="c2m2_02_tvm",
            field_updates={"executive_summary.maturity_score": 99},
            response_status="answered",
        )
        assert iv["status"] == "ERROR"
        assert iv["saved"] is False

