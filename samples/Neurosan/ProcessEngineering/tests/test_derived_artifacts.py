"""A chat visual must not tell the user to go and run an export themselves."""

import os

import pytest
from process_toolkit import paths

import cli
from process_interface.docgen.project_plan_export import build_portfolio_backlog_project_plan
from process_interface.portfolio_backlog.portfolio_backlog import save_portfolio_backlog

PLAN = "portfolio_backlog_project_plan.xml"


def _save(title="Story"):
    priority = {"user_business_value": 5, "time_criticality": 3, "risk_reduction": 2}
    common = {"description": "d", "traces_to": ["REQ-1"], "priority_components": priority, "job_size": 3}
    result = save_portfolio_backlog({
        "name": "B", "summary": "s", "source_name": "x", "source_artifact": "design",
        "epics": [{"id": "EPIC-1", "title": "Epic", **common, "features": [{
            "id": "FEAT-1", "title": "Feature", **common, "stories": [
                {"id": "STORY-1", "title": title, "acceptance_criteria": ["works"], **common}]}]}],
    })
    assert result.startswith("SUCCESS")


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path / "output"))
    (tmp_path / "output").mkdir()
    return cli.build_web_app("process_architect", https=False).test_client()


def _names(client):
    resp = client.get("/artifacts/portfolio_backlog_project_plan")
    assert resp.status_code == 200
    return {task["name"] for task in resp.get_json()["data"]["tasks"]}


def _touch_later(filename, reference):
    later = os.stat(paths.output_path(reference)).st_mtime_ns + 10**9
    os.utime(paths.output_path(filename), ns=(later, later))


def test_gantt_and_pert_are_built_when_only_the_backlog_is_saved(client):
    _save()
    assert "Story" in _names(client)
    assert client.get("/artifacts/portfolio_backlog_pert_cpm/download").data.startswith(b"\x89PNG")
    assert client.get("/artifacts/portfolio_backlog_project_plan/download").status_code == 200


def test_still_404_without_a_backlog(client):
    assert client.get("/artifacts/portfolio_backlog_project_plan").status_code == 404


def test_an_auto_built_plan_follows_a_later_backlog_change(client):
    _save("Before")
    assert "Before" in _names(client)
    _save("After")
    _touch_later("portfolio_backlog.json", PLAN)
    assert "After" in _names(client)


def test_a_plan_the_user_exported_is_never_rebuilt(client):
    _save("Before")
    build_portfolio_backlog_project_plan(start_date="2027-03-01")
    _save("After")
    _touch_later("portfolio_backlog.json", PLAN)
    assert "Before" in _names(client)


def test_a_missing_pert_never_replaces_the_users_own_plan(client):
    _save()
    build_portfolio_backlog_project_plan(start_date="2027-03-01")
    os.remove(paths.output_path("portfolio_backlog_pert_cpm.png"))
    with open(paths.output_path(PLAN), "rb") as file:
        exported = file.read()

    assert client.get("/artifacts/portfolio_backlog_pert_cpm/download").status_code == 404
    with open(paths.output_path(PLAN), "rb") as file:
        assert file.read() == exported


def test_a_plan_stays_auto_built_when_its_pert_fails(client, monkeypatch):
    from process_toolkit.docgen import project_plan_export

    def _fail(*args, **kwargs):
        raise RuntimeError("no diagram")

    monkeypatch.setattr(project_plan_export, "generate_pert_cpm_diagram", _fail)
    _save("Before")
    assert client.get("/artifacts/portfolio_backlog_pert_cpm/download").status_code == 404
    _save("After")
    _touch_later("portfolio_backlog.json", PLAN)
    assert "After" in _names(client)
