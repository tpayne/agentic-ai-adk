# Utility scripts

Scripts in this directory support deterministic artifact generation and repository
workflows. Run the examples from the repository root; `--project` selects the
`process_toolkit` environment without changing the working directory:

```bash
uv run --project shared/process_toolkit python scripts/<script>.py [options]
```

## Scripts

### `deterministic_extractor.py`

Extracts qualitative FinOps, ITSM maturity, C2M2 v2.1, or NIST CSF 2.0 evidence from a directory of source
documents, then writes the corresponding assessment JSON. Input directories are
searched recursively; supported files include PDF, DOCX, PPTX, XLS/XLSX, CSV/TSV,
Markdown, HTML, XML, JSON, YAML, TOML, INI, and readable UTF-8/UTF-16 text. Unknown
text extensions are attempted as text; unsupported or unreadable binary files are
logged and skipped.

The extractor is deterministic and does not call an LLM. A topics YAML tells it
which concepts to match and where the evidence belongs in the output assessment.
The YAML describes the assessment subject—not source document headings, filenames,
JSON keys, or spreadsheet columns.

**Install the optional NLP dependencies and spaCy model:**

```bash
uv sync --project shared/process_toolkit --extra deterministic-nlp
uv run --system-certs --project shared/process_toolkit --extra deterministic-nlp \
    python -m spacy download en_core_web_sm
```

`--system-certs` makes uv use the operating system's trusted certificate store;
it is needed on some managed networks whose certificate authority is not in
uv's bundled trust store. It keeps TLS certificate validation enabled.

Run the model-install command again after a later `uv sync`: the model is
installed separately from the project dependencies, so `uv sync` removes it
when reconciling the environment.

**Run the FinOps Foundation topic catalog on a directory:**

```bash
uv run --project shared/process_toolkit --extra deterministic-nlp \
    python scripts/deterministic_extractor.py \
    --input-dir path/to/assessment_documents \
    --topics-config scripts/deterministic_extractor_topics_finops_comprehensive.sample.yaml \
    --schema-type finops \
    --organization-name "Example Organization" \
    --output-json output/finops_data.json \
    --verbose \
    --structure-report output/source_structure.json
```

Use `--verbose` (or `-v`) to log each topic's seed phrases and patterns and
each sentence's similarity, sentiment, match, and exclusion decisions. This is
useful when tuning YAML rules; it can produce a large log and includes source
text, so treat logs as assessment data.

Add `--generate-artifacts` to generate DOCX, PPTX, and XLSX outputs after valid
assessment JSON is saved. Use `--artifact-output-dir` to choose their destination.
See [`GLOSSARY.md`](GLOSSARY.md) for the complete topics-YAML authoring guide,
supported syntax, examples, and tuning advice.

| Option | Purpose |
| --- | --- |
| `--input-dir` | One file or a directory of source documents; directories are recursive. |
| `--topics-config` | JSON/YAML file defining topics and output destinations. |
| `--schema-type` | `finops`, `itsm_maturity`, `c2m2`, or `nist_csf`. |
| `--output-json` | Destination for the merged assessment JSON. |
| `--base-json` | Existing assessment JSON to merge new qualitative evidence into. |
| `--structure-report` | Optional inventory of parsed files, locations, and short text previews. |
| `-v, --verbose` | Emit per-topic/per-sentence matching diagnostics; logs source excerpts. |
| `--generate-artifacts` | Generate DOCX/PPTX/XLSX from the valid output JSON. |
| `--artifact-output-dir` | Asset directory; requires `--generate-artifacts`. |
| `--organization-name` | Explicit organization name; overrides the YAML value. |
| `--sim-threshold` | Similarity cutoff, from 0 to 1 (default `0.25`); regex matches bypass it. |
| `--sentiment-threshold` | VADER sentiment cutoff (default `0.05`). |
| `--max-statements-per-topic` | Maximum retained matches per topic (default `5`). |
| `--min-sentence-chars` | Minimum extracted sentence length (default `25`). |
| `--no-persist` | Validate/preview without writing JSON; cannot be combined with asset generation. |

Sample topics files:

| File | Use |
| --- | --- |
| `deterministic_extractor_topics_generic.sample.yaml` | Broad, cross-domain starting point; adapt for a specific assessment. |
| `deterministic_extractor_topics_finops_comprehensive.sample.yaml` | FinOps Foundation capability/domain catalog. |
| `deterministic_extractor_topics_comprehensive.sample.yaml` | ITSM practice/domain catalog. |
| `deterministic_extractor_topics_finops.sample.yaml` | Short FinOps config example. |
| `deterministic_extractor_topics.sample.yaml` | Short ITSM config example. |
| `deterministic_extractor_topics_c2m2.sample.yaml` | Short C2M2 v2.1 config example. |
| `deterministic_extractor_topics_nist_csf.sample.yaml` | Short NIST CSF 2.0 config example. |

These are starting points, not automatic universal classifiers. Regex rules and
seed phrases determine what can be found; review the topics and output for your
engagement.

**Tests:**

```bash
uv run --project shared/process_toolkit --extra deterministic-nlp --group dev \
    python -m pytest scripts/tests/test_deterministic_extractor.py \
    scripts/tests/test_deterministic_extractor_real_examples.py -q
```

### `regenerate_artifacts.py`

Creates DOCX, PPTX, and XLSX deliverables from an existing assessment JSON. Use
`--input <json-or-directory>` and optional `--format docx,pptx,xlsx` and
`--output-dir <directory>`. It also supports `--finops-examples`,
`--itsm-maturity-examples`, `--c2m2-examples`, and `--nist-csf-examples` to
refresh canonical repository examples.

```bash
uv run --project shared/process_toolkit python scripts/regenerate_artifacts.py \
    --input samples/GCP/ProcessEngineering/examples/FinOps/finops_data.json \
    --format docx,pptx \
    --output-dir output/finops_preview
```

### `generate_itsm_discovery_artifacts.py`

Generates the ITSM Discovery & Options Assessment sample bundle in `output/`.

```bash
uv run --project shared/process_toolkit \
    python scripts/generate_itsm_discovery_artifacts.py
```
