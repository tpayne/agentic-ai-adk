"""Shared Cybersecurity Maturity Assessment Engine supporting C2M2 v2.1 and NIST CSF 2.0.

Provides framework-spec-driven core logic (weighting, validation, anti-fabrication,
strict score-range enforcement, 5-Dimension diagnostics, Fragile Heroics / Paper
Compliance correlation, bidirectional multi-tab Excel workbooks, multi-asset ETL,
turn-by-turn guided interviews, quantitative cyber risk-reduction simulation,
lockstep updates, Matplotlib chart bundles, executive Word reports, and 16:9
PowerPoint executive decks) consumed by `process_toolkit.c2m2` and
`process_toolkit.nist_csf`.
"""

from .spec import (
    CONFIDENCE_LEVELS,
    CONFIDENCE_SCORE_FACTORS,
    CONFIDENCE_UNCERTAINTY_BANDS,
    CONFIDENCE_WEIGHTS,
    CYBER_DIMENSION_DEFINITIONS,
    CYBER_DIMENSION_KEYS,
    CYBER_DIMENSIONS,
    CYBER_OPERATIONAL_KPI_BENCHMARKS,
    CYBER_TARGET_GROUPS,
    CyberFrameworkSpec,
    DomainRoutingSpec,
    DomainSpec,
    EVIDENCE_QUALITY_DEFAULT_CONFIDENCE,
    EVIDENCE_QUALITY_LEVELS,
    PracticeSpec,
    ScorecardAreaSpec,
    derive_score_from_5_dimensions,
)

__all__ = [
    "CONFIDENCE_LEVELS",
    "CONFIDENCE_SCORE_FACTORS",
    "CONFIDENCE_UNCERTAINTY_BANDS",
    "CONFIDENCE_WEIGHTS",
    "CYBER_DIMENSIONS",
    "CYBER_DIMENSION_DEFINITIONS",
    "CYBER_DIMENSION_KEYS",
    "CYBER_OPERATIONAL_KPI_BENCHMARKS",
    "CYBER_TARGET_GROUPS",
    "CyberFrameworkSpec",
    "DomainRoutingSpec",
    "DomainSpec",
    "EVIDENCE_QUALITY_DEFAULT_CONFIDENCE",
    "EVIDENCE_QUALITY_LEVELS",
    "PracticeSpec",
    "ScorecardAreaSpec",
    "derive_score_from_5_dimensions",
]
