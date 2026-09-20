"""
Rubric Domain Models for SEAP Platform.
Defines RubricRevision and RubricCriterion entities with bound validation.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional
from datetime import datetime, timezone
import re
import uuid

from seap.domain.exceptions import InvariantViolationError, RubricBoundsError
from seap.domain.entities import ensure_utc_datetime

HEX64_REGEX = re.compile(r"^[0-9a-fA-F]{64}$")


class RubricRevisionStatus(str, Enum):
    """Lifecycle status of a rubric revision."""
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


@dataclass(frozen=True)
class RubricRevision:
    """
    Versioned, immutable rubric snapshot.
    A pipeline run must reference a fixed rubric revision.
    """
    id: str
    tenant_id: str
    rubric_key: str
    revision: int
    title: str
    content_hash: str
    status: RubricRevisionStatus = RubricRevisionStatus.PUBLISHED
    created_at: Optional[datetime] = None

    def __post_init__(self):
        # Validate UUIDs
        for field_name, val in [("id", self.id), ("tenant_id", self.tenant_id)]:
            try:
                uuid.UUID(str(val))
            except (ValueError, TypeError):
                raise InvariantViolationError(
                    f"RubricRevision.{field_name}",
                    f"Must be a valid UUID string (got '{val}')"
                )

        if not self.rubric_key or not self.rubric_key.strip():
            raise InvariantViolationError("RubricRevision.rubric_key", "rubric_key cannot be empty")
        if self.revision < 1:
            raise InvariantViolationError("RubricRevision.revision", f"revision must be >= 1 (got {self.revision})")
        if not self.title or not self.title.strip():
            raise InvariantViolationError("RubricRevision.title", "title cannot be empty")
        if not HEX64_REGEX.match(self.content_hash):
            raise InvariantViolationError(
                "RubricRevision.content_hash",
                f"content_hash must be a 64-character hexadecimal string (got length {len(self.content_hash)})"
            )

        norm_created_at = ensure_utc_datetime(self.created_at, "RubricRevision.created_at", allow_none=True)
        object.__setattr__(self, "created_at", norm_created_at)


@dataclass(frozen=True)
class RubricCriterion:
    """
    Individual evaluation criterion within a versioned rubric revision.
    Enforces min_value <= max_value, non-negative weight, and score validation.
    """
    id: str
    tenant_id: str
    rubric_revision_id: str
    criterion_key: str
    title: str
    description: str = ""
    min_value: float = 0.0
    max_value: float = 10.0
    weight: float = 1.0
    ordinal_position: int = 0
    created_at: Optional[datetime] = None

    def __post_init__(self):
        # Validate UUIDs
        for field_name, val in [
            ("id", self.id),
            ("tenant_id", self.tenant_id),
            ("rubric_revision_id", self.rubric_revision_id),
        ]:
            try:
                uuid.UUID(str(val))
            except (ValueError, TypeError):
                raise InvariantViolationError(
                    f"RubricCriterion.{field_name}",
                    f"Must be a valid UUID string (got '{val}')"
                )

        if not self.criterion_key or not self.criterion_key.strip():
            raise InvariantViolationError("RubricCriterion.criterion_key", "criterion_key cannot be empty")
        if not self.title or not self.title.strip():
            raise InvariantViolationError("RubricCriterion.title", "title cannot be empty")
        if self.min_value > self.max_value:
            raise InvariantViolationError(
                "RubricCriterion.bounds",
                f"min_value ({self.min_value}) cannot exceed max_value ({self.max_value})"
            )
        if self.weight < 0.0:
            raise InvariantViolationError(
                "RubricCriterion.weight",
                f"weight cannot be negative (got {self.weight})"
            )

        norm_created_at = ensure_utc_datetime(self.created_at, "RubricCriterion.created_at", allow_none=True)
        object.__setattr__(self, "created_at", norm_created_at)

    def validate_score(self, score: float) -> None:
        """
        Validate that a given score falls within [min_value, max_value].
        Raises RubricBoundsError if score is out of bounds.
        """
        if score is None:
            raise RubricBoundsError(self.id, None, self.min_value, self.max_value, "Score cannot be None")
        if not (self.min_value <= float(score) <= self.max_value):
            raise RubricBoundsError(
                criterion_id=self.id,
                score=score,
                min_val=self.min_value,
                max_val=self.max_value
            )
