"""Remembers how long each agent job really takes, so a UI can announce a slow
one up front with an estimate and a progress bar.

Shared by both ports; each keeps its own small tracker that spots a job starting
and finishing in its framework's event stream. Whether a job counts as long, and
the estimate itself, comes from its real durations on this machine.
"""

import json
import logging
import math
import os
import statistics
import tempfile
import threading
from typing import Any, Dict, List, Optional

from process_interface import paths

logger = logging.getLogger("ProcessArchitect.JobEstimates")

HISTORY_FILENAME = "job_durations.json"
MAX_SAMPLES = 10
# A job is announced once its typical duration reaches this.
LONG_JOB_SECONDS = 30.0
# Shorter calls are almost always an early exit ("no saved assessment found"),
# and would drag a genuinely long job's estimate down.
MIN_RECORDED_SECONDS = 5.0
# Used only until a job has completed once on this machine.
DEFAULT_ESTIMATE_SECONDS = 240.0

_history_lock = threading.Lock()


def _history_path() -> str:
    # Shared by every session, so it sits beside the per-session directories.
    base = paths.output_dir()
    if paths.current_session_id():
        base = os.path.dirname(base)
    return os.path.join(base, HISTORY_FILENAME)


def _load_history() -> Dict[str, List[float]]:
    try:
        with open(_history_path(), "r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(job): [float(v) for v in values if isinstance(v, (int, float)) and math.isfinite(v) and v > 0]
        for job, values in data.items() if isinstance(values, list)
    }


def record_duration(job: str, seconds: float) -> None:
    """Best effort: failing to record an estimate must never affect a turn."""
    if seconds < MIN_RECORDED_SECONDS:
        return
    try:
        with _history_lock:
            history = _load_history()
            history[job] = (history.get(job, []) + [round(seconds, 1)])[-MAX_SAMPLES:]
            path = _history_path()
            fd, temp_path = tempfile.mkstemp(prefix=".job_durations_", dir=os.path.dirname(path))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as file:
                    json.dump(history, file, indent=2)
                os.replace(temp_path, path)
            finally:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
    except OSError as error:
        logger.warning("Could not record the duration of %s: %s", job, error)


def _describe(seconds: float) -> str:
    if seconds < 90:
        return "about a minute"
    return f"about {round(seconds / 60)} minutes"


def job_started_event(job: str, label: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The event announcing `job`, or None if it is not expected to be long.

    Passing a `label` marks a job as long until its own history says otherwise;
    without one, it is announced only once its history shows it is slow."""
    samples = _load_history().get(job)
    if samples:
        estimate = statistics.median(samples)
        if estimate < LONG_JOB_SECONDS:
            return None
    elif label:
        estimate = DEFAULT_ESTIMATE_SECONDS
    else:
        return None

    label = label or f"Running {job.replace('_', ' ')}"
    if samples:
        text = f"{label}. This usually takes {_describe(estimate)}."
    else:
        text = f"{label}. This can take several minutes; the time shown is a rough guess until it has run once."
    return {
        "status": "job_started", "job": job, "label": label, "text": text,
        "estimated_seconds": round(estimate), "estimate_basis": "history" if samples else "default",
    }


__all__ = ["HISTORY_FILENAME", "job_started_event", "record_duration"]
