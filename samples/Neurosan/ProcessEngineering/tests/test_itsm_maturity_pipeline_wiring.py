"""Wiring & HOCON validation tests for the Neuro-SAN Vendor-Neutral ITSM Maturity pipeline."""

from pathlib import Path
from pyhocon import ConfigFactory

REPO_ROOT = Path(__file__).resolve().parents[4]
NS_ROOT = REPO_ROOT / "samples" / "Neurosan" / "ProcessEngineering"

EXPECTED_REGISTRIES = [
    "itsm_maturity.hocon",
    "itsm_maturity_update.hocon",
    "itsm_maturity_import.hocon",
    "itsm_maturity_chunk_extractor.hocon",
    "itsm_maturity_consultant.hocon",
    "itsm_maturity_reviewer.hocon",
    "itsm_maturity_simulation_query.hocon",
]


def test_neurosan_itsm_maturity_hocon_registries_parse_and_enabled():
    manifest = ConfigFactory.parse_string(
        (NS_ROOT / "registries" / "manifest.hocon").read_text(encoding="utf-8"),
        basedir=str(NS_ROOT),
    )
    for reg in EXPECTED_REGISTRIES:
        assert manifest.get(f'"{reg}"') is True, f"{reg} must be enabled in manifest.hocon"
        reg_path = NS_ROOT / "registries" / reg
        assert reg_path.is_file(), f"Missing registry {reg_path}"
        parsed = ConfigFactory.parse_string(reg_path.read_text(encoding="utf-8"), basedir=str(NS_ROOT))
        assert parsed.get("tools"), f"{reg} has no tools"


def test_neurosan_process_architect_and_cli_wire_itsm_maturity():
    pa = ConfigFactory.parse_file(str(NS_ROOT / "registries" / "process_architect.hocon"))
    root_tools = pa["tools"][0]["tools"]
    for net in (
        "/itsm_maturity",
        "/itsm_maturity_update",
        "/itsm_maturity_import",
        "/itsm_maturity_consultant",
        "/itsm_maturity_reviewer",
        "/itsm_maturity_simulation_query",
    ):
        assert net in root_tools, f"{net} missing from process_architect.hocon tools"

    cli_src = (NS_ROOT / "cli.py").read_text(encoding="utf-8")
    assert '"itsm_maturity": "itsm_maturity_data.json"' in cli_src


def test_neurosan_itsm_maturity_coded_tools_no_direct_process_toolkit_imports():
    coded_root = NS_ROOT / "coded_tools"
    for pkg in (
        "itsm_maturity",
        "itsm_maturity_update",
        "itsm_maturity_import",
        "itsm_maturity_consultant",
        "itsm_maturity_reviewer",
        "itsm_maturity_simulation_query",
    ):
        pkg_dir = coded_root / pkg
        assert pkg_dir.is_dir(), f"Missing coded_tools/{pkg}"
        for py_file in pkg_dir.glob("*.py"):
            src = py_file.read_text(encoding="utf-8")
            assert "import process_toolkit" not in src and "from process_toolkit" not in src, (
                f"{py_file} must import via process_interface, not process_toolkit directly"
            )


def test_neurosan_itsm_consultant_practical_interview_and_objective_rating():
    text = (NS_ROOT / "registries" / "itsm_maturity_consultant.hocon").read_text(encoding="utf-8")
    assert '"suggest_itsm_maturity_rating"' in text
    assert "itsm_maturity_json_tool.SuggestItsmMaturityRatingCodedTool" in text
    assert "PRACTICAL CLIENT INTERVIEW PREP" in text

    from coded_tools.itsm_maturity_consultant.itsm_maturity_json_tool import (
        SuggestItsmMaturityRatingCodedTool,
    )
    res = SuggestItsmMaturityRatingCodedTool().invoke(
        {"interview_notes": "Weekly manual CAB for all changes, CMDB is outdated in spreadsheets, SLA is 93%."},
        {},
    )
    assert res["has_data"] is True
    assert res["overall_suggested_rating"] in ("Initial", "Developing")
    assert len(res["unassessed_areas"]) > 0


def test_itsm_maturity_what_if_and_baselines_are_wired(monkeypatch):
    import importlib

    from pyhocon import ConfigFactory

    registries = Path(__file__).resolve().parents[1] / "registries"
    monkeypatch.chdir(registries.parent)
    consultant = ConfigFactory.parse_file(str(registries / "itsm_maturity_consultant.hocon"))
    tools = {t["name"]: t for t in consultant["tools"]}
    front_man = consultant["tools"][0]
    baselines = importlib.import_module("coded_tools.itsm_maturity_consultant.assessment_baseline_tool")
    for name in ("save_itsm_maturity_baseline", "list_itsm_maturity_baselines", "compare_itsm_maturity_to_baseline"):
        assert name in front_man["tools"] and name in front_man["instructions"]
        assert getattr(baselines, tools[name]["class"].rsplit(".", 1)[1]).SCHEMA_TYPE == "itsm_maturity"

    # Every percentage offered to the model is one the coded tool passes on.
    module = importlib.import_module("coded_tools.itsm_maturity.simulation_tool")
    query = ConfigFactory.parse_file(str(registries / "itsm_maturity_simulation_query.hocon"))
    simulate = next(t for t in query["tools"] if t["name"].startswith("simulate_"))
    assert set(simulate["function"]["parameters"]["properties"]) == set(module._ASSUMPTION_ARGS)
    sent = []
    monkeypatch.setattr(module, "simulate_itsm_maturity_impact", lambda assumptions: sent.append(assumptions) or {})
    tool = next(v for v in vars(module).values() if isinstance(v, type) and v.__module__ == module.__name__)
    tool().invoke({"target_self_service_deflection_pct": 90, "other": 1}, {})
    assert sent == [{"target_self_service_deflection_pct": 90}]
