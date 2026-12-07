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
