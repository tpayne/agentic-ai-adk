"""NIST CSF 2.0 Cybersecurity Maturity Assessment JSON persistence, structural validation,
and guided discovery gap diagnosis.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from process_toolkit.cyber_maturity.json_store import (
    build_default_template,
    diagnose_missing_fields,
    extract_valid_json,
    load_master_json,
    load_template,
    persist_authored_json,
    validate_json,
)
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

NIST_CSF_JSON_FILENAME = NIST_CSF_SPEC.json_filename
NIST_CSF_TEMPLATE: Dict[str, Any] = build_default_template(NIST_CSF_SPEC)


def load_nist_csf_template() -> Dict[str, Any]:
    return load_template(NIST_CSF_SPEC)


def load_master_nist_csf_json() -> Dict[str, Any]:
    return load_master_json(NIST_CSF_SPEC)


def load_full_nist_csf_context() -> Dict[str, Any]:
    return load_master_nist_csf_json()


def validate_nist_csf_json(json_content: Any) -> Dict[str, Any]:
    return validate_json(NIST_CSF_SPEC, json_content)


def diagnose_nist_csf_missing_fields(json_content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return diagnose_missing_fields(NIST_CSF_SPEC, json_content)


def persist_final_nist_csf_json(json_content: Any) -> str:
    return persist_authored_json(NIST_CSF_SPEC, json_content)


__all__ = [
    "NIST_CSF_JSON_FILENAME",
    "NIST_CSF_TEMPLATE",
    "diagnose_nist_csf_missing_fields",
    "extract_valid_json",
    "load_full_nist_csf_context",
    "load_master_nist_csf_json",
    "load_nist_csf_template",
    "persist_final_nist_csf_json",
    "validate_nist_csf_json",
]
