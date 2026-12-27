"""The same cases through the FinOps, ITSM, C2M2 and NIST CSF 2.0 assessments, which must protect a client's data alike."""

import copy
import json
import os
import tempfile
from importlib import import_module
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[4] / "samples" / "GCP" / "ProcessEngineering" / "examples"
FOLDERS = {"finops": "FinOps", "itsm_maturity": "ITSM_Maturity", "c2m2": "C2M2", "nist_csf": "NIST_CSF"}
WEIGHTS = {"finops": "capability_weights", "itsm_maturity": "practice_weights", "c2m2": "practice_weights", "nist_csf": "category_weights"}
NO_FILES = {"regenerate_report": False, "regenerate_spreadsheet": False, "regenerate_deck": False}


def _find(module, prefix):
    return next(getattr(module, n) for n in dir(module) if n.startswith(prefix) and callable(getattr(module, n)))


class Assessment:
    def __init__(self, name, output):
        part = lambda m: import_module(f"process_toolkit.{name}.{m}")  # noqa: E731
        schema = import_module(f"process_toolkit.schema.{name}_json")
        self.name, self.output = name, output
        self.example = json.loads((EXAMPLES / FOLDERS[name] / f"{name}_data.json").read_text())
        self.persist, self.load = _find(schema, "persist_final"), getattr(schema, f"load_master_{name}_json")
        self.record, self.next = _find(part("interview"), "record_"), _find(part("interview"), "next_")
        self.update, self.suggest = _find(part("update"), "update_"), _find(part("validation"), "suggest_")
        self.export, self.import_ = _find(part("spreadsheet"), "export_"), _find(part("spreadsheet"), "import_")
        self.inspect = _find(part("etl"), "inspect_")

    def save(self, data=None):
        (self.output / f"{self.name}_data.json").write_text(json.dumps(data or self.example))

    def organization(self):
        return self.load()["document_metadata"]["organization_name"]


@pytest.fixture(params=list(FOLDERS))
def assessment(request, isolated_output_dir):
    return Assessment(request.param, isolated_output_dir)


def test_restore_copies_the_file_and_never_hands_out_its_content(assessment, tmp_path):
    folder = tmp_path / "backup"
    folder.mkdir()
    (folder / f"{assessment.name}_data.json").write_text(json.dumps(assessment.example))
    found = assessment.inspect(str(folder))
    assert "literal_json_path" in found["next_step"]
    assert len(json.dumps(found, default=str)) < 5000
    assert "SUCCESS" in assessment.persist({"literal_json_path": found["literal_json_path"]})
    key = {"finops": "domains", "itsm_maturity": "practice_assessments", "c2m2": "practice_assessments", "nist_csf": "category_assessments"}[assessment.name]
    assert len(assessment.load()[key]) == len(assessment.example[key])


def test_restore_refuses_a_file_that_is_no_saved_assessment(assessment, tmp_path):
    other = tmp_path / "other.json"
    other.write_text('{"a": 1}')
    assert assessment.persist({"literal_json_path": str(other)}).startswith("ERROR")
    assert assessment.persist({"literal_json_path": str(tmp_path / "missing.json")}).startswith("ERROR")


def test_an_interview_for_another_organization_starts_empty_and_keeps_the_old_one(assessment):
    assessment.save()
    old = assessment.organization()
    result = assessment.record(response_status="start", organization_name="Zebra Logistics")
    assert result["previous_assessment_kept"]["organization"] == old
    assert assessment.organization() == "Zebra Logistics"
    assert not assessment.load().get("actionable_recommendations")


def test_an_interview_for_the_same_organization_keeps_its_data(assessment):
    assessment.save()
    result = assessment.record(response_status="start", organization_name=assessment.organization())
    assert "previous_assessment_kept" not in result
    assert assessment.load()["actionable_recommendations"]


def test_a_workbook_of_another_organization_inherits_nothing(assessment, tmp_path):
    other = copy.deepcopy(assessment.example)
    other["document_metadata"]["organization_name"] = "Zebra Logistics"
    other["actionable_recommendations"], other["observations_and_findings"] = [], []
    assessment.save(other)
    book = str(tmp_path / "other.xlsx")
    assessment.export(output_path=book)
    assessment.save()
    result = assessment.import_(file_path=book, persist=True)
    assert result["status"] == "SUCCESS" and result["previous_assessment_kept"]["baseline_id"]
    assert assessment.organization() == "Zebra Logistics"
    assert not assessment.load().get("actionable_recommendations")


def test_scope_names(assessment):
    full = assessment.next()["next_question"]
    assert assessment.next(scope_areas=["full framework"])["next_question"] == full
    refused = assessment.next(scope_areas=["Payroll"])
    assert refused["status"] == "SCOPE_NOT_RECOGNIZED" and refused["available_areas"] and not refused["next_question"]


@pytest.mark.parametrize("words,counted", [("Not known -- nobody tracks that", "unknown"), ("N/A -- out of scope", "not_applicable")])
def test_a_declined_question_is_not_saved_as_an_answer(assessment, words, counted):
    assessment.record(response_status="start", organization_name="Acme")
    assessment.record(answer_text="Not known")
    assessment.record(answer_text=words)
    assert words not in json.dumps(assessment.load().get("executive_summary") or {})
    state = assessment.load().get("assessment_interview_state") or assessment.load()["guided_interview_state"]
    steps = state.get("unknown_steps" if counted == "unknown" else "not_applicable_steps")
    steps = steps if steps is not None else state["not_known_steps"]
    assert len(steps) == (2 if counted == "unknown" else 1)


def test_an_answer_does_not_narrow_the_scope(assessment):
    area = {"finops": "Rate Optimization", "itsm_maturity": "Change", "c2m2": "Risk Management", "nist_csf": "Govern"}[assessment.name]
    assessment.record(response_status="start", organization_name="Acme")
    assessment.record(answer_text="Not known")
    assessment.record(answer_text="We review this every quarter with the steering group", scope_areas=[area])
    state = assessment.load().get("assessment_interview_state") or assessment.load()["guided_interview_state"]
    assert state["scope_areas"] == []


def test_finalizing_without_answers_says_so(assessment):
    assessment.record(response_status="start", organization_name="Acme")
    assert assessment.record(response_status="finalize")["status"] == "INSUFFICIENT_DATA"
    assert not list(assessment.output.glob("*.docx"))


def test_an_update_nothing_reads_is_refused(assessment):
    assessment.save()
    before = assessment.load()
    result = assessment.update("x", field_updates={"nonsense_field.x": "5"}, **NO_FILES)
    assert result["status"] != "SUCCESS"
    assert assessment.load() == before


@pytest.mark.parametrize("field", ["{0}", "{0}_preset", "{0}.preset", "weighting_profile"])
def test_weight_preset_under_any_name(assessment, field):
    assessment.save()
    key = WEIGHTS[assessment.name]
    assert assessment.update("x", field_updates={field.format(key): "Regulated Banking"}, **NO_FILES)["status"] == "SUCCESS"
    assert assessment.load()[key]["preset"] == "regulated_banking"


def test_unknown_weight_preset_is_refused(assessment):
    assessment.save()
    result = assessment.update("x", field_updates={f"{WEIGHTS[assessment.name]}.preset": "moon_base"}, **NO_FILES)
    assert result["status"] == "ERROR" and "regulated_banking" in json.dumps(result)


def test_ready_made_rating_and_comparison_views(assessment):
    from process_toolkit.assessment.baselines import compare_assessment_to_baseline, save_assessment_baseline

    assessment.save()
    rating = assessment.suggest()
    assert rating["comparison_table"].startswith("| Area |") and '"type": "gauge"' in rating["chart_block"]
    save_assessment_baseline(assessment.name, "Q1")
    compared = compare_assessment_to_baseline(assessment.name, "Q1")
    assert "Overall score" in compared["comparison_table"] and "```chart" in compared["comparison_chart"]


def test_report_deck_and_workbook_share_one_set_of_charts(assessment, monkeypatch, tmp_path):
    from process_toolkit.docgen.generation import create_standard_doc_from_file
    from process_toolkit.docgen.presentation import create_executive_deck

    if assessment.name == "finops":
        import process_toolkit.docgen.finops_charts as charts
        clear = charts.clear_finops_chart_cache
    elif assessment.name == "itsm_maturity":
        import process_toolkit.docgen.itsm_maturity_charts as charts
        clear = charts.clear_itsm_maturity_chart_cache
    else:
        import process_toolkit.cyber_maturity.charts as charts
        clear = charts.clear_cyber_chart_cache
    clear()
    made = []
    real = tempfile.mkdtemp
    monkeypatch.setattr(tempfile, "mkdtemp", lambda *a, **k: made.append(real(*a, **k)) or made[-1])
    assert "SUCCESS" in str(assessment.persist(assessment.example))
    assessment.export(output_path=str(tmp_path / "a.xlsx"))
    create_executive_deck("A", schema_type=assessment.name)
    assert "SUCCESS" in create_standard_doc_from_file("A", schema_type=assessment.name)
    chart_folders = [m for m in made if "chart" in os.path.basename(m)]
    assert len(chart_folders) == 1
    clear()
    assert not os.path.exists(chart_folders[0])


def test_itsm_save_reports_schema_problems_instead_of_crashing(isolated_output_dir):
    itsm = Assessment("itsm_maturity", isolated_output_dir)
    assert itsm.persist({**itsm.example, "practice_weights": "regulated_banking"}).startswith("ERROR")


def test_cyber_slides_carry_their_section_label():
    from process_toolkit.cyber_maturity.deck import _section_label

    assert _section_label("Phased Remediation Roadmap", "Domain") == "ROADMAP"
    assert _section_label("Function Evaluations", "Function") == "FUNCTION EVALUATIONS"
