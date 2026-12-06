"""Regression coverage for coded_tools/common/artifact_downloads.py --
shared resolution/copy logic behind both cli.py's own "list"/"download"
control lines and DownloadArtifactCodedTool's LLM-invokable path."""

import os

import pytest

from coded_tools.common.artifact_downloads import (
    copy_artifact_to_destination,
    list_output_documents,
    list_output_presentations,
    list_output_spreadsheets,
    resolve_artifact_target,
    safe_output_file_path,
)
from process_toolkit import paths


def _write_output_file(name: str, content: bytes = b"content") -> str:
    path = os.path.join(paths.output_dir(), name)
    with open(path, "wb") as f:
        f.write(content)
    return path


class TestListOutputDocuments:
    def test_empty_output_dir_returns_empty_list(self):
        assert list_output_documents() == []

    def test_only_docx_files_are_listed(self):
        _write_output_file("Vendor_Onboarding.docx")
        _write_output_file("process_data.json")
        _write_output_file("cloudarch_drawio.xml")
        docs = list_output_documents()
        assert [d["filename"] for d in docs] == ["Vendor_Onboarding.docx"]

    def test_reports_real_size(self):
        _write_output_file("Vendor_Onboarding.docx", b"0123456789")
        docs = list_output_documents()
        assert docs[0]["size_bytes"] == 10

    def test_sorted_most_recently_modified_first(self):
        old_path = _write_output_file("Older.docx")
        new_path = _write_output_file("Newer.docx")
        # Force a real mtime gap -- same-second writes could otherwise
        # tie, leaving the sort order coincidental rather than proven.
        os.utime(old_path, (1000, 1000))
        os.utime(new_path, (2000, 2000))
        docs = list_output_documents()
        assert [d["filename"] for d in docs] == ["Newer.docx", "Older.docx"]


class TestListOutputPresentationsAndSpreadsheets:
    def test_lists_pptx_and_xlsx_and_skips_lockfiles(self):
        _write_output_file("Northwind_FinOps_Executive_Deck.pptx", b"pptx-bytes")
        _write_output_file("finops_assessment.xlsx", b"xlsx-bytes")
        _write_output_file("~$finops_assessment.xlsx", b"lock")
        _write_output_file(".~lock.finops_assessment.xlsx#", b"lock")
        _write_output_file("Northwind_FinOps_Assessment.docx", b"docx-bytes")

        decks = list_output_presentations()
        assert [d["filename"] for d in decks] == ["Northwind_FinOps_Executive_Deck.pptx"]

        wbs = list_output_spreadsheets()
        assert [w["filename"] for w in wbs] == ["finops_assessment.xlsx"]

    def test_cli_list_displays_docx_pptx_and_xlsx(self, monkeypatch):
        import cli as cli_mod

        _write_output_file("Harborlight_Retail_FinOps_Assessment.docx", b"docx")
        _write_output_file("Harborlight_Retail_FinOps_Executive_Deck.pptx", b"pptx")
        _write_output_file("finops_assessment.xlsx", b"xlsx")

        captured = []
        monkeypatch.setattr(cli_mod, "display_text", lambda msg, **kw: captured.append(msg))
        cli_mod._display_output_document_listing()

        combined = "\n".join(captured)
        assert "Harborlight_Retail_FinOps_Assessment.docx" in combined
        assert "Harborlight_Retail_FinOps_Executive_Deck.pptx" in combined
        assert "finops_assessment.xlsx" in combined


class TestSafeOutputFilePath:
    def test_resolves_a_real_file(self):
        _write_output_file("Vendor_Onboarding.docx")
        resolved = safe_output_file_path("Vendor_Onboarding.docx")
        assert resolved is not None
        assert os.path.isfile(resolved)

    def test_none_for_a_missing_file(self):
        assert safe_output_file_path("nope.docx") is None

    def test_none_for_empty_filename(self):
        assert safe_output_file_path("") is None
        assert safe_output_file_path(None) is None

    def test_path_traversal_attempt_is_rejected(self, tmp_path):
        secret = os.path.join(os.path.dirname(paths.output_dir()), "secret.txt")
        with open(secret, "w", encoding="utf-8") as f:
            f.write("do not leak me")
        assert safe_output_file_path("../secret.txt") is None
        # basename() strips the traversal component entirely -- confirms
        # it doesn't accidentally resolve to a same-named file elsewhere.
        assert safe_output_file_path(os.path.basename(secret)) is None


class TestResolveArtifactTarget:
    def test_cloudarch_keyword_resolves_when_the_diagram_exists(self):
        _write_output_file("cloudarch_drawio.xml")
        for phrase in ("cloudarch", "the cloud architecture DIAGRAM", "Architecture", "export the xml"):
            assert resolve_artifact_target(phrase) == "cloudarch_drawio.xml"

    def test_cloudarch_keyword_resolves_to_none_when_the_diagram_does_not_exist(self):
        assert resolve_artifact_target("diagram") is None

    def test_backlog_keyword_resolves_to_workbook_when_it_exists(self):
        _write_output_file("portfolio_backlog.xlsx")
        for phrase in ("backlog", "Enterprise Agile Portfolio Backlog workbook", "WSJF"):
            assert resolve_artifact_target(phrase) == "portfolio_backlog.xlsx"

    def test_backlog_keyword_resolves_to_none_when_workbook_does_not_exist(self):
        assert resolve_artifact_target("backlog") is None

    def test_exact_filename_match(self):
        _write_output_file("Vendor_Onboarding.docx")
        assert resolve_artifact_target("Vendor_Onboarding.docx") == "Vendor_Onboarding.docx"

    def test_case_insensitive_substring_match(self):
        _write_output_file("Vendor_Onboarding.docx")
        assert resolve_artifact_target("onboarding") == "Vendor_Onboarding.docx"

    def test_empty_target_resolves_to_most_recent_document(self):
        old_path = _write_output_file("Older.docx")
        new_path = _write_output_file("Newer.docx")
        os.utime(old_path, (1000, 1000))
        os.utime(new_path, (2000, 2000))
        assert resolve_artifact_target(None) == "Newer.docx"
        assert resolve_artifact_target("") == "Newer.docx"

    def test_empty_target_resolves_to_none_when_nothing_generated(self):
        assert resolve_artifact_target(None) is None

    def test_architecture_document_does_not_get_hijacked_by_cloudarch(self):
        _write_output_file("cloudarch_drawio.xml")
        _write_output_file("Checkout_Architecture_Vision.docx")
        _write_output_file("Checkout_Architecture_Definition.docx")

        assert resolve_artifact_target("togaf architecture vision document") == "Checkout_Architecture_Vision.docx"
        assert resolve_artifact_target("architecture definition document") == "Checkout_Architecture_Definition.docx"
        assert resolve_artifact_target("the architecture document") == "Checkout_Architecture_Definition.docx"

    def test_unmatched_target_returns_none_rather_than_guessing(self):
        _write_output_file("Vendor_Onboarding.docx")
        assert resolve_artifact_target("something totally unrelated") is None

    def test_bare_architecture_with_filler_words_still_resolves_to_the_diagram(self):
        # Regression: an earlier version required normalized to EQUAL "architecture"/"cloud
        # architecture"/"the architecture" exactly, so any extra filler word around "architecture"
        # (or a fourth natural phrasing matching none of those three exact strings) resolved to
        # nothing despite a real generated diagram existing.
        _write_output_file("cloudarch_drawio.xml")
        for phrase in ("can I get the architecture now", "the cloud architecture", "please show me the architecture"):
            assert resolve_artifact_target(phrase) == "cloudarch_drawio.xml", phrase

    def test_doc_substring_in_docker_does_not_misroute_a_diagram_request(self):
        # Regression: is_doc_intent matched "doc" as a bare substring, which false-positives on
        # "docker" -- a clear diagram request ("...docker architecture diagram...") was
        # incorrectly treated as document intent and could return an unrelated single document
        # instead of the diagram.
        _write_output_file("cloudarch_drawio.xml")
        _write_output_file("Unrelated_Report.docx")
        assert resolve_artifact_target("show me the docker architecture diagram") == "cloudarch_drawio.xml"

    def test_spelled_out_and_bare_hld_lld_resolve_without_a_document_qualifier(self):
        # Regression: "the low-level design document"/"give me the lld" (no "document"/"doc"
        # qualifier other than the bare abbreviation itself) returned None even with the real
        # _HLD.docx/_LLD.docx files on disk, because the semantic-variant block was gated behind
        # is_doc_intent, and is_doc_intent's own keyword list didn't include "hld"/"lld" or the
        # spelled-out phrasing.
        _write_output_file("Checkout_Service_HLD.docx")
        _write_output_file("Checkout_Service_LLD.docx")
        assert resolve_artifact_target("the low-level design document") == "Checkout_Service_LLD.docx"
        assert resolve_artifact_target("give me the lld") == "Checkout_Service_LLD.docx"
        assert resolve_artifact_target("the high-level design") == "Checkout_Service_HLD.docx"

    def test_vsdx_keyword_disambiguates_by_domain_word(self):
        _write_output_file("process_flow.vsdx")
        _write_output_file("design_flow.vsdx")
        _write_output_file("cloudarch_architecture.vsdx")
        assert resolve_artifact_target("the process visio file") == "process_flow.vsdx"
        assert resolve_artifact_target("design vsdx") == "design_flow.vsdx"
        assert resolve_artifact_target("the cloudarch vsdx") == "cloudarch_architecture.vsdx"
        assert resolve_artifact_target("export the cloud architecture as visio") == "cloudarch_architecture.vsdx"

    def test_vsdx_keyword_with_no_domain_word_resolves_only_if_exactly_one_exists(self):
        assert resolve_artifact_target("the visio file") is None
        _write_output_file("process_flow.vsdx")
        assert resolve_artifact_target("the visio file") == "process_flow.vsdx"
        assert resolve_artifact_target("download the vsdx") == "process_flow.vsdx"
        _write_output_file("design_flow.vsdx")
        # Two now exist with no disambiguating word -- genuinely ambiguous.
        assert resolve_artifact_target("the visio file") is None

    def test_vsdx_keyword_resolves_to_none_when_nothing_exported(self):
        assert resolve_artifact_target("visio") is None
        assert resolve_artifact_target("the process vsdx") is None

    def test_vsdx_intent_is_not_hijacked_by_the_plain_cloudarch_diagram_branch(self):
        # Regression guard: "architecture" alone would otherwise match the
        # pre-existing cloudarch_drawio.xml branch further down -- vsdx/
        # visio intent must be resolved before that branch ever runs.
        _write_output_file("cloudarch_drawio.xml")
        _write_output_file("cloudarch_architecture.vsdx")
        assert resolve_artifact_target("export the cloud architecture as visio") == "cloudarch_architecture.vsdx"

    def test_project_plan_keyword_disambiguates_by_domain_word(self):
        _write_output_file("portfolio_backlog_project_plan.xml")
        _write_output_file("proposal_response_project_plan.xml")
        assert resolve_artifact_target("the backlog project plan") == "portfolio_backlog_project_plan.xml"
        assert resolve_artifact_target("ms project file for the proposal response") == "proposal_response_project_plan.xml"
        assert resolve_artifact_target("gantt chart for the portfolio") == "portfolio_backlog_project_plan.xml"

    def test_project_plan_keyword_with_no_domain_word_resolves_only_if_exactly_one_exists(self):
        assert resolve_artifact_target("the project plan") is None
        _write_output_file("portfolio_backlog_project_plan.xml")
        assert resolve_artifact_target("the project plan") == "portfolio_backlog_project_plan.xml"
        assert resolve_artifact_target("download the projectlibre file") == "portfolio_backlog_project_plan.xml"
        _write_output_file("proposal_response_project_plan.xml")
        # Two now exist with no disambiguating word -- genuinely ambiguous.
        assert resolve_artifact_target("the project plan") is None

    def test_project_plan_keyword_resolves_to_none_when_nothing_exported(self):
        assert resolve_artifact_target("project plan") is None
        assert resolve_artifact_target("the backlog as an ms project file") is None

    def test_project_plan_intent_is_not_hijacked_by_the_plain_backlog_workbook_branch(self):
        # Regression guard: "backlog" alone would otherwise match the
        # pre-existing portfolio-backlog-workbook branch further down --
        # project-plan intent must be resolved before that branch ever runs.
        _write_output_file("portfolio_backlog.xlsx")
        _write_output_file("portfolio_backlog_project_plan.xml")
        assert resolve_artifact_target("export the backlog as a project plan") == "portfolio_backlog_project_plan.xml"

    def test_bare_plan_word_alone_does_not_trigger_project_plan_resolution(self):
        # "plan" alone is routine, casual phrasing ("the backlog plan") --
        # must NOT be treated as a project-plan-export request; it still
        # falls through to the ordinary backlog-workbook branch.
        _write_output_file("portfolio_backlog.xlsx")
        _write_output_file("portfolio_backlog_project_plan.xml")
        assert resolve_artifact_target("the backlog plan") == "portfolio_backlog.xlsx"


class TestCopyArtifactToDestination:
    def test_copies_into_an_existing_directory_keeping_the_filename(self, tmp_path):
        _write_output_file("Vendor_Onboarding.docx", b"real bytes")
        dest_dir = tmp_path / "downloads"
        dest_dir.mkdir()

        result = copy_artifact_to_destination("Vendor_Onboarding.docx", str(dest_dir))

        assert result == str(dest_dir / "Vendor_Onboarding.docx")
        assert (dest_dir / "Vendor_Onboarding.docx").read_bytes() == b"real bytes"

    def test_creates_a_nonexistent_directory_without_an_extension(self, tmp_path):
        _write_output_file("Vendor_Onboarding.docx", b"real bytes")
        dest_dir = tmp_path / "downloads"

        result = copy_artifact_to_destination("Vendor_Onboarding.docx", str(dest_dir))

        assert result == str(dest_dir / "Vendor_Onboarding.docx")
        assert (dest_dir / "Vendor_Onboarding.docx").read_bytes() == b"real bytes"

    def test_downloads_aliases_resolve_to_users_home_downloads(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        _write_output_file("Vendor_Onboarding.docx", b"real bytes")

        for destination in ("Downloads folder", "downloads directory", "../output/downloads"):
            result = copy_artifact_to_destination("Vendor_Onboarding.docx", destination)
            expected = home / "Downloads" / "Vendor_Onboarding.docx"
            assert result == str(expected)
            assert expected.read_bytes() == b"real bytes"

    def test_literal_downloads_path_remains_relative(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _write_output_file("Vendor_Onboarding.docx", b"real bytes")

        result = copy_artifact_to_destination("Vendor_Onboarding.docx", "downloads")

        expected = tmp_path / "downloads" / "Vendor_Onboarding.docx"
        assert result == str(expected)
        assert expected.read_bytes() == b"real bytes"

    def test_does_not_overwrite_a_file_when_directory_is_requested(self, tmp_path):
        _write_output_file("Vendor_Onboarding.docx", b"real bytes")
        destination = tmp_path / "downloads"
        destination.write_bytes(b"existing file")

        with pytest.raises(ValueError, match="is a file, not a directory"):
            copy_artifact_to_destination("Vendor_Onboarding.docx", str(destination))
        assert destination.read_bytes() == b"existing file"

    def test_copies_to_a_full_target_file_path(self, tmp_path):
        _write_output_file("Vendor_Onboarding.docx", b"real bytes")
        dest_file = tmp_path / "renamed.docx"

        result = copy_artifact_to_destination("Vendor_Onboarding.docx", str(dest_file))

        assert result == str(dest_file)
        assert dest_file.read_bytes() == b"real bytes"

    def test_creates_parent_directory_for_a_full_target_file_path(self, tmp_path):
        _write_output_file("Vendor_Onboarding.docx", b"real bytes")
        dest_file = tmp_path / "downloads" / "renamed.docx"

        result = copy_artifact_to_destination("Vendor_Onboarding.docx", str(dest_file))

        assert result == str(dest_file)
        assert dest_file.read_bytes() == b"real bytes"

    def test_expands_user_home_in_the_destination(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        _write_output_file("Vendor_Onboarding.docx", b"real bytes")
        (tmp_path / "Desktop").mkdir()

        result = copy_artifact_to_destination("Vendor_Onboarding.docx", "~/Desktop")

        assert result == str(tmp_path / "Desktop" / "Vendor_Onboarding.docx")

    def test_raises_value_error_for_an_unknown_filename(self, tmp_path):
        with pytest.raises(ValueError, match="No generated file named"):
            copy_artifact_to_destination("nope.docx", str(tmp_path))

    def test_raises_for_a_path_traversal_attempt(self, tmp_path):
        with pytest.raises(ValueError):
            copy_artifact_to_destination("../../etc/passwd", str(tmp_path))
