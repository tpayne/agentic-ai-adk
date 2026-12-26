"""What a cyber maturity pipeline tells its front-man about the assessment it saved.

The front-man never sees the assessment itself. Left to describe it from the
request, it has used category names of an older framework version, charted an
unrated category as 0, and named files that were never written."""

import os
import time
from typing import Any, Dict, List

from process_interface import paths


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
