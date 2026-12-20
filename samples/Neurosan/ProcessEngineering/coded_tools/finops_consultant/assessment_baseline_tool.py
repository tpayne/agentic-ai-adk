from coded_tools.common.assessment_baseline_base import (
    CompareAssessmentToBaselineBase,
    ListAssessmentBaselinesBase,
    SaveAssessmentBaselineBase,
)


class SaveFinopsBaselineCodedTool(SaveAssessmentBaselineBase):
    SCHEMA_TYPE = "finops"


class ListFinopsBaselinesCodedTool(ListAssessmentBaselinesBase):
    SCHEMA_TYPE = "finops"


class CompareFinopsToBaselineCodedTool(CompareAssessmentToBaselineBase):
    SCHEMA_TYPE = "finops"
