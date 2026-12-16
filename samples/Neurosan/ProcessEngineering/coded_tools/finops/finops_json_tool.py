import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.schema.finops_json import (
    diagnose_finops_missing_fields,
    load_finops_template,
    load_full_finops_context,
    load_master_finops_json,
    persist_final_finops_json,
    validate_finops_json,
)
from process_interface.finops.interview import (
    next_finops_assessment_question,
    record_finops_interview_response,
)
from process_interface.finops.update import update_finops_assessment
from process_interface.finops.validation import (
    suggest_finops_maturity_rating,
    summarize_finops_lens_bottlenecks,
    validate_finops_consistency,
)


class LoadMasterFinopsJsonCodedTool(CodedTool):
    """Loads the existing FinOps assessment JSON baseline, or the
    empty template if none exists yet. ALWAYS returns a valid object --
    never None."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_master_finops_json()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadFullFinopsContextCodedTool(CodedTool):
    """Same content as LoadMasterFinopsJsonCodedTool -- kept as a separate
    class for consultant/reviewer agents, mirroring process_interface's
    own load_full_finops_context name."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_full_finops_context()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadFinopsTemplateCodedTool(CodedTool):
    """Loads the empty FinOps assessment JSON schema template, for
    completeness checks."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_finops_template()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateFinopsJsonCodedTool(CodedTool):
    """Validates a FinOps assessment JSON object against the required
    structural rules."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return validate_finops_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class PersistFinalFinopsJsonCodedTool(CodedTool):
    """Validates and writes the final FinOps assessment JSON to
    output/finops_data.json."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return persist_final_finops_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class DiagnoseFinopsMissingFieldsCodedTool(CodedTool):
    """Diagnoses missing or incomplete domains and fields in a FinOps
    assessment JSON object and returns target interview questions to ask."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        # Prefer the authoritative persisted baseline whenever the caller omits
        # json_content or passes a truncated summary missing captured domains.
        persisted = load_master_finops_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        elif (
            isinstance(persisted, dict)
            and persisted.get("domains")
            and not payload.get("domains")
        ):
            payload = persisted
        return diagnose_finops_missing_fields(payload)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SummarizeFinopsLensBottlenecksCodedTool(CodedTool):
    """Computes real per-lens (Knowledge/Process/Metrics/Adoption/Automation)
    current vs. target averages from a FinOps assessment's captured
    lens_assessments, identifying the lowest-scoring bottleneck lens and the
    strongest lens. Returns {"has_data": false} if no per-lens scores were
    captured -- callers must report that plainly rather than inventing one."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_finops_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        elif (
            isinstance(persisted, dict)
            and persisted.get("lens_assessments")
            and not payload.get("lens_assessments")
        ):
            payload = persisted
        return summarize_finops_lens_bottlenecks(payload or {})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SuggestFinopsMaturityRatingCodedTool(CodedTool):
    """Deterministically computes an objective suggested FinOps Foundation maturity rating
    (Crawl / Walk / Run on 1.0-5.0 scale) from saved partial/full assessment data and/or
    free-form interview notes, comparing objective evidence against subjective self-ratings."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        interview_notes = args.get("interview_notes")
        persisted = load_master_finops_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return suggest_finops_maturity_rating(json_content=payload, interview_notes=interview_notes)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateFinopsConsistencyCodedTool(CodedTool):
    """Runs the unified deterministic FinOps consistency, financial reconciliation,
    overlapping-savings, evidence-confidence, coverage, and narrative-contradiction
    validation gate against the provided or persisted finops_data.json."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        payload = args.get("json_content")
        persisted = load_master_finops_json()
        if not isinstance(payload, dict) or not payload:
            payload = persisted
        return validate_finops_consistency(payload or {})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class UpdateFinopsAssessmentCodedTool(CodedTool):
    """Updates an existing FinOps assessment baseline from chat interactions or
    structured requests, re-evaluating maturity scores and updating JSON, Word
    report (.docx), PowerPoint executive deck (.pptx), and Excel workbook (.xlsx)
    in lockstep."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        update_request = args.get("update_request") or args.get("request") or args.get("inquiry") or ""
        return update_finops_assessment(
            update_request=update_request,
            field_updates=args.get("field_updates"),
            regenerate_report=args.get("regenerate_report", True),
            regenerate_spreadsheet=args.get("regenerate_spreadsheet", True),
            spreadsheet_output_path=args.get("spreadsheet_output_path"),
            regenerate_deck=args.get("regenerate_deck"),
            capability_updates=args.get("capability_updates"),
            lens_updates=args.get("lens_updates"),
            findings_to_add=args.get("findings_to_add"),
            recommendations_to_add=args.get("recommendations_to_add"),
            apply_suggested_ratings=bool(args.get("apply_suggested_ratings", False)),
            interview_notes=args.get("interview_notes"),
            exclude_areas=args.get("exclude_areas"),
            include_areas=args.get("include_areas"),
            filter_uncovered=bool(args.get("filter_uncovered", False)),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class NextFinopsAssessmentQuestionCodedTool(CodedTool):
    """Returns the single next outstanding FinOps self-assessment question for a
    guided turn-by-turn SME interview (full or partial scope)."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return next_finops_assessment_question(
            scope_areas=args.get("scope_areas"),
            data=args.get("json_content") or args.get("data"),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class RecordFinopsInterviewResponseCodedTool(CodedTool):
    """Records one turn of a guided FinOps self-assessment interview ('start',
    'answered', 'not_known', 'not_applicable', or 'finalize') and returns the
    next question or finalized objective ratings + deliverables."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return record_finops_interview_response(
            step_id=args.get("step_id") or "",
            response_status=args.get("response_status") or "answered",
            answer_text=args.get("answer_text") or "",
            field_updates=args.get("field_updates"),
            capability_updates=args.get("capability_updates"),
            lens_updates=args.get("lens_updates"),
            findings_to_add=args.get("findings_to_add"),
            scope_areas=args.get("scope_areas"),
            organization_name=args.get("organization_name"),
            finalize_and_generate=bool(args.get("finalize_and_generate", False)),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
