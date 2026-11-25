"""Typed schemas and PII guards for SEAP Vietnamese scientific evaluation (QT-10.1 / QT-10.2)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import math
import re
from typing import Any, Iterable, Optional

MIN_OFFICIAL_CORPUS_SIZE = 15
MIN_DURATION_MS = 55_000
MAX_DURATION_MS = 300_000
STANDARD_TIER_MIN_MS = 120_000

ANONYMOUS_ID_RE = re.compile(r"^S\d{2,3}$")
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

ALLOWED_CRITERION_KEYS = frozenset({"CRIT-01", "CRIT-02"})
ALLOWED_RULE_CODES = frozenset(f"OBS-RULE-{idx:02d}" for idx in range(1, 9))
ALLOWED_EVIDENCE_TYPES = frozenset({"SPAN_DIRECT", "ABSENCE_OBSERVED"})
ALLOWED_LEVEL_NAMES = frozenset(
    {"EXCELLENT", "GOOD", "SATISFACTORY", "NEEDS_IMPROVEMENT"}
)

PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("student_id_10digit", re.compile(r"\b19710\d{5}\b")),
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("vn_phone_number", re.compile(r"(?<!\d)(?:\+84|0)(?:3|5|7|8|9)\d{8}(?!\d)")),
    ("raw_cntt_audio_filename", re.compile(r"CNTT\s*19[-_ ]?01.*\.mp3", re.IGNORECASE)),
)


class DurationTier(str, Enum):
    SHORT_1_2M = "short_1_2m"
    STANDARD_2_5M = "standard_2_5m"


class SnrTier(str, Enum):
    HIGH_SNR = "HIGH_SNR"
    MEDIUM_SNR = "MEDIUM_SNR"
    NOISY = "NOISY"


class CorpusSplit(str, Enum):
    CALIBRATION = "calibration"
    HELD_OUT = "held_out"


def classify_duration_tier(duration_ms: int) -> DurationTier:
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, int):
        raise ValueError("duration_ms must be an integer")
    if duration_ms < MIN_DURATION_MS or duration_ms > MAX_DURATION_MS:
        raise ValueError(
            f"duration_ms={duration_ms} out of accepted range [{MIN_DURATION_MS}, {MAX_DURATION_MS}]"
        )
    return (
        DurationTier.STANDARD_2_5M
        if duration_ms >= STANDARD_TIER_MIN_MS
        else DurationTier.SHORT_1_2M
    )


def classify_snr_tier(snr_db: float) -> SnrTier:
    if isinstance(snr_db, bool) or not isinstance(snr_db, (int, float)) or not math.isfinite(snr_db):
        raise ValueError("snr_db must be a finite float")
    if snr_db >= 20.0:
        return SnrTier.HIGH_SNR
    if snr_db >= 12.0:
        return SnrTier.MEDIUM_SNR
    return SnrTier.NOISY


def scan_text_for_pii(text: str) -> list[str]:
    """Return rule names for any PII patterns detected in text (never returns raw matched PII)."""
    if not isinstance(text, str) or not text:
        return []
    hits: list[str] = []
    for label, pattern in PII_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits


def _validate_sample_id(sample_id: str) -> None:
    if not isinstance(sample_id, str) or not ANONYMOUS_ID_RE.fullmatch(sample_id):
        raise ValueError(f"sample_id must match ^S\\d{{2,3}}$, got {sample_id!r}")


def _validate_sha256(name: str, value: str) -> None:
    if not isinstance(value, str) or not SHA256_HEX_RE.fullmatch(value):
        raise ValueError(f"{name} must be 64 lowercase hex characters")


@dataclass(frozen=True)
class CorpusSampleEntry:
    sample_id: str
    source_sha256: str
    canonical_sha256: str
    canonical_relpath: str
    duration_ms: int
    duration_tier: DurationTier
    estimated_snr_db: float
    snr_tier: SnrTier
    split: CorpusSplit
    consent_verified: bool = False
    consent_form_ref: Optional[str] = None

    def __post_init__(self) -> None:
        _validate_sample_id(self.sample_id)
        _validate_sha256("source_sha256", self.source_sha256)
        _validate_sha256("canonical_sha256", self.canonical_sha256)
        if not self.canonical_relpath or "\\" in self.canonical_relpath or ".." in self.canonical_relpath:
            raise ValueError("canonical_relpath must be a safe POSIX relative path")
        if scan_text_for_pii(self.canonical_relpath) or (
            self.consent_form_ref and scan_text_for_pii(self.consent_form_ref)
        ):
            raise ValueError("PII detected in corpus sample metadata")
        expected_tier = classify_duration_tier(self.duration_ms)
        if not isinstance(self.duration_tier, DurationTier):
            object.__setattr__(self, "duration_tier", DurationTier(self.duration_tier))
        if self.duration_tier != expected_tier:
            raise ValueError("duration_tier does not match duration_ms")
        if not isinstance(self.snr_tier, SnrTier):
            object.__setattr__(self, "snr_tier", SnrTier(self.snr_tier))
        if not isinstance(self.split, CorpusSplit):
            object.__setattr__(self, "split", CorpusSplit(self.split))
        if isinstance(self.estimated_snr_db, bool) or not math.isfinite(self.estimated_snr_db):
            raise ValueError("estimated_snr_db must be finite")
        if not isinstance(self.consent_verified, bool):
            raise ValueError("consent_verified must be a bool")

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["duration_tier"] = self.duration_tier.value
        data["snr_tier"] = self.snr_tier.value
        data["split"] = self.split.value
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CorpusSampleEntry":
        return cls(
            sample_id=raw["sample_id"],
            source_sha256=raw["source_sha256"],
            canonical_sha256=raw["canonical_sha256"],
            canonical_relpath=raw["canonical_relpath"],
            duration_ms=int(raw["duration_ms"]),
            duration_tier=DurationTier(raw["duration_tier"]),
            estimated_snr_db=float(raw["estimated_snr_db"]),
            snr_tier=SnrTier(raw["snr_tier"]),
            split=CorpusSplit(raw["split"]),
            consent_verified=bool(raw.get("consent_verified", False)),
            consent_form_ref=raw.get("consent_form_ref"),
        )


@dataclass(frozen=True)
class OutOfScopeControlEntry:
    control_id: str
    reason: str
    source_sha256: str
    duration_ms: int

    def __post_init__(self) -> None:
        if not self.control_id.strip() or not self.reason.strip():
            raise ValueError("control_id and reason must be non-empty")
        _validate_sha256("source_sha256", self.source_sha256)
        if isinstance(self.duration_ms, bool) or self.duration_ms <= 0:
            raise ValueError("duration_ms must be > 0")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "OutOfScopeControlEntry":
        return cls(
            control_id=raw["control_id"],
            reason=raw["reason"],
            source_sha256=raw["source_sha256"],
            duration_ms=int(raw["duration_ms"]),
        )


@dataclass(frozen=True)
class CorpusManifest:
    corpus_version: str
    created_at: str
    samples: tuple[CorpusSampleEntry, ...] = ()
    out_of_scope_controls: tuple[OutOfScopeControlEntry, ...] = ()

    def __post_init__(self) -> None:
        if not self.corpus_version.strip() or not self.created_at.strip():
            raise ValueError("corpus_version and created_at must be non-empty")
        seen_ids: set[str] = set()
        for entry in self.samples:
            if entry.sample_id in seen_ids:
                raise ValueError(f"Duplicate sample_id: {entry.sample_id}")
            seen_ids.add(entry.sample_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "corpus_version": self.corpus_version,
            "created_at": self.created_at,
            "samples": [item.to_dict() for item in self.samples],
            "out_of_scope_controls": [item.to_dict() for item in self.out_of_scope_controls],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CorpusManifest":
        return cls(
            corpus_version=raw["corpus_version"],
            created_at=raw["created_at"],
            samples=tuple(CorpusSampleEntry.from_dict(x) for x in raw.get("samples", ())),
            out_of_scope_controls=tuple(
                OutOfScopeControlEntry.from_dict(x) for x in raw.get("out_of_scope_controls", ())
            ),
        )


@dataclass(frozen=True)
class GoldWordSpan:
    word: str
    start_ms: int
    end_ms: int

    def __post_init__(self) -> None:
        if not isinstance(self.word, str) or not self.word.strip():
            raise ValueError("GoldWordSpan.word must be non-empty")
        if isinstance(self.start_ms, bool) or isinstance(self.end_ms, bool):
            raise ValueError("GoldWordSpan bounds must be integer ms")
        if self.start_ms < 0 or self.end_ms < self.start_ms:
            raise ValueError("GoldWordSpan bounds must satisfy 0 <= start_ms <= end_ms")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "GoldWordSpan":
        return cls(word=raw["word"], start_ms=int(raw["start_ms"]), end_ms=int(raw["end_ms"]))


@dataclass(frozen=True)
class GoldTranscriptDoc:
    sample_id: str
    language: str = "vi"
    annotator_a: str = ""
    annotator_b: str = ""
    adjudicated_by: str = ""
    human_verified: bool = False
    reference_text: str = ""
    technical_terms: tuple[str, ...] = ()
    words: tuple[GoldWordSpan, ...] = ()
    notes: str = ""

    def __post_init__(self) -> None:
        _validate_sample_id(self.sample_id)
        if self.language != "vi":
            raise ValueError("GoldTranscriptDoc.language must be 'vi'")
        if not isinstance(self.human_verified, bool):
            raise ValueError("human_verified must be bool")
        if not isinstance(self.technical_terms, tuple):
            object.__setattr__(self, "technical_terms", tuple(self.technical_terms))
        if not isinstance(self.words, tuple):
            object.__setattr__(self, "words", tuple(self.words))
        for field_val in (self.annotator_a, self.annotator_b, self.adjudicated_by, self.reference_text, self.notes):
            if scan_text_for_pii(field_val):
                raise ValueError("PII detected in GoldTranscriptDoc")

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_id": self.sample_id,
            "language": self.language,
            "annotator_a": self.annotator_a,
            "annotator_b": self.annotator_b,
            "adjudicated_by": self.adjudicated_by,
            "human_verified": self.human_verified,
            "reference_text": self.reference_text,
            "technical_terms": list(self.technical_terms),
            "words": [w.to_dict() for w in self.words],
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "GoldTranscriptDoc":
        return cls(
            sample_id=raw["sample_id"],
            language=raw.get("language", "vi"),
            annotator_a=raw.get("annotator_a", ""),
            annotator_b=raw.get("annotator_b", ""),
            adjudicated_by=raw.get("adjudicated_by", ""),
            human_verified=bool(raw.get("human_verified", False)),
            reference_text=raw.get("reference_text", ""),
            technical_terms=tuple(raw.get("technical_terms", ())),
            words=tuple(GoldWordSpan.from_dict(w) for w in raw.get("words", ())),
            notes=raw.get("notes", ""),
        )


@dataclass(frozen=True)
class GoldEvidenceSpan:
    evidence_type: str
    criterion_key: str
    rule_code: str
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    coverage_scope: Optional[str] = None
    snippet: str = ""

    def __post_init__(self) -> None:
        if self.evidence_type not in ALLOWED_EVIDENCE_TYPES:
            raise ValueError(f"Unsupported evidence_type: {self.evidence_type!r}")
        if self.criterion_key not in ALLOWED_CRITERION_KEYS:
            raise ValueError(f"Unsupported criterion_key: {self.criterion_key!r}")
        if self.rule_code not in ALLOWED_RULE_CODES:
            raise ValueError(f"Unsupported rule_code: {self.rule_code!r}")
        if self.evidence_type == "SPAN_DIRECT":
            if self.start_ms is None or self.end_ms is None:
                raise ValueError("SPAN_DIRECT gold evidence requires start_ms and end_ms")
            if self.start_ms < 0 or self.end_ms <= self.start_ms:
                raise ValueError("SPAN_DIRECT gold evidence requires 0 <= start_ms < end_ms")
        else:
            if self.start_ms is not None or self.end_ms is not None:
                raise ValueError("ABSENCE_OBSERVED gold evidence must have null start_ms/end_ms")
            if not self.coverage_scope or not self.coverage_scope.strip():
                raise ValueError("ABSENCE_OBSERVED gold evidence requires coverage_scope")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "GoldEvidenceSpan":
        return cls(
            evidence_type=raw["evidence_type"],
            criterion_key=raw["criterion_key"],
            rule_code=raw["rule_code"],
            start_ms=raw.get("start_ms"),
            end_ms=raw.get("end_ms"),
            coverage_scope=raw.get("coverage_scope"),
            snippet=raw.get("snippet", ""),
        )


@dataclass(frozen=True)
class GoldCriterionScore:
    criterion_key: str
    level_name: str
    instructor_score: float

    def __post_init__(self) -> None:
        if self.criterion_key not in ALLOWED_CRITERION_KEYS:
            raise ValueError(f"Unsupported criterion_key: {self.criterion_key!r}")
        if self.level_name not in ALLOWED_LEVEL_NAMES:
            raise ValueError(f"Unsupported level_name: {self.level_name!r}")
        if (
            isinstance(self.instructor_score, bool)
            or not math.isfinite(self.instructor_score)
            or not 0.0 <= self.instructor_score <= 10.0
        ):
            raise ValueError("instructor_score must be in [0.0, 10.0]")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "GoldCriterionScore":
        return cls(
            criterion_key=raw["criterion_key"],
            level_name=raw["level_name"],
            instructor_score=float(raw["instructor_score"]),
        )


@dataclass(frozen=True)
class GoldRubricLabelDoc:
    sample_id: str
    annotator_id: str = ""
    instructor_verified: bool = False
    gold_evidences: tuple[GoldEvidenceSpan, ...] = ()
    criterion_scores: dict[str, GoldCriterionScore] = field(default_factory=dict)
    manual_grading_sec: Optional[float] = None
    seap_assisted_grading_sec: Optional[float] = None

    def __post_init__(self) -> None:
        _validate_sample_id(self.sample_id)
        if scan_text_for_pii(self.annotator_id):
            raise ValueError("PII detected in GoldRubricLabelDoc")
        if not isinstance(self.gold_evidences, tuple):
            object.__setattr__(self, "gold_evidences", tuple(self.gold_evidences))
        for val in (self.manual_grading_sec, self.seap_assisted_grading_sec):
            if val is not None and (isinstance(val, bool) or not math.isfinite(val) or val <= 0):
                raise ValueError("Timing measurements must be positive finite seconds")

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_id": self.sample_id,
            "annotator_id": self.annotator_id,
            "instructor_verified": self.instructor_verified,
            "gold_evidences": [item.to_dict() for item in self.gold_evidences],
            "criterion_scores": {k: v.to_dict() for k, v in self.criterion_scores.items()},
            "manual_grading_sec": self.manual_grading_sec,
            "seap_assisted_grading_sec": self.seap_assisted_grading_sec,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "GoldRubricLabelDoc":
        scores = {
            k: GoldCriterionScore.from_dict(v)
            for k, v in raw.get("criterion_scores", {}).items()
        }
        return cls(
            sample_id=raw["sample_id"],
            annotator_id=raw.get("annotator_id", ""),
            instructor_verified=bool(raw.get("instructor_verified", False)),
            gold_evidences=tuple(
                GoldEvidenceSpan.from_dict(x) for x in raw.get("gold_evidences", ())
            ),
            criterion_scores=scores,
            manual_grading_sec=raw.get("manual_grading_sec"),
            seap_assisted_grading_sec=raw.get("seap_assisted_grading_sec"),
        )


def validate_manifest_no_pii(manifest: CorpusManifest, raw_json_text: Optional[str] = None) -> list[str]:
    issues: list[str] = []
    if raw_json_text:
        for hit in scan_text_for_pii(raw_json_text):
            issues.append(f"manifest_pii:{hit}")
    return issues


__all__ = [
    "ALLOWED_CRITERION_KEYS",
    "ALLOWED_EVIDENCE_TYPES",
    "ALLOWED_LEVEL_NAMES",
    "ALLOWED_RULE_CODES",
    "ANONYMOUS_ID_RE",
    "CorpusManifest",
    "CorpusSampleEntry",
    "CorpusSplit",
    "DurationTier",
    "GoldCriterionScore",
    "GoldEvidenceSpan",
    "GoldRubricLabelDoc",
    "GoldTranscriptDoc",
    "GoldWordSpan",
    "MAX_DURATION_MS",
    "MIN_DURATION_MS",
    "MIN_OFFICIAL_CORPUS_SIZE",
    "OutOfScopeControlEntry",
    "SHA256_HEX_RE",
    "STANDARD_TIER_MIN_MS",
    "SnrTier",
    "classify_duration_tier",
    "classify_snr_tier",
    "scan_text_for_pii",
    "validate_manifest_no_pii",
]
