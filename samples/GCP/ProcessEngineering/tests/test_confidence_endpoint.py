"""GET /artifacts/<name>/confidence: the confidence report of a saved assessment."""

import shutil
from pathlib import Path

import pytest
from process_toolkit import paths

from process_agents.common import agent

EXAMPLES = Path(__file__).resolve().parents[4] / "samples/GCP/ProcessEngineering/examples"
SAVED = {
    "finops": "FinOps/finops_data.json",
    "itsm_maturity": "ITSM_Maturity/itsm_maturity_data.json",
    "c2m2": "C2M2/c2m2_data.json",
    "nist_csf": "NIST_CSF/nist_csf_data.json",
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    return agent.build_web_app(https=False).test_client()


@pytest.mark.parametrize("name", SAVED)
def test_a_saved_assessment_returns_its_report(client, tmp_path, name):
    assert client.get(f"/artifacts/{name}/confidence").status_code == 404
    source = EXAMPLES / SAVED[name]
    shutil.copy2(source, tmp_path / source.name)
    response = client.get(f"/artifacts/{name}/confidence")
    assert response.status_code == 200
    body = response.get_json()
    assert (body["status"], body["name"]) == ("ok", name)
    report = body["confidence"]
    assert report["schema_type"] == name and report["assumptions"]
    assert 0 < report["current_confidence"]["pct"] <= report["projected_confidence"]["pct"] <= 100


def test_other_artifacts_are_refused(client):
    assert client.get("/artifacts/process/confidence").status_code == 400


def test_a_damaged_file_gives_a_json_error(client, tmp_path):
    (tmp_path / "finops_data.json").write_text("{corrupted", encoding="utf-8")
    response = client.get("/artifacts/finops/confidence")
    assert response.status_code == 500
    assert response.get_json()["error"]
