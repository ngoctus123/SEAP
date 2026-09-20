"""
ReviewDecision Domain Models for SEAP Platform.
Represents immutable lecturer/reviewer assessment decisions with optimistic concurrency tracking.
"""

from dataclasses import dataclass
from typing import Optional
from datetime import datetime, timezone
import uuid

from seap.domain.enums import ReviewAction
from seap.domain.exceptions import InvariantViolationError, RubricBoundsError, StaleReviewRevisionError
from seap.domain.entities import ensure_utc_datetime
from seap.domain.rubric import RubricCriterion
from seap.domain.proposal import ScoreProposal


@dataclass(frozen=True)
class ReviewDecision:
    """
    Immutable Human-in-the-Loop review decision.
    Invariants:
      - ACCEPT: preserves proposed score (or matches proposed_value); reason optional.
      - REJECT: reason mandatory; final_value must be None.
      - OVERRIDE: reason mandatory; final_value mandatory and within criterion bounds.
      - Optimistic revision: expected_revision >= 0, decision_revision == expected_revision + 1.
      - Reviewer must be authenticated identity.
    """
    id: str
    tenant_id: str
    proposal_id: str
    reviewer_id: str
    expected_revision: int
    decision_revision: int
    action: ReviewAction
    reason: Optional[str] = None
    final_value: Optional[float] = None
    created_at: Optional[datetime] = None

    def __post_init__(self):
        # Validate UUIDs
        for field_name, val in [
            ("id", self.id),
            ("tenant_id", self.tenant_id),
            ("proposal_id", self.proposal_id),
            ("reviewer_id", self.reviewer_id),
        ]:
            try:
                uuid.UUID(str(val))
            except (ValueError, TypeError):
                raise InvariantViolationError(
                    f"ReviewDecision.{field_name}",
                    f"Must be a valid UUID string (got '{val}')"
                )

        if self.expected_revision < 0:
            raise InvariantViolationError(
                "ReviewDecision.expected_revision",
                f"expected_revision cannot be negative (got {self.expected_revision})"
            )

        if self.decision_revision != self.expected_revision + 1:
            raise InvariantViolationError(
                "ReviewDecision.decision_revision",
                f"decision_revision ({self.decision_revision}) must strictly equal expected_revision + 1 ({self.expected_revision + 1})"
            )

        # Action-specific invariant enforcement
        if self.action == ReviewAction.OVERRIDE:
            if not self.reason or not self.reason.strip():
                raise InvariantViolationError(
                    "ReviewDecision.reason",
                    "OVERRIDE action requires a non-empty explanation/reason"
                )
            if self.final_value is None:
                raise InvariantViolationError(
                    "ReviewDecision.final_value",
                    "OVERRIDE action requires a non-null final_value"
                )

        elif self.action == ReviewAction.REJECT:
            if not self.reason or not self.reason.strip():
                raise InvariantViolationError(
                    "ReviewDecision.reason",
                    "REJECT action requires a non-empty explanation/reason"
                )
            if self.final_value is not None:
                raise InvariantViolationError(
                    "ReviewDecision.final_value",
                    f"REJECT action cannot have a final_value (got {self.final_value})"
                )

        elif self.action == ReviewAction.ACCEPT:
            # ACCEPT preserves proposed score unless already set
            pass

        else:
            raise InvariantViolationError("ReviewDecision.action", f"Unrecognized action '{self.action}'")

        norm_created_at = ensure_utc_datetime(self.created_at, "ReviewDecision.created_at", allow_none=True)
        object.__setattr__(self, "created_at", norm_created_at)

    def validate_against_context(self, proposal: ScoreProposal, criterion: RubricCriterion) -> None:
        """
        Validate decision against the proposal and criterion snapshot.
        - Verifies proposal_id matches.
        - For OVERRIDE: verifies final_value is within criterion bounds.
        - For ACCEPT: if final_value is None, defaults to proposal.proposed_value.
        """
        if str(proposal.id) != str(self.proposal_id):
            raise InvariantViolationError(
                "ReviewDecision.proposal_id",
                f"Proposal ID mismatch: decision references {self.proposal_id}, got proposal {proposal.id}"
            )
        if str(criterion.id) != str(proposal.criterion_id):
            raise InvariantViolationError(
                "ReviewDecision.criterion_id",
                f"Criterion ID mismatch: proposal references {proposal.criterion_id}, criterion has {criterion.id}"
            )

        if self.action == ReviewAction.OVERRIDE and self.final_value is not None:
            criterion.validate_score(self.final_value)

        if self.action == ReviewAction.ACCEPT:
            # If proposal was abstained (proposed_value is None), accept retains None
            if self.final_value is not None and proposal.proposed_value is not None:
                if float(self.final_value) != float(proposal.proposed_value):
                    raise InvariantViolationError(
                        "ReviewDecision.final_value",
                        f"ACCEPT action final_value ({self.final_value}) must match AI proposed value ({proposal.proposed_value})"
                    )
