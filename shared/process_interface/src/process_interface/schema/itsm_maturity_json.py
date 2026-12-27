"""Switchable interface for Vendor-Neutral ITSM Maturity schema operations
supporting both direct-call and MCP proxy transport.
"""

from typing import Any, Dict, Optional

from process_toolkit.schema.itsm_maturity_json import (
    ITSM_MATURITY_JSON_FILENAME,
    extract_valid_json,
    load_itsm_maturity_template,
    validate_itsm_maturity_json,
)
from process_toolkit.schema import itsm_maturity_json as _toolkit

from process_interface import config, paths, _transport
from process_interface.schema._common import coerce_json_content, mirror_local_copy

SCHEMA_TYPE = "itsm_maturity"

__all__ = [
    "ITSM_MATURITY_JSON_FILENAME",
    "SCHEMA_TYPE",
    "extract_valid_json",
    "load_itsm_maturity_template",
    "validate_itsm_maturity_json",
    "diagnose_itsm_maturity_missing_fields",
    "load_master_itsm_maturity_json",
    "load_full_itsm_maturity_context",
    "persist_final_itsm_maturity_json",
]


def diagnose_itsm_maturity_missing_fields(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        payload: Dict[str, Any] = {"session_id": paths.current_session_id()}
        if data is not None:
            payload["data"] = data
        return _transport.call("diagnose_itsm_maturity_missing_fields", payload)
    if data is None:
        data = _toolkit.load_master_itsm_maturity_json()
    return _toolkit.diagnose_itsm_maturity_missing_fields(data)


def load_master_itsm_maturity_json() -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call("load_context", {"schema_type": SCHEMA_TYPE, "session_id": paths.current_session_id()})
    return _toolkit.load_master_itsm_maturity_json()


def load_full_itsm_maturity_context() -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call("load_context", {"schema_type": SCHEMA_TYPE, "session_id": paths.current_session_id()})
    return _toolkit.load_full_itsm_maturity_context()


def persist_final_itsm_maturity_json(json_content: Any) -> str:
    if not config.is_mcp_mode():
        return _toolkit.persist_authored_itsm_maturity_json(json_content)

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
        mirror_local_copy(ITSM_MATURITY_JSON_FILENAME, load_master_itsm_maturity_json() if "literal_json_path" in coerced else coerced)
    return message
