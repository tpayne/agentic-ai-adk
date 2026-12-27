"""Checks that keep a FinOps report's claims, order and links honest."""
import copy
import json

import docx
import pytest

from process_toolkit import paths
from process_toolkit.docgen.finops_charts import resolve_finops_framework_profile
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.finops import validation as v
from process_toolkit.finops.etl import etl_merge_finops_extractions


def _roadmap(p1, p2):
    return {"roadmap": {"phase_1_quick_wins": p1, "phase_2_foundations": p2}}


BUY = "Purchase 1-year database reservations"
RIGHTSIZE = "Automate rightsizing pull requests"


@pytest.mark.parametrize("p1,p2,flagged", [
    ([BUY], [RIGHTSIZE], True),
    ([{"action": BUY}], [{"action": RIGHTSIZE}], True),
    ([RIGHTSIZE], [BUY], False),
    ([RIGHTSIZE, BUY], [], False),
    (["Model database reservations with Finance"], [RIGHTSIZE, BUY], False),
    ([BUY], [], False),
])
def test_commitments_before_rightsizing_are_reported(p1, p2, flagged):
    data = _roadmap(p1, p2)
    before = copy.deepcopy(data)
    assert bool(v.detect_roadmap_sequence_issues(data)) is flagged
    assert data == before


def _full():
    return {
        "document_metadata": {"organization_name": "Acme"},
        "executive_summary": {
            "overall_maturity": "Walk", "maturity_score": 3.0, "annual_cloud_spend_estimate": "$10,000,000",
            "estimated_savings_percentage": "10% - 20%",
        },
        "domains": {
            "budgeting_and_forecasting": {
                "maturity": "Walk", "budget_alerting_mechanisms": "Real-time ML anomaly detection (<2h)",
            },
            "organizational_governance_and_culture": {"maturity": "Run", "control_plane_guardrails": "Partial service guardrails"},
        },
        "capabilities": [{
            "id": "2.2", "capability": "Usage Optimization", "current_score": 2.8, "target_score": 4.2,
            "current_situation": "Manual reviews.", "recommendation": "Automate them.",
            "benefits": [{"title": "Faster", "detail": "Cuts reporting time by 60%."}],
        }],
        "observations_and_findings": [{"id": "FIND-1", "title": "Low CPU", "description": "24% CPU"}],
        "actionable_recommendations": [{
            "id": "REC-1", "finding_id": "FIND-1", "title": "Rightsize compute", "domain": "Optimize Usage & Cost",
            "benefit_type": "Direct Spend Reduction", "estimated_annual_savings_usd": 400000,
            "financial_impact": "$400k/yr", "priority": "P1",
        }],
        "roadmap": {"phase_1_quick_wins": [{"action": "Rightsize", "recommendation_id": "REC-1"}]},
    }


def test_savings_position_separates_the_unscoped_part():
    pos = v.compute_savings_position(_full())
    assert (pos["range_low_usd"], pos["range_high_usd"]) == (1_000_000, 2_000_000)
    assert pos["quantified_usd"] == 400_000
    assert (pos["unscoped_low_usd"], pos["unscoped_high_usd"]) == (600_000, 1_600_000)


def test_benefit_figures_need_a_basis():
    data = _full()
    assert len(v.detect_unsupported_benefit_claims(data)) == 1
    data["capabilities"][0]["benefits"][0]["basis"] = "Timed over two month-end closes."
    assert v.detect_unsupported_benefit_claims(data) == []


def test_traceability_shows_gaps_instead_of_filling_them():
    row = v.build_finops_traceability(_full())[0]
    assert (row["finding_id"], row["recommendation_id"], row["phase"]) == ("FIND-1", "REC-1", "Phase 1")
    assert row["owner"] == row["success_measure"] == ""
    assert v.detect_traceability_gaps(_full())


def test_running_anomaly_detection_is_not_recommended_again():
    caps = {c["id"]: c for d in resolve_finops_framework_profile(_full())["domains"] for c in d["capabilities"]}
    text = json.dumps([caps["1.4"]["recommendation"], caps["1.4"]["action_items"]]).lower()
    assert "tune" in text
    assert not any(f"{verb} anomaly detection" in text for verb in ("enable", "activate", "implement", "deploy"))

    data = _full()
    data["actionable_recommendations"][0]["title"] = "Activate real-time ML anomaly detection"
    assert any("anomaly" in w.lower() for w in v.validate_finops_consistency(data)["warnings"])


def test_inherited_run_rating_with_partial_control_is_provisional_and_unchanged():
    caps = {c["id"]: c for d in resolve_finops_framework_profile(_full())["domains"] for c in d["capabilities"]}
    assert caps["4.3"]["rating_inherited"] and caps["4.3"]["provisional_reason"]
    assert caps["4.3"]["current_score"] == 4.5


def test_import_keeps_finding_and_roadmap_links_after_renumbering(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    def source(n):
        return {
            "document_metadata": {"organization_name": "Acme"},
            "observations_and_findings": [{"finding_id": "F1", "title": f"Finding {n}", "description": f"Detail {n}"}],
            "actionable_recommendations": [{"recommendation_id": "R1", "finding_id": "F1", "title": f"Fix {n}"}],
        }
    etl_merge_finops_extractions([source("a"), source("b")])
    saved = json.loads((tmp_path / "finops_data.json").read_text())
    titles = {f["finding_id"]: f["title"] for f in saved["observations_and_findings"]}
    links = {r["title"]: titles[r["finding_id"]] for r in saved["actionable_recommendations"]}
    assert links == {"Fix a": "Finding a", "Fix b": "Finding b"}


def test_report_states_what_the_numbers_rest_on(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))
    data = _full()
    data["lens_assessments"] = [{
        "capability": "Allocation", "target_group": "Finance", "progress_percentage": "10%",
        "current_lenses": {"knowledge": 3, "process": 3, "metrics": 3, "adoption": 2, "automation": 2, "total": 13},
        "target_lenses": {"knowledge": 4, "process": 4, "metrics": 4, "adoption": 3, "automation": 3, "total": 18},
    }]
    data["questionnaire_responses"] = [
        {"id": "2.2.1", "target_field": "x", "confidence": "High", "evidence": "Billing export"},
    ]
    data["roadmap"]["phase_1_quick_wins"] += [{"action": "Load SaaS bills", "capability_id": "1.1"}, "Tidy dashboards"]
    (tmp_path / "finops_data.json").write_text(json.dumps(data))
    result = create_standard_doc_from_file("finops_data.json", schema_type="finops")
    assert result.startswith("SUCCESS:"), result
    doc = docx.Document(str(next(tmp_path.glob("*.docx"))))
    text = "\n".join([p.text for p in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells])
    for phrase in ("Not yet scoped", "Individually Assessed", "Wider domain", "provisional", "Percent of Target", "72%",
                   "To be assigned", "To be agreed", "Generated On", "(Direct Spend Reduction)",
                   "Quantified in recommendations (gross)", "13 Rated Capabilities (2 individually assessed, 11 inherited)",
                   "This rates the evidence collected", "therefore provisional", "[Capability 1.1]", "Tidy dashboards [No linked recommendation]"):
        assert phrase in text, phrase
    for phrase in ("industry peer benchmark", "Industry Benchmark", "By implementing these recommendations", "To advance "):
        assert phrase not in text, phrase
    footer = doc.sections[-1].footer.paragraphs[0].text
    assert footer.startswith("Private and Confidential") and footer.count("Confidential") == 1
    assert " PAGE " in doc.sections[-1].footer._element.xml
    toc = [p for p in doc.paragraphs if p.style.name.lower().startswith("toc ")]
    assert toc and all(" PAGEREF " in p._p.xml for p in toc)
    # A real contents table for Word to refresh, showing page numbers before it does
    assert " TOC " in toc[0]._p.xml
    shown = [int(p.text.rsplit("\t", 1)[1]) for p in toc]
    assert shown == sorted(shown) and shown[0] > 1


def test_overlap_is_named_but_no_net_figure_is_invented():
    data = _full()
    data["actionable_recommendations"].append({
        "id": "REC-2", "title": "Buy savings plan commitments", "benefit_type": "Direct Spend Reduction",
        "estimated_annual_savings_usd": 100000,
    })
    pos = v.compute_savings_position(data)
    assert pos["quantified_usd"] == 500_000
    assert pos["overlapping_recommendation_ids"] == ["REC-1", "REC-2"]
    assert not any("net" in key for key in pos)


@pytest.mark.parametrize("phase,text,flagged", [
    ("phase_2_foundations", "Roll out tag checks across 100% of repositories", True),
    ("phase_1_quick_wins", "Extend rightsizing to all teams", True),
    ("phase_2_foundations", "Pilot tag checks with one team, then review all results", False),
    ("phase_3_scale_and_culture", "Extend rightsizing to all teams", False),
    ("phase_2_foundations", "Start with the early-adopter teams", False),
])
def test_early_organization_wide_rollouts_are_reported(phase, text, flagged):
    assert bool(v.detect_overambitious_timing({"roadmap": {phase: [text]}})) is flagged


def test_commitment_purchase_needs_baseline_and_exposure_checks():
    rec = {"id": "R", "title": "Expand database reservations", "action_plan": ["Purchase 3-year reservations"]}
    message = v.detect_ungated_commitments({"actionable_recommendations": [rec]})[0]["message"]
    assert "baseline" in message and "exposure" in message
    rec["action_plan"] = ["Validate the baseline after rightsizing", "Review existing commitment exposure", "Buy reservations"]
    assert v.detect_ungated_commitments({"actionable_recommendations": [rec]}) == []
    assert v.detect_ungated_commitments({"actionable_recommendations": [{"id": "T", "title": "Tag resources"}]}) == []


@pytest.mark.parametrize("value,text", [
    (1_400_000, "$1.40M"), (850_000, "$850k"), (175_000, "$175k"), (2_425_000, "$2.425M"), (1_975_000, "$1.975M"),
])
def test_printed_savings_add_up_by_hand(value, text):
    assert v.format_savings_usd(value) == text


def test_review_only_asks_for_what_the_author_can_fix():
    """A new assessment that gives no savings range, owners or measures must still be able to pass its review."""
    data = {
        "executive_summary": {"annual_cloud_spend_estimate": "$6,500,000", "annual_cloud_spend_usd": 6_500_000, "estimated_savings_percentage": "10-15%"},
        "capabilities": [{"capability": "Rate Optimization", "benefits": [{"title": "Lower rates", "detail": "Lower unit cost for steady usage"}]}],
        "observations_and_findings": [{"id": "F-1", "title": "Low coverage"}],
        "actionable_recommendations": [{"id": "R-1", "title": "Rightsize compute", "action_plan": ["Review usage"]}],
        "roadmap": {"phase_1": [{"action": "Review compute usage"}]},
    }
    result = v.validate_finops_consistency(data)
    checks = " ".join(result["quality_checks"])
    assert "Set its finding_id to the finding it answers: F-1" in checks and 'Add recommendation_id "R-1"' in checks
    assert "owner" not in checks and "$650,000" not in checks
    assert any("$650,000" in g for g in result["client_gaps"]) and any("owner" in g for g in result["client_gaps"])

    data["actionable_recommendations"][0]["finding_id"] = "F-1"
    data["roadmap"]["phase_1"][0]["recommendation_id"] = "R-1"
    assert v.validate_finops_consistency(data)["quality_checks"] == []


def test_savings_range_with_one_percent_sign():
    from process_toolkit.finops.spreadsheet import parse_savings_pct_range

    for text in ("10-15%", "10 – 15 %", "10 to 15%", "10% - 15%"):
        assert parse_savings_pct_range(text) == (10.0, 15.0), text
    assert parse_savings_pct_range("15% ($4.4M-$5.9M/yr)") == (15.0, 15.0)
