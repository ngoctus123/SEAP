"""
Evidence Domain Models for SEAP Platform.
Represents speech segment evidence or typed absence evidence grounding a rubric criterion.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Sequence
from datetime import datetime, timezone
import uuid

from seap.domain.exceptions import InvariantViolationError, InvalidEvidenceIntervalError
from seap.domain.entities import ensure_utc_datetime


class EvidenceStatus(str, Enum):
    """Lifecycle status of extracted evidence."""
    VALID = "VALID"
    STALE = "STALE"
    INVALIDATED = "INVALIDATED"


class EvidenceType(str, Enum):
    """Evidence category: direct span in audio/transcript vs observed absence."""
    SPAN_DIRECT = "SPAN_DIRECT"
    ABSENCE_OBSERVED = "ABSENCE_OBSERVED"


@dataclass(frozen=True)
class Evidence:
    """
    Evidence grounding a specific criterion evaluation.
    Invariant:
      - Valid UUIDs for id, tenant_id, run_id, criterion_id, rubric_revision_id.
      - SPAN_DIRECT: must contain at least one valid anchor (word_ids OR audio span 0 <= audio_start_ms < audio_end_ms).
      - ABSENCE_OBSERVED: must NOT fabricate timestamps or word_ids; must provide explicit coverage_scope.
    """
    id: str
    tenant_id: str
    run_id: str
    criterion_id: str
    rubric_revision_id: str
    source_revision: int = 1
    word_ids: tuple[str, ...] = field(default_factory=tuple)
    audio_start_ms: Optional[int] = None
    audio_end_ms: Optional[int] = None
    method_revision: str = "v1"
    status: EvidenceStatus = EvidenceStatus.VALID
    evidence_type: EvidenceType = EvidenceType.SPAN_DIRECT
    coverage_scope: Optional[str] = None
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
                    f"Evidence.{field_name}",
                    f"Must be a valid UUID string (got '{val}')"
                )

        if self.source_revision < 1:
            raise InvariantViolationError(
                "Evidence.source_revision",
                f"source_revision must be >= 1 (got {self.source_revision})"
            )

        if not self.method_revision or not self.method_revision.strip():
            raise InvariantViolationError("Evidence.method_revision", "method_revision cannot be empty")

        # Normalize word_ids to immutable tuple
        if not isinstance(self.word_ids, tuple):
            object.__setattr__(self, "word_ids", tuple(self.word_ids))

        # Audio span interval invariants
        if self.audio_start_ms is None and self.audio_end_ms is None:
            # Valid absence or text-only evidence
            pass
        elif self.audio_start_ms is not None and self.audio_end_ms is not None:
            if self.audio_start_ms < 0:
                raise InvalidEvidenceIntervalError(
                    self.id,
                    self.audio_start_ms,
                    self.audio_end_ms,
                    "audio_start_ms cannot be negative"
                )
            if self.audio_start_ms >= self.audio_end_ms:
                raise InvalidEvidenceIntervalError(
                    self.id,
                    self.audio_start_ms,
                    self.audio_end_ms,
                    f"audio_start_ms ({self.audio_start_ms}) must be strictly less than audio_end_ms ({self.audio_end_ms})"
                )
        else:
            raise InvalidEvidenceIntervalError(
                self.id,
                self.audio_start_ms,
                self.audio_end_ms,
                "Both audio_start_ms and audio_end_ms must be provided together, or both must be None"
            )

        # Explicit type invariants (P1-03)
        if self.evidence_type == EvidenceType.SPAN_DIRECT:
            has_words = bool(self.word_ids and len(self.word_ids) > 0)
            has_audio = (self.audio_start_ms is not None and self.audio_end_ms is not None)
            if not (has_words or has_audio):
                raise InvariantViolationError(
                    "Evidence.evidence_type",
                    "SPAN_DIRECT evidence must contain at least one valid anchor: word_ids or audio span"
                )
        elif self.evidence_type == EvidenceType.ABSENCE_OBSERVED:
            if self.audio_start_ms is not None or self.audio_end_ms is not None:
                raise InvariantViolationError(
                    "Evidence.audio_span",
                    "ABSENCE_OBSERVED evidence must not fabricate audio timestamps"
                )
            if self.word_ids and len(self.word_ids) > 0:
                raise InvariantViolationError(
                    "Evidence.word_ids",
                    "ABSENCE_OBSERVED evidence must not fabricate word_ids"
                )
            if not self.coverage_scope or not self.coverage_scope.strip():
                raise InvariantViolationError(
                    "Evidence.coverage_scope",
                    "ABSENCE_OBSERVED evidence requires an explicit coverage_scope describing what was inspected"
                )

        norm_created_at = ensure_utc_datetime(self.created_at, "Evidence.created_at", allow_none=True)
        object.__setattr__(self, "created_at", norm_created_at)

    def validate_bounds(self, asset_duration_ms: int) -> None:
        """Validate evidence audio boundary against enclosing audio asset duration."""
        if self.audio_end_ms is not None and self.audio_end_ms > asset_duration_ms:
            raise InvalidEvidenceIntervalError(
                self.id,
                self.audio_start_ms,
                self.audio_end_ms,
                f"audio_end_ms ({self.audio_end_ms} ms) exceeds audio asset duration ({asset_duration_ms} ms)"
            )
