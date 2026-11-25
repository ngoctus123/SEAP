"""Public API for deterministic rubric mapping."""

from .contracts import (
    ALLOWED_RULES_BY_CRITERION,
    CRITERION_KEY_ALIASES,
    DEFAULT_MAX_ANOMALOUS_ASR_RATIO,
    DEFAULT_MIN_CRIT02_DURATION_MS,
    DEFAULT_MAPPER_MODEL_REVISION,
    DEFAULT_RULE_VERSION,
    DEFAULT_RUBRIC_V1_LEVELS,
    AbstentionReason,
    CriterionMappingResult,
    RubricLevelName,
    RubricLevelSpec,
    RubricMappingContext,
    RubricMappingOutput,
    make_proposal_id,
)
from .evidence_rubric_mapper import EvidenceRubricMapper, map_features_to_rubric

__all__ = [
    "EvidenceRubricMapper",
    "map_features_to_rubric",
    "RubricLevelName",
    "RubricLevelSpec",
    "AbstentionReason",
    "RubricMappingContext",
    "CriterionMappingResult",
    "RubricMappingOutput",
    "make_proposal_id",
    "DEFAULT_MAPPER_MODEL_REVISION",
    "DEFAULT_RULE_VERSION",
    "DEFAULT_MIN_CRIT02_DURATION_MS",
    "DEFAULT_MAX_ANOMALOUS_ASR_RATIO",
    "DEFAULT_RUBRIC_V1_LEVELS",
    "CRITERION_KEY_ALIASES",
    "ALLOWED_RULES_BY_CRITERION",
]
