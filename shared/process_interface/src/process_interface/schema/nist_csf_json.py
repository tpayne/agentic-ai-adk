"""Switchable interface for NIST CSF 2.0 schema operations supporting local and MCP modes."""

from typing import Any, Dict, Optional

from process_toolkit.schema.nist_csf_json import (
    NIST_CSF_JSON_FILENAME,
    extract_valid_json,
    load_nist_csf_template,
    validate_nist_csf_json,
)
from process_toolkit.schema import nist_csf_json as _toolkit
from process_interface import config, paths, _transport
from process_interface.schema._common import coerce_json_content, mirror_local_copy

SCHEMA_TYPE = "nist_csf"

__all__ = [
    "NIST_CSF_JSON_FILENAME",
    "SCHEMA_TYPE",
    "extract_valid_json",
    "load_nist_csf_template",
    "validate_nist_csf_json",
    "diagnose_nist_csf_missing_fields",
    "load_master_nist_csf_json",
    "load_full_nist_csf_context",
    "persist_final_nist_csf_json",
]


def diagnose_nist_csf_missing_fields(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        payload: Dict[str, Any] = {"session_id": paths.current_session_id()}
        if data is not None:
            payload["data"] = data
        return _transport.call("diagnose_nist_csf_missing_fields", payload)
    if not data:
        data = _toolkit.load_master_nist_csf_json()
    return _toolkit.diagnose_nist_csf_missing_fields(data)


def load_master_nist_csf_json() -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call("load_context", {"schema_type": SCHEMA_TYPE, "session_id": paths.current_session_id()})
    return _toolkit.load_master_nist_csf_json()


def load_full_nist_csf_context() -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call("load_context", {"schema_type": SCHEMA_TYPE, "session_id": paths.current_session_id()})
    return _toolkit.load_full_nist_csf_context()


def persist_final_nist_csf_json(json_content: Any) -> str:
    if not config.is_mcp_mode():
        return _toolkit.persist_final_nist_csf_json(json_content)
    coerced, error_message = coerce_json_content(json_content)
    if error_message:
        return error_message
    result = _transport.call(
        "persist_json",
        {"schema_type": SCHEMA_TYPE, "data": coerced, "session_id": paths.current_session_id()},
    )
    message = result["message"]
    if message.startswith("SUCCESS"):
        # A restore sends only the path of the saved file, so what the server saved is mirrored.
        mirror_local_copy(NIST_CSF_JSON_FILENAME, load_master_nist_csf_json() if "literal_json_path" in coerced else coerced)
    return message
