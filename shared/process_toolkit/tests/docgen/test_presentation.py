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
    # Verify dedicated Weighting Model slide + disclosures appear in PowerPoint deck
    all_deck_text = "\n".join(_slide_text(s) for s in prs.slides)
    assert "Scoring Methodology & Capability Weighting Model" in all_deck_text
    assert "Weighted Composite Scoring" in all_deck_text
    assert "WEIGHTING NOTE:" in all_deck_text
    assert len(prs.slides) == 18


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


def test_space_aware_typography_prevents_overflow_and_scales_up_fonts(clean_output_dir):
    from process_toolkit.docgen.presentation import (
        _estimate_shape_text_height_pt,
        _extract_paragraph_spec,
    )

    deck_path = generate_finops_deck(
        {
            "document_metadata": {"organization_name": "Acme Corp", "assessment_date": "2026-12-01"},
            "executive_summary": {
                "annual_cloud_spend_estimate": "$24,500,000",
                "estimated_savings_percentage": "18% - 24% ($4.4M - $5.9M/yr)",
            },
            "domains": {"rate_optimization": {"maturity": "Run"}},
        },
        process_name="Acme Corp",
    )
    prs = pptx.Presentation(deck_path)
    body_card_sizes = []
    for s_idx, slide in enumerate(prs.slides, start=1):
        for sh in slide.shapes:
            if not sh.has_text_frame or not sh.text_frame.text.strip():
                continue
            est_h, avail_h = _estimate_shape_text_height_pt(sh)
            assert est_h <= avail_h * 1.05, f"Slide {s_idx} overflowed: {est_h:.1f}pt > {avail_h:.1f}pt ({sh.text_frame.text[:50]!r})"
            if s_idx >= 3 and sh.shape_type == 1 and sh.height / 914400.0 >= 1.8:
                sizes = [_extract_paragraph_spec(p)[1] for p in sh.text_frame.paragraphs if p.text.strip()]
                if sizes:
                    body_card_sizes.append(min(sizes))
    # Space-aware auto-fit should scale spacious content cards well above tiny 8.5pt text
    assert body_card_sizes
    assert max(body_card_sizes) >= 11.5

    # Verify Roadmap slide (Slide 15) has uniform left alignment & hanging indent on all bullets
    roadmap_slide = prs.slides[14]
    roadmap_cards = [
        sh for sh in roadmap_slide.shapes
        if sh.shape_type == 1 and sh.has_text_frame and "Preventative Deny Policies" in sh.text_frame.text
    ]
    assert len(roadmap_cards) == 1
    for p in roadmap_cards[0].text_frame.paragraphs:
        if p.text.strip():
            assert p.alignment == PP_ALIGN.LEFT
            pPr = p._p.pPr
            assert pPr is not None and int(pPr.get("marL", "0")) > 0

    # Verify 1.5s dissolve-in animations (<p:timing>) exist on strategic FinOps slides
    # and EVERY entrance effect strictly has delay="1500" (never immediate delay="0")
    ns_p = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    animated_slides = (4, 5, 6, 7, 10, 13, 15, 16)
    for slide_num in animated_slides:
        sl = prs.slides[slide_num - 1]
        timing = sl._element.find(f"{ns_p}timing")
        assert timing is not None, f"Slide {slide_num} missing <p:timing> animation"
        xml_str = timing.xml
        assert 'filter="dissolve"' in xml_str
        entr_nodes = [
            ctn for ctn in timing.findall(f".//{ns_p}cTn")
            if ctn.get("presetClass") == "entr"
        ]
        assert len(entr_nodes) >= 1
        for ctn in entr_nodes:
            cond = ctn.find(f"{ns_p}stCondLst/{ns_p}cond")
            assert cond is not None and cond.get("delay") == "1500", (
                f"Slide {slide_num} entrance effect delay must be 1500ms, got {cond.get('delay') if cond is not None else None}"
            )
        # Every targeted spid must match an actual shape on the slide
        valid_spids = {str(sh.shape_id) for sh in sl.shapes}
        for bld in timing.findall(f".//{ns_p}bldP"):
            assert bld.get("spid") in valid_spids
    # Roadmap slide (Slide 15) should cascade all 3 phases (6 shapes: 3 cards + 3 header bars), each with 1.5s delay
    s15_timing = prs.slides[14]._element.find(f"{ns_p}timing")
    s15_entr = [ctn for ctn in s15_timing.findall(f".//{ns_p}cTn") if ctn.get("presetClass") == "entr"]
    assert len(s15_entr) == 6
    assert 'evt="onEnd"' in s15_timing.xml
