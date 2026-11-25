"""Typed, serializable contracts for QT-07.2 feature extraction."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
import uuid
from typing import Any, Optional

from seap.domain.evidence import Evidence, EvidenceStatus, EvidenceType


DEFAULT_FEATURE_RULE_VERSION = "v1.0"
DEFAULT_TOKENIZER_REVISION = "vi_whitespace_syllable_v1"


def make_candidate_evidence_id(namespace_key: str) -> str:
    """Return a stable UUID5 for a candidate namespace key."""
    if not isinstance(namespace_key, str) or not namespace_key.strip():
        raise ValueError("namespace_key must be a non-empty string")
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"seap:candidate:{namespace_key}"))


@dataclass(frozen=True)
class CandidateEvidence:
    evidence_id: str
    rule_code: str
    criterion_key: str
    feature_type: str
    evidence_type: EvidenceType
    start_ms: Optional[int]
    end_ms: Optional[int]
    snippet: str
    word_ids: tuple[str, ...] = ()
    coverage_scope: Optional[str] = None
    feature_value: dict[str, Any] = field(default_factory=dict)
    rule_version: str = DEFAULT_FEATURE_RULE_VERSION
    confidence: Optional[float] = None
    source_revision: int = 1
    provenance: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        try:
            uuid.UUID(self.evidence_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("evidence_id must be a valid UUID") from exc
        if not self.rule_code.strip() or not self.criterion_key.strip() or not self.feature_type.strip():
            raise ValueError("rule_code, criterion_key and feature_type must be non-empty")
        if not isinstance(self.snippet, str):
            raise ValueError("snippet must be a string")
        if isinstance(self.source_revision, bool) or self.source_revision < 1:
            raise ValueError("source_revision must be >= 1")
        if not self.rule_version.strip():
            raise ValueError("rule_version must be non-empty")
        if self.confidence is not None:
            if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)) or not math.isfinite(self.confidence):
                raise ValueError("confidence must be finite")
            if not 0.0 <= self.confidence <= 1.0:
                raise ValueError("confidence must be in [0, 1]")
        if not isinstance(self.word_ids, tuple):
            object.__setattr__(self, "word_ids", tuple(self.word_ids))
        if any(not isinstance(item, str) or not item.strip() for item in self.word_ids):
            raise ValueError("word_ids must contain non-empty strings")

        if self.evidence_type == EvidenceType.SPAN_DIRECT:
            if (self.start_ms is None) != (self.end_ms is None):
                raise ValueError("SPAN_DIRECT bounds must both be present or both be absent")
            if self.start_ms is not None:
                if isinstance(self.start_ms, bool) or isinstance(self.end_ms, bool) or not isinstance(self.start_ms, int) or not isinstance(self.end_ms, int):
                    raise ValueError("evidence bounds must be integer milliseconds")
                if self.start_ms < 0 or self.start_ms >= self.end_ms:
                    raise ValueError("SPAN_DIRECT bounds must satisfy 0 <= start_ms < end_ms")
            if not self.word_ids and self.start_ms is None:
                raise ValueError("SPAN_DIRECT requires word_ids or a valid audio interval")
        elif self.evidence_type == EvidenceType.ABSENCE_OBSERVED:
            if self.start_ms is not None or self.end_ms is not None or self.word_ids:
                raise ValueError("ABSENCE_OBSERVED must not contain bounds or word_ids")
            if not self.coverage_scope or not self.coverage_scope.strip():
                raise ValueError("ABSENCE_OBSERVED requires coverage_scope")
        else:
            raise ValueError("Unsupported evidence_type")

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["evidence_type"] = self.evidence_type.value
        return result

    def to_domain_evidence(
        self, tenant_id: str, run_id: str, criterion_id: str, rubric_revision_id: str
    ) -> Evidence:
        return Evidence(
            id=self.evidence_id,
            tenant_id=tenant_id,
            run_id=run_id,
            criterion_id=criterion_id,
            rubric_revision_id=rubric_revision_id,
            source_revision=self.source_revision,
            word_ids=self.word_ids,
            audio_start_ms=self.start_ms,
            audio_end_ms=self.end_ms,
            method_revision=self.rule_version,
            status=EvidenceStatus.VALID,
            evidence_type=self.evidence_type,
            coverage_scope=self.coverage_scope,
        )


@dataclass(frozen=True)
class SpeechRateWindow:
    start_ms: int
    end_ms: int
    syllable_count: int
    duration_ms: int
    syllables_per_min: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AcousticFeaturesResult:
    insufficient_data: bool = False
    duration_ms: int = 0
    speech_rate_global: Optional[float] = None
    speech_rate_windows: tuple[SpeechRateWindow, ...] = ()
    speech_rate_cv: Optional[float] = None
    pause_count: int = 0
    pause_total_ms: int = 0
    candidates: tuple[CandidateEvidence, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "insufficient_data": self.insufficient_data,
            "duration_ms": self.duration_ms,
            "speech_rate_global": self.speech_rate_global,
            "speech_rate_windows": [item.to_dict() for item in self.speech_rate_windows],
            "speech_rate_cv": self.speech_rate_cv,
            "pause_count": self.pause_count,
            "pause_total_ms": self.pause_total_ms,
            "candidates": [item.to_dict() for item in self.candidates],
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class LinguisticFeaturesResult:
    insufficient_data: bool = False
    candidates: tuple[CandidateEvidence, ...] = ()
    features: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "insufficient_data": self.insufficient_data,
            "candidates": [item.to_dict() for item in self.candidates],
            "features": self.features,
        }


@dataclass(frozen=True)
class FeatureExtractionBundle:
    source_revision: int
    rule_version: str
    acoustic: AcousticFeaturesResult
    linguistic: LinguisticFeaturesResult = field(default_factory=LinguisticFeaturesResult)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_revision": self.source_revision,
            "rule_version": self.rule_version,
            "acoustic": self.acoustic.to_dict(),
            "linguistic": self.linguistic.to_dict(),
        }
