# Deterministic Extractor YAML Glossary

This guide explains the JSON/YAML file passed to `--topics-config`. The config
describes **what content to look for and where matched evidence belongs in the
output assessment**. It does not describe the layout of source documents.

The extractor searches parsed text across all files under `--input-dir`,
recursively. It does not require fixed filenames, section headings, spreadsheet
columns, JSON keys, or document order. Source labels and paths are retained for
traceability. Run with `--structure-report output/structure.json` to see the
parsed files, locations, and example text blocks before tuning topics.

## Smallest useful config

```yaml
organization_name: null

topics:
  - name: General risks
    schema_target:
      kind: observation
      domain: General
      severity: Medium
    seed_phrases:
      - service interruption
      - delivery risk
    match_patterns:
      - '\b(?:risk|issue|gap)\b.{0,40}\b(?:increased|remains|was found)\b'
    sentiment_filter: any
```

`seed_phrases` and `match_patterns` are alternative or complementary ways to
recognize a topic. At least one must be provided for each topic. A pattern match
is a direct match and is kept regardless of the similarity threshold.

## Top-level keys

| Key | Required | Meaning |
| --- | --- | --- |
| `organization_name` | No | Assessment organization name. Use `null` to allow best-effort named-entity detection, or supply an explicit value. The CLI `--organization-name` overrides this value. |
| `topics` | Yes | Non-empty list of topic definitions. Topics are evaluated independently against the extracted sentences and rows. |

Unknown top-level keys are currently ignored. Keep configuration keys spelled
exactly as documented.

## Topic keys

Every item in `topics` is one topic:

| Key | Required | Meaning |
| --- | --- | --- |
| `name` | Yes | Human-readable topic label, used in logs and extraction summaries. It is not expected to appear in a source document. |
| `schema_target` | Yes | Defines the output location and any output metadata. |
| `seed_phrases` | One of this or `match_patterns` | List of natural-language examples of the concept. They are semantic hints, not required source headings or field names. Similarity uses TF-IDF/LSA and fuzzy text matching. |
| `match_patterns` | One of this or `seed_phrases` | List of Python regular expressions searched case-insensitively in extracted sentence text. A match is accepted directly. See [Regular-expression patterns](#regular-expression-patterns). |
| `sentiment_filter` | No | VADER sentiment filter: `any` (default), `negative`, `positive`, or `neutral`. Applied after topic matching. |
| `sim_threshold` | No | Per-topic override for the global `--sim-threshold`. Range is 0–1; higher values require a closer semantic/fuzzy match. A matching regex bypasses this threshold. |

Use phrases and patterns that describe the **subject matter**, not the shape of
the input file. For example, match `service interruption` rather than a fixed
JSON path such as `$.incident.description`.

### `schema_target`

`schema_target` is a mapping with the following keys:

| Key | Required | Meaning |
| --- | --- | --- |
| `kind` | Yes | Output category. Must be supported by the selected `--schema-type`. |
| `domain` | Depends on `kind` | Domain label or output domain key. Required for `domain_finding` and `domain_recommendation`; also labels top-level observations/recommendations. |
| `id` | Depends on `kind` | ITSM practice identifier for `practice_evidence` (must exist in the toolkit taxonomy), or capability label for FinOps `capability_evidence`. |
| `severity` | No | Observation severity: `Critical`, `High`, `Medium` (default), or `Low`. |
| `priority` | No | Recommendation priority: `P1`, `P2` (default), or `P3`. |
| `effort` | No | Recommendation effort: `Low`, `Medium` (default), or `High`. |

Supported `kind` values:

| `kind` | Supported schema | Output purpose |
| --- | --- | --- |
| `observation` | FinOps and ITSM maturity | Top-level finding/observation. |
| `recommendation` | FinOps and ITSM maturity | Top-level actionable recommendation. |
| `domain_finding` | FinOps and ITSM maturity | Finding under the supplied domain. |
| `domain_recommendation` | FinOps and ITSM maturity | Recommendation under the supplied domain. |
| `practice_evidence` | ITSM maturity only | Qualitative evidence for the ITSM practice named by `id`. The toolkit taxonomy supplies the practice name/domain. |
| `capability_evidence` | FinOps only | Qualitative evidence for the capability named by `id`. |

The extractor does not infer a maturity score, severity, priority, effort, or
destination from document structure. Those are output-schema decisions, so
provide them in `schema_target` when the defaults are not appropriate. Evidence
text is kept separate from numeric assessments.

For `domain_finding` and `domain_recommendation`, `domain` is the output key or
label, not a document heading. FinOps recognizes its canonical display labels
and otherwise normalizes the supplied label. ITSM domain keys are supplied by
the config.

## Regular-expression patterns

Patterns use Python's regular-expression syntax and are applied case-insensitively
to each extracted sentence. If any pattern matches, the sentence is accepted as
a topic match even when `--sim-threshold` would otherwise exclude it. Patterns
are useful for alternate wording, identifiers, metric formats, and text that
does not share many literal terms with a seed phrase.

```yaml
match_patterns:
  # Match multiple phrasings with a bounded amount of text between terms.
  - '\b(?:service|customer) (?:outage|interruption)\b'
  - '\b(?:risk|gap|issue)\b.{0,60}\b(?:increased|remains|was identified)\b'
  # Match common numeric forms; escape backslashes by using YAML single quotes.
  - '\b\d+(?:\.\d+)?\s?(?:%|percent)\b'
```

Patterns are plain regular expressions, not glob patterns. Avoid overly broad
patterns such as `.*`; they match every sentence. Keep expressions bounded (for
example, `.{0,60}` rather than `.*`) so matches stay local to a sentence.
Patterns are compiled when the config loads; invalid expressions produce a
configuration error.

## Example: schema-neutral starter

`deterministic_extractor_topics_generic.sample.yaml` is a general starter for
mixed or unfamiliar document collections. Its broad findings and recommendation
topics work with either `--schema-type finops` or `--schema-type itsm_maturity`.
Adapt its phrases and patterns to the terms in the actual assessment rather
than assuming the source documents use specific headings.

The comprehensive FinOps and ITSM samples are domain-specific topic catalogs.
They search the same structure-agnostic parsed content, but their taxonomy
destinations and topic vocabulary are specific to those assessment domains.
Use them when those domains are intended; they are not universal classifiers
for unrelated subject areas.

## Input parsing and structure inspection

Directories are traversed recursively. Supported binary document readers include
PDF, DOCX, PPTX, XLSX, and legacy XLS. CSV/TSV, Markdown, HTML, XML, JSON, YAML,
TOML, INI, and plain UTF-8/UTF-16 text are also parsed. For unregistered
extensions, the extractor attempts structured JSON/XML/YAML detection and then
plain-text decoding; binary or unreadable files are skipped with a log message.
An arbitrary proprietary binary format cannot be decoded without an appropriate
format-specific reader.

Structured inputs retain structural paths in `location` (for example
`JSON $.records[2]` or `XML /report[1]/section[2]/item[1]`). Spreadsheet and
delimited rows retain cell/column positions. Markdown headings are included as
context. Source-document paths are relative to the input directory, preventing
same-named files in separate subdirectories from becoming indistinguishable.

To inspect what was found:

```bash
uv run --directory shared/process_toolkit --extra deterministic-nlp \
    python ../../scripts/deterministic_extractor.py \
    --input-dir path/to/documents \
    --topics-config ../../scripts/deterministic_extractor_topics_generic.sample.yaml \
    --schema-type itsm_maturity \
    --output-json output/assessment.json \
    --structure-report output/source_structure.json
```

The structure report contains document names, parsed block locations, counts,
and up to five short text previews per document. It can include excerpts from
source documents; keep it in an appropriately protected location.

## YAML authoring notes

- Quote strings containing `:`, `#`, braces, or YAML-significant punctuation.
- Use single-quoted regex strings so backslashes such as `\b` remain unchanged.
- Keep `seed_phrases` and `match_patterns` as YAML lists, even for one entry.
- `sentiment_filter` filters model sentiment, not assessment severity.
- Each topic has an independent `--max-statements-per-topic` limit. Similar
  topics may therefore capture the same source sentence.
- Use the `--structure-report` option to inspect unfamiliar document collections;
  do not encode paths or field names as a substitute for topic language.
