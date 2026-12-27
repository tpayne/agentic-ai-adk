"""Which domain ratings an update should recalculate."""

from typing import Any, Callable, Collection, Dict, Iterable, List, NamedTuple, Optional, Set


class RatingSnapshot(NamedTuple):
    """A domain's rating and scored answers as they were before an update."""

    maturity: Any
    scores: List[float]


def snapshot_ratings(
    data: Dict[str, Any], domains_key: str, score: Callable[[Dict[str, Any], str], List[float]]
) -> Dict[str, RatingSnapshot]:
    """Take this before applying an update, then pass it to `domains_to_rerate`."""
    domains = data.get(domains_key)
    return {
        key: RatingSnapshot(domain.get("maturity"), score(data, key))
        for key, domain in (domains if isinstance(domains, dict) else {}).items()
        if isinstance(domain, dict)
    }


def domains_to_rerate(
    data: Dict[str, Any],
    domains_key: str,
    scores: Dict[str, List[float]],
    valid_ratings: Collection[str],
    before: Optional[Dict[str, RatingSnapshot]] = None,
    updated_fields: Iterable[str] = (),
) -> Set[str]:
    """Domains whose rating should be recalculated from their answers.

    Without a snapshot (a fresh import) that is every domain. With one, a rating is kept
    unless the domain has none yet or the update changed its scored answers, so ratings an
    assessor entered by judgement survive unrelated updates. A rating given in the update
    itself always wins over the calculated one.
    """
    if before is None:
        return set(scores)
    updated = set(updated_fields)
    out = set()
    for key, new_scores in scores.items():
        rating = data[domains_key][key].get("maturity")
        if rating not in valid_ratings:
            out.add(key)
            continue
        old = before.get(key, RatingSnapshot(None, []))
        rating_given = rating != old.maturity or f"{domains_key}.{key}.maturity" in updated
        if new_scores != old.scores and not rating_given:
            out.add(key)
    return out


def mark_calculated_ratings(data: Dict[str, Any], domains_key: str, before: Dict[str, RatingSnapshot], updated_fields: Iterable[str]) -> None:
    """Marks the ratings that an interview answer produced, so that they are not shown as the client's self-rating.

    "61% is allocated" was rated Walk from the figure, and the report then said that the client had rated itself Walk."""
    given = set(updated_fields)
    for key, domain in (data.get(domains_key) or {}).items():
        rating = domain.get("maturity") if isinstance(domain, dict) else None
        if rating and rating != before.get(key, RatingSnapshot(None, [])).maturity and f"{domains_key}.{key}.maturity" not in given:
            domain.setdefault("evidence_confidence", "Medium")
