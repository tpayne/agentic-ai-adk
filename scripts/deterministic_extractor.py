#!/usr/bin/env python3
"""Deterministic, zero-LLM semantic extraction for the FinOps / ITSM Maturity ETL pipelines.

Drop-in, non-LLM replacement for the "chunk extraction" stage that currently feeds
`process_toolkit.finops.etl.etl_merge_finops_extractions` and
`process_toolkit.itsm_maturity.etl.etl_merge_itsm_maturity_extractions`. Those two merge
functions already do everything deterministically (dedup, ID renumbering, conflict
tracking, schema validation, maturity recalculation) -- the only non-deterministic step in
the existing pipeline is producing the PARTIAL per-chunk extraction dicts those functions
expect as input, which today comes from an LLM reading each chunk. This script produces the
exact same shape of partial extraction dicts using only classical, local, statistical NLP,
then feeds them through the SAME unmodified merge functions -- so the final JSON is
guaranteed schema-compatible with every existing downstream report/deck/spreadsheet
generator, with zero duplicated merge/validation logic to maintain here.

STRICT COMPLIANCE
-----------------
- No LLMs, no neural networks, no downloaded model weights beyond spaCy's small/medium
  statistical pipeline (a tagger/parser/NER trained with classical CRF-style statistical
  methods, not a deep neural network or transformer -- `en_core_web_sm`/`en_core_web_md`,
  NOT `en_core_web_trf`, which explicitly IS exactly the kind of transformer this is built
  to avoid; this script errors out if a `_trf` model is requested).
- No `transformers`, `torch`, `tensorflow`, `sentence-transformers`, `openai`, `anthropic`,
  `langchain`, `llama-index`, or any inference API.
- Zero network calls at runtime. The spaCy model and Python packages are a one-time,
  pre-flight install step (see below); after that, this script is fully offline.
- 100% deterministic: the same input directory + topics config always produces byte-identical
  output (no sampling, no randomness -- TruncatedSVD below is seeded).

PIPELINE (per candidate sentence, per configured topic)
---------------------------------------------------------
1. Fuzzy & statistical topic matching -- TfidfVectorizer(ngram_range=(1, 2)) over the whole
   sentence corpus + each topic's seed phrases, reduced via TruncatedSVD (latent semantic
   analysis) for a cosine-similarity score; blended with rapidfuzz.fuzz.token_set_ratio
   against the topic's individual seed phrases for near-miss terminology TF-IDF alone
   misses (abbreviations, reordered phrasing). Optional per-topic regular expressions can
   match alternative terminology directly; unmatched sentences below --sim-threshold drop.
2. Rule-based sentiment filtering -- vaderSentiment's SentimentIntensityAnalyzer scores
   each surviving sentence; sentences are kept only if their compound score matches the
   topic's configured `sentiment_filter` (negative / positive / neutral / any).
3. Grammatical distillation -- spaCy's dependency parse reconstructs a concise,
   telegraphic Subject-Verb-Object "gist" (ROOT verb + nsubj + dobj/pobj/attr + negation +
   adjectival modifiers), plus named entities (ORG/MONEY/PERCENT/GPE/DATE/CARDINAL) and a
   lightweight regex money/percentage scan -- all attached as structured, traceable
   `source_evidence` (filename + precise in-document location: page/slide/sheet!row/
   paragraph + sentence index) rather than copying the raw multi-sentence paragraph
   verbatim into the final report.

Each topic's `schema_target.kind` controls EXACTLY where its surviving statements land in
the output JSON (see TOPICS CONFIG below) -- this script never guesses a destination and
never fabricates a numeric maturity/capability score: dimension scores
(`practice_assessments[].current_dimensions`) and capability maturity scores remain a human
assessor's call, exactly like every other deterministic (non-LLM) input path already wired
into this toolkit (spreadsheet import, CSV telemetry hints).

SETUP (needs network; the script itself never does)
-------------------------------------------------------------------
    uv sync --project shared/process_toolkit --extra deterministic-nlp
    uv run --system-certs --project shared/process_toolkit --extra deterministic-nlp \\
        python -m spacy download en_core_web_sm

Run the model-install command again after a later ``uv sync``.

USAGE
-----
    uv run --project shared/process_toolkit --extra deterministic-nlp \\
        python scripts/deterministic_extractor.py \\
        --input-dir path/to/source_documents \\
        --topics-config path/to/topics.yaml \\
        --schema-type itsm_maturity \\
        --output-json output/itsm_maturity_data.json

    # FinOps, layering onto an existing partially-captured assessment:
    uv run --project shared/process_toolkit --extra deterministic-nlp \\
        python scripts/deterministic_extractor.py \\
        --input-dir path/to/billing_review_notes \\
        --topics-config path/to/finops_topics.json \\
        --schema-type finops \\
        --base-json output/finops_data.json \\
        --output-json output/finops_data.json

    # Extract and then generate Word, PowerPoint, and Excel assets:
    uv run --project shared/process_toolkit --extra deterministic-nlp \\
        python scripts/deterministic_extractor.py \\
        --input-dir path/to/source_documents \\
        --topics-config path/to/topics.yaml \\
        --schema-type itsm_maturity \\
        --output-json output/itsm_maturity_data.json \\
        --generate-artifacts

TOPICS CONFIG (JSON or YAML). The generic sample is a starting point for mixed or unfamiliar
domains. The comprehensive configs are domain-specific topic catalogs, not universal
classifiers:
    scripts/deterministic_extractor_topics_comprehensive.sample.yaml (itsm_maturity)
    scripts/deterministic_extractor_topics_finops_comprehensive.sample.yaml (finops)
Small, heavily-commented walkthroughs of the schema itself (read these if you need to
write a narrower, custom config instead):
    scripts/deterministic_extractor_topics.sample.yaml (itsm_maturity)
    scripts/deterministic_extractor_topics_finops.sample.yaml (finops)
----------------------------------------------------------------------------------------------
    organization_name: null          # optional; else best-effort ORG-entity detection
    topics:
      - name: "Change Failure Rate / CAB Governance"
        schema_target:
          kind: observation           # observation | recommendation | domain_finding |
                                       # domain_recommendation | practice_evidence |
                                       # capability_evidence
          domain: "Service Transition, Design & Configuration"   # display label used on
                                                                  # observation/recommendation
                                                                  # entries and as the
                                                                  # domains.<key>/
                                                                  # service_management_domains.<key>
                                                                  # dict key for
                                                                  # domain_finding/domain_recommendation
                                                                  # (snake_cased automatically)
          id: "3.2"                   # required for practice_evidence (ITSM practice id)
                                       # or capability_evidence (FinOps capability name/id)
          severity: Critical           # used by observation (Critical|High|Medium|Low)
          priority: P1                  # used by recommendation (P1|P2|P3)
          effort: Medium                 # used by recommendation (Low|Medium|High)
        seed_phrases:                   # semantic examples; not source field/header names
          - "change failure rate"
          - "CAB review"
          - "emergency change"
          - "rollback"
        match_patterns:                 # optional case-insensitive Python regex list
          - '\b(?:change|deployment).{0,50}(?:failure|rollback|emergency)\b'
        sentiment_filter: negative      # negative | positive | neutral | any

See `_SCHEMA_TARGET_KINDS` below for the authoritative list and `_build_topic_configs` for
full per-field validation rules.
"""

from __future__ import annotations

import argparse
import copy
import configparser
import csv
from html.parser import HTMLParser
import json
import logging
import math
import os
import re
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("deterministic_extractor")

# ---------------------------------------------------------------------------
# Dependency check -- fail fast with an actionable message rather than a raw
# ImportError halfway through a run, and rather than let an LLM/neural
# dependency accidentally start satisfying one of these imports silently.
# ---------------------------------------------------------------------------
_MISSING: List[str] = []
try:
    import yaml
except ImportError:
    _MISSING.append("pyyaml")
try:
    from rapidfuzz import fuzz as _rapidfuzz_fuzz
except ImportError:
    _MISSING.append("rapidfuzz")
try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
except ImportError:
    _MISSING.append("vaderSentiment")
try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.decomposition import TruncatedSVD
    from sklearn.metrics.pairwise import cosine_similarity
    import numpy as np
except ImportError:
    _MISSING.append("scikit-learn")
try:
    import spacy
except ImportError:
    _MISSING.append("spacy")

if _MISSING:
    sys.stderr.write(
        "deterministic_extractor.py: missing required package(s): " + ", ".join(_MISSING) + "\n\n"
        "This script needs the 'deterministic-nlp' optional dependency group. Setup (repeat the model install after uv sync):\n\n"
        "    uv sync --project shared/process_toolkit --extra deterministic-nlp\n"
        "    uv run --system-certs --project shared/process_toolkit --extra deterministic-nlp \\\n"
        "        python -m spacy download en_core_web_sm\n\n"
        "Then re-run this script via:\n\n"
        "    uv run --project shared/process_toolkit --extra deterministic-nlp \\\n"
        "        python scripts/deterministic_extractor.py ...\n"
    )
    sys.exit(1)

REPO_ROOT = Path(__file__).resolve().parent.parent

# process_toolkit is importable once this script is run via
# `uv run --project shared/process_toolkit ...` from the repository root
# (see scripts/README.md) -- no sys.path hacking needed for that normal invocation. The
# fallback below only helps a direct `python scripts/deterministic_extractor.py` invocation
# from the repo root.
_PROCESS_TOOLKIT_SRC = REPO_ROOT / "shared" / "process_toolkit" / "src"
if str(_PROCESS_TOOLKIT_SRC) not in sys.path:
    sys.path.insert(0, str(_PROCESS_TOOLKIT_SRC))

from process_toolkit.finops.etl import etl_merge_finops_extractions  # noqa: E402
from process_toolkit.itsm_maturity.etl import etl_merge_itsm_maturity_extractions  # noqa: E402
from process_toolkit.itsm_maturity.taxonomy import ITSM_PRACTICES  # noqa: E402
from process_toolkit.c2m2.etl import etl_merge_c2m2_extractions  # noqa: E402
from process_toolkit.c2m2.taxonomy import C2M2_SPEC  # noqa: E402
from process_toolkit.nist_csf.etl import etl_merge_nist_csf_extractions  # noqa: E402
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC  # noqa: E402

_ITSM_PRACTICES_BY_ID = {p.id: p for p in ITSM_PRACTICES}
_C2M2_ITEMS_BY_ID = {p.id: p for p in C2M2_SPEC.practices}
_NIST_CSF_ITEMS_BY_ID = {p.id: p for p in NIST_CSF_SPEC.practices}
_ALL_PRACTICE_ITEMS_BY_ID = {**_ITSM_PRACTICES_BY_ID, **_C2M2_ITEMS_BY_ID, **_NIST_CSF_ITEMS_BY_ID}

# Legacy 9-domain keys etl_merge_finops_extractions' own `domains.<key>` dict understands
# (see finops/etl.py's own _DOMAIN_DISPLAY_LABELS) -- not an enforced allowlist (that merge
# function accepts any key), just what gives a FinOps domain_finding/domain_recommendation
# target a human-readable display label for free when the user passes a display name
# instead of the exact snake_case key.
_FINOPS_DOMAIN_DISPLAY_TO_KEY = {
    "cost allocation & metadata": "cost_allocation_and_metadata",
    "budgeting & forecasting": "budgeting_and_forecasting",
    "rate optimization": "rate_optimization",
    "workload optimization": "workload_optimization",
    "unit economics & kpis": "unit_economics_and_kpis",
    "organizational governance & culture": "organizational_governance_and_culture",
    "network & data transfer": "network_and_data_transfer",
    "ai & data platforms": "ai_and_data_platforms",
    "sustainability": "sustainability",
    "cloud sustainability": "sustainability",
}

_SCHEMA_TARGET_KINDS = frozenset({
    "observation",
    "recommendation",
    "domain_finding",
    "domain_recommendation",
    "practice_evidence",
    "capability_evidence",
})
_SCHEMA_TARGET_KINDS_BY_SCHEMA = {
    "finops": _SCHEMA_TARGET_KINDS - {"practice_evidence"},
    "itsm_maturity": _SCHEMA_TARGET_KINDS - {"capability_evidence"},
    "c2m2": _SCHEMA_TARGET_KINDS - {"capability_evidence"},
    "nist_csf": _SCHEMA_TARGET_KINDS - {"capability_evidence"},
}

_SEVERITIES = frozenset({"Critical", "High", "Medium", "Low"})
_PRIORITIES = frozenset({"P1", "P2", "P3"})
_EFFORTS = frozenset({"Low", "Medium", "High"})
_SENTIMENT_FILTERS = frozenset({"negative", "positive", "neutral", "any"})

_LSA_RANDOM_STATE = 13  # fixed seed: TruncatedSVD must be deterministic run-to-run.

_MONEY_RE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?\s?(?:[MmKkBb]\b|million|billion|thousand)?(?:\s?/\s?(?:yr|year|mo|month))?"
)
_PERCENT_RE = re.compile(r"\b\d{1,3}(?:\.\d+)?\s?%")


# ---------------------------------------------------------------------------
# Topic config
# ---------------------------------------------------------------------------

@dataclass
class SchemaTarget:
    kind: str
    domain: Optional[str] = None
    id: Optional[str] = None
    severity: str = "Medium"
    priority: str = "P2"
    effort: str = "Medium"


@dataclass
class TopicConfig:
    name: str
    schema_target: SchemaTarget
    seed_phrases: List[str]
    sentiment_filter: str = "any"
    sim_threshold_override: Optional[float] = None
    match_patterns: List[str] = field(default_factory=list)
    inherit_context: bool = False
    include_context_heading: bool = True


def _norm_key(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def load_topics_config(path: str) -> Tuple[Optional[str], List[TopicConfig]]:
    """Loads and validates the --topics-config file (JSON or YAML, detected by
    extension; YAML is a superset of JSON so .json files parse via yaml.safe_load
    too, kept simple rather than branching on extension for the parse itself).

    Raises ValueError with a specific, actionable message on any malformed topic
    rather than silently skipping it or guessing a default -- a misconfigured
    topic silently producing nothing would be much harder to debug than a clear
    failure at load time.
    """
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: top-level content must be a mapping/object, got {type(raw).__name__}")

    organization_name = raw.get("organization_name") or None
    topics_raw = raw.get("topics")
    if not isinstance(topics_raw, list) or not topics_raw:
        raise ValueError(f"{path}: 'topics' must be a non-empty list")

    topics: List[TopicConfig] = []
    for idx, t in enumerate(topics_raw):
        where = f"{path}: topics[{idx}]"
        if not isinstance(t, dict):
            raise ValueError(f"{where} must be a mapping/object")
        name = str(t.get("name") or "").strip()
        if not name:
            raise ValueError(f"{where}.name is required")

        st_raw = t.get("schema_target")
        if not isinstance(st_raw, dict):
            raise ValueError(f"{where}.schema_target must be a mapping/object")
        kind = str(st_raw.get("kind") or "").strip()
        if kind not in _SCHEMA_TARGET_KINDS:
            raise ValueError(
                f"{where}.schema_target.kind={kind!r} must be one of {sorted(_SCHEMA_TARGET_KINDS)}"
            )
        severity = str(st_raw.get("severity") or "Medium").strip()
        if severity not in _SEVERITIES:
            raise ValueError(f"{where}.schema_target.severity={severity!r} must be one of {sorted(_SEVERITIES)}")
        priority = str(st_raw.get("priority") or "P2").strip()
        if priority not in _PRIORITIES:
            raise ValueError(f"{where}.schema_target.priority={priority!r} must be one of {sorted(_PRIORITIES)}")
        effort = str(st_raw.get("effort") or "Medium").strip()
        if effort not in _EFFORTS:
            raise ValueError(f"{where}.schema_target.effort={effort!r} must be one of {sorted(_EFFORTS)}")

        domain = st_raw.get("domain")
        target_id = st_raw.get("id")
        if kind in ("domain_finding", "domain_recommendation") and not domain:
            raise ValueError(f"{where}.schema_target.domain is required for kind={kind!r}")
        if kind == "practice_evidence":
            if not target_id:
                raise ValueError(f"{where}.schema_target.id (a practice/objective/category id, e.g. '3.2', 'ASSET-1', or 'GV.OC') is required for kind='practice_evidence'")
            if str(target_id) not in _ALL_PRACTICE_ITEMS_BY_ID:
                raise ValueError(
                    f"{where}.schema_target.id={target_id!r} is not a recognized ITSM practice, C2M2 objective, or NIST CSF 2.0 category id"
                )
        if kind == "capability_evidence" and not target_id:
            raise ValueError(f"{where}.schema_target.id (a FinOps capability name) is required for kind='capability_evidence'")

        seeds_raw = t.get("seed_phrases") or []
        if not isinstance(seeds_raw, list):
            raise ValueError(f"{where}.seed_phrases must be a list of text phrases")
        seed_phrases = [str(s).strip() for s in seeds_raw if str(s).strip()]
        patterns_raw = t.get("match_patterns")
        if patterns_raw is None:
            patterns_raw = []
        if not isinstance(patterns_raw, list):
            raise ValueError(f"{where}.match_patterns must be a list of regular expressions")
        match_patterns = [str(s).strip() for s in patterns_raw if str(s).strip()]
        has_named_pattern_groups = False
        for pattern in match_patterns:
            try:
                compiled_pattern = re.compile(pattern, re.IGNORECASE)
            except re.error as e:
                raise ValueError(f"{where}.match_patterns contains invalid regex {pattern!r}: {e}") from e
            has_named_pattern_groups = has_named_pattern_groups or bool(compiled_pattern.groupindex)
        inherit_context = t.get("inherit_context", False)
        if not isinstance(inherit_context, bool):
            raise ValueError(f"{where}.inherit_context must be a boolean")
        if inherit_context and not match_patterns:
            raise ValueError(f"{where}.inherit_context requires at least one match pattern")
        include_context_heading = t.get("include_context_heading", not has_named_pattern_groups)
        if not isinstance(include_context_heading, bool):
            raise ValueError(f"{where}.include_context_heading must be a boolean")

        sentiment_filter = str(t.get("sentiment_filter") or "any").strip().lower()
        if sentiment_filter not in _SENTIMENT_FILTERS:
            raise ValueError(f"{where}.sentiment_filter={sentiment_filter!r} must be one of {sorted(_SENTIMENT_FILTERS)}")

        sim_override = t.get("sim_threshold")
        if sim_override is not None:
            try:
                sim_override = float(sim_override)
            except (TypeError, ValueError) as e:
                raise ValueError(f"{where}.sim_threshold must be a number in [0, 1]") from e
            if not math.isfinite(sim_override) or not 0 <= sim_override <= 1:
                raise ValueError(f"{where}.sim_threshold must be a number in [0, 1]")

        # Auto-enrich seed phrases from the taxonomy for practice/capability
        # evidence targets, so the user doesn't have to hand-write every
        # synonym the taxonomy already knows about (aliases, former names,
        # short/long display names) -- a user-supplied seed_phrases list is
        # ADDED to these, never replaced.
        if kind == "practice_evidence":
            prac = _ALL_PRACTICE_ITEMS_BY_ID[str(target_id)]
            seed_phrases = _dedupe_preserve_order(
                seed_phrases + [prac.name, prac.short_name, *prac.aliases, prac.description]
            )
            if not domain:
                domain = prac.domain_key
        elif kind == "capability_evidence" and not seed_phrases and not match_patterns:
            # No taxonomy auto-enrichment attempted here deliberately: FinOps
            # capability ids straddle a legacy 9-domain model and a newer
            # 4-domain/22-capability model (see this file's own module
            # docstring / docs/CONSULTANT_FEATURE_REVIEW_AND_ROADMAP.md),
            # and guessing wrong would silently misfile evidence under the
            # wrong capability -- require the user to supply seeds explicitly.
            raise ValueError(f"{where}.seed_phrases must be non-empty for kind='capability_evidence' (no taxonomy auto-enrichment for FinOps capabilities)")

        if not seed_phrases and not match_patterns:
            raise ValueError(f"{where} must define at least one seed phrase or match pattern")

        topics.append(TopicConfig(
            name=name,
            schema_target=SchemaTarget(
                kind=kind, domain=str(domain) if domain else None,
                id=str(target_id) if target_id else None,
                severity=severity, priority=priority, effort=effort,
            ),
            seed_phrases=seed_phrases,
            sentiment_filter=sentiment_filter,
            sim_threshold_override=sim_override,
            match_patterns=match_patterns,
            inherit_context=inherit_context,
            include_context_heading=include_context_heading,
        ))

    return organization_name, topics


def _dedupe_preserve_order(items: Sequence[str]) -> List[str]:
    seen = set()
    out = []
    for item in items:
        k = _norm_key(item)
        if k and k not in seen:
            seen.add(k)
            out.append(item)
    return out


def _validate_topic_schema_compatibility(topics: List[TopicConfig], schema_type: str) -> None:
    allowed_kinds = _SCHEMA_TARGET_KINDS_BY_SCHEMA[schema_type]
    incompatible = [
        f"{topic.name!r} ({topic.schema_target.kind})"
        for topic in topics
        if topic.schema_target.kind not in allowed_kinds
    ]
    if incompatible:
        raise ValueError(
            f"--schema-type {schema_type!r} does not support schema_target.kind for: "
            + ", ".join(incompatible)
        )
    if schema_type in ("itsm_maturity", "c2m2", "nist_csf"):
        valid_ids = {
            "itsm_maturity": _ITSM_PRACTICES_BY_ID,
            "c2m2": _C2M2_ITEMS_BY_ID,
            "nist_csf": _NIST_CSF_ITEMS_BY_ID,
        }[schema_type]
        bad_ids = [
            f"{topic.name!r} (id={topic.schema_target.id!r})"
            for topic in topics
            if topic.schema_target.kind == "practice_evidence" and str(topic.schema_target.id) not in valid_ids
        ]
        if bad_ids:
            raise ValueError(
                f"--schema-type {schema_type!r} does not recognize practice_evidence id for: "
                + ", ".join(bad_ids)
            )


# ---------------------------------------------------------------------------
# Document loading -- raw files OR a pre-chunked JSON (list of {"text",
# "source_file", "location"} dicts, e.g. already produced by this toolkit's
# own document/XLSX readers upstream of this script).
# ---------------------------------------------------------------------------

@dataclass
class TextBlock:
    source_file: str
    location: str
    text: str


def _read_pdf(path: str, source_file: Optional[str] = None) -> List[TextBlock]:
    import pypdf
    blocks = []
    try:
        reader = pypdf.PdfReader(path)
        for i, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                blocks.append(TextBlock(source_file or os.path.basename(path), f"Page {i}", txt))
    except Exception as e:
        logger.warning("Could not read PDF input (error=%s).", type(e).__name__)
    return blocks


def _read_docx(path: str, source_file: Optional[str] = None) -> List[TextBlock]:
    import docx
    blocks = []
    try:
        doc = docx.Document(path)
        for i, p in enumerate(doc.paragraphs, start=1):
            if p.text.strip():
                blocks.append(TextBlock(source_file or os.path.basename(path), f"Paragraph {i}", p.text.strip()))
        for t_idx, tbl in enumerate(doc.tables, start=1):
            for r_idx, row in enumerate(tbl.rows, start=1):
                cells = [
                    f"Column {c_idx}: {cell.text.strip()}"
                    for c_idx, cell in enumerate(row.cells, start=1)
                    if cell.text.strip()
                ]
                if cells:
                    blocks.append(TextBlock(source_file or os.path.basename(path), f"Table {t_idx} Row {r_idx}", " | ".join(cells)))
    except Exception as e:
        logger.warning("Could not read DOCX input (error=%s).", type(e).__name__)
    return blocks


def _read_pptx(path: str, source_file: Optional[str] = None) -> List[TextBlock]:
    import pptx
    blocks = []
    try:
        prs = pptx.Presentation(path)
        for i, slide in enumerate(prs.slides, start=1):
            lines = []
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text_frame.text.strip():
                    lines.append(shape.text_frame.text.strip())
                if shape.has_table:
                    for row in shape.table.rows:
                        cells = [
                            f"Column {c_idx}: {cell.text.strip()}"
                            for c_idx, cell in enumerate(row.cells, start=1)
                            if cell.text.strip()
                        ]
                        if cells:
                            lines.append(" | ".join(cells))
            if lines:
                blocks.append(TextBlock(source_file or os.path.basename(path), f"Slide {i}", "\n".join(lines)))
    except Exception as e:
        logger.warning("Could not read PPTX input (error=%s).", type(e).__name__)
    return blocks


def _read_xlsx(path: str, source_file: Optional[str] = None) -> List[TextBlock]:
    import openpyxl
    blocks = []
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            for r_idx, row in enumerate(ws.iter_rows(), start=1):
                cells = [
                    f"{cell.coordinate}: {str(cell.value).strip()}"
                    for cell in row
                    if cell.value is not None and str(cell.value).strip()
                ]
                if cells:
                    blocks.append(TextBlock(source_file or os.path.basename(path), f"{ws.title}!Row{r_idx}", " | ".join(cells)))
        wb.close()
    except Exception as e:
        logger.warning("Could not read XLSX input (error=%s).", type(e).__name__)
    return blocks


def _read_xls(path: str, source_file: Optional[str] = None) -> List[TextBlock]:
    import xlrd
    blocks = []
    try:
        workbook = xlrd.open_workbook(path)
        for sheet in workbook.sheets():
            for r_idx in range(sheet.nrows):
                cells = [
                    f"Column {c_idx}: {str(value).strip()}"
                    for c_idx, value in enumerate(sheet.row_values(r_idx), start=1)
                    if value is not None and str(value).strip()
                ]
                if cells:
                    blocks.append(TextBlock(source_file or os.path.basename(path), f"{sheet.name}!Row{r_idx + 1}", " | ".join(cells)))
    except Exception as e:
        logger.warning("Could not read XLS input (error=%s).", type(e).__name__)
    return blocks


def _read_csv(path: str, source_file: Optional[str] = None) -> List[TextBlock]:
    blocks = []
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            sample = f.read(8192)
            f.seek(0)
            if Path(path).suffix.lower() == ".tsv":
                dialect = csv.excel_tab
            else:
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                except csv.Error:
                    dialect = csv.excel
            reader = csv.reader(f, dialect)
            for r_idx, row in enumerate(reader, start=1):
                cells = [
                    f"Column {c_idx}: {cell.strip()}"
                    for c_idx, cell in enumerate(row, start=1)
                    if cell and cell.strip()
                ]
                if cells:
                    blocks.append(TextBlock(source_file or os.path.basename(path), f"Row {r_idx}", " | ".join(cells)))
    except Exception as e:
        logger.warning("Could not read CSV input (error=%s).", type(e).__name__)
    return blocks


def _read_plain_text(path: str, source_file: Optional[str] = None) -> List[TextBlock]:
    blocks = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        for i, para in enumerate((p.strip() for p in text.split("\n\n")), start=1):
            if para:
                blocks.append(TextBlock(source_file or os.path.basename(path), f"Paragraph {i}", para))
    except Exception as e:
        logger.warning("Could not read text input (error=%s).", type(e).__name__)
    return blocks


def _read_markdown(path: str, source_file: str) -> List[TextBlock]:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        logger.warning("Could not read Markdown input (error=%s).", type(e).__name__)
        return []
    headings: List[str] = []
    blocks: List[TextBlock] = []
    paragraph: List[str] = []

    def flush() -> None:
        if paragraph:
            location = " / ".join(headings) if headings else "Markdown body"
            body = " ".join(line.strip() for line in paragraph if line.strip())
            if body:
                context = f"{location}: {body}" if headings else body
                blocks.append(TextBlock(source_file, location, context))
            paragraph.clear()

    for line in text.splitlines():
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            flush()
            level = len(heading.group(1))
            headings = headings[: level - 1]
            headings.append(heading.group(2).strip())
        elif not line.strip():
            flush()
        else:
            paragraph.append(line)
    flush()
    return blocks


def _read_rtf(path: str, source_file: str) -> List[TextBlock]:
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        logger.warning("Could not read RTF input (error=%s).", type(e).__name__)
        return []
    return _read_text_content(_strip_rtf_controls(raw), source_file)


def _strip_rtf_controls(text: str) -> str:
    text = re.sub(r"\\par[d]?", "\n", text)
    text = re.sub(r"\\'[0-9a-fA-F]{2}", "", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = re.sub(r"\\[^a-zA-Z]", "", text)
    return re.sub(r"[{}]", "", text).strip()


_FILE_READERS = {
    ".pdf": _read_pdf,
    ".docx": _read_docx,
    ".pptx": _read_pptx,
    ".xlsx": _read_xlsx,
    ".xls": _read_xls,
    ".csv": _read_csv,
    ".tsv": _read_csv,
    ".txt": _read_plain_text,
    ".md": _read_markdown,
    ".rtf": _read_rtf,
}


def _load_prechunked_json(path: str, source_file: Optional[str] = None) -> Optional[List[TextBlock]]:
    """Recognizes a pre-chunked JSON file: either a flat list of
    {"text", "source_file"?, "location"?} dicts, or {"chunks": [...]} wrapping
    the same. Returns None (not a recognized shape) so the caller falls back
    to treating it as a document to read for its own text content instead --
    never silently misinterprets an unrelated JSON file as a chunk list."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    candidates = data.get("chunks") if isinstance(data, dict) else data
    if not isinstance(candidates, list) or not candidates:
        return None
    if not all(isinstance(c, dict) and isinstance(c.get("text"), str) for c in candidates):
        return None
    return [
        TextBlock(
            source_file=str(c.get("source_file") or source_file or os.path.basename(path)),
            location=str(c.get("location") or c.get("chunk_id") or f"chunk {i}"),
            text=c["text"],
        )
        for i, c in enumerate(candidates, start=1)
    ]


def _json_text_blocks(obj: Any, source_file: str) -> List[TextBlock]:
    """Turn arbitrary JSON trees into labeled text units without assuming a schema."""
    blocks: List[TextBlock] = []

    def visit(value: Any, path: str) -> None:
        if isinstance(value, dict):
            scalar_fields = []
            for key, child in value.items():
                if child is None or isinstance(child, (dict, list)):
                    continue
                rendered = str(child).strip()
                if rendered:
                    scalar_fields.append(f"{key}: {rendered}")
            if scalar_fields:
                blocks.append(TextBlock(source_file, f"JSON {path or '$'}", " | ".join(scalar_fields)))
            for key, child in value.items():
                if isinstance(child, (dict, list)):
                    visit(child, f"{path}.{key}" if path else f"$.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                child_path = f"{path}[{index}]" if path else f"$[{index}]"
                if isinstance(child, (dict, list)):
                    visit(child, child_path)
                elif child is not None:
                    rendered = str(child).strip()
                    if rendered:
                        blocks.append(TextBlock(source_file, f"JSON {child_path}", rendered))
        elif value is not None:
            rendered = str(value).strip()
            if rendered:
                blocks.append(TextBlock(source_file, f"JSON {path or '$'}", rendered))

    visit(obj, "$")
    return blocks


def _read_structured_text(path: str, source_file: str) -> List[TextBlock]:
    """Parse common text-serialized trees (JSON/YAML/XML) into labeled leaf records."""
    suffix = Path(path).suffix.lower()
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            text = f.read()
        if suffix in (".yaml", ".yml"):
            return _yaml_text_blocks(text, source_file)
        if suffix == ".toml":
            return _json_text_blocks(tomllib.loads(text), source_file)
        if suffix == ".ini":
            parser = configparser.ConfigParser()
            parser.read_string(text)
            return _json_text_blocks({section: dict(parser[section]) for section in parser.sections()}, source_file)
        if suffix == ".xml":
            return _xml_text_blocks(ET.fromstring(text), source_file)
        return []
    except Exception as e:
        logger.warning(
            "Could not parse structured text; trying plain-text extraction (error=%s).",
            type(e).__name__,
        )
        return []


def _yaml_text_blocks(text: str, source_file: str) -> List[TextBlock]:
    blocks: List[TextBlock] = []
    for document_index, value in enumerate(yaml.safe_load_all(text), start=1):
        for block in _json_text_blocks(value, source_file):
            blocks.append(TextBlock(
                source_file,
                f"YAML document {document_index} {block.location}",
                block.text,
            ))
    return blocks


def _xml_text_blocks(root: ET.Element, source_file: str) -> List[TextBlock]:
    blocks: List[TextBlock] = []

    def visit(
        element: ET.Element,
        path_parts: List[str],
        sibling_index: int,
        inherited_context: List[str],
    ) -> None:
        tag = element.tag.rsplit("}", 1)[-1]
        current = path_parts + [f"{tag}[{sibling_index}]"]
        fields = inherited_context + [f"{tag}.{key}: {value}" for key, value in element.attrib.items()]
        content = " ".join(part.strip() for part in element.itertext() if part.strip())
        if content:
            fields.append(f"{tag}: {content}")
        if fields:
            blocks.append(TextBlock(source_file, "XML /" + "/".join(current), " | ".join(fields)))
        child_context = inherited_context + [f"{tag}.{key}: {value}" for key, value in element.attrib.items()]
        sibling_counts: Dict[str, int] = {}
        for child in element:
            child_tag = child.tag.rsplit("}", 1)[-1]
            sibling_counts[child_tag] = sibling_counts.get(child_tag, 0) + 1
            visit(child, current, sibling_counts[child_tag], child_context)

    visit(root, [], 1, [])
    return blocks


class _HTMLTextParser(HTMLParser):
    _BLOCK_TAGS = frozenset({
        "address", "article", "blockquote", "br", "dd", "div", "dl", "dt",
        "h1", "h2", "h3", "h4", "h5", "h6", "li", "p", "section", "td", "th", "tr",
    })
    _IGNORED_TAGS = frozenset({"script", "style", "noscript", "svg"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self.blocks: List[str] = []
        self._ignored_depth = 0
        self._table_cells: List[str] = []
        self._cell_parts: List[str] = []
        self._in_cell = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._IGNORED_TAGS:
            self._ignored_depth += 1
        if tag in ("td", "th"):
            self._cell_parts = []
            self._in_cell = True
        if tag in self._BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in self._IGNORED_TAGS and self._ignored_depth:
            self._ignored_depth -= 1
        if tag in ("td", "th") and self._cell_parts:
            cell = " ".join(self._cell_parts).strip()
            self._table_cells.append(cell)
            self._cell_parts = []
            self._in_cell = False
        elif tag in ("td", "th"):
            self._table_cells.append("")
            self._in_cell = False
        if tag == "tr":
            if any(self._table_cells):
                self.blocks.append(" | ".join(
                    f"Column {index}: {cell}"
                    for index, cell in enumerate(self._table_cells, start=1)
                    if cell
                ))
                self._table_cells = []
        if tag in self._BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._ignored_depth and data.strip():
            text = data.strip()
            if self._in_cell:
                self._cell_parts.append(text)
            else:
                self.parts.append(text)

    def _flush(self) -> None:
        if self.parts:
            text = " ".join(self.parts).strip()
            if text:
                self.blocks.append(text)
            self.parts.clear()


def _read_html(path: str, source_file: str) -> List[TextBlock]:
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            return _html_text_blocks(f.read(), source_file)
    except OSError as e:
        logger.warning("Could not read HTML input (error=%s).", type(e).__name__)
        return []


def _html_text_blocks(text: str, source_file: str) -> List[TextBlock]:
    parser = _HTMLTextParser()
    parser.feed(text)
    parser._flush()
    return [
        TextBlock(source_file, f"HTML block {index}", block)
        for index, block in enumerate(parser.blocks, start=1)
    ]


def _read_unknown_text(path: str, source_file: str) -> List[TextBlock]:
    """Read unregistered UTF text formats, but reject binary-looking payloads."""
    try:
        payload = Path(path).read_bytes()
    except OSError as e:
        logger.warning("Could not read unregistered input (error=%s).", type(e).__name__)
        return []
    if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = payload.decode("utf-16")
        except UnicodeDecodeError:
            logger.info("Skipping non-text input.")
            return []
    else:
        if b"\x00" in payload:
            logger.info("Skipping binary or unsupported input.")
            return []
        try:
            text = payload.decode("utf-8-sig")
        except UnicodeDecodeError:
            logger.info("Skipping non-UTF text input.")
            return []
    printable = sum(char.isprintable() or char.isspace() for char in text)
    if text and printable / len(text) < 0.9:
        logger.info("Skipping binary or unsupported input.")
        return []
    stripped = text.lstrip()
    if stripped.lower().startswith(r"{\rtf"):
        return _read_text_content(_strip_rtf_controls(text), source_file)
    if stripped.startswith(("{", "[")):
        try:
            return _json_text_blocks(json.loads(text), source_file)
        except json.JSONDecodeError:
            if stripped.startswith("["):
                try:
                    return _json_text_blocks(tomllib.loads(text), source_file)
                except tomllib.TOMLDecodeError:
                    pass
    if stripped.startswith("<"):
        try:
            return _xml_text_blocks(ET.fromstring(text), source_file)
        except ET.ParseError:
            return _html_text_blocks(text, source_file)
    if (
        stripped.startswith("---")
        or re.match(r"^[A-Za-z0-9_.-]+\s*:", stripped)
        or re.match(r"(?m)^\s*-\s+[A-Za-z0-9_.-]+\s*:", stripped)
    ):
        try:
            parsed_blocks = _yaml_text_blocks(text, source_file)
            if parsed_blocks:
                return parsed_blocks
        except yaml.YAMLError:
            pass
    return _read_text_content(text, source_file)


def _read_text_content(text: str, source_file: str) -> List[TextBlock]:
    blocks = []
    for i, para in enumerate((p.strip() for p in text.split("\n\n")), start=1):
        if para:
            blocks.append(TextBlock(source_file, f"Paragraph {i}", para))
    return blocks


def _hidden_path(path: Path) -> bool:
    return any(part.startswith(".") for part in path.parts)


def load_text_blocks(input_dir: str) -> List[TextBlock]:
    """Load multiple, recursively nested documents and retain source structure in evidence.

    Known binary formats use their native readers. Structured text is parsed as a generic
    tree, and unregistered UTF-8/UTF-16 text formats are read without requiring an extension
    allowlist. Binary or unreadable files are reported and skipped.
    """
    path = Path(input_dir)
    if not path.exists():
        raise FileNotFoundError(f"--input-dir does not exist: {input_dir}")

    files = [path] if path.is_file() else sorted(
        p for p in path.rglob("*") if p.is_file() and not _hidden_path(p.relative_to(path))
    )
    blocks: List[TextBlock] = []
    for fp in files:
        ext = fp.suffix.lower()
        source_file = fp.name if path.is_file() else str(fp.relative_to(path))
        if ext == ".json":
            prechunked = _load_prechunked_json(str(fp), source_file)
            if prechunked is not None:
                blocks.extend(prechunked)
                continue
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                blocks.extend(_json_text_blocks(obj, source_file))
            except Exception as e:
                logger.warning(
                    "Could not parse JSON input; trying generic text extraction (error=%s).",
                    type(e).__name__,
                )
                blocks.extend(_read_unknown_text(str(fp), source_file))
            continue
        if ext in (".yaml", ".yml", ".xml", ".toml", ".ini"):
            structured = _read_structured_text(str(fp), source_file)
            if structured:
                blocks.extend(structured)
                continue
        if ext in (".html", ".htm"):
            blocks.extend(_read_html(str(fp), source_file))
            continue
        reader = _FILE_READERS.get(ext)
        if reader is None:
            blocks.extend(_read_unknown_text(str(fp), source_file))
            continue
        blocks.extend(reader(str(fp), source_file))

    return blocks


def _location_kind(location: str) -> str:
    lowered = location.lower()
    if "table" in lowered or re.search(r"\brow\s*\d+\b", lowered):
        return "table_row"
    if "slide" in lowered:
        return "slide"
    if "page" in lowered:
        return "page"
    if "paragraph" in lowered:
        return "paragraph"
    if lowered.startswith(("json ", "yaml ", "xml ", "toml ", "ini ")):
        return "structured_value"
    return "text_block"


def _table_column_count(text: str) -> int:
    labeled_columns = re.findall(r"\bColumn\s*\d+\s*:", text, flags=re.IGNORECASE)
    if labeled_columns:
        return len(labeled_columns)
    cell_labels = re.findall(r"\b[A-Z]{1,3}\d+\s*:", text)
    if cell_labels:
        return len(cell_labels)
    if "|" in text:
        return len(text.split("|"))
    return 0


def _structure_line_descriptor(line: str, topics: List[TopicConfig]) -> Optional[Dict[str, Any]]:
    topic = _context_topic_for_line(line, topics)
    if topic:
        fields = sorted(_matching_pattern_groups(line, topic.match_patterns))
        return {
            "kind": "topic_anchor",
            "topic": topic.name,
            "captured_fields": fields,
        }

    if _table_column_count(line) > 1:
        return {"kind": "table_row"}

    if re.search(
        r"\b(?:Crawl|Walk|Run|Not assessed)\s+"
        r"(?:Low|Medium|High)(?:\s+confidence)?\s*$",
        line,
        flags=re.IGNORECASE,
    ):
        return {"kind": "rating_row"}

    if _is_section_heading(line):
        markdown_heading = re.match(r"^\s{0,3}#{1,6}\s+(.+)$", line)
        numbered = re.match(r"^(\d+(?:\.\d+)*)\.?\s+", line.strip())
        descriptor: Dict[str, Any] = {
            "kind": "section_heading",
            "heading_type": "numbered" if numbered else "markdown" if markdown_heading else "unlabeled",
        }
        if numbered or markdown_heading:
            descriptor["heading"] = (
                markdown_heading.group(1).strip()
                if markdown_heading
                else line.strip()
            )
        if numbered:
            descriptor["level"] = len(numbered.group(1).split("."))
        elif markdown_heading:
            descriptor["level"] = len(re.match(r"^\s{0,3}(#+)", line).group(1))
        return descriptor
    return None


def _build_structure_report(blocks: List[TextBlock], topics: Optional[List[TopicConfig]] = None) -> Dict[str, Any]:
    topics = topics or []
    documents: Dict[str, List[TextBlock]] = {}
    for block in blocks:
        documents.setdefault(block.source_file, []).append(block)

    document_reports = []
    for document_index, (_, document_blocks) in enumerate(sorted(documents.items()), start=1):
        block_types: Dict[str, int] = {}
        table_row_count = 0
        headings = []
        block_reports = []
        for block_index, block in enumerate(document_blocks, start=1):
            location_kind = _location_kind(block.location)
            descriptors = []
            lines = [line.strip() for line in block.text.splitlines() if line.strip()]
            for line_index, line in enumerate(lines, start=1):
                descriptor = _structure_line_descriptor(line, topics)
                if descriptor:
                    descriptor["line_index"] = line_index
                    descriptor["block_index"] = block_index
                    descriptors.append(descriptor)
                    if descriptor["kind"] == "section_heading":
                        headings.append(descriptor)
            block_type = "table_row" if location_kind == "table_row" else location_kind
            if block_type == "table_row":
                table_row_count += 1
            block_types[block_type] = block_types.get(block_type, 0) + 1
            block_report: Dict[str, Any] = {
                "block_index": block_index,
                "kind": block_type,
                "line_count": len(lines),
            }
            column_count = _table_column_count(block.text)
            if column_count:
                block_report["column_count"] = column_count
            if descriptors:
                block_report["recognized_structure"] = descriptors
            block_reports.append(block_report)

        document_reports.append({
            "document_index": document_index,
            "block_count": len(document_blocks),
            "block_types": block_types,
            "table_row_count": table_row_count,
            "headings": headings,
            "blocks": block_reports,
        })

    return {
        "document_count": len(documents),
        "block_count": len(blocks),
        "documents": document_reports,
    }


def _log_structure_report(report: Dict[str, Any]) -> None:
    logger.debug(
        "Recognized document structure: documents=%d blocks=%d",
        report["document_count"],
        report["block_count"],
    )
    for document in report["documents"]:
        logger.debug(
            "Structure document=%d blocks=%d block_types=%s table_rows=%d",
            document["document_index"],
            document["block_count"],
            document["block_types"],
            document["table_row_count"],
        )
        for block in document["blocks"]:
            logger.debug(
                "Structure document=%d block=%d kind=%s lines=%d columns=%d",
                document["document_index"],
                block["block_index"],
                block["kind"],
                block["line_count"],
                block.get("column_count", 0),
            )
            for descriptor in block.get("recognized_structure", []):
                if descriptor["kind"] == "section_heading":
                    if "heading" in descriptor:
                        logger.debug(
                            "Structure document=%d block=%d recognized=section_heading "
                            "level=%s heading=%r",
                            document["document_index"],
                            block["block_index"],
                            descriptor.get("level", "unlabeled"),
                            descriptor["heading"],
                        )
                    else:
                        logger.debug(
                            "Structure document=%d block=%d recognized=section_heading "
                            "heading_type=unlabeled",
                            document["document_index"],
                            block["block_index"],
                        )
                elif descriptor["kind"] == "topic_anchor":
                    logger.debug(
                        "Structure document=%d block=%d recognized=topic_anchor topic=%r captured_fields=%s",
                        document["document_index"],
                        block["block_index"],
                        descriptor["topic"],
                        descriptor["captured_fields"],
                    )
                else:
                    logger.debug(
                        "Structure document=%d block=%d recognized=%s",
                        document["document_index"],
                        block["block_index"],
                        descriptor["kind"],
                    )


def _write_structure_report(
    path: str,
    blocks: List[TextBlock],
    topics: Optional[List[TopicConfig]] = None,
) -> None:
    report = _build_structure_report(blocks, topics)
    report_path = Path(path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Sentence corpus + NLP pipeline
# ---------------------------------------------------------------------------

@dataclass
class Sentence:
    text: str
    source_file: str
    location: str
    sent_index_in_block: int
    spacy_span: Any  # spacy.tokens.Span -- kept for the SVO/entity pass, never serialized
    context_topic_name: Optional[str] = None
    context_boundary: bool = False


def _context_topic_for_line(line: str, topics: List[TopicConfig]) -> Optional[TopicConfig]:
    matches = [
        topic for topic in topics
        if topic.inherit_context and _matching_patterns(line, topic.match_patterns)
    ]
    if len(matches) > 1:
        logger.warning(
            "Ambiguous contextual heading (characters=%d) matched topics %s; not assigning context.",
            len(line),
            [topic.name for topic in matches],
        )
        return None
    return matches[0] if matches else None


def _is_section_heading(line: str) -> bool:
    stripped = line.strip()
    if re.match(r"^\d+(?:\.\d+)*\.?\s+\S", stripped):
        return True
    if ":" in stripped or re.search(r"[.!?;]", stripped):
        return False
    words = re.findall(r"[A-Za-z][A-Za-z0-9&/-]*", stripped)
    minor_words = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}
    return len(words) <= 10 and bool(words) and (
        stripped.istitle()
        or stripped.isupper()
        or all(word[0].isupper() or word.lower() in minor_words for word in words)
        or (
            len(words) <= 3
            and words[0][0].isupper()
            and all(word == word.lower() for word in words[1:])
        )
    )


def build_sentence_corpus(
    blocks: List[TextBlock],
    nlp: Any,
    min_chars: int,
    topics: Optional[List[TopicConfig]] = None,
) -> List[Sentence]:
    """Runs spaCy's full pipeline ONCE per text block (batched via nlp.pipe for
    throughput) and splits each parsed Doc into Sentences -- the same parse is
    later reused for SVO distillation, so a matched sentence is never
    re-parsed.

    Topics opting into inherited context use matching lines as section anchors.
    Their following lines are retained together until the next matching anchor
    or a document heading, so generic labels and paragraphs stay with their
    configured topic without hardcoding report-specific vocabulary.
    """
    contextual_topics = [topic for topic in topics or [] if topic.inherit_context]
    contextual_files = {
        block.source_file
        for block in blocks
        if any(
            _context_topic_for_line(line.strip(), contextual_topics)
            for line in block.text.splitlines()
        )
    }

    if not contextual_files:
        sentences: List[Sentence] = []
        texts = [b.text for b in blocks]
        for block, doc in zip(blocks, nlp.pipe(texts, batch_size=32)):
            for i, sent in enumerate(doc.sents):
                txt = sent.text.strip()
                if len(txt) < min_chars:
                    continue
                sentences.append(Sentence(txt, block.source_file, block.location, i, sent))
        return sentences

    Piece = Tuple[TextBlock, str, Optional[str], bool]
    pieces: List[Piece] = []
    active_topic: Optional[TopicConfig] = None
    body_lines: List[str] = []
    body_start_block: Optional[TextBlock] = None
    current_source: Optional[str] = None

    def flush_body() -> None:
        nonlocal body_lines, body_start_block
        if active_topic and body_lines and body_start_block:
            text = "\n".join(body_lines).strip()
            if text:
                pieces.append((body_start_block, text, active_topic.name, False))
        body_lines = []
        body_start_block = None

    for block in blocks:
        if block.source_file != current_source:
            flush_body()
            active_topic = None
            current_source = block.source_file

        if block.source_file not in contextual_files:
            pieces.append((block, block.text, None, False))
            continue

        normal_lines: List[str] = []

        def flush_normal() -> None:
            if normal_lines:
                text = "\n".join(normal_lines).strip()
                if text:
                    pieces.append((block, text, None, False))
                normal_lines.clear()

        for raw_line in block.text.splitlines():
            line = raw_line.strip()
            if not line:
                if active_topic and body_lines:
                    if body_lines[-1]:
                        body_lines.append("")
                else:
                    normal_lines.append("")
                continue

            anchor_topic = _context_topic_for_line(line, contextual_topics)
            if anchor_topic:
                flush_normal()
                flush_body()
                pieces.append((block, line, anchor_topic.name, True))
                active_topic = anchor_topic
                continue

            if _is_section_heading(line):
                flush_normal()
                flush_body()
                active_topic = None
                continue

            if active_topic:
                if body_start_block is None:
                    body_start_block = block
                body_lines.append(line)
            else:
                normal_lines.append(line)

        flush_normal()

    flush_body()

    sentences: List[Sentence] = []
    texts = [text for _, text, _, _ in pieces]
    indices_by_location: Dict[Tuple[str, str], int] = {}
    for (block, text, context_topic_name, context_boundary), doc in zip(
        pieces, nlp.pipe(texts, batch_size=32),
    ):
        if context_topic_name:
            stripped = text.strip()
            if not stripped:
                continue
            key = (block.source_file, block.location)
            sentence_index = indices_by_location.get(key, 0)
            indices_by_location[key] = sentence_index + 1
            sentences.append(Sentence(
                stripped, block.source_file, block.location, sentence_index, doc[:],
                context_topic_name, context_boundary,
            ))
            continue

        for sent in doc.sents:
            txt = sent.text.strip()
            if len(txt) < min_chars:
                continue
            key = (block.source_file, block.location)
            sentence_index = indices_by_location.get(key, 0)
            indices_by_location[key] = sentence_index + 1
            sentences.append(Sentence(txt, block.source_file, block.location, sentence_index, sent))
    return sentences


@dataclass
class MatchedStatement:
    topic: TopicConfig
    sentence: Sentence
    lsa_score: float
    fuzzy_score: float
    pattern_score: float
    matched_patterns: List[str]
    combined_score: float
    sentiment_compound: float
    gist: str
    entities: List[Tuple[str, str]]
    extracted_money: List[str]
    extracted_percentages: List[str]


def _compute_lsa_scores(
    sentences: List[Sentence], topics: List[TopicConfig],
) -> Dict[int, List[float]]:
    """Returns {topic_index: [lsa_cosine_score per sentence]} via one shared
    TF-IDF + TruncatedSVD (LSA) space fit over [all sentences + all topics'
    joined seed phrases] together, so every similarity is comparable in the
    same latent space rather than each topic getting its own incomparable
    vectorizer."""
    sentence_texts = [s.text for s in sentences]
    topic_texts = [" ".join(t.seed_phrases) for t in topics]
    corpus = sentence_texts + topic_texts
    if not corpus:
        return {i: [] for i in range(len(topics))}

    vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=1, stop_words="english")
    tfidf_matrix = vectorizer.fit_transform(corpus)

    # TruncatedSVD needs n_components < n_features; fall back to raw TF-IDF
    # cosine similarity (skip the LSA dimensionality reduction) for tiny
    # corpora where that bound can't be satisfied, rather than erroring out
    # on a small/smoke-test input.
    n_features = tfidf_matrix.shape[1]
    n_components = min(100, max(1, n_features - 1))
    if n_components >= 1 and n_features > n_components:
        svd = TruncatedSVD(n_components=n_components, random_state=_LSA_RANDOM_STATE)
        reduced = svd.fit_transform(tfidf_matrix)
    else:
        reduced = tfidf_matrix.toarray()

    n_sent = len(sentence_texts)
    sentence_vecs = reduced[:n_sent]
    topic_vecs = reduced[n_sent:]

    scores: Dict[int, List[float]] = {}
    for t_idx in range(len(topics)):
        if sentence_vecs.shape[0] == 0:
            scores[t_idx] = []
            continue
        sims = cosine_similarity(topic_vecs[t_idx : t_idx + 1], sentence_vecs)[0]
        scores[t_idx] = [float(max(0.0, min(1.0, s))) for s in sims]
    return scores


def _fuzzy_score(sentence_text: str, seed_phrases: List[str]) -> float:
    """Max rapidfuzz token_set_ratio across the topic's seed phrases,
    normalized to [0, 1] -- catches near-miss terminology (abbreviations,
    reordered phrasing, minor typos) that pure TF-IDF/LSA vector similarity
    can miss entirely when a phrase shares few literal tokens."""
    if not seed_phrases:
        return 0.0
    return max(_rapidfuzz_fuzz.token_set_ratio(sentence_text, seed) for seed in seed_phrases) / 100.0


def _matching_patterns(sentence_text: str, patterns: List[str]) -> List[str]:
    return [
        pattern for pattern in patterns
        if re.search(pattern, sentence_text, flags=re.IGNORECASE)
    ]


def _matching_pattern_groups(text: str, patterns: List[str]) -> Dict[str, str]:
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            captured = {
                name: value.strip()
                for name, value in match.groupdict().items()
                if value and value.strip()
            }
            if captured:
                return captured
    return {}


def _sentiment_passes(compound: float, sentiment_filter: str, threshold: float) -> bool:
    if sentiment_filter == "any":
        return True
    if sentiment_filter == "negative":
        return compound <= -threshold
    if sentiment_filter == "positive":
        return compound >= threshold
    if sentiment_filter == "neutral":
        return -threshold < compound < threshold
    return True  # unreachable given load_topics_config's own validation


_NEGATION_DEPS = {"neg"}
_SUBJECT_DEPS = {"nsubj", "nsubjpass"}
# acomp ("remains ELEVATED") is included alongside the usual object relations
# since for linking verbs (remain/be/become/seem) the adjectival complement,
# not a direct object, carries the sentence's actual claim.
_OBJECT_DEPS = {"dobj", "pobj", "attr", "oprd", "acomp"}
_PHRASE_MOD_DEPS = {"compound", "amod", "nummod", "poss"}


def _phrase(token: Any) -> str:
    """Expands a single head token (e.g. the "rate" in "change failure rate",
    or the "side" in "the positive side") into its full noun/adjective phrase
    by prepending its own compound/amod/nummod/poss children in left-to-right
    order -- a single head token alone collapsed exactly this kind of
    multi-word business term down to one word (e.g. "change failure rate"
    became just "rate"), which made several real gists unreadable."""
    mods = sorted((t for t in token.children if t.dep_ in _PHRASE_MOD_DEPS), key=lambda t: t.i)
    parts = [t.text for t in mods] + [token.text]
    return " ".join(parts)


def _tabular_row_gist(text: str, max_chars: int = 180) -> Optional[str]:
    """CONFIRMED AS A REAL BUG: every TextBlock reader for tabular sources
    (_read_docx's own tables, _read_pptx's own tables, _read_xlsx, _read_csv)
    joins a row's cells with " | " -- a real-world report is often HEAVILY
    table-based (domain evaluation matrices, recommendation backlogs), and
    running SVO dependency-parse distillation on a table row (which has no
    real subject/verb grammar at all) produced garbled, truncated nonsense
    like "| Desk Lead workflow" instead of the row's own already-concise,
    already-structured content. A row needs truncation, not grammatical
    paraphrasing -- skip distill_svo_gist entirely for anything carrying this
    toolkit's own tabular join delimiter and use the row text (lightly
    truncated) as-is."""
    if " | " not in text:
        return None
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rsplit(" ", 1)[0] + "…"


def _truncate_word_boundary(text: str, max_chars: int) -> str:
    """Truncates `text` at the last whole word that fits in `max_chars`,
    appending an ellipsis -- a plain `text[:max_chars]` slice (the original
    implementation of every title= field below) cut mid-word constantly,
    since a gist's length has no relationship to the 120-char title budget."""
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:-|")
    return f"{cut}…" if cut else text[: max_chars - 1] + "…"


def distill_svo_gist(span: Any) -> str:
    """Reconstructs a concise, telegraphic Subject-[not]-Verb-Object gist from
    a spaCy dependency parse -- a classical-NLP "paraphrase" that keeps the
    sentence's core claim traceable without copying the full (possibly
    multi-clause) sentence verbatim into the final report.

    Falls back to the first ~12 tokens of the raw sentence if no ROOT verb
    with a subject can be found (e.g. a sentence fragment, a bullet list
    item) -- an empty gist would be worse than an honest, clearly-truncated
    literal excerpt."""
    root = span.root
    if root.pos_ not in ("VERB", "AUX"):
        # Look for a VERB among the span's tokens as a fallback ROOT candidate
        verbs = [t for t in span if t.pos_ in ("VERB", "AUX") and t.dep_ == "ROOT"]
        root = verbs[0] if verbs else root

    subject_parts = [_phrase(t) for t in root.lefts if t.dep_ in _SUBJECT_DEPS]
    negation = any(t.dep_ in _NEGATION_DEPS for t in root.children)
    object_parts: List[str] = []
    xcomp_gist = ""
    for child in root.children:
        if child.dep_ in _OBJECT_DEPS:
            object_parts.append(_phrase(child))
        elif child.dep_ == "prep":
            pobjs = [_phrase(gc) for gc in child.children if gc.dep_ == "pobj"]
            if pobjs:
                object_parts.append(f"{child.text} {' '.join(pobjs)}")
        elif child.dep_ == "xcomp" and child.pos_ in ("VERB", "AUX") and not xcomp_gist:
            # "We RECOMMEND [expanding commitment coverage...]" -- the real
            # substance of a recommendation sentence is almost always inside
            # this open clausal complement, not a plain direct object. Without
            # this, every "We recommend ..."/"The team plans to ..." sentence
            # gisted down to just "We recommend", discarding the actual
            # recommendation. Recurse one level (not further) to keep this a
            # gist, not a full re-parse of arbitrarily nested clauses.
            xcomp_objects = [_phrase(gc) for gc in child.children if gc.dep_ in _OBJECT_DEPS]
            xcomp_gist = f"{child.lemma_} " + ", ".join(xcomp_objects)

    if subject_parts and root.pos_ in ("VERB", "AUX"):
        gist = " ".join(subject_parts) + (" not" if negation else "") + f" {root.lemma_} " + ", ".join(object_parts)
        if xcomp_gist:
            gist += f" {xcomp_gist}"
        return re.sub(r"\s+", " ", gist).strip(" ,")

    fallback = " ".join(t.text for t in list(span)[:12])
    return fallback + ("…" if len(list(span)) > 12 else "")


_RELEVANT_ENT_LABELS = frozenset({"ORG", "MONEY", "PERCENT", "GPE", "DATE", "CARDINAL", "PERSON"})


def extract_entities(span: Any) -> List[Tuple[str, str]]:
    return [(ent.text, ent.label_) for ent in span.ents if ent.label_ in _RELEVANT_ENT_LABELS]


def match_topics(
    sentences: List[Sentence],
    topics: List[TopicConfig],
    sia: Any,
    sim_threshold: float,
    sentiment_threshold: float,
    max_statements_per_topic: int,
) -> List[MatchedStatement]:
    lsa_scores = _compute_lsa_scores(sentences, topics)
    results: List[MatchedStatement] = []
    document_indexes = {
        source_file: index
        for index, source_file in enumerate(dict.fromkeys(sentence.source_file for sentence in sentences), start=1)
    }

    for t_idx, topic in enumerate(topics):
        threshold = topic.sim_threshold_override if topic.sim_threshold_override is not None else sim_threshold
        topic_lsa = lsa_scores.get(t_idx, [])
        candidates: List[MatchedStatement] = []
        logger.debug(
            "Matching topic=%r target=%s seed_phrases=%r match_patterns=%r "
            "sentiment_filter=%s similarity_threshold=%.4f inherit_context=%s "
            "include_context_heading=%s",
            topic.name,
            topic.schema_target.kind,
            topic.seed_phrases,
            topic.match_patterns,
            topic.sentiment_filter,
            threshold,
            topic.inherit_context,
            topic.include_context_heading,
        )

        for s_idx, sentence in enumerate(sentences):
            context_match = (
                topic.inherit_context
                and sentence.context_topic_name == topic.name
            )
            if sentence.context_topic_name and not context_match:
                logger.debug(
                    "topic=%r document=%d location_kind=%s sentence=%d decision=excluded_by_context",
                    topic.name,
                    document_indexes[sentence.source_file],
                    _location_kind(sentence.location),
                    sentence.sent_index_in_block + 1,
                )
                continue
            context_fields = (
                _matching_pattern_groups(sentence.text, topic.match_patterns)
                if context_match and sentence.context_boundary else {}
            )
            if (
                context_match
                and sentence.context_boundary
                and not topic.include_context_heading
                and not context_fields
            ):
                logger.debug(
                    "topic=%r document=%d location_kind=%s sentence=%d "
                    "decision=excluded_context_heading captured_fields=%s",
                    topic.name,
                    document_indexes[sentence.source_file],
                    _location_kind(sentence.location),
                    sentence.sent_index_in_block + 1,
                    sorted(context_fields),
                )
                continue

            lsa = topic_lsa[s_idx] if s_idx < len(topic_lsa) else 0.0
            fuzzy = _fuzzy_score(sentence.text, topic.seed_phrases)
            matched_patterns = _matching_patterns(sentence.text, topic.match_patterns)
            pattern_score = 1.0 if matched_patterns else 0.0
            combined = max(
                pattern_score,
                1.0 if context_match else 0.0,
                0.6 * lsa + 0.4 * fuzzy,
            )
            source_location = (
                f"document={document_indexes[sentence.source_file]} "
                f"location_kind={_location_kind(sentence.location)} "
                f"sentence={sentence.sent_index_in_block + 1}"
            )
            if combined < threshold:
                logger.debug(
                    "topic=%r source=%s decision=below_similarity_threshold "
                    "lsa=%.4f fuzzy=%.4f regex=%r combined=%.4f threshold=%.4f",
                    topic.name,
                    source_location,
                    lsa,
                    fuzzy,
                    matched_patterns,
                    combined,
                    threshold,
                )
                continue

            polarity = sia.polarity_scores(sentence.text)
            compound = polarity["compound"]
            if not _sentiment_passes(compound, topic.sentiment_filter, sentiment_threshold):
                logger.debug(
                    "topic=%r source=%s decision=excluded_by_sentiment "
                    "lsa=%.4f fuzzy=%.4f regex=%r combined=%.4f sentiment=%.4f "
                    "sentiment_filter=%s",
                    topic.name,
                    source_location,
                    lsa,
                    fuzzy,
                    matched_patterns,
                    combined,
                    compound,
                    topic.sentiment_filter,
                )
                continue

            gist = (
                sentence.text
                if context_match
                else _tabular_row_gist(sentence.text) or distill_svo_gist(sentence.spacy_span)
            )
            entities = extract_entities(sentence.spacy_span)
            candidates.append(MatchedStatement(
                topic=topic, sentence=sentence, lsa_score=lsa, fuzzy_score=fuzzy,
                pattern_score=pattern_score, matched_patterns=matched_patterns,
                combined_score=combined, sentiment_compound=compound, gist=gist,
                entities=entities,
                extracted_money=[m.strip() for m in _MONEY_RE.findall(sentence.text)],
                extracted_percentages=[p.strip() for p in _PERCENT_RE.findall(sentence.text)],
            ))
            logger.debug(
                "topic=%r source=%s decision=matched_by_%s lsa=%.4f fuzzy=%.4f "
                "regex=%r combined=%.4f sentiment=%.4f sentence_chars=%d gist_chars=%d",
                topic.name,
                source_location,
                "context" if context_match and not matched_patterns else (
                    "regex" if matched_patterns else "similarity"
                ),
                lsa,
                fuzzy,
                matched_patterns,
                combined,
                compound,
                len(sentence.text),
                len(gist),
            )

        candidates.sort(key=lambda m: m.combined_score, reverse=True)
        retained = candidates[:max_statements_per_topic]
        logger.debug(
            "topic=%r candidate_count=%d retained_count=%d max_statements_per_topic=%d",
            topic.name,
            len(candidates),
            len(retained),
            max_statements_per_topic,
        )
        for rank, match in enumerate(candidates, start=1):
            decision = "retained" if rank <= max_statements_per_topic else "excluded_by_topic_limit"
            logger.debug(
                "topic=%r rank=%d decision=%s combined=%.4f document=%d "
                "location_kind=%s sentence=%d",
                topic.name,
                rank,
                decision,
                match.combined_score,
                document_indexes[match.sentence.source_file],
                _location_kind(match.sentence.location),
                match.sentence.sent_index_in_block + 1,
            )
        results.extend(retained)

    return results


# ---------------------------------------------------------------------------
# Mapping matched statements -> partial extraction dicts (the SAME shape the
# LLM-driven chunk extractor currently produces), one dict per matched
# statement so etl_merge_*'s own dedup/conflict logic runs exactly as it
# already does for LLM-produced extractions.
# ---------------------------------------------------------------------------

def _source_evidence(m: MatchedStatement) -> Dict[str, Any]:
    return {
        "source_file": m.sentence.source_file,
        "location": m.sentence.location,
        "sentence_index": m.sentence.sent_index_in_block + 1,
        "sentence": m.sentence.text,
        "match_method": "tfidf_lsa+rapidfuzz+regex+vader+spacy_svo",
        "match_score": round(m.combined_score, 4),
        "lsa_score": round(m.lsa_score, 4),
        "fuzzy_score": round(m.fuzzy_score, 4),
        "pattern_score": round(m.pattern_score, 4),
        "matched_patterns": m.matched_patterns,
        "sentiment_compound": round(m.sentiment_compound, 4),
        "entities": [{"text": t, "label": lbl} for t, lbl in m.entities],
        "extracted_money_mentions": m.extracted_money,
        "extracted_percentage_mentions": m.extracted_percentages,
    }


def _inline_citation(m: MatchedStatement) -> str:
    sentence_number = m.sentence.sent_index_in_block + 1
    return (
        f"{m.gist} [source: {m.sentence.source_file}, {m.sentence.location}, "
        f"sentence {sentence_number}]"
    )


def _first_money(m: MatchedStatement) -> str:
    return m.extracted_money[0] if m.extracted_money else ""


def _matched_description(m: MatchedStatement) -> str:
    if m.topic.inherit_context and not m.topic.include_context_heading:
        section_label = m.topic.schema_target.domain or m.topic.name
        return f"{section_label}: {m.gist}"
    return m.gist


def build_finops_extractions(matches: List[MatchedStatement], organization_name: Optional[str]) -> List[Dict[str, Any]]:
    extractions: List[Dict[str, Any]] = []
    if organization_name:
        extractions.append({"document_metadata": {"organization_name": organization_name}})

    for m in matches:
        kind = m.topic.schema_target.kind
        description = _matched_description(m)
        ext: Dict[str, Any] = {"assessment_metadata": {"source_files": [m.sentence.source_file]}}
        if kind == "observation":
            ext["observations_and_findings"] = [{
                "finding_id": "",
                "domain": m.topic.schema_target.domain or m.topic.name,
                "severity": m.topic.schema_target.severity,
                "description": description,
                "source_evidence": [_source_evidence(m)],
            }]
        elif kind == "recommendation":
            ext["actionable_recommendations"] = [{
                "recommendation_id": "",
                "title": _truncate_word_boundary(m.gist, 120),
                "domain": m.topic.schema_target.domain or m.topic.name,
                "priority": m.topic.schema_target.priority,
                "effort": m.topic.schema_target.effort,
                "financial_impact": _first_money(m),
                "source_evidence": [_source_evidence(m)],
            }]
        elif kind in ("domain_finding", "domain_recommendation"):
            dom_label = m.topic.schema_target.domain or m.topic.name
            dom_key = _FINOPS_DOMAIN_DISPLAY_TO_KEY.get(_norm_key(dom_label), re.sub(r"[^a-z0-9]+", "_", _norm_key(dom_label)).strip("_"))
            field = "findings" if kind == "domain_finding" else "recommendations"
            ext["domains"] = {dom_key: {field: [_inline_citation(m)]}}
        elif kind == "capability_evidence":
            capability: Dict[str, Any] = {
                "capability": m.topic.schema_target.id,
            }
            if m.sentence.context_boundary:
                context_fields = _matching_pattern_groups(
                    m.sentence.text,
                    m.topic.match_patterns,
                )
                maturity = context_fields.pop("current_maturity", "")
                if maturity.casefold() == "not assessed":
                    capability["assessed"] = False
                elif maturity:
                    capability["current_maturity"] = maturity.title()
                    capability["assessed"] = True
                if "confidence" in context_fields:
                    context_fields["confidence"] = context_fields["confidence"].title()
                capability.update(context_fields)
            if not (m.sentence.context_boundary and not m.topic.include_context_heading):
                capability["current_situation"] = _inline_citation(m)
            ext["capabilities"] = [capability]
        extractions.append(ext)
    return extractions


def build_itsm_extractions(matches: List[MatchedStatement], organization_name: Optional[str]) -> List[Dict[str, Any]]:
    extractions: List[Dict[str, Any]] = []
    if organization_name:
        extractions.append({"document_metadata": {"organization_name": organization_name}})

    for m in matches:
        kind = m.topic.schema_target.kind
        description = _matched_description(m)
        ext: Dict[str, Any] = {}
        if kind == "observation":
            ext["observations_and_findings"] = [{
                "id": "",
                "domain": m.topic.schema_target.domain or m.topic.name,
                "severity": m.topic.schema_target.severity,
                "title": _truncate_word_boundary(description, 120),
                "description": description,
                "source_evidence": [_source_evidence(m)],
            }]
        elif kind == "recommendation":
            ext["actionable_recommendations"] = [{
                "id": "",
                "priority": m.topic.schema_target.priority,
                "domain": m.topic.schema_target.domain or m.topic.name,
                "title": _truncate_word_boundary(m.gist, 120),
                "effort": m.topic.schema_target.effort,
                "financial_impact": _first_money(m),
                "source_evidence": [_source_evidence(m)],
            }]
        elif kind in ("domain_finding", "domain_recommendation"):
            dom_key = m.topic.schema_target.domain or re.sub(r"[^a-z0-9]+", "_", _norm_key(m.topic.name)).strip("_")
            field = "findings" if kind == "domain_finding" else "recommendations"
            ext["service_management_domains"] = {dom_key: {field: [_inline_citation(m)]}}
        elif kind == "practice_evidence":
            prac = _ITSM_PRACTICES_BY_ID[m.topic.schema_target.id]
            entry: Dict[str, Any] = {
                "id": prac.id, "name": prac.name, "domain": prac.domain_key,
                "current_situation": _inline_citation(m),
            }
            ext["practice_assessments"] = [entry]
        extractions.append(ext)
    return extractions


def build_cyber_extractions(
    matches: List[MatchedStatement],
    organization_name: Optional[str],
    schema_type: str,
) -> List[Dict[str, Any]]:
    spec = C2M2_SPEC if schema_type == "c2m2" else NIST_CSF_SPEC
    domains_key = spec.domains_key
    items_key = spec.items_key
    item_name_field = spec.item_name_field
    items_by_id = _C2M2_ITEMS_BY_ID if schema_type == "c2m2" else _NIST_CSF_ITEMS_BY_ID
    extractions: List[Dict[str, Any]] = []
    if organization_name:
        extractions.append({"document_metadata": {"organization_name": organization_name}})

    for m in matches:
        kind = m.topic.schema_target.kind
        description = _matched_description(m)
        ext: Dict[str, Any] = {}
        if kind == "observation":
            ext["observations_and_findings"] = [{
                "id": "",
                "domain": m.topic.schema_target.domain or m.topic.name,
                "severity": m.topic.schema_target.severity,
                "title": _truncate_word_boundary(description, 120),
                "description": description,
                "source_evidence": [_source_evidence(m)],
            }]
        elif kind == "recommendation":
            ext["actionable_recommendations"] = [{
                "id": "",
                "priority": m.topic.schema_target.priority,
                "domain": m.topic.schema_target.domain or m.topic.name,
                "title": _truncate_word_boundary(m.gist, 120),
                "effort": m.topic.schema_target.effort,
                "financial_impact": _first_money(m),
                "source_evidence": [_source_evidence(m)],
            }]
        elif kind in ("domain_finding", "domain_recommendation"):
            dom_key = m.topic.schema_target.domain or re.sub(r"[^a-z0-9]+", "_", _norm_key(m.topic.name)).strip("_")
            field = "findings" if kind == "domain_finding" else "recommendations"
            ext[domains_key] = {dom_key: {field: [_inline_citation(m)]}}
        elif kind == "practice_evidence":
            item = items_by_id[m.topic.schema_target.id]
            entry: Dict[str, Any] = {
                "id": item.id,
                item_name_field: item.name,
                "domain": item.domain_key,
                "current_situation": _inline_citation(m),
            }
            ext[items_key] = [entry]
        extractions.append(ext)
    return extractions


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _load_base_json(path: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _assign_missing_itsm_ids(items: Optional[List[Dict[str, Any]]], prefix: str) -> None:
    if not isinstance(items, list):
        return
    used = {str(it.get("id")) for it in items if isinstance(it, dict) and it.get("id")}
    next_n = 1
    for it in items:
        if not isinstance(it, dict) or it.get("id"):
            continue
        while f"{prefix}-{next_n:02d}" in used:
            next_n += 1
        new_id = f"{prefix}-{next_n:02d}"
        used.add(new_id)
        it["id"] = new_id
        next_n += 1


def _print_summary(matches: List[MatchedStatement], topics: List[TopicConfig]) -> None:
    by_topic: Dict[str, int] = {t.name: 0 for t in topics}
    for m in matches:
        by_topic[m.topic.name] += 1
    print("\n--- Deterministic extraction summary ---")
    for name, count in by_topic.items():
        flag = "" if count else "  (no matches above threshold -- nothing fabricated)"
        print(f"  {name}: {count} statement(s){flag}")
    print(f"  TOTAL matched statements: {len(matches)}")
    print("-----------------------------------------\n")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--input-dir", required=True, help="Directory of source documents, a single document, or a single pre-chunked JSON file.")
    p.add_argument("--topics-config", required=True, help="Path to a JSON or YAML topics configuration file.")
    p.add_argument(
        "--structure-report",
        default=None,
        help="Optional JSON report of document structure; headings are included, body text and table values are omitted.",
    )
    p.add_argument("--schema-type", required=True, choices=("finops", "itsm_maturity", "c2m2", "nist_csf"), help="Which assessment schema to populate.")
    p.add_argument("--output-json", required=True, help="File path to write the final merged assessment JSON to.")
    p.add_argument("--base-json", default=None, help="Optional existing assessment JSON to merge new evidence into (e.g. a prior partial assessment).")
    p.add_argument("--generate-artifacts", action="store_true", help="After writing valid JSON, run regenerate_artifacts.py to generate DOCX, PPTX, and XLSX assets.")
    p.add_argument("--artifact-output-dir", default=None, help="Optional destination for generated assets (defaults to the output JSON's directory). Requires --generate-artifacts.")
    p.add_argument("--organization-name", default=None, help="Override the organization name (else taken from the topics config, else best-effort ORG-entity detection).")
    p.add_argument("--sim-threshold", type=float, default=0.25, help="Minimum blended similarity score [0-1] for a sentence to match a topic (default: 0.25).")
    p.add_argument("--sentiment-threshold", type=float, default=0.05, help="VADER compound-score magnitude threshold for negative/positive sentiment filters (default: 0.05).")
    p.add_argument("--max-statements-per-topic", type=int, default=5, help="Cap on how many top-ranked matched statements are kept per topic (default: 5).")
    p.add_argument("--min-sentence-chars", type=int, default=25, help="Skip sentence fragments shorter than this many characters (default: 25).")
    p.add_argument("--spacy-model", default="en_core_web_sm", help="spaCy model name -- must be a statistical (non-transformer) pipeline; en_core_web_sm or en_core_web_md only.")
    p.add_argument("--no-persist", action="store_true", help="Skip writing --output-json (dry run -- still prints the summary and validation issues).")
    p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show matching decisions and recognized document structure without logging document body text.",
    )
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if not math.isfinite(args.sim_threshold) or not 0 <= args.sim_threshold <= 1:
        logger.error("--sim-threshold must be in [0, 1].")
        return 2
    if not math.isfinite(args.sentiment_threshold) or not 0 <= args.sentiment_threshold <= 1:
        logger.error("--sentiment-threshold must be in [0, 1].")
        return 2
    if args.max_statements_per_topic <= 0 or args.min_sentence_chars <= 0:
        logger.error("--max-statements-per-topic and --min-sentence-chars must be positive.")
        return 2
    if args.structure_report and Path(args.structure_report).resolve() == Path(args.output_json).resolve():
        logger.error("--structure-report and --output-json must use different file paths.")
        return 2
    if args.artifact_output_dir and not args.generate_artifacts:
        logger.error("--artifact-output-dir requires --generate-artifacts.")
        return 2
    if args.generate_artifacts and args.no_persist:
        logger.error("--generate-artifacts requires persisted output; remove --no-persist.")
        return 2

    if "_trf" in args.spacy_model or "transformer" in args.spacy_model:
        logger.error("Refusing to load %r -- transformer-based spaCy pipelines are out of scope for this script (NO neural networks). Use en_core_web_sm or en_core_web_md.", args.spacy_model)
        return 2

    try:
        organization_name_cfg, topics = load_topics_config(args.topics_config)
        _validate_topic_schema_compatibility(topics, args.schema_type)
    except ValueError as e:
        logger.error("Invalid topics config: %s", e)
        return 2
    organization_name = args.organization_name or organization_name_cfg

    logger.info("Loading spaCy model %r ...", args.spacy_model)
    try:
        nlp = spacy.load(args.spacy_model)
    except OSError:
        logger.error(
            "spaCy model %r is not installed. Run:\n"
            "  uv run --system-certs --project shared/process_toolkit --extra deterministic-nlp python -m spacy download %s",
            args.spacy_model, args.spacy_model,
        )
        return 2

    logger.info("Reading source documents ...")
    blocks = load_text_blocks(args.input_dir)
    if args.verbose:
        _log_structure_report(_build_structure_report(blocks, topics))
    if args.structure_report:
        try:
            _write_structure_report(args.structure_report, blocks, topics)
        except OSError as e:
            logger.error("Could not write structure report %s: %s", args.structure_report, e)
            return 1
        logger.info("Wrote parsed document structure report to %s.", args.structure_report)
    if not blocks:
        logger.error("No readable text was found -- nothing to extract.")
        return 1
    logger.info("Loaded %d text block(s).", len(blocks))

    sentences = build_sentence_corpus(blocks, nlp, args.min_sentence_chars, topics)
    logger.info("Built a sentence corpus of %d sentence(s).", len(sentences))
    if not sentences:
        logger.error("No sentences survived --min-sentence-chars filtering -- nothing to extract.")
        return 1

    if not organization_name:
        organization_name = _best_effort_organization_name(sentences)
        if organization_name:
            logger.info("No organization name was configured; best-effort entity detection selected a candidate.")

    sia = SentimentIntensityAnalyzer()
    matches = match_topics(
        sentences, topics, sia,
        sim_threshold=args.sim_threshold,
        sentiment_threshold=args.sentiment_threshold,
        max_statements_per_topic=args.max_statements_per_topic,
    )
    _print_summary(matches, topics)

    base_data = _load_base_json(args.base_json)

    if args.schema_type == "finops":
        extractions = build_finops_extractions(matches, organization_name)
        merge_result = etl_merge_finops_extractions(
            extractions,
            source_directory=args.input_dir,
            base_data=base_data,
            persist=False,
            preserve_capability_metadata=True,
        )
    elif args.schema_type in ("c2m2", "nist_csf"):
        extractions = build_cyber_extractions(matches, organization_name, args.schema_type)
        merge_fn = etl_merge_c2m2_extractions if args.schema_type == "c2m2" else etl_merge_nist_csf_extractions
        merge_result = merge_fn(
            extractions, source_directory=args.input_dir, base_data=base_data, persist=False,
            read_source_directory=False,  # this script reports only what its own topics matched
        )
        if isinstance(merge_result.get("data"), dict):
            _assign_missing_itsm_ids(merge_result["data"].get("observations_and_findings"), "FIND")
            _assign_missing_itsm_ids(merge_result["data"].get("actionable_recommendations"), "REC")
    else:
        extractions = build_itsm_extractions(matches, organization_name)
        merge_result = etl_merge_itsm_maturity_extractions(
            extractions, source_directory=args.input_dir, base_data=base_data, persist=False,
        )
        # Unlike etl_merge_finops_extractions, the ITSM merge function doesn't
        # renumber finding/recommendation ids itself (it only dedups by
        # whatever id a caller already supplied) -- an LLM-driven caller was
        # expected to assign "FIND-01"/"REC-01" style ids itself. Do that here
        # for any entry this script produced with a blank id, without ever
        # overwriting an id a base_json or another extraction already set.
        if isinstance(merge_result.get("data"), dict):
            _assign_missing_itsm_ids(merge_result["data"].get("observations_and_findings"), "FIND")
            _assign_missing_itsm_ids(merge_result["data"].get("actionable_recommendations"), "REC")

    if merge_result.get("validation_issues"):
        logger.warning(
            "Merged output has %d validation issue(s); details are in the output JSON.",
            len(merge_result["validation_issues"]),
        )
    if merge_result.get("conflicts_detected"):
        logger.info("%d conflict(s) detected across merged extractions (see output's own conflict trace / logs above).", len(merge_result["conflicts_detected"]))

    if args.no_persist:
        logger.info("--no-persist set; not writing %s.", args.output_json)
        return 0 if merge_result.get("is_valid") else 1

    os.makedirs(os.path.dirname(os.path.abspath(args.output_json)) or ".", exist_ok=True)
    with open(args.output_json, "w", encoding="utf-8") as f:
        json.dump(merge_result["data"], f, indent=2, ensure_ascii=False)
    logger.info("Wrote %s (valid=%s).", args.output_json, merge_result.get("is_valid"))

    if not merge_result.get("is_valid"):
        return 1
    if args.generate_artifacts:
        command = [
            sys.executable,
            str(REPO_ROOT / "scripts" / "regenerate_artifacts.py"),
            "--input",
            args.output_json,
        ]
        if args.artifact_output_dir:
            command.extend(["--output-dir", args.artifact_output_dir])
        logger.info("Generating DOCX, PPTX, and XLSX assets from %s ...", args.output_json)
        try:
            result = subprocess.run(command, check=False)
        except OSError as e:
            logger.error("Could not start artifact generation: %s", e)
            return 1
        if result.returncode != 0:
            logger.error("Artifact generation failed with exit code %d.", result.returncode)
            return result.returncode if result.returncode > 0 else 1

    return 0


def _best_effort_organization_name(sentences: List[Sentence]) -> Optional[str]:
    """Deterministic (no LLM) fallback: the most frequently-mentioned ORG
    entity across the corpus, via spaCy's statistical NER -- a reasonable
    guess, never silently trusted over an explicit CLI/config value (see
    main()'s own precedence order), and logged clearly as a guess when used."""
    counts: Dict[str, int] = {}
    for s in sentences:
        for ent in s.spacy_span.ents:
            if ent.label_ == "ORG":
                counts[ent.text.strip()] = counts.get(ent.text.strip(), 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: kv[1])[0]


if __name__ == "__main__":
    sys.exit(main())
