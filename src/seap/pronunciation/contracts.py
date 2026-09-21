"""Data contracts and schemas for SEAP-PRONUNCIATION-V0B.

Strictly follows ASTRA_SEAP_PRONUNCIATION_V0_AUDIT_AND_V0B_ASSIGNMENT_20260921.md:
- Deterministic, versioned schemas
- Explicit separation between SEGMENTAL_PHONES and TONE
- Tone is PRESERVED_NOT_SCORED (suprasegmental, not mapped to blank)
- Append-only evidence representation
- Explicit verification_status = "UNVERIFIED"
- No fabricated timestamps or probabilities
- Provenance and audio store reference tracking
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


class InvalidProvenanceError(PronunciationError):
    """Raised when audio provenance verification fails (hash mismatch, forged hash, missing refs)."""
    def __init__(self, message: str = "Audio provenance validation failed", code: str = "PROVENANCE_VALIDATION_FAILED"):
        super().__init__(message)
        self.code = code


@dataclass
class SyllableStructure:
    """Detailed phonological representation of a single Vietnamese syllable."""
    initial: Optional[str]
    nucleus: str
    coda: Optional[str]
    tone: str  # ngang, huyen, hoi, nga, sac, nang
    segmental_phones: List[str]
    tone_status: str = "PRESERVED_NOT_SCORED"

    @property
    def phones(self) -> List[str]:
        return self.segmental_phones

    def to_dict(self) -> Dict[str, Any]:
        return {
            "initial": self.initial,
            "nucleus": self.nucleus,
            "coda": self.coda,
            "tone": self.tone,
            "tone_status": self.tone_status,
            "segmental_phones": list(self.segmental_phones),
        }


@dataclass
class CanonicalWord:
    """Canonical representation of an orthographic word/token in reference text."""
    def __init__(
        self,
        word_index: int,
        reference_word: str,
        syllables: Optional[List[SyllableStructure]] = None,
        segmental_phones: Optional[List[str]] = None,
        canonical_phones: Optional[List[str]] = None,
        tone: str = "",
        tone_status: str = "PRESERVED_NOT_SCORED",
        status: str = "SUPPORTED",
        pronunciation_profile_id: str = "vi_reference_v0",
        g2p_version: str = "seap-vi-g2p-v0b",
    ):
        self.word_index = word_index
        self.reference_word = reference_word
        self.syllables = syllables if syllables is not None else []
        self.segmental_phones = list(segmental_phones) if segmental_phones is not None else (list(canonical_phones) if canonical_phones is not None else [])
        self.tone = tone
        self.tone_status = tone_status
        self.status = status
        self.pronunciation_profile_id = pronunciation_profile_id
        self.g2p_version = g2p_version

    @property
    def canonical_phones(self) -> List[str]:
        return self.segmental_phones

    @canonical_phones.setter
    def canonical_phones(self, val: List[str]):
        self.segmental_phones = val

    def to_dict(self) -> Dict[str, Any]:
        return {
            "word_index": self.word_index,
            "reference_word": self.reference_word,
            "syllables": [s.to_dict() for s in self.syllables],
            "segmental_phones": list(self.segmental_phones),
            "canonical_phones": list(self.segmental_phones),
            "tone": self.tone,
            "tone_status": self.tone_status,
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
    token_id: Optional[int] = None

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
        if self.token_id is not None:
            d["token_id"] = self.token_id
        return d


# Alias for backward compatibility
PhonemeToken = AlignedPhone


class AlignedWord:
    """Word-level alignment evidence aggregated from aligned phone sequence."""
    def __init__(
        self,
        word_index: int,
        reference_word: str,
        segmental_phones: Optional[List[str]] = None,
        canonical_phones: Optional[List[str]] = None,
        start_sec: Optional[float] = None,
        end_sec: Optional[float] = None,
        alignment_status: str = AlignmentStatus.ALIGNED.value,
        word_score_raw: Optional[float] = None,
        decision: str = PronunciationDecision.NO_FLAG.value,
        verification_status: str = VerificationStatus.UNVERIFIED.value,
        tone: str = "",
        tone_status: str = "PRESERVED_NOT_SCORED",
        phones: Optional[List[AlignedPhone]] = None,
    ):
        self.word_index = word_index
        self.reference_word = reference_word
        self.segmental_phones = list(segmental_phones) if segmental_phones is not None else (list(canonical_phones) if canonical_phones is not None else [])
        self.start_sec = start_sec
        self.end_sec = end_sec
        self.alignment_status = alignment_status
        self.word_score_raw = word_score_raw
        self.decision = decision
        self.verification_status = verification_status
        self.tone = tone
        self.tone_status = tone_status
        self.phones = list(phones) if phones is not None else []

    @property
    def canonical_phones(self) -> List[str]:
        return self.segmental_phones

    @canonical_phones.setter
    def canonical_phones(self, val: List[str]):
        self.segmental_phones = val

    def to_dict(self) -> Dict[str, Any]:
        return {
            "word_index": self.word_index,
            "reference_word": self.reference_word,
            "segmental_phones": list(self.segmental_phones),
            "canonical_phones": list(self.segmental_phones),
            "start_sec": round(self.start_sec, 3) if self.start_sec is not None else None,
            "end_sec": round(self.end_sec, 3) if self.end_sec is not None else None,
            "alignment_status": self.alignment_status,
            "word_score_raw": round(self.word_score_raw, 4) if self.word_score_raw is not None else None,
            "decision": self.decision,
            "verification_status": self.verification_status,
            "tone": self.tone,
            "tone_status": self.tone_status,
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


@dataclass(frozen=True)
class CanonicalizationProvenance:
    """Immutable audio canonicalization provenance contract established by upstream ASR / audio layer.
    
    Security Invariant (RUN-003B P1):
    provenance_state defaults strictly to 'UNVERIFIED'. The pronunciation service does not
    treat this field as an authority signal; authenticity must be verified against on-disk
    artifacts and authoritative run records.
    """
    source_sha256: str
    canonical_sha256: str
    source_store_ref: str
    canonical_store_ref: str
    conversion_applied: bool
    canonicalization_run_id: Optional[str] = None
    provenance_state: str = "UNVERIFIED"

    def __post_init__(self):
        if not isinstance(self.source_sha256, str) or not isinstance(self.canonical_sha256, str):
            raise TypeError("source_sha256 and canonical_sha256 must be string hex digests")
        if not isinstance(self.source_store_ref, str) or not isinstance(self.canonical_store_ref, str):
            raise TypeError("source_store_ref and canonical_store_ref must be strings")
        if not isinstance(self.conversion_applied, bool):
            raise TypeError("conversion_applied must be a boolean")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_sha256": self.source_sha256,
            "canonical_sha256": self.canonical_sha256,
            "source_store_ref": self.source_store_ref,
            "canonical_store_ref": self.canonical_store_ref,
            "conversion_applied": self.conversion_applied,
            "canonicalization_run_id": self.canonicalization_run_id,
            "provenance_state": self.provenance_state,
        }


@dataclass
class PronunciationAnalysisResult:
    """Full top-level append-only evidence contract for SEAP-PRONUNCIATION-V0B."""
    pronunciation_analysis_id: str
    created_at_utc: str
    audio: Dict[str, Optional[str]]
    reference: Dict[str, Any]
    acoustic_model: Dict[str, Any]
    alignment: Dict[str, Any]
    scoring: Dict[str, Any]
    words: List[AlignedWord]
    summary: Dict[str, Any] = field(default_factory=dict)
    source_audio_store_ref: Optional[str] = None
    canonical_audio_store_ref: Optional[str] = None
    source_audio_sha256: Optional[str] = None
    canonical_audio_sha256: Optional[str] = None
    audio_sha256: Optional[str] = None
    canonicalization_run_id: Optional[str] = None
    provenance_status: str = "VERIFIED"
    execution_mode: str = "REAL_ACOUSTIC"
    is_simulated: bool = False
    conversion_applied: bool = False

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "pronunciation_analysis_id": self.pronunciation_analysis_id,
            "created_at_utc": self.created_at_utc,
            "audio": dict(self.audio),
            "reference": dict(self.reference),
            "acoustic_model": dict(self.acoustic_model),
            "alignment": dict(self.alignment),
            "scoring": dict(self.scoring),
            "words": [w.to_dict() for w in self.words],
            "summary": dict(self.summary),
            "provenance_status": self.provenance_status,
            "execution_mode": self.execution_mode,
            "is_simulated": self.is_simulated,
            "conversion_applied": self.conversion_applied,
        }
        if self.source_audio_store_ref is not None:
            d["source_audio_store_ref"] = self.source_audio_store_ref
        if self.canonical_audio_store_ref is not None:
            d["canonical_audio_store_ref"] = self.canonical_audio_store_ref
        if self.source_audio_sha256 is not None:
            d["source_audio_sha256"] = self.source_audio_sha256
        if self.canonical_audio_sha256 is not None:
            d["canonical_audio_sha256"] = self.canonical_audio_sha256
        if self.audio_sha256 is not None:
            d["audio_sha256"] = self.audio_sha256
        if self.canonicalization_run_id is not None:
            d["canonicalization_run_id"] = self.canonicalization_run_id
        return d
