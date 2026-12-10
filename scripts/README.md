# Utility Scripts (`scripts/`)

Standalone helper scripts for offline artifact generation, template iteration, and repository maintenance. None of these scripts require LLM calls or API keys.

All scripts import from `shared/process_toolkit`, so run them with `uv` pointed at that environment from the repository root:

```bash
uv run --directory shared/process_toolkit python ../../scripts/<script_name>.py [args...]
```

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

## Adding New Utility Scripts

Place new standalone scripts in this `scripts/` directory, make them runnable via `uv run --directory shared/process_toolkit python ../../scripts/<your_script>.py`, and add a short entry to this `README.md`.
