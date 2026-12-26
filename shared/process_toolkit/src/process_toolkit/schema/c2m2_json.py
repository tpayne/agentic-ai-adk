"""C2M2 v2.1 Cybersecurity Maturity Assessment JSON persistence, structural validation,
and guided discovery gap diagnosis.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity.json_store import (
    build_default_template,
    diagnose_missing_fields,
    extract_valid_json,
    load_master_json,
    load_template,
    persist_authored_json,
    validate_json,
)

C2M2_JSON_FILENAME = C2M2_SPEC.json_filename
C2M2_TEMPLATE: Dict[str, Any] = build_default_template(C2M2_SPEC)


def load_c2m2_template() -> Dict[str, Any]:
    return load_template(C2M2_SPEC)


def load_master_c2m2_json() -> Dict[str, Any]:
    return load_master_json(C2M2_SPEC)


def load_full_c2m2_context() -> Dict[str, Any]:
    return load_master_c2m2_json()


def validate_c2m2_json(json_content: Any) -> Dict[str, Any]:
    return validate_json(C2M2_SPEC, json_content)


def diagnose_c2m2_missing_fields(json_content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return diagnose_missing_fields(C2M2_SPEC, json_content)


def persist_final_c2m2_json(json_content: Any) -> str:
    return persist_authored_json(C2M2_SPEC, json_content)


__all__ = [
    "C2M2_JSON_FILENAME",
    "C2M2_TEMPLATE",
    "diagnose_c2m2_missing_fields",
    "extract_valid_json",
    "load_c2m2_template",
    "load_full_c2m2_context",
    "load_master_c2m2_json",
    "persist_final_c2m2_json",
    "validate_c2m2_json",
]
