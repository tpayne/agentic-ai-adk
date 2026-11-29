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
        assert any("Domain" in h for h in headings)
        assert any("Roadmap" in h for h in headings)
