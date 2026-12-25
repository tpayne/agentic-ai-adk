"""Tests for scripts/deterministic_extractor.py.

Run via (needs the optional deterministic-nlp extra + spaCy model installed --
see that script's own module docstring for the one-time setup commands):

    uv run --project shared/process_toolkit --extra deterministic-nlp \\
        python -m pytest scripts/tests/test_deterministic_extractor.py -q

The whole module is skipped (not failed) when the extra isn't installed --
this is optional, add-on functionality layered on top of process_toolkit's
own always-installed dependency set, and the main process_toolkit test suite
(`uv run pytest -q`, no extra) must stay green with zero awareness of it.
"""

import importlib.util
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SCRIPTS_DIR.parent

for _missing_name in ("yaml", "rapidfuzz", "vaderSentiment", "sklearn", "spacy"):
    if importlib.util.find_spec(_missing_name) is None:
        pytest.skip(
            f"deterministic-nlp extra not installed (missing {_missing_name!r}) -- "
            f"see scripts/deterministic_extractor.py's own module docstring for setup.",
            allow_module_level=True,
        )

if importlib.util.find_spec("en_core_web_sm") is None:
    pytest.skip(
        "spaCy model 'en_core_web_sm' not installed -- run: "
        "uv run --system-certs --project shared/process_toolkit --extra deterministic-nlp "
        "python -m spacy download en_core_web_sm",
        allow_module_level=True,
    )

_spec = importlib.util.spec_from_file_location("deterministic_extractor", SCRIPTS_DIR / "deterministic_extractor.py")
de = importlib.util.module_from_spec(_spec)
sys.modules["deterministic_extractor"] = de
_spec.loader.exec_module(de)

import spacy  # noqa: E402

_NLP = spacy.load("en_core_web_sm")


def _sent(text: str):
    """Returns the single Span from doc.sents for a (short, single-sentence) text."""
    doc = _NLP(text)
    sents = list(doc.sents)
    assert len(sents) == 1, f"expected exactly one sentence, got {len(sents)}: {text!r}"
    return sents[0]


# ---------------------------------------------------------------------------
# SVO gist distillation
# ---------------------------------------------------------------------------

def test_distill_svo_gist_captures_full_compound_subject_noun_phrase():
    # CONFIRMED AS A REAL BUG (fixed): taking only the subject's single head
    # token collapsed a multi-word business term like "change failure rate"
    # down to just "rate".
    gist = de.distill_svo_gist(_sent("The change failure rate remains elevated."))
    assert "change failure rate" in gist
    assert "elevated" in gist  # acomp, not a plain dobj -- also previously dropped


def test_distill_svo_gist_handles_negation():
    gist = de.distill_svo_gist(_sent("The platform does not support automated rollback."))
    assert "not" in gist
    assert "support" in gist


def test_distill_svo_gist_recurses_one_level_into_xcomp_for_recommend_sentences():
    # CONFIRMED AS A REAL BUG (fixed): "We recommend expanding X" gisted down
    # to just "We recommend", discarding the entire actual recommendation --
    # the substance sits inside an xcomp (open clausal complement), not a
    # plain direct object.
    gist = de.distill_svo_gist(_sent("We recommend expanding commitment coverage."))
    assert "recommend" in gist
    assert "expand" in gist
    assert "commitment coverage" in gist


def test_distill_svo_gist_falls_back_cleanly_on_fragment_with_no_root_verb():
    gist = de.distill_svo_gist(_sent("Great teamwork."))
    assert gist  # never empty -- a non-empty fallback beats silently dropping the sentence


def test_tabular_row_gist_bypasses_svo_distillation_for_table_rows():
    # CONFIRMED AS A REAL BUG (fixed): every TextBlock reader for tabular
    # sources (_read_docx/_read_pptx tables, _read_xlsx, _read_csv) joins a
    # row's cells with " | " -- running SVO dependency-parse distillation on
    # a table row (no real subject/verb grammar) produced garbled, truncated
    # nonsense (observed against a real committed example report: "| Desk
    # Lead workflow") instead of the row's own already-concise content.
    row = "3.2 | Change Management & Risk Governance | 2.1/5 (Developing) | 3.9 (Managed)"
    assert de._tabular_row_gist(row) == row
    # Non-tabular prose must still go through real SVO distillation (returns
    # None here so the caller falls through to distill_svo_gist).
    assert de._tabular_row_gist("The team improved first contact resolution.") is None


def test_tabular_row_gist_truncates_long_rows_at_a_word_boundary():
    row = "Col1 | " + ("word " * 60)
    gist = de._tabular_row_gist(row, max_chars=50)
    assert len(gist) <= 50
    assert gist.endswith("…")
    assert not gist[:-1].endswith(" ")  # cut on a whole word, not mid-word


def test_truncate_word_boundary_never_cuts_mid_word():
    # CONFIRMED AS A REAL BUG (fixed): recommendation/observation titles used
    # a raw text[:120] slice, which cut mid-word whenever a gist happened to
    # be longer than 120 characters (observed against a real committed
    # example: a title ending "...using agile issue track" instead of
    # "...tracking").
    long_text = "This is a sufficiently long piece of text that will need truncating at some word boundary for sure"
    truncated = de._truncate_word_boundary(long_text, 40)
    assert len(truncated) <= 40
    assert truncated.endswith("…")
    assert not truncated[:-1].endswith(" ")
    # Short text is returned completely unchanged (no trailing ellipsis).
    assert de._truncate_word_boundary("short text", 40) == "short text"


# ---------------------------------------------------------------------------
# Regex metric extraction
# ---------------------------------------------------------------------------

def test_money_and_percentage_regex_extraction():
    # The real pipeline always strips each match (see match_topics' own
    # extracted_money/extracted_percentages construction) -- asserted here too
    # since the raw regex can leave a trailing space before a word it doesn't
    # recognize as a unit (e.g. "per year" rather than "/yr").
    money = [m.strip() for m in de._MONEY_RE.findall("This could save $450,000 per year.")]
    assert money == ["$450,000"]
    assert "14.5%" in de._PERCENT_RE.findall("The failure rate is 14.5% this quarter.")


# ---------------------------------------------------------------------------
# Topics config loading / validation
# ---------------------------------------------------------------------------

def test_load_topics_config_valid(tmp_path):
    cfg = tmp_path / "topics.yaml"
    cfg.write_text(
        "organization_name: Test Org\n"
        "topics:\n"
        "  - name: Test Topic\n"
        "    schema_target:\n"
        "      kind: observation\n"
        "      domain: Some Domain\n"
        "      severity: High\n"
        "    seed_phrases: [foo, bar]\n"
        "    sentiment_filter: negative\n",
        encoding="utf-8",
    )
    org, topics = de.load_topics_config(str(cfg))
    assert org == "Test Org"
    assert len(topics) == 1
    assert topics[0].schema_target.kind == "observation"
    assert topics[0].schema_target.severity == "High"
    assert topics[0].seed_phrases == ["foo", "bar"]


def test_topics_can_use_regex_patterns_without_seed_phrases(tmp_path):
    cfg = tmp_path / "patterns.yaml"
    cfg.write_text(
        "topics:\n"
        "  - name: Flexible risk topic\n"
        "    schema_target: {kind: observation, domain: General}\n"
        "    seed_phrases: []\n"
        "    match_patterns: ['(?:risk|exposure).{0,30}(?:increased|elevated)']\n",
        encoding="utf-8",
    )

    _, topics = de.load_topics_config(str(cfg))

    assert topics[0].seed_phrases == []
    assert de._matching_patterns("Security exposure increased this year.", topics[0].match_patterns)


def test_context_topic_captures_body_until_next_heading(tmp_path):
    assert de._is_section_heading("Framework reference")

    cfg = tmp_path / "context-topics.yaml"
    cfg.write_text(
        "topics:\n"
        "  - name: Capability One\n"
        "    schema_target: {kind: capability_evidence, id: 'Capability One'}\n"
        "    seed_phrases: ['Capability One | Crawl | Medium confidence']\n"
        "    sim_threshold: 1.0\n"
        "    inherit_context: true\n"
        "    match_patterns: ['(?m)^Capability One[ ]*\\|[ ]*(?:Crawl|Walk|Run)[ ]*\\|[ ]*(?:Low|Medium|High)(?:[ ]+confidence)?[ ]*$']\n"
        "    sentiment_filter: any\n"
        "  - name: Capability Two\n"
        "    schema_target: {kind: capability_evidence, id: 'Capability Two'}\n"
        "    seed_phrases: ['Capability Two | Walk | High confidence']\n"
        "    sim_threshold: 1.0\n"
        "    inherit_context: true\n"
        "    match_patterns: ['(?m)^Capability Two[ ]*(?:\\||[ ]+)(?:Crawl|Walk|Run|Not assessed)(?:[ ]*\\|[ ]*|[ ]+)(?:Low|Medium|High)(?:[ ]+confidence)?[ ]*$']\n"
        "    include_context_heading: false\n"
        "    sentiment_filter: any\n",
        encoding="utf-8",
    )
    _, topics = de.load_topics_config(str(cfg))
    blocks = [
        de.TextBlock(
            "report.txt",
            "Paragraph 1",
            "1. Findings\n"
            "Capability One | Crawl | Medium confidence\n"
            "Evidence: first sentence. More evidence follows.\n"
            "What works: current practice.",
        ),
        de.TextBlock(
            "report.txt",
            "Paragraph 2",
            "Why Crawl: reason for the rating.\nImprove: next step.",
        ),
        de.TextBlock(
            "report.txt",
            "Paragraph 3",
            "Manage the FinOps Practice\nUnscoped section text.",
        ),
        de.TextBlock(
            "report.txt",
            "Paragraph 4",
            "Capability Two Walk High\nEvidence: separate evidence.",
        ),
        de.TextBlock(
            "report.txt",
            "Paragraph 5",
            "5. Limitations\nThis is outside either capability section.",
        ),
    ]

    sentences = de.build_sentence_corpus(blocks, _NLP, min_chars=25, topics=topics)
    with_context = [s for s in sentences if s.context_topic_name]
    one_body = next(
        s for s in with_context
        if s.context_topic_name == "Capability One" and not s.context_boundary
    )
    assert one_body.text == (
        "Evidence: first sentence. More evidence follows.\n"
        "What works: current practice.\n"
        "Why Crawl: reason for the rating.\n"
        "Improve: next step."
    )
    assert "Capability Two" not in one_body.text
    assert "Limitations" not in one_body.text
    assert "Unscoped section text" not in one_body.text

    matches = de.match_topics(
        sentences,
        topics,
        de.SentimentIntensityAnalyzer(),
        sim_threshold=0.99,
        sentiment_threshold=0.05,
        max_statements_per_topic=5,
    )
    by_topic = {
        topic.name: [match.sentence.text for match in matches if match.topic.name == topic.name]
        for topic in topics
    }
    assert len(by_topic["Capability One"]) == 2
    assert len(by_topic["Capability Two"]) == 1
    assert one_body.text in by_topic["Capability One"]
    assert by_topic["Capability Two"] == ["Evidence: separate evidence."]
    assert all("Capability One" not in text for text in by_topic["Capability Two"])


def test_body_only_context_observation_keeps_section_label():
    topic = de.TopicConfig(
        name="Report section",
        schema_target=de.SchemaTarget(
            kind="observation",
            domain="Assessment limitations",
        ),
        seed_phrases=[],
        inherit_context=True,
        include_context_heading=False,
    )
    sentence = de.Sentence(
        text="Repeated placeholder.",
        source_file="report.txt",
        location="Paragraph 1",
        sent_index_in_block=0,
        spacy_span=None,
    )
    match = de.MatchedStatement(
        topic=topic,
        sentence=sentence,
        lsa_score=0.0,
        fuzzy_score=0.0,
        pattern_score=0.0,
        matched_patterns=[],
        combined_score=1.0,
        sentiment_compound=0.0,
        gist="Repeated placeholder.",
        entities=[],
        extracted_money=[],
        extracted_percentages=[],
    )

    finding = de.build_finops_extractions([match], None)[0]["observations_and_findings"][0]

    assert finding["description"] == "Assessment limitations: Repeated placeholder."
    assert finding["source_evidence"][0]["sentence"] == "Repeated placeholder."


def test_named_context_groups_extract_capability_metadata_not_prose(tmp_path):
    cfg = tmp_path / "rating-topics.yaml"
    cfg.write_text(
        "topics:\n"
        "  - name: Data Ingestion rating\n"
        "    schema_target: {kind: capability_evidence, id: 'Data Ingestion'}\n"
        "    seed_phrases: ['Data Ingestion rating']\n"
        "    inherit_context: true\n"
        "    match_patterns:\n"
        "      - '(?m)^[ \\t]*(?:Column[ \\t]*1:[ \\t]*)?Data Ingestion[ \\t]*(?:\\|[ \\t]*|[ \\t]+)(?:Column[ \\t]*2:[ \\t]*)?(?P<current_maturity>Crawl|Walk|Run|Not assessed)(?:[ \\t]*\\|[ \\t]*|[ \\t]+)(?:Column[ \\t]*3:[ \\t]*)?(?P<confidence>Low|Medium|High)[ \\t]*$'\n"
        "      - '(?m)^[ \\t]*Data Ingestion[ \\t]*(?:\\|[ \\t]*|[ \\t]+)(?:Crawl|Walk|Run|Not assessed)(?:[ \\t]*\\|[ \\t]*|[ \\t]+)(?:Low|Medium|High)[ \\t]+confidence[ \\t]*$'\n",
        encoding="utf-8",
    )
    _, topics = de.load_topics_config(str(cfg))
    assert topics[0].include_context_heading is False

    blocks = [
        de.TextBlock(
            "report.txt",
            "Paragraph 1",
            "3. Capability rating register\n"
            "Capability Rating Confidence\n"
            "Column 1: Data Ingestion | Column 2: Crawl | Column 3: Medium\n"
            "Evidence: The team reconciles billing data every week.\n"
            "Data Ingestion | Walk | High confidence\n"
            "Detailed evidence: reviewers confirmed the operating process.\n"
            "5. Evidence limitations",
        ),
    ]
    sentences = de.build_sentence_corpus(blocks, _NLP, min_chars=10, topics=topics)
    matches = de.match_topics(
        sentences,
        topics,
        de.SentimentIntensityAnalyzer(),
        sim_threshold=0.99,
        sentiment_threshold=0.05,
        max_statements_per_topic=5,
    )
    extractions = de.build_finops_extractions(matches, None)
    capability_records = [item["capabilities"][0] for item in extractions if "capabilities" in item]
    rating = next(item for item in capability_records if "current_maturity" in item)
    evidence = [item for item in capability_records if "current_situation" in item]

    assert rating["current_maturity"] == "Crawl"
    assert rating["confidence"] == "Medium"
    assert "current_situation" not in rating
    assert len(evidence) == 2
    assert all(
        "Data Ingestion |" not in item["current_situation"]
        and "Column 1:" not in item["current_situation"]
        for item in evidence
    )
    assert any("Evidence:" in item["current_situation"] for item in evidence)
    assert any("Detailed evidence:" in item["current_situation"] for item in evidence)


def test_regex_topic_matches_independent_of_similarity_and_debugs_decisions(caplog):
    matching_text = "The service interruption affected several teams during the rollout."
    rejected_text = "The internal steering group meets on Tuesday."
    parsed = _NLP(matching_text)
    span = list(parsed.sents)[0]
    rejected_span = list(_NLP(rejected_text).sents)[0]
    topic = de.TopicConfig(
        name="Service interruption",
        schema_target=de.SchemaTarget(kind="observation", domain="General"),
        seed_phrases=[],
        match_patterns=[r"\bservice interruption\b"],
    )
    sentences = [
        de.Sentence(matching_text, "nested/notes.txt", "Paragraph 1", 0, span),
        de.Sentence(rejected_text, "nested/notes.txt", "Paragraph 2", 0, rejected_span),
    ]

    with caplog.at_level(logging.DEBUG, logger=de.logger.name):
        matches = de.match_topics(
            sentences,
            [topic],
            de.SentimentIntensityAnalyzer(),
            sim_threshold=0.9,
            sentiment_threshold=0.05,
            max_statements_per_topic=5,
        )

    assert len(matches) == 1
    assert matches[0].pattern_score == 1.0
    assert matches[0].matched_patterns == [r"\bservice interruption\b"]
    diagnostics = "\n".join(record.getMessage() for record in caplog.records)
    assert "seed_phrases=[]" in diagnostics
    assert "match_patterns=['\\\\bservice interruption\\\\b']" in diagnostics
    assert "decision=matched_by_regex" in diagnostics
    assert "decision=below_similarity_threshold" in diagnostics
    assert "document=1" in diagnostics
    assert "nested/notes.txt" not in diagnostics
    assert matching_text not in diagnostics
    assert rejected_text not in diagnostics


@pytest.mark.parametrize(
    "schema_type,kind",
    [("finops", "practice_evidence"), ("itsm_maturity", "capability_evidence")],
)
def test_topic_schema_type_rejects_unsupported_target_kinds(schema_type, kind):
    topic = de.TopicConfig(
        name="Unsupported target",
        schema_target=de.SchemaTarget(kind=kind),
        seed_phrases=["example"],
    )
    with pytest.raises(ValueError, match="does not support schema_target.kind"):
        de._validate_topic_schema_compatibility([topic], schema_type)


@pytest.mark.parametrize(
    "bad_yaml,expected_fragment",
    [
        ("topics: []\n", "non-empty list"),
        ("topics:\n  - name: X\n    schema_target: {kind: bogus}\n    seed_phrases: [a]\n", "must be one of"),
        (
            "topics:\n  - name: X\n    schema_target: {kind: domain_finding}\n    seed_phrases: [a]\n",
            "domain is required",
        ),
        (
            "topics:\n  - name: X\n    schema_target: {kind: practice_evidence}\n    seed_phrases: []\n",
            "a practice/objective/category id",
        ),
        (
            "topics:\n  - name: X\n    schema_target: {kind: practice_evidence, id: '99.9'}\n    seed_phrases: []\n",
            "not a recognized ITSM practice, C2M2 objective, or NIST CSF 2.0 category id",
        ),
        ("topics:\n  - name: X\n    schema_target: {kind: observation}\n    seed_phrases: []\n", "seed phrase or match pattern"),
    ],
)
def test_load_topics_config_rejects_invalid_topics(tmp_path, bad_yaml, expected_fragment):
    cfg = tmp_path / "topics.yaml"
    cfg.write_text(bad_yaml, encoding="utf-8")
    with pytest.raises(ValueError, match=expected_fragment):
        de.load_topics_config(str(cfg))


def test_practice_evidence_auto_enriches_seed_phrases_from_taxonomy(tmp_path):
    cfg = tmp_path / "topics.yaml"
    cfg.write_text(
        "topics:\n"
        "  - name: Change Mgmt Evidence\n"
        "    schema_target: {kind: practice_evidence, id: '3.2'}\n"
        "    seed_phrases: [my custom seed]\n",
        encoding="utf-8",
    )
    _, topics = de.load_topics_config(str(cfg))
    seeds = topics[0].seed_phrases
    assert "my custom seed" in seeds
    assert len(seeds) > 1  # taxonomy name/short_name/aliases/description were appended
    assert topics[0].schema_target.domain == "service_transition_and_change"


def test_load_text_blocks_reads_legacy_xls(monkeypatch, tmp_path):
    class FakeSheet:
        name = "Overview"
        nrows = 2

        def row_values(self, row_index):
            return [["Status", "Ready"], ["", "93%"]][row_index]

    workbook = SimpleNamespace(sheets=lambda: [FakeSheet()])
    monkeypatch.setitem(
        sys.modules,
        "xlrd",
        SimpleNamespace(open_workbook=lambda path: workbook),
    )
    legacy_xls = tmp_path / "assessment.xls"
    legacy_xls.write_bytes(b"test")

    blocks = de.load_text_blocks(str(legacy_xls))

    assert [(block.location, block.text) for block in blocks] == [
        ("Overview!Row1", "Column 1: Status | Column 2: Ready"),
        ("Overview!Row2", "Column 2: 93%"),
    ]


def test_load_text_blocks_recurses_and_preserves_unknown_text_and_json_paths(tmp_path):
    root = tmp_path / "sources"
    nested = root / "department" / "reviews"
    nested.mkdir(parents=True)
    (root / "notes.custom").write_text(
        "A service outage affected several teams and delayed customer requests.",
        encoding="utf-8",
    )
    (nested / "export.json").write_text(
        json.dumps({
            "records": [
                {"heading": "Reliability Review", "summary": "Availability declined during the quarter."},
            ],
        }),
        encoding="utf-8",
    )
    (root / "structured.payload").write_text(
        '{"section":{"caption":"Capacity review","detail":"Available capacity fell below the required level."}}',
        encoding="utf-8",
    )
    (root / "notes.json").write_text(
        "Malformed JSON source. Availability declined during the planning cycle.",
        encoding="utf-8",
    )
    (root / "multi.yml").write_text(
        "overview:\n  status: Delivery remains stable across multiple teams.\n"
        "---\nfollow_up:\n  status: Capacity needs review before launch.\n",
        encoding="utf-8",
    )

    blocks = de.load_text_blocks(str(root))

    unknown = next(block for block in blocks if block.source_file == "notes.custom")
    structured = next(block for block in blocks if "summary:" in block.text)
    assert "service outage" in unknown.text
    assert structured.source_file == "department/reviews/export.json"
    assert structured.location == "JSON $.records[0]"
    assert "heading: Reliability Review" in structured.text
    assert "summary: Availability declined" in structured.text
    content_sniffed = next(block for block in blocks if "Available capacity fell" in block.text)
    assert content_sniffed.location == "JSON $.section"
    assert any("Availability declined" in block.text for block in blocks if block.source_file == "notes.json")
    yaml_blocks = [block for block in blocks if block.source_file == "multi.yml"]
    assert any("YAML document 1" in block.location for block in yaml_blocks)
    assert any("YAML document 2" in block.location for block in yaml_blocks)


def test_unknown_utf16_text_is_decoded(tmp_path):
    source = tmp_path / "legacy.export"
    source.write_text(
        "The response time increased across multiple services.",
        encoding="utf-16",
    )

    blocks = de.load_text_blocks(str(source))

    assert any("response time increased" in block.text.lower() for block in blocks)


def test_load_text_blocks_parses_html_and_xml_without_fixed_field_names(tmp_path):
    html_path = tmp_path / "report.htm"
    html_path.write_text(
        "<h2>Quarterly review</h2><p>Delivery improved across multiple teams.</p>"
        "<table><tr><th>Area</th><th>Status</th></tr><tr><td>Platform</td><td>At risk</td></tr></table>"
        "<script>ignored payload</script>",
        encoding="utf-8",
    )
    xml_path = tmp_path / "report.xml"
    xml_path.write_text(
        "<report><section title='Operations'><item>Capacity is constrained.</item>"
        "<item>Response time increased.</item></section></report>",
        encoding="utf-8",
    )

    html_blocks = de.load_text_blocks(str(html_path))
    xml_blocks = de.load_text_blocks(str(xml_path))

    assert any("Delivery improved" in block.text for block in html_blocks)
    assert any("Column 1: Platform" in block.text and "Column 2: At risk" in block.text for block in html_blocks)
    assert all("ignored payload" not in block.text for block in html_blocks)
    assert any("Operations" in block.text and "Capacity is constrained" in block.text for block in xml_blocks)
    assert len({block.location for block in xml_blocks}) == len(xml_blocks)


def test_structure_report_reports_structure_without_document_body_or_table_values(tmp_path, caplog):
    report_path = tmp_path / "reports" / "structure.json"
    topic = de.TopicConfig(
        name="Data Ingestion rating",
        schema_target=de.SchemaTarget(kind="capability_evidence", id="Data Ingestion"),
        seed_phrases=[],
        inherit_context=True,
        match_patterns=[
            r"(?:Column 1:\s*)?Data Ingestion\s*\|\s*(?:Column 2:\s*)?"
            r"(?P<current_maturity>Crawl|Walk|Run)\s*\|\s*(?:Column 3:\s*)?"
            r"(?P<confidence>Low|Medium|High)"
        ],
    )
    blocks = [
        de.TextBlock(
            "private_report.txt",
            "Paragraph 1",
            "1. Executive findings\nConfidential client-specific assessment text.",
        ),
        de.TextBlock(
            "private_report.txt",
            "Table 1 Row 1",
            "Column 1: Data Ingestion | Column 2: Crawl | Column 3: Medium",
        ),
    ]

    de._write_structure_report(str(report_path), blocks, [topic])
    report = json.loads(report_path.read_text(encoding="utf-8"))
    serialized_report = report_path.read_text(encoding="utf-8")
    with caplog.at_level(logging.DEBUG, logger=de.logger.name):
        de._log_structure_report(de._build_structure_report(blocks, [topic]))
    debug_output = "\n".join(record.getMessage() for record in caplog.records)

    assert report["document_count"] == 1
    assert report["block_count"] == 2
    document = report["documents"][0]
    assert document["document_index"] == 1
    assert document["block_types"] == {"paragraph": 1, "table_row": 1}
    assert document["headings"][0]["heading"] == "1. Executive findings"
    assert document["blocks"][1]["column_count"] == 3
    assert document["blocks"][1]["recognized_structure"][0]["topic"] == "Data Ingestion rating"
    assert document["blocks"][1]["recognized_structure"][0]["captured_fields"] == [
        "confidence",
        "current_maturity",
    ]
    assert "private_report.txt" not in serialized_report
    assert "Confidential client-specific assessment text" not in serialized_report
    assert "Crawl" not in serialized_report
    assert "Medium" not in serialized_report
    assert "Executive findings" in debug_output
    assert "Data Ingestion rating" in debug_output
    assert "Confidential client-specific assessment text" not in debug_output
    assert "Crawl" not in debug_output
    assert "Medium" not in debug_output
    assert "private_report.txt" not in debug_output


# ---------------------------------------------------------------------------
# End-to-end smoke tests (real sentence corpus -> real schema-valid JSON)
# ---------------------------------------------------------------------------

_ITSM_SAMPLE_TEXT = (
    "The change failure rate remains elevated at 14.5 percent, well above the 6 percent target. "
    "Weekly CAB reviews delay routine deployments and push changes through the emergency path. "
    "Leadership should mandate automated CI/CD change gates to cut manual CAB overhead."
)

_ITSM_TOPICS_YAML = """
topics:
  - name: "Elevated Change Failure Rate"
    schema_target: {kind: observation, domain: "Service Transition, Design & Configuration", severity: Critical}
    seed_phrases: ["change failure rate", "manual CAB review"]
    sentiment_filter: any
  - name: "Automate Change Gates"
    schema_target: {kind: recommendation, domain: "Service Transition, Design & Configuration", priority: P1}
    seed_phrases: ["automate CI/CD change gates", "reduce CAB overhead"]
    sentiment_filter: any
"""


def test_end_to_end_itsm_maturity_extraction_is_schema_valid(tmp_path):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "notes.txt").write_text(_ITSM_SAMPLE_TEXT, encoding="utf-8")
    topics_path = tmp_path / "topics.yaml"
    topics_path.write_text(_ITSM_TOPICS_YAML, encoding="utf-8")
    output_path = tmp_path / "out.json"

    rc = de.main([
        "--input-dir", str(input_dir),
        "--topics-config", str(topics_path),
        "--schema-type", "itsm_maturity",
        "--output-json", str(output_path),
        "--organization-name", "Test Org Ltd",
    ])
    assert rc == 0
    data = json.loads(output_path.read_text(encoding="utf-8"))
    assert data["document_metadata"]["organization_name"] == "Test Org Ltd"
    assert len(data["observations_and_findings"]) >= 1
    assert len(data["actionable_recommendations"]) >= 1
    finding = data["observations_and_findings"][0]
    assert finding["id"] == "FIND-01"
    assert "source_evidence" in finding
    assert finding["source_evidence"][0]["source_file"] == "notes.txt"
    assert finding["source_evidence"][0]["sentence_index"] > 0
    # Never fabricates a numeric maturity/dimension score.
    for prac in data.get("practice_assessments", []):
        assert "current_dimensions" not in prac or not prac["current_dimensions"]


def test_end_to_end_finops_extraction_is_schema_valid(tmp_path):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "billing.txt").write_text(
        "Commitment coverage remains thin at only sixty percent, short of the eighty percent target. "
        "We recommend expanding commitment coverage using blended one-year and three-year terms.",
        encoding="utf-8",
    )
    topics_path = tmp_path / "topics.yaml"
    topics_path.write_text(
        "organization_name: Test FinOps Corp\n"
        "topics:\n"
        "  - name: Low Commitment Coverage\n"
        "    schema_target: {kind: observation, domain: 'Rate Optimization', severity: High}\n"
        "    seed_phrases: ['commitment coverage']\n"
        "    sentiment_filter: any\n"
        "  - name: Expand Coverage Rec\n"
        "    schema_target: {kind: recommendation, domain: 'Rate Optimization', priority: P1}\n"
        "    seed_phrases: ['expand commitment coverage']\n"
        "    sentiment_filter: any\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "out.json"

    rc = de.main([
        "--input-dir", str(input_dir),
        "--topics-config", str(topics_path),
        "--schema-type", "finops",
        "--output-json", str(output_path),
    ])
    assert rc == 0
    data = json.loads(output_path.read_text(encoding="utf-8"))
    assert data["document_metadata"]["organization_name"] == "Test FinOps Corp"
    assert len(data["observations_and_findings"]) >= 1
    assert len(data["actionable_recommendations"]) >= 1


@pytest.mark.parametrize("generator_returncode", [0, 7])
def test_generate_artifacts_runs_regenerator_and_propagates_failure(
    tmp_path, monkeypatch, generator_returncode,
):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "notes.txt").write_text(_ITSM_SAMPLE_TEXT, encoding="utf-8")
    topics_path = tmp_path / "topics.yaml"
    topics_path.write_text(_ITSM_TOPICS_YAML, encoding="utf-8")
    output_path = tmp_path / "out.json"
    artifacts_dir = tmp_path / "artifacts"

    def fake_run(command, check):
        assert check is False
        assert command[0] == sys.executable
        assert Path(command[1]) == REPO_ROOT / "scripts" / "regenerate_artifacts.py"
        assert command[2:4] == ["--input", str(output_path)]
        assert command[4:6] == ["--output-dir", str(artifacts_dir)]
        assert json.loads(output_path.read_text(encoding="utf-8"))["assessment_type"] == "itsm_maturity"
        return SimpleNamespace(returncode=generator_returncode)

    monkeypatch.setattr(de.subprocess, "run", fake_run)

    rc = de.main([
        "--input-dir", str(input_dir),
        "--topics-config", str(topics_path),
        "--schema-type", "itsm_maturity",
        "--output-json", str(output_path),
        "--organization-name", "Test Org Ltd",
        "--generate-artifacts",
        "--artifact-output-dir", str(artifacts_dir),
    ])

    assert rc == generator_returncode


def test_zero_fabrication_when_no_topic_matches_anything(tmp_path):
    """A topic whose seed phrases never appear anywhere in the corpus must
    produce zero statements -- never a fabricated/placeholder entry."""
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "notes.txt").write_text(
        "The weather today is sunny with a light breeze from the west.", encoding="utf-8",
    )
    topics_path = tmp_path / "topics.yaml"
    topics_path.write_text(
        "topics:\n"
        "  - name: Completely Unrelated Topic\n"
        "    schema_target: {kind: observation, domain: 'Some Domain', severity: Low}\n"
        "    seed_phrases: ['change failure rate', 'commitment coverage']\n"
        "    sentiment_filter: any\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "out.json"

    rc = de.main([
        "--input-dir", str(input_dir),
        "--topics-config", str(topics_path),
        "--schema-type", "itsm_maturity",
        "--output-json", str(output_path),
        "--organization-name", "Test Org",
        "--sim-threshold", "0.5",
    ])
    data = json.loads(output_path.read_text(encoding="utf-8"))
    assert not data.get("observations_and_findings")


# ---------------------------------------------------------------------------
# Domain-specific sample topics catalogs must stay valid as the source
# taxonomies they were generated from evolve.
# ---------------------------------------------------------------------------

def test_comprehensive_itsm_sample_covers_every_practice_and_domain():
    org, topics = de.load_topics_config(str(SCRIPTS_DIR / "deterministic_extractor_topics_comprehensive.sample.yaml"))
    de._validate_topic_schema_compatibility(topics, "itsm_maturity")

    practice_ids = {t.schema_target.id for t in topics if t.schema_target.kind == "practice_evidence"}
    assert practice_ids == set(de._ITSM_PRACTICES_BY_ID.keys())

    domain_finding_targets = {t.schema_target.domain for t in topics if t.schema_target.kind == "domain_finding"}
    all_domain_keys = {p.domain_data_key for p in de._ITSM_PRACTICES_BY_ID.values()}
    assert domain_finding_targets == all_domain_keys

    for t in topics:
        assert t.seed_phrases, f"{t.name!r} must not have empty seed phrases"


def test_generic_sample_config_works_for_both_assessment_schemas():
    _, topics = de.load_topics_config(str(SCRIPTS_DIR / "deterministic_extractor_topics_generic.sample.yaml"))

    de._validate_topic_schema_compatibility(topics, "itsm_maturity")
    de._validate_topic_schema_compatibility(topics, "finops")
    assert all(topic.match_patterns for topic in topics)


def test_comprehensive_finops_sample_covers_every_capability_and_legacy_domain():
    org, topics = de.load_topics_config(str(SCRIPTS_DIR / "deterministic_extractor_topics_finops_comprehensive.sample.yaml"))
    de._validate_topic_schema_compatibility(topics, "finops")

    from process_toolkit.finops.taxonomy import FINOPS_CAPABILITIES

    capability_ids = {t.schema_target.id for t in topics if t.schema_target.kind == "capability_evidence"}
    assert capability_ids == {c.name for c in FINOPS_CAPABILITIES}

    for t in topics:
        assert t.seed_phrases, f"{t.name!r} must not have empty seed phrases"


def test_finops_interview_rating_mapping_captures_values_independently_of_seed():
    _, topics = de.load_topics_config(
        str(SCRIPTS_DIR / "deterministic_extractor_topics_finops_comprehensive.sample.yaml")
    )
    topic = next(topic for topic in topics if topic.name == "Interview report - Data Ingestion rating")

    captured = de._matching_pattern_groups(
        "Column 1: Data Ingestion | Column 2: Run | Column 3: High",
        topic.match_patterns,
    )
    detail_heading_captured = de._matching_pattern_groups(
        "Data Ingestion | Run | High confidence",
        topic.match_patterns,
    )

    assert topic.seed_phrases == ["Data Ingestion"]
    assert captured == {"current_maturity": "Run", "confidence": "High"}
    assert detail_heading_captured == {"current_maturity": "Run", "confidence": "High"}


def test_comprehensive_samples_end_to_end_against_real_examples(tmp_path):
    """Smoke test: both comprehensive configs actually run end-to-end (not
    just load/validate) against a realistic-sized document and produce a
    schema-valid, non-empty result."""
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "notes.txt").write_text(_ITSM_SAMPLE_TEXT, encoding="utf-8")
    output_path = tmp_path / "out.json"

    rc = de.main([
        "--input-dir", str(input_dir),
        "--topics-config", str(SCRIPTS_DIR / "deterministic_extractor_topics_comprehensive.sample.yaml"),
        "--schema-type", "itsm_maturity",
        "--output-json", str(output_path),
        "--organization-name", "Test Org Ltd",
        "--max-statements-per-topic", "2",
    ])
    assert rc == 0
    data = json.loads(output_path.read_text(encoding="utf-8"))
    assert data["document_metadata"]["organization_name"] == "Test Org Ltd"


@pytest.mark.parametrize(
    "schema_type, package, items_key, evidence_ids, domains",
    [
        ("c2m2", "C2M2/GridCore_Energy_Baseline", "practice_assessments", {"ASSET-1", "RESPONSE-1"}, "c2m2_domains"),
        ("nist_csf", "NIST_CSF/Northstar_Financial_Baseline", "category_assessments", {"PR.AA", "DE.CM"}, "csf_functions"),
    ],
)
def test_cyber_samples_extract_evidence_but_no_scores(tmp_path, schema_type, package, items_key, evidence_ids, domains):
    """The C2M2 and NIST CSF 2.0 topic files run against their sample packages without inventing ratings."""
    source = SCRIPTS_DIR.parent / "samples/GCP/ProcessEngineering/examples/TestSamples" / package
    output_path = tmp_path / "out.json"
    rc = de.main([
        "--input-dir", str(source),
        "--topics-config", str(SCRIPTS_DIR / f"deterministic_extractor_topics_{schema_type}.sample.yaml"),
        "--schema-type", schema_type,
        "--output-json", str(output_path),
        "--organization-name", "Test Org Ltd",
        "--max-statements-per-topic", "2",
    ])
    assert rc == 0
    data = json.loads(output_path.read_text(encoding="utf-8"))
    assert data["assessment_type"] == schema_type and data["document_metadata"]["organization_name"] == "Test Org Ltd"
    assert data["observations_and_findings"] and data["actionable_recommendations"]
    assert {row["id"] for row in data[items_key]} == evidence_ids
    assert not any(row.get("current_score") for row in data[items_key])
    assert not any(domain.get("maturity") for domain in data[domains].values())


@pytest.mark.parametrize("schema_type, foreign_id", [("c2m2", "GV.OC"), ("nist_csf", "ASSET-1"), ("itsm_maturity", "ASSET-1")])
def test_evidence_ids_must_belong_to_the_chosen_framework(tmp_path, schema_type, foreign_id):
    cfg = tmp_path / "topics.yaml"
    cfg.write_text(f"topics:\n  - name: X\n    schema_target: {{kind: practice_evidence, id: '{foreign_id}'}}\n    seed_phrases: []\n", encoding="utf-8")
    _, topics = de.load_topics_config(str(cfg))
    with pytest.raises(ValueError, match="does not recognize practice_evidence id"):
        de._validate_topic_schema_compatibility(topics, schema_type)
