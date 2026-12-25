#!/usr/bin/env python3
"""Deterministic, zero-LLM artifact regenerator from saved master JSON files.

Regenerates Word reports (.docx), PowerPoint executive decks (.pptx), and/or
FinOps Excel workbooks (.xlsx) directly via ``process_toolkit`` without invoking
any LLM or requiring API keys.

Examples:
    # Regenerate Word, PowerPoint, and Excel from a FinOps JSON into ./out_finops
    uv run --project shared/process_toolkit python scripts/regenerate_artifacts.py \\
        --input samples/GCP/ProcessEngineering/examples/FinOps/finops_data.json \\
        --output-dir out_finops

    # Regenerate ONLY the PowerPoint deck for an arbitrary JSON file
    uv run --project shared/process_toolkit python scripts/regenerate_artifacts.py \\
        --input path/to/process_data.json --format pptx --output-dir out_deck

    # Refresh all committed FinOps example artifacts in-place (DOCX, PPTX, 4x XLSX,
    # and the synced copy under examples/ExecutiveDecks/)
    uv run --project shared/process_toolkit python scripts/regenerate_artifacts.py \\
        --finops-examples
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from process_toolkit import paths
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import (
    SUPPORTED_DECK_SCHEMA_TYPES,
    create_executive_deck,
)
from process_toolkit.finops.spreadsheet import export_finops_assessment_spreadsheet
from process_toolkit.finops.validation import FinOpsMissingCriticalDataError
from process_toolkit.itsm_maturity.spreadsheet import export_itsm_maturity_spreadsheet
from process_toolkit.itsm_maturity.validation import ItsmMaturityMissingCriticalDataError
from process_toolkit.c2m2.spreadsheet import export_c2m2_spreadsheet
from process_toolkit.c2m2.validation import C2M2MissingCriticalDataError
from process_toolkit.nist_csf.spreadsheet import export_nist_csf_spreadsheet
from process_toolkit.nist_csf.validation import NistCsfMissingCriticalDataError

REPO_ROOT = Path(__file__).resolve().parent.parent

# Canonical master JSON filenames expected by process_toolkit dispatchers.
SCHEMA_MASTER_FILENAMES: Dict[str, str] = {
    "finops": "finops_data.json",
    "itsm_maturity": "itsm_maturity_data.json",
    "c2m2": "c2m2_data.json",
    "nist_csf": "nist_csf_data.json",
    "design": "design_data.json",
    "enterprise_architecture": "ea_data.json",
    "ea": "ea_data.json",
    "itsm": "itsm_data.json",
    "process": "process_data.json",
    "requirements": "requirements_summary.json",
    "proposal_response": "proposal_response.json",
    "test_specification": "test_specification.json",
}

FILENAME_TO_SCHEMA: Dict[str, str] = {
    "c2m2_data.json": "c2m2",
    "nist_csf_data.json": "nist_csf",
    "itsm_maturity_data.json": "itsm_maturity",
    "finops_data.json": "finops",
    "design_data.json": "design",
    "ea_data.json": "enterprise_architecture",
    "togaf_data.json": "enterprise_architecture",
    "itsm_data.json": "itsm",
    "process_data.json": "process",
    "requirements_summary.json": "requirements",
    "proposal_response.json": "proposal_response",
    "test_specification.json": "test_specification",
}

VALID_FORMATS = ("docx", "pptx", "xlsx")


def _resolve_path(raw: str) -> Path:
    """Resolves a CLI path relative to CWD first, falling back to REPO_ROOT.

    This lets users invoke the script via ``uv run --project shared/process_toolkit``
    from the repository root with repo-root-relative paths like ``samples/GCP/...``.
    """
    p = Path(raw)
    if p.is_absolute() or p.exists():
        return p.resolve()
    repo_candidate = REPO_ROOT / p
    if repo_candidate.exists():
        return repo_candidate.resolve()
    return (Path.cwd() / p).resolve()


def _resolve_output_dir(raw: Optional[str], fallback: Path) -> Path:
    if not raw:
        return fallback
    p = Path(raw)
    if p.is_absolute():
        return p
    # If invoked from shared/process_toolkit, prefer REPO_ROOT when the parent
    # exists there (or when CWD is shared/process_toolkit).
    if Path.cwd().resolve() == (REPO_ROOT / "shared" / "process_toolkit").resolve():
        return (REPO_ROOT / p).resolve()
    return p.resolve()


def _infer_schema_from_payload(data: dict) -> Optional[str]:
    if not isinstance(data, dict):
        return None
    if data.get("assessment_type") == "c2m2" or "c2m2_domains" in data:
        return "c2m2"
    if data.get("assessment_type") == "nist_csf" or "csf_functions" in data:
        return "nist_csf"
    if data.get("assessment_type") == "itsm_maturity" or "service_management_domains" in data:
        return "itsm_maturity"
    if any(k in data for k in ("domains", "five_lens_assessment", "capability_weights", "actionable_recommendations")):
        return "finops"
    if any(k in data for k in ("itsm_practices", "service_catalog", "cmdb_configuration")):
        return "itsm"
    if any(k in data for k in ("architecture_vision", "business_architecture", "data_architecture", "technology_architecture")):
        return "enterprise_architecture"
    if any(k in data for k in ("proposal_sections", "compliance_matrix", "commercial_pricing")):
        return "proposal_response"
    if any(k in data for k in ("test_cases", "test_suites", "test_environment")):
        return "test_specification"
    if any(k in data for k in ("functional_requirements", "non_functional_requirements")) and "steps" not in data:
        return "requirements"
    if any(k in data for k in ("components", "architecture_overview", "system_context", "deployment_architecture")):
        return "design"
    if "steps" in data or "swimlanes" in data or "process_steps" in data:
        return "process"
    return None


def _locate_json_and_schema(input_path: Path, explicit_schema: Optional[str]) -> Tuple[Path, str]:
    if input_path.is_dir():
        if explicit_schema:
            canon = SCHEMA_MASTER_FILENAMES.get(explicit_schema)
            if not canon:
                raise ValueError(f"Unsupported schema '{explicit_schema}'.")
            candidate = input_path / canon
            if not candidate.is_file():
                raise FileNotFoundError(f"Expected {candidate} in {input_path}")
            return candidate, explicit_schema
        for fname, schema in FILENAME_TO_SCHEMA.items():
            candidate = input_path / fname
            if candidate.is_file():
                return candidate, schema
        raise FileNotFoundError(
            f"No recognized master JSON file found in {input_path}. "
            f"Expected one of: {', '.join(FILENAME_TO_SCHEMA)}"
        )

    if not input_path.is_file():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    schema = explicit_schema or FILENAME_TO_SCHEMA.get(input_path.name)
    if not schema:
        with input_path.open("r", encoding="utf-8") as f:
            payload = json.load(f)
        schema = _infer_schema_from_payload(payload)
    if not schema:
        raise ValueError(
            f"Could not auto-detect schema for {input_path.name}. "
            f"Pass --schema explicitly ({', '.join(sorted(SCHEMA_MASTER_FILENAMES))})."
        )
    return input_path, schema


def _infer_display_name(data: dict, schema: str) -> str:
    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}
    for key in ("organization_name", "process_name", "system_name", "title", "project_name", "name"):
        val = meta.get(key) or data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return schema.replace("_", " ").title()


def _parse_formats(raw_formats: Iterable[str]) -> List[str]:
    selected: List[str] = []
    for item in raw_formats:
        for part in item.split(","):
            fmt = part.strip().lower()
            if not fmt:
                continue
            if fmt == "all":
                return list(VALID_FORMATS)
            if fmt not in VALID_FORMATS:
                raise ValueError(f"Unknown format '{fmt}'. Choose from: all, {', '.join(VALID_FORMATS)}")
            if fmt not in selected:
                selected.append(fmt)
    return selected or list(VALID_FORMATS)


def _stage_and_generate(
    json_path: Path,
    schema: str,
    formats: List[str],
    output_dir: Path,
    process_name: Optional[str] = None,
    design_variant: Optional[str] = None,
    ea_variant: Optional[str] = None,
) -> List[Path]:
    with json_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    resolved_name = process_name or _infer_display_name(data, schema)
    master_filename = SCHEMA_MASTER_FILENAMES.get(schema, json_path.name)
    output_dir.mkdir(parents=True, exist_ok=True)

    produced: List[Path] = []
    original_output_dir = paths.OUTPUT_DIR

    with tempfile.TemporaryDirectory(prefix="regen_artifacts_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        staged_json = tmp_path / master_filename
        shutil.copy2(json_path, staged_json)

        # Copy sibling subprocess_*.json files if regenerating a process doc.
        if schema == "process":
            for sub in json_path.parent.glob("subprocess_*.json"):
                shutil.copy2(sub, tmp_path / sub.name)

        paths.OUTPUT_DIR = str(tmp_path)
        try:
            if "docx" in formats:
                doc_res = create_standard_doc_from_file(
                    process_name=resolved_name,
                    schema_type=schema,
                    design_variant=design_variant,
                    ea_variant=ea_variant,
                )
                if isinstance(doc_res, str) and doc_res.startswith("ERROR:"):
                    raise RuntimeError(doc_res)
                for docx_file in sorted(tmp_path.glob("*.docx")):
                    dest = output_dir / docx_file.name
                    shutil.copy2(docx_file, dest)
                    produced.append(dest)

            if "pptx" in formats:
                if schema in SUPPORTED_DECK_SCHEMA_TYPES:
                    try:
                        deck_path = create_executive_deck(process_name=resolved_name, schema_type=schema)
                    except (FinOpsMissingCriticalDataError, ItsmMaturityMissingCriticalDataError, C2M2MissingCriticalDataError, NistCsfMissingCriticalDataError) as e:
                        raise RuntimeError(f"ERROR: {e}") from e
                    if deck_path and os.path.isfile(deck_path):
                        dest = output_dir / Path(deck_path).name
                        shutil.copy2(deck_path, dest)
                        produced.append(dest)
                else:
                    print(
                        f"Skipping pptx: schema '{schema}' does not have an executive deck generator.",
                        file=sys.stderr,
                    )

            if "xlsx" in formats:
                if schema == "finops":
                    try:
                        xlsx_path = export_finops_assessment_spreadsheet(
                            output_path=str(tmp_path / "finops_assessment_populated.xlsx"),
                            data=data,
                        )
                    except FinOpsMissingCriticalDataError as e:
                        raise RuntimeError(f"ERROR: {e}") from e
                    dest = output_dir / Path(xlsx_path).name
                    shutil.copy2(xlsx_path, dest)
                    produced.append(dest)
                elif schema == "itsm_maturity":
                    try:
                        xlsx_path = export_itsm_maturity_spreadsheet(
                            output_path=str(tmp_path / "itsm_maturity_populated.xlsx"),
                            data=data,
                        )
                    except ItsmMaturityMissingCriticalDataError as e:
                        raise RuntimeError(f"ERROR: {e}") from e
                    dest = output_dir / Path(xlsx_path).name
                    shutil.copy2(xlsx_path, dest)
                    produced.append(dest)
                elif schema == "c2m2":
                    try:
                        xlsx_res = export_c2m2_spreadsheet(
                            output_path=str(tmp_path / "c2m2_populated.xlsx"),
                            data=data,
                        )
                    except C2M2MissingCriticalDataError as e:
                        raise RuntimeError(f"ERROR: {e}") from e
                    xlsx_path = xlsx_res["file_path"] if isinstance(xlsx_res, dict) else xlsx_res
                    dest = output_dir / Path(xlsx_path).name
                    shutil.copy2(xlsx_path, dest)
                    produced.append(dest)
                elif schema == "nist_csf":
                    try:
                        xlsx_res = export_nist_csf_spreadsheet(
                            output_path=str(tmp_path / "nist_csf_populated.xlsx"),
                            data=data,
                        )
                    except NistCsfMissingCriticalDataError as e:
                        raise RuntimeError(f"ERROR: {e}") from e
                    xlsx_path = xlsx_res["file_path"] if isinstance(xlsx_res, dict) else xlsx_res
                    dest = output_dir / Path(xlsx_path).name
                    shutil.copy2(xlsx_path, dest)
                    produced.append(dest)
                elif len(formats) == 1:
                    print(
                        f"Skipping xlsx: Excel export is currently only supported for 'finops', 'itsm_maturity', 'c2m2', and 'nist_csf' (got '{schema}').",
                        file=sys.stderr,
                    )
        finally:
            paths.OUTPUT_DIR = original_output_dir

    return produced


def regenerate_finops_examples() -> List[Path]:
    """Regenerates all canonical committed FinOps example artifacts in-place."""
    finops_dir = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "FinOps"
    exec_decks_dir = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "ExecutiveDecks"
    json_path = finops_dir / "finops_data.json"
    if not json_path.is_file():
        raise FileNotFoundError(f"Canonical FinOps JSON not found: {json_path}")

    with json_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    produced: List[Path] = []
    original_output_dir = paths.OUTPUT_DIR

    with tempfile.TemporaryDirectory(prefix="regen_finops_examples_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        shutil.copy2(json_path, tmp_path / "finops_data.json")
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            # 1. Word assessment report
            doc_res = create_standard_doc_from_file(process_name="FinOps", schema_type="finops")
            if isinstance(doc_res, str) and doc_res.startswith("ERROR:"):
                raise RuntimeError(doc_res)
            docx_matches = sorted(tmp_path.glob("*.docx"))
            if not docx_matches:
                raise RuntimeError("FinOps Word report generation produced no .docx output.")
            report_dest = finops_dir / "finops_assessment_report.docx"
            shutil.copy2(docx_matches[0], report_dest)
            produced.append(report_dest)

            # 2. PowerPoint executive deck (both examples/FinOps and examples/ExecutiveDecks)
            deck_path = create_executive_deck(process_name="FinOps", schema_type="finops")
            if not deck_path or not os.path.isfile(deck_path):
                raise RuntimeError("FinOps PowerPoint generation produced no .pptx output.")
            for dest in (
                finops_dir / "finops_assessment_executive_deck.pptx",
                exec_decks_dir / "finops_assessment_executive_deck.pptx",
            ):
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(deck_path, dest)
                produced.append(dest)

            # 3. Blank Excel questionnaire
            blank_tmp = export_finops_assessment_spreadsheet(
                output_path=str(tmp_path / "blank.xlsx"),
                blank_template=True,
            )
            blank_dest = finops_dir / "finops_assessment_questionnaire.xlsx"
            shutil.copy2(blank_tmp, blank_dest)
            produced.append(blank_dest)

            # 4. Populated Excel example workbook
            pop_tmp = export_finops_assessment_spreadsheet(
                output_path=str(tmp_path / "populated.xlsx"),
                data=data,
            )
            pop_dest = finops_dir / "finops_assessment_example_populated.xlsx"
            shutil.copy2(pop_tmp, pop_dest)
            produced.append(pop_dest)
        finally:
            paths.OUTPUT_DIR = original_output_dir

    return produced


def regenerate_itsm_maturity_examples() -> List[Path]:
    """Regenerates all canonical committed Vendor-Neutral ITSM Maturity example artifacts in-place."""
    itsm_dir = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "ITSM_Maturity"
    exec_decks_dir = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "ExecutiveDecks"
    json_path = itsm_dir / "itsm_maturity_data.json"
    if not json_path.is_file():
        raise FileNotFoundError(f"Canonical ITSM Maturity JSON not found: {json_path}")

    with json_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    produced: List[Path] = []
    original_output_dir = paths.OUTPUT_DIR

    with tempfile.TemporaryDirectory(prefix="regen_itsm_maturity_examples_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        shutil.copy2(json_path, tmp_path / "itsm_maturity_data.json")
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            # 1. Word assessment report
            doc_res = create_standard_doc_from_file(process_name="ITSM Maturity", schema_type="itsm_maturity")
            if isinstance(doc_res, str) and doc_res.startswith("ERROR:"):
                raise RuntimeError(doc_res)
            docx_matches = sorted(tmp_path.glob("*.docx"))
            if not docx_matches:
                raise RuntimeError("ITSM Maturity Word report generation produced no .docx output.")
            report_dest = itsm_dir / "itsm_maturity_assessment_report.docx"
            shutil.copy2(docx_matches[0], report_dest)
            produced.append(report_dest)

            # 2. PowerPoint executive deck (both examples/ITSM_Maturity and examples/ExecutiveDecks)
            deck_path = create_executive_deck(process_name="ITSM Maturity", schema_type="itsm_maturity")
            if not deck_path or not os.path.isfile(deck_path):
                raise RuntimeError("ITSM Maturity PowerPoint generation produced no .pptx output.")
            for dest in (
                itsm_dir / "itsm_maturity_assessment_executive_deck.pptx",
                exec_decks_dir / "itsm_maturity_assessment_executive_deck.pptx",
            ):
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(deck_path, dest)
                produced.append(dest)

            # 3. Blank Excel questionnaire
            blank_tmp = export_itsm_maturity_spreadsheet(
                output_path=str(tmp_path / "blank.xlsx"),
                blank_template=True,
            )
            blank_dest = itsm_dir / "itsm_maturity_questionnaire.xlsx"
            shutil.copy2(blank_tmp, blank_dest)
            produced.append(blank_dest)

            # 4. Populated Excel example workbook
            pop_tmp = export_itsm_maturity_spreadsheet(
                output_path=str(tmp_path / "populated.xlsx"),
                data=data,
            )
            pop_dest = itsm_dir / "itsm_maturity_example_populated.xlsx"
            shutil.copy2(pop_tmp, pop_dest)
            produced.append(pop_dest)
        finally:
            paths.OUTPUT_DIR = original_output_dir

    return produced


def _regenerate_cyber_examples(
    folder_name: str,
    schema_type: str,
    display_name: str,
    json_filename: str,
    export_fn,
) -> List[Path]:
    """Regenerates canonical committed C2M2 or NIST CSF 2.0 example artifacts in-place."""
    ex_dir = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / folder_name
    exec_decks_dir = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "ExecutiveDecks"
    json_path = ex_dir / json_filename
    if not json_path.is_file():
        raise FileNotFoundError(f"Canonical {display_name} JSON not found: {json_path}")

    with json_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    produced: List[Path] = []
    original_output_dir = paths.OUTPUT_DIR

    with tempfile.TemporaryDirectory(prefix=f"regen_{schema_type}_examples_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        shutil.copy2(json_path, tmp_path / json_filename)
        paths.OUTPUT_DIR = str(tmp_path)
        try:
            doc_res = create_standard_doc_from_file(process_name=display_name, schema_type=schema_type)
            if isinstance(doc_res, str) and doc_res.startswith("ERROR:"):
                raise RuntimeError(doc_res)
            docx_matches = sorted(tmp_path.glob("*.docx"))
            if not docx_matches:
                raise RuntimeError(f"{display_name} Word report generation produced no .docx output.")
            report_dest = ex_dir / f"{schema_type}_assessment_report.docx"
            shutil.copy2(docx_matches[0], report_dest)
            produced.append(report_dest)

            deck_path = create_executive_deck(process_name=display_name, schema_type=schema_type)
            if not deck_path or not os.path.isfile(deck_path):
                raise RuntimeError(f"{display_name} PowerPoint generation produced no .pptx output.")
            for dest in (
                ex_dir / f"{schema_type}_assessment_executive_deck.pptx",
                exec_decks_dir / f"{schema_type}_assessment_executive_deck.pptx",
            ):
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(deck_path, dest)
                produced.append(dest)

            blank_res = export_fn(output_path=str(tmp_path / "blank.xlsx"), blank_template=True)
            blank_tmp = blank_res["file_path"] if isinstance(blank_res, dict) else blank_res
            blank_dest = ex_dir / f"{schema_type}_questionnaire.xlsx"
            shutil.copy2(blank_tmp, blank_dest)
            produced.append(blank_dest)

            pop_res = export_fn(output_path=str(tmp_path / "populated.xlsx"), data=data)
            pop_tmp = pop_res["file_path"] if isinstance(pop_res, dict) else pop_res
            pop_dest = ex_dir / f"{schema_type}_example_populated.xlsx"
            shutil.copy2(pop_tmp, pop_dest)
            produced.append(pop_dest)
        finally:
            paths.OUTPUT_DIR = original_output_dir

    return produced


def regenerate_c2m2_examples() -> List[Path]:
    return _regenerate_cyber_examples("C2M2", "c2m2", "C2M2 Cybersecurity", "c2m2_data.json", export_c2m2_spreadsheet)


def regenerate_nist_csf_examples() -> List[Path]:
    return _regenerate_cyber_examples("NIST_CSF", "nist_csf", "NIST CSF 2.0", "nist_csf_data.json", export_nist_csf_spreadsheet)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Regenerate Word (.docx), PowerPoint (.pptx), and FinOps Excel (.xlsx) artifacts directly from JSON without calling an LLM.",
    )
    parser.add_argument(
        "-i",
        "--input",
        help="Path to a master JSON file or a directory containing one (e.g. finops_data.json).",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        help="Destination directory for generated artifacts (defaults to the input JSON's directory).",
    )
    parser.add_argument(
        "-s",
        "--schema",
        choices=sorted(SCHEMA_MASTER_FILENAMES),
        help="Explicit schema type (auto-detected from filename or JSON contents if omitted).",
    )
    parser.add_argument(
        "-f",
        "--format",
        action="append",
        default=[],
        help="Artifact format(s) to generate: all (default), docx, pptx, xlsx. Repeatable or comma-separated.",
    )
    parser.add_argument(
        "-n",
        "--name",
        help="Override the display/process name used for output filenames.",
    )
    parser.add_argument(
        "--design-variant",
        choices=("hld", "lld", "both"),
        help="Optional variant for design documents.",
    )
    parser.add_argument(
        "--ea-variant",
        choices=("vision", "definition", "both"),
        help="Optional variant for enterprise_architecture documents.",
    )
    parser.add_argument(
        "--finops-examples",
        action="store_true",
        help="Regenerate all canonical FinOps example files in examples/FinOps/ and sync examples/ExecutiveDecks/.",
    )
    parser.add_argument(
        "--itsm-maturity-examples",
        action="store_true",
        help="Regenerate all canonical Vendor-Neutral ITSM Maturity example files in examples/ITSM_Maturity/ and sync examples/ExecutiveDecks/.",
    )
    parser.add_argument(
        "--c2m2-examples",
        action="store_true",
        help="Regenerate all canonical C2M2 v2.1 example files in examples/C2M2/ and sync examples/ExecutiveDecks/.",
    )
    parser.add_argument(
        "--nist-csf-examples",
        action="store_true",
        help="Regenerate all canonical NIST CSF 2.0 example files in examples/NIST_CSF/ and sync examples/ExecutiveDecks/.",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.finops_examples or args.itsm_maturity_examples or args.c2m2_examples or args.nist_csf_examples:
        produced = []
        if args.finops_examples:
            produced.extend(regenerate_finops_examples())
        if args.itsm_maturity_examples:
            produced.extend(regenerate_itsm_maturity_examples())
        if args.c2m2_examples:
            produced.extend(regenerate_c2m2_examples())
        if args.nist_csf_examples:
            produced.extend(regenerate_nist_csf_examples())
    else:
        if not args.input:
            parser.error("Provide --input <path-to-json-or-dir>, --finops-examples, --itsm-maturity-examples, --c2m2-examples, or --nist-csf-examples.")
        input_path = _resolve_path(args.input)
        json_path, schema = _locate_json_and_schema(input_path, args.schema)
        out_dir = _resolve_output_dir(args.output_dir, fallback=json_path.parent)
        formats = _parse_formats(args.format)
        produced = _stage_and_generate(
            json_path=json_path,
            schema=schema,
            formats=formats,
            output_dir=out_dir,
            process_name=args.name,
            design_variant=args.design_variant,
            ea_variant=args.ea_variant,
        )

    if not produced:
        print("No artifacts were generated.", file=sys.stderr)
        return 1

    print(f"Generated {len(produced)} artifact(s):")
    for p in produced:
        try:
            rel = p.relative_to(REPO_ROOT)
        except ValueError:
            rel = p
        print(f"  - {rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
