import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.schema.nist_csf_json import (
    diagnose_nist_csf_missing_fields,
    load_full_nist_csf_context,
    load_nist_csf_template,
    load_master_nist_csf_json,
    persist_final_nist_csf_json,
    validate_nist_csf_json,
)
from process_interface.nist_csf.interview import (
    next_nist_csf_assessment_question,
    record_nist_csf_interview_response,
)
from process_interface.nist_csf.update import update_nist_csf_assessment
from process_interface.nist_csf.validation import (
    suggest_nist_csf_rating,
    summarize_nist_csf_dimension_bottlenecks,
    validate_nist_csf_consistency,
)


class LoadMasterNistCsfJsonCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_master_nist_csf_json()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadFullNistCsfContextCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_full_nist_csf_context()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadNistCsfTemplateCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_nist_csf_template()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateSavedNistCsfJsonCodedTool(CodedTool):
    """Validates the saved file. A reviewer that had to send a copy typed a shortened one, and reported its gaps as defects."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return validate_nist_csf_json(load_master_nist_csf_json())

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateNistCsfJsonCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return validate_nist_csf_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class PersistFinalNistCsfJsonCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return persist_final_nist_csf_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class DiagnoseNistCsfMissingFieldsCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_nist_csf_json()
        # A copy the model typed itself is usually incomplete, so a saved assessment wins.
        if not isinstance(payload, dict) or not payload or ((persisted or {}).get("document_metadata") or {}).get("organization_name"):
            payload = persisted
        return diagnose_nist_csf_missing_fields(payload)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SummarizeNistCsfDimensionBottlenecksCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_nist_csf_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return summarize_nist_csf_dimension_bottlenecks(payload or {})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SuggestNistCsfRatingCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        interview_notes = args.get("interview_notes") or ""
        persisted = load_master_nist_csf_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return suggest_nist_csf_rating(json_content=payload, interview_notes=interview_notes)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateNistCsfConsistencyCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_nist_csf_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return validate_nist_csf_consistency(payload or {})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class UpdateNistCsfAssessmentCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        update_request = args.get("update_request") or args.get("request") or args.get("inquiry") or ""
        return update_nist_csf_assessment(
            update_request=update_request,
            field_updates=args.get("field_updates"),
            category_updates=args.get("category_updates"),
            dimension_updates=args.get("dimension_updates"),
            findings_to_add=args.get("findings_to_add"),
            recommendations_to_add=args.get("recommendations_to_add"),
            interview_updates=args.get("interview_updates"),
            apply_suggested_ratings=bool(args.get("apply_suggested_ratings", False)),
            interview_notes=args.get("interview_notes") or "",
            exclude_areas=args.get("exclude_areas"),
            include_areas=args.get("include_areas"),
            filter_uncovered=bool(args.get("filter_uncovered", False)),
            regenerate_report=args.get("regenerate_report") is not False,
            regenerate_deck=args.get("regenerate_deck") is not False,
            regenerate_spreadsheet=args.get("regenerate_spreadsheet") is not False,
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class NextNistCsfAssessmentQuestionCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return next_nist_csf_assessment_question(scope_areas=args.get("scope_areas"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class RecordNistCsfInterviewResponseCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return record_nist_csf_interview_response(
            step_id=args.get("step_id") or "",
            response_status=args.get("response_status") or "answered",
            answer_text=args.get("answer_text") or "",
            field_updates=args.get("field_updates"),
            category_updates=args.get("category_updates"),
            dimension_updates=args.get("dimension_updates"),
            findings_to_add=args.get("findings_to_add"),
            interview_updates=args.get("interview_updates"),
            scope_areas=args.get("scope_areas"),
            organization_name=args.get("organization_name") or "",
            finalize_and_generate=bool(args.get("finalize_and_generate", False)),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
