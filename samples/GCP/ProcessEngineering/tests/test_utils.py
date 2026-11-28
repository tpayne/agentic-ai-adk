import base64
import json
import os
import re
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_grounding_agent import _isolated_dependency_stubs

with _isolated_dependency_stubs():
    from process_agents.common import utils  # noqa: E402

from process_toolkit import paths as toolkit_paths  # noqa: E402


def valid_process():
    top_level = {
        "process_name": "Example",
        "industry_sector": "Technology",
        "version": "1.0",
        "introduction": (
            "This process defines how Example Corp designs, builds, and ships software products, "
            "covering the full lifecycle from requirements intake through production release and "
            "ongoing support, with clear ownership and governance at every stage. It applies to "
            "every product team across the organization and establishes the baseline expectations "
            "that downstream teams build their own working agreements on top of."
        ),
        "stakeholders": [],
        "process_steps": [],
        "tools_summary": [],
        "metrics": [],
        "critical_success_factors": [],
        "critical_failure_factors": [],
        "reporting_and_analytics": {},
        "system_requirements": [],
        "assumptions": [],
        "constraints": [],
        "appendix": {},
        "purpose": (
            "This process exists to give Example Corp a repeatable, auditable way to take a product "
            "idea from concept to production, ensuring every release meets quality, security, and "
            "compliance expectations before it reaches customers. It also gives leadership a "
            "consistent basis for forecasting delivery timelines and allocating engineering capacity "
            "across competing priorities."
        ),
        "scope": (
            "Covers all product engineering activity from requirements gathering through release and "
            "post-release support for Example Corp's core product line; excludes internal tooling "
            "and infrastructure projects that do not ship to external customers. Applies equally to "
            "net-new product work and to significant enhancements of existing, already-shipped "
            "products."
        ),
        "process_owner": "Owner",
        "process_triggers": [],
        "process_end_conditions": [],
        "risks_and_controls": [],
        "governance_requirements": [],
        "change_management": {},
        "continuous_improvement": {},
    }
    top_level["process_steps"] = [
        {
            "step_name": "Step one",
            "description": (
                "Do the work required for this step, coordinating with the responsible team to turn "
                "the inputs into the expected outputs before handing off to the next step."
            ),
            "responsible_party": "Team",
            "estimated_duration": 1,
            "deliverables": [],
            "inputs": [],
            "outputs": [],
            "dependencies": [],
            "success_criteria": [],
        }
    ]
    return top_level


def valid_design(document_type="LLD"):
    design = {
        "document_metadata": {
            "document_id": "D1",
            "document_type": document_type,
            "system_name": "System",
            "title": "Title",
            "version": "1.0",
            "status": "Draft",
        },
    }
    if document_type in ("HLD", "Combined"):
        design["high_level_design"] = {}
    if document_type in ("LLD", "Combined"):
        design["low_level_design"] = {}
    return design


class UtilsValidationTests(unittest.TestCase):
    def setUp(self):
        self.sleep_patch = patch.object(utils, "_safe_sleep_from_property")
        self.sleep_patch.start()
        self.addCleanup(self.sleep_patch.stop)

    def test_extract_json_brace_balanced_handles_nested_object(self):
        value = utils._extract_json_brace_balanced('prefix {"outer": {"inner": 1}} suffix')
        self.assertEqual(json.loads(value), {"outer": {"inner": 1}})

    def test_extract_json_brace_balanced_rejects_missing_or_unbalanced_json(self):
        with self.assertRaises(ValueError):
            utils._extract_json_brace_balanced("no object")
        with self.assertRaises(ValueError):
            utils._extract_json_brace_balanced('{"broken": true')

    def test_validate_process_json_accepts_complete_document(self):
        self.assertEqual(utils._validate_process_json(valid_process()), [])
        self.assertEqual(utils.validate_process_json(valid_process())["valid"], True)

    def test_validate_process_json_reports_missing_and_malformed_steps(self):
        issues = utils._validate_process_json({"process_name": "Incomplete"})
        self.assertTrue(any(issue["location"] == "$.process_steps" for issue in issues))

        document = valid_process()
        document["process_steps"] = [{"step_name": "Incomplete"}]
        issues = utils._validate_process_json(document)
        self.assertTrue(any("responsible_party" in issue["location"] for issue in issues))

    def test_validate_process_json_rejects_non_object(self):
        result = utils.validate_process_json(["not", "an", "object"])
        self.assertFalse(result["valid"])
        self.assertEqual(result["issues"][0]["location"], "$")

    def test_json_equal_is_semantic_and_defensive(self):
        self.assertTrue(utils._json_equal({"b": 2, "a": 1}, {"a": 1, "b": 2}))
        self.assertFalse(utils._json_equal({"a": object()}, {"a": object()}))

    def test_schema_detection_and_safe_filename(self):
        self.assertEqual(
            utils._detect_schema_type({"document_metadata": {}}), "design"
        )
        self.assertEqual(
            utils._detect_schema_type({"process_name": "Example"}), "process"
        )
        self.assertEqual(
            utils.safe_filename_component("A/B: C?.doc"),
            "A_B__C_.doc",
        )

    def test_design_validator_enforces_document_type_sections(self):
        base = valid_design("Combined")
        self.assertEqual(utils._validate_design_json(base), [])
        del base["low_level_design"]
        issues = utils._validate_design_json(base)
        self.assertTrue(any("low_level_design" in issue["location"] for issue in issues))

    def test_design_validator_accepts_document_type_specific_sections(self):
        for document_type in ("HLD", "LLD", "Combined"):
            with self.subTest(document_type=document_type):
                result = utils.validate_design_json(valid_design(document_type))
                self.assertTrue(result["valid"])
                self.assertEqual(result["schema_type"], "design")

    def test_design_validator_reports_missing_metadata_and_invalid_type(self):
        design = valid_design()
        del design["document_metadata"]["system_name"]
        result = utils.validate_design_json(design)
        self.assertFalse(result["valid"])
        self.assertTrue(
            any(
                "document_metadata.system_name" in issue["location"]
                for issue in result["issues"]
            )
        )

        design = valid_design()
        design["document_metadata"]["document_type"] = "Unknown"
        result = utils.validate_design_json(design)
        self.assertFalse(result["valid"])
        self.assertEqual(
            result["issues"][0]["location"],
            "$.document_metadata.document_type",
        )


class UtilsPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.sleep_patch = patch.object(utils, "_safe_sleep_from_property")
        self.sleep_patch.start()
        self.log_patch = patch.object(utils, "_log_agent_activity")
        self.log_patch.start()
        self.addCleanup(self.sleep_patch.stop)
        self.addCleanup(self.log_patch.stop)
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root_patch = patch.object(utils, "PROJECT_ROOT", self.temp_dir.name)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        # _paths_for_schema's own output_dir now resolves via
        # process_toolkit.paths.output_dir(), not PROJECT_ROOT -- patch
        # that too, to the SAME self.temp_dir.name/output this class's own
        # fixtures below already write under (matching the old PROJECT_ROOT/
        # output layout exactly, so none of those fixture paths need to
        # change), so utils.load_master_process_json() etc. look in the
        # right place.
        self.output_dir_patch = patch.object(
            toolkit_paths, "OUTPUT_DIR", os.path.join(self.temp_dir.name, "output")
        )
        self.output_dir_patch.start()
        self.addCleanup(self.output_dir_patch.stop)

    def test_load_master_process_json_uses_template_when_master_missing(self):
        template = Path(self.temp_dir.name) / "template.json"
        template.write_text(json.dumps(valid_process()))
        with patch.object(utils, "_load_template_json", return_value=valid_process()) as loader:
            result = utils.load_master_process_json()
        self.assertEqual(result["process_name"], "Example")
        loader.assert_called_once()

    def test_load_master_process_json_rejects_invalid_disk_json(self):
        output = Path(self.temp_dir.name) / "output"
        output.mkdir()
        (output / "process_data.json").write_text("{not-json")
        self.assertIsNone(utils.load_master_process_json())

    def test_load_full_process_context_returns_master_and_subprocesses(self):
        output = Path(self.temp_dir.name) / "output"
        subprocesses = output / "subprocesses"
        subprocesses.mkdir(parents=True)
        (output / "process_data.json").write_text(json.dumps({"process_name": "Master"}))
        (subprocesses / "one.json").write_text(json.dumps({"step_name": "One"}))
        result = utils.load_full_process_context()
        self.assertEqual(result["system_status"], "OK")
        self.assertEqual(result["master_process"]["process_name"], "Master")
        self.assertEqual(result["subprocesses"], [{"step_name": "One"}])

    def test_persist_final_design_json_validates_before_writing(self):
        with patch.object(utils, "_save_raw_data_to_json", return_value="saved") as writer:
            result = utils.persist_final_design_json({"document_metadata": {}})

        self.assertIn("JSON validation failed", result)
        writer.assert_not_called()

    def test_persist_final_design_json_routes_valid_document_to_design_output(self):
        with patch.object(utils, "_save_raw_data_to_json", return_value="saved") as writer:
            result = utils.persist_final_design_json(valid_design("LLD"))

        self.assertEqual(result, "saved")
        writer.assert_called_once()
        self.assertEqual(writer.call_args.kwargs["schema_type"], "design")


def _labeled_box_with_icon(cell_id, label, icon_shape, x, y, w=240, h=130):
    """Builds the codebase's own mandated composition pattern: a labeled
    box plus a SEPARATE small icon child cell (empty value, bare shape=
    style) -- exactly what cloudarch_agent.txt tells the LLM to emit for
    every service box with an icon."""
    return f"""
        <mxCell id="{cell_id}" value="&lt;b&gt;{label}&lt;/b&gt;&lt;br/&gt;Detail line" style="rounded=1;whiteSpace=wrap;html=1;fillColor=#FFFFFF;strokeColor=#4285F4;strokeWidth=1.5;verticalAlign=top;spacingTop=56;fontSize=11;" vertex="1" parent="1">
          <mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry" />
        </mxCell>
        <mxCell id="{cell_id}_icon" value="" style="html=1;aspect=fixed;strokeColor=none;fillColor=#4285F4;shape={icon_shape};" vertex="1" parent="{cell_id}">
          <mxGeometry x="80" y="8" width="40" height="40" as="geometry" />
        </mxCell>
    """


class SaveDrawioShapeMappingTests(unittest.TestCase):
    """Regression coverage for a real bug found via a user's log: any
    leaf service box whose label happened to contain a container-map
    keyword (e.g. "Subnet", "VPC") was having its entire style silently
    replaced with a generic container fallback on every single save --
    permanently undoing the LLM's own correct icon composition and making
    the reviewer's flagged issue unfixable, because the box's ENTIRE
    style is REPLACED with a plain "shape=rect;...;spacingTop=3;..."
    style that collides with the 40px icon child at y=8. The root cause:
    _apply_shape_mappings' container-detection treated "this cell has ANY
    child" as evidence it's a container, but every correctly-composed
    service box has exactly one child -- its own icon cell -- which is
    not a container signal at all."""

    def setUp(self):
        self.sleep_patch = patch.object(utils, "_safe_sleep_from_property")
        self.sleep_patch.start()
        self.log_patch = patch.object(utils, "_log_agent_activity")
        self.log_patch.start()
        self.addCleanup(self.sleep_patch.stop)
        self.addCleanup(self.log_patch.stop)
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root_patch = patch.object(utils, "PROJECT_ROOT", self.temp_dir.name)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        # save_drawio's own output_dir now resolves via
        # process_toolkit.paths.output_dir(), not PROJECT_ROOT -- patch
        # that too, to the SAME self.temp_dir.name/output _save_and_load's
        # own read-back below already expects (matching the old
        # PROJECT_ROOT/output layout), so it finds what save_drawio wrote.
        self.output_dir_patch = patch.object(
            toolkit_paths, "OUTPUT_DIR", os.path.join(self.temp_dir.name, "output")
        )
        self.output_dir_patch.start()
        self.addCleanup(self.output_dir_patch.stop)

    def _save_and_load(self, xml_content):
        result = utils.save_drawio(xml_content)
        self.assertIsInstance(result, dict, f"save_drawio returned an error: {result}")
        path = Path(self.temp_dir.name) / "output" / "cloudarch_drawio.xml"
        return path.read_text()

    def test_leaf_service_box_with_container_keyword_label_keeps_its_icon(self):
        # "Private Google Access (PGA) Subnet" contains "Subnet" and "VPC
        # Service Controls (Security Perimeter)" contains "VPC " -- both
        # real container_map keywords -- but neither is an actual
        # container: each is a single labeled service box with its own
        # icon, exactly like every other box in the diagram.
        xml = f"""<mxfile host="app.diagrams.net" agent="CloudArch_Agent">
  <diagram id="d1" name="GCP Test Architecture">
    <mxGraphModel dx="800" dy="600" grid="1" gridSize="10" page="1">
      <root>
        <mxCell id="0" />
        <mxCell id="1" parent="0" />
        {_labeled_box_with_icon("gcp_pga", "Private Google Access (PGA) Subnet", "mxgraph.gcp2.virtual_private_cloud", 410, 460)}
        {_labeled_box_with_icon("vpc_sc", "VPC Service Controls (Security Perimeter)", "mxgraph.gcp2.security_command_center", 410, 620)}
        {_labeled_box_with_icon("gcp_vpn", "Cloud HA VPN", "mxgraph.gcp2.cloud_vpn", 700, 460)}
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>"""
        saved = self._save_and_load(xml)

        for cell_id in ("gcp_pga", "vpc_sc", "gcp_vpn"):
            box_style_match = re.search(rf'id="{cell_id}"[^>]*style="([^"]*)"', saved)
            self.assertIsNotNone(box_style_match, f"{cell_id} missing from saved XML")
            box_style = box_style_match.group(1)
            self.assertNotIn(
                "shape=rect", box_style,
                f"{cell_id} was corrupted into the generic container fallback style",
            )
            self.assertIn("verticalAlign=top", box_style)

            icon_style_match = re.search(rf'id="{cell_id}_icon"[^>]*style="([^"]*)"', saved)
            self.assertIsNotNone(icon_style_match, f"{cell_id}_icon missing from saved XML")
            self.assertIn("shape=mxgraph.gcp2.", icon_style_match.group(1))

    def test_genuine_container_with_real_nested_children_is_still_mapped(self):
        # A cell with a REAL nested labeled box as a child (not just its
        # own icon) is still legitimate container evidence and should
        # still be eligible for container mapping -- this fix narrows a
        # false positive, it doesn't remove real detection.
        xml = """<mxfile host="app.diagrams.net" agent="CloudArch_Agent">
  <diagram id="d1" name="GCP Test Architecture">
    <mxGraphModel dx="800" dy="600" grid="1" gridSize="10" page="1">
      <root>
        <mxCell id="0" />
        <mxCell id="1" parent="0" />
        <mxCell id="my_subnet" value="Subnet Zone" style="rounded=1;whiteSpace=wrap;html=1;" vertex="1" parent="1">
          <mxGeometry x="40" y="40" width="400" height="300" as="geometry" />
        </mxCell>
        <mxCell id="nested_service" value="&lt;b&gt;Nested Service&lt;/b&gt;" style="rounded=1;whiteSpace=wrap;html=1;fillColor=#FFFFFF;" vertex="1" parent="my_subnet">
          <mxGeometry x="20" y="40" width="200" height="100" as="geometry" />
        </mxCell>
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>"""
        saved = self._save_and_load(xml)
        box_style_match = re.search(r'id="my_subnet"[^>]*style="([^"]*)"', saved)
        self.assertIsNotNone(box_style_match)
        # "subnet" is a real GCP_CONTAINERS keyword -- with a genuine
        # nested child (not just an icon), this SHOULD be mapped to the
        # container fallback style.
        self.assertIn("shape=rect", box_style_match.group(1))


class LoadDirectoryContextMultimodalTests(unittest.TestCase):
    """load_directory_context's own ADK-side wrapper converts the shared
    extractor's plain-dict "images" entries into real types.Part objects --
    confirmed directly against ADK's own _extract_multimodal_parts/
    _as_function_response_part (google/adk/flows/llm_flows/tools/_caller.py),
    which only recognizes an embedded types.Part instance, never a plain
    dict -- so this conversion is what actually makes an imported image
    reach the model as real vision input instead of just OCR'd text."""

    def setUp(self):
        self.sleep_patch = patch.object(utils, "_safe_sleep_from_property")
        self.sleep_patch.start()
        self.log_patch = patch.object(utils, "_log_agent_activity")
        self.log_patch.start()
        self.addCleanup(self.sleep_patch.stop)
        self.addCleanup(self.log_patch.stop)
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def test_image_entries_become_real_parts_with_the_same_bytes(self):
        # utils.types is google.genai's own types module -- NOT the plain
        # stdlib "types" imported at the top of this file -- but this test
        # file's own module-level _isolated_dependency_stubs() convention
        # replaces google.genai with a lightweight stub lacking a real
        # Part/from_bytes (confirmed directly: AttributeError without this
        # mock). Mocking Part.from_bytes itself keeps this a true, isolated
        # unit test of THIS wrapper's own conversion logic -- which args it
        # passes to from_bytes, and that the result replaces "images" in
        # order -- without depending on (or re-testing) google.genai's own
        # already-battle-tested implementation.
        png_bytes = b"\x89PNG\r\n\x1a\nnot-a-real-png-but-that-is-fine-here"
        shared_result = {
            "status": "OK",
            "directory": self.temp_dir.name,
            "files_processed": ["screenshot.png"],
            "files_skipped": [],
            "combined_text": "",
            "chunks": [],
            "chunk_count": 0,
            "images": [{
                "name": "screenshot.png",
                "mime_type": "image/png",
                "data_base64": base64.b64encode(png_bytes).decode("ascii"),
            }],
        }
        sentinel_part = object()
        with patch.object(utils, "_shared_load_directory_context", return_value=shared_result), \
             patch.object(utils.types, "Part", create=True) as mock_part_cls:
            mock_part_cls.from_bytes.return_value = sentinel_part
            result = utils.load_directory_context(self.temp_dir.name)

        assert result["images"] == [sentinel_part]
        mock_part_cls.from_bytes.assert_called_once_with(data=png_bytes, mime_type="image/png")

    def test_no_images_leaves_the_field_as_an_empty_list(self):
        shared_result = {
            "status": "OK", "directory": self.temp_dir.name, "files_processed": ["notes.txt"],
            "files_skipped": [], "combined_text": "x", "chunks": ["x"], "chunk_count": 1, "images": [],
        }
        with patch.object(utils, "_shared_load_directory_context", return_value=shared_result):
            result = utils.load_directory_context(self.temp_dir.name)

        assert result["images"] == []


class LoadProcessTemplateRegressionTests(unittest.TestCase):
    """Regression coverage for a real, previously-undetected production bug:
    load_process_template()/load_design_template() -- both real tools
    exposed directly to the design-doc LLM agents -- always returned None
    for "process" and "design", because _load_template_json used to run
    the SAME strict content validator used for real user documents against
    the template itself, and a template's deliberately-empty placeholder
    values (e.g. process_name: "") always failed that validator's
    required-non-empty checks. These tests exercise the real templates on
    disk, with no mocking of _load_template_json, to prove the fix holds."""

    def test_load_process_template_returns_the_real_placeholder_template(self):
        result = utils.load_process_template(schema_type="process")
        self.assertIsNotNone(result)
        self.assertIn("process_name", result)
        self.assertIn("process_steps", result)

    def test_load_design_template_returns_the_real_placeholder_template(self):
        result = utils.load_design_template()
        self.assertIsNotNone(result)
        self.assertIn("document_metadata", result)

    def test_load_process_template_rejects_the_formal_json_schema_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            schema_path = Path(tmp) / "not_a_template.json"
            schema_path.write_text(json.dumps({"$schema": "https://json-schema.org/draft/2020-12/schema", "properties": {}}))
            self.assertIsNone(utils._load_template_json(str(schema_path), schema_type="process"))

    def test_load_design_template_rejects_a_file_missing_document_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "not_a_design_template.json"
            bad_path.write_text(json.dumps({"process_name": ""}))
            self.assertIsNone(utils._load_template_json(str(bad_path), schema_type="design"))


if __name__ == "__main__":
    unittest.main()
