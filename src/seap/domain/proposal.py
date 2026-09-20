"""
ScoreProposal Domain Models for SEAP Platform.
Represents an AI-generated evaluation proposal grounded in evidence and bound to a rubric revision.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Sequence
from datetime import datetime, timezone
import uuid

from seap.domain.exceptions import InvariantViolationError, InvalidProposalError, RubricBoundsError
from seap.domain.entities import ensure_utc_datetime
from seap.domain.rubric import RubricCriterion


class ProposalStatus(str, Enum):
    """Status of an AI score proposal."""
    PROPOSED = "PROPOSED"
    SUPERSEDED = "SUPERSEDED"
    ABSTAINED = "ABSTAINED"


@dataclass(frozen=True)
class ScoreProposal:
    """
    AI Score Proposal for a criterion on a pipeline run.
    Core rule: proposed_value = None represents deliberate evaluator abstention.
    Never overwrite the AI proposal with lecturer feedback.
    """
    id: str
    tenant_id: str
    run_id: str
    criterion_id: str
    rubric_revision_id: str
    model_revision: str
    evidence_ids: tuple[str, ...] = field(default_factory=tuple)
    proposed_value: Optional[float] = None
    rationale: str = ""
    confidence: Optional[float] = None
    prompt_revision: Optional[str] = None
    proposal_revision: int = 1
    status: ProposalStatus = ProposalStatus.PROPOSED
    created_at: Optional[datetime] = None

    def __post_init__(self):
        # Validate UUIDs
        for field_name, val in [
            ("id", self.id),
            ("tenant_id", self.tenant_id),
            ("run_id", self.run_id),
            ("criterion_id", self.criterion_id),
            ("rubric_revision_id", self.rubric_revision_id),
        ]:
            try:
                uuid.UUID(str(val))
            except (ValueError, TypeError):
                raise InvariantViolationError(
                    f"ScoreProposal.{field_name}",
                    f"Must be a valid UUID string (got '{val}')"
                )

        if not self.model_revision or not self.model_revision.strip():
            raise InvariantViolationError("ScoreProposal.model_revision", "model_revision cannot be empty")

        if self.proposal_revision < 1:
            raise InvariantViolationError(
                "ScoreProposal.proposal_revision",
                f"proposal_revision must be >= 1 (got {self.proposal_revision})"
            )

        # Normalize evidence_ids
        if not isinstance(self.evidence_ids, tuple):
            object.__setattr__(self, "evidence_ids", tuple(self.evidence_ids))

        # Confidence invariant
        if self.confidence is not None:
            if not (0.0 <= float(self.confidence) <= 1.0):
                raise InvariantViolationError(
                    "ScoreProposal.confidence",
                    f"confidence must be between 0.0 and 1.0 (got {self.confidence})"
                )

        # Abstention invariant
        if self.proposed_value is None and self.status == ProposalStatus.PROPOSED:
            # If value is None, status should be ABSTAINED or accepted as abstention
            object.__setattr__(self, "status", ProposalStatus.ABSTAINED)

        norm_created_at = ensure_utc_datetime(self.created_at, "ScoreProposal.created_at", allow_none=True)
        object.__setattr__(self, "created_at", norm_created_at)

    def validate_against_criterion(self, criterion: RubricCriterion) -> None:
        """Validate proposal matches criterion and score falls within criterion bounds."""
        if str(criterion.id) != str(self.criterion_id):
            raise InvalidProposalError(
                self.id,
                f"criterion mismatch: proposal references {self.criterion_id}, criterion has {criterion.id}"
            )
        if str(criterion.rubric_revision_id) != str(self.rubric_revision_id):
            raise InvalidProposalError(
                self.id,
                f"rubric revision mismatch: proposal has {self.rubric_revision_id}, criterion has {criterion.rubric_revision_id}"
            )
        if self.proposed_value is not None:
            criterion.validate_score(self.proposed_value)
