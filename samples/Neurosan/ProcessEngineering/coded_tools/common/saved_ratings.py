"""What a cyber maturity pipeline tells its front-man about the ratings it saved.

The front-man never sees the assessment itself. Left to describe it from the
request, it has used category names of an older framework version and charted
an unrated category as 0."""

from typing import Any, Dict


def saved_ratings_note(diagnosis: Dict[str, Any], item_text: str) -> str:
    rated = "; ".join(f"{r['id']} {r['name']}: {r['score']:g}, {r['level']}" for r in diagnosis.get("rated_items") or [])
    return (
        f"\nRated {item_text}, to be reported with exactly these names and scores: {rated or 'none'}. "
        "Anything else the user asked for is unrated: say so in words, and never put it in a chart."
    )
