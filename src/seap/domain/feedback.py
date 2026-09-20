"""
Domain Entities and Value Objects for Feedback Ledger and Error Taxonomy (FLR-RUN02).
Defines canonical taxonomies, raw immutable FeedbackEvent, and versioned FeedbackAnnotation.
Zero framework dependencies.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Any
import uuid

from seap.domain.enums import ReviewAction
from seap.domain.exceptions import (
    InvariantViolationError,
    TenantIsolationError,
    InvalidFeedbackAnnotationError,
)


class FeedbackStage(str, Enum):
    """
    Canonical pipeline stages for error taxonomy attribution.
    """
    AUDIO_QA = "AUDIO_QA"
    ASR = "ASR"
    ALIGNMENT = "ALIGNMENT"
    EVIDENCE = "EVIDENCE"
    RETRIEVAL = "RETRIEVAL"
    RUBRIC_CONTEXT = "RUBRIC_CONTEXT"
    SCORING = "SCORING"
    CONFIDENCE = "CONFIDENCE"
    SYSTEM = "SYSTEM"
    UNKNOWN = "UNKNOWN"


class FeedbackErrorType(str, Enum):
    """
    Canonical error taxonomy classes for human/expert annotations.
    """
    FALSE_POSITIVE = "FALSE_POSITIVE"
    FALSE_NEGATIVE = "FALSE_NEGATIVE"
    WRONG_VALUE = "WRONG_VALUE"
    WRONG_SPAN = "WRONG_SPAN"
    WRONG_CRITERION = "WRONG_CRITERION"
    MISSING_CONTEXT = "MISSING_CONTEXT"
    STALE_CONTEXT = "STALE_CONTEXT"
    UNSUPPORTED_GROUNDING = "UNSUPPORTED_GROUNDING"
    CALIBRATION_ERROR = "CALIBRATION_ERROR"
    OTHER = "OTHER"


class FeedbackVerificationStatus(str, Enum):
    """
    Status of review and adjudication for a feedback event.
    """
    RAW = "RAW"
    REVIEWED = "REVIEWED"
    ADJUDICATED = "ADJUDICATED"
    EXCLUDED = "EXCLUDED"


@dataclass(frozen=True)
class FeedbackEvent:
    """
    Immutable raw feedback event captured atomically with a ReviewDecision.
    Represents the empirical observation of AI proposal vs Human decision.
    """
    id: uuid.UUID
    tenant_id: uuid.UUID
    submission_id: uuid.UUID
    run_id: uuid.UUID
    proposal_id: uuid.UUID
    review_decision_id: uuid.UUID
    criterion_id: uuid.UUID
    rubric_revision_id: uuid.UUID
    review_action: ReviewAction
    ai_value: Optional[float]
    human_value: Optional[float]
    ai_confidence: Optional[float]
    model_revision: str
    prompt_revision: Optional[str]
    input_revision: int
    proposal_revision: int
    decision_revision: int
    config_hash: str
    trace_id: Optional[str]
    created_at: datetime

    def __post_init__(self):
        if not isinstance(self.review_action, ReviewAction):
            object.__setattr__(self, "review_action", ReviewAction(str(self.review_action)))
        if not isinstance(self.input_revision, int) or isinstance(self.input_revision, bool):
            raise InvariantViolationError(
                "feedback_invalid_input_revision",
                f"input_revision must be a real integer (bool not allowed), got {type(self.input_revision).__name__}"
            )
        if self.input_revision < 1:
            raise InvariantViolationError(
                "feedback_invalid_input_revision",
                f"input_revision must be >= 1, got {self.input_revision}"
            )
        self.validate_value_semantics()

    def validate_value_semantics(self) -> None:
        """Enforce exact value semantics matching PostgreSQL check constraints."""
        if self.review_action == ReviewAction.ACCEPT:
            if self.ai_value is None and self.human_value is not None:
                raise InvariantViolationError("feedback_accept_abstention", "ACCEPT of an abstention must have human_value=None")
            if self.ai_value is not None and self.human_value != self.ai_value:
                raise InvariantViolationError(
                    "feedback_accept_value_match",
                    f"ACCEPT decision requires human_value ({self.human_value}) to match ai_value ({self.ai_value})"
                )
        elif self.review_action == ReviewAction.REJECT:
            if self.human_value is not None:
                raise InvariantViolationError("feedback_reject_no_score", "REJECT decision forbids human_value; score must be None")
        elif self.review_action == ReviewAction.OVERRIDE:
            if self.human_value is None:
                raise InvariantViolationError("feedback_override_score_required", "OVERRIDE decision requires a non-null human_value")


@dataclass(frozen=True)
class FeedbackAnnotation:
    """
    Append-only feedback annotation revision attributing root cause and verification.
    """
    id: uuid.UUID
    tenant_id: uuid.UUID
    feedback_event_id: uuid.UUID
    expected_revision: int
    annotation_revision: int
    stage: Optional[FeedbackStage]
    error_type: Optional[FeedbackErrorType]
    reason_code: Optional[str]
    reviewer_comment: Optional[str]
    verification_status: FeedbackVerificationStatus
    actor_id: uuid.UUID
    created_at: datetime

    def __post_init__(self):
        if not isinstance(self.verification_status, FeedbackVerificationStatus):
            object.__setattr__(
                self, "verification_status", FeedbackVerificationStatus(str(self.verification_status))
            )
        if self.stage is not None and not isinstance(self.stage, FeedbackStage):
            object.__setattr__(self, "stage", FeedbackStage(str(self.stage)))
        if self.error_type is not None and not isinstance(self.error_type, FeedbackErrorType):
            object.__setattr__(self, "error_type", FeedbackErrorType(str(self.error_type)))
        self.validate()

    def validate(self) -> None:
        """Enforce domain invariants for annotation revisions."""
        if self.verification_status == FeedbackVerificationStatus.RAW:
            raise InvalidFeedbackAnnotationError(
                "RAW status cannot be persisted as an annotation revision; RAW is defined as the absence of annotations"
            )
        if self.expected_revision < 0:
            raise InvalidFeedbackAnnotationError(f"expected_revision cannot be negative: {self.expected_revision}")
        if self.annotation_revision != self.expected_revision + 1:
            raise InvalidFeedbackAnnotationError(
                f"annotation_revision must equal expected_revision + 1 (got {self.annotation_revision}, expected {self.expected_revision + 1})"
            )
        if self.verification_status == FeedbackVerificationStatus.EXCLUDED:
            if not self.reviewer_comment or not self.reviewer_comment.strip():
                raise InvalidFeedbackAnnotationError(
                    "EXCLUDED verification status requires a non-empty reviewer_comment explaining the rationale"
                )
        if self.error_type == FeedbackErrorType.OTHER:
            if not self.reviewer_comment or not self.reviewer_comment.strip():
                raise InvalidFeedbackAnnotationError(
                    "OTHER error_type requires a non-empty reviewer_comment explaining the rationale"
                )
