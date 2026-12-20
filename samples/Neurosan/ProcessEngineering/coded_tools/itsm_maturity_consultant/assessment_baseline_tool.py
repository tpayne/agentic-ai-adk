from coded_tools.common.assessment_baseline_base import (
    CompareAssessmentToBaselineBase,
    ListAssessmentBaselinesBase,
    SaveAssessmentBaselineBase,
)


class SaveItsmMaturityBaselineCodedTool(SaveAssessmentBaselineBase):
    SCHEMA_TYPE = "itsm_maturity"


class ListItsmMaturityBaselinesCodedTool(ListAssessmentBaselinesBase):
    SCHEMA_TYPE = "itsm_maturity"


class CompareItsmMaturityToBaselineCodedTool(CompareAssessmentToBaselineBase):
    SCHEMA_TYPE = "itsm_maturity"
