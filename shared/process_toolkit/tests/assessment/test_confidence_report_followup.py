"""Fixes from the review of the confidence report and of the decks without ellipses."""

import copy
import json
import re
from pathlib import Path

import pptx
import pytest
from pptx.util import Inches, Pt

from process_toolkit.assessment.confidence_report import _allocate_gap_uplifts, build_assessment_confidence_profile
from process_toolkit.cyber_maturity.deck import _Deck
from process_toolkit.docgen import presentation as deck

EXAMPLES = Path(__file__).resolve().parents[4] / "samples/GCP/ProcessEngineering/examples"
SAVED = {
    "finops": "FinOps/finops_data.json",
    "itsm_maturity": "ITSM_Maturity/itsm_maturity_data.json",
    "c2m2": "C2M2/c2m2_data.json",
    "nist_csf": "NIST_CSF/nist_csf_data.json",
}

LONG = ("Launch the programme across every production business unit and regional subsidiary, including the recently acquired "
        "operating companies whose tooling and ownership have not yet been consolidated with the group standard")


def _example(kind):
    return json.loads((EXAMPLES / SAVED[kind]).read_text(encoding="utf-8"))


@pytest.mark.parametrize("kind, state", [("finops", "assessment_interview_state"), ("itsm_maturity", "assessment_interview_state"),
                                         ("c2m2", "guided_interview_state"), ("nist_csf", "guided_interview_state")])
def test_topics_marked_not_known_in_a_guided_interview_are_reported(kind, state):
    data = _example(kind)
    data[state] = {"unknown_steps": {"step_7": {"area_label": "Licensing & SaaS", "note": "Not known"}, "step_9": {}}}
    report = build_assessment_confidence_profile(kind, data)
    assert any("Licensing & SaaS, step 9" in a["assumption"] for a in report["assumptions"])


def test_the_real_interview_state_reaches_the_report(tmp_path, monkeypatch):
    from process_toolkit.finops.interview import record_finops_interview_response
    from process_toolkit.schema.finops_json import load_master_finops_json

    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    record_finops_interview_response("I do not know", response_status="unknown")
    data = load_master_finops_json()
    assert data["assessment_interview_state"]["unknown_steps"]
    assert any(a["category"] == "Deferred Interview Areas" for a in build_assessment_confidence_profile("finops", data)["assumptions"])


def test_no_recorded_or_run_specific_assumption_is_left_out():
    data = _example("finops")
    data["assumptions_and_limitations"] = {"Scope": [f"Client assumption {n}" for n in range(12)]}
    texts = [a["assumption"] for a in build_assessment_confidence_profile("finops", data)["assumptions"]]
    assert sum(t.startswith("Client assumption") for t in texts) == 12
    assert any("inherit their parent domain" in t for t in texts)


def test_the_most_important_gaps_are_kept_and_come_first():
    raw = [{"area": f"A{n}", "gap": "g", "action_to_close": "a", "_weight": 1.0} for n in range(6)]
    raw.append({"area": "KPIs", "gap": "g", "action_to_close": "a", "_weight": 3.0})
    gaps, _, _ = _allocate_gap_uplifts(60.0, raw, "finops")
    assert [g["area"] for g in gaps] == ["KPIs", "A0", "A1", "A2", "A3"]


def test_a_figure_the_tool_supplies_is_not_shown_as_a_finding():
    data = _example("finops")
    report = build_assessment_confidence_profile("finops", data)
    assert report["by_area"] == []  # no capability in the example has a confidence of its own
    assert "planning estimate" in report["projected_confidence"]["summary"]
    empty = build_assessment_confidence_profile("finops", {})
    assert "starting value" in empty["current_confidence"]["rationale"][0]
    assert "outside current scope" not in json.dumps(empty)


def test_a_pipe_in_the_clients_text_keeps_the_table_whole():
    data = _example("c2m2")
    data["assumptions_and_limitations"] = {"Scope": ["IT | OT networks only"]}
    row = next(line for line in build_assessment_confidence_profile("c2m2", data)["markdown_summary"].splitlines() if "OT networks only" in line)
    assert len(re.split(r"(?<!\\)\|", row)) == 5


@pytest.mark.parametrize("ac", [{"overall_confidence_pct": 70, "evidence_records": "n/a", "counts": {"Low": "High", "Medium": None}}])
def test_text_in_a_count_does_not_stop_the_report(ac):
    data = copy.deepcopy(_example("finops"))
    data["assessment_confidence"] = ac
    assert build_assessment_confidence_profile("finops", data)["current_confidence"]["pct"] == 70


def _slide():
    prs = pptx.Presentation()
    return prs.slides.add_slide(prs.slide_layouts[6])


def test_a_table_with_long_text_fits_its_space_and_says_what_was_shortened():
    rows = [[f"REC-{n}", LONG, LONG] for n in range(8)]
    height = Inches(3.5)
    shape = deck._add_styled_table(_slide(), 0, 0, Inches(9), height, ["ID", "Action", "Owner"], rows, [Inches(1), Inches(6), Inches(2)])
    needed = 0.0
    for r, row in enumerate(shape.table.rows):
        size = row.cells[0].text_frame.paragraphs[0].font.size.pt
        needed += max(deck._count_wrapped_lines(c.text, shape.table.columns[k].width / 12700 - 10, size, r == 0) for k, c in enumerate(row.cells)) * size * 1.28 + 7
    assert needed <= height / 12700 + 1
    for row in list(shape.table.rows)[1:]:
        assert row.cells[2].text.endswith(" (shortened)") and LONG.startswith(row.cells[2].text[: -len(" (shortened)")])


def test_a_table_that_fits_is_not_shortened():
    shape = deck._add_styled_table(_slide(), 0, 0, Inches(9), Inches(4), ["ID", "Action"], [["1", LONG]], [Inches(1), Inches(8)])
    assert shape.table.cell(1, 1).text == LONG


def test_an_overfull_card_keeps_every_item_and_no_cut_sentence_looks_complete():
    box = _slide().shapes.add_textbox(0, 0, Inches(4), Inches(1.6))
    box.text_frame.word_wrap = True
    for n in range(4):
        p = box.text_frame.paragraphs[0] if n == 0 else box.text_frame.add_paragraph()
        p.text = f"{n + 1}. {LONG}."
        p.font.size = Pt(10)
    deck._autofit_card_group([box], min_body_pt=8.0, max_body_pt=12.0)
    height, room = deck._estimate_shape_text_height_pt(box, min_pt=6.0)
    assert height <= room
    for n, p in enumerate(box.text_frame.paragraphs):
        assert p.text.startswith(f"{n + 1}. Launch the programme")
        assert p.text.endswith(" (shortened)") or p.text == f"{n + 1}. {LONG}."


def test_chart_axis_labels_stay_short():
    assert _Deck.axis_label("Identity and Access Management, Authentication and Authorization") == "Identity and Access"
    assert _Deck.axis_label("Govern") == "Govern"
