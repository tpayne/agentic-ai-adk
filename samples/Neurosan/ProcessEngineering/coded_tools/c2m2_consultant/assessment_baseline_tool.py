from coded_tools.common.assessment_baseline_base import (
    CompareAssessmentToBaselineBase,
    ListAssessmentBaselinesBase,
    SaveAssessmentBaselineBase,
)


class SaveC2m2BaselineCodedTool(SaveAssessmentBaselineBase):
    SCHEMA_TYPE = "c2m2"


class ListC2m2BaselinesCodedTool(ListAssessmentBaselinesBase):
    SCHEMA_TYPE = "c2m2"


class CompareC2m2ToBaselineCodedTool(CompareAssessmentToBaselineBase):
    SCHEMA_TYPE = "c2m2"
