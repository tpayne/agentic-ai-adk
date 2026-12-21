"""Builds a missing DERIVED artifact on demand, so a chat visual never asks
the user to run an export themselves.

A project plan, PERT/CPM diagram or Visio file is a pure, deterministic (no
LLM call) rendering of JSON/XML that is already saved. The agent may embed
one in its reply without that separate export ever having run, which used to
leave the user looking at "Could not load ... export it first".

An export the user asked for is always left alone, because it may carry options
chosen at export time (start date, resources, calendar) that a default rebuild
would silently discard. A file built HERE has no such options, so it is rebuilt
whenever its source changes; AUTO_BUILT_FILENAME records which files those are.
"""

import json
import logging
import os
import threading
from typing import Callable, Dict, Tuple

from process_interface import paths
from process_interface.docgen.project_plan_export import (
    PORTFOLIO_BACKLOG_PERT_CPM_FILENAME,
    PORTFOLIO_BACKLOG_PROJECT_PLAN_FILENAME,
    PROPOSAL_RESPONSE_PERT_CPM_FILENAME,
    PROPOSAL_RESPONSE_PROJECT_PLAN_FILENAME,
    build_portfolio_backlog_project_plan,
    build_proposal_response_project_plan,
)
from process_interface.docgen.vsdx_export import (
    CLOUDARCH_VSDX_FILENAME,
    DESIGN_FLOW_VSDX_FILENAME,
    PROCESS_FLOW_VSDX_FILENAME,
    build_cloudarch_vsdx,
    build_process_design_vsdx,
)

logger = logging.getLogger("ProcessArchitect.DerivedArtifacts")

AUTO_BUILT_FILENAME = ".auto_built_artifacts.json"

# derived filename -> (the saved source it is rendered from, builder)
_BUILDERS: Dict[str, Tuple[str, Callable[[], str]]] = {
    PORTFOLIO_BACKLOG_PROJECT_PLAN_FILENAME: ("portfolio_backlog.json", lambda: build_portfolio_backlog_project_plan()),
    PORTFOLIO_BACKLOG_PERT_CPM_FILENAME: ("portfolio_backlog.json", lambda: build_portfolio_backlog_project_plan()),
    PROPOSAL_RESPONSE_PROJECT_PLAN_FILENAME: ("proposal_response.json", lambda: build_proposal_response_project_plan()),
    PROPOSAL_RESPONSE_PERT_CPM_FILENAME: ("proposal_response.json", lambda: build_proposal_response_project_plan()),
    PROCESS_FLOW_VSDX_FILENAME: ("process_data.json", lambda: build_process_design_vsdx("process")),
    DESIGN_FLOW_VSDX_FILENAME: ("design_data.json", lambda: build_process_design_vsdx("design")),
    CLOUDARCH_VSDX_FILENAME: ("cloudarch_drawio.xml", lambda: build_cloudarch_vsdx()),
}

# One reply can embed the Gantt and the PERT/CPM together, and one build writes
# both, so a session's requests take turns: the second must not read a file the
# first is still writing. Per session, so a slow build never blocks other users.
_locks_guard = threading.Lock()
_session_locks: Dict[str, threading.Lock] = {}


def _session_lock() -> threading.Lock:
    with _locks_guard:
        return _session_locks.setdefault(os.path.abspath(paths.output_dir()), threading.Lock())


def _load_auto_built() -> Dict[str, int]:
    try:
        with open(os.path.join(paths.output_dir(), AUTO_BUILT_FILENAME), "r", encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _remember_auto_built(source: str) -> None:
    """Records the mtime of everything just built from `source`: a later export
    by the user changes the mtime, so the file stops counting as ours."""
    record = _load_auto_built()
    for filename, (file_source, _) in _BUILDERS.items():
        path = os.path.join(paths.output_dir(), filename)
        if file_source == source and os.path.isfile(path):
            record[filename] = os.stat(path).st_mtime_ns
    try:
        with open(os.path.join(paths.output_dir(), AUTO_BUILT_FILENAME), "w", encoding="utf-8") as file:
            json.dump(record, file)
    except OSError as error:
        logger.warning("Could not record auto-built artifacts: %s", error)


def _is_users_own(filename: str) -> bool:
    path = os.path.join(paths.output_dir(), filename)
    return os.path.isfile(path) and _load_auto_built().get(filename) != os.stat(path).st_mtime_ns


def ensure_derived_artifact(filename: str) -> bool:
    """Returns whether `filename` exists in the current session's output,
    building it first if it is missing (or is our own, now outdated, build)
    and its source is saved. Never raises."""
    path = os.path.join(paths.output_dir(), filename)
    entry = _BUILDERS.get(filename)
    if entry is None:
        return os.path.isfile(path)
    source, build = entry
    source_path = os.path.join(paths.output_dir(), source)
    with _session_lock():
        if not os.path.isfile(source_path):
            return os.path.isfile(path)
        if os.path.isfile(path) and os.stat(source_path).st_mtime_ns <= os.stat(path).st_mtime_ns:
            return True
        # One build writes every file derived from `source`, so any of them being
        # the user's own export rules it out: it would replace that export.
        if any(_is_users_own(name) for name, (src, _) in _BUILDERS.items() if src == source):
            return os.path.isfile(path)
        logger.info("Building %s from %s", filename, source)
        try:
            message = build()
        except Exception:
            logger.exception("Could not build %s from %s", filename, source)
            message = None
        # Even if `filename` itself failed, a sibling may have been written.
        _remember_auto_built(source)
        if not os.path.isfile(path):
            logger.warning("Building %s produced no file: %s", filename, message)
            return False
    return True


__all__ = ["ensure_derived_artifact"]
