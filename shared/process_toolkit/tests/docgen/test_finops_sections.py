import docx
import pytest

from process_toolkit.docgen import finops_sections
from process_toolkit.docgen.generation import create_standard_doc_from_file


def _headings(doc) -> list:
    return [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]


class TestExecutiveSummarySection:
    def test_empty_input_is_a_no_op(self):
        doc = docx.Document()
        assert finops_sections._add_finops_executive_summary_section(doc, {}) is False

    def test_renders_executive_summary_and_metrics(self):
        doc = docx.Document()
        rendered = finops_sections._add_finops_executive_summary_section(doc, {
            "overall_maturity": "Walk",
            "maturity_score": 3.4,
            "annual_cloud_spend": "$10,000,000",
            "identified_savings_potential": "$2,100,000",
            "key_strengths": ["Centralized FinOps tooling", "High leadership support"],
            "critical_gaps": ["Incomplete tagging", "Manual rightsizing"],
        })
        assert rendered is True
        table_texts = [c.text for t in doc.tables for row in t.rows for c in row.cells]
        assert "Walk" in table_texts
        assert "3.4" in table_texts
        assert "$10,000,000" in table_texts

    def test_renders_unified_consistency_warnings(self):
        doc = docx.Document()
        finops_sections._add_finops_executive_summary_section(
            doc,
            {"overall_maturity": "Walk"},
            data={
                "domains": {"workload_optimization": {"unattached_disks_count": "0"}},
                "actionable_recommendations": [
                    {"id": "REC-01", "title": "Purge unattached disks"},
                ],
            },
        )
        text = "\n".join(p.text for p in doc.paragraphs)
        assert "Consistency Review" in text
        assert "REC-01 recommends purging unattached disks" in text


class TestDomainsSection:
    def test_empty_input_is_a_no_op(self):
        doc = docx.Document()
        assert finops_sections._add_finops_domains_section(doc, {}) is False

    def test_renders_all_six_domains(self):
        doc = docx.Document()
        rendered = finops_sections._add_finops_domains_section(doc, {
            "cost_allocation_and_metadata": {
                "maturity_level": "Crawl",
                "allocated_spend_percentage": 50.0,
                "strengths": ["Standard tagging schema defined"],
                "gaps": ["Tagging compliance below 60%"],
            },
            "rate_optimization": {
                "maturity_level": "Walk",
                "commitment_coverage_percentage": 72.0,
            },
        })
        assert rendered is True
        headings = _headings(doc)
        assert any("Cost Allocation" in h for h in headings)
        assert any("Rate Optimization" in h for h in headings)


class TestMaturityMatrixSection:
    def test_renders_matrix_table(self):
        doc = docx.Document()
        rendered = finops_sections._add_finops_maturity_matrix_section(doc, [
            {
                "capability_id": "CAP-001",
                "phase": "Inform",
                "domain": "Cost Allocation",
                "name": "Tagging Enforcement",
                "current_level": "Crawl",
                "target_level": "Walk",
                "score": 2,
                "observations": "Tags not enforced at deploy time.",
            }
        ])
        assert rendered is True
        table_texts = [c.text for t in doc.tables for row in t.rows for c in row.cells]
        assert "Cost Allocation" in table_texts
        assert "Crawl" in table_texts
        assert "Walk" in table_texts

    def test_renders_lens_assessments_table(self):
        doc = docx.Document()
        assert finops_sections._add_finops_lens_assessments_section(doc, []) is False
        rendered = finops_sections._add_finops_lens_assessments_section(doc, [
            {
                "target_group": "Engineering",
                "capability": "Allocation",
                "current_lenses": {"total": 9},
                "target_lenses": {"total": 15},
                "comments": "Tag policies in backlog",
            }
        ])
        assert rendered is True
        table_texts = [c.text for t in doc.tables for row in t.rows for c in row.cells]
        assert "Engineering" in table_texts
        assert "Allocation" in table_texts
        assert "9\u00a0→\u00a015" in table_texts
        assert "Crawl\u00a0→ Walk" in table_texts


class TestObservationsAndFindingsSection:
    def test_renders_findings(self):
        doc = docx.Document()
        rendered = finops_sections._add_finops_findings_section(doc, [
            {
                "id": "FIND-001",
                "domain": "Waste Elimination",
                "severity": "High",
                "title": "120 orphaned EBS volumes found in us-east-1.",
                "description": "Detached storage accumulating costs.",
                "business_impact": "Wasting $14,000/month on detached storage.",
            }
        ])
        assert rendered is True
        table_texts = [c.text for t in doc.tables for row in t.rows for c in row.cells]
        assert "FIND-001\nHigh" in table_texts


class TestActionableRecommendationsSection:
    def test_renders_prioritized_recommendations(self):
        doc = docx.Document()
        rendered = finops_sections._add_finops_recommendations_section(doc, [
            {
                "id": "REC-001",
                "priority": "P1",
                "domain": "Rate Optimization",
                "title": "Purchase 3-Year Flexible Compute Savings Plans",
                "recommendation": "Commit to 3-year term for steady baseline",
                "effort": "Low",
                "financial_impact": "High",
                "estimated_annual_savings": "$480,000",
                "owner": "FinOps CoE",
            }
        ])
        assert rendered is True
        table_texts = [c.text for t in doc.tables for row in t.rows for c in row.cells]
        assert "REC-001\nP1" in table_texts
        assert any("Owner: FinOps CoE" in t for t in table_texts)


class TestRoadmapSection:
    def test_renders_three_phases(self):
        doc = docx.Document()
        rendered = finops_sections._add_finops_roadmap_section(doc, {
            "phase_1_quick_wins_30d": [{"action": "Purge detached volumes", "owner": "CloudOps", "impact": "$15k/mo"}],
            "phase_2_foundational_capabilities_90d": [{"action": "Enforce tagging policies", "owner": "Platform"}],
            "phase_3_scale_and_culture_180d": [{"action": "Implement showback/chargeback", "owner": "Finance"}],
        })
        assert rendered is True
        para_texts = [p.text for p in doc.paragraphs]
        assert any("Purge detached volumes" in p for p in para_texts)
        assert any("Enforce tagging policies" in p for p in para_texts)


class TestCreateStandardDocFromFileFinOps:
    def test_generates_docx_from_finops_template(self, tmp_path, monkeypatch):
        import os
        from process_toolkit import paths
        from process_toolkit.schema.finops_json import persist_final_finops_json, load_finops_template

        monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

        template = load_finops_template()
        template["document_metadata"].update({
            "document_id": "FINOPS-TEST-001",
            "title": "TestOrg",
            "organization_name": "TestOrg",
            "assessor": "Cloud FinOps Lead",
            "scope": "AWS and GCP Production",
            "assessment_date": "2026-12-01",
            "version": "1.0",
            "status": "Final",
        })
        template["executive_summary"].update({
            "overall_maturity": "Crawl",
            "maturity_score": 2.2,
            "target_maturity_score": 3.8,
            "industry_benchmark_score": 3.2,
            "annual_cloud_spend_estimate": "$12,000,000",
            "estimated_savings_percentage": "22% - 28%",
            "key_strengths": ["Executive visibility on monthly cloud spend"],
            "critical_gaps": ["36% unallocated cloud spend", "Low commitment coverage"],
            "executive_takeaway": "Baseline FinOps maturity is Crawl (2.2/5.0) with high near-term optimization potential.",
        })
        template["domains"]["cost_allocation_and_metadata"].update({
            "tagging_policy_status": "Informal tagging policy",
            "allocation_percentage": "64%",
            "maturity": "Crawl",
            "findings": "36% of cloud spend lacks mandatory ownership tags.",
            "recommendations": "Enforce mandatory CostCenter and Owner tags via IaC.",
        })
        template["domains"]["budgeting_and_forecasting"].update({
            "forecasting_cadence": "Quarterly static spreadsheets",
            "variance_threshold_percentage": "18%",
            "maturity": "Crawl",
            "findings": "Forecast variance frequently exceeds 15%.",
            "recommendations": "Implement monthly rolling driver-based forecasts.",
        })
        template["domains"]["rate_optimization"].update({
            "commitment_coverage_percentage": "38%",
            "target_commitment_coverage": "75%",
            "maturity": "Crawl",
            "findings": "High on-demand compute spend across steady-state workloads.",
            "recommendations": "Purchase 1-year Compute Savings Plans to reach 70%+ coverage.",
        })
        template["domains"]["workload_optimization"].update({
            "compute_rightsizing_cadence": "Ad-hoc manual reviews",
            "idle_and_orphaned_resource_cleanup": "Manual cleanup quarterly",
            "maturity": "Walk",
            "findings": "Non-production instances run 24/7 with low utilization.",
            "recommendations": "Automate off-hours shutdown and orphaned disk cleanup.",
        })
        template["domains"]["unit_economics_and_kpis"].update({
            "primary_unit_metrics": "Cost per active customer",
            "maturity": "Crawl",
            "findings": "Unit metrics are not linked to engineering sprints.",
            "recommendations": "Publish monthly unit cost KPIs alongside cloud bills.",
        })
        template["domains"]["organizational_governance_and_culture"].update({
            "finops_operating_model": "Decentralized",
            "maturity": "Crawl",
            "findings": "No formal FinOps Center of Excellence.",
            "recommendations": "Establish a cross-functional FinOps CoE.",
        })
        template["maturity_matrix"] = [
            {"capability_id": "CAP-001", "domain": "Cost Allocation & Metadata", "name": "Tagging & Allocation", "phase": "Inform", "current_level": "Crawl", "target_level": "Walk", "score": 1.8},
            {"capability_id": "CAP-002", "domain": "Budgeting & Forecasting", "name": "Forecasting", "phase": "Inform", "current_level": "Crawl", "target_level": "Walk", "score": 2.0},
            {"capability_id": "CAP-003", "domain": "Rate Optimization", "name": "Commitment Management", "phase": "Optimize", "current_level": "Crawl", "target_level": "Run", "score": 2.1},
            {"capability_id": "CAP-004", "domain": "Workload Optimization", "name": "Rightsizing & Cleanup", "phase": "Optimize", "current_level": "Walk", "target_level": "Run", "score": 2.8},
            {"capability_id": "CAP-005", "domain": "Unit Economics", "name": "Unit Cost KPIs", "phase": "Inform", "current_level": "Crawl", "target_level": "Walk", "score": 1.7},
            {"capability_id": "CAP-006", "domain": "Organizational Governance", "name": "FinOps CoE", "phase": "Operate", "current_level": "Crawl", "target_level": "Walk", "score": 2.0},
        ]
        template["observations_and_findings"] = [
            {"finding_id": "FND-001", "domain": "Cost Allocation", "severity": "Critical", "description": "36% untagged spend", "business_impact": "Inaccurate showback", "root_cause": "No CI/CD policy checks"},
            {"finding_id": "FND-002", "domain": "Rate Optimization", "severity": "High", "description": "38% commitment coverage", "business_impact": "Excess on-demand spend", "root_cause": "Decentralized purchasing"},
        ]
        template["actionable_recommendations"] = [
            {"recommendation_id": "REC-001", "title": "Expand Savings Plans to 75%", "domain": "Rate Optimization", "priority": "P1", "effort": "Low", "financial_impact": "$950K-$1.3M/yr", "owner": "FinOps Lead", "target_timeline": "Days 1-30"},
            {"recommendation_id": "REC-002", "title": "Automate Non-Prod Scheduling", "domain": "Workload Optimization", "priority": "P1", "effort": "Low", "financial_impact": "$600K-$900K/yr", "owner": "Platform Eng", "target_timeline": "Days 1-45"},
            {"recommendation_id": "REC-003", "title": "Enforce Tagging via IaC", "domain": "Cost Allocation", "priority": "P2", "effort": "Medium", "financial_impact": "Enables 90%+ allocation", "owner": "Cloud Ops", "target_timeline": "Days 30-90"},
        ]
        template["roadmap"] = {
            "phase_1_quick_wins": ["Launch Savings Plan coverage wave 1 (60% coverage target)"],
            "phase_2_foundations": ["Enforce mandatory IaC tags to reach 90% allocated spend"],
            "phase_3_scale_and_culture": ["Publish real-time unit economics alongside sprint metrics"],
        }
        assert persist_final_finops_json(template).startswith("SUCCESS:")

        msg = create_standard_doc_from_file("TestOrg", schema_type="finops")
        assert msg.startswith("SUCCESS:")
        
        docx_path = os.path.join(str(tmp_path), "TestOrg_FinOps_Assessment.docx")
        assert os.path.exists(docx_path)
        doc = docx.Document(docx_path)
        headings = _headings(doc)
        assert any("Executive Summary" in h for h in headings)
        assert any("Maturity Dashboard" in h for h in headings)
        assert any("Understand Usage & Cost" in h for h in headings)
        assert any("Optimize Usage & Cost" in h for h in headings)
        assert any("Quantify Business Value" in h for h in headings)
        assert any("Manage the FinOps Practice" in h for h in headings)
        # FINOPS_TEMPLATE has no adoption_playbook captured, so Adoption Playbook is skipped
        assert not any("Adoption Playbook" in h for h in headings)
        assert any("Domain" in h for h in headings)
        assert any("Roadmap" in h for h in headings)
        # Verify all 10 FinOps Foundation visuals backed by template data are embedded
        # (11 with adoption_playbook, 12 when lens_assessments is also populated)
        assert len(doc.inline_shapes) == 10
        # Verify dedicated weighting methodology section, note, and Weight (%) columns are rendered in Word report
        assert any("Weighting Model" in h for h in headings)
        all_para_text = "\n".join(p.text for p in doc.paragraphs)
        assert "Scoring & Capability Weighting Note:" in all_para_text
        assert "Weighted Composite Scoring" in all_para_text
        all_table_text = " ".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
        assert "Weight (%)" in all_table_text
        assert "Capability Weight" in all_table_text
        assert "TOTAL (NORMALIZED)" in all_table_text


class TestFinOpsFoundationChartsAndTaxonomy:
    def test_resolves_all_4_domains_and_22_capabilities_from_minimal_data(self):
        from process_toolkit.docgen.finops_charts import resolve_finops_framework_profile

        profile = resolve_finops_framework_profile({
            "executive_summary": {"overall_maturity": "Walk", "maturity_score": 3.0},
            "domains": {"rate_optimization": {"maturity": "Run"}},
            "lens_assessments": [
                {
                    "capability": "Allocation",
                    "target_group": "Engineering",
                    "knowledge_current": 3, "process_current": 3, "metrics_current": 2,
                    "adoption_current": 2, "automation_current": 2,
                    "knowledge_target": 4, "process_target": 4, "metrics_target": 4,
                    "adoption_target": 4, "automation_target": 4,
                }
            ],
        })
        assert len(profile["domains"]) == 4
        total_caps = sum(len(d["capabilities"]) for d in profile["domains"])
        assert total_caps == 22
        alloc_cap = profile["domains"][0]["capabilities"][1]
        assert alloc_cap["name"] == "Allocation"
        assert alloc_cap["current_score"] == 3.0  # 12 / 4.0
        assert alloc_cap["target_score"] == 5.0   # 20 / 4.0

    def test_generates_chart_bundle_pngs(self, tmp_path):
        import json
        import os
        from pathlib import Path
        from process_toolkit.docgen.finops_charts import generate_finops_chart_bundle

        # Minimal data with only executive_summary renders only executive_overview (no fabricated charts)
        minimal_dir = tmp_path / "minimal"
        minimal_bundle = generate_finops_chart_bundle(
            {"executive_summary": {"overall_maturity": "Crawl", "maturity_score": 1.8}},
            out_dir=str(minimal_dir),
        )
        assert os.path.isfile(minimal_bundle["executive_overview"])
        assert minimal_bundle["framework_map"] is None
        assert minimal_bundle["full_dashboard"] is None
        assert minimal_bundle["adoption_playbook"] is None
        assert minimal_bundle["savings_waterfall"] is None
        assert minimal_bundle["lens_radar"] is None
        assert minimal_bundle["roi_matrix"] is None
        assert minimal_bundle["weighting_model"] is None
        assert minimal_bundle["domain_charts"] == {}

        # Full canonical FinOps assessment renders all 12 chart PNGs
        repo_sample = (
            Path(__file__).resolve().parents[4]
            / "samples/GCP/ProcessEngineering/examples/FinOps/finops_data.json"
        )
        with repo_sample.open("r", encoding="utf-8") as f:
            full_data = json.load(f)

        full_dir = tmp_path / "full"
        bundle = generate_finops_chart_bundle(full_data, out_dir=str(full_dir))
        assert os.path.isfile(bundle["framework_map"])
        assert os.path.isfile(bundle["executive_overview"])
        assert os.path.isfile(bundle["full_dashboard"])
        assert os.path.isfile(bundle["adoption_playbook"])
        assert os.path.isfile(bundle["savings_waterfall"])
        assert os.path.isfile(bundle["lens_radar"])
        assert os.path.isfile(bundle["roi_matrix"])
        assert os.path.isfile(bundle["weighting_model"])
        assert len(bundle["domain_charts"]) == 4
        for p in bundle["domain_charts"].values():
            assert os.path.isfile(p)
            assert os.path.getsize(p) > 5000

    def test_custom_weights_change_overall_weighted_score(self):
        from process_toolkit.docgen.finops_charts import resolve_finops_framework_profile

        base_data = {
            "executive_summary": {"maturity_score": 2.5},
            "domains": {
                "cost_allocation_and_metadata": {"maturity": "Crawl"},  # 1.5
                "rate_optimization": {"maturity": "Run"},               # 4.5
                "workload_optimization": {"maturity": "Crawl"},         # 1.5
                "budgeting_and_forecasting": {"maturity": "Crawl"},     # 1.5
                "organizational_governance_and_culture": {"maturity": "Crawl"},  # 1.5
            },
        }
        p_default = resolve_finops_framework_profile(base_data)
        custom_data = dict(base_data)
        custom_data["capability_weights"] = {
            "preset": "custom",
            "is_custom": True,
            "capability_weights": {"Rate Optimization": 80.0},
        }
        p_custom = resolve_finops_framework_profile(custom_data)
        assert p_custom["overall_current"] > p_default["overall_current"] + 0.5

    def test_finops_docx_quality_gate_passes_with_zero_issues(self, tmp_path, monkeypatch):
        from pathlib import Path
        import shutil
        import process_toolkit.paths as paths
        from process_toolkit.docgen.generation import create_standard_doc_from_file
        from process_toolkit.docgen.finops_sections import lint_finops_docx

        repo_sample = (
            Path(__file__).resolve().parents[4]
            / "samples/GCP/ProcessEngineering/examples/FinOps/finops_data.json"
        )
        assert repo_sample.exists(), f"Missing sample data at {repo_sample}"

        monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
        monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))
        shutil.copy2(repo_sample, tmp_path / "finops_data.json")

        res = create_standard_doc_from_file("finops_data.json", schema_type="finops")
        assert res.startswith("SUCCESS:")
        docxs = list(tmp_path.glob("*.docx"))
        assert len(docxs) == 1

        issues = lint_finops_docx(str(docxs[0]))
        assert issues == [], f"FinOps docx quality gate failed: {issues}"

        # Explicitly verify Variance Threshold = 6.8% and populated TOC outline
        doc = docx.Document(str(docxs[0]))
        table_pairs = [
            (r.cells[0].text.strip(), r.cells[1].text.strip())
            for tbl in doc.tables
            if tbl.rows and len(tbl.rows[0].cells) == 2
            for r in tbl.rows[1:]
        ]
        assert ("Variance Threshold", "6.8%") in table_pairs
        assert "1.0 Executive Summary" in doc.element.body.xml
        assert "2.0 FinOps Maturity Dashboard" in doc.element.body.xml
        assert "5.0 FinOps Foundation 5-Lens Capability Assessment" in doc.element.body.xml

        # Verify smart subsection pagination: X.X sections that would spill over get page_break_before=True
        # while compact sibling sections that fit comfortably on one page stay together
        h2_breaks = {
            p.text.strip(): bool(p.paragraph_format.page_break_before)
            for p in doc.paragraphs
            if p.style and p.style.name == "Heading 2" and p.text.strip()
        }
        assert h2_breaks.get("1.3 Curated Priority Actions") is True
        assert h2_breaks.get("1.4 Scoring Methodology & Capability Weighting Model") is True
        assert h2_breaks.get("3.2 Domain 2: Optimize Usage & Cost") is True
        assert h2_breaks.get("1.2 Critical Gaps & Vulnerabilities") is False
        assert h2_breaks.get("8.2 Phase 2: Operational Foundations (30-90 Days)") is False
        # The first domain stays under the section introduction, with its dashboard card
        assert h2_breaks.get("3.1 Domain 1: Understand Usage & Cost") is False
        captions = [p.text for p in doc.paragraphs if p.text.startswith("Figure ")]
        assert sum("Ratings." in t and "Current (" in t for t in captions) == 4

    def test_finops_docx_filename_uses_clean_org_name_not_draft_title(self, tmp_path, monkeypatch):
        import os
        import process_toolkit.paths as paths
        from process_toolkit.schema.finops_json import load_finops_template, persist_final_finops_json

        monkeypatch.setattr(paths, "output_dir", lambda: str(tmp_path))

        doc_data = load_finops_template()
        doc_data["document_metadata"].update({
            "organization_name": "Northwind Cloud Logistics",
            "title": "FinOps Baseline Self-Assessment (Draft)",
            "scope": "AWS and GCP",
        })
        doc_data["executive_summary"].update({
            "overall_maturity": "Crawl",
            "maturity_score": 2.0,
            "annual_cloud_spend_estimate": "$9,400,000",
        })
        assert persist_final_finops_json(doc_data).startswith("SUCCESS:")

        res = create_standard_doc_from_file("Northwind Cloud Logistics", schema_type="finops")
        assert res.startswith("SUCCESS:")
        expected = os.path.join(str(tmp_path), "Northwind_Cloud_Logistics_FinOps_Assessment.docx")
        assert os.path.isfile(expected)
        assert not os.path.exists(os.path.join(str(tmp_path), "Baseline_Self-Assessment_(Draft)_FinOps_Assessment.docx"))
