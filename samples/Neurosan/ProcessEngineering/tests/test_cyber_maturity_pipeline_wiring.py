"""Wiring & HOCON validation tests for Neuro-SAN C2M2 v2.1 and NIST CSF 2.0 pipelines."""

import importlib
from pathlib import Path
from pyhocon import ConfigFactory

REPO_ROOT = Path(__file__).resolve().parents[4]
NS_ROOT = REPO_ROOT / "samples" / "Neurosan" / "ProcessEngineering"

EXPECTED_REGISTRIES = [
    "c2m2.hocon",
    "c2m2_update.hocon",
    "c2m2_import.hocon",
    "c2m2_chunk_extractor.hocon",
    "c2m2_consultant.hocon",
    "c2m2_reviewer.hocon",
    "c2m2_simulation_query.hocon",
    "nist_csf.hocon",
    "nist_csf_update.hocon",
    "nist_csf_import.hocon",
    "nist_csf_chunk_extractor.hocon",
    "nist_csf_consultant.hocon",
    "nist_csf_reviewer.hocon",
    "nist_csf_simulation_query.hocon",
]


def test_neurosan_cyber_hocon_registries_parse_and_enabled():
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


def test_neurosan_process_architect_and_cli_wire_c2m2_and_nist_csf():
    pa = ConfigFactory.parse_file(str(NS_ROOT / "registries" / "process_architect.hocon"))
    root_tools = pa["tools"][0]["tools"]
    for net in (
        "/c2m2",
        "/c2m2_update",
        "/c2m2_import",
        "/c2m2_consultant",
        "/c2m2_reviewer",
        "/c2m2_simulation_query",
        "/nist_csf",
        "/nist_csf_update",
        "/nist_csf_import",
        "/nist_csf_consultant",
        "/nist_csf_reviewer",
        "/nist_csf_simulation_query",
    ):
        assert net in root_tools, f"{net} missing from process_architect.hocon tools"

    cli_src = (NS_ROOT / "cli.py").read_text(encoding="utf-8")
    assert '"c2m2": "c2m2_data.json"' in cli_src
    assert '"nist_csf": "nist_csf_data.json"' in cli_src


def test_neurosan_cyber_coded_tools_no_direct_process_toolkit_imports():
    coded_root = NS_ROOT / "coded_tools"
    for pkg in (
        "c2m2",
        "c2m2_update",
        "c2m2_import",
        "c2m2_consultant",
        "c2m2_reviewer",
        "c2m2_simulation_query",
        "nist_csf",
        "nist_csf_update",
        "nist_csf_import",
        "nist_csf_consultant",
        "nist_csf_reviewer",
        "nist_csf_simulation_query",
    ):
        pkg_dir = coded_root / pkg
        assert pkg_dir.is_dir(), f"Missing coded_tools/{pkg}"
        for py_file in pkg_dir.glob("*.py"):
            src = py_file.read_text(encoding="utf-8")
            assert "import process_toolkit" not in src and "from process_toolkit" not in src, (
                f"{py_file} must import via process_interface, not process_toolkit directly"
            )


def test_neurosan_cyber_consultant_objective_rating_and_baselines(monkeypatch):
    from coded_tools.c2m2_consultant.c2m2_json_tool import SuggestC2m2RatingCodedTool
    from coded_tools.nist_csf_consultant.nist_csf_json_tool import SuggestNistCsfRatingCodedTool

    c_res = SuggestC2m2RatingCodedTool().invoke(
        {"interview_notes": "Critical patch SLA is 52%, MFA coverage is 70%, PAM is 55%, MTTD is 28 hours."},
        {},
    )
    assert c_res["status"] == "SUCCESS"
    assert 0.0 <= c_res["overall_suggested_score"] <= 3.0

    n_res = SuggestNistCsfRatingCodedTool().invoke(
        {"interview_notes": "Critical patch SLA is 60%, MFA coverage is 82%, backup restore success is 75%."},
        {},
    )
    assert n_res["status"] == "SUCCESS"
    assert 1.0 <= n_res["overall_suggested_score"] <= 4.0

    registries = NS_ROOT / "registries"
    monkeypatch.chdir(NS_ROOT)
    for schema_type, cons_hocon, pkg in (
        ("c2m2", "c2m2_consultant.hocon", "coded_tools.c2m2_consultant.assessment_baseline_tool"),
        ("nist_csf", "nist_csf_consultant.hocon", "coded_tools.nist_csf_consultant.assessment_baseline_tool"),
    ):
        consultant = ConfigFactory.parse_file(str(registries / cons_hocon))
        tools = {t["name"]: t for t in consultant["tools"]}
        front_man = consultant["tools"][0]
        baselines = importlib.import_module(pkg)
        for name in (f"save_{schema_type}_baseline", f"list_{schema_type}_baselines", f"compare_{schema_type}_to_baseline"):
            assert name in front_man["tools"] and name in front_man["instructions"]
            assert getattr(baselines, tools[name]["class"].rsplit(".", 1)[1]).SCHEMA_TYPE == schema_type
