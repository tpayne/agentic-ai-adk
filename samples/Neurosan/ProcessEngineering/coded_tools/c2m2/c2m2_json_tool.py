import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.schema.c2m2_json import (
    diagnose_c2m2_missing_fields,
    load_full_c2m2_context,
    load_c2m2_template,
    load_master_c2m2_json,
    persist_final_c2m2_json,
    validate_c2m2_json,
)
from process_interface.c2m2.interview import (
    next_c2m2_assessment_question,
    record_c2m2_interview_response,
)
from process_interface.c2m2.update import update_c2m2_assessment
from process_interface.c2m2.validation import (
    suggest_c2m2_rating,
    summarize_c2m2_dimension_bottlenecks,
    validate_c2m2_consistency,
)


class LoadMasterC2m2JsonCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_master_c2m2_json()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadFullC2m2ContextCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_full_c2m2_context()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadC2m2TemplateCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_c2m2_template()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateSavedC2m2JsonCodedTool(CodedTool):
    """Validates the saved file. A reviewer that had to send a copy typed a shortened one, and reported its gaps as defects."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return validate_c2m2_json(load_master_c2m2_json())

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateC2m2JsonCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return validate_c2m2_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class PersistFinalC2m2JsonCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return persist_final_c2m2_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class DiagnoseC2m2MissingFieldsCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_c2m2_json()
        # A copy the model typed itself is usually incomplete, so a saved assessment wins.
        if not isinstance(payload, dict) or not payload or ((persisted or {}).get("document_metadata") or {}).get("organization_name"):
            payload = persisted
        return diagnose_c2m2_missing_fields(payload)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SummarizeC2m2DimensionBottlenecksCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_c2m2_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return summarize_c2m2_dimension_bottlenecks(payload or {})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SuggestC2m2RatingCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        interview_notes = args.get("interview_notes") or ""
        persisted = load_master_c2m2_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return suggest_c2m2_rating(json_content=payload, interview_notes=interview_notes)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateC2m2ConsistencyCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_c2m2_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return validate_c2m2_consistency(payload or {})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class UpdateC2m2AssessmentCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        update_request = args.get("update_request") or args.get("request") or args.get("inquiry") or ""
        return update_c2m2_assessment(
            update_request=update_request,
            field_updates=args.get("field_updates"),
            practice_updates=args.get("practice_updates"),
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


class NextC2m2AssessmentQuestionCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return next_c2m2_assessment_question(scope_areas=args.get("scope_areas"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class RecordC2m2InterviewResponseCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return record_c2m2_interview_response(
            step_id=args.get("step_id") or "",
            response_status=args.get("response_status") or "answered",
            answer_text=args.get("answer_text") or "",
            field_updates=args.get("field_updates"),
            practice_updates=args.get("practice_updates"),
            dimension_updates=args.get("dimension_updates"),
            findings_to_add=args.get("findings_to_add"),
            interview_updates=args.get("interview_updates"),
            scope_areas=args.get("scope_areas"),
            organization_name=args.get("organization_name") or "",
            finalize_and_generate=bool(args.get("finalize_and_generate", False)),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
