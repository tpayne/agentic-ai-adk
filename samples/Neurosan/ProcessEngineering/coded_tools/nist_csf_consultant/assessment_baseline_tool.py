from coded_tools.common.assessment_baseline_base import (
    CompareAssessmentToBaselineBase,
    ListAssessmentBaselinesBase,
    SaveAssessmentBaselineBase,
)


class SaveNistCsfBaselineCodedTool(SaveAssessmentBaselineBase):
    SCHEMA_TYPE = "nist_csf"


class ListNistCsfBaselinesCodedTool(ListAssessmentBaselinesBase):
    SCHEMA_TYPE = "nist_csf"


class CompareNistCsfToBaselineCodedTool(CompareAssessmentToBaselineBase):
    SCHEMA_TYPE = "nist_csf"
