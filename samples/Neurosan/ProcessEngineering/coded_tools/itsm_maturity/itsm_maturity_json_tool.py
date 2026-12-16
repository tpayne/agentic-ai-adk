import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.schema.itsm_maturity_json import (
    diagnose_itsm_maturity_missing_fields,
    load_full_itsm_maturity_context,
    load_itsm_maturity_template,
    load_master_itsm_maturity_json,
    persist_final_itsm_maturity_json,
    validate_itsm_maturity_json,
)
from process_interface.itsm_maturity.interview import (
    next_itsm_maturity_assessment_question,
    record_itsm_maturity_interview_response,
)
from process_interface.itsm_maturity.update import update_itsm_maturity_assessment
from process_interface.itsm_maturity.validation import (
    suggest_itsm_maturity_rating,
    summarize_itsm_dimension_bottlenecks,
    validate_itsm_maturity_consistency,
)


class LoadMasterItsmMaturityJsonCodedTool(CodedTool):
    """Loads the existing ITSM Maturity assessment JSON baseline, or the
    empty template if none exists yet."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_master_itsm_maturity_json()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadFullItsmMaturityContextCodedTool(CodedTool):
    """Loads the full saved ITSM Maturity context for consultant/reviewer agents."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_full_itsm_maturity_context()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadItsmMaturityTemplateCodedTool(CodedTool):
    """Loads the empty ITSM Maturity JSON schema template."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_itsm_maturity_template()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateItsmMaturityJsonCodedTool(CodedTool):
    """Validates an ITSM Maturity assessment JSON object against schema rules."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return validate_itsm_maturity_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class PersistFinalItsmMaturityJsonCodedTool(CodedTool):
    """Validates and writes the final ITSM Maturity JSON to output/itsm_maturity_data.json."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return persist_final_itsm_maturity_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class DiagnoseItsmMaturityMissingFieldsCodedTool(CodedTool):
    """Diagnoses missing or incomplete domains/fields in an ITSM Maturity JSON object."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_itsm_maturity_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        elif (
            isinstance(persisted, dict)
            and persisted.get("service_management_domains")
            and not payload.get("service_management_domains")
        ):
            payload = persisted
        return diagnose_itsm_maturity_missing_fields(payload)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SummarizeItsmDimensionBottlenecksCodedTool(CodedTool):
    """Computes real per-dimension (Governance & Policy, Process & Workflow, People & Culture,
    Technology & Automation, Metrics & Continual Improvement) averages from captured dimension_assessments."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_itsm_maturity_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        elif (
            isinstance(persisted, dict)
            and persisted.get("dimension_assessments")
            and not payload.get("dimension_assessments")
        ):
            payload = persisted
        return summarize_itsm_dimension_bottlenecks(payload or {})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SuggestItsmMaturityRatingCodedTool(CodedTool):
    """Deterministically computes an objective suggested Vendor-Neutral ITSM Maturity rating
    (Initial -> Optimizing on 1.0-5.0 scale) from saved partial/full assessment data and/or
    free-form discovery notes, comparing objective evidence against subjective self-ratings."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        interview_notes = args.get("interview_notes")
        persisted = load_master_itsm_maturity_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return suggest_itsm_maturity_rating(json_content=payload, interview_notes=interview_notes)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateItsmMaturityConsistencyCodedTool(CodedTool):
    """Runs the deterministic Vendor-Neutral ITSM Maturity consistency gate
    against the provided or persisted itsm_maturity_data.json."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_itsm_maturity_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return validate_itsm_maturity_consistency(payload or {})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class UpdateItsmMaturityAssessmentCodedTool(CodedTool):
    """Updates an existing ITSM Maturity assessment baseline from chat interactions
    or structured requests (metrics, practice assessments, 5-Dimension scores,
    findings, recommendations, interviews, accepted objective ratings, practice
    weights, presets, or scope filtering) and regenerates Word report (.docx),
    PowerPoint deck (.pptx), and Excel workbook (.xlsx) in lockstep."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        update_request = args.get("update_request") or args.get("request") or args.get("inquiry") or ""
        return update_itsm_maturity_assessment(
            update_request=update_request,
            field_updates=args.get("field_updates"),
            regenerate_report=args.get("regenerate_report", True),
            regenerate_spreadsheet=args.get("regenerate_spreadsheet", True),
            spreadsheet_output_path=args.get("spreadsheet_output_path"),
            exclude_areas=args.get("exclude_areas"),
            include_areas=args.get("include_areas"),
            filter_uncovered=bool(args.get("filter_uncovered", False)),
            regenerate_deck=args.get("regenerate_deck"),
            practice_updates=args.get("practice_updates"),
            dimension_updates=args.get("dimension_updates"),
            findings_to_add=args.get("findings_to_add"),
            recommendations_to_add=args.get("recommendations_to_add"),
            interview_updates=args.get("interview_updates"),
            apply_suggested_ratings=bool(args.get("apply_suggested_ratings", False)),
            interview_notes=args.get("interview_notes"),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class NextItsmMaturityAssessmentQuestionCodedTool(CodedTool):
    """Returns the single next outstanding Vendor-Neutral ITSM Maturity
    self-assessment question for a guided turn-by-turn SME interview."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return next_itsm_maturity_assessment_question(
            scope_areas=args.get("scope_areas"),
            data=args.get("json_content") or args.get("data"),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class RecordItsmMaturityInterviewResponseCodedTool(CodedTool):
    """Records one turn of a guided ITSM Maturity self-assessment interview
    ('start', 'answered', 'not_known', 'not_applicable', or 'finalize') and
    returns the next question or finalized objective ratings + deliverables."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return record_itsm_maturity_interview_response(
            step_id=args.get("step_id") or "",
            response_status=args.get("response_status") or "answered",
            answer_text=args.get("answer_text") or "",
            field_updates=args.get("field_updates"),
            practice_updates=args.get("practice_updates"),
            dimension_updates=args.get("dimension_updates"),
            findings_to_add=args.get("findings_to_add"),
            interview_updates=args.get("interview_updates"),
            scope_areas=args.get("scope_areas"),
            organization_name=args.get("organization_name"),
            finalize_and_generate=bool(args.get("finalize_and_generate", False)),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
