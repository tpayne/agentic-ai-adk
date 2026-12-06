from process_toolkit.finops.validation import summarize_finops_lens_bottlenecks


def test_summarize_finops_lens_bottlenecks_reports_no_data_when_none_captured():
    result = summarize_finops_lens_bottlenecks({})
    assert result == {"has_data": False}

    result = summarize_finops_lens_bottlenecks({"lens_assessments": []})
    assert result == {"has_data": False}

    # Entries present but with no actual scores captured still count as no data.
    result = summarize_finops_lens_bottlenecks({"lens_assessments": [{"capability": "Budgeting"}]})
    assert result == {"has_data": False}


def test_summarize_finops_lens_bottlenecks_identifies_weakest_and_strongest_lens():
    data = {
        "lens_assessments": [
            {
                "capability": "Budgeting & Forecasting",
                "current_lenses": {"knowledge": 3, "process": 3, "metrics": 2, "adoption": 2, "automation": 0},
                "target_lenses": {"knowledge": 4, "process": 4, "metrics": 3, "adoption": 3, "automation": 3},
            },
        ]
    }
    result = summarize_finops_lens_bottlenecks(data)
    assert result["has_data"] is True
    assert result["capability_count"] == 1
    assert result["bottleneck_lens"] == "Automation"
    assert result["bottleneck_current_score"] == 0.0
    assert result["bottleneck_target_score"] == 3.0
    assert result["bottleneck_gap"] == 3.0
    assert result["strongest_lens"] in ("Knowledge", "Process")
    assert result["uncaptured_lenses"] == []


def test_summarize_finops_lens_bottlenecks_averages_across_multiple_entries_and_flags_uncaptured():
    data = {
        "lens_assessments": [
            {
                "capability": "Budgeting & Forecasting",
                "target_group": "Finance",
                "current_lenses": {"knowledge": 4, "process": 2},
            },
            {
                "capability": "Budgeting & Forecasting",
                "target_group": "Engineering",
                "current_lenses": {"knowledge": 2, "process": 0},
            },
        ]
    }
    result = summarize_finops_lens_bottlenecks(data)
    assert result["has_data"] is True
    assert result["lens_current_averages"]["Knowledge"] == 3.0
    assert result["lens_current_averages"]["Process"] == 1.0
    assert result["bottleneck_lens"] == "Process"
    # Metrics/Adoption/Automation were never captured by either cohort.
    assert set(result["uncaptured_lenses"]) == {"Metrics", "Adoption", "Automation"}
    assert "Metrics" not in result["lens_current_averages"]
