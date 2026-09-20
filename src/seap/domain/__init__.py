"""
SEAP Pure Python Domain Model Layer
Contains entities, value objects, domain state machines, and invariants.
Zero framework dependencies (No FastAPI, No SQLAlchemy, No Celery).
"""

from seap.domain.enums import (
    SubmissionStatus,
    StageName,
    StageStatus,
    ReviewAction,
    TimingSource,
)
from seap.domain.exceptions import (
    DomainError,
    InvalidStateTransitionError,
    InvariantViolationError,
    StaleFencingTokenError,
    TenantIsolationError,
    RubricBoundsError,
    InvalidProposalError,
    InvalidEvidenceIntervalError,
    StaleReviewRevisionError,
    CorruptProposalLineageError,
    InvalidSubmissionStateError,
    UngroundedProposalError,
    StaleFeedbackAnnotationRevisionError,
    InvalidFeedbackAnnotationError,
    InvalidFeedbackEventError,
)
from seap.domain.state_machine import (
    SubmissionStateMachine,
    StageExecutionStateMachine,
    can_transition_submission,
    can_transition_stage,
)
from seap.domain.entities import (
    WordSpan,
    AudioMetadata,
    StageClaim,
    EventEnvelope,
)
from seap.domain.rubric import (
    RubricRevisionStatus,
    RubricRevision,
    RubricCriterion,
)
from seap.domain.evidence import (
    EvidenceStatus,
    EvidenceType,
    Evidence,
)
from seap.domain.proposal import (
    ProposalStatus,
    ScoreProposal,
)
from seap.domain.review import (
    ReviewDecision,
)
from seap.domain.feedback import (
    FeedbackStage,
    FeedbackErrorType,
    FeedbackVerificationStatus,
    FeedbackEvent,
    FeedbackAnnotation,
)

__all__ = [
    "SubmissionStatus",
    "StageName",
    "StageStatus",
    "ReviewAction",
    "TimingSource",
    "DomainError",
    "InvalidStateTransitionError",
    "InvariantViolationError",
    "StaleFencingTokenError",
    "TenantIsolationError",
    "RubricBoundsError",
    "InvalidProposalError",
    "InvalidEvidenceIntervalError",
    "StaleReviewRevisionError",
    "CorruptProposalLineageError",
    "InvalidSubmissionStateError",
    "UngroundedProposalError",
    "StaleFeedbackAnnotationRevisionError",
    "InvalidFeedbackAnnotationError",
    "InvalidFeedbackEventError",
    "SubmissionStateMachine",
    "StageExecutionStateMachine",
    "can_transition_submission",
    "can_transition_stage",
    "WordSpan",
    "AudioMetadata",
    "StageClaim",
    "EventEnvelope",
    "RubricRevisionStatus",
    "RubricRevision",
    "RubricCriterion",
    "EvidenceStatus",
    "EvidenceType",
    "Evidence",
    "ProposalStatus",
    "ScoreProposal",
    "ReviewDecision",
    "FeedbackStage",
    "FeedbackErrorType",
    "FeedbackVerificationStatus",
    "FeedbackEvent",
    "FeedbackAnnotation",
]


