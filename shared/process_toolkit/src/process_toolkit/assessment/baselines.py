"""Named assessment baselines, and what has changed since one was saved.

Updating an assessment overwrites it, so without a baseline the "before" of a
re-assessment is lost. Baselines are full copies kept next to the assessment in the
session's output directory, and are never modified by later updates.
"""

import datetime
import json
import logging
import math
import os
import re
import uuid
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from process_toolkit import paths
from process_toolkit.finops.validation import (
    has_any_captured_assessment_data as _finops_has_data,
)
from process_toolkit.itsm_maturity.taxonomy import (
    MATURITY_SCORE_MAP,
    OPERATIONAL_KPI_BENCHMARKS,
    derive_maturity_from_5_dimensions,
)
from process_toolkit.itsm_maturity.validation import (
    has_any_captured_assessment_data as _itsm_has_data,
)
from process_toolkit.schema.finops_json import load_master_finops_json
from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json
from process_toolkit.schema.c2m2_json import load_master_c2m2_json
from process_toolkit.schema.nist_csf_json import load_master_nist_csf_json
from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity.areas import convert_former_items
from process_toolkit.c2m2.validation import has_any_captured_c2m2_data as _c2m2_has_data
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC
from process_toolkit.nist_csf.validation import has_any_captured_nist_csf_data as _nist_csf_has_data
from process_toolkit.cyber_maturity.spec import CYBER_OPERATIONAL_KPI_BENCHMARKS

logger = logging.getLogger("process_toolkit.assessment.baselines")

BASELINE_DIR = "assessment_baselines"


class _Domain(NamedTuple):
    load: Callable[[], Dict[str, Any]]
    has_data: Callable[[Dict[str, Any]], bool]
    domains_key: str
    items_key: str
    item_name_key: str
    weights_key: str
    label_scores: Dict[str, float]
    # field -> (display label, higher is better)
    kpis: Dict[str, Tuple[str, bool]]
    derive_dims: Callable[[Dict[str, Any]], Optional[float]] = derive_maturity_from_5_dimensions


_DOMAINS: Dict[str, _Domain] = {
    "finops": _Domain(
        load=load_master_finops_json,
        has_data=_finops_has_data,
        domains_key="domains",
        items_key="capabilities",
        item_name_key="capability",
        weights_key="capability_weights",
        label_scores={"Crawl": 1.5, "Walk": 3.0, "Run": 4.5},
        kpis={
            "allocation_percentage": ("Cost allocation %", True),
            "tagging_compliance_percentage": ("Tagging compliance %", True),
            "historical_variance_percentage": ("Forecast variance %", False),
            "commitment_coverage_percentage": ("Commitment coverage %", True),
            "commitment_utilization_percentage": ("Commitment utilization %", True),
            "non_prod_scheduling_percentage": ("Non-production scheduling %", True),
            "unattached_disks_count": ("Unattached disks", False),
            "egress_spend_percentage": ("Egress share of spend %", False),
        },
    ),
    "itsm_maturity": _Domain(
        load=load_master_itsm_maturity_json,
        has_data=_itsm_has_data,
        domains_key="service_management_domains",
        items_key="practice_assessments",
        item_name_key="practice",
        weights_key="practice_weights",
        label_scores=MATURITY_SCORE_MAP,
        kpis={k: (v["label"], v["higher_is_better"]) for k, v in OPERATIONAL_KPI_BENCHMARKS.items()},
    ),
    "c2m2": _Domain(
        load=load_master_c2m2_json,
        has_data=_c2m2_has_data,
        domains_key="c2m2_domains",
        items_key="practice_assessments",
        item_name_key="practice",
        weights_key="practice_weights",
        label_scores=C2M2_SPEC.maturity_score_map,
        kpis={k: (v["label"], v["higher_is_better"]) for k, v in CYBER_OPERATIONAL_KPI_BENCHMARKS.items()},
        derive_dims=C2M2_SPEC.derive_score_from_dimensions,
    ),
    "nist_csf": _Domain(
        load=load_master_nist_csf_json,
        has_data=_nist_csf_has_data,
        domains_key="csf_functions",
        items_key="category_assessments",
        item_name_key="category",
        weights_key="category_weights",
        label_scores=NIST_CSF_SPEC.maturity_score_map,
        kpis={k: (v["label"], v["higher_is_better"]) for k, v in CYBER_OPERATIONAL_KPI_BENCHMARKS.items()},
        derive_dims=NIST_CSF_SPEC.derive_score_from_dimensions,
    ),
}


def _domain(schema_type: str) -> _Domain:
    if schema_type not in _DOMAINS:
        raise ValueError(f"Baselines are not supported for schema_type {schema_type!r}.")
    return _DOMAINS[schema_type]


def _number(value: Any) -> Optional[float]:
    from process_toolkit.cyber_maturity.validation import parse_numeric_kpi
    from process_toolkit.itsm_maturity.update import _extract_observed_metric_number

    if isinstance(value, bool):
        return None
    if isinstance(value, str) and "observed" in value.lower():
        number = parse_numeric_kpi(value)
        if number is not None and math.isfinite(number):
            return number
    number = _extract_observed_metric_number(value)
    return number if number is not None and math.isfinite(number) else None


def _dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _rows(data: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    value = data.get(key)
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _read_baselines(schema_type: str) -> List[Dict[str, Any]]:
    """Every readable baseline, oldest first."""
    directory = os.path.join(paths.output_dir(), BASELINE_DIR, schema_type)
    records: List[Dict[str, Any]] = []
    if not os.path.isdir(directory):
        return records
    for name in os.listdir(directory):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(directory, name), "r", encoding="utf-8") as f:
                record = json.load(f)
        except (OSError, ValueError) as e:
            logger.warning("Skipping unreadable baseline %s: %s", name, e)
            continue
        if isinstance(record, dict) and isinstance(record.get("data"), dict) and record.get("baseline_id"):
            records.append(record)
    records.sort(key=lambda r: str(r.get("saved_at")))
    return records


def _describe(record: Dict[str, Any]) -> Dict[str, Any]:
    summary = _dict(record["data"].get("executive_summary"))
    return {
        "baseline_id": record["baseline_id"],
        "label": record.get("label"),
        "organization_name": _dict(record["data"].get("document_metadata")).get("organization_name") or None,
        "saved_at": record.get("saved_at"),
        "maturity_score": summary.get("maturity_score"),
        "overall_maturity": summary.get("overall_maturity"),
    }


def save_assessment_baseline(schema_type: str, label: str = "") -> Dict[str, Any]:
    """Saves a copy of the current assessment as a baseline to compare against later."""
    spec = _domain(schema_type)
    data = spec.load()
    if not spec.has_data(data):
        return {"status": "NO_DATA", "message": "No assessment has been captured yet, so there is nothing to save."}
    now = datetime.datetime.now(datetime.timezone.utc)
    clean_label = " ".join(str(label or "").split())[:80] or f"Baseline {now:%Y-%m-%d %H:%M} UTC"
    slug = re.sub(r"[^a-z0-9]+", "-", clean_label.lower()).strip("-")[:40]
    baseline_id = f"{now:%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}" + (f"-{slug}" if slug else "")
    record = {
        "baseline_id": baseline_id,
        "schema_type": schema_type,
        "label": clean_label,
        "saved_at": now.isoformat(),
        "data": data,
    }
    path = paths.output_path(BASELINE_DIR, schema_type, f"{baseline_id}.json")
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, path)
    return {"status": "SUCCESS", **_describe(record)}


def list_assessment_baselines(schema_type: str) -> Dict[str, Any]:
    """Lists saved baselines, newest first."""
    _domain(schema_type)
    baselines = [_describe(r) for r in reversed(_read_baselines(schema_type))]
    return {"status": "SUCCESS", "count": len(baselines), "baselines": baselines}


def _delta(before: Optional[float], after: Optional[float]) -> Optional[float]:
    return round(after - before, 2) if before is not None and after is not None else None


def _direction(delta: Optional[float], higher_is_better: bool = True) -> str:
    if delta is None:
        return "not_comparable"
    if delta == 0:
        return "unchanged"
    return "improved" if (delta > 0) == higher_is_better else "declined"


def _inputs(domain: Dict[str, Any]) -> Dict[str, Any]:
    """What was captured for a domain, without the rating calculated from it."""
    return {k: v for k, v in domain.items() if k not in ("maturity", "evidence_confidence") and v not in (None, "", [])}


def _compare_domains(spec: _Domain, before: Dict[str, Any], after: Dict[str, Any]) -> List[Dict[str, Any]]:
    b_domains, a_domains = _dict(before.get(spec.domains_key)), _dict(after.get(spec.domains_key))
    out = []
    for key in dict.fromkeys([*b_domains, *a_domains]):
        b_domain, a_domain = _dict(b_domains.get(key)), _dict(a_domains.get(key))
        b_label = str(b_domain.get("maturity") or "") or None
        a_label = str(a_domain.get("maturity") or "") or None
        if not b_label and not a_label:
            continue
        delta = _delta(spec.label_scores.get(b_label), spec.label_scores.get(a_label))
        direction = _direction(delta)
        if delta and _inputs(b_domain) == _inputs(a_domain):
            direction = "rescored"
        out.append({"domain": key, "before": b_label, "after": a_label, "direction": direction})
    return out


def _compare_items(spec: _Domain, before: Dict[str, Any], after: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Scored capabilities (FinOps) or practices (ITSM), matched by name so renumbering is harmless."""
    def _scores(data: Dict[str, Any]) -> Dict[str, Tuple[str, Optional[float]]]:
        scores = {}
        for row in _rows(data, spec.items_key):
            name = str(row.get(spec.item_name_key) or row.get("name") or row.get("id") or "").strip()
            if row.get("assessed") is False:
                continue
            score = _number(row.get("current_score"))
            if score is None:
                # Practices/categories may be scored through their five dimensions instead.
                score = spec.derive_dims(_dict(row.get("current_dimensions")))
            if name and score is not None:
                scores[name.lower()] = (name, score)
        return scores

    b_scores, a_scores = _scores(before), _scores(after)
    out = []
    for key in dict.fromkeys([*b_scores, *a_scores]):
        b_score = b_scores.get(key, (None, None))[1]
        a_score = a_scores.get(key, (None, None))[1]
        delta = _delta(b_score, a_score)
        if delta == 0:
            continue
        out.append({
            "name": (a_scores.get(key) or b_scores[key])[0],
            "before": b_score, "after": a_score, "delta": delta, "direction": _direction(delta),
        })
    return out


def _compare_kpis(spec: _Domain, before: Dict[str, Any], after: Dict[str, Any]) -> List[Dict[str, Any]]:
    from process_toolkit.cyber_maturity.parsing import parse_kpi_value
    from process_toolkit.cyber_maturity.spec import CYBER_OPERATIONAL_KPI_BENCHMARKS

    def _value(data: Dict[str, Any], field: str) -> Optional[float]:
        for block in (_dict(data.get("operational_kpis")), *_dict(data.get(spec.domains_key)).values()):
            raw = _dict(block).get(field)
            if raw is None or raw == "":
                continue
            if field in CYBER_OPERATIONAL_KPI_BENCHMARKS:
                number = parse_kpi_value(field, raw)
                if number is not None:
                    return number
            number = _number(raw)
            if number is not None:
                return number
        return None

    out = []
    for field, (label, higher_is_better) in spec.kpis.items():
        b_value, a_value = _value(before, field), _value(after, field)
        if b_value is None and a_value is None:
            continue
        delta = _delta(b_value, a_value)
        out.append({
            "field": field, "label": label, "before": b_value, "after": a_value,
            "delta": delta, "direction": _direction(delta, higher_is_better),
        })
    return out


def _compare_recommendations(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, List[str]]:
    def _titles(data: Dict[str, Any]) -> Dict[str, str]:
        titles = {}
        for row in _rows(data, "actionable_recommendations"):
            title = str(row.get("title") or row.get("recommendation") or row.get("id") or "").strip()
            if title:
                titles[title.lower()] = title
        return titles

    b_titles, a_titles = _titles(before), _titles(after)
    return {
        "added": [t for k, t in a_titles.items() if k not in b_titles],
        "no_longer_listed": [t for k, t in b_titles.items() if k not in a_titles],
        "still_open": [t for k, t in a_titles.items() if k in b_titles],
    }


def _kpi_unit(field: str, label: str) -> str:
    known = CYBER_OPERATIONAL_KPI_BENCHMARKS.get(field) or OPERATIONAL_KPI_BENCHMARKS.get(field) or {}
    return known.get("unit") or ("%" if "%" in label else "")


def _comparison_views(short_name: str, score_min: float, score_max: float, overall: Dict[str, Any], items: List[Dict[str, Any]], kpis: List[Dict[str, Any]], label: str) -> Dict[str, str]:
    """A table and a chart of a comparison, ready to show.

    Agents that drew their own put scores times ten next to percentages, and called 70% to 91% "an improvement of 21%"."""
    def _cell(value: Optional[float], unit: str = "", places: int = 2) -> str:
        return "Not rated" if value is None and not unit else "Not captured" if value is None else f"{value:.{places}f}" if not unit else f"{value:g}{unit if unit == '%' else ' ' + unit}"

    rows = [f"| **Overall score** | {_cell(overall['before_score'])} | {_cell(overall['after_score'])} | {_change(overall['delta'])} |"]
    rows += [f"| {i['name']} | {_cell(i['before'])} | {_cell(i['after'])} | {_change(i['delta'])} |" for i in items]
    for k in kpis:
        unit = _kpi_unit(k["field"], k["label"])
        name = re.sub(r"\s*\((?:%|minutes|[^()]*,\s*hours)\)$", "", k["label"]).replace(" %)", ")").removesuffix(" %")
        before, after = (_cell(v, unit) if unit else "Not captured" if v is None else f"{v:g}" for v in (k["before"], k["after"]))
        rows.append(f"| {name} | {before} | {after} | {_change(k['delta'], ' points' if unit == '%' else ' ' + unit).rstrip()} |")
    views = {"comparison_table": "\n".join([f"| Measure | {label} | Current | Change |", "| :--- | :--- | :--- | :--- |", *rows])}
    charted = [("Overall", overall["before_score"], overall["after_score"])] + [(i["name"], i["before"], i["after"]) for i in items]
    charted = [c for c in charted if c[1] is not None and c[2] is not None][:8]
    if charted:
        views["comparison_chart"] = "```chart\n" + json.dumps({
            "type": "bar", "title": f"{short_name} Scores: {label} vs Current", "horizontal": True, "min": score_min, "max": score_max,
            "categories": [c[0] for c in charted],
            "series": [{"name": label, "values": [c[1] for c in charted]}, {"name": "Current", "values": [c[2] for c in charted]}],
        }) + "\n```"
    return views


def _change(delta: Optional[float], unit: str = "") -> str:
    if delta is None:
        return "n/a"
    return "Unchanged" if delta == 0 else f"{delta:+g}{unit}" if unit else f"{delta:+.2f}"


def compare_assessment_to_baseline(schema_type: str, baseline_id: str = "") -> Dict[str, Any]:
    """Compares the current assessment with a saved baseline (by id or label; the newest if omitted).

    Anything captured on only one side is reported as "not_comparable", never as a gain or loss.
    A domain whose rating moved while its captured inputs did not is reported as "rescored":
    the rating was re-judged or recalculated, which is not evidence of progress.
    """
    spec = _domain(schema_type)
    records = _read_baselines(schema_type)
    if not records:
        return {
            "status": "NO_BASELINE",
            "message": "No baseline has been saved for this assessment yet. Save one first, then compare after updating.",
        }
    wanted = str(baseline_id or "").strip().lower()
    matches = [
        r for r in records
        if not wanted or wanted in (str(r["baseline_id"]).lower(), str(r.get("label") or "").lower())
    ]
    if not matches:
        return {
            "status": "NOT_FOUND",
            "message": f"No saved baseline matches '{baseline_id}'.",
            "available_baselines": [_describe(r) for r in reversed(records)],
        }
    after = spec.load()
    if not spec.has_data(after):
        return {"status": "NO_DATA", "message": "There is no current assessment to compare with the baseline."}

    record = matches[-1]
    before = record["data"]
    if schema_type == "c2m2":
        before = convert_former_items(C2M2_SPEC, before)
    b_sum, a_sum = _dict(before.get("executive_summary")), _dict(after.get("executive_summary"))
    b_score, a_score = _number(b_sum.get("maturity_score")), _number(a_sum.get("maturity_score"))
    overall_delta = _delta(b_score, a_score)
    domains = _compare_domains(spec, before, after)

    caveats: List[str] = []
    b_org = _dict(before.get("document_metadata")).get("organization_name")
    a_org = _dict(after.get("document_metadata")).get("organization_name")
    if str(b_org or "").strip().lower() != str(a_org or "").strip().lower():
        caveats.append(f"Organization name differs (baseline: {b_org!r}, current: {a_org!r}).")
    if _dict(before.get(spec.weights_key)) != _dict(after.get(spec.weights_key)):
        caveats.append("Scoring weights changed, so part of the overall score change may come from weighting.")
    one_sided = [d["domain"] for d in domains if d["direction"] == "not_comparable"]
    if one_sided:
        caveats.append(
            "Scope changed: these domains are rated on one side only, which affects the overall score: "
            + ", ".join(one_sided) + "."
        )
    rescored = [d["domain"] for d in domains if d["direction"] == "rescored"]
    if rescored:
        caveats.append(
            "These domain ratings were changed although none of their captured inputs were, "
            "so do not present them, or any part of the overall score change they caused, as progress: "
            + ", ".join(rescored) + "."
        )

    overall = {
        "before_score": b_score, "after_score": a_score, "delta": overall_delta,
        "direction": _direction(overall_delta),
        "before_maturity": b_sum.get("overall_maturity") or None,
        "after_maturity": a_sum.get("overall_maturity") or None,
    }
    score_changes, kpis = _compare_items(spec, before, after), _compare_kpis(spec, before, after)
    scale = {
        "finops": ("FinOps", 1, 5), "itsm_maturity": ("ITSM", 1, 5),
        "c2m2": (C2M2_SPEC.short_name, C2M2_SPEC.score_min, C2M2_SPEC.score_max),
        "nist_csf": (NIST_CSF_SPEC.short_name, NIST_CSF_SPEC.score_min, NIST_CSF_SPEC.score_max),
    }[schema_type]
    return {
        "status": "SUCCESS",
        "baseline": _describe(record),
        "overall": overall,
        "domains": domains,
        "score_changes": score_changes,
        "kpis": kpis,
        **_comparison_views(*scale, overall, score_changes, kpis, str(record.get("label") or "Baseline").replace("|", "/")),
        "recommendations": _compare_recommendations(before, after),
        "caveats": caveats,
    }
