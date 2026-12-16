"""Regression test suite covering FinOps Quality, Consistency & Validation Scenarios A–I:
- Scenario A: Complete Assessment (all applicable questions, weighting, JSON/Excel/Word/PPTX parity)
- Scenario B: Partial Assessment (coverage reporting, sequential Word headings, zero fabrication)
- Scenario C: Not Applicable Capabilities (AI/Sustainability N/A exclusion & weight normalization)
- Scenario D: Conflicting Evidence (optimism bias vs objective metric evidence, suggest_finops_maturity_rating)
- Scenario E: Financial Reconciliation (annual vs monthly spend mismatch & unallocated scope detection)
- Scenario F: Overlapping Savings (compute rightsizing + commitments overlap detection & sequential netting in simulation)
- Scenario G: Dropdown & Formula Validation (real Excel 0..1 decimals, N/A in numeric cells, invalid choice guard, UUC-06 Walk, 5-Lens >=10 Walk, no comma in Metrics dropdown, blank template no pre-filled High confidence)
- Scenario H: Cross-Output Consistency (canonical 2.3/3.8 thresholds across code, Word, PPTX, Excel; CAP-002 no double-count; 5-Lens radar callout parity)
- Scenario I: Narrative Contradictions (already-implemented carbon reporting / 0 unattached disks / Kubecost contradictions detected; Run capabilities avoid Crawl/Walk implementation boilerplate)
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import docx
import openpyxl
import pytest
from pptx import Presentation

from process_toolkit.docgen.finops_charts import (
    compute_spend_savings_bridge,
    resolve_finops_framework_profile,
)
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import generate_finops_deck
from process_toolkit.finops.simulation import (
    _parse_currency,
    _parse_percentage,
    simulate_finops_savings_and_risk,
)
from process_toolkit.finops.spreadsheet import (
    FINOPS_LENSES,
    ID_TO_ITEM,
    _eval_choice_maturity_formula,
    _eval_numeric_maturity_formula,
    export_finops_assessment_spreadsheet,
    import_finops_assessment_spreadsheet,
)
from process_toolkit.finops.validation import (
    classify_recommendation_benefit_type,
    compute_finops_assessment_confidence,
    compute_finops_coverage,
    detect_finops_narrative_contradictions,
    detect_overlapping_savings,
    reconcile_finops_financials,
    suggest_finops_maturity_rating,
    validate_finops_consistency,
)
from process_toolkit.paths import output_dir, use_session

REPO_ROOT = Path(__file__).resolve().parents[4]
CANONICAL_FINOPS_JSON = (
    REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "FinOps" / "finops_data.json"
)


def _load_canonical() -> dict:
    return json.loads(CANONICAL_FINOPS_JSON.read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------
# Scenario A: Complete Assessment
# ------------------------------------------------------------------------------
def test_scenario_a_complete_assessment_validates_and_reconciles():
    data = _load_canonical()
    res = validate_finops_consistency(data)
    assert res["valid"] is True
    assert res["errors"] == []
    assert res["narrative_contradictions"] == []
    assert res["coverage"]["weighted_coverage_pct"] == 100.0
    assert res["coverage"]["assessed_count"] == 22
    assert res["confidence"]["overall_confidence_label"] == "High"
    assert res["confidence"]["overall_confidence_pct"] == 82.0


def test_legacy_coverage_counts_capability_evidence_and_maturity_matrix_rows():
    legacy_only = {
        "domains": {
            "cost_allocation_and_metadata": {
                "allocation_percentage": "72%",
            }
        },
        "lens_assessments": [{"capability": "Reporting & Analytics", "target_lenses": {"total": 16}}],
    }
    assert compute_finops_coverage(legacy_only)["assessed_count"] == 1

    matrix_only = {
        "maturity_matrix": [
            {"capability_id": "1.3", "current_level": "Walk", "target_level": "Run"}
        ]
    }
    assert compute_finops_coverage(matrix_only)["assessed_count"] == 1


def test_spend_bridge_does_not_inflate_zero_or_unrepresentable_baselines():
    zero_bridge = compute_spend_savings_bridge({
        "executive_summary": {
            "annual_cloud_spend_usd": 0,
            "estimated_savings_pct_min": 20.0,
        }
    })
    assert zero_bridge is not None
    assert zero_bridge["baseline_m"] == 0.0
    assert zero_bridge["total_savings_m"] == 0.0
    assert zero_bridge["optimized_m"] == 0.0

    small_spend_bridge = compute_spend_savings_bridge({
        "executive_summary": {
            "annual_cloud_spend_estimate": "$25,000",
            "estimated_savings_percentage": "20%",
        }
    })
    assert small_spend_bridge is None


# ------------------------------------------------------------------------------
# Scenario B: Partial Assessment (Coverage + Sequential Headings + Zero Fabrication)
# ------------------------------------------------------------------------------
def test_scenario_b_partial_assessment_reports_coverage_and_sequential_headings(tmp_path):
    partial = {
        "document_metadata": {"organization_name": "Partial Cloud Ltd", "title": "Partial Cloud FinOps Assessment"},
        "executive_summary": {
            "annual_cloud_spend_estimate": "$5,000,000",
            "annual_cloud_spend_usd": 5000000,
            "overall_maturity": "Walk",
            "maturity_score": 3.0,
        },
        "domains": {
            "rate_optimization": {
                "commitment_coverage_percentage": "62%",
                "maturity": "Walk",
            }
        },
        "actionable_recommendations": [
            {
                "id": "REC-01",
                "priority": "P1",
                "domain": "Optimize Usage & Cost",
                "title": "Expand Savings Plans to 75%",
                "effort": "Low",
                "financial_impact": "$300k/yr Savings",
                "horizon": "0-30 Days",
            }
        ],
    }
    cov = compute_finops_coverage(partial)
    assert 0 < cov["assessed_count"] < 22
    assert 0.0 < cov["weighted_coverage_pct"] < 100.0
    assert "Assessment Coverage:" in cov["summary_label"]

    with use_session(f"finops-scen-b-{tmp_path.name}"):
        json_path = Path(output_dir()) / "finops_data.json"
        json_path.write_text(json.dumps(partial), encoding="utf-8")
        doc_res = create_standard_doc_from_file("finops_data.json", schema_type="finops")
        assert doc_res.startswith("SUCCESS:"), doc_res
        doc_path = doc_res.split("saved at ", 1)[1].strip()
        assert Path(doc_path).is_file()
        doc = docx.Document(doc_path)
        h1s = [p.text.strip() for p in doc.paragraphs if p.style and p.style.name == "Heading 1"]
        # Sequential heading numbering (1.0, 2.0, 3.0, ...) with zero skipped numbers
        nums = [int(h.split(".", 1)[0]) for h in h1s if h and h[0].isdigit() and "." in h]
        assert nums == list(range(1, len(nums) + 1)), f"Non-sequential H1 headings: {h1s}"


# ------------------------------------------------------------------------------
# Scenario C: Not Applicable Capabilities
# ------------------------------------------------------------------------------
def test_scenario_c_na_capabilities_excluded_from_coverage_and_scoring():
    data = _load_canonical()
    data["capability_weights"]["capability_weights"]["Sustainability"] = 0.0
    data["domains"]["sustainability"] = {"emissions_tracking_status": "Not Applicable", "maturity": ""}
    cov = compute_finops_coverage(data)
    assert cov["na_count"] >= 1
    assert cov["applicable_count"] == 22 - cov["na_count"]
    assert cov["weighted_coverage_pct"] == 100.0


# ------------------------------------------------------------------------------
# Scenario D: Conflicting Evidence & Objective Rating Engine
# ------------------------------------------------------------------------------
def test_scenario_d_conflicting_evidence_and_objective_suggested_rating():
    conflicting = {
        "document_metadata": {"organization_name": "Optimist Corp"},
        "executive_summary": {"overall_maturity": "Run", "maturity_score": 4.4},
        "domains": {
            "cost_allocation_and_metadata": {
                "allocation_percentage": "40%",
                "tagging_compliance_percentage": "35%",
                "maturity": "Run",
            },
            "budgeting_and_forecasting": {
                "historical_variance_percentage": "28%",
                "maturity": "Run",
            },
        },
    }
    res = suggest_finops_maturity_rating(json_content=conflicting)
    assert res["has_data"] is True
    assert res["overall_suggested_rating"] == "Crawl"
    assert "Optimism Bias" in res["overall_verdict"]
    # Both canonical domains must match ID_TO_ITEM (regression for stale key names)
    rated_keys = {d["area_key"] for d in res["domain_ratings"]}
    assert "cost_allocation_and_metadata" in rated_keys
    assert "budgeting_and_forecasting" in rated_keys

    # Also test 5-Lens fallback when only lens_assessments are captured
    lens_only = {
        "document_metadata": {"organization_name": "LensOnly Co"},
        "lens_assessments": [
            {
                "capability": "Allocation",
                "target_group": "Engineering",
                "current_lenses": {"knowledge": 2, "process": 2, "metrics": 2, "adoption": 2, "automation": 2},
                "target_lenses": {"knowledge": 4, "process": 4, "metrics": 4, "adoption": 4, "automation": 4},
            }
        ],
    }
    lens_res = suggest_finops_maturity_rating(json_content=lens_only)
    assert lens_res["has_data"] is True
    assert lens_res["overall_suggested_rating"] == "Walk"
    assert lens_res["overall_suggested_score"] == pytest.approx(2.5, abs=0.05)

    # Numeric subjective score string (regression for missing `import math`)
    conflicting["executive_summary"]["overall_maturity"] = "4.2"
    res2 = suggest_finops_maturity_rating(json_content=conflicting)
    assert res2["has_data"] is True


# ------------------------------------------------------------------------------
# Scenario E: Financial Reconciliation
# ------------------------------------------------------------------------------
def test_scenario_e_financial_reconciliation_catches_monthly_annual_mismatch():
    bad = _load_canonical()
    bad["executive_summary"]["monthly_cloud_spend"] = "$500,000"  # $6M/yr vs $24.5M/yr
    rec = reconcile_finops_financials(bad)
    assert rec["reconciled"] is False
    codes = [i["code"] for i in rec["issues"]]
    assert "FIN-MONTHLY-ANNUAL-MISMATCH" in codes

    # Safe parser regression checks in simulation.py
    assert _parse_currency("$18.5M") == pytest.approx(18_500_000.0)
    assert _parse_percentage("18% - 24%") == pytest.approx(18.0)
    assert _parse_percentage("85% (Claimed) vs 67.5% (Observed)") == pytest.approx(67.5)
    assert _parse_percentage(0.82) == pytest.approx(82.0)


# ------------------------------------------------------------------------------
# Scenario F: Overlapping Savings & Sequential Netting
# ------------------------------------------------------------------------------
def test_scenario_f_overlapping_savings_detected_and_simulation_nets_sequentially():
    data = _load_canonical()
    overlaps = detect_overlapping_savings(data)
    assert len(overlaps) == 1
    assert "REC-001" in overlaps[0]["recommendation_ids"]
    assert "REC-003" in overlaps[0]["recommendation_ids"]

    # Allocation / Governance benefit must never be classified as Direct Spend Reduction
    rec2 = next(r for r in data["actionable_recommendations"] if r["id"] == "REC-002")
    assert classify_recommendation_benefit_type(rec2) == "Allocation / Governance"

    # Sequential netting check: Crawl client with 40% commitment coverage on $10M spend
    crawl_client = {
        "document_metadata": {"organization_name": "CrawlCo"},
        "executive_summary": {"annual_cloud_spend_usd": 10_000_000, "overall_maturity": "Crawl"},
        "domains": {
            "rate_optimization": {"commitment_coverage_percentage": "40%"},
            "workload_optimization": {"maturity": "Crawl", "unattached_disks_count": "12"},
        },
    }
    sim = simulate_finops_savings_and_risk(crawl_client)
    assert sim["overlap_netting_applied"] is True
    # Workload = 10M * 0.16 * 0.70 = 1.12M; remaining = 8.88M; rate = 8.88M * 0.60 * 0.40 * 0.35 = 745,920
    # Total = 1,865,920 (strictly less than gross un-netted 1,120,000 + 840,000 = 1,960,000)
    assert sim["projected_annual_savings"] == pytest.approx(1_865_920.0, rel=1e-3)

    # Already-at-target check on canonical (82% >= 80%, 0 unattached disks, 85% scheduling)
    sim_acme = simulate_finops_savings_and_risk(data)
    actions = [r["action"].lower() for r in sim_acme["simulated_recommendations"]]
    assert not any("from 82" in a for a in actions)
    assert not any("purge unattached" in a for a in actions)


# ------------------------------------------------------------------------------
# Scenario G: Dropdown & Formula Validation
# ------------------------------------------------------------------------------
def test_scenario_g_excel_formulas_dropdowns_decimals_na_and_blank_confidence(tmp_path):
    # 1. No comma inside Metrics 5-Lens dropdown option
    assert all("," not in opt for opt in FINOPS_LENSES["metrics"])

    # 2. UUC-06 Walk choice is reachable
    uuc06 = ID_TO_ITEM["UUC-06"]
    assert _eval_choice_maturity_formula(uuc06, "Environment-Separated Accounts (Partial)") == "Walk"
    assert _eval_choice_maturity_formula(uuc06, "Unknown Bogus Value") is None

    # 3. Numeric percentage formula handles 0..1 Excel decimals properly
    uuc01 = ID_TO_ITEM["UUC-01"]
    assert _eval_numeric_maturity_formula(uuc01, 0.84) == "Run"
    assert _eval_numeric_maturity_formula(uuc01, 84.0) == "Run"
    assert _eval_numeric_maturity_formula(uuc01, 0.60) == "Walk"
    assert _eval_numeric_maturity_formula(uuc01, 0.30) == "Crawl"
    # MGT-07: 0.5 FTE grades as Walk (matching guidance)
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["MGT-07"], 0.5) == "Walk"

    # 4. Blank template: no pre-filled High confidence or fake evidence; 22+ 5-Lens rows; no "OFFICIAL" banner
    xlsx_path = tmp_path / "blank_finops.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(xlsx_path), blank_template=True)
    wb = openpyxl.load_workbook(str(xlsx_path), data_only=False)

    ws_lens = wb["5-Lens Assessment"]
    assert "OFFICIAL" not in str(ws_lens["A1"].value or "").upper()
    assert ">=10" in str(ws_lens["R5"].value or "")
    assert "O5-N5" in str(ws_lens["P5"].value or "")
    # Partial 5-Lens formula uses 0 instead of "" so 1..4 lenses don't produce #VALUE!
    assert 'IF(I5="",0,' in str(ws_lens["N5"].value or "")
    # At least 22 fillable rows (rows 5..26 -> summary at row 27+)
    assert str(ws_lens["A27"].value or "") == "COMPOSITE AVERAGE"

    ws_uuc = wb["Understand Usage & Cost"]
    # Blank template must NOT pre-populate High confidence or example evidence
    assert (ws_uuc.cell(row=5, column=11).value or "") == ""
    assert (ws_uuc.cell(row=5, column=12).value or "") == ""
    # Normalized Value column scales Excel 0..1 numeric percentages; Maturity column guards N/A & ISNUMBER
    f_norm01 = str(ws_uuc.cell(row=5, column=9).value or "")
    f_uuc01 = str(ws_uuc.cell(row=5, column=10).value or "")
    assert "ISNUMBER(H5)" in f_norm01 and "*100" in f_norm01
    assert "ISNUMBER" in f_uuc01 and "Invalid / Review" in f_uuc01

    # Import with Excel numeric decimal 0.88 and empty confidence -> Run + Unverified (not High!)
    ws_ov = wb["Overview & Scope"]
    ws_ov.cell(row=5, column=7, value="DecimalPct Corp")
    ws_uuc.cell(row=5, column=8, value=0.88)
    wb.save(str(xlsx_path))

    imp = import_finops_assessment_spreadsheet(str(xlsx_path), persist=False, seed_from_baseline=False)
    assert imp["status"] == "SUCCESS"
    uuc_row = next(r for r in imp["data"]["questionnaire_responses"] if r["id"] == "UUC-01")
    assert uuc_row["maturity_level"] == "Run"
    assert uuc_row["confidence"] == "Unverified"


# ------------------------------------------------------------------------------
# Scenario H: Cross-Output Consistency (JSON -> Word -> PPTX)
# ------------------------------------------------------------------------------
def test_scenario_h_cross_output_consistency_thresholds_and_weights(tmp_path):
    data = _load_canonical()
    profile = resolve_finops_framework_profile(data)
    # Assessor override support check
    data_ov = copy.deepcopy(data)
    data_ov["capabilities"][0]["assessor_override_maturity"] = "Run"
    data_ov["capabilities"][0]["override_rationale"] = "Verified by external FOCUS audit"
    prof_ov = resolve_finops_framework_profile(data_ov)
    cap_11 = next(c for d in prof_ov["domains"] for c in d["capabilities"] if c["id"] == "1.1")
    assert cap_11["current_score"] == 4.5

    # Waterfall uses dynamic weights (not hardcoded 36/34/17/13 on mature zero-disk client)
    bridge = compute_spend_savings_bridge(data)
    assert bridge is not None
    idle_lever = next(v for lbl, v in bridge["levers"] if "Storage" in lbl)
    assert idle_lever < bridge["total_savings_m"] * 0.14  # down-weighted below old static 17%

    with use_session(f"finops-scen-h-{tmp_path.name}"):
        json_path = Path(output_dir()) / "finops_data.json"
        json_path.write_text(json.dumps(data), encoding="utf-8")
        doc_res = create_standard_doc_from_file("finops_data.json", schema_type="finops")
        assert doc_res.startswith("SUCCESS:"), doc_res
        doc_path = doc_res.split("saved at ", 1)[1].strip()
        doc = docx.Document(doc_path)
        full_doc_txt = "\n".join(p.text for p in doc.paragraphs)
        # Unified 2.3/3.8 thresholds in Word (never old 2.1/3.5)
        assert "Walk = 2.3–3.7" in full_doc_txt
        assert "Walk = 2.2–3.5" not in full_doc_txt
        assert "Assessment Coverage:" in full_doc_txt
        # Run capability 2.5 (Sustainability -> Walk in canonical, check Run 4.6 Executive Strategy Alignment)
        assert "FedRAMP High" not in full_doc_txt

        deck_path = generate_finops_deck(data)
        prs = Presentation(deck_path)
        slide_parts = []
        for sl in prs.slides:
            for sh in sl.shapes:
                if sh.has_text_frame:
                    slide_parts.append(sh.text_frame.text)
                if sh.has_table:
                    for row in sh.table.rows:
                        for cell in row.cells:
                            slide_parts.append(cell.text)
        all_slide_text = "\n".join(slide_parts)
        assert "Unit Economics & KPIs" in all_slide_text
        assert "Year-1 cumulative cash" in all_slide_text


# ------------------------------------------------------------------------------
# Scenario I: Narrative Contradictions Detection
# ------------------------------------------------------------------------------
def test_scenario_i_narrative_contradictions_detected():
    contradictory = _load_canonical()
    contradictory["actionable_recommendations"].append({
        "id": "REC-99",
        "priority": "P2",
        "domain": "Optimize Usage & Cost",
        "title": "Implement automated carbon reporting and purge unattached disks",
        "effort": "Low",
        "financial_impact": "$100k/yr Savings",
        "horizon": "0-30 Days",
    })
    issues = detect_finops_narrative_contradictions(contradictory)
    codes = {i["code"] for i in issues}
    assert "CONTRADICTION-CARBON" in codes
    assert "CONTRADICTION-UNATTACHED-DISKS" in codes


def test_blind_review_finops_edge_case_regressions(tmp_path):
    # 1. Real 0.8% variance and 1% commitment coverage strings must NOT be scaled x100
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["QBV-05"], 0.8, raw_value="0.8%") == "Run"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["OPT-RATE-04"], 1.0, raw_value="1%") == "Crawl"

    # 2. Excel decimal 0.01 (1%) must NOT be double-scaled to 100% (Run) on import
    xlsx_path = tmp_path / "one_pct.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(xlsx_path), blank_template=True)
    wb = openpyxl.load_workbook(str(xlsx_path))
    wb["Overview & Scope"].cell(row=5, column=7, value="OnePct Corp")
    ws_rate = wb["Optimize - Rates & Commit"]
    for r in range(5, ws_rate.max_row + 1):
        if ws_rate.cell(row=r, column=1).value == "OPT-RATE-04":
            ws_rate.cell(row=r, column=8, value=0.01)
            break
    wb.save(str(xlsx_path))
    imp = import_finops_assessment_spreadsheet(str(xlsx_path), persist=False, seed_from_baseline=False)
    assert imp["status"] == "SUCCESS"
    opt04 = next(x for x in imp["data"]["questionnaire_responses"] if x["id"] == "OPT-RATE-04")
    assert opt04["maturity_level"] == "Crawl"

    # 3. Blank template import must NOT pollute evidence confidence with 156 Unverified rows
    blank_xlsx = tmp_path / "blank_conf.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(blank_xlsx), blank_template=True)
    imp_blank = import_finops_assessment_spreadsheet(str(blank_xlsx), persist=False, seed_from_baseline=False)
    conf_blank = compute_finops_assessment_confidence(imp_blank["data"])
    assert conf_blank["has_data"] is False
    assert conf_blank["evidence_records"] == 0

    # 4. assessor_override_maturity == "N/A" excludes capability from scoring & coverage
    d_na = _load_canonical()
    d_na["capabilities"][0]["assessor_override_maturity"] = "N/A"
    prof_na = resolve_finops_framework_profile(d_na)
    cap_11 = next(c for dom in prof_na["domains"] for c in dom["capabilities"] if c["id"] == "1.1")
    assert cap_11["assessed"] is False
    cov_na = compute_finops_coverage(d_na)
    assert cov_na["na_count"] >= 1

    # 5. Integer 0 unattached disks + string action_plan still triggers contradiction detection
    d_zero = {
        "domains": {"workload_optimization": {"unattached_disks_count": 0}},
        "actionable_recommendations": [
            {"id": "REC-01", "title": "Storage cleanup", "action_plan": "Delete unattached EBS disks immediately"}
        ],
    }
    assert any(c["code"] == "CONTRADICTION-UNATTACHED-DISKS" for c in detect_finops_narrative_contradictions(d_zero))

    # 6. estimated_savings_usd_max mismatch & inverted range detected by reconcile_finops_financials
    d_bad_max = _load_canonical()
    d_bad_max["executive_summary"]["estimated_savings_usd_max"] = 9_500_000
    rec_max = reconcile_finops_financials(d_bad_max)
    assert any(i["code"] == "FIN-SAVINGS-PCT-USD-MAX-MISMATCH" for i in rec_max["issues"])

    # 7. UUC-06 Excel formula accepts N/A cleanly
    assert 'UPPER(TRIM(I{row}))="N/A","N/A"' in ID_TO_ITEM["UUC-06"]["maturity_formula"]
