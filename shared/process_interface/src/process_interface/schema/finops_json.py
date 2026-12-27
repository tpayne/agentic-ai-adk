"""Switchable interface for FinOps schema operations supporting both
direct-call and MCP proxy transport.
"""

from typing import Any, Dict, Optional

from process_toolkit.schema.finops_json import (
    FINOPS_JSON_FILENAME,
    extract_valid_json,
    load_finops_template,
    validate_finops_json,
    diagnose_finops_missing_fields,
)
from process_toolkit.schema import finops_json as _toolkit

from process_interface import config, paths, _transport
from process_interface.schema._common import coerce_json_content, mirror_local_copy

SCHEMA_TYPE = "finops"

__all__ = [
    "FINOPS_JSON_FILENAME",
    "SCHEMA_TYPE",
    "extract_valid_json",
    "load_finops_template",
    "validate_finops_json",
    "diagnose_finops_missing_fields",
    "load_master_finops_json",
    "load_full_finops_context",
    "persist_final_finops_json",
]


def load_master_finops_json() -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call("load_context", {"schema_type": SCHEMA_TYPE, "session_id": paths.current_session_id()})
    return _toolkit.load_master_finops_json()


def load_full_finops_context() -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call("load_context", {"schema_type": SCHEMA_TYPE, "session_id": paths.current_session_id()})
    return _toolkit.load_full_finops_context()


def persist_final_finops_json(json_content: Any) -> str:
    if not config.is_mcp_mode():
        return _toolkit.persist_authored_finops_json(json_content)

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
        mirror_local_copy(FINOPS_JSON_FILENAME, load_master_finops_json() if "literal_json_path" in coerced else coerced)
    return message
