from typing import Any, Dict, Union

from coded_tools.cloudarch.save_iteration_feedback_tool import SaveIterationFeedbackCodedTool as _SaveIterationFeedbackCodedTool


class SaveIterationFeedbackCodedTool(_SaveIterationFeedbackCodedTool):
    """Models have left out the channel, which put review findings in a mailbox nobody reads."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        if not args.get("channel"):
            intake = "extracted_requirements" in str(args.get("feedback") or args.get("feedback_data") or "")
            args = {**args, "channel": "nist_csf_analysis" if intake else "nist_csf_review"}
        return super().invoke(args, sly_data)


__all__ = ["SaveIterationFeedbackCodedTool"]
