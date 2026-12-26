from coded_tools.common.loop_control import LoopControlCodedTool as _LoopControlCodedTool


class LoopControlCodedTool(_LoopControlCodedTool):
    # Models have sent an empty condition, which no approval can meet.
    default_required = {"nist_csf_review_status": "APPROVED"}


__all__ = ["LoopControlCodedTool"]
