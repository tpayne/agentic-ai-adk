"""Single-source-of-truth invariants & regression tests for the 2026 FinOps taxonomy."""

from collections import defaultdict
import openpyxl
import pytest

from process_toolkit.docgen.finops_charts import FINOPS_FRAMEWORK_DOMAINS
from process_toolkit.finops.spreadsheet import (
    FINOPS_CAPABILITIES_2026,
    export_finops_assessment_spreadsheet,
)
from process_toolkit.finops.taxonomy import (
    CAPABILITY_BY_ID,
    CAPABILITY_WEIGHTING_GUIDANCE,
    DEFAULT_CAPABILITY_WEIGHTS,
    DEFAULT_SCORECARD_AREA_WEIGHTS,
    DOMAIN_BY_KEY,
    DOMAIN_DISPLAY_NAMES,
    DOMAIN_TO_CAPABILITIES,
    FINOPS_CAPABILITIES,
    FINOPS_DOMAINS,
    FINOPS_SCORECARD_AREAS,
    LEGACY_CAPABILITY_ALIASES,
    LEGACY_DOMAIN_ROUTING,
    LEGACY_DOMAIN_WEIGHT_KEYS,
    SCORECARD_AREA_LABELS,
    canonical_capability_lookup,
    legacy_domain_effective_weight,
)
from process_toolkit.finops.update import _recalculate_maturities_and_score
from process_toolkit.finops import weights as weights_mod


def test_taxonomy_structural_invariants():
    assert len(FINOPS_DOMAINS) == 4
    assert len(FINOPS_CAPABILITIES) == 22
    assert len(FINOPS_SCORECARD_AREAS) == 8
    assert len(LEGACY_DOMAIN_ROUTING) == 9

    assert round(sum(DEFAULT_CAPABILITY_WEIGHTS.values()), 2) == 100.0
    assert round(sum(DEFAULT_SCORECARD_AREA_WEIGHTS.values()), 2) == 100.0

    # Every capability has non-empty metadata & guidance
    for cap in FINOPS_CAPABILITIES:
        assert cap.domain_key in DOMAIN_BY_KEY
        assert cap.weighting_guidance.strip()
        assert cap.former_name.strip()
        assert cap.focus.strip()

    # Scorecard areas partition all 22 capabilities cleanly (no duplicates, no omissions)
    rolled_up = [c for area in FINOPS_SCORECARD_AREAS for c in area.capability_names]
    assert len(rolled_up) == 22
    assert set(rolled_up) == set(DEFAULT_CAPABILITY_WEIGHTS.keys())

    # Shared scorecard bucket shares sum to 1.0 for every bucket referenced by legacy routing
    bucket_shares = defaultdict(float)
    for route in LEGACY_DOMAIN_ROUTING:
        bucket_shares[route.scorecard_area_id] += route.share_of_area
    for area_id, total_share in bucket_shares.items():
        assert total_share == pytest.approx(1.0, abs=1e-6), f"{area_id} shares sum to {total_share}"


def test_onboarding_workloads_alias_is_unambiguous_everywhere():
    lookup = canonical_capability_lookup()
    assert lookup["onboarding workloads"] == "Planning & Estimating"
    assert LEGACY_CAPABILITY_ALIASES["onboarding workloads"] == "Planning & Estimating"

    # Verify in finops_charts.FINOPS_FRAMEWORK_DOMAINS aliases: ONLY Planning & Estimating claims it
    claimants = [
        cap["name"]
        for dom in FINOPS_FRAMEWORK_DOMAINS
        for cap in dom["capabilities"]
        if "onboarding workloads" in [a.lower() for a in cap.get("aliases", [])]
    ]
    assert claimants == ["Planning & Estimating"]


def test_all_modules_derive_from_single_source_of_truth():
    # weights.py re-exports match taxonomy.py identically
    assert weights_mod.DOMAIN_TO_CAPABILITIES == DOMAIN_TO_CAPABILITIES
    assert weights_mod.DOMAIN_DISPLAY_NAMES == DOMAIN_DISPLAY_NAMES
    assert weights_mod.DEFAULT_CAPABILITY_WEIGHTS == DEFAULT_CAPABILITY_WEIGHTS
    assert weights_mod.SCORECARD_AREA_LABELS == SCORECARD_AREA_LABELS
    assert weights_mod.LEGACY_DOMAIN_WEIGHT_KEYS == LEGACY_DOMAIN_WEIGHT_KEYS

    # spreadsheet.py 5-Lens Rubric capability table matches taxonomy 22/22
    assert len(FINOPS_CAPABILITIES_2026) == 22
    rubric_by_name = {r["capability"]: r["domain"] for r in FINOPS_CAPABILITIES_2026}
    for cap in FINOPS_CAPABILITIES:
        assert rubric_by_name[cap.name] == DOMAIN_DISPLAY_NAMES[cap.domain_key]

    # finops_charts.py domains & capabilities match taxonomy 4/4 and 22/22
    assert len(FINOPS_FRAMEWORK_DOMAINS) == 4
    chart_caps = {}
    for dom in FINOPS_FRAMEWORK_DOMAINS:
        assert dom["title"] == DOMAIN_BY_KEY[dom["key"]].display_name
        for cap in dom["capabilities"]:
            chart_caps[cap["id"]] = (cap["name"], dom["key"], cap["aliases"])
    assert set(chart_caps.keys()) == set(CAPABILITY_BY_ID.keys())
    for cid, spec in CAPABILITY_BY_ID.items():
        name, dom_key, aliases = chart_caps[cid]
        assert name == spec.name
        assert dom_key == spec.domain_key
        for legacy in spec.legacy_aliases:
            assert legacy in aliases


def test_excel_weights_guidance_and_scorecard_rubrics_have_no_blanks_or_drift(tmp_path):
    out_file = tmp_path / "ssot_check.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(out_file), blank_template=True)
    wb = openpyxl.load_workbook(str(out_file))

    # All 22 rows on Capability Weights & Config must have non-empty guidance matching taxonomy
    ws_w = wb["Capability Weights & Config"]
    seen_caps = []
    for r in range(11, 33):
        cap_name = ws_w.cell(row=r, column=2).value
        guidance = str(ws_w.cell(row=r, column=7).value or "").strip()
        seen_caps.append(cap_name)
        assert guidance == CAPABILITY_WEIGHTING_GUIDANCE[cap_name], f"Blank/drifted guidance for {cap_name}"
    assert set(seen_caps) == set(DEFAULT_CAPABILITY_WEIGHTS.keys())

    # Scorecard labels and Rubric rows both come from FINOPS_SCORECARD_AREAS
    ws_sc = wb["Maturity Scorecard & Grading"]
    for idx, area in enumerate(FINOPS_SCORECARD_AREAS):
        assert ws_sc.cell(row=10 + idx, column=1).value == area.id
        assert ws_sc.cell(row=10 + idx, column=2).value == area.label
        # Rubric section starts at row 22 (10..17 data, 18 composite, 19 note, 20 spacer, 21 title, 22 header, 23..30 rows)
        rubric_row = 23 + idx
        assert ws_sc.cell(row=rubric_row, column=1).value == area.id
        assert ws_sc.cell(row=rubric_row, column=2).value == area.short_domain


def test_shared_bucket_weight_routing_avoids_double_counting_sustainability():
    # Governance (CAP-008 = 20.0%) = Run (4.5), Sustainability (10% of CAP-006 = 1.1%) = Crawl (1.5)
    assert legacy_domain_effective_weight("organizational_governance_and_culture") == pytest.approx(20.0)
    assert legacy_domain_effective_weight("sustainability") == pytest.approx(1.1)
    assert legacy_domain_effective_weight("workload_optimization") == pytest.approx(9.9)
    assert legacy_domain_effective_weight("cost_allocation_and_metadata") == pytest.approx(13.2)
    assert legacy_domain_effective_weight("ai_and_data_platforms") == pytest.approx(1.8)

    data = {
        "document_metadata": {"organization_name": "WeightCheck Corp"},
        "domains": {
            "organizational_governance_and_culture": {"maturity": "Run"},
            "sustainability": {"maturity": "Crawl"},
        },
        "executive_summary": {},
    }
    _recalculate_maturities_and_score(data)
    expected = round((4.5 * 20.0 + 1.5 * 1.1) / (20.0 + 1.1), 2)
    assert data["executive_summary"]["maturity_score"] == pytest.approx(expected, abs=0.01)
    assert data["executive_summary"]["overall_maturity"] == "Run"


def test_canonical_example_finops_json_consistency_and_cascades():
    """Verifies canonical example finops_data.json integrity and downstream cascades:
    1. All domain names across capabilities, observations_and_findings, and actionable_recommendations
       use the 4 canonical 2026 FinOps Foundation domains (no legacy 'Cloud Usage & Cost').
    2. All lens_assessments capabilities use canonical 2026 names (no 'Commitment Discounts').
    3. document_metadata has no duplicate alias keys (assessment_lead / assessment_scope).
    4. executive_summary includes typed numeric fields honored by savings bridge & simulation.
    5. actionable_recommendations uses list[str] action_plan and valid capability_id / finding_id FKs.
    6. resolve_finops_framework_profile still resolves all 22 capabilities as assessed (no accidental suppression).
    """
    import json
    from pathlib import Path

    from process_toolkit.docgen.finops_charts import (
        compute_spend_savings_bridge,
        resolve_finops_framework_profile,
    )
    from process_toolkit.finops.simulation import simulate_finops_savings_and_risk
    from process_toolkit.finops.taxonomy import CAPABILITY_BY_ID, CAPABILITY_BY_NAME, DOMAIN_DISPLAY_NAMES
    from process_toolkit.schema.finops_json import validate_finops_json

    example_path = (
        Path(__file__).resolve().parents[4]
        / "samples"
        / "GCP"
        / "ProcessEngineering"
        / "examples"
        / "FinOps"
        / "finops_data.json"
    )
    data = json.loads(example_path.read_text(encoding="utf-8"))
    val = validate_finops_json(data)
    assert val["valid"] is True, f"Example JSON failed validation: {val['issues']}"

    canonical_domains = set(DOMAIN_DISPLAY_NAMES.values())
    for cap in data["capabilities"]:
        assert cap["domain"] in canonical_domains, f"Non-canonical domain on capability {cap['id']}: {cap['domain']}"
        assert cap["id"] in CAPABILITY_BY_ID
        assert cap["capability"] in CAPABILITY_BY_NAME

    finding_ids = {f["id"] for f in data["observations_and_findings"]}
    for fnd in data["observations_and_findings"]:
        assert fnd["domain"] in canonical_domains, f"Non-canonical domain on finding {fnd['id']}: {fnd['domain']}"
        assert fnd["capability_id"] in CAPABILITY_BY_ID
        assert fnd["capability"] == CAPABILITY_BY_ID[fnd["capability_id"]].name

    for rec in data["actionable_recommendations"]:
        assert rec["domain"] in canonical_domains, f"Non-canonical domain on rec {rec['id']}: {rec['domain']}"
        assert rec["capability_id"] in CAPABILITY_BY_ID
        assert rec["capability"] == CAPABILITY_BY_ID[rec["capability_id"]].name
        if rec.get("finding_id") is not None:
            assert rec["finding_id"] in finding_ids
        assert isinstance(rec["action_plan"], list) and len(rec["action_plan"]) >= 2
        assert all(isinstance(s, str) and s.strip() for s in rec["action_plan"])

    for la in data["lens_assessments"]:
        assert la["capability"] in CAPABILITY_BY_NAME, f"Legacy capability in lens_assessments: {la['capability']}"

    meta = data["document_metadata"]
    assert "assessment_lead" not in meta and "assessment_scope" not in meta
    assert meta.get("assessor") and meta.get("scope")

    es = data["executive_summary"]
    assert es["annual_cloud_spend_usd"] == 24500000
    assert es["estimated_savings_pct_min"] == 18.0
    assert es["estimated_savings_pct_max"] == 24.0

    # Typed numeric fields work even when formatted display strings are omitted
    typed_only = {
        "document_metadata": {"organization_name": "TypedMetrics Co"},
        "executive_summary": {
            "annual_cloud_spend_usd": 30000000,
            "estimated_savings_pct_min": 20.0,
            "estimated_savings_pct_max": 20.0,
        },
        "domains": {"rate_optimization": {"commitment_coverage_percentage": "60%"}},
    }
    bridge = compute_spend_savings_bridge(typed_only)
    assert bridge is not None
    assert bridge["baseline_m"] == 30.0
    assert bridge["total_savings_m"] == 6.0

    sim = simulate_finops_savings_and_risk(typed_only)
    assert sim["baseline_annual_spend"] == 30000000.0

    # All 22 capabilities remain assessed on the canonical example
    prof = resolve_finops_framework_profile(data)
    assert prof["assessed_capability_count"] == 22


def test_blind_review_regressions_fixed(tmp_path):
    """Covers every verified bug surfaced during the two-angle blind code review."""
    import math
    import docx
    import openpyxl
    import pptx

    from process_toolkit.docgen.finops_charts import compute_spend_savings_bridge
    from process_toolkit.docgen.presentation import generate_finops_deck
    from process_toolkit.docgen.structure import _set_cell_bullets
    from process_toolkit.finops.spreadsheet import (
        ID_TO_ITEM,
        _eval_choice_maturity_formula,
        _eval_numeric_maturity_formula,
        export_finops_assessment_spreadsheet,
        parse_spend_to_usd,
    )
    from process_toolkit.finops.update import _recalculate_maturities_and_score
    from process_toolkit.finops.validation import (
        FinOpsMissingCriticalDataError,
        has_any_captured_assessment_data,
        has_captured_executive_summary,
        validate_finops_critical_data,
    )
    from process_toolkit.schema.finops_json import load_finops_template

    # 1. Blank template must NOT trigger captured Executive Summary via default currency
    blank = load_finops_template()
    assert has_captured_executive_summary(blank) is False
    assert has_any_captured_assessment_data(blank) is False
    blank["document_metadata"]["organization_name"] = "EmptyOrg"
    with pytest.raises(FinOpsMissingCriticalDataError):
        validate_finops_critical_data(blank)
    # Even explicit currency-only dict must not count as captured Executive Summary
    assert has_captured_executive_summary({"executive_summary": {"currency": "USD"}}) is False

    # 2. _eval_choice_maturity_formula handles OR(...) choices containing parentheses
    for qid in ("UUC-11C", "UUC-11D", "QBV-03", "OPT-RATE-03"):
        item = ID_TO_ITEM[qid]
        for ch in item["choices"]:
            res = _eval_choice_maturity_formula(item, ch)
            assert res in ("Crawl", "Walk", "Run", "N/A"), f"{qid} choice {ch!r} returned {res!r}"
    assert _eval_choice_maturity_formula(ID_TO_ITEM["QBV-03"], "Decreasing / Improving (Last 12 Months)") == "Run"
    assert _eval_choice_maturity_formula(ID_TO_ITEM["UUC-11C"], "Direct CSP Relationship (No Restrictions)") == "Run"
    assert _eval_choice_maturity_formula(ID_TO_ITEM["UUC-11D"], "Every Few Days (2-5 Days)") == "Walk"
    assert _eval_choice_maturity_formula(ID_TO_ITEM["OPT-RATE-03"], "1-Year Only (Conservative)") == "Walk"

    # 3. _eval_numeric_maturity_formula exact parity across numeric items & legacy aliases
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["OPT-RATE-01"], 75.0) == "Run"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["OPT-RATE-02"], 90.0) == "Walk"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["OPT-RATE-06"], 20.0) == "Run"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["OPT-WORK-05"], 35.0) == "Walk"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["OPT-WORK-06"], 85.0) == "Walk"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["MGT-02"], 2.0) == "Run"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["MGT-03"], 4.0) == "Run"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["WO-05"], 0.0) == "Run"
    assert _eval_numeric_maturity_formula(ID_TO_ITEM["NET-01"], 3.0) == "Run"

    # 4. QBV-05 choice Normalized Value uses TRIM (not VALUE) so "12 Months Rolling" matches Run
    blank_xlsx = tmp_path / "qbv05_check.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(blank_xlsx), blank_template=True)
    wb_b = openpyxl.load_workbook(str(blank_xlsx))
    ws_qbv = wb_b["Quantify Business Value"]
    for r in range(5, ws_qbv.max_row + 1):
        if ws_qbv.cell(r, 1).value == "QBV-05":
            norm_f = str(ws_qbv.cell(r, 9).value or "")
            assert "TRIM(" in norm_f and "VALUE(" not in norm_f, f"QBV-05 Col I must not strip number: {norm_f}"
            break

    # 5. parse_spend_to_usd does not explode on descriptive words or leading years
    assert parse_spend_to_usd("$18,500,000 multi-cloud") == 18_500_000.0
    assert parse_spend_to_usd("$12,500,000 blended") == 12_500_000.0
    assert parse_spend_to_usd("$5,000,000 budget") == 5_000_000.0
    assert parse_spend_to_usd("FY2026: $24,500,000") == 24_500_000.0
    assert parse_spend_to_usd("Trailing 12 months: $24.5M") == 24_500_000.0
    assert parse_spend_to_usd("$500 thousand") == 500_000.0
    assert parse_spend_to_usd("$20M - $30M") == 25_000_000.0
    assert parse_spend_to_usd("Approx, $24.5M") == 24_500_000.0

    # 6. compute_spend_savings_bridge guards NaN/inf/negative & formats equal min==max cleanly
    bad_bridge = compute_spend_savings_bridge({
        "executive_summary": {"annual_cloud_spend_usd": 10_000_000, "estimated_savings_pct_min": float("nan")},
    })
    assert bad_bridge is None
    eq_bridge = compute_spend_savings_bridge({
        "executive_summary": {
            "annual_cloud_spend_usd": 30_000_000,
            "estimated_savings_pct_min": 20.0,
            "estimated_savings_pct_max": 20.0,
        },
    })
    assert eq_bridge is not None and eq_bridge["savings_range_label"] == "20%"

    # 7. Partial export with ONLY QBV-07 (CAP-002) must NOT emit a phantom CAP-001 row
    partial_cap2 = tmp_path / "partial_cap2.xlsx"
    export_finops_assessment_spreadsheet(
        output_path=str(partial_cap2),
        data={
            "document_metadata": {"organization_name": "AnomalyOnly Co"},
            "domains": {"budgeting_and_forecasting": {"budget_alerting_mechanisms": "Real-time ML Anomaly Detection (<2h)"}},
        },
    )
    wb_p = openpyxl.load_workbook(str(partial_cap2))
    ws_sc_p = wb_p["Maturity Scorecard & Grading"]
    sc_ids = []
    for r in range(10, 18):
        val = str(ws_sc_p.cell(r, 1).value or "")
        if val == "COMPOSITE":
            break
        if val.startswith("CAP-"):
            sc_ids.append(val)
    assert sc_ids == ["CAP-002"]

    # 8. update.py averages ALL scored fields across domains (not single-field clobbering)
    multi_dom = {
        "document_metadata": {"organization_name": "MultiDom Co"},
        "domains": {
            "network_and_data_transfer": {
                "egress_spend_percentage": "4%",  # Run (4.5)
                "private_connectivity_status": "All Traffic Routes via NAT Gateways",  # Crawl (1.5)
            },
            "rate_optimization": {
                "commitment_coverage_percentage": "55%",  # Walk (3.0)
                "commitment_utilization_percentage": "97%",  # Run (4.5)
                "spot_preemptible_adoption": "30%",  # Run (4.5)
            },
        },
        "executive_summary": {},
    }
    _recalculate_maturities_and_score(multi_dom)
    assert multi_dom["domains"]["network_and_data_transfer"]["maturity"] == "Walk"  # avg 3.0
    assert multi_dom["domains"]["rate_optimization"]["maturity"] == "Run"  # avg 4.0

    # 9. _set_cell_bullets filters None, supports dict description, and preserves single-bullet prose
    d_tmp = docx.Document()
    tbl = d_tmp.add_table(rows=1, cols=3)
    _set_cell_bullets(tbl.rows[0].cells[0], ["Step 1", None, {"description": "Step 2"}])
    assert tbl.rows[0].cells[0].text == "• Step 1\n• Step 2"
    _set_cell_bullets(tbl.rows[0].cells[1], "Line A\nLine B")
    assert tbl.rows[0].cells[1].text == "• Line A\nLine B"

    # 10. Typed-only PPTX renders spend/savings KPIs and never prints literal "None"
    typed_pptx_data = {
        "document_metadata": {"organization_name": "TypedDeck Co"},
        "executive_summary": {
            "annual_cloud_spend_usd": 30_000_000,
            "estimated_savings_pct_min": 18.0,
            "estimated_savings_pct_max": 24.0,
        },
        "domains": {"rate_optimization": {"commitment_coverage_percentage": "75%", "maturity": "Run"}},
    }
    deck_path = generate_finops_deck(typed_pptx_data, process_name="TypedDeck")
    prs = pptx.Presentation(deck_path)
    all_deck_txt = "\n".join(sh.text_frame.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame)
    assert "midpoint of the None" not in all_deck_txt
    assert "$30,000,000" in all_deck_txt
    assert "18% - 24%" in all_deck_txt


