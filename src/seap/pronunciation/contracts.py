"""Data contracts and schemas for SEAP-PRONUNCIATION-V0.

Strictly follows ASTRA_ANTI_SEAP_PRONUNCIATION_V0_ASSIGNMENT_20260921.md:
- Deterministic, versioned schemas
- Append-only evidence representation
- Explicit verification_status = "UNVERIFIED"
- No fabricated timestamps or probabilities
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import List, Dict, Any, Optional, Union


class PronunciationDecision(str, Enum):
    NO_FLAG = "NO_FLAG"
    PRONUNCIATION_CANDIDATE = "PRONUNCIATION_CANDIDATE"
    UNCERTAIN = "UNCERTAIN"


class VerificationStatus(str, Enum):
    UNVERIFIED = "UNVERIFIED"


class AlignmentStatus(str, Enum):
    ALIGNED = "ALIGNED"
    UNRESOLVED = "UNRESOLVED"


class OperatingMode(str, Enum):
    READ_ALOUD = "READ_ALOUD"
    FREE_SPEECH = "FREE_SPEECH"


# Canonical Pronunciation Exceptions
class PronunciationError(Exception):
    """Base exception for SEAP Pronunciation subsystem."""
    pass


class PronunciationModelUnavailableError(PronunciationError):
    """Raised when pretrained acoustic model is absent or cannot be loaded."""
    def __init__(self, message: str = "Acoustic model is unavailable or weights missing", code: str = "PRONUNCIATION_MODEL_UNAVAILABLE"):
        super().__init__(message)
        self.code = code


class UnsupportedAcousticTokenError(PronunciationError):
    """Raised when an acoustic model token inventory is incompatible."""
    pass


class G2PTokenNotRepresentableError(PronunciationError):
    """Raised when a canonical phone token cannot be mapped to acoustic model inventory."""
    pass


class ForcedAlignmentImpossibleError(PronunciationError):
    """Raised when forced alignment cannot be performed or reaches impossible state."""
    pass


class InvalidCanonicalAudioError(PronunciationError):
    """Raised when audio fails strict canonical validation (e.g. wrong rate/channels)."""
    pass


@dataclass
class SyllableStructure:
    """Detailed phonological representation of a single Vietnamese syllable."""
    initial: Optional[str]
    nucleus: str
    coda: Optional[str]
    tone: str  # ngang, huyen, hoi, nga, sac, nang
    phones: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "initial": self.initial,
            "nucleus": self.nucleus,
            "coda": self.coda,
            "tone": self.tone,
            "phones": list(self.phones),
        }


@dataclass
class CanonicalWord:
    """Canonical representation of an orthographic word/token in the reference text."""
    word_index: int
    reference_word: str
    syllables: List[SyllableStructure]
    canonical_phones: List[str]
    status: str = "SUPPORTED"  # SUPPORTED or UNSUPPORTED
    pronunciation_profile_id: str = "vi_reference_v0"
    g2p_version: str = "seap-vi-g2p-v0"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "word_index": self.word_index,
            "reference_word": self.reference_word,
            "syllables": [s.to_dict() for s in self.syllables],
            "canonical_phones": list(self.canonical_phones),
            "status": self.status,
            "pronunciation_profile_id": self.pronunciation_profile_id,
            "g2p_version": self.g2p_version,
        }


@dataclass
class AlignedPhone:
    """Aligned acoustic unit with frame timing and alignment score."""
    phone: str
    start_sec: Optional[float]
    end_sec: Optional[float]
    alignment_score: Optional[float] = None
    alignment_granularity: str = "PHONE"
    phone_score_raw: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "phone": self.phone,
            "start_sec": round(self.start_sec, 3) if self.start_sec is not None else None,
            "end_sec": round(self.end_sec, 3) if self.end_sec is not None else None,
            "alignment_score": round(self.alignment_score, 4) if self.alignment_score is not None else None,
            "alignment_granularity": self.alignment_granularity,
        }
        if self.phone_score_raw is not None:
            d["phone_score_raw"] = round(self.phone_score_raw, 4)
        return d


# Alias for compatibility
PhonemeToken = AlignedPhone


@dataclass
class AlignedWord:
    """Word-level alignment evidence aggregated from aligned phone sequence."""
    word_index: int
    reference_word: str
    canonical_phones: List[str]
    start_sec: Optional[float]
    end_sec: Optional[float]
    alignment_status: str  # ALIGNED or UNRESOLVED
    word_score_raw: Optional[float] = None
    decision: str = PronunciationDecision.NO_FLAG.value
    verification_status: str = VerificationStatus.UNVERIFIED.value
    phones: List[AlignedPhone] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "word_index": self.word_index,
            "reference_word": self.reference_word,
            "canonical_phones": list(self.canonical_phones),
            "start_sec": round(self.start_sec, 3) if self.start_sec is not None else None,
            "end_sec": round(self.end_sec, 3) if self.end_sec is not None else None,
            "alignment_status": self.alignment_status,
            "word_score_raw": round(self.word_score_raw, 4) if self.word_score_raw is not None else None,
            "decision": self.decision,
            "verification_status": self.verification_status,
            "phones": [p.to_dict() for p in self.phones],
        }


@dataclass
class AcousticEmissionResult:
    """Acoustic model frame-level emission representation."""
    model_id: str
    model_revision: str
    model_source: str
    sample_rate: int
    frame_stride_ms: float
    token_inventory: List[str]
    emissions: Any  # 2D array [num_frames, vocab_size] of log probabilities
    duration_sec: float

    def to_provenance_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "model_revision": self.model_revision,
            "model_source": self.model_source,
            "sample_rate": self.sample_rate,
            "frame_stride_ms": self.frame_stride_ms,
            "num_frames": len(self.emissions) if hasattr(self.emissions, "__len__") else 0,
            "vocab_size": len(self.token_inventory),
            "duration_sec": round(self.duration_sec, 3),
        }


@dataclass
class PronunciationAnalysisResult:
    """Full top-level append-only evidence contract for SEAP-PRONUNCIATION-V0."""
    pronunciation_analysis_id: str
    created_at_utc: str
    audio: Dict[str, Optional[str]]
    reference: Dict[str, Any]
    acoustic_model: Dict[str, Any]
    alignment: Dict[str, Any]
    scoring: Dict[str, Any]
    words: List[AlignedWord]
    summary: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pronunciation_analysis_id": self.pronunciation_analysis_id,
            "created_at_utc": self.created_at_utc,
            "audio": dict(self.audio),
            "reference": dict(self.reference),
            "acoustic_model": dict(self.acoustic_model),
            "alignment": dict(self.alignment),
            "scoring": dict(self.scoring),
            "words": [w.to_dict() for w in self.words],
            "summary": dict(self.summary),
        }
