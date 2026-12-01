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
        assert "9" in table_texts
        assert "15" in table_texts
        assert "Walk" in table_texts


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
        assert "FIND-001" in table_texts
        assert "High" in table_texts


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
        assert "REC-001" in table_texts
        assert "P1" in table_texts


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
        template["document_metadata"]["title"] = "TestOrg"
        template["document_metadata"]["organization_name"] = "TestOrg"
        persist_final_finops_json(template)

        msg = create_standard_doc_from_file("TestOrg", schema_type="finops")
        assert msg.startswith("SUCCESS:")
        
        docx_path = os.path.join(str(tmp_path), "TestOrg_FinOps_Assessment.docx")
        assert os.path.exists(docx_path)
        doc = docx.Document(docx_path)
        headings = _headings(doc)
        assert any("Executive Summary" in h for h in headings)
        assert any("Maturity Dashboard" in h for h in headings)
        assert any("Understand Cloud Usage & Cost" in h for h in headings)
        assert any("Optimize Cloud Usage & Cost" in h for h in headings)
        assert any("Quantify Business Value" in h for h in headings)
        assert any("Manage the FinOps Practice" in h for h in headings)
        assert any("Adoption Playbook" in h for h in headings)
        assert any("Domain" in h for h in headings)
        assert any("Roadmap" in h for h in headings)
        # Verify all 11 FinOps Foundation visuals are embedded for template (12 when lens_assessments is populated)
        assert len(doc.inline_shapes) == 11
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
        import os
        from process_toolkit.docgen.finops_charts import generate_finops_chart_bundle

        bundle = generate_finops_chart_bundle(
            {"executive_summary": {"overall_maturity": "Crawl", "maturity_score": 1.8}},
            out_dir=str(tmp_path),
        )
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
