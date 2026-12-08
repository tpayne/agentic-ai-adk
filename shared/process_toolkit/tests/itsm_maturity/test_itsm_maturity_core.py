"""Comprehensive unit tests for the Vendor-Neutral ITSM Maturity Assessment toolkit."""

import json
import os
from pathlib import Path

import openpyxl
import pytest

from process_toolkit import paths
from process_toolkit.docgen.itsm_maturity_charts import resolve_itsm_maturity_profile
from process_toolkit.itsm_maturity.etl import (
    etl_merge_itsm_maturity_extractions,
    inspect_itsm_maturity_directory_assets,
)
from process_toolkit.itsm_maturity.simulation import simulate_itsm_maturity_impact
from process_toolkit.itsm_maturity.spreadsheet import (
    _eval_choice_maturity_formula,
    _eval_numeric_maturity_formula,
    export_itsm_maturity_spreadsheet,
    import_itsm_maturity_spreadsheet,
    parse_money_to_usd,
    parse_pct_range,
    parse_ticket_count,
)
from process_toolkit.itsm_maturity.taxonomy import (
    DOMAIN_ROUTING,
    ITSM_DIMENSIONS,
    ITSM_DOMAINS,
    ITSM_PRACTICES,
    ITSM_SCORECARD_AREAS,
    MATURITY_SCORE_MAP,
    MATURITY_SCORE_MAX,
    TRADEMARK_NOTICE_FOOTER,
    TRADEMARK_NOTICE_FULL,
    score_to_maturity_level,
)
from process_toolkit.itsm_maturity.update import update_itsm_maturity_assessment
from process_toolkit.itsm_maturity.validation import (
    ItsmMaturityMissingCriticalDataError,
    compute_assessment_confidence,
    correlate_capability_vs_performance,
    evaluate_operational_kpis,
    extract_top_risks,
    has_captured_executive_summary,
    resolve_benchmark_metadata,
    summarize_itsm_dimension_bottlenecks,
    validate_itsm_maturity_critical_data,
)
from process_toolkit.itsm_maturity.weights import (
    WEIGHTING_PRESETS,
    apply_weight_updates,
    compute_weighted_average,
    resolve_weights,
)
from process_toolkit.schema.itsm_maturity_json import (
    diagnose_itsm_maturity_missing_fields,
    load_itsm_maturity_template,
    persist_final_itsm_maturity_json,
    validate_itsm_maturity_json,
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
APEX_FIXTURE_DIR = (
    REPO_ROOT
    / "samples"
    / "GCP"
    / "ProcessEngineering"
    / "examples"
    / "TestSamples"
    / "ITSM_Maturity"
    / "Apex_ServiceDesk_Baseline"
)


def _load_canonical_example() -> dict:
    return json.loads(CANONICAL_EXAMPLE_JSON.read_text(encoding="utf-8"))


class TestTaxonomyAndWeightsSSOT:
    def test_taxonomy_sums_and_counts(self):
        assert len(ITSM_DOMAINS) == 4
        assert len(ITSM_PRACTICES) == 24
        assert len(ITSM_SCORECARD_AREAS) == 8
        assert len(ITSM_DIMENSIONS) == 5
        assert len(DOMAIN_ROUTING) == 8
        assert round(sum(p.default_weight for p in ITSM_PRACTICES), 4) == 100.0
        assert round(sum(s.default_weight for s in ITSM_SCORECARD_AREAS), 4) == 100.0
        assert {"public_sector", "healthcare", "saas_digital_native"}.issubset(WEIGHTING_PRESETS.keys())
        assert "PeopleCert" in TRADEMARK_NOTICE_FULL
        assert "AXELOS" in TRADEMARK_NOTICE_FULL
        assert "ISO®" in TRADEMARK_NOTICE_FULL
        assert "ITIL®" in TRADEMARK_NOTICE_FOOTER
        assert "ISO®" in TRADEMARK_NOTICE_FOOTER

    def test_maturity_score_round_trip(self):
        assert score_to_maturity_level(1.2) == "Initial"
        assert score_to_maturity_level(2.2) == "Developing"
        assert score_to_maturity_level(3.1) == "Defined"
        assert score_to_maturity_level(4.0) == "Managed"
        assert score_to_maturity_level(4.7) == "Optimizing"
        assert MATURITY_SCORE_MAP["Defined"] == 3.0
        # "Optimizing" tops out at 4.8, not a round 5.0 -- pinned explicitly so a
        # future change here can't silently re-diverge from MATURITY_SCORE_MAX,
        # the single ceiling every score computation/clamp must agree on.
        assert MATURITY_SCORE_MAP["Optimizing"] == 4.8
        assert MATURITY_SCORE_MAX == 4.8

    def test_resolve_profile_ceiling_consistent_across_input_paths(self):
        """CONFIRMED AS A REAL BUG: two practices both genuinely "fully Optimizing"
        via different JSON input paths (an explicit current_score vs. a
        dimension-assessment total) used to disagree (5.0 vs 4.8) because some
        score-clamping branches in resolve_itsm_maturity_profile used a literal
        5.0 ceiling instead of taxonomy's canonical 4.8 MATURITY_SCORE_MAX."""
        p1, p2 = ITSM_PRACTICES[0], ITSM_PRACTICES[1]
        data = {
            "document_metadata": {"organization_name": "Ceiling Test Co"},
            "practice_assessments": [
                {"id": p1.id, "name": p1.name, "current_score": 5.0},
            ],
            "dimension_assessments": [
                {
                    "practice": p2.name,
                    "current_dimensions": {"governance": 4, "process": 4, "people": 4, "automation": 4, "metrics": 4},
                },
            ],
        }
        prof = resolve_itsm_maturity_profile(data)
        scores = {
            p["name"]: p["current_score"]
            for dom in prof["domains"]
            for p in dom["practices"]
            if p["name"] in (p1.name, p2.name)
        }
        assert scores[p1.name] == MATURITY_SCORE_MAX
        assert scores[p2.name] == MATURITY_SCORE_MAX

    @pytest.mark.parametrize("preset_name", list(WEIGHTING_PRESETS.keys()))
    def test_all_weight_presets_normalize_to_100(self, preset_name):
        w = resolve_weights({"practice_weights": {"preset": preset_name}})
        assert round(sum(w["domain_weights"].values()), 2) == 100.0
        assert round(sum(w["practice_weights"].values()), 2) == 100.0
        assert round(sum(w["scorecard_area_weights"].values()), 2) == 100.0

    def test_apply_weight_updates_from_preset(self):
        data = _load_canonical_example()
        resolved = apply_weight_updates(data, preset="regulated_banking")
        assert resolved["preset"] == "regulated_banking"
        assert data["practice_weights"]["preset"] == "regulated_banking"
        assert round(sum(resolved["practice_weights"].values()), 2) == 100.0

    def test_apply_weight_updates_preset_plus_override_is_labeled_custom(self):
        """CONFIRMED AS A REAL BUG: applying a named preset and a manual override
        in the SAME call used to leave `preset` claiming the pure preset name
        (e.g. "regulated_banking") even though is_custom was True and the
        weights had actually been hand-tuned away from that preset's defaults."""
        data = {}
        practice = next(iter(ITSM_PRACTICES)).name
        resolved = apply_weight_updates(data, preset="regulated_banking", practice_updates={practice: 10.0})
        assert resolved["is_custom"] is True
        assert resolved["preset"] == "custom"

    def test_scorecard_override_survives_later_practice_only_update(self):
        """CONFIRMED AS A REAL BUG: apply_weight_updates used to unconditionally
        rebuild scorecard_area_weights as a fresh rollup from practice_weights
        whenever a later call only touched practice/domain weights, silently
        wiping a previously-pinned custom scorecard override."""
        data = {}
        area_id = next(iter(ITSM_SCORECARD_AREAS)).id
        pinned = apply_weight_updates(data, scorecard_updates={area_id: 30.0})
        assert pinned["is_scorecard_custom"] is True
        pinned_value = pinned["scorecard_area_weights"][area_id]

        practice = next(iter(ITSM_PRACTICES)).name
        after = apply_weight_updates(data, practice_updates={practice: 8.0})
        assert after["is_scorecard_custom"] is True
        assert after["scorecard_area_weights"][area_id] == pytest.approx(pinned_value, abs=1e-6)

    def test_compute_weighted_average(self):
        avg = compute_weighted_average([(2.0, 25.0), (4.0, 75.0)])
        assert avg == pytest.approx(3.5, abs=1e-4)


class TestValidationAndSchema:
    def test_blank_template_has_no_captured_executive_summary(self):
        tpl = load_itsm_maturity_template()
        assert tpl["assessment_type"] == "itsm_maturity"
        assert tpl["executive_summary"].get("currency") == ""
        assert has_captured_executive_summary(tpl) is False
        diag = diagnose_itsm_maturity_missing_fields(tpl)
        assert diag["completion_percentage"] == 0.0

    def test_missing_critical_data_raises(self):
        tpl = load_itsm_maturity_template()
        with pytest.raises(ItsmMaturityMissingCriticalDataError):
            validate_itsm_maturity_critical_data(tpl)

    def test_canonical_example_validates_cleanly(self):
        data = _load_canonical_example()
        res = validate_itsm_maturity_json(data)
        assert res["valid"], res["issues"]
        validate_itsm_maturity_critical_data(data)

    def test_dimension_bottlenecks_summary(self):
        data = _load_canonical_example()
        summary = summarize_itsm_dimension_bottlenecks(data)
        assert summary["status"] == "OK"
        assert summary["has_data"] is True
        assert summary["assessed_records"] == 5
        assert summary["bottleneck_dimension"] == "Technology & Automation"

        empty_summary = summarize_itsm_dimension_bottlenecks(load_itsm_maturity_template())
        assert empty_summary["has_data"] is False

    def test_v2_kpi_correlation_confidence_benchmarks_and_top_risks(self):
        data = _load_canonical_example()
        kpis = evaluate_operational_kpis(data)
        assert len(kpis) == 11
        corrs = correlate_capability_vs_performance(data)
        assert len(corrs) == 11
        assert any(c["correlation_status"] == "Execution / Tooling Lag" for c in corrs)

        conf = compute_assessment_confidence(data)
        assert conf["has_data"] is True
        assert conf["overall_confidence_pct"] >= 80.0
        assert len(conf["by_area"]) == 8

        bmeta = resolve_benchmark_metadata(data)
        assert "Framework reference benchmark" in bmeta["source"]
        assert bmeta["date"]
        assert bmeta["population"]

        risks = extract_top_risks(data, limit=5)
        assert len(risks) == 5
        assert risks[0]["rank"] == 1


class TestSpreadsheetAndFormulaParity:
    def test_parsers_handle_edge_cases(self):
        assert parse_money_to_usd("$14.2M") == pytest.approx(14_200_000.0)
        assert parse_money_to_usd("$8,400,000") == pytest.approx(8_400_000.0)
        assert parse_money_to_usd("multi-cloud blended") is None
        assert parse_ticket_count("148,000 tickets/yr") == 148000
        assert parse_pct_range("16% - 22% ($2.3M - $3.1M/yr)") == (16.0, 22.0)

    def test_formula_evaluators(self):
        choice_item = {
            "maturity_formula": '=IF(I{row}="","",IF(OR(I{row}="Yes, automated",I{row}="Full"),"Optimizing",IF(I{row}="Partial","Defined","Initial")))',
            "choices": ["Yes, automated", "Full", "Partial", "None"],
        }
        assert _eval_choice_maturity_formula(choice_item, "Yes, automated") == "Optimizing"
        assert _eval_choice_maturity_formula(choice_item, "Partial") == "Defined"
        assert _eval_choice_maturity_formula(choice_item, "None") == "Initial"

        num_item = {
            "maturity_formula": '=IF(I{row}="","",IF(I{row}>=85,"Optimizing",IF(I{row}>=75,"Managed",IF(I{row}>=60,"Defined",IF(I{row}>=45,"Developing","Initial")))))'
        }
        assert _eval_numeric_maturity_formula(num_item, 90) == "Optimizing"
        assert _eval_numeric_maturity_formula(num_item, 65) == "Defined"
        assert _eval_numeric_maturity_formula(num_item, 30) == "Initial"

    def test_blank_and_populated_workbook_round_trip(self, tmp_path):
        old_out = paths.OUTPUT_DIR
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            blank_path = export_itsm_maturity_spreadsheet(
                output_path=str(tmp_path / "blank.xlsx"),
                blank_template=True,
            )
            wb_blank = openpyxl.load_workbook(blank_path, data_only=False)
            assert len(wb_blank.sheetnames) == 13
            assert "Stakeholder Interviews" in wb_blank.sheetnames
            assert "Maturity Scorecard & Grading" in wb_blank.sheetnames
            assert "Practice Weights & Config" in wb_blank.sheetnames

            data = _load_canonical_example()
            pop_path = export_itsm_maturity_spreadsheet(
                output_path=str(tmp_path / "pop.xlsx"),
                data=data,
            )
            wb_pop = openpyxl.load_workbook(pop_path, data_only=False)
            # Matches FinOps: populated exports omit "Instructions & Guide" (blank template has all 13 tabs)
            assert len(wb_pop.sheetnames) == 12
            assert "Instructions & Guide" not in wb_pop.sheetnames
            assert "Stakeholder Interviews" in wb_pop.sheetnames

            imported = import_itsm_maturity_spreadsheet(file_path=pop_path, persist=True)
            assert imported["status"] == "SUCCESS"
            imp_data = imported["data"]
            assert imp_data["document_metadata"]["organization_name"].startswith("Meridian Global Services Ltd")
            assert imp_data["service_management_domains"]
            assert len(imp_data.get("questionnaire_responses", [])) >= 55
            assert len(imp_data.get("practice_assessments", [])) == 24
            assert len(imp_data.get("operational_kpis", {})) == 11
            assert len(imp_data.get("stakeholder_interviews", [])) == 5
            assert imp_data.get("assessment_confidence", {}).get("overall_confidence_pct", 0) > 0
            assert os.path.isfile(tmp_path / "itsm_maturity_data.json")

            # Exporting with data=None should automatically load persisted itsm_maturity_data.json
            auto_path = export_itsm_maturity_spreadsheet(output_path=str(tmp_path / "auto_pop.xlsx"))
            wb_auto = openpyxl.load_workbook(auto_path, data_only=False)
            assert str(wb_auto["Cover Page"]["C6"].value or "").startswith("Meridian Global Services Ltd")
        finally:
            paths.OUTPUT_DIR = old_out


class TestSimulationEtlAndUpdate:
    def test_simulation_runs_on_canonical_example(self):
        data = _load_canonical_example()
        sim = simulate_itsm_maturity_impact(data)
        assert sim["status"] == "SUCCESS"
        assert sim["baseline_annual_ops_spend"] == pytest.approx(14_200_000.0)
        assert sim["projected_annual_savings"] > 0
        assert sim["projected_annual_savings_low"] < sim["projected_annual_savings_expected"] < sim["projected_annual_savings_high"]
        assert "-" in sim["projected_savings_range_label"]
        assert len(sim["monthly_trajectory"]) == 12

    def test_simulation_blocks_without_baseline(self):
        tpl = load_itsm_maturity_template()
        sim = simulate_itsm_maturity_impact(tpl)
        assert sim["status"] == "INSUFFICIENT_DATA"
        assert sim["missing_fields"]

    def test_simulation_prefers_observed_over_claimed_metric(self):
        """CONFIRMED AS A REAL BUG: simulation.py used to parse captured metrics
        with the plain, claimed-preferring number extractor instead of
        update.py's observed-preferring one, so a "Claimed vs Observed" ETL
        discrepancy string could suppress a real improvement lever by trusting
        the overstated claim (85% claimed, self-service deflection target is
        40%, so a naive claimed-value read would never trigger the lever even
        though the true observed value of 25% clearly should)."""
        data = {
            "document_metadata": {"organization_name": "Observed Metric Test Co"},
            "executive_summary": {"annual_ticket_volume": "50000", "avg_cost_per_ticket": "$25"},
            "service_management_domains": {
                "service_desk_and_experience": {
                    "self_service_deflection_percentage": "85% (Claimed) vs 25% (Observed in Ticket CSV)",
                }
            },
        }
        sim = simulate_itsm_maturity_impact(data)
        assert sim["status"] == "SUCCESS"
        categories = [lever["category"] for lever in sim["simulated_levers"]]
        assert "Self-Service & Request Automation" in categories

    def test_multi_asset_etl_inspects_fixture_and_detects_telemetry(self, tmp_path):
        old_out = paths.OUTPUT_DIR
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            insp = inspect_itsm_maturity_directory_assets(str(APEX_FIXTURE_DIR))
            assert insp["status"] == "READY_FOR_ETL"
            assert insp["file_count"] == 5
            assert isinstance(insp["preparsed_xlsx_data"], dict)
            assert insp["preparsed_xlsx_data"].get("document_metadata")
            assert insp["preparsed_xlsx_data"].get("practice_assessments")
            csv_hints = insp["csv_telemetry_hints"].get("02_itsm_ticket_and_change_export.csv")
            assert csv_hints is not None
            assert csv_hints["observed_fcr_pct"] == pytest.approx(52.0)
            assert csv_hints["observed_change_failure_rate_pct"] == pytest.approx(20.0)

            merged = etl_merge_itsm_maturity_extractions(
                extractions=[insp["preparsed_xlsx_data"]],
                source_directory=str(APEX_FIXTURE_DIR),
                source_files=insp["files"],
                persist=True,
            )
            assert merged["status"] == "SUCCESS"
            assert merged["data"]["document_metadata"]["organization_name"] == "Apex ServiceDesk Global"
            # This fixture is a single clean source with full coverage, so a
            # regression that always reports an empty/benign result here would
            # be indistinguishable from a real "no conflicts" outcome -- these
            # pin the ACTUAL values, not just key presence, so a regression to
            # e.g. a constant [] or None for every input wouldn't silently pass.
            assert merged["conflicts_detected"] == []
            assert merged["chunk_coverage_warning"] is None
        finally:
            paths.OUTPUT_DIR = old_out

    def test_literal_json_restore_detection(self, tmp_path):
        restore_dir = tmp_path / "restore"
        restore_dir.mkdir()
        (restore_dir / "itsm_maturity_data.json").write_text(
            CANONICAL_EXAMPLE_JSON.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        insp = inspect_itsm_maturity_directory_assets(str(restore_dir))
        assert insp["status"] == "LITERAL_JSON_RESTORE"
        assert insp["literal_data"]["document_metadata"]["organization_name"].startswith("Meridian Global Services Ltd")

    def test_update_itsm_maturity_assessment_lockstep(self, tmp_path):
        old_out = paths.OUTPUT_DIR
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            data = _load_canonical_example()
            msg = persist_final_itsm_maturity_json(data)
            assert msg.startswith("SUCCESS")

            res = update_itsm_maturity_assessment(
                update_request="Apply regulated banking weights and update Change Failure Rate to 7.5%",
                field_updates={
                    "service_management_domains.change_and_release.change_failure_rate_percentage": "7.5%"
                },
                regenerate_report=True,
                regenerate_spreadsheet=True,
            )
            assert res["status"] == "SUCCESS"
            assert res["report_result"] and res["report_result"].startswith("SUCCESS:")
            assert res["spreadsheet_path"] and os.path.isfile(res["spreadsheet_path"])
            updated = json.loads((tmp_path / "itsm_maturity_data.json").read_text(encoding="utf-8"))
            assert updated["practice_weights"]["preset"] == "regulated_banking"
            assert updated["service_management_domains"]["change_and_release"]["change_failure_rate_percentage"] == "7.5%"
        finally:
            paths.OUTPUT_DIR = old_out
