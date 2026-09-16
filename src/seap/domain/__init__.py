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
    "SubmissionStateMachine",
    "StageExecutionStateMachine",
    "can_transition_submission",
    "can_transition_stage",
    "WordSpan",
    "AudioMetadata",
    "StageClaim",
    "EventEnvelope",
]
