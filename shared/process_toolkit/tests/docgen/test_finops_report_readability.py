"""The FinOps report reads as finished work: legible columns, plain sentences, consistent figures."""
import json
import re

import docx
import matplotlib
import pytest
from docx.oxml.ns import qn

from process_toolkit.docgen import finops_charts, structure
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.finops.validation import (
    detect_savings_range_mismatches,
    has_public_sector_scope,
    with_standard_item_fields,
)
from process_toolkit.paths import output_dir, use_session


def _data(sector="Retail", **meta):
    return {
        "document_metadata": {"organization_name": "Acme", "industry_sector": sector, **meta},
        "executive_summary": {
            "overall_maturity": "Walk", "maturity_score": 3.2,
            "annual_cloud_spend_estimate": "$10,000,000", "estimated_savings_percentage": "18% - 24%",
        },
        "domains": {
            "cost_allocation_and_metadata": {"maturity_level": "Walk", "allocated_spend_percentage": 84},
            "organizational_governance_and_culture": {
                "maturity": "Run", "focp_certified_engineers_count": 5,
                "governance_cadence": "Monthly FinOps Steering Committee",
            },
        },
        "adoption_playbook": {"ocm_commitment_stage": "Adoption"},
        "actionable_recommendations": [{
            "id": "REC-001", "title": "Automate rightsizing", "domain": "Optimize Usage & Cost",
            "priority": "P1", "effort": "Medium", "estimated_savings": "$500k/yr",
            "action_plan": ["Generate rightsizing pull requests", "Track closure weekly"],
        }],
    }


@pytest.fixture
def report(tmp_path):
    def build(data):
        with use_session(f"finops-read-{tmp_path.name}"):
            with open(f"{output_dir()}/finops_data.json", "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            result = create_standard_doc_from_file("finops_data.json", schema_type="finops")
            assert result.startswith("SUCCESS:"), result
            return docx.Document(result.split("saved at ", 1)[1].strip())
    return build


def _text(doc):
    cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
    return "\n".join([p.text for p in doc.paragraphs] + cells)


def test_columns_fit_their_longest_word_and_the_page():
    doc = docx.Document()
    headers = ["Rec ID", "Priority", "Domain", "Title", "Effort", "Impact", "Action Plan"]
    table = doc.add_table(rows=2, cols=len(headers))
    values = ["REC-001", "P1", "Optimize Usage", "Infrastructure", "Medium", "$1.4M/yr", "Generate pull requests. " * 12]
    for c, header in enumerate(headers):
        table.cell(0, c).text, table.cell(1, c).text = header, values[c]
    structure.fit_table_columns(table, doc)
    widths = [cell.width / 914400 for cell in table.rows[1].cells]
    size = table.cell(1, 0).paragraphs[0].runs[0].font.size.pt
    for c, value in enumerate(values):
        for word in value.split() + headers[c].split():
            assert widths[c] >= structure._text_width_in(word, size), (word, widths[c])
    section = doc.sections[0]
    assert sum(widths) <= (section.page_width - section.left_margin - section.right_margin) / 914400 + 0.01


def test_contents_page_has_one_linked_entry_per_line(report):
    doc = report(_data())
    entries = [p for p in doc.paragraphs if p.style.name.lower().startswith("toc ")]
    assert len(entries) > 5
    assert all("\n" not in p.text for p in entries)
    assert all(p._p.findall(".//" + qn("w:hyperlink")) for p in entries)


def test_report_has_no_boilerplate_or_raw_artifacts(report):
    text = _text(report(_data()))
    assert "Key observed signals" not in text
    assert "Sustain & Audit Coverage" not in text
    assert "Sustained Run-State Controls" in text
    assert "5 FOCP-certified practitioners" in text
    assert not re.search(r" -- |->|>=", text)


@pytest.mark.parametrize("terms", ["COR", "CLIN", "CPIC", "FedRAMP"])
def test_public_sector_terms_only_appear_for_public_sector_clients(report, terms):
    pattern = re.compile(rf"\b{terms}\b")
    assert not pattern.search(_text(report(_data())))
    assert pattern.search(_text(report(_data(sector="Federal Government"))))


def test_explicit_scope_beats_the_sector_name():
    assert has_public_sector_scope(_data(public_sector_scope=True))
    assert not has_public_sector_scope(_data(sector="Government", public_sector_scope=False))


def test_captured_values_become_sentences():
    prose = finops_charts._signals_to_prose([
        ("Anomaly detection", "Real-time ML Anomaly Detection (<2h)"), ("Anomaly resolution SLA", "8"),
    ])
    assert prose == (
        "Anomaly detection was recorded as real-time ML anomaly detection (<2h), "
        "and anomaly resolution SLA was 8 hours."
    )


def test_chart_dollar_signs_are_literal(monkeypatch):
    seen = {}

    @finops_charts._literal_text
    def render():
        seen["parse_math"] = matplotlib.rcParams["text.parse_math"]

    before = matplotlib.rcParams["text.parse_math"]
    render()
    assert seen["parse_math"] is False
    assert matplotlib.rcParams["text.parse_math"] is before


def test_conflicting_savings_ranges_are_flagged():
    def data(rec_range):
        return {
            "capabilities": [{
                "id": "2.1", "capability": "Architecting & Workload Placement",
                "benefits": [{"title": "Lower spend", "detail": "Cuts fees by $150k-$220k annually."}],
            }],
            "actionable_recommendations": [
                {"id": "REC-004", "capability_id": "2.1", "financial_impact": f"{rec_range}/yr"},
            ],
        }

    [mismatch] = detect_savings_range_mismatches(data("$150k-$200k"))
    assert "$150,000-$220,000" in mismatch["message"] and "REC-004" in mismatch["message"]
    assert detect_savings_range_mismatches(data("$150k-$220k")) == []


def test_findings_saved_under_other_field_names_are_not_printed_blank(report):
    data = _data()
    data["observations_and_findings"] = [
        {"id": "FIND-01", "category": "Budgeting", "finding": "Budgets are used reactively.", "impact": "Late control."},
        {"id": "FIND-02", "finding": "No central commitment owner.", "observation": "Coverage is not tracked."},
    ]
    data["actionable_recommendations"] = [{"id": "REC-01", "recommendation": "Create a commitment owner."}]
    text = _text(report(data))
    for captured in ("Budgets are used reactively.", "Late control.", "No central commitment owner.",
                     "Coverage is not tracked.", "Create a commitment owner."):
        assert captured in text


def test_standard_field_names_are_left_alone():
    item = {"id": "F1", "title": "T", "description": "D", "business_impact": "B", "domain": "X", "finding": "other"}
    assert with_standard_item_fields({"observations_and_findings": [item]})["observations_and_findings"] == [item]


def test_section_breaks_cannot_leave_a_blank_page(report):
    doc = report(_data())
    headings = [p for p in doc.paragraphs if p.style.name == "Heading 1"]
    assert any(p.paragraph_format.page_break_before for p in headings)
