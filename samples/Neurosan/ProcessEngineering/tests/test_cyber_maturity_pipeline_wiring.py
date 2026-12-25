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


def test_neurosan_cyber_what_if_null_booleans_and_hocon_parity(monkeypatch):
    from coded_tools.c2m2 import c2m2_json_tool, etl_tool as c2_etl, simulation_tool as c2_sim, spreadsheet_tool as c2_xls
    from coded_tools.nist_csf import etl_tool as csf_etl, nist_csf_json_tool, simulation_tool as csf_sim, spreadsheet_tool as csf_xls

    # 1. What-if simulation assumption forwarding (mirroring ADK test)
    sent_c2 = []
    monkeypatch.setattr(c2_sim, "simulate_c2m2_impact", lambda data=None, assumptions=None: sent_c2.append(assumptions) or {"status": "SUCCESS"})
    c2_sim.SimulateC2m2CodedTool().invoke({"target_mfa_coverage_pct": 98, "target_mttd_hours": None}, {})
    assert sent_c2[0] == {"target_mfa_coverage_pct": 98}

    sent_csf = []
    monkeypatch.setattr(csf_sim, "simulate_nist_csf_impact", lambda data=None, assumptions=None: sent_csf.append(assumptions) or {"status": "SUCCESS"})
    csf_sim.SimulateNistCsfCodedTool().invoke({"target_critical_vuln_patch_sla_pct": 95, "target_mttr_hours": None}, {})
    assert sent_csf[0] == {"target_critical_vuln_patch_sla_pct": 95}

    # 2. JSON null boolean args must preserve True defaults (never silently flip to False)
    seen = {}
    monkeypatch.setattr(c2_xls, "import_c2m2_spreadsheet", lambda **kw: seen.update(c2_imp=kw) or {"status": "SUCCESS"})
    c2_xls.ImportC2m2SpreadsheetCodedTool().invoke({"file_path": "a.xlsx", "persist": None, "seed_from_baseline": None}, {})
    assert seen["c2_imp"]["persist"] is True and seen["c2_imp"]["seed_from_baseline"] is True

    monkeypatch.setattr(csf_xls, "import_nist_csf_spreadsheet", lambda **kw: seen.update(csf_imp=kw) or {"status": "SUCCESS"})
    csf_xls.ImportNistCsfSpreadsheetCodedTool().invoke({"file_path": "b.xlsx", "persist": None, "seed_from_baseline": None}, {})
    assert seen["csf_imp"]["persist"] is True and seen["csf_imp"]["seed_from_baseline"] is True

    monkeypatch.setattr(c2m2_json_tool, "update_c2m2_assessment", lambda **kw: seen.update(c2_upd=kw) or {"status": "SUCCESS"})
    c2m2_json_tool.UpdateC2m2AssessmentCodedTool().invoke(
        {"update_request": "test", "regenerate_report": None, "regenerate_deck": None, "regenerate_spreadsheet": None},
        {},
    )
    assert all(seen["c2_upd"][k] is True for k in ("regenerate_report", "regenerate_deck", "regenerate_spreadsheet"))

    monkeypatch.setattr(nist_csf_json_tool, "update_nist_csf_assessment", lambda **kw: seen.update(csf_upd=kw) or {"status": "SUCCESS"})
    nist_csf_json_tool.UpdateNistCsfAssessmentCodedTool().invoke(
        {"update_request": "test", "regenerate_report": None, "regenerate_deck": None, "regenerate_spreadsheet": None},
        {},
    )
    assert all(seen["csf_upd"][k] is True for k in ("regenerate_report", "regenerate_deck", "regenerate_spreadsheet"))

    monkeypatch.setattr(c2_etl, "etl_merge_c2m2_extractions", lambda **kw: seen.update(c2_etl=kw) or {"status": "SUCCESS"})
    c2_etl.EtlMergeC2m2ExtractionsCodedTool().invoke({"extractions": [], "persist": None}, {})
    assert seen["c2_etl"]["persist"] is True

    monkeypatch.setattr(csf_etl, "etl_merge_nist_csf_extractions", lambda **kw: seen.update(csf_etl=kw) or {"status": "SUCCESS"})
    csf_etl.EtlMergeNistCsfExtractionsCodedTool().invoke({"extractions": [], "persist": None}, {})
    assert seen["csf_etl"]["persist"] is True

    # 3. HOCON parity checks: load_requirements_summary, import_*_spreadsheet schema, c2m2_update practice_responses
    registries = NS_ROOT / "registries"
    for reg_name in ("c2m2.hocon", "nist_csf.hocon"):
        parsed = ConfigFactory.parse_string((registries / reg_name).read_text(encoding="utf-8"), basedir=str(NS_ROOT))
        analysis_agent = next(t for t in parsed["tools"] if t["name"].endswith("_Analysis_Agent"))
        assert "load_requirements_summary" in analysis_agent["tools"]

    for reg_name in ("c2m2_consultant.hocon", "nist_csf_consultant.hocon", "c2m2_import.hocon", "nist_csf_import.hocon"):
        parsed = ConfigFactory.parse_string((registries / reg_name).read_text(encoding="utf-8"), basedir=str(NS_ROOT))
        imp_tool = next(t for t in parsed["tools"] if t["name"].startswith("import_") and t["name"].endswith("_spreadsheet"))
        props = imp_tool["function"]["parameters"]["properties"]
        assert {"file_path", "persist", "seed_from_baseline"} <= set(props)
        assert imp_tool["function"]["parameters"]["required"] == ["file_path"]

    c2_upd_parsed = ConfigFactory.parse_string((registries / "c2m2_update.hocon").read_text(encoding="utf-8"), basedir=str(NS_ROOT))
    c2_agent = next(t for t in c2_upd_parsed["tools"] if t["name"] == "C2M2_Agent")
    assert "practice_responses" in c2_agent["instructions"] and "ASSET-1a" in c2_agent["instructions"]

    # Import HOCONs run chunk extractor for every chunk (not only chunk_count > 1), and consultant HOCONs relay warnings
    for reg_name in ("c2m2_import.hocon", "nist_csf_import.hocon"):
        txt = (registries / reg_name).read_text(encoding="utf-8")
        assert "For every chunk in chunks" in txt and "chunk_count > 1" not in txt
    for reg_name, key in (("c2m2_consultant.hocon", "practice_responses"), ("nist_csf_consultant.hocon", "subcategory_responses")):
        txt = (registries / reg_name).read_text(encoding="utf-8")
        assert key in txt and "warnings" in txt


def test_nist_csf_agents_know_the_subcategory_self_evaluation():
    registries = Path(__file__).resolve().parents[1] / "registries"
    for name in ("nist_csf", "nist_csf_update", "nist_csf_chunk_extractor"):
        text = (registries / f"{name}.hocon").read_text(encoding="utf-8")
        assert "`subcategory_responses`" in text and "GV.OC-01" in text
    text = (registries / "nist_csf_consultant.hocon").read_text(encoding="utf-8")
    assert "SUBCATEGORY SELF-EVALUATION" in text and "NIST sets no rule" in text
