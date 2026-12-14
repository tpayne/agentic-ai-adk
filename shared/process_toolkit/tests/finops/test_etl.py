import json

import docx
import openpyxl
from pptx import Presentation
import pytest

from process_toolkit import paths
from process_toolkit.finops.etl import (
    etl_merge_finops_extractions,
    inspect_finops_directory_assets,
)
from process_toolkit.finops.spreadsheet import export_finops_assessment_spreadsheet
from process_toolkit.ingestion.extractors import load_directory_context
from process_toolkit.schema.finops_json import load_master_finops_json


def _create_populated_questionnaire(dest_path: str) -> None:
    export_finops_assessment_spreadsheet(output_path=dest_path, blank_template=True)
    wb = openpyxl.load_workbook(dest_path)
    ws_ov = wb["Overview & Scope"]
    for row in range(5, ws_ov.max_row + 1):
        qid = str(ws_ov.cell(row=row, column=1).value or "").strip()
        if qid == "OV-01":
            ws_ov.cell(row=row, column=7, value="Northwind Global Logistics")
        elif qid == "OV-04":
            ws_ov.cell(row=row, column=7, value="$9,400,000")
    # Understand Usage & Cost and Optimize - Rates & Commit carry a leading Capability
    # column, so Value/Maturity are one column right of the 12-column Overview layout.
    ws_uuc = wb["Understand Usage & Cost"]
    for row in range(5, ws_uuc.max_row + 1):
        qid = str(ws_uuc.cell(row=row, column=1).value or "").strip()
        if qid == "UUC-01":
            ws_uuc.cell(row=row, column=8, value="84%")
            ws_uuc.cell(row=row, column=10, value="Walk")
    ws_opt = wb["Optimize - Rates & Commit"]
    for row in range(5, ws_opt.max_row + 1):
        qid = str(ws_opt.cell(row=row, column=1).value or "").strip()
        if qid == "OPT-RATE-01":
            ws_opt.cell(row=row, column=8, value="76%")
            ws_opt.cell(row=row, column=10, value="Run")
    wb.save(dest_path)


def test_load_directory_context_extracts_csv_with_full_file_numeric_totals(tmp_path):
    csv_path = tmp_path / "focus_billing.csv"
    lines = ["ProviderName,ServiceName,EffectiveCost,Tags,CommitmentDiscountStatus"]
    for i in range(320):
        lines.append(f"AWS,EC2,100.00,{{\"CostCenter\":\"CC-{i % 5}\"}},Used")
    csv_path.write_text("\n".join(lines), encoding="utf-8")

    res = load_directory_context(str(tmp_path))
    assert res["status"] == "OK"
    assert "focus_billing.csv" in res["files_processed"]
    assert "[CSV: 320 data rows, 5 columns]" in res["combined_text"]
    # Full-file numeric total across all 320 rows (even though display rows cap at 300)
    assert "EffectiveCost=32,000.00" in res["combined_text"]
    assert "20 more rows truncated" in res["combined_text"]


def test_inspect_finops_directory_assets_handles_heterogeneous_multi_asset_folder(tmp_path):
    # 1. Markdown baseline self-assessment
    (tmp_path / "01_baseline_self_assessment.md").write_text(
        "# FinOps Baseline Self-Assessment\n"
        "Organization: Northwind Global Logistics\n"
        "Self-assessed Rate Optimization maturity: Walk (76% commitment coverage).\n",
        encoding="utf-8",
    )

    # 2. Word governance memo (.docx)
    doc = docx.Document()
    doc.add_heading("Cloud FinOps Governance Notes", level=1)
    doc.add_paragraph("Operating Model: Hub-and-Spoke FinOps CoE with bi-weekly cloud spend reviews.")
    doc.save(str(tmp_path / "02_governance_notes.docx"))

    # 3. PowerPoint executive deck (.pptx)
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "FY26 Cloud Unit Economics"
    slide.placeholders[1].text = "Primary unit metric: Cost per shipped parcel ($0.14)."
    prs.save(str(tmp_path / "03_unit_economics_deck.pptx"))

    # 4. FOCUS 1.1 Billing CSV (.csv)
    (tmp_path / "04_focus_export.csv").write_text(
        "ProviderName,BilledCost,EffectiveCost,CommitmentDiscountStatus,Tags\n"
        "AWS,500000,400000,Used,CostCenter=Logistics\n"
        "GCP,300000,250000,Unused,\n",
        encoding="utf-8",
    )

    # 5. Populated FinOps Foundation Questionnaire (.xlsx)
    _create_populated_questionnaire(str(tmp_path / "05_finops_questionnaire.xlsx"))

    # 6. Unsupported binary asset (should be cleanly skipped without failing)
    (tmp_path / "06_raw_dump.bin").write_bytes(b"\x00\x01\x02\x03")

    res = inspect_finops_directory_assets(str(tmp_path))
    assert res["status"] == "OK"
    assert res["is_sole_literal_restore"] is False
    assert set(res["files_processed"]) == {
        "01_baseline_self_assessment.md",
        "02_governance_notes.docx",
        "03_unit_economics_deck.pptx",
        "04_focus_export.csv",
        "05_finops_questionnaire.xlsx",
    }
    assert any(s["file"] == "06_raw_dump.bin" for s in res["files_skipped"])

    # Structured questionnaire pre-ETL preserved alongside all sibling documents
    assert res["finops_questionnaire_files"] == ["05_finops_questionnaire.xlsx"]
    assert len(res["structured_spreadsheet_extractions"]) == 1
    q_data = res["structured_spreadsheet_extractions"][0]
    assert q_data["document_metadata"]["organization_name"] == "Northwind Global Logistics"
    assert q_data["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] == "84%"

    # Deterministic FOCUS CSV hints extracted accurately
    assert len(res["deterministic_etl_hints"]) == 1
    hint = res["deterministic_etl_hints"][0]
    assert hint["file"] == "04_focus_export.csv"
    assert hint["focus_detected"] is True
    assert hint["providers"] == ["AWS", "GCP"]
    assert hint["total_cost"] == pytest.approx(650000.0)
    assert hint["tagged_spend_percentage"] == "61.5%"
    assert hint["committed_spend_percentage"] == "61.5%"

    # Chunks & combined_text include all narrative/deck/doc/csv sources
    assert res["chunk_count"] >= 1
    assert "01_baseline_self_assessment.md" in res["combined_text"]
    assert "02_governance_notes.docx" in res["combined_text"]
    assert "03_unit_economics_deck.pptx" in res["combined_text"]
    assert "04_focus_export.csv" in res["combined_text"]


def test_inspect_finops_directory_assets_detects_sole_literal_restore_only_when_alone(tmp_path):
    finops_doc = {
        "document_metadata": {"organization_name": "Sole Restore Corp", "title": "FinOps Assessment"},
        "executive_summary": {"overall_maturity": "Walk", "maturity_score": 3.0},
        "domains": {"rate_optimization": {"commitment_coverage_percentage": "70%", "maturity": "Walk"}},
    }
    (tmp_path / "finops_data.json").write_text(json.dumps(finops_doc), encoding="utf-8")

    sole = inspect_finops_directory_assets(str(tmp_path))
    assert sole["is_sole_literal_restore"] is True
    assert sole["literal_finops_json_files"] == ["finops_data.json"]

    # Adding a sibling document turns it into a multi-asset merge, NOT a sole literal restore
    (tmp_path / "notes.md").write_text("Additional FinOps audit notes.", encoding="utf-8")
    mixed = inspect_finops_directory_assets(str(tmp_path))
    assert mixed["is_sole_literal_restore"] is False
    assert mixed["literal_finops_json_files"] == ["finops_data.json"]


def test_etl_merge_finops_extractions_merges_dedupes_tracks_conflicts_and_persists(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    # Source 1: Deterministic questionnaire spreadsheet extraction
    q_path = tmp_path / "questionnaire.xlsx"
    _create_populated_questionnaire(str(q_path))
    insp = inspect_finops_directory_assets(str(q_path))
    spreadsheet_ext = insp["structured_spreadsheet_extractions"][0]

    # Source 2: Chunk 1 (governance docx + overlapping finding + conflicting allocation % from billing CSV)
    chunk_1 = {
        "source_files": ["02_governance_notes.docx", "04_focus_export.csv"],
        "document_metadata": {"scope": "AWS and GCP Production", "industry_sector": "Logistics"},
        "domains": {
            "cost_allocation_and_metadata": {
                "allocation_percentage": "61.5%",  # conflicts with 84% from self-assessment questionnaire
                "findings": "FOCUS billing CSV shows 38.5% of GCP spend lacks CostCenter tags.",
            },
            "organizational_governance_and_culture": {
                "finops_operating_model": "Hub-and-Spoke FinOps CoE",
                "maturity": "Walk",
                "findings": "Bi-weekly executive FinOps reviews established.",
            },
        },
        "observations_and_findings": [
            {
                "finding_id": "FND-001",
                "domain": "Cost Allocation",
                "severity": "High",
                "description": "GCP accounts have 38.5% untagged spend in FOCUS export.",
                "business_impact": "Inaccurate showback to Logistics BU",
                "root_cause": "Missing Terraform label policy",
            }
        ],
        "actionable_recommendations": [
            {
                "recommendation_id": "REC-001",
                "title": "Enforce mandatory GCP CostCenter labels in CI/CD",
                "domain": "Cost Allocation",
                "priority": "P1",
                "effort": "Low",
                "financial_impact": "Improves allocation from 61.5% to 95%",
                "owner": "Platform Engineering",
                "target_timeline": "30 days",
            }
        ],
    }

    # Source 3: Chunk 2 (unit economics deck + duplicate finding + second recommendation)
    chunk_2 = {
        "source_files": ["03_unit_economics_deck.pptx"],
        "domains": {
            "unit_economics_and_kpis": {
                "primary_unit_metrics": "Cost per shipped parcel ($0.14)",
                "maturity": "Walk",
            }
        },
        "observations_and_findings": [
            {
                "finding_id": "FND-001",
                "domain": "Cost Allocation",
                "severity": "High",
                "description": "GCP accounts have 38.5% untagged spend in FOCUS export.",
                "business_impact": "Inaccurate showback to Logistics BU",
                "root_cause": "Missing Terraform label policy",
            },
            {
                "finding_id": "FND-002",
                "domain": "Unit Economics",
                "severity": "Medium",
                "description": "Unit cost per parcel is tracked manually in quarterly decks.",
                "business_impact": "Delayed margin visibility",
                "root_cause": "No automated telemetry pipeline",
            },
        ],
        "actionable_recommendations": [
            {
                "recommendation_id": "REC-001",
                "title": "Enforce mandatory GCP CostCenter labels in CI/CD",
                "domain": "Cost Allocation",
                "priority": "P1",
                "effort": "Low",
                "financial_impact": "Improves allocation from 61.5% to 95%",
                "owner": "Platform Engineering",
                "target_timeline": "30 days",
            },
            {
                "recommendation_id": "REC-002",
                "title": "Automate daily cost-per-parcel dashboard from FOCUS data",
                "domain": "Unit Economics",
                "priority": "P2",
                "effort": "Medium",
                "financial_impact": "Real-time unit margin tracking",
                "owner": "FinOps CoE",
                "target_timeline": "60 days",
            },
        ],
        "roadmap": {
            "phase_1_quick_wins": ["Enforce mandatory GCP CostCenter labels in CI/CD"],
            "phase_2_foundations": ["Automate daily cost-per-parcel dashboard"],
        },
    }

    result = etl_merge_finops_extractions(
        extractions=[spreadsheet_ext, chunk_1, chunk_2],
        source_directory=str(tmp_path),
        source_files=[
            "questionnaire.xlsx",
            "02_governance_notes.docx",
            "03_unit_economics_deck.pptx",
            "04_focus_export.csv",
        ],
        persist=True,
    )

    assert result["status"] == "SUCCESS"
    assert result["is_valid"] is True
    assert result["persisted"] is True
    assert result["merged_extractions_count"] == 3

    # Cross-asset conflict on allocation_percentage (84% vs 61.5%) surfaced cleanly
    assert any(
        c.get("field") == "domains.cost_allocation_and_metadata.allocation_percentage"
        for c in result["conflicts_detected"]
    )

    # Deduplicated & globally renumbered findings and recommendations
    merged = result["data"]
    assert [f["finding_id"] for f in merged["observations_and_findings"]] == ["FND-001", "FND-002"]
    assert [r["recommendation_id"] for r in merged["actionable_recommendations"]] == ["REC-001", "REC-002"]

    # Unmentioned domains stay cleanly unpopulated (zero fabrication)
    assert merged["domains"]["sustainability"]["maturity"] == ""
    assert merged["domains"]["ai_and_data_platforms"]["maturity"] == ""

    # Provenance & persistence verified on disk
    saved = load_master_finops_json()
    assert saved["document_metadata"]["organization_name"] == "Northwind Global Logistics"
    assert saved["domains"]["organizational_governance_and_culture"]["finops_operating_model"] == "Hub-and-Spoke FinOps CoE"
    assert saved["domains"]["unit_economics_and_kpis"]["primary_unit_metrics"] == "Cost per shipped parcel ($0.14)"
    assert saved["assessment_metadata"]["source_directory"] == str(tmp_path)
    assert "04_focus_export.csv" in saved["assessment_metadata"]["source_files"]


def test_etl_retains_structured_only_capability_ratings():
    extraction = {
        "document_metadata": {"organization_name": "Example"},
        "capabilities": [
            {
                "capability": "Data Ingestion",
                "current_maturity": "Crawl",
                "confidence": "Medium",
                "assessed": True,
            },
            {
                "capability": "Unit Economics",
                "confidence": "Low",
                "assessed": False,
            },
        ],
    }

    default_result = etl_merge_finops_extractions(
        extractions=[extraction],
        source_files=["assessment.txt"],
        persist=False,
    )
    assert default_result["data"]["capabilities"] == []

    result = etl_merge_finops_extractions(
        extractions=[extraction],
        source_files=["assessment.txt"],
        persist=False,
        preserve_capability_metadata=True,
    )

    assert result["is_valid"] is True
    capabilities = {item["capability"]: item for item in result["data"]["capabilities"]}
    assert capabilities["Data Ingestion"]["current_maturity"] == "Crawl"
    assert capabilities["Data Ingestion"]["confidence"] == "Medium"
    assert capabilities["Unit Economics"]["assessed"] is False
    assert capabilities["Unit Economics"]["confidence"] == "Low"


def test_etl_merge_strips_unassessed_sentinels_normalizes_lists_and_promotes_findings(tmp_path, monkeypatch):
    from process_toolkit.finops.validation import has_captured_value
    from process_toolkit.schema.finops_json import diagnose_finops_missing_fields

    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    extraction = {
        "document_metadata": {
            "organization_name": "Northwind Cloud Logistics",
            "title": "FinOps Baseline Self-Assessment (Draft)",
            "scope": "AWS and GCP Production & Non-Production",
        },
        "executive_summary": {
            "annual_cloud_spend_estimate": "$9,400,000",
            "overall_maturity": "Crawl",
        },
        "domains": {
            "cost_allocation_and_metadata": {
                "allocation_percentage": "58.1%",
                "maturity": "Crawl",
                "findings": [
                    "FOCUS billing CSV shows 41.9% untagged spend across staging and shared buckets.",
                    "Self-assessment claimed 78% allocation, conflicting with billing evidence.",
                ],
                "recommendations": [
                    "Enforce mandatory CostCenter and Owner tags in Terraform CI/CD pipelines.",
                ],
            },
            "budgeting_and_forecasting": {
                "maturity": "Crawl",
                "findings": ["Static quarterly spreadsheet forecasting with 14% variance."],
                "recommendations": ["Adopt monthly rolling driver-based forecasts."],
            },
            "rate_optimization": {
                "maturity": "Crawl",
                "findings": ["Commitment coverage is 38.8% in FOCUS CSV vs 52% claimed."],
                "recommendations": ["Purchase 1-year Compute Savings Plans to reach 70% coverage."],
            },
            "workload_optimization": {
                "maturity": "Crawl",
                "findings": ["140 unattached EBS volumes and 24/7 non-prod clusters detected."],
                "recommendations": ["Automate non-prod off-hours scheduling and orphaned disk cleanup."],
            },
            "unit_economics_and_kpis": {
                "maturity": "Crawl",
                "findings": ["No formal cost-per-parcel unit metric tracked in dashboards."],
            },
            "organizational_governance_and_culture": {
                "maturity": "Crawl",
                "findings": ["No formal FinOps CoE; Finance and Engineering cohorts diverge sharply."],
            },
            "ai_and_data_platforms": {
                "findings": ["NOT evaluated during this baseline self-assessment"],
            },
            "sustainability": {
                "findings": ["Out of scope for baseline self-assessment"],
                "recommendations": ["Not applicable"],
            },
        },
    }

    result = etl_merge_finops_extractions(
        extractions=[extraction],
        source_directory=str(tmp_path),
        source_files=["01_baseline_self_assessment.docx", "02_focus_billing_export.csv"],
        persist=True,
    )
    assert result["status"] == "SUCCESS"
    merged = result["data"]

    # Unassessed sentinel domains MUST remain completely uncaptured
    assert not has_captured_value(merged["domains"]["ai_and_data_platforms"])
    assert not has_captured_value(merged["domains"]["sustainability"])

    # List-valued domain findings/recommendations normalized into clean strings
    assert isinstance(merged["domains"]["cost_allocation_and_metadata"]["findings"], str)
    assert isinstance(merged["domains"]["cost_allocation_and_metadata"]["recommendations"], str)

    # Top-level observations_and_findings and actionable_recommendations promoted cleanly
    assert len(merged["observations_and_findings"]) >= 6
    assert merged["observations_and_findings"][0]["finding_id"] == "FND-001"
    assert len(merged["actionable_recommendations"]) >= 4
    assert merged["actionable_recommendations"][0]["recommendation_id"] == "REC-001"

    # Completion percentage reflects all 8 captured core areas (not stuck at 25%)
    diag = diagnose_finops_missing_fields(merged)
    assert diag["completion_percentage"] == 100
    assert diag["missing_areas"] == []


def test_etl_merge_auto_preserves_questionnaire_lens_assessments_from_source_directory(tmp_path, monkeypatch):
    from pathlib import Path
    from process_toolkit.finops.validation import summarize_finops_lens_bottlenecks

    monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

    fixture_dir = (
        Path(__file__).resolve().parents[4]
        / "samples/GCP/ProcessEngineering/examples/TestSamples/FinOps/Northwind_Cloud_Baseline"
    )
    assert fixture_dir.is_dir()

    # Simulate an LLM caller that omitted `lens_assessments` when passing extractions
    llm_extraction = {
        "document_metadata": {
            "organization_name": "Northwind Cloud Logistics",
            "scope": "AWS and GCP",
        },
        "executive_summary": {"annual_cloud_spend_estimate": "$9,400,000"},
        "domains": {
            "cost_allocation_and_metadata": {
                "allocation_percentage": "85% (Claimed) vs 67.5% (Observed in FOCUS CSV)",
            },
        },
    }
    result = etl_merge_finops_extractions(
        extractions=[llm_extraction],
        source_directory=str(fixture_dir),
        persist=True,
    )
    assert result["status"] == "SUCCESS"
    merged = result["data"]
    assert len(merged["lens_assessments"]) >= 1
    assert merged["lens_assessments"][0]["capability"] == "Allocation"
    summary = summarize_finops_lens_bottlenecks(merged)
    assert summary["has_data"] is True
    assert summary["bottleneck_lens"] == "Automation"
    assert summary["bottleneck_current_score"] == 0.0
    # Unanswered questionnaire rows (with default template evidence only) must NOT bloat capabilities
    assert all(
        str(c.get("metric_raw") or "").strip() or c.get("score") is not None
        for c in merged["capabilities"]
    )
    assert len(merged["capabilities"]) <= 6


def test_etl_truncate_title_never_slices_mid_word():
    from process_toolkit.finops.etl import _truncate_title

    long_rec = (
        "Enforce mandatory CostCenter, Owner, and Environment tags via AWS SCP / GCP Org Policy and "
        "Terraform CI checks. Deploy tag-on-create Azure Policy / AWS SCP deny rules."
    )
    title = _truncate_title(long_rec, 120)
    assert len(title) <= 120
    assert title.endswith("Terraform CI checks.")

    long_single_sentence = (
        "Expand AWS Savings Plans and introduce 1-year GCP Committed Use Discounts (CUDs) to raise "
        "actual commitment coverage from 44% to 75% across steady-state production compute workloads"
    )
    title2 = _truncate_title(long_single_sentence, 120)
    assert len(title2) <= 120
    assert title2.endswith("...")
    assert not title2.endswith(" ...")
