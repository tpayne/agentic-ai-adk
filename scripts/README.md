# Utility Scripts (`scripts/`)

Standalone helper scripts for offline artifact generation, template iteration, and repository maintenance. None of these scripts require LLM calls or API keys.

All scripts import from `shared/process_toolkit`, so run them with `uv` pointed at that environment from the repository root:

```bash
uv run --directory shared/process_toolkit python ../../scripts/<script_name>.py [args...]
```

`deterministic_extractor.py` additionally needs its own optional dependency group --
see its own section below for the one-time setup (`--extra deterministic-nlp` + a spaCy
model download). Every other script works with just the plain invocation above.

---

## Available Scripts

### 1. `regenerate_artifacts.py`

Deterministically regenerates Word reports (`.docx`), PowerPoint executive decks (`.pptx`), and FinOps / ITSM Maturity Excel workbooks (`.xlsx`) directly from any saved master JSON file (`finops_data.json`, `itsm_maturity_data.json`, `process_data.json`, `design_data.json`, `ea_data.json`, `itsm_data.json`, `requirements_summary.json`, `proposal_response.json`, or `test_specification.json`).

Intermediate chart PNGs are written to a temporary staging directory and cleaned up automatically, so only the requested output artifacts are copied into `--output-dir`.

#### Common Usage

**Regenerate all canonical FinOps example files in-place** (`.docx`, `.pptx` in both `examples/FinOps/` and `examples/ExecutiveDecks/`, plus the blank and populated `.xlsx` workbooks):

```bash
uv run --directory shared/process_toolkit python ../../scripts/regenerate_artifacts.py --finops-examples
```

**Regenerate all canonical Vendor-Neutral ITSM Maturity example files in-place** (`.docx`, `.pptx` in both `examples/ITSM_Maturity/` and `examples/ExecutiveDecks/`, plus the blank and populated 12-tab `.xlsx` workbooks):

```bash
uv run --directory shared/process_toolkit python ../../scripts/regenerate_artifacts.py --itsm-maturity-examples
```

**Regenerate all artifacts from any JSON file into a custom folder:**

```bash
uv run --directory shared/process_toolkit python ../../scripts/regenerate_artifacts.py \
  --input samples/GCP/ProcessEngineering/examples/FinOps/finops_data.json \
  --output-dir output/finops_preview
```

**Regenerate only the PowerPoint deck (`.pptx`) or only the Word report (`.docx`):**

```bash
uv run --directory shared/process_toolkit python ../../scripts/regenerate_artifacts.py \
  --input path/to/process_data.json \
  --format pptx \
  --output-dir output/deck_preview
```

**Point at a directory containing a master JSON (schema auto-detected):**

```bash
uv run --directory shared/process_toolkit python ../../scripts/regenerate_artifacts.py \
  --input output/ \
  --format docx,pptx
```

#### CLI Options

| Flag | Description |
| --- | --- |
| `-i, --input` | Path to a JSON file or a directory containing a master JSON file. |
| `-o, --output-dir` | Destination directory for generated files (defaults to the input JSON's directory). |
| `-s, --schema` | Explicit schema (`finops`, `itsm_maturity`, `design`, `enterprise_architecture`, `ea`, `itsm`, `process`, `requirements`, `proposal_response`, `test_specification`). Auto-detected if omitted. |
| `-f, --format` | Output format(s): `all` (default), `docx`, `pptx`, `xlsx` (repeatable or comma-separated). |
| `-n, --name` | Override the display/process name used in generated filenames. |
| `--design-variant` | Optional `hld`, `lld`, or `both` when regenerating design docs. |
| `--ea-variant` | Optional `vision`, `definition`, or `both` when regenerating Enterprise Architecture docs. |
| `--finops-examples` | Refresh all committed FinOps example files in `samples/GCP/ProcessEngineering/examples/FinOps/` and sync `examples/ExecutiveDecks/finops_assessment_executive_deck.pptx`. |
| `--itsm-maturity-examples` | Refresh all committed Vendor-Neutral ITSM Maturity example files in `samples/GCP/ProcessEngineering/examples/ITSM_Maturity/` and sync `examples/ExecutiveDecks/itsm_maturity_assessment_executive_deck.pptx`. |

---

### 2. `generate_itsm_discovery_artifacts.py`

Generates the ITSM Discovery & Options Assessment sample bundle (`requirements_summary.json`, `portfolio_backlog.json` / `.xlsx`, `portfolio_backlog_project_plan.xml`, and `portfolio_backlog_pert_cpm.png`) directly into `output/`:

```bash
uv run --directory shared/process_toolkit python ../../scripts/generate_itsm_discovery_artifacts.py
```

---

### 3. `deterministic_extractor.py`

A standalone, 100% deterministic (no LLM, no neural networks) replacement for the semantic
extraction/summarization stage of the FinOps / ITSM Maturity ETL pipelines. Reads source
documents recursively (or pre-chunked JSON), retains document paths and cell/field context,
matches sentences against topics defined in a
`--topics-config` file using classical statistical NLP (TF-IDF + Latent Semantic Analysis,
rapidfuzz fuzzy matching, optional case-insensitive regular expressions, VADER rule-based sentiment, spaCy dependency-parse SVO
distillation), and writes a schema-valid `finops_data.json` / `itsm_maturity_data.json` by
feeding its results through the SAME `etl_merge_finops_extractions` /
`etl_merge_itsm_maturity_extractions` merge functions the existing (LLM-driven) ETL pipeline
already uses -- so the output is guaranteed compatible with every existing report/deck/
spreadsheet generator. Never fabricates a numeric maturity/capability score; only populates
qualitative findings/recommendations/evidence text, each with full source traceability
(filename + page/slide/sheet!row/paragraph + sentence index + the original sentence).

One-time setup (needs network once; the script itself makes zero network calls):

```bash
uv sync --directory shared/process_toolkit --extra deterministic-nlp
uv run --directory shared/process_toolkit --extra deterministic-nlp \
    python -m spacy download en_core_web_sm
```

Usage -- choose a topic config for the assessment subject. The generic sample
works as a starting point for mixed or unfamiliar domains; the comprehensive
configs are specific to ITSM or FinOps topics. None require fixed source file
names, document headings, JSON keys, or spreadsheet layouts:

```bash
uv run --directory shared/process_toolkit --extra deterministic-nlp \
    python ../../scripts/deterministic_extractor.py \
    --input-dir path/to/source_documents \
    --topics-config ../../scripts/deterministic_extractor_topics_generic.sample.yaml \
    --schema-type itsm_maturity \
    --organization-name "Client Name Here" \
    --output-json output/itsm_maturity_data.json \
    --structure-report output/source_structure.json
```

Input directories are read recursively. Common document and structured-text
formats are parsed with their source locations retained; unregistered textual
formats are decoded without requiring an extension allowlist. Inspect
`scripts/GLOSSARY.md` for config fields and format support, and use
`--structure-report` to examine parsed paths and sample content from unfamiliar
documents.

To also generate the Word report, PowerPoint deck, and Excel workbook from the
new JSON in the same run, add `--generate-artifacts`. Assets are written beside
the JSON by default; override this with `--artifact-output-dir`:

```bash
uv run --directory shared/process_toolkit --extra deterministic-nlp \
    python ../../scripts/deterministic_extractor.py \
    --input-dir path/to/source_documents \
    --topics-config ../../scripts/deterministic_extractor_topics_comprehensive.sample.yaml \
    --schema-type itsm_maturity \
    --organization-name "Client Name Here" \
    --output-json output/itsm_maturity_data.json \
    --generate-artifacts \
    --artifact-output-dir output/generated_assets
```

Asset generation runs only after a valid JSON is persisted. If either extraction
validation or asset generation fails, the command exits nonzero. `--no-persist`
cannot be combined with `--generate-artifacts`.

See the script's own module docstring for the full pipeline explanation and the
`--topics-config` schema. Sample configs in this directory:

| File | Purpose |
| --- | --- |
| `deterministic_extractor_topics_generic.sample.yaml` | Structure-agnostic starter with broad findings/recommendation patterns for mixed or unfamiliar domains. |
| `deterministic_extractor_topics_comprehensive.sample.yaml` | Domain-specific ITSM starter covering the ITSM practices/domains and cross-cutting themes. |
| `deterministic_extractor_topics_finops_comprehensive.sample.yaml` | Domain-specific FinOps starter covering FinOps capabilities/domains and cross-cutting themes. |
| `deterministic_extractor_topics.sample.yaml` | Small, heavily-commented walkthrough of the `--topics-config` schema itself (ITSM) -- read this first if you need to write a narrower, custom config. |
| `deterministic_extractor_topics_finops.sample.yaml` | Same walkthrough, FinOps schema. |

Detailed field definitions, regular-expression examples, and document structure
guidance are in [`GLOSSARY.md`](GLOSSARY.md).

#### CLI Options

| Flag | Description |
| --- | --- |
| `--input-dir` | Directory of source documents, a single document, or a single pre-chunked JSON file. |
| `--topics-config` | Path to a JSON or YAML topics configuration file. |
| `--structure-report` | Optional JSON inventory of parsed documents, locations, and text previews. |
| `--schema-type` | `finops` or `itsm_maturity`. |
| `--output-json` | File path to write the final merged assessment JSON to. |
| `--base-json` | Optional existing assessment JSON to merge new evidence into. |
| `--generate-artifacts` | After persisting valid JSON, run `regenerate_artifacts.py` for DOCX, PPTX, and XLSX output. |
| `--artifact-output-dir` | Optional asset destination; defaults to the output JSON's directory. Requires `--generate-artifacts`. |
| `--organization-name` | Override the organization name (else topics-config value, else best-effort ORG-entity detection). |
| `--sim-threshold` | Minimum blended similarity score `[0-1]` for a sentence to match a topic (default `0.25`). |
| `--sentiment-threshold` | VADER compound-score magnitude threshold for negative/positive filters (default `0.05`). |
| `--max-statements-per-topic` | Cap on top-ranked matched statements kept per topic (default `5`). |
| `--min-sentence-chars` | Skip sentence fragments shorter than this (default `25`). |
| `--spacy-model` | Statistical (non-transformer) spaCy model name -- `en_core_web_sm` or `en_core_web_md` only. |
| `--no-persist` | Dry run -- print the summary/validation issues without writing `--output-json`. |

Tests: `scripts/tests/test_deterministic_extractor.py` (unit tests + synthetic end-to-end
fixtures) and `scripts/tests/test_deterministic_extractor_real_examples.py` (functional
tests against the real, committed `finops_data.json` / `itsm_maturity_data.json` example
files in `samples/GCP/ProcessEngineering/examples/`, including the generic
JSON-string-flattening fallback path a hand-written fixture wouldn't exercise). Run the
same way as the script itself, via `python -m pytest`:

```bash
uv run --directory shared/process_toolkit --extra deterministic-nlp \
    python -m pytest ../../scripts/tests/ -q
```

Both files skip cleanly (not fail) if the `deterministic-nlp` extra isn't installed.

---

## Adding New Utility Scripts

Place new standalone scripts in this `scripts/` directory, make them runnable via `uv run --directory shared/process_toolkit python ../../scripts/<your_script>.py`, and add a short entry to this `README.md`.
