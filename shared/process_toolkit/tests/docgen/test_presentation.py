import os
import pptx
import pytest
from pptx.enum.text import PP_ALIGN

from process_toolkit import paths
from process_toolkit.docgen.presentation import (
    generate_finops_deck,
    generate_design_deck,
    generate_process_deck,
    generate_togaf_deck,
    generate_itsm_deck,
    create_executive_deck,
)


@pytest.fixture
def clean_output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    return tmp_path


def _slide_text(slide) -> str:
    return "\n".join(
        shape.text_frame.text for shape in slide.shapes if shape.has_text_frame and shape.text_frame.text
    )


def _assert_has_agenda_and_summary_slides(prs: pptx.Presentation) -> None:
    """Every deck must open with a cover + Agenda slide and close with a
    Summary, Conclusion & Q&A slide."""
    slides = list(prs.slides)
    assert "Agenda" in _slide_text(slides[1])
    assert "Summary, Conclusion & Q&A" in _slide_text(slides[-1])

    # CONFIRMED AS A REAL BUG: the agenda shape's own default paragraph
    # (item "01") rendered center-aligned while every item added via
    # add_paragraph() rendered left-aligned, with no alignment set
    # explicitly on either -- an inconsistent look across one list.
    for shape in slides[1].shapes:
        if shape.has_text_frame and "01" in shape.text_frame.text:
            for p in shape.text_frame.paragraphs:
                if p.text.strip():
                    assert p.alignment == PP_ALIGN.LEFT, f"{p.text!r} is not left-aligned: {p.alignment}"


def test_generate_finops_deck_creates_valid_widescreen_presentation(clean_output_dir):
    data = {
        "document_metadata": {"organization_name": "TestCorp", "assessment_date": "2026-11-30"},
        "maturity_summary": {"overall_score": 3.4, "overall_maturity": "Walk"},
        "domains": [
            {
                "domain_name": "Understanding Cloud Usage & Cost",
                "capabilities": [{"name": "Cost Allocation", "maturity": "Walk", "score": 14}],
            }
        ],
    }
    deck_path = generate_finops_deck(data, process_name="TestCorp FinOps")
    assert os.path.exists(deck_path)
    prs = pptx.Presentation(deck_path)
    assert len(prs.slides) >= 7
    # Verify widescreen 16:9
    assert prs.slide_width > prs.slide_height
    _assert_has_agenda_and_summary_slides(prs)


def test_generate_design_deck_creates_valid_presentation(clean_output_dir):
    data = {
        "document_metadata": {"title": "Test Architecture HLD", "system_name": "CoreBanking"},
        "components": [
            {"name": "API Gateway", "technology": "Envoy", "description": "Ingress router"}
        ],
    }
    deck_path = generate_design_deck(data, process_name="CoreBanking Architecture")
    assert os.path.exists(deck_path)
    prs = pptx.Presentation(deck_path)
    assert len(prs.slides) == 10
    _assert_has_agenda_and_summary_slides(prs)


def test_generate_process_deck_creates_valid_presentation(clean_output_dir):
    data = {
        "process_name": "Procure-to-Pay",
        "process_owner": "Supply Chain Lead",
        "subprocesses": [{"name": "Vendor Intake", "duration": "2 hours"}],
    }
    deck_path = generate_process_deck(data, process_name="Procure-to-Pay")
    assert os.path.exists(deck_path)
    prs = pptx.Presentation(deck_path)
    assert len(prs.slides) == 9
    _assert_has_agenda_and_summary_slides(prs)


def test_generate_togaf_deck_creates_valid_presentation(clean_output_dir):
    data = {
        "document_metadata": {"title": "TOGAF Enterprise Architecture", "system_name": "CloudBackup"},
        "business_architecture": {"capabilities": [{"name": "Central Backup", "id": "CAP-01"}]},
        "architecture_principles": [{"name": "Zero Trust"}],
    }
    deck_path = generate_togaf_deck(data, process_name="CloudBackup")
    assert os.path.exists(deck_path)
    prs = pptx.Presentation(deck_path)
    assert len(prs.slides) == 9
    _assert_has_agenda_and_summary_slides(prs)


def test_generate_itsm_deck_creates_valid_presentation(clean_output_dir):
    data = {
        "document_metadata": {"title": "ITSM Service Operations", "system_name": "ITSM Core"},
        "service_catalog": {"services": [{"name": "Production Checkout", "id": "SVC-01"}]},
    }
    deck_path = generate_itsm_deck(data, process_name="ITSM Core")
    assert os.path.exists(deck_path)
    prs = pptx.Presentation(deck_path)
    assert len(prs.slides) == 9
    _assert_has_agenda_and_summary_slides(prs)


def test_create_executive_deck_dispatch(clean_output_dir):
    path = create_executive_deck("TestProcess", schema_type="itsm")
    assert os.path.exists(path)
    prs = pptx.Presentation(path)
    assert len(prs.slides) == 9
