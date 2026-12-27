"""Always-local re-export: these only wrap functions that this package already switches between local and MCP mode."""

from process_toolkit.assessment.guards import restore_only, saved_first

__all__ = ["restore_only", "saved_first"]
