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


def test_load_master_finops_json_falls_back_to_template_when_no_baseline_exists():
    result = load_master_finops_json()
    assert result == load_finops_template()


def test_validate_rejects_missing_document_metadata():
    result = validate_finops_json({"domains": {}})
    assert not result["valid"]
    assert any("document_metadata" in issue for issue in result["issues"])


def test_validate_rejects_missing_required_metadata_fields():
    result = validate_finops_json({"document_metadata": {"document_id": "FINOPS-001"}})
    assert not result["valid"]
    assert any("organization_name" in issue or "title" in issue for issue in result["issues"])


def test_validate_accepts_valid_master_template():
    template = load_finops_template()
    result = validate_finops_json(template)
    assert result["valid"] is True
    assert result["issues"] == []


def test_validate_rejects_invalid_maturity_level():
    template = load_finops_template()
    template["executive_summary"]["overall_maturity"] = "Fly"  # Invalid, must be Crawl/Walk/Run
    result = validate_finops_json(template)
    assert not result["valid"]
    assert any("overall_maturity" in issue for issue in result["issues"])


def test_validate_rejects_out_of_range_maturity_score():
    template = load_finops_template()
    template["executive_summary"]["maturity_score"] = 5.5  # Invalid, must be between 1.0 and 5.0
    result = validate_finops_json(template)
    assert not result["valid"]
    assert any("maturity_score" in issue for issue in result["issues"])


def test_validate_checks_domains_maturity_level():
    template = load_finops_template()
    template["domains"]["rate_optimization"]["maturity_level"] = "Sprint"  # Invalid
    result = validate_finops_json(template)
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

    template = load_finops_template()
    msg = persist_final_finops_json(template)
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
