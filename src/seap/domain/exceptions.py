"""
Domain Exceptions for SEAP Platform.
Defines explicit domain error types.
"""

from typing import Any, Optional


class DomainError(Exception):
    """Base exception for all SEAP domain invariant and business rule violations."""
    pass


class InvalidStateTransitionError(DomainError):
    """Raised when an illegal state transition is attempted."""
    def __init__(
        self,
        entity_name: str,
        current_state: str,
        attempted_state: str,
        reason: Optional[str] = None
    ):
        self.entity_name = entity_name
        self.current_state = current_state
        self.attempted_state = attempted_state
        self.reason = reason
        msg = f"Cannot transition {entity_name} from '{current_state}' to '{attempted_state}'"
        if reason:
            msg += f": {reason}"
        super().__init__(msg)


class InvariantViolationError(DomainError):
    """Raised when an entity or value object invariant is violated."""
    def __init__(self, invariant_name: str, details: str):
        self.invariant_name = invariant_name
        self.details = details
        super().__init__(f"Invariant '{invariant_name}' violated: {details}")


class StaleFencingTokenError(DomainError):
    """Raised when worker attempts stage completion with a stale fencing token or expired lease."""
    def __init__(self, current_token: int, attempted_token: int, details: Optional[str] = None):
        self.current_token = current_token
        self.attempted_token = attempted_token
        msg = f"Stale fencing token: expected {current_token}, got {attempted_token}"
        if details:
            msg += f" ({details})"
        super().__init__(msg)


class TenantIsolationError(DomainError):
    """Raised when a cross-tenant reference or resource access is detected."""
    def __init__(self, expected_tenant_id: Any, actual_tenant_id: Any):
        self.expected_tenant_id = expected_tenant_id
        self.actual_tenant_id = actual_tenant_id
        super().__init__(
            f"Tenant isolation breach: resource belongs to tenant '{actual_tenant_id}', "
            f"cannot access from tenant '{expected_tenant_id}'"
        )


class RubricBoundsError(DomainError):
    """Raised when rubric criterion bounds or assigned scores are out of bounds."""
    def __init__(self, criterion_id: Any, score: Any, min_val: Any, max_val: Any, details: Optional[str] = None):
        self.criterion_id = criterion_id
        self.score = score
        self.min_val = min_val
        self.max_val = max_val
        msg = f"Score {score} is out of bounds [{min_val}, {max_val}] for criterion '{criterion_id}'"
        if details:
            msg += f": {details}"
        super().__init__(msg)


class InvalidProposalError(DomainError):
    """Raised when a score proposal violates structural or domain rules."""
    def __init__(self, proposal_id: Any, details: str):
        self.proposal_id = proposal_id
        self.details = details
        super().__init__(f"Score proposal '{proposal_id}' invalid: {details}")


class InvalidEvidenceIntervalError(DomainError):
    """Raised when an evidence timestamp interval or span is invalid."""
    def __init__(self, evidence_id: Any, start_ms: Any, end_ms: Any, details: Optional[str] = None):
        self.evidence_id = evidence_id
        self.start_ms = start_ms
        self.end_ms = end_ms
        msg = f"Invalid evidence interval [{start_ms}, {end_ms}] for evidence '{evidence_id}'"
        if details:
            msg += f": {details}"
        super().__init__(msg)


class StaleReviewRevisionError(DomainError):
    """Raised when an optimistic concurrency conflict occurs during review decision submission."""
    def __init__(self, proposal_id: Any, expected_revision: int, current_revision: int):
        self.proposal_id = proposal_id
        self.expected_revision = expected_revision
        self.current_revision = current_revision
        super().__init__(
            f"Stale review revision for proposal '{proposal_id}': expected revision {expected_revision}, "
            f"but current revision is {current_revision}. Concurrency conflict rejected."
        )


class CorruptProposalLineageError(DomainError):
    """Raised when proposal, run, criterion, or evidence have mismatched or inconsistent rubric lineage."""
    def __init__(self, proposal_id: Any, details: str):
        self.proposal_id = proposal_id
        self.details = details
        super().__init__(f"Corrupt lineage for score proposal '{proposal_id}': {details}")


class InvalidSubmissionStateError(DomainError):
    """Raised when an operation is attempted on a submission in an unpermitted lifecycle state."""
    def __init__(self, submission_id: Any, current_state: str, allowed_states: Any):
        self.submission_id = submission_id
        self.current_state = current_state
        self.allowed_states = allowed_states
        super().__init__(
            f"Submission '{submission_id}' is in status '{current_state}', "
            f"which is not permitted for review (allowed: {allowed_states})"
        )


class UngroundedProposalError(DomainError):
    """Raised when a non-abstained score proposal has zero authoritative evidence dependencies."""
    def __init__(self, proposal_id: Any, details: Optional[str] = None):
        self.proposal_id = proposal_id
        self.details = details
        msg = f"Score proposal '{proposal_id}' is ungrounded: scored proposal requires at least one authoritative evidence dependency"
        if details:
            msg += f": {details}"
        super().__init__(msg)


class StaleFeedbackAnnotationRevisionError(DomainError):
    """Raised when an annotation write fails optimistic concurrency revision check."""
    def __init__(self, feedback_event_id: Any, expected_revision: int, current_revision: int):
        self.feedback_event_id = feedback_event_id
        self.expected_revision = expected_revision
        self.current_revision = current_revision
        super().__init__(
            f"Stale feedback annotation revision for event '{feedback_event_id}': "
            f"expected revision {expected_revision}, but current latest revision is {current_revision}"
        )


class InvalidFeedbackAnnotationError(DomainError):
    """Raised when feedback annotation payload or transition violates domain invariants."""
    pass


class InvalidFeedbackEventError(DomainError):
    """Raised when feedback event creation or value semantics violate domain invariants."""
    pass




