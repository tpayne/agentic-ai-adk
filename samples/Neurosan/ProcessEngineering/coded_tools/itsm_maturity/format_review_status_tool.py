import asyncio
from typing import Any, Dict, List, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.feedback.iteration_feedback import format_review_status_summary


class FormatReviewStatusCodedTool(CodedTool):
    """Renders the CURRENT itsm_maturity_review feedback mailbox into a deterministic summary."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        channels: List[str] = args.get("channels") or ["itsm_maturity_review"]
        return format_review_status_summary(channels=tuple(channels))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


__all__ = ["FormatReviewStatusCodedTool"]
