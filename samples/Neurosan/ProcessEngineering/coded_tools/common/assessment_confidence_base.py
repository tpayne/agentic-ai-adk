"""Shared CodedTool base for Assessment Confidence, Assumptions & Evidence Gaps."""

import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.assessment.confidence_report import (
    get_saved_assessment_confidence_report,
)


class AssessmentConfidenceReportBase(CodedTool):
    SCHEMA_TYPE: str = ""

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return get_saved_assessment_confidence_report(self.SCHEMA_TYPE)
