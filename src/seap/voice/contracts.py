"""SEAP Contextual Voice Decision (CVD) - Core Contracts.

Strict typed data models with runtime validation for audio quality,
uncertainty spans, candidate generation, and contextual decisions.
"""

from __future__ import annotations
import math
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import List, Optional, Dict, Any


class UncertaintyType(str, Enum):
    HOMOPHONE_CONFUSION = "HOMOPHONE_CONFUSION"
    LOW_ACOUSTIC_CONFIDENCE = "LOW_ACOUSTIC_CONFIDENCE"
    SEGMENT_ANOMALY = "SEGMENT_ANOMALY"


class CandidateSource(str, Enum):
    BASELINE = "BASELINE"
    GROQ_CHALLENGER = "GROQ_CHALLENGER"
    GLOSSARY_EXPANSION = "GLOSSARY_EXPANSION"


class DecisionStatus(str, Enum):
    KEEP_BASELINE = "KEEP_BASELINE"
    SELECT_ALTERNATIVE = "SELECT_ALTERNATIVE"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class TimingStatus(str, Enum):
    PRECISE_ALIGNED = "PRECISE_ALIGNED"
    NEEDS_MANUAL_ALIGNMENT = "NEEDS_MANUAL_ALIGNMENT"
    UNALTERED = "UNALTERED"
    TIMING_UNAVAILABLE = "TIMING_UNAVAILABLE"


class PipelineStatus(str, Enum):
    COMPLETED = "COMPLETED"
    DEGRADED = "DEGRADED"
    REJECTED_AUDIO = "REJECTED_AUDIO"
    FAILED = "FAILED"


class TimestampCoordinate(str, Enum):
    CROP_LOCAL = "CROP_LOCAL"
    UTTERANCE_GLOBAL = "UTTERANCE_GLOBAL"


def convert_timestamp_coordinate(
    timestamp_sec: float,
    crop_offset_sec: float,
    from_coord: TimestampCoordinate,
    to_coord: TimestampCoordinate
) -> float:
    """Convert timestamp between CROP_LOCAL and UTTERANCE_GLOBAL coordinate spaces.
    
    Fails closed on malformed or out-of-bounds inputs rather than silently clamping.
    """
    if not isinstance(timestamp_sec, (int, float)) or not math.isfinite(timestamp_sec):
        raise ValueError(f"timestamp_sec must be a finite number, got {timestamp_sec}")
    if not isinstance(crop_offset_sec, (int, float)) or not math.isfinite(crop_offset_sec):
        raise ValueError(f"crop_offset_sec must be a finite number, got {crop_offset_sec}")
    if crop_offset_sec < 0.0:
        raise ValueError(f"crop_offset_sec must be non-negative, got {crop_offset_sec}")

    if from_coord == to_coord or crop_offset_sec == 0.0:
        if timestamp_sec < 0.0:
            raise ValueError(f"Negative timestamp value {timestamp_sec} is invalid")
        return round(float(timestamp_sec), 4)

    if from_coord == TimestampCoordinate.CROP_LOCAL and to_coord == TimestampCoordinate.UTTERANCE_GLOBAL:
        if timestamp_sec < 0.0:
            raise ValueError(f"Negative crop-local timestamp value {timestamp_sec} is invalid")
        return round(float(timestamp_sec) + float(crop_offset_sec), 4)

    if from_coord == TimestampCoordinate.UTTERANCE_GLOBAL and to_coord == TimestampCoordinate.CROP_LOCAL:
        if timestamp_sec < 0.0:
            raise ValueError(f"Negative utterance-global timestamp value {timestamp_sec} is invalid")
        diff = float(timestamp_sec) - float(crop_offset_sec)
        if diff < 0.0:
            raise ValueError(f"Malformed timestamp: global timestamp {timestamp_sec}s precedes crop offset {crop_offset_sec}s (diff={diff:.4f}s)")
        return round(diff, 4)

    return round(float(timestamp_sec), 4)


def shift_word_coordinates(
    words: List[CVDWordSpan],
    crop_offset_sec: float,
    from_coord: TimestampCoordinate,
    to_coord: TimestampCoordinate
) -> List[CVDWordSpan]:
    """Shift word spans between CROP_LOCAL and UTTERANCE_GLOBAL coordinate systems."""
    if from_coord == to_coord or crop_offset_sec == 0.0:
        return words

    shifted: List[CVDWordSpan] = []
    for w in words:
        new_start = convert_timestamp_coordinate(w.start_sec, crop_offset_sec, from_coord, to_coord)
        new_end = convert_timestamp_coordinate(w.end_sec, crop_offset_sec, from_coord, to_coord)
        shifted.append(
            CVDWordSpan(
                word=w.word,
                start_sec=new_start,
                end_sec=max(new_start, new_end),
                confidence=w.confidence,
                coordinate=to_coord
            )
        )
    return shifted


@dataclass(frozen=True)
class LiveASRAuthorization:
    consent_granted: bool
    provider_allowed: bool
    budget_reserved: bool
    budget_remaining: int
    reason: Optional[str] = None

    @property
    def authorized(self) -> bool:
        return bool(self.consent_granted and self.provider_allowed and self.budget_reserved)

    def __post_init__(self):
        if self.budget_remaining < 0:
            raise ValueError(f"budget_remaining cannot be negative: {self.budget_remaining}")

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["authorized"] = self.authorized
        return d


@dataclass(frozen=True)
class AudioQualityReport:
    is_valid: bool
    duration_sec: float
    sample_rate_hz: int
    channels: int
    peak_ratio: float
    rms_dbfs: float
    issues: List[str] = field(default_factory=list)
    quality_status: str = "PASS"  # PASS, WARN, REJECT
    global_clipping_ratio: float = 0.0
    max_local_clipping_ratio: float = 0.0
    speech_ratio: float = 1.0
    silence_ratio: float = 0.0
    noise_floor_dbfs: float = -60.0
    estimated_snr_db: Optional[float] = None
    snr_method: str = "frame_energy_percentile_v1"
    snr_estimator_revision: str = "1.0"
    dc_offset: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ASRSegmentEvidence:
    id: int
    start_sec: float
    end_sec: float
    text: str
    seek: int = 0
    avg_logprob: Optional[float] = None
    no_speech_prob: Optional[float] = None
    compression_ratio: Optional[float] = None
    temperature: Optional[float] = None

    def __post_init__(self):
        if not isinstance(self.id, int):
            raise ValueError(f"id must be an int, got {type(self.id)}")
        if not isinstance(self.start_sec, (int, float)) or not math.isfinite(self.start_sec):
            raise ValueError(f"start_sec must be a finite number, got {self.start_sec}")
        if not isinstance(self.end_sec, (int, float)) or not math.isfinite(self.end_sec):
            raise ValueError(f"end_sec must be a finite number, got {self.end_sec}")
        if self.start_sec < 0.0:
            raise ValueError(f"start_sec must be >= 0.0, got {self.start_sec}")
        if self.end_sec < self.start_sec:
            raise ValueError(f"end_sec ({self.end_sec}) cannot be less than start_sec ({self.start_sec})")
        if not isinstance(self.text, str):
            raise ValueError(f"text must be a string, got {type(self.text)}")
        if self.avg_logprob is not None:
            if not isinstance(self.avg_logprob, (int, float)) or not math.isfinite(self.avg_logprob):
                raise ValueError(f"avg_logprob must be a finite number, got {self.avg_logprob}")
        if self.no_speech_prob is not None:
            if not isinstance(self.no_speech_prob, (int, float)) or not math.isfinite(self.no_speech_prob):
                raise ValueError(f"no_speech_prob must be a finite number, got {self.no_speech_prob}")
            if not (0.0 <= self.no_speech_prob <= 1.0):
                raise ValueError(f"no_speech_prob must be in [0.0, 1.0], got {self.no_speech_prob}")
        if self.compression_ratio is not None:
            if not isinstance(self.compression_ratio, (int, float)) or not math.isfinite(self.compression_ratio):
                raise ValueError(f"compression_ratio must be a finite number, got {self.compression_ratio}")
            if self.compression_ratio < 0.0:
                raise ValueError(f"compression_ratio must be non-negative, got {self.compression_ratio}")
        if self.temperature is not None:
            if not isinstance(self.temperature, (int, float)) or not math.isfinite(self.temperature):
                raise ValueError(f"temperature must be a finite number, got {self.temperature}")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ParsedASRWords:
    words: List[CVDWordSpan]
    coordinate: TimestampCoordinate = TimestampCoordinate.UTTERANCE_GLOBAL

    def __len__(self) -> int:
        return len(self.words)

    def __iter__(self):
        return iter(self.words)

    def __getitem__(self, item):
        return self.words[item]

    def __bool__(self) -> bool:
        return bool(self.words)

    def to_list(self) -> List[Dict[str, Any]]:
        return [w.to_dict() for w in self.words]


@dataclass(frozen=True)
class AudioProvenance:
    source_sha256: str
    canonical_sha256: str
    source_format: str
    canonical_format: str
    source_sample_rate: int
    canonical_sample_rate: int
    source_channels: int
    canonical_channels: int
    processor_revision: str
    processing_steps: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CVDWordSpan:
    word: str
    start_sec: float
    end_sec: float
    confidence: Optional[float] = None
    coordinate: TimestampCoordinate = TimestampCoordinate.UTTERANCE_GLOBAL

    def __post_init__(self):
        if not isinstance(self.word, str):
            raise ValueError(f"word must be a string, got {type(self.word)}")
        if not isinstance(self.start_sec, (int, float)) or math.isnan(self.start_sec) or math.isinf(self.start_sec):
            raise ValueError(f"start_sec must be a finite number, got {self.start_sec}")
        if not isinstance(self.end_sec, (int, float)) or math.isnan(self.end_sec) or math.isinf(self.end_sec):
            raise ValueError(f"end_sec must be a finite number, got {self.end_sec}")
        if self.start_sec < 0:
            raise ValueError(f"start_sec must be >= 0, got {self.start_sec}")
        if self.end_sec < self.start_sec:
            raise ValueError(f"end_sec ({self.end_sec}) cannot be less than start_sec ({self.start_sec})")
        if self.confidence is not None:
            if not isinstance(self.confidence, (int, float)) or math.isnan(self.confidence) or math.isinf(self.confidence):
                raise ValueError(f"confidence must be a finite number, got {self.confidence}")
            if not (0.0 <= self.confidence <= 1.0):
                raise ValueError(f"confidence must be in [0.0, 1.0], got {self.confidence}")

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["coordinate"] = self.coordinate.value
        return d


@dataclass(frozen=True)
class UncertaintySpan:
    span_id: str
    token_index: int
    baseline_text: str
    start_sec: float
    end_sec: float
    uncertainty_type: UncertaintyType
    confusion_set: List[str] = field(default_factory=list)
    confidence: Optional[float] = None
    is_repeated: bool = False

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["uncertainty_type"] = self.uncertainty_type.value
        d.pop("is_repeated", None)
        return d


@dataclass(frozen=True)
class Candidate:
    candidate_text: str
    source: CandidateSource
    confidence: Optional[float] = None
    context_alignment_score: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["source"] = self.source.value
        return d


@dataclass(frozen=True)
class Decision:
    span_id: str
    token_index: int
    status: DecisionStatus
    selected_text: str
    confidence_delta: Optional[float]
    rationale: str
    timing_status: TimingStatus
    protected_guard_triggered: bool = False
    candidates: List[Candidate] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "span_id": self.span_id,
            "token_index": self.token_index,
            "status": self.status.value,
            "selected_text": self.selected_text,
            "confidence_delta": self.confidence_delta,
            "rationale": self.rationale,
            "timing_status": self.timing_status.value,
            "protected_guard_triggered": self.protected_guard_triggered,
            "candidates": [c.to_dict() for c in self.candidates]
        }


@dataclass
class CVDInput:
    utterance_id: str
    audio_path: str
    language: str = "auto"
    prompt_context: Optional[str] = None
    glossary: List[str] = field(default_factory=list)
    temperature: float = 0.0
    tenant_id: Optional[str] = None
    asset_hash: Optional[str] = None
    policy_revision: str = "1.0.0"
    model_revision: str = "whisper-large-v3-turbo"
    is_shadow: Optional[bool] = None
    session_budget_calls: Optional[int] = None


@dataclass
class CVDResult:
    utterance_id: str
    pipeline_status: PipelineStatus
    quality_report: AudioQualityReport
    baseline_transcript: str
    resolved_transcript: str
    spans_evaluated: int
    decisions: List[Decision] = field(default_factory=list)
    degradation_reason: Optional[str] = None
    simulation: bool = False
    is_shadow: bool = True
    tenant_id: Optional[str] = None
    asset_hash: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "utterance_id": self.utterance_id,
            "tenant_id": self.tenant_id,
            "asset_hash": self.asset_hash,
            "pipeline_status": self.pipeline_status.value,
            "simulation": self.simulation,
            "is_shadow": self.is_shadow,
            "quality_report": self.quality_report.to_dict(),
            "baseline_transcript": self.baseline_transcript,
            "resolved_transcript": self.resolved_transcript,
            "spans_evaluated": self.spans_evaluated,
            "decisions": [d.to_dict() for d in self.decisions],
            "degradation_reason": self.degradation_reason,
        }