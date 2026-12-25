from pathlib import Path


WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]


def test_artifact_browser_exposes_test_specification_and_backlog_json():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    assert '<option value="test_specification">Test Specification JSON</option>' in html
    assert '<option value="portfolio_backlog">Portfolio Backlog JSON</option>' in html
    assert '"test_specification"' in app
    assert '"portfolio_backlog"' in app
    assert 'test_specification: "test_specification.json"' in app
    assert 'portfolio_backlog: "portfolio_backlog.json"' in app


def test_artifact_browser_exposes_ea_json():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    assert '<option value="enterprise_architecture">Enterprise Architecture JSON</option>' in html
    assert '"enterprise_architecture"' in app
    assert 'enterprise_architecture: "ea_data.json"' in app


def test_artifact_browser_exposes_itsm_json():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    assert '<option value="itsm">ITSM JSON</option>' in html
    # No explicit ARTIFACT_FILENAMES entry is expected for "itsm" (itsm_data.json
    # already follows the default "<artifact>_data.json" convention).
    assert '"itsm"' in app


def test_artifact_browser_exposes_finops_and_itsm_maturity_json():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    assert '<option value="finops">FinOps Assessment JSON</option>' in html
    assert '<option value="itsm_maturity">ITSM Maturity Assessment JSON</option>' in html
    assert '<option value="c2m2">C2M2 Cybersecurity Assessment JSON</option>' in html
    assert '<option value="nist_csf">NIST CSF 2.0 Assessment JSON</option>' in html
    # All four are rendered via the generic tree viewer (rootLabel list), and
    # none needs an explicit ARTIFACT_FILENAMES entry since *_data.json
    # already follow the default "<artifact>_data.json" download-filename convention.
    assert '"finops"' in app
    assert '"itsm_maturity"' in app
    assert '"c2m2"' in app
    assert '"nist_csf"' in app
    assert '"finops",' in app  # rootLabel array entry in renderArtifactTree


def test_assessment_artifacts_have_an_executive_overview():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    assert 'id="assessmentOverview"' in html
    assert "function renderAssessmentOverview(data, artifact)" in app
    assert '["finops", "itsm_maturity", "c2m2", "nist_csf"]' in app
    assert '"Priority actions"' in app


def test_documents_popover_supports_docx_pptx_and_xlsx():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    # The generated-documents popover's download button must pick the
    # right description/mimetype per file extension (not a hardcoded
    # .docx-only pair) -- FinOps/ITSM Maturity pipelines generate .pptx
    # executive decks and .xlsx questionnaire workbooks too.
    assert '".docx"' in app
    assert '".pptx"' in app
    assert '".xlsx"' in app
    assert "application/vnd.openxmlformats-officedocument.wordprocessingml.document" in app
    assert "application/vnd.openxmlformats-officedocument.presentationml.presentation" in app
    assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in app


def test_diagrams_tab_options_and_labels():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    # Verify Draw.io label distinction
    assert '<option value="cloudarch" selected>Cloud Architecture (Draw.io)</option>' in html
    assert 'label: "cloud architecture (Draw.io) diagram"' in app

    # Verify all 8 diagram options are present in HTML select
    expected_options = [
        '<option value="cloudarch" selected>Cloud Architecture (Draw.io)</option>',
        '<option value="process_flow_vsdx">Process Flow (Visio)</option>',
        '<option value="design_flow_vsdx">Design Flow (Visio)</option>',
        '<option value="cloudarch_vsdx">Cloud Architecture (Visio)</option>',
        '<option value="portfolio_backlog_project_plan">Portfolio Backlog (Project Plan)</option>',
        '<option value="proposal_response_project_plan">Proposal Response (Project Plan)</option>',
        '<option value="portfolio_backlog_pert_cpm">Portfolio Backlog (PERT/CPM)</option>',
        '<option value="proposal_response_pert_cpm">Proposal Response (PERT/CPM)</option>',
    ]
    for opt in expected_options:
        assert opt in html

    # Verify DIAGRAM_META entries exist for all 8 keys
    for key in (
        "cloudarch", "process_flow_vsdx", "design_flow_vsdx", "cloudarch_vsdx",
        "portfolio_backlog_project_plan", "proposal_response_project_plan",
        "portfolio_backlog_pert_cpm", "proposal_response_pert_cpm",
    ):
        assert f"{key}: {{" in app

