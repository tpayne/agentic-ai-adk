"""An ITSM import agent saved a version it had typed itself, which skipped every check of the merge."""

import importlib

import pytest


@pytest.mark.parametrize("name, cls", [("finops", "Finops"), ("itsm_maturity", "ItsmMaturity"), ("c2m2", "C2m2"), ("nist_csf", "NistCsf")])
def test_an_import_agents_own_version_is_refused(name, cls, tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    tool = getattr(importlib.import_module(f"coded_tools.{name}_import.{name}_json_tool"), f"PersistFinal{cls}JsonCodedTool")()
    assert "only restores" in tool.invoke({"json_content": {"document_metadata": {"organization_name": "Apex"}}}, {})
    assert not (tmp_path / f"{name}_data.json").exists()
