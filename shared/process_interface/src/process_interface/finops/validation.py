"""Re-export of the FinOps critical-data-validation exception type.

Always-local: this is a plain exception CLASS, not a function with
local/MCP switching logic -- re-exported here only so agent/coded-tool
code can catch it without importing process_toolkit directly, per this
repo's process_toolkit-isolation convention (see
test_process_toolkit_compliance_guard.py in both ports)."""

from process_toolkit.finops.validation import FinOpsMissingCriticalDataError

__all__ = ["FinOpsMissingCriticalDataError"]
