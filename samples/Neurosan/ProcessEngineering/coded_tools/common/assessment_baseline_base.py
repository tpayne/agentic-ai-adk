"""Shared CodedTool bases for saving and comparing maturity assessment baselines.

Each domain subclasses these with its own SCHEMA_TYPE, so the model cannot mix up the
FinOps and ITSM assessments."""

import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.assessment.baselines import (
    compare_assessment_to_baseline,
    list_assessment_baselines,
    save_assessment_baseline,
)


class _AssessmentBaselineBase(CodedTool):
    SCHEMA_TYPE: str = ""

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class SaveAssessmentBaselineBase(_AssessmentBaselineBase):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return save_assessment_baseline(self.SCHEMA_TYPE, args.get("label") or "")


class ListAssessmentBaselinesBase(_AssessmentBaselineBase):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return list_assessment_baselines(self.SCHEMA_TYPE)


class CompareAssessmentToBaselineBase(_AssessmentBaselineBase):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return compare_assessment_to_baseline(self.SCHEMA_TYPE, args.get("baseline_id") or "")
