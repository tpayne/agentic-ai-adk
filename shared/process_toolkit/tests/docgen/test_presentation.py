import json
import os
import re
from urllib.parse import urlparse
import pptx
import pytest
from pptx.enum.text import PP_ALIGN

from process_toolkit import paths
from process_toolkit.docgen.presentation import (
    generate_finops_deck,
    generate_design_deck,
    generate_process_deck,
    generate_ea_deck,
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


def _load_canonical_finops_data():
    import json
    from pathlib import Path

    sample_path = (
        Path(__file__).resolve().parents[4]
        / "samples/GCP/ProcessEngineering/examples/FinOps/finops_data.json"
    )
    with sample_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def test_generate_finops_deck_creates_valid_widescreen_presentation(clean_output_dir):
    data = _load_canonical_finops_data()
    deck_path = generate_finops_deck(data, process_name="TestCorp FinOps")
    assert os.path.exists(deck_path)
    prs = pptx.Presentation(deck_path)
    assert len(prs.slides) == 19
    # Verify widescreen 16:9
    assert prs.slide_width > prs.slide_height
    _assert_has_agenda_and_summary_slides(prs)
    # Verify dedicated Weighting Model slide + disclosures appear in PowerPoint deck
    all_deck_text = "\n".join(_slide_text(s) for s in prs.slides)
    assert "Scoring Methodology & Capability Weighting Model" in all_deck_text
    assert "Weighted Composite Scoring" in all_deck_text
    assert "WEIGHTING NOTE:" in all_deck_text
    # Verify CC BY 4.0 FinOps Foundation attribution and non-endorsement footnotes
    cover_text = _slide_text(prs.slides[0])
    assert "CC BY 4.0" in cover_text
    cover_urls = re.findall(r"https?://[^\s)\"']+", cover_text)
    assert any(urlparse(u).scheme == "https" and urlparse(u).hostname == "www.finops.org" for u in cover_urls)
    assert "not affiliated with, endorsed by, or certified by the FinOps Foundation" in cover_text
    assert "official FinOps Foundation" not in all_deck_text
    closing_text = _slide_text(prs.slides[-1])
    assert "CC BY 4.0" in closing_text
    assert "not FinOps Foundation-endorsed" in closing_text


def test_decks_populate_speaker_notes_on_every_slide(clean_output_dir):
    """Every slide across deck types should get non-empty speaker notes --
    at minimum its own category/title (from _add_content_slide), and for
    the large majority of content slides the executive callout banner's
    headline/detail too (from _add_executive_callout_banner) -- so a
    presenter who didn't build the deck isn't starting from a blank page."""
    data = _load_canonical_finops_data()
    deck_path = generate_finops_deck(data, process_name="TestCorp FinOps")
    prs = pptx.Presentation(deck_path)
    slides = list(prs.slides)
    for slide in slides:
        assert slide.has_notes_slide, "every slide should have a notes slide"
        assert slide.notes_slide.notes_text_frame.text.strip(), "notes should not be empty"
    # Cover slide's notes should carry its title/subtitle, not just a category.
    assert "Acme HyperScale Cloud Corp" in slides[0].notes_slide.notes_text_frame.text
    # A content slide with a callout banner should have the banner's
    # headline appended on top of its baseline category/title note.
    assert any(
        "BENCHMARKING" in s.notes_slide.notes_text_frame.text
        and "STRATEGIC IMPLICATION" in s.notes_slide.notes_text_frame.text
        for s in slides
    )


def test_finops_deck_modeled_efficiency_scenario_slide_is_additive_and_zero_fabrication(clean_output_dir):
    """The new "12-Month Modeled Efficiency Scenario" slide wires
    simulate_finops_savings_and_risk into the deck as its own clearly-labeled,
    additive slide -- it must never silently replace the Executive Summary's
    own captured savings figures, and must be omitted entirely (not rendered
    with zeros/placeholders) when the simulation has no usable baseline."""
    data = _load_canonical_finops_data()
    deck_path = generate_finops_deck(data, process_name="TestCorp FinOps")
    prs = pptx.Presentation(deck_path)
    all_text = "\n".join(_slide_text(s) for s in prs.slides)
    assert "12-Month Modeled Efficiency Scenario" in all_text
    assert "MODELED SCENARIO" in all_text
    scenario_slide = next(s for s in prs.slides if "Independent What-If Simulation" in _slide_text(s))
    scenario_text = _slide_text(scenario_slide)
    assert "Independent What-If Simulation" in scenario_text
    assert "does not override the Executive Summary" in scenario_text
    assert "12-Month Modeled Efficiency Scenario" in _slide_text(prs.slides[1])  # listed in Agenda

    # Strip the baseline fields the simulation needs -- the slide (and its
    # agenda entry) must disappear entirely rather than show a $0 scenario.
    stripped = json.loads(json.dumps(data))
    stripped["executive_summary"].pop("annual_cloud_spend_usd", None)
    stripped["executive_summary"].pop("annual_cloud_spend_estimate", None)
    stripped["executive_summary"].pop("annual_cloud_spend", None)
    deck_path2 = generate_finops_deck(stripped, process_name="TestCorp FinOps No Spend")
    prs2 = pptx.Presentation(deck_path2)
    all_text2 = "\n".join(_slide_text(s) for s in prs2.slides)
    assert "12-Month Modeled Efficiency Scenario" not in all_text2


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


def test_generate_ea_deck_creates_valid_presentation(clean_output_dir):
    data = {
        "document_metadata": {"title": "Enterprise Architecture", "system_name": "CloudBackup"},
        "business_architecture": {"capabilities": [{"name": "Central Backup", "id": "CAP-01"}]},
        "architecture_principles": [{"name": "Zero Trust"}],
    }
    deck_path = generate_ea_deck(data, process_name="CloudBackup")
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
    all_text = "\n".join(_slide_text(s) for s in prs.slides)
    assert "ITIL v4" not in all_text
    assert "PeopleCert / AXELOS" in _slide_text(prs.slides[0])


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

    deck_path = generate_finops_deck(_load_canonical_finops_data(), process_name="Acme Corp")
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

    # Verify Roadmap slide (Slide 16, after inserting Confidence & Assumptions slide at Slide 12) has uniform left alignment & hanging indent on all bullets
    roadmap_slide = prs.slides[15]
    roadmap_cards = [
        sh for sh in roadmap_slide.shapes
        if sh.shape_type == 1 and sh.has_text_frame and "▶" in sh.text_frame.text
    ]
    assert len(roadmap_cards) == 3
    for card in roadmap_cards:
        for p in card.text_frame.paragraphs:
            if p.text.strip():
                assert p.alignment == PP_ALIGN.LEFT
                pPr = p._p.pPr
                assert pPr is not None and int(pPr.get("marL", "0")) > 0

    # Verify 1.5s dissolve-in animations (<p:timing>) exist on strategic FinOps slides
    # using cumulative Level-2 step delays (1500ms, 3850ms, 6200ms) with zero fragile evt="onEnd"
    ns_p = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    animated_slides = (4, 5, 6, 7, 8, 11, 12, 14, 16, 17)
    for slide_num in animated_slides:
        sl = prs.slides[slide_num - 1]
        timing = sl._element.find(f"{ns_p}timing")
        assert timing is not None, f"Slide {slide_num} missing <p:timing> animation"
        xml_str = timing.xml
        assert 'filter="dissolve"' in xml_str
        assert 'delay="1500"' in xml_str
        assert 'evt="onEnd"' not in xml_str
        # Every targeted spid must match an actual shape on the slide
        valid_spids = {str(sh.shape_id) for sh in sl.shapes}
        for bld in timing.findall(f".//{ns_p}bldP"):
            assert bld.get("spid") in valid_spids
    # Roadmap slide (Slide 16) cascades all 3 phases at 1500ms, 3850ms, and 6200ms
    s15_xml = prs.slides[15]._element.find(f"{ns_p}timing").xml
    assert 'delay="1500"' in s15_xml
    assert 'delay="3850"' in s15_xml
    assert 'delay="6200"' in s15_xml
    # Verify context-matched executive callouts ('Key Takeaway', 'Strategic Implication', or 'Bottom-Line Impact')
    # appear and animate in ON KEY CLICK (clickEffect / indefinite) after the 1.5s diagram dissolve
    # Slide 8 (Modeled Efficiency Scenario) deliberately uses its own "MODELED
    # SCENARIO" label instead of these three -- it's an independent what-if
    # simulation, not an assessor-captured takeaway, and should read as such.
    callout_labels = ("KEY TAKEAWAY", "STRATEGIC IMPLICATION", "BOTTOM-LINE IMPACT")
    for s_num in (4, 5, 6, 7, 11, 14, 17):
        sl = prs.slides[s_num - 1]
        sl_txt = _slide_text(sl)
        assert any(lbl in sl_txt for lbl in callout_labels), f"Slide {s_num} missing executive callout label"
        assert "WHAT THIS MEANS" not in sl_txt
        t_xml = sl._element.find(f"{ns_p}timing").xml
        assert 'nodeType="clickEffect"' in t_xml, f"Slide {s_num} callout should reveal on key click"
        assert 'delay="indefinite"' in t_xml


def test_finops_waterfall_math_reconciles_exactly_and_roadmap_uses_client_data(clean_output_dir):
    from process_toolkit.docgen.finops_charts import compute_spend_savings_bridge

    data = {
        "document_metadata": {"organization_name": "BridgeCorp", "assessment_date": "2026-12-01"},
        "executive_summary": {
            "annual_cloud_spend_estimate": "$24,500,000",
            "estimated_savings_percentage": "18% - 24% ($4.4M - $5.9M/yr)",
        },
        "actionable_recommendations": [
            {"id": "REC-001", "priority": "P1", "title": "Automate Rightsizing", "effort": "Medium", "financial_impact": "$1.4M/yr Savings", "horizon": "30-90 Days"},
            {"id": "REC-002", "priority": "P1", "title": "Enforce Tagging", "effort": "Low", "financial_impact": "$3.9M Unallocated → Governed", "horizon": "0-30 Days"},
            {"id": "REC-003", "priority": "P1", "title": "Database Reservations", "effort": "Low", "financial_impact": "$850k/yr Savings", "horizon": "0-30 Days"},
            {"id": "REC-004", "priority": "P2", "title": "Topology Routing", "effort": "Low", "financial_impact": "$200k/yr Savings", "horizon": "30-90 Days"},
        ],
        "roadmap": {
            "phase_1_quick_wins": ["Custom Phase 1 Tag Linting Gate"],
            "phase_2_foundations": ["Custom Phase 2 Automated PR Rightsizing"],
            "phase_3_scale_and_culture": ["Custom Phase 3 ERP GL Chargeback"],
        },
    }
    bridge = compute_spend_savings_bridge(data)
    lever_sum = round(sum(v for _, v in bridge["levers"]), 1)
    assert lever_sum == bridge["total_savings_m"]
    assert round(bridge["baseline_m"] - bridge["total_savings_m"], 1) == bridge["optimized_m"]
    # Governance-only REC-002 ($3.9M Unallocated -> Governed) must NOT be counted as direct savings
    assert bridge["near_term_rec_savings_m"] == 2.45
    assert bridge["quantified_rec_ids"] == ["REC-001", "REC-003", "REC-004"]

    deck_path = generate_finops_deck(data, process_name="BridgeCorp")
    prs = pptx.Presentation(deck_path)
    content_texts = [_slide_text(s) for s in list(prs.slides)[2:]]
    # The savings slide states the gross quantified amount and projects no end-state spend
    wf_slides = [t for t in content_texts if "Quantified vs. Not Yet Scoped" in t]
    assert len(wf_slides) == 1
    assert "$2.45M/yr gross" in wf_slides[0]
    assert "unvalidated" in wf_slides[0]
    assert not any(f"${bridge['optimized_m']:.1f}M" in t for t in content_texts)
    # Roadmap slide uses client roadmap data instead of hardcoded fallback
    rm_slides = [t for t in content_texts if "Phased Implementation Timeline" in t]
    assert len(rm_slides) == 1
    assert "Custom Phase 1 Tag Linting Gate" in rm_slides[0]
    assert "Custom Phase 2 Automated PR Rightsizing" in rm_slides[0]
    assert "Custom Phase 3 ERP GL Chargeback" in rm_slides[0]
    assert "Orphaned Storage Sweep" not in rm_slides[0]
    # Uncaptured slides (Domain Evaluations, 5-Lens, Vulnerabilities, Adoption Playbook) are skipped
    all_txt = "\n".join(_slide_text(s) for s in prs.slides)
    assert "5-Lens Capability Assessment" not in all_txt
    assert "Critical Risks, Vulnerabilities" not in all_txt
    assert "3-Stage Adoption Playbook" not in all_txt


def test_finops_slide8_baseline_column_is_uniformly_left_aligned(clean_output_dir):
    from pptx.enum.text import PP_ALIGN

    deck_path = generate_finops_deck(
        {
            "document_metadata": {"organization_name": "AlignCorp"},
            "domains": {
                "cost_allocation_and_metadata": {"maturity": "Walk", "allocation_percentage": "72%", "recommendations": "Enforce tags"},
                "budgeting_and_forecasting": {"maturity": "Crawl", "forecasting_cadence": "Quarterly", "recommendations": "Monthly rolling"},
                "rate_optimization": {"maturity": "Walk", "commitment_coverage_percentage": "64%", "recommendations": "Increase to 78%"},
                "workload_optimization": {"maturity": "Crawl", "compute_rightsizing_cadence": "Ad-hoc", "recommendations": "Automate schedules"},
                "unit_economics_and_kpis": {"maturity": "Crawl", "primary_unit_metrics": "Cost per order", "recommendations": "Build daily telemetry"},
                "organizational_governance_and_culture": {"maturity": "Walk", "finops_operating_model": "Part-time lead", "recommendations": "Charter CoE"},
            },
        },
        process_name="AlignCorp",
    )
    prs = pptx.Presentation(deck_path)
    domain_slide = next(s for s in list(prs.slides)[2:] if "FinOps Framework Domain Evaluations" in _slide_text(s))
    s8_tables = [sh.table for sh in domain_slide.shapes if sh.has_table]
    assert len(s8_tables) == 1
    tbl = s8_tables[0]
    headers = [tbl.cell(0, c).text.strip() for c in range(len(tbl.columns))]
    baseline_col = headers.index("Observed Baseline")
    # Every data cell in Observed Baseline must be left-aligned (no mixed center/left)
    for r in range(1, len(tbl.rows)):
        assert tbl.cell(r, baseline_col).text_frame.paragraphs[0].alignment == PP_ALIGN.LEFT
    # And no column across any table in the deck should mix alignments
    for sl in prs.slides:
        for sh in sl.shapes:
            if sh.has_table:
                t = sh.table
                for c in range(len(t.columns)):
                    aligns = {t.cell(r, c).text_frame.paragraphs[0].alignment for r in range(1, len(t.rows))}
                    assert len(aligns) <= 1
