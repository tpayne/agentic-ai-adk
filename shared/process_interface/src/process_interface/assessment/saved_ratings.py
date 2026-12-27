"""What an assessment pipeline tells the agent that answers the user about the assessment it saved, in both ports.

That agent never sees the assessment itself. Left to describe it from the
request, it has used category names of an older framework version, charted an
unrated category as 0, and named files that were never written."""

import os
import time
from importlib import import_module
from typing import Any, Dict, List, Optional

from process_interface import paths

_ITEM_TEXT = {"finops": "capability domains", "itsm_maturity": "practice domains", "c2m2": "practice objectives", "nist_csf": "CSF categories"}


def _files_just_written() -> List[str]:
    try:
        with os.scandir(paths.output_path("")) as entries:
            return sorted(e.name for e in entries if e.name.endswith((".docx", ".pptx", ".xlsx")) and time.time() - e.stat().st_mtime < 120)
    except OSError:
        return []


def saved_ratings_note(diagnosis: Dict[str, Any], item_text: str) -> str:
    rated = "; ".join(f"{r['id']} {r['name']}: {r['score']:g}, {r['level']}" for r in diagnosis.get("rated_items") or [])
    files = _files_just_written()
    blocks = "\n".join((diagnosis.get("chart_blocks") or {}).values())
    return (
        f"\nRated {item_text}, to be reported with exactly these names and scores: {rated or 'none'}. "
        "Anything else the user asked for is unrated: say so in words, and never put it in a chart."
        + (f"\nFiles written, to be named exactly like this: {', '.join(files)}." if files else "")
        + (f"\nShow this table as it is, with no other scores for these areas:\n{diagnosis['domain_ratings_table']}" if diagnosis.get("domain_ratings_table") else "")
        + (f"\nThe only charts to show, copied as they are:\n{blocks}" if blocks else "")
    )


def saved_ratings_note_for(schema_type: Optional[str]) -> str:
    """The note for the assessment just saved under this schema type, or "" for any other document."""
    if schema_type not in _ITEM_TEXT:
        return ""
    module = import_module(f"process_interface.schema.{schema_type}_json")
    data = getattr(module, f"load_master_{schema_type}_json")()
    return saved_ratings_note(getattr(module, f"diagnose_{schema_type}_missing_fields")(data), _ITEM_TEXT[schema_type])
