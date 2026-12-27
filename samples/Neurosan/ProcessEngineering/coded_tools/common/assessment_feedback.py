"""save_iteration_feedback for the four assessment pipelines, which know the mailbox when a model leaves it out."""

from typing import Any, Dict, Union

from coded_tools.cloudarch.save_iteration_feedback_tool import SaveIterationFeedbackCodedTool
from process_interface.feedback.iteration_feedback import assessment_channel


class AssessmentFeedbackCodedTool(SaveIterationFeedbackCodedTool):
    pipeline = ""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        feedback = args.get("feedback") or args.get("feedback_data")
        return super().invoke({**args, "channel": assessment_channel(self.pipeline, feedback, args.get("channel") or "")}, sly_data)
