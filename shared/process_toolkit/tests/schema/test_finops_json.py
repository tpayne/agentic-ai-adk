import pytest

from process_toolkit.schema.finops_json import (
    diagnose_finops_missing_fields,
    extract_valid_json,
    load_finops_template,
    load_master_finops_json,
    persist_final_finops_json,
    validate_finops_json,
)


def _valid_metadata():
    return {
        "document_id": "FINOPS-2026-001",
        "title": "Cloud FinOps Maturity & Optimization Assessment",
        "organization_name": "Acme Global Enterprises",
        "assessor": "Antigravity FinOps Principal",
        "scope": "Multi-Cloud (AWS + GCP)",
        "assessment_date": "2026-11-28",
        "version": "1.0",
        "status": "Final",
    }


def _sample_populated_finops_doc():
    doc = load_finops_template()
    doc["document_metadata"].update(_valid_metadata())
    doc["executive_summary"].update({
        "overall_maturity": "Crawl",
        "maturity_score": 2.2,
        "annual_cloud_spend_estimate": "$12,000,000",
        "executive_takeaway": "Baseline FinOps assessment summary.",
    })
    doc["domains"]["cost_allocation_and_metadata"].update({
        "allocation_percentage": "64%",
        "tagging_policy_status": "Informal policy",
        "maturity": "Crawl",
    })
    doc["domains"]["rate_optimization"].update({
        "commitment_coverage_percentage": "38%",
        "maturity": "Crawl",
    })
    return doc


def test_load_master_finops_json_falls_back_to_blank_template_when_no_baseline_exists():
    result = load_master_finops_json()
    assert result == load_finops_template()
    # Regression guard: blank template must contain zero hardcoded dummy client data
    import json
    serialized = json.dumps(result).lower()
    assert "acme" not in serialized
    assert "12,000,000" not in serialized
    assert result["document_metadata"]["organization_name"] == ""
    assert result["executive_summary"]["annual_cloud_spend_estimate"] == ""
    assert result["executive_summary"]["overall_maturity"] == ""
    assert result["executive_summary"]["maturity_score"] is None
    assert result["maturity_matrix"] == []
    assert result["observations_and_findings"] == []
    assert result["actionable_recommendations"] == []

    # A fresh session must diagnose at 0% completion with all 8 core areas missing
    diag = diagnose_finops_missing_fields(result)
    assert diag["completion_percentage"] == 0
    assert diag["is_complete"] is False
    assert len(diag["missing_areas"]) == 8


def test_validate_rejects_blank_unpopulated_template():
    template = load_finops_template()
    result = validate_finops_json(template)
    assert result["valid"] is False
    assert any("organization_name" in issue for issue in result["issues"])


def test_validate_rejects_missing_document_metadata():
    result = validate_finops_json({"domains": {}})
    assert not result["valid"]
    assert any("document_metadata" in issue for issue in result["issues"])


def test_validate_rejects_missing_required_metadata_fields():
    result = validate_finops_json({"document_metadata": {"document_id": "FINOPS-001"}})
    assert not result["valid"]
    assert any("organization_name" in issue or "title" in issue for issue in result["issues"])


def test_validate_accepts_populated_and_partial_assessments():
    doc = _sample_populated_finops_doc()
    result = validate_finops_json(doc)
    assert result["valid"] is True
    assert result["issues"] == []


def test_validate_rejects_invalid_maturity_level():
    doc = _sample_populated_finops_doc()
    doc["executive_summary"]["overall_maturity"] = "Fly"  # Invalid, must be Crawl/Walk/Run
    result = validate_finops_json(doc)
    assert not result["valid"]
    assert any("overall_maturity" in issue for issue in result["issues"])


def test_validate_rejects_out_of_range_maturity_score():
    doc = _sample_populated_finops_doc()
    doc["executive_summary"]["maturity_score"] = 5.5  # Invalid, must be between 1.0 and 5.0
    result = validate_finops_json(doc)
    assert not result["valid"]
    assert any("maturity_score" in issue for issue in result["issues"])


def test_validate_checks_domains_maturity_level():
    doc = _sample_populated_finops_doc()
    doc["domains"]["rate_optimization"]["maturity_level"] = "Sprint"  # Invalid
    result = validate_finops_json(doc)
    assert not result["valid"]
    assert any("rate_optimization" in issue for issue in result["issues"])


def test_diagnose_finops_missing_fields_on_empty_dict():
    diag = diagnose_finops_missing_fields({})
    assert "completion_percentage" in diag
    assert diag["completion_percentage"] == 0
    assert diag["is_complete"] is False
    assert len(diag["missing_areas"]) == 8
    assert len(diag["guided_questions"]) == 8


def test_diagnose_finops_missing_fields_on_populated_data():
    doc = {
        "document_metadata": {
            "organization_name": "Acme Corp",
            "scope": "AWS Infrastructure",
        },
        "executive_summary": {
            "annual_cloud_spend_estimate": "$12,000,000",
        },
        "domains": {
            "cost_allocation_and_metadata": {
                "allocation_percentage": "82%",
                "tagging_policy_status": "Enforced in Terraform",
            },
            "budgeting_and_forecasting": {
                "forecasting_cadence": "Monthly",
                "budget_alerting_mechanisms": "Slack alerts at 80%",
            },
            "rate_optimization": {
                "commitment_coverage_percentage": "75%",
            },
            "workload_optimization": {
                "idle_and_orphaned_resource_cleanup": "Automated AWS Instance Scheduler",
                "compute_rightsizing_cadence": "Bi-weekly rightsizing reviews",
            },
            "unit_economics_and_kpis": {
                "primary_unit_metrics": "Cost per active user",
            },
            "organizational_governance_and_culture": {
                "finops_operating_model": "Hub and Spoke FinOps team",
            },
        },
    }
    diag = diagnose_finops_missing_fields(doc)
    assert diag["completion_percentage"] == 100
    assert diag["is_complete"] is True
    assert len(diag["missing_areas"]) == 0
    assert len(diag["guided_questions"]) == 0


def test_persist_final_finops_json(tmp_path, monkeypatch):
    import process_toolkit.paths as paths
    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    doc = _sample_populated_finops_doc()
    msg = persist_final_finops_json(doc)
    assert msg.startswith("SUCCESS:")


def test_simulate_finops_savings_and_risk():
    from process_toolkit.finops.simulation import simulate_finops_savings_and_risk

    doc = {
        "document_metadata": {"organization_name": "Acme Corp"},
        "executive_summary": {
            "annual_cloud_spend_estimate": "$12,000,000",
            "overall_maturity": "Crawl",
        },
        "domains": {
            "rate_optimization": {"commitment_coverage_percentage": "35%"},
            "workload_optimization": {"maturity_level": "Crawl"},
        },
    }
    result = simulate_finops_savings_and_risk(doc)
    assert result["organization_name"] == "Acme Corp"
    assert result["baseline_annual_spend"] == 12000000.0
    assert result["projected_annual_savings"] > 1000000.0
    assert len(result["monthly_trajectory"]) == 12
    assert len(result["simulated_recommendations"]) >= 2
    assert result["total_first_year_cash_savings"] > 0.0


def test_simulate_finops_savings_and_risk_errors_without_fabricating_defaults(tmp_path, monkeypatch):
    import process_toolkit.paths as paths
    from process_toolkit.finops.simulation import simulate_finops_savings_and_risk

    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    result = simulate_finops_savings_and_risk(None)
    assert result["status"] == "ERROR"
    assert "information must be provided." in result["error"]
    assert "Enterprise Client" not in str(result)
    assert "10000000" not in str(result)


def test_simulate_finops_savings_and_risk_does_not_fabricate_uncaptured_coverage():
    from process_toolkit.finops.simulation import simulate_finops_savings_and_risk

    doc = {
        "document_metadata": {"organization_name": "Northwind Cloud"},
        "executive_summary": {"annual_cloud_spend_estimate": "$5,000,000"},
        "domains": {},
    }
    result = simulate_finops_savings_and_risk(doc)
    assert result["organization_name"] == "Northwind Cloud"
    assert result["baseline_annual_spend"] == 5000000.0
    assert result["current_commitment_coverage"] == "Not provided"
    assert result["projected_annual_savings"] == 0.0
    assert result["simulated_recommendations"] == []


def test_persist_and_resolve_weights_sanitize_quoted_scorecard_keys(tmp_path, monkeypatch):
    import json
    import process_toolkit.paths as paths
    from process_toolkit.finops.weights import resolve_weights

    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    doc = _sample_populated_finops_doc()
    doc["capability_weights"] = {
        "preset": "regulated_banking",
        "is_custom": False,
        "scorecard_area_weights": {
            "'CAP-001'": 16.0,
            "'CAP-002'": 9.0,
            '"CAP-003"': 14.0,
            "CAP-004": 6.0,
            "CAP-005": 10.0,
            "CAP-006": 9.0,
            "CAP-007": 6.0,
            "'CAP-008'": 30.0,
        },
    }
    msg = persist_final_finops_json(doc)
    assert msg.startswith("SUCCESS:")

    with open(tmp_path / "finops_data.json", "r", encoding="utf-8") as f:
        saved = json.load(f)

    sc_keys = set(saved["capability_weights"]["scorecard_area_weights"].keys())
    assert sc_keys == {f"CAP-00{i}" for i in range(1, 9)}
    assert not any("'" in k or '"' in k for k in sc_keys)

    resolved = resolve_weights(doc)
    assert resolved["scorecard_area_weights"]["CAP-001"] == 16.0
    assert resolved["scorecard_area_weights"]["CAP-008"] == 30.0


def test_validate_rejects_malformed_single_lens_stubs():
    doc = _sample_populated_finops_doc()
    doc["lens_assessments"] = [
        {"capability": "FinOps Program", "target_group": "Organization-wide", "lens": "metrics", "score": 1},
    ]
    res = validate_finops_json(doc)
    assert res["valid"] is False
    assert any("lens_assessments[0]" in issue for issue in res["issues"])


def test_validate_catches_lens_total_mismatch_and_persist_normalizes_total(tmp_path, monkeypatch):
    import json
    import process_toolkit.paths as paths

    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    doc = _sample_populated_finops_doc()
    doc["lens_assessments"] = [
        {
            "capability": "Allocation",
            "target_group": "Engineering",
            "current_lenses": {
                "knowledge": 1,
                "process": 1,
                "metrics": 1,
                "adoption": 1,
                "automation": 0,
                "total": 1,  # wrong: should be 4
            },
        }
    ]
    # validate_finops_json detects the arithmetic mismatch
    val = validate_finops_json(doc)
    assert val["valid"] is False
    assert any("sum to 4" in issue for issue in val["issues"])

    # persist_final_finops_json deterministically normalizes total -> 4 and succeeds
    msg = persist_final_finops_json(doc)
    assert msg.startswith("SUCCESS:")
    with open(tmp_path / "finops_data.json", "r", encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["lens_assessments"][0]["current_lenses"]["total"] == 4
