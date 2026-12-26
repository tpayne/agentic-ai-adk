"""Always-local re-export -- it acts on this process and this computer, so
it can never be called remotely."""

from process_toolkit.long_calls import keep_awake, wall_clock_limit

__all__ = ["keep_awake", "wall_clock_limit"]
