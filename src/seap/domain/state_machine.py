"""
Domain State Machine for SEAP Platform.
Enforces strict positive transitions and rejects illegal negative transitions.
"""

from typing import Dict, Set, List, Optional
from datetime import datetime, timezone

from seap.domain.enums import SubmissionStatus, StageStatus
from seap.domain.exceptions import (
    InvalidStateTransitionError,
    InvariantViolationError,
    StaleFencingTokenError,
)
from seap.domain.entities import StageClaim


# Canonical transition tables defined by SEAP Production Architecture (Section 3.6)
SUBMISSION_TRANSITIONS: Dict[SubmissionStatus, Set[SubmissionStatus]] = {
    SubmissionStatus.UPLOADING: {
        SubmissionStatus.VERIFYING,
    },
    SubmissionStatus.VERIFYING: {
        SubmissionStatus.VERIFIED,
        SubmissionStatus.UPLOAD_INVALID,
    },
    SubmissionStatus.UPLOAD_INVALID: {
        SubmissionStatus.UPLOADING,  # Restart with new upload session
    },
    SubmissionStatus.VERIFIED: {
        SubmissionStatus.PROCESSING,
    },
    SubmissionStatus.PROCESSING: {
        SubmissionStatus.READY_FOR_REVIEW,
        SubmissionStatus.NEEDS_MANUAL_ALIGNMENT,
        SubmissionStatus.FAILED,
    },
    SubmissionStatus.NEEDS_MANUAL_ALIGNMENT: {
        SubmissionStatus.READY_FOR_REVIEW,  # When manual alignment is completed
    },
    SubmissionStatus.FAILED: {
        SubmissionStatus.PROCESSING,  # Pipeline retry with new run attempt
    },
    SubmissionStatus.READY_FOR_REVIEW: {
        SubmissionStatus.IN_REVIEW,
    },
    SubmissionStatus.IN_REVIEW: {
        SubmissionStatus.FINALIZED,
        SubmissionStatus.READY_FOR_REVIEW,  # Review aborted/unassigned
    },
    SubmissionStatus.FINALIZED: {
        SubmissionStatus.IN_REVIEW,  # Correction revision re-opens review
        SubmissionStatus.ARCHIVED,
    },
    SubmissionStatus.ARCHIVED: {
        SubmissionStatus.HOLD_ACTIVE,   # Administrative / legal hold applied
        SubmissionStatus.PURGE_PENDING, # Retention schedule expires
    },
    SubmissionStatus.HOLD_ACTIVE: {
        SubmissionStatus.ARCHIVED,      # Hold released
        SubmissionStatus.PURGE_PENDING, # Hold released and retention expired
    },
    SubmissionStatus.PURGE_PENDING: {
        SubmissionStatus.HOLD_ACTIVE,   # Hold requested before purge execution
        SubmissionStatus.PURGING,       # Authorized purge initiated
    },
    SubmissionStatus.PURGING: {
        SubmissionStatus.PURGED,
        SubmissionStatus.PURGE_PENDING, # Partial purge failure rolls back to pending purge; NEVER to FAILED
    },
    SubmissionStatus.PURGED: set(),     # Immutable terminal state
}

STAGE_TRANSITIONS: Dict[StageStatus, Set[StageStatus]] = {
    StageStatus.PENDING: {
        StageStatus.RUNNING,
    },
    StageStatus.RUNNING: {
        StageStatus.SUCCEEDED,
        StageStatus.RETRY_WAIT,
        StageStatus.DEAD_LETTERED,
    },
    StageStatus.RETRY_WAIT: {
        StageStatus.RUNNING,
    },
    StageStatus.SUCCEEDED: set(),  # Terminal state for stage execution attempt
    StageStatus.DEAD_LETTERED: {
        StageStatus.PENDING,       # Operator replay
    },
}


def can_transition_submission(from_status: SubmissionStatus, to_status: SubmissionStatus) -> bool:
    """Check if submission state transition is permitted."""
    valid_targets = SUBMISSION_TRANSITIONS.get(from_status, set())
    return to_status in valid_targets


def can_transition_stage(from_status: StageStatus, to_status: StageStatus) -> bool:
    """Check if stage execution state transition is permitted."""
    valid_targets = STAGE_TRANSITIONS.get(from_status, set())
    return to_status in valid_targets


class TransitionRecord:
    """Record of a state transition event."""
    def __init__(
        self,
        from_state: str,
        to_state: str,
        timestamp: datetime,
        actor: Optional[str] = None,
        reason: Optional[str] = None
    ):
        self.from_state = from_state
        self.to_state = to_state
        self.timestamp = timestamp
        self.actor = actor
        self.reason = reason

    def __repr__(self) -> str:
        return f"<Transition {self.from_state} -> {self.to_state} at {self.timestamp.isoformat()}>"


class SubmissionStateMachine:
    """
    Manages and validates submission state transitions.
    Tracks state transition audit history.
    """
    def __init__(self, initial_status: SubmissionStatus = SubmissionStatus.UPLOADING):
        self._current_status: SubmissionStatus = initial_status
        self._history: List[TransitionRecord] = []

    @property
    def current_status(self) -> SubmissionStatus:
        return self._current_status

    @property
    def history(self) -> List[TransitionRecord]:
        return list(self._history)

    def transition_to(
        self,
        new_status: SubmissionStatus,
        actor: Optional[str] = None,
        reason: Optional[str] = None
    ) -> None:
        """
        Transition to new state or raise InvalidStateTransitionError.
        """
        if not can_transition_submission(self._current_status, new_status):
            raise InvalidStateTransitionError(
                entity_name="Submission",
                current_state=self._current_status.value,
                attempted_state=new_status.value,
                reason=reason or f"Transition not allowed by state machine rules"
            )
        
        record = TransitionRecord(
            from_state=self._current_status.value,
            to_state=new_status.value,
            timestamp=datetime.now(timezone.utc),
            actor=actor,
            reason=reason
        )
        self._history.append(record)
        self._current_status = new_status


class StageExecutionStateMachine:
    """
    Manages and validates stage execution state transitions.
    """
    def __init__(self, initial_status: StageStatus = StageStatus.PENDING):
        self._current_status: StageStatus = initial_status
        self._history: List[TransitionRecord] = []

    @property
    def current_status(self) -> StageStatus:
        return self._current_status

    @property
    def history(self) -> List[TransitionRecord]:
        return list(self._history)

    def transition_to(
        self,
        new_status: StageStatus,
        actor: Optional[str] = None,
        reason: Optional[str] = None,
        claim: Optional[StageClaim] = None,
        fencing_token: Optional[int] = None,
        now: Optional[datetime] = None,
    ) -> None:
        """
        Transition to new stage state or raise InvalidStateTransitionError.

        FAIL-CLOSED COMPLETION CONTRACT (SUCCEEDED):
        When transitioning to SUCCEEDED, caller MUST supply an active StageClaim
        and an explicit fencing_token. Missing either will fail closed.

        ARCHITECTURAL BOUNDARY NOTE:
        This method enforces in-memory domain state machine invariants (pure Python).
        Atomic distributed fencing against split-brain / zombie workers across
        distributed workers requires database-level conditional updates
        (e.g., UPDATE stage_executions ... WHERE fencing_token = :token AND lease_until > now())
        which is implemented in the persistence layer (Gate G1.7).
        """
        if not can_transition_stage(self._current_status, new_status):
            raise InvalidStateTransitionError(
                entity_name="StageExecution",
                current_state=self._current_status.value,
                attempted_state=new_status.value,
                reason=reason or f"Transition not allowed by stage machine rules"
            )

        if new_status == StageStatus.SUCCEEDED:
            if claim is None:
                raise InvariantViolationError(
                    "StageExecution.completion",
                    "StageClaim is strictly required when transitioning to SUCCEEDED"
                )
            if fencing_token is None:
                raise InvariantViolationError(
                    "StageExecution.completion",
                    "Explicit fencing_token is strictly required when transitioning to SUCCEEDED"
                )
            claim.validate_can_complete(fencing_token=fencing_token, now=now)
        
        record = TransitionRecord(
            from_state=self._current_status.value,
            to_state=new_status.value,
            timestamp=now or datetime.now(timezone.utc),
            actor=actor,
            reason=reason
        )
        self._history.append(record)
        self._current_status = new_status
