"""Always-local re-export -- pure text matching, no I/O, no reason to ever
call this remotely."""

from process_toolkit.llm_errors import credit_exhausted_message, is_credit_exhausted_message

__all__ = ["credit_exhausted_message", "is_credit_exhausted_message"]
