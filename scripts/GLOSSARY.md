# Deterministic Extractor: Topics YAML User Guide

This guide explains how to create, tune, and validate the JSON/YAML file supplied
to `--topics-config`. It is written for people adapting the extractor to a new
FinOps assessment or another collection of mixed-format documents.

The config answers two questions:

1. **What concepts should the extractor look for?**
2. **Where should evidence for each concept go in the output assessment?**

It does **not** describe the source files' layout. Topics are not bound to fixed
filenames, headings, JSON keys, table columns, or page order. The extractor reads
content from all supported files under the input directory, recursively, and
matches text to each topic. However, it is still deterministic rule/statistical
matching—not a general-purpose AI reader. It will only find concepts expressed
by the configured seed phrases and regular expressions, and those rules can
produce misses or false positives. Review output before treating it as a
completed assessment.

## 1. Choose a starting config

| Sample | Start here when... |
| --- | --- |
| `deterministic_extractor_topics_finops_comprehensive.sample.yaml` | The assessment is about FinOps Foundation capabilities, the legacy FinOps domains, and common FinOps risks/recommendations. |
| `deterministic_extractor_topics_generic.sample.yaml` | The material spans unfamiliar or mixed subject areas. It provides broad issue/recommendation topics, not a complete domain taxonomy. |
| `deterministic_extractor_topics_finops.sample.yaml` | You want a short FinOps example to copy and modify. |
| `deterministic_extractor_topics_comprehensive.sample.yaml` | The assessment is specifically ITSM maturity. |
| `deterministic_extractor_topics.sample.yaml` | You want a short ITSM example to copy and modify. |
| `deterministic_extractor_topics_c2m2.sample.yaml` | The assessment is a C2M2 v2.1 cybersecurity maturity assessment. Short example to extend. |
| `deterministic_extractor_topics_nist_csf.sample.yaml` | The assessment is a NIST CSF 2.0 cybersecurity assessment. Short example to extend. |

The comprehensive FinOps file is a useful out-of-the-box FinOps starting point.
It covers the capability and domain categories represented by this toolkit. It
does not guarantee that every relevant fact in every document will be detected:
different organizations use different terminology, abbreviations, and metrics.
For a new corpus, inspect parsed content, run the extractor, and tune the topic
phrases/patterns as described below.

## 2. Run the extractor and inspect what it reads

Install the optional packages and spaCy model:

```bash
uv sync --project shared/process_toolkit --extra deterministic-nlp
uv run --system-certs --project shared/process_toolkit --extra deterministic-nlp \
    python -m spacy download en_core_web_sm
```

`--system-certs` tells uv to use the operating system's trusted certificate
store while downloading the model. This is required on some managed networks
whose certificate authority is not included in uv's bundled trust store; TLS
certificate validation remains enabled.

If you run `uv sync` again later, rerun the model-install command too. The spaCy
model is installed separately from the project dependencies and is removed
when `uv sync` reconciles the environment.

Run it on a directory. The FinOps comprehensive sample is shown here; paths are
relative to the repository root. `uv --project` selects the environment without
changing the working directory.

```bash
uv run --project shared/process_toolkit --extra deterministic-nlp \
    python scripts/deterministic_extractor.py \
    --input-dir path/to/assessment_documents \
    --topics-config scripts/deterministic_extractor_topics_finops_comprehensive.sample.yaml \
    --schema-type finops \
    --organization-name "Example Organization" \
    --output-json output/finops_data.json \
    --structure-report output/source_structure.json
```

`--structure-report` writes a privacy-conscious structural inventory: document
and block counts, block kinds, detected section headings, table column counts,
and topic anchors with the names of captured fields. It omits filenames, body
text, and table-cell values. Use it to confirm that the expected documents and
useful structure were recognized.

Add `--verbose` (or `-v`) to see how each topic is being matched:

```bash
uv run --project shared/process_toolkit --extra deterministic-nlp \
    python scripts/deterministic_extractor.py \
    --input-dir path/to/assessment_documents \
    --topics-config scripts/deterministic_extractor_topics_finops_comprehensive.sample.yaml \
    --schema-type finops \
    --output-json output/finops_data.json \
    --verbose
```

Verbose diagnostics include recognized document structure, each topic's seed
phrases, regex patterns, and threshold; document index and location type; LSA,
fuzzy, regex, and combined scores; sentiment result when evaluated; the
match/exclusion reason; and whether a candidate was retained or removed by the
per-topic limit. Section headings may be printed to help tune structural
recognition. File names, document body text, and table values are not logged.
For example, look for `decision=matched_by_regex`,
`decision=matched_by_similarity`, `decision=below_similarity_threshold`,
`decision=excluded_by_sentiment`, and `decision=excluded_by_topic_limit`.
This mode can produce a lot of output on large corpora. Matching scores and
locations can still reveal processing metadata, so review output before
sharing it.

The input directory is traversed recursively. Supported binary document readers
include PDF, DOCX, PPTX, XLS, and XLSX. Text formats include CSV/TSV, Markdown,
HTML, XML, JSON, YAML, TOML, INI, and UTF-8/UTF-16 text. Unknown extensions are
attempted as structured text or plain text. Proprietary binary formats without
a reader cannot be decoded and are skipped with a log message. Legacy binary
`.doc` and `.ppt` files are not supported; use `.docx` and `.pptx`.

## 3. YAML syntax essentials

YAML uses indentation to express mappings and lists. Use spaces, not tabs.
Indentation is significant; two spaces per level is a common convention.

### Mapping

A mapping associates a key with a value:

```yaml
organization_name: "Example Organization"
sentiment_filter: any
```

The colon separates key and value. Add a space after the colon. The quotes
around `Example Organization` are optional here, but quoting strings is a good
habit when they contain punctuation or could be mistaken for a YAML value.

### List

A list contains repeated values, each introduced by `-`:

```yaml
seed_phrases:
  - "commitment coverage"
  - "reserved instances"
  - "savings plans"
```

Keep list entries on separate lines. A compact list is also valid YAML:

```yaml
seed_phrases: ["commitment coverage", "reserved instances", "savings plans"]
```

### Nested mapping and list

Each list item under `topics` is a mapping with its own keys. `schema_target`
is itself a nested mapping:

```yaml
topics:
  - name: "Low commitment coverage"
    schema_target:
      kind: observation
      domain: "Rate Optimization"
      severity: High
    seed_phrases:
      - "commitment coverage"
      - "on-demand spend"
```

Do not align fields by adding arbitrary spaces. Keep each child indented
consistently beneath its parent.

### Strings, quoting, comments, and special values

- Quote text containing `:`, `#`, braces, brackets, or YAML punctuation. For
  example: `domain: "Cost Allocation & Metadata"`.
- A `#` begins a comment when it is outside a quoted string.
- Use single quotes for regular expressions so backslashes remain literal:
  `'\bword\b'`. In YAML double quotes, backslashes may be interpreted as escape
  sequences.
- Use `null` for no explicit organization name. The extractor then attempts a
  best-effort organization-name guess; for real work, prefer
  `--organization-name`.
- Bare YAML values like `true`, `false`, `null`, and some numbers are parsed as
  non-string values. Quote them if the literal text itself is intended.

## 4. Top-level configuration keys

The top level must be a mapping/object containing `topics`.

| Key | Required | Type | Meaning |
| --- | --- | --- | --- |
| `organization_name` | No | String or `null` | Organization name to put in the assessment metadata. The CLI `--organization-name` takes precedence. If omitted or null, the extractor attempts to find the most frequent spaCy `ORG` entity; this is only a guess. |
| `topics` | Yes | Non-empty list | The independent topic rules to apply. Every item must have a name, output target, and at least one seed phrase or regex pattern. |

Unknown top-level keys do not affect extraction. Avoid adding custom fields
unless the code has been extended to use them.

## 5. Topic definition keys

Each element of `topics` describes one concept:

| Key | Required | Type | Meaning |
| --- | --- | --- | --- |
| `name` | Yes | String | Human-readable label shown in the extraction summary. It need not occur in the documents. Names should be unique, because the summary counts matches by name. |
| `schema_target` | Yes | Mapping | Selects the output category and sets its destination/metadata. |
| `seed_phrases` | One of this or `match_patterns` | List of strings | Examples of the concept in natural language. Used for TF-IDF/LSA similarity and fuzzy text matching. These are concepts, not expected headings or exact field names. |
| `match_patterns` | One of this or `seed_phrases` | List of strings | Python regular expressions applied case-insensitively to extracted sentence text. For `inherit_context` topics, source lines are tested as section anchors. Named groups on capability anchors are copied to fields of the same name in the capability output. Any matching pattern directly accepts the sentence, independent of the similarity threshold. |
| `sentiment_filter` | No | String | Sentiment condition: `any` (default), `negative`, `positive`, or `neutral`. Applied after the sentence passes topic matching. |
| `sim_threshold` | No | Number from 0 to 1 | Override the CLI-wide `--sim-threshold` for this topic. Higher means a closer phrase similarity is required. Regex matches bypass this cutoff. |
| `inherit_context` | No | Boolean | Default `false`. When `true`, a line matching this topic's regex starts a context section; subsequent lines/paragraphs are assigned to that topic until another contextual topic heading or a document section heading. Requires `match_patterns`. |
| `include_context_heading` | No | Boolean | Controls whether a matched context heading is also emitted as evidence. Defaults to `false` when a regex has named capture groups, otherwise `true`. Set `false` for headings that are only boundaries; set `true` to retain the heading as evidence. Applies only with `inherit_context`. |

You may use seed phrases and patterns together. The extractor accepts a sentence
when a regex matches **or** its blended similarity meets the active threshold.
Patterns are useful for predictable alternate terms; seed phrases are useful
when wording varies but remains semantically similar.

### Context-aware topic capture

Use `inherit_context: true` when a document names a topic in a heading and the
evidence below it uses generic labels or paragraphs that do not repeat the
topic name. The regex match is the explicit section boundary; the extractor
does not infer which topic generic text belongs to.

```yaml
- name: "Interview report - Data Ingestion"
  schema_target:
    kind: capability_evidence
    id: "Data Ingestion"
  seed_phrases:
    - "Data Ingestion | Crawl | Medium confidence"
  sim_threshold: 1.0
  match_patterns:
    - '(?m)^[ \t]*Data Ingestion[ \t]*(?:\|[ \t]*|[ \t]+)(?:Crawl|Walk|Run|Not assessed)(?:[ \t]*\|[ \t]*|[ \t]+)(?:Low|Medium|High)(?:[ \t]+confidence)?[ \t]*$'
  inherit_context: true
  sentiment_filter: any
```

In this example, either a register row such as `Data Ingestion Crawl Medium`
or a detailed heading such as `Data Ingestion | Crawl | Medium confidence`
starts the section. The following evidence paragraphs—including labels such
as `Evidence:`, `What works:`, `Why Crawl:`, and `Improve:`—remain associated
with Data Ingestion until a new contextual topic heading or a structural
document heading is encountered. The evidence body is kept together rather
than independently matched against every topic.

By default, a matched heading without named capture groups is also emitted as
evidence. A pattern with named groups is treated as structured metadata by
default, so its heading is not repeated in prose. Override with
`include_context_heading: true` or `false` when needed. For example, a rating
row can use named groups to store its maturity and confidence instead of
adding `Data Ingestion | Crawl | Medium confidence` to `current_situation`:

```yaml
match_patterns:
  - '(?m)^[ \t]*(?:Column[ \t]*1:[ \t]*)?Data Ingestion[ \t]*(?:\|[ \t]*|[ \t]+)(?:Column[ \t]*2:[ \t]*)?(?P<current_maturity>Crawl|Walk|Run|Not assessed)(?:[ \t]*\|[ \t]*|[ \t]+)(?:Column[ \t]*3:[ \t]*)?(?P<confidence>Low|Medium|High)[ \t]*$'
  - '(?m)^[ \t]*Data Ingestion[ \t]*(?:\|[ \t]*|[ \t]+)(?:Crawl|Walk|Run|Not assessed)(?:[ \t]*\|[ \t]*|[ \t]+)(?:Low|Medium|High)[ \t]+confidence[ \t]*$'
inherit_context: true
```

Named group names are output field names. In the example, `current_maturity`
and `confidence` are saved as structured capability fields; `Not assessed`
sets `assessed: false` instead of an invalid maturity enum value. Keep the
second pattern ungrouped: it recognizes the detailed-section heading as a
context boundary without treating its repeated rating as a second data value.
The first pattern also accepts text dumps that include `Column 1:`, `Column
2:`, and `Column 3:` labels. Keep the evidence paragraphs under their heading
separately. For body-only observation
topics, the configured `schema_target.domain` is prefixed to the output
description so the section's identity remains clear even when the source
heading is omitted; keep those domain labels distinct so identical sentences
from different sections are not deduplicated together.

The extractor recognizes numbered headings, common title-case headings, and
short sentence-case headings (for example, `Framework reference`) as section
boundaries. It also resets inherited context at the end of each source file.

Use a narrow, line-anchored regex for the topic heading. The `(?m)` flag makes
`^` and `$` apply to each line inside a multi-line block; `[ \t]` limits spacing
to the current line. A high `sim_threshold` prevents the example seed phrase
from fuzzily matching unrelated text, while the regex still directly accepts
the heading. Context capture is opt-in and only applies within source files
that contain a matching anchor.

### How seed phrase matching works

The extractor vectorizes all corpus sentences and each topic's combined seed
phrases using TF-IDF unigrams/bigrams, then computes latent semantic similarity
with TruncatedSVD. It blends that score with the best RapidFuzz token-set
similarity against any individual seed phrase:

```text
combined similarity = 0.6 × LSA score + 0.4 × best fuzzy score
```

A sentence is a candidate if this score is at least the topic's threshold, or
if a configured regex matches. The overall default threshold is `0.25`; change
it with `--sim-threshold`. This score is a ranking/filtering heuristic, **not**
a calibrated probability or confidence that the sentence is correct.

Seed phrases are joined to make one topic vector for LSA. Include phrases that
belong to the same topic; avoid pooling many unrelated concepts into one topic.
The best fuzzy score is calculated against each phrase separately. Short,
generic phrases (such as `cost`, `management`, `good`, or `risk`) can match
unrelated content; prefer distinctive phrases such as `unallocated cloud
spend` or `commitment utilization`.

### Sentiment filter

The sentiment filter uses VADER's compound sentiment score:

- `any`: do not exclude by sentiment (recommended when evidence can be neutral).
- `negative`: require compound score at or below `-sentiment-threshold`.
- `positive`: require compound score at or above `sentiment-threshold`.
- `neutral`: require score strictly between those bounds.

The CLI default `--sentiment-threshold` is `0.05`. Sentiment is general-purpose
English sentiment, not domain understanding. Words such as “critical” can be
neutral in a technical context, and facts can be expressed without sentiment.
Use `any` if a sentiment filter would risk losing important evidence. Sentiment
does not set `schema_target.severity`.

## 6. `schema_target`: where evidence goes

`schema_target` is required. Its `kind` determines the output field; it is not
inferred from a filename or document section.

| `kind` | Valid `--schema-type` | Output destination |
| --- | --- | --- |
| `observation` | `finops`, `itsm_maturity`, `c2m2`, `nist_csf` | Top-level `observations_and_findings`. |
| `recommendation` | `finops`, `itsm_maturity`, `c2m2`, `nist_csf` | Top-level `actionable_recommendations`. |
| `domain_finding` | `finops`, `itsm_maturity`, `c2m2`, `nist_csf` | A domain's `findings` list. Requires `domain`. |
| `domain_recommendation` | `finops`, `itsm_maturity`, `c2m2`, `nist_csf` | A domain's `recommendations` list. Requires `domain`. |
| `practice_evidence` | `itsm_maturity`, `c2m2`, `nist_csf` | Qualitative evidence for one ITSM practice, C2M2 objective, or NIST CSF 2.0 category. Requires a valid taxonomy `id` of the chosen schema. |
| `capability_evidence` | `finops` only | Qualitative evidence for a FinOps capability. Requires an `id`. |

Using a target kind from another schema is a configuration error. Other
`schema_target` keys:

| Key | Used by | Meaning and default |
| --- | --- | --- |
| `domain` | observations, recommendations, domain targets | Domain label/key. Required for domain targets. For top-level entries it labels the finding/recommendation. It need not occur in the source files. |
| `id` | practice/capability evidence | ITSM practice (for example `"3.2"`), C2M2 objective (`"ASSET-1"`), or NIST CSF 2.0 category (`"GV.SC"`) identifier, or FinOps capability name used to merge evidence. |
| `severity` | observations | `Critical`, `High`, `Medium` (default), or `Low`. |
| `priority` | recommendations | `P1`, `P2` (default), or `P3`. |
| `effort` | recommendations | `Low`, `Medium` (default), or `High`. |

The extractor adds qualitative text and source evidence. It does not derive
numeric capability maturity, ITSM practice, C2M2 objective or NIST CSF 2.0 category scores, severity, priority, or effort
from the source sentence. Select the destination and these assessment labels
based on your methodology.

For ITSM `practice_evidence`, the config loader appends the chosen practice's
taxonomy name, short name, aliases, and description to your seed phrases. For
FinOps `capability_evidence`, provide your own `id` and seed phrases or regexes;
the extractor does not guess which FinOps taxonomy model a custom label belongs
to. Comprehensive sample topics show the expected identifiers.

### Output examples

An observation topic:

```yaml
- name: "Unallocated spend"
  schema_target:
    kind: observation
    domain: "Cost Allocation & Metadata"
    severity: High
  seed_phrases:
    - "unallocated cloud spend"
    - "costs cannot be attributed to teams"
  sentiment_filter: any
```

A FinOps domain finding:

```yaml
- name: "Tagging gaps"
  schema_target:
    kind: domain_finding
    domain: "Cost Allocation & Metadata"
  seed_phrases:
    - "tagging coverage"
    - "missing cost allocation tags"
  match_patterns:
    - '\b(?:untagged|unallocated)\b.{0,50}\b(?:spend|costs?)\b'
  sentiment_filter: any
```

A FinOps capability evidence topic:

```yaml
- name: "Allocation capability evidence"
  schema_target:
    kind: capability_evidence
    id: "Allocation"
  seed_phrases:
    - "allocate shared cloud costs"
    - "map spend to teams and products"
  match_patterns:
    - '\b(?:cost|spend)\b.{0,40}\b(?:allocation|attribution)\b'
  sentiment_filter: any
```

## 7. Regular-expression syntax and examples

`match_patterns` accepts a YAML list of Python regular-expression strings.
Patterns are compiled when the config loads; invalid syntax fails with a
configuration error. Matching is case-insensitive and searches the extracted
sentence text. It is not a glob, XPath, JSONPath, or document-layout selector.

Common regex pieces:

| Syntax | Meaning |
| --- | --- |
| `\b` | Word boundary. |
| `\d` | A digit. |
| `\s` | Whitespace. |
| `.` | Any character other than a newline. |
| `*` | Zero or more repetitions of the previous token. |
| `+` | One or more repetitions. |
| `?` | Optional previous token, or non-greedy marker after a quantifier. |
| `{2,5}` | Repeat previous token from two to five times. |
| `(...)` | Group tokens together. |
| `(?:...)` | Non-capturing group. |
| `a|b` | Match alternative `a` or `b`. |
| `[abc]` | Match one character from a set. |
| `[^abc]` | Match one character not in the set. |

Example:

```yaml
match_patterns:
  # Match multiple terms with no more than 50 characters between them.
  - '\b(?:reserved instances?|savings plans?)\b.{0,50}\b(?:underutilized|unused|low coverage)\b'
  # Match a percentage value, including decimals and optional whitespace.
  - '\b\d{1,3}(?:\.\d+)?\s?(?:%|percent)\b'
```

Use single quotes around regexes. In YAML single-quoted strings, a single quote
inside the value is represented by two single quotes; otherwise backslashes are
kept as written. Avoid `.*` unless you truly want to match across any amount of
text. Prefer bounded gaps such as `.{0,50}`. Overly broad patterns create many
false positives and bypass similarity filtering.

A regex match is direct acceptance, not a weak hint. Add negative/positive
sentiment only if appropriate, and use specific terms. Review `matched_patterns`
in each output evidence record to see which pattern triggered.

## 8. Mapping FinOps concepts to output

For a FinOps Foundation assessment, start with
`deterministic_extractor_topics_finops_comprehensive.sample.yaml`. Its
capability-evidence topics target capability labels, domain topics add grouped
findings/recommendations, and cross-cutting topics capture broader risks.

When adapting it:

1. Keep capability `id` values aligned with the capability names accepted by
   the output FinOps merge/schema. The comprehensive sample is the reference
   for supported labels in this repository.
2. Add synonyms, local terminology, and abbreviations to `seed_phrases`.
3. Add regex patterns for structured or predictable expressions: metric names,
   alternate abbreviations, or bounded combinations of terms.
4. Put findings and recommendations in separate topics if they need different
   output kinds, priority, or effort.
5. Do not invent maturity scores. The extractor preserves qualitative evidence
   and leaves numeric assessment to a human or a separately supported input.

Example of a customized topic for a company that calls commitment coverage
“discount-plan utilization”:

```yaml
- name: "Commitment coverage and discount utilization"
  schema_target:
    kind: capability_evidence
    id: "Rate Optimization"
  seed_phrases:
    - "reserved instance coverage"
    - "savings plan utilization"
    - "discount-plan utilization"
  match_patterns:
    - '\b(?:discount plan|commitment)\b.{0,40}\b(?:coverage|utilization|underused)\b'
  sentiment_filter: any
```

The names and categories are semantic. The source may call this capability
something else, store it under any JSON key, place it on any spreadsheet tab,
or describe it in a slide. Matching is performed on extracted text, not on
expected document structure.

## 9. Tuning and troubleshooting

### Too few matches

- Check `--structure-report` to ensure files were discovered and text was
  extracted from them.
- Add phrases that mirror vocabulary actually used by the assessment documents.
- Add a targeted `match_patterns` rule for known alternate wording.
- Lower `--sim-threshold` modestly. Lower values increase recall and may increase
  false positives.
- Check that `sentiment_filter` is not excluding neutral technical statements.
- Check the sentence length; fragments shorter than `--min-sentence-chars`
  (default 25) are discarded.

### Too many or irrelevant matches

- Make seed phrases more specific; avoid generic words.
- Narrow or remove broad regexes. A regex match bypasses the similarity cutoff.
- Raise `--sim-threshold`, or set a higher per-topic `sim_threshold`.
- Use `sentiment_filter` only when sentiment is an appropriate criterion.
- Reduce `--max-statements-per-topic` to retain fewer top-ranked sentences.
- Run with `--verbose` to identify which phrase/pattern and score admitted each
  sentence, or why a candidate was excluded.

### Wrong organization name

Set `organization_name` in YAML or pass `--organization-name`. Automatic
organization detection is a frequency-based entity guess and may select a
vendor, framework, or frequently mentioned term instead.

### A file appears to be skipped

Check logs and `--structure-report`. The reader supports common document and
structured-text formats, but not every proprietary binary format. Password-
protected, damaged, image-only, or scanned files may have no extractable text;
this tool does not perform OCR. Convert or preprocess such sources with an
approved text-extraction process before running this script.

### Sentence appears under several topics

Topics are evaluated independently. A sentence may match multiple topics and
therefore contribute evidence to each. Narrow the relevant seed phrases and
patterns if this is not intended.

## 10. Run as a dry run or generate deliverables

`--no-persist` validates and prints the matching summary without writing the
assessment JSON. It cannot be combined with `--generate-artifacts`.

To run extraction and generate Word, PowerPoint, and Excel assets in one command:

```bash
uv run --project shared/process_toolkit --extra deterministic-nlp \
    python scripts/deterministic_extractor.py \
    --input-dir path/to/assessment_documents \
    --topics-config scripts/deterministic_extractor_topics_finops_comprehensive.sample.yaml \
    --schema-type finops \
    --organization-name "Example Organization" \
    --output-json output/finops_data.json \
    --generate-artifacts \
    --artifact-output-dir output/finops_assets
```

Assets are generated only after valid JSON has been persisted. Extraction or
artifact-generation failures return a nonzero exit status. The generated JSON
and assets should still be reviewed as assessment inputs/outputs before use.

## 11. Fast reference

```yaml
organization_name: null       # optional organization name
topics:                       # required non-empty list
  - name: "Readable label"    # required; does not need to appear in source
    schema_target:            # required output destination
      kind: observation       # required; see supported kinds above
      domain: General         # depends on kind
      severity: Medium        # optional observation value
      priority: P2             # optional recommendation value
      effort: Medium           # optional recommendation value
      id: "Capability name"   # required only for practice/capability evidence
    seed_phrases:             # at least phrases or patterns
      - "specific concept wording"
    match_patterns:           # optional case-insensitive Python regex list
      - '\balternate wording\b'
    sentiment_filter: any     # any | negative | positive | neutral
    sim_threshold: 0.25       # optional number in [0, 1]
```

Not every `schema_target` field applies to every `kind`; use the tables above.
The command-line options and supported document formats are summarized in
[`README.md`](README.md).
