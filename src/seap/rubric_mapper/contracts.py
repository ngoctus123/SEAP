"""Contracts for deterministic, evidence-grounded rubric mapping (QT-07.3).

This module intentionally contains no persistence, web, ASR execution, or
pronunciation-model dependencies. It defines mapper inputs/outputs only.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import date, datetime
from enum import Enum
import math
import uuid
from typing import Any, Optional

from seap.domain.evidence import Evidence
from seap.domain.proposal import ProposalStatus, ScoreProposal
from seap.domain.rubric import RubricCriterion
from seap.voice.contracts import ASRSegmentEvidence, AudioQualityReport, TimingStatus


DEFAULT_MAPPER_MODEL_REVISION = "seap_rule_mapper_v1.0"
DEFAULT_RULE_VERSION = "v1.0"
DEFAULT_MIN_CRIT02_DURATION_MS = 30_000
DEFAULT_MAX_ANOMALOUS_ASR_RATIO = 0.35

CRITERION_KEY_ALIASES = {
    "CRIT-01": "CRIT-01",
    "fluency_delivery": "CRIT-01",
    "CRIT-02": "CRIT-02",
    "structure_terminology": "CRIT-02",
}

ALLOWED_RULES_BY_CRITERION = {
    "CRIT-01": ("OBS-RULE-01", "OBS-RULE-02", "OBS-RULE-03", "OBS-RULE-04"),
    "CRIT-02": ("OBS-RULE-05", "OBS-RULE-06", "OBS-RULE-07", "OBS-RULE-08"),
}


class RubricLevelName(str, Enum):
    EXCELLENT = "EXCELLENT"
    GOOD = "GOOD"
    SATISFACTORY = "SATISFACTORY"
    NEEDS_IMPROVEMENT = "NEEDS_IMPROVEMENT"


class AbstentionReason(str, Enum):
    AUDIO_QA_FAILED = "AUDIO_QA_FAILED"
    NEEDS_MANUAL_ALIGNMENT = "NEEDS_MANUAL_ALIGNMENT"
    LOW_ASR_CONFIDENCE = "LOW_ASR_CONFIDENCE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    SPEECH_TOO_SHORT = "SPEECH_TOO_SHORT"
    KEYWORDS_NOT_CONFIGURED = "KEYWORDS_NOT_CONFIGURED"
    RUBRIC_REVISION_MISMATCH = "RUBRIC_REVISION_MISMATCH"
    STALE_OR_INVALID_EVIDENCE = "STALE_OR_INVALID_EVIDENCE"
    UNSUPPORTED_CRITERION = "UNSUPPORTED_CRITERION"


def _json_value(value: Any) -> Any:
    """Convert nested contract/domain values into JSON-serializable values."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if is_dataclass(value):
        return {key: _json_value(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    return value


def _require_nonempty_string(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")


def _require_revision(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an integer >= 1")


def _require_uuid(name: str, value: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a UUID string")
    try:
        uuid.UUID(value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"{name} must be a valid UUID") from exc


@dataclass(frozen=True)
class RubricLevelSpec:
    level_name: RubricLevelName
    score_min: float
    score_max: float
    score_points: float
    descriptor: str
    ordinal_position: int

    def __post_init__(self) -> None:
        if not isinstance(self.level_name, RubricLevelName):
            try:
                object.__setattr__(self, "level_name", RubricLevelName(self.level_name))
            except (ValueError, TypeError) as exc:
                raise ValueError("level_name must be a RubricLevelName") from exc
        for name in ("score_min", "score_max", "score_points"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number")
        if self.score_min > self.score_max:
            raise ValueError("score_min must be <= score_max")
        if not self.score_min <= self.score_points <= self.score_max:
            raise ValueError("score_points must be within the level score range")
        _require_nonempty_string("descriptor", self.descriptor)
        _require_revision("ordinal_position", self.ordinal_position)

    def to_dict(self) -> dict[str, Any]:
        return _json_value(self)


DEFAULT_RUBRIC_V1_LEVELS: dict[RubricLevelName, RubricLevelSpec] = {
    RubricLevelName.EXCELLENT: RubricLevelSpec(
        RubricLevelName.EXCELLENT, 8.5, 10.0, 9.25,
        "Tốc độ nói tự nhiên, ổn định và dễ theo dõi xuyên suốt bài trình bày; ngắt nghỉ đúng nhịp cú pháp, hầu như không có khoảng lặng ngập ngừng kéo dài hay từ đệm thừa gây nhiễu.",
        1,
    ),
    RubricLevelName.GOOD: RubricLevelSpec(
        RubricLevelName.GOOD, 7.0, 8.4, 7.75,
        "Nhịp độ trình bày rõ ràng, có vài đoạn nhanh hoặc chậm nhẹ cục bộ nhưng không làm gián đoạn mạch hiểu; ít ngập ngừng kéo dài và số lượng từ đệm ở mức chấp nhận được.",
        2,
    ),
    RubricLevelName.SATISFACTORY: RubricLevelSpec(
        RubricLevelName.SATISFACTORY, 5.0, 6.9, 6.0,
        "Truyền đạt được nội dung chính nhưng nhịp nói thiếu ổn định (có đoạn vội hoặc rời rạc); xuất hiện nhiều lần ngập ngừng dài hoặc lặp từ đệm làm giảm sự trôi chảy.",
        3,
    ),
    RubricLevelName.NEEDS_IMPROVEMENT: RubricLevelSpec(
        RubricLevelName.NEEDS_IMPROVEMENT, 0.0, 4.9, 3.5,
        "Trình bày đứt quãng nghiêm trọng, tốc độ quá chậm hoặc quá nhanh khiến người nghe khó tiếp nhận; liên tục ngưng trệ kéo dài hoặc lạm dụng dày đặc từ đệm.",
        4,
    ),
}


@dataclass(frozen=True)
class RubricMappingContext:
    tenant_id: str
    run_id: str
    rubric_revision_id: str
    criteria: tuple[RubricCriterion, ...]
    source_revision: int = 1
    proposal_revision: int = 1
    audio_quality: Optional[AudioQualityReport] = None
    timing_status: TimingStatus = TimingStatus.PRECISE_ALIGNED
    asr_segments: tuple[ASRSegmentEvidence, ...] = ()
    model_revision: str = DEFAULT_MAPPER_MODEL_REVISION
    rule_version: str = DEFAULT_RULE_VERSION
    expected_rubric_revision_id: Optional[str] = None
    min_crit02_duration_ms: float = DEFAULT_MIN_CRIT02_DURATION_MS
    max_anomalous_asr_ratio: float = DEFAULT_MAX_ANOMALOUS_ASR_RATIO

    def __post_init__(self) -> None:
        _require_uuid("tenant_id", self.tenant_id)
        _require_uuid("run_id", self.run_id)
        _require_uuid("rubric_revision_id", self.rubric_revision_id)
        if self.expected_rubric_revision_id is not None:
            _require_uuid("expected_rubric_revision_id", self.expected_rubric_revision_id)
        _require_revision("source_revision", self.source_revision)
        _require_revision("proposal_revision", self.proposal_revision)
        _require_nonempty_string("model_revision", self.model_revision)
        _require_nonempty_string("rule_version", self.rule_version)

        if not isinstance(self.criteria, tuple):
            object.__setattr__(self, "criteria", tuple(self.criteria))
        if not self.criteria:
            raise ValueError("criteria must be a non-empty tuple")
        if any(not isinstance(item, RubricCriterion) for item in self.criteria):
            raise ValueError("criteria must contain RubricCriterion instances")

        if self.audio_quality is not None and not isinstance(self.audio_quality, AudioQualityReport):
            raise ValueError("audio_quality must be an AudioQualityReport or None")
        if not isinstance(self.asr_segments, tuple):
            object.__setattr__(self, "asr_segments", tuple(self.asr_segments))
        if any(not isinstance(item, ASRSegmentEvidence) for item in self.asr_segments):
            raise ValueError("asr_segments must contain ASRSegmentEvidence instances")
        if not isinstance(self.timing_status, TimingStatus):
            try:
                object.__setattr__(self, "timing_status", TimingStatus(self.timing_status))
            except (ValueError, TypeError) as exc:
                raise ValueError("timing_status must be a TimingStatus") from exc

        duration = self.min_crit02_duration_ms
        if isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0:
            raise ValueError("min_crit02_duration_ms must be an integer > 0")
        ratio = self.max_anomalous_asr_ratio
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not math.isfinite(ratio) or not 0 <= ratio <= 1:
            raise ValueError("max_anomalous_asr_ratio must be finite and in [0, 1]")

    def to_dict(self) -> dict[str, Any]:
        return _json_value(self)


@dataclass(frozen=True)
class CriterionMappingResult:
    criterion_id: str
    criterion_key: str
    criterion_code: Optional[str]
    proposal: ScoreProposal
    evidences: tuple[Evidence, ...]
    level: Optional[RubricLevelName] = None
    abstention_reasons: tuple[AbstentionReason, ...] = ()
    indicator_summary: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_uuid("criterion_id", self.criterion_id)
        _require_nonempty_string("criterion_key", self.criterion_key)
        if self.criterion_code is not None:
            _require_nonempty_string("criterion_code", self.criterion_code)
        if not isinstance(self.proposal, ScoreProposal):
            raise ValueError("proposal must be a ScoreProposal")
        if not isinstance(self.evidences, tuple):
            object.__setattr__(self, "evidences", tuple(self.evidences))
        if any(not isinstance(item, Evidence) for item in self.evidences):
            raise ValueError("evidences must contain Evidence instances")
        if self.level is not None and not isinstance(self.level, RubricLevelName):
            try:
                object.__setattr__(self, "level", RubricLevelName(self.level))
            except (ValueError, TypeError) as exc:
                raise ValueError("level must be a RubricLevelName or its string value") from exc
        if not isinstance(self.abstention_reasons, tuple):
            object.__setattr__(self, "abstention_reasons", tuple(self.abstention_reasons))
        normalized_reasons = []
        for reason in self.abstention_reasons:
            try:
                normalized_reasons.append(reason if isinstance(reason, AbstentionReason) else AbstentionReason(reason))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"Unsupported abstention reason: {reason!r}") from exc
        object.__setattr__(self, "abstention_reasons", tuple(normalized_reasons))
        if not isinstance(self.indicator_summary, dict):
            raise ValueError("indicator_summary must be a dictionary")

    def to_dict(self) -> dict[str, Any]:
        return _json_value(self)


@dataclass(frozen=True)
class RubricMappingOutput:
    tenant_id: str
    run_id: str
    rubric_revision_id: str
    source_revision: int
    rule_version: str
    model_revision: str
    results: tuple[CriterionMappingResult, ...]

    def __post_init__(self) -> None:
        _require_uuid("tenant_id", self.tenant_id)
        _require_uuid("run_id", self.run_id)
        _require_uuid("rubric_revision_id", self.rubric_revision_id)
        _require_revision("source_revision", self.source_revision)
        _require_nonempty_string("rule_version", self.rule_version)
        _require_nonempty_string("model_revision", self.model_revision)
        if not isinstance(self.results, tuple):
            object.__setattr__(self, "results", tuple(self.results))
        if any(not isinstance(item, CriterionMappingResult) for item in self.results):
            raise ValueError("results must contain CriterionMappingResult instances")

    @property
    def proposals(self) -> tuple[ScoreProposal, ...]:
        return tuple(item.proposal for item in self.results)

    @property
    def evidences(self) -> tuple[Evidence, ...]:
        return tuple(evidence for item in self.results for evidence in item.evidences)

    @property
    def abstained_criteria(self) -> tuple[str, ...]:
        return tuple(
            item.criterion_key for item in self.results
            if item.proposal.status == ProposalStatus.ABSTAINED or item.abstention_reasons
        )

    def to_dict(self) -> dict[str, Any]:
        return _json_value(self)


def make_proposal_id(
    tenant_id: str,
    run_id: str,
    criterion_id: str,
    rubric_revision_id: str,
    proposal_revision: int = 1,
    rule_version: str = DEFAULT_RULE_VERSION,
) -> str:
    """Return a deterministic UUID5 proposal identifier."""
    _require_uuid("tenant_id", tenant_id)
    _require_uuid("run_id", run_id)
    _require_uuid("criterion_id", criterion_id)
    _require_uuid("rubric_revision_id", rubric_revision_id)
    _require_revision("proposal_revision", proposal_revision)
    _require_nonempty_string("rule_version", rule_version)
    namespace = (
        f"seap:proposal:{tenant_id}:{run_id}:{criterion_id}:"
        f"{rubric_revision_id}:{proposal_revision}:{rule_version}"
    )
    return str(uuid.uuid5(uuid.NAMESPACE_URL, namespace))
