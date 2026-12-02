"""Switchable -- create_executive_deck renders an executive .pptx presentation
from the session's persisted data, following PROCESS_TOOLKIT_MODE.
"""

from typing import Optional

from process_toolkit.docgen.presentation import create_executive_deck as _toolkit_create
from process_toolkit.schema.process_json import detect_schema_type_from_disk

from process_interface import config, paths, _transport, _artifacts

__all__ = ["create_executive_deck"]


def create_executive_deck(
    process_name: str = "Process",
    schema_type: Optional[str] = None,
) -> str:
    if not config.is_mcp_mode():
        return _toolkit_create(process_name, schema_type)

    resolved_type = schema_type or detect_schema_type_from_disk()

    try:
        result = _transport.call(
            "generate_executive_deck",
            {
                "schema_type": resolved_type,
                "session_id": paths.current_session_id(),
                "process_name": process_name,
            },
        )
    except Exception as e:
        return f"ERROR: {e}"

    message = result.get("message", "")
    if result.get("deck"):
        _artifacts.materialize_one(result.get("deck"))
    return message
