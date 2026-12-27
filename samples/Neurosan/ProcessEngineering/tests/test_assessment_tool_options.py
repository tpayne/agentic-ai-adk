"""Options that models leave out, often as null, must not switch saving off; and the update pipelines match the create ones."""

import importlib
from pathlib import Path

import pytest

REGISTRIES = Path(__file__).resolve().parents[1] / "registries"


def _tool(module, prefix):
    return next(getattr(module, n) for n in dir(module) if n.startswith(prefix) and n.endswith("CodedTool"))


@pytest.mark.parametrize("name", ["finops", "itsm_maturity", "c2m2", "nist_csf"])
@pytest.mark.parametrize("given, expected", [({}, True), ({"persist": None, "regenerate_report": None, "regenerate_spreadsheet": None}, True),
                                             ({"persist": False, "regenerate_report": False, "regenerate_spreadsheet": False}, False)])
def test_null_means_the_default(monkeypatch, name, given, expected):
    for file, prefix, options in (("spreadsheet_tool", "Import", ["persist"]), ("etl_tool", "EtlMerge", ["persist"]),
                                  (f"{name}_json_tool", "Update", ["regenerate_report", "regenerate_spreadsheet"])):
        module, seen = importlib.import_module(f"coded_tools.{name}.{file}"), {}
        for attr in dir(module):
            if attr.startswith(("import_", "etl_merge_", "update_")) and callable(getattr(module, attr)):
                monkeypatch.setattr(module, attr, lambda *a, **k: seen.update(k) or {})
        _tool(module, prefix)().invoke({"update_request": "x", "extractions": [{}], **given}, {})
        assert {o: seen[o] for o in options} == dict.fromkeys(options, expected), file


def test_itsm_export_passes_the_areas_on(monkeypatch):
    module, seen = importlib.import_module("coded_tools.itsm_maturity.spreadsheet_tool"), {}
    monkeypatch.setattr(module, "export_itsm_maturity_spreadsheet", lambda **k: seen.update(k) or "ok")
    module.ExportItsmMaturitySpreadsheetCodedTool().invoke({"include_areas": ["Service Desk"]}, {})
    assert seen["include_areas"] == ["Service Desk"] and seen["exclude_areas"] is None


@pytest.mark.parametrize("name", ["finops", "itsm_maturity", "c2m2", "nist_csf"])
def test_update_pipelines_check_consistency_and_show_the_saved_ratings(name):
    text = (REGISTRIES / f"{name}_update.hocon").read_text(encoding="utf-8")
    assert text.count(f"validate_{name}_consistency") >= 3  # the prompt, the reviewer's tool list, and the tool itself
    assert "Show the ratings table and chart blocks step 6 returned as they are" in text
    assert "A verdict that was not saved is lost" in text
