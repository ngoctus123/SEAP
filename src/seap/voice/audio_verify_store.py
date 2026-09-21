"""SEAP Audio Evidence Protocol & Store (VERIFY00B).

Enforces:
1. Isolated, non-overwriting directory tree per test case (tests/evidence/audio_verify00/CASE-XXX).
2. Separate storage for provider-native raw responses and normalized SEAP ASR outputs.
3. Sanitization of secrets (API keys, Authorization tokens) with zero fabrication of missing fields.
4. Word-level probability presence auditing without synthesizing fake probabilities.
5. Storage of human verbatim transcripts with support for UNCERTAIN spans.
6. Scientific error classification: SPEAKER_ERROR, ASR_ERROR, BOTH_POSSIBLE, UNCERTAIN, NO_ERROR.
7. CVD advisory-only invariant during VERIFY00 (shadow mode strictly enforced, zero silent text replacement).
8. Paired BEFORE/AFTER comparison generation referencing exact run IDs.
"""

from __future__ import annotations

import os
import sys
import re
import math
import json
import difflib
import hashlib
import datetime
import subprocess
from enum import Enum
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple, Union

from seap.voice.contracts import (
    CVDResult,
    PipelineStatus,
    AudioQualityReport,
    AudioProvenance,
    CVDWordSpan,
    TimestampCoordinate
)
from seap.voice.groq_adapter import parse_words_from_groq, parse_segments_from_groq
from seap.audio.canonicalize import (
    canonicalize_audio,
    validate_canonical_wav,
    is_canonical_seap_wav
)

# Authoritative repository and evidence root directories
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DEFAULT_VERIFY00_DIR = REPO_ROOT / "tests" / "evidence" / "audio_verify00"
DEFAULT_EVIDENCE_STORE_DIR = REPO_ROOT / "demo_app" / "evidence_store"


class ScientificClassification(str, Enum):
    SPEAKER_ERROR = "SPEAKER_ERROR"
    ASR_ERROR = "ASR_ERROR"
    BOTH_POSSIBLE = "BOTH_POSSIBLE"
    UNCERTAIN = "UNCERTAIN"
    NO_ERROR = "NO_ERROR"


VALID_CLASSIFICATIONS = {e.value for e in ScientificClassification}


class FieldAttributionSource(str, Enum):
    MACHINE_EVIDENCE = "MACHINE_EVIDENCE"
    HUMAN_OBSERVATION = "HUMAN_OBSERVATION"
    UNKNOWN = "UNKNOWN"


VALID_ATTRIBUTION_SOURCES = {e.value for e in FieldAttributionSource}


def validate_uncertain_span(span: Dict[str, Any], audio_duration: Optional[float] = None) -> Dict[str, Any]:
    """Strictly validate a resolved uncertain span.
    
    Rules (P1-02):
    - status == 'UNCERTAIN'
    - start_sec >= 0
    - end_sec > start_sec
    - end_sec <= audio_duration (when authoritative duration is known)
    - human_note != empty
    - Reject bool, NaN, Infinity, negative, inverted, and malformed types.
    """
    if not isinstance(span, dict):
        raise TypeError(f"Uncertain span must be a dict, got {type(span).__name__}")

    status = span.get("status")
    if status != "UNCERTAIN":
        raise ValueError(f"Uncertain span status must be 'UNCERTAIN', got '{status}'")

    if "start_sec" not in span or "end_sec" not in span:
        raise ValueError("Resolved uncertain span requires both 'start_sec' and 'end_sec'")

    start_sec = span["start_sec"]
    end_sec = span["end_sec"]

    if isinstance(start_sec, bool) or isinstance(end_sec, bool):
        raise TypeError("start_sec and end_sec must be numeric, not bool")

    if not isinstance(start_sec, (int, float)) or not isinstance(end_sec, (int, float)):
        raise TypeError(f"start_sec and end_sec must be int or float, got {type(start_sec).__name__}, {type(end_sec).__name__}")

    if math.isnan(start_sec) or math.isinf(start_sec) or math.isnan(end_sec) or math.isinf(end_sec):
        raise ValueError("start_sec and end_sec cannot be NaN or Infinity")

    start_val = float(start_sec)
    end_val = float(end_sec)

    if start_val < 0.0:
        raise ValueError(f"start_sec cannot be negative: {start_val}")
    if end_val <= start_val:
        raise ValueError(f"end_sec ({end_val}) must be strictly greater than start_sec ({start_val})")

    if audio_duration is not None:
        if end_val > audio_duration:
            raise ValueError(f"end_sec ({end_val}) exceeds authoritative audio duration ({audio_duration})")

    note = span.get("human_note")
    if not note or not isinstance(note, str) or not note.strip():
        raise ValueError("human_note is required and cannot be empty")

    validated = dict(span)
    validated["start_sec"] = round(start_val, 3)
    validated["end_sec"] = round(end_val, 3)
    validated["human_note"] = note.strip()
    return validated


def get_git_metadata(repo_root: Optional[Path] = None) -> Tuple[str, bool]:
    """Retrieve authoritative current git HEAD commit SHA and dirty state.
    
    Falls back gracefully if git executable is unavailable or directory is not a repo.
    """
    cwd = str(repo_root or Path(__file__).resolve().parent.parent.parent.parent)
    try:
        head_res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True
        )
        git_head = head_res.stdout.strip()
        status_res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True
        )
        git_dirty = bool(status_res.stdout.strip())
        return git_head, git_dirty
    except Exception:
        return "UNKNOWN_GIT_HEAD", False


def sanitize_provider_response(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Deep copy and sanitize provider response.
    
    Strips authorization headers, bearer tokens, API keys, and credential patterns.
    Preserves verbatim structural keys: text, words, segments, avg_logprob, no_speech_prob.
    NEVER synthesizes or invents missing provider keys.
    """
    if not isinstance(raw, dict):
        return {}

    sanitized: Dict[str, Any] = {}
    sensitive_keys = {"authorization", "api_key", "bearer", "token", "password", "secret", "cookie"}

    for k, v in raw.items():
        k_lower = str(k).lower()
        if any(s in k_lower for s in sensitive_keys):
            sanitized[k] = "[REDACTED_SECRET]"
            continue

        if isinstance(v, dict):
            sanitized[k] = sanitize_provider_response(v)
        elif isinstance(v, list):
            new_list = []
            for item in v:
                if isinstance(item, dict):
                    new_list.append(sanitize_provider_response(item))
                else:
                    new_list.append(item)
            sanitized[k] = new_list
        else:
            sanitized[k] = v

    return sanitized


def audit_provider_probabilities(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Inspect provider payload for presence/absence of word and segment probability features.
    
    Does NOT synthesize any probability if omitted by the provider.
    """
    words = raw.get("words")
    segments = raw.get("segments") or []

    word_prob_present = False
    if isinstance(words, list) and len(words) > 0:
        for w in words:
            if isinstance(w, dict) and "probability" in w and w["probability"] is not None:
                word_prob_present = True
                break

    seg_logprob_present = False
    no_speech_present = False
    for s in segments:
        if isinstance(s, dict):
            if "avg_logprob" in s and s["avg_logprob"] is not None:
                seg_logprob_present = True
            if "no_speech_prob" in s and s["no_speech_prob"] is not None:
                no_speech_present = True

    return {
        "word_probability_present": word_prob_present,
        "segment_avg_logprob_present": seg_logprob_present,
        "no_speech_prob_present": no_speech_present,
        "raw_words_key_present": ("words" in raw and isinstance(raw["words"], list)),
        "segment_count": len(segments),
    }


def extract_numeric_revision(file_path: Union[str, Path], data: Optional[Dict[str, Any]] = None) -> int:
    """Extract numeric revision from data dict or filename pattern like *-r{N}.json.
    
    Guarantees:
    - If data has valid int-like 'revision', uses it.
    - Otherwise parses *-r(\\d+).json from filename.
    - Defaults to 1 (base revision) if unnumbered.
    """
    if data and isinstance(data, dict) and "revision" in data and data["revision"] is not None:
        try:
            return int(data["revision"])
        except (ValueError, TypeError):
            pass
    path_str = str(file_path)
    m = re.search(r"-r(\d+)\.json$", path_str, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return 1


def sort_artifacts_by_numeric_revision(artifacts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sort artifacts strictly by numeric revision so that R10 outranks R2."""
    return sorted(artifacts, key=lambda a: int(a.get("revision", 1)))


def select_latest_revision(artifacts: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Return the artifact with the maximum numeric revision."""
    if not artifacts:
        return None
    return max(artifacts, key=lambda a: int(a.get("revision", 1)))


class AudioVerifyStore:
    """Manager for SEAP VERIFY00 paired audio evidence directory structures."""

    def __init__(self, root_dir: Optional[Path] = None, evidence_store_dir: Optional[Path] = None):
        self.root_dir = Path(root_dir) if root_dir else DEFAULT_VERIFY00_DIR
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_store_dir = Path(evidence_store_dir) if evidence_store_dir else DEFAULT_EVIDENCE_STORE_DIR
        self.evidence_store_dir.mkdir(parents=True, exist_ok=True)

    def resolve_evidence_ref(self, ref: str) -> Path:
        """Resolve a store reference string to an absolute path on disk."""
        if not ref:
            raise ValueError("Evidence reference cannot be empty")
        r = ref.strip()
        if r.startswith("fixture://"):
            fn = r[len("fixture://"):].lstrip("/\\")
            cand = REPO_ROOT / "demo_app" / "static" / "fixtures" / fn
            if cand.exists():
                return cand
            cand2 = self.evidence_store_dir / fn
            if cand2.exists():
                return cand2
            return cand

        if r.startswith("store://"):
            sub = r[len("store://"):].lstrip("/\\")
            cand = self.evidence_store_dir / Path(sub).name
            if cand.exists():
                return cand
            cand2 = REPO_ROOT / sub
            if cand2.exists():
                return cand2
            return cand

        ref_path = Path(r)
        if ref_path.is_absolute():
            return ref_path

        # 1. Try relative to repo root (e.g. demo_app/evidence_store/<hash>.raw)
        repo_cand = REPO_ROOT / ref_path
        if repo_cand.exists():
            return repo_cand

        # 2. Try inside self.evidence_store_dir with basename
        ev_cand = self.evidence_store_dir / ref_path.name
        if ev_cand.exists():
            return ev_cand

        # 3. Default to repo root candidate
        return repo_cand

    def get_case_dir(self, case_id: str) -> Path:
        norm_id = case_id.strip().upper()
        if not norm_id.startswith("CASE-"):
            norm_id = f"CASE-{norm_id}"
        return self.root_dir / norm_id

    def init_case(
        self,
        case_id: str,
        intended_script: str,
        target_spans: Optional[List[str]] = None,
        speaker_group_id: str = "PILOT-A",
        consent_classification: str = "RESEARCH_INTERNAL",
        status: str = "ACTIVE",
        notes: str = ""
    ) -> Path:
        """Initialize case directory with manifest and script.
        
        Fail-Closed Invariant (UI-P1-06):
        Overwriting existing case metadata or intended script is strictly forbidden.
        Raises FileExistsError (yielding HTTP 409) if case already exists.
        """
        case_dir = self.get_case_dir(case_id)
        manifest_path = case_dir / "case_manifest.json"
        script_path = case_dir / "script.txt"

        if manifest_path.exists() or script_path.exists():
            raise FileExistsError(
                f"Case '{case_dir.name}' already exists. Overwriting historical manifest "
                f"or intended script is strictly forbidden. (CASE_ALREADY_EXISTS)"
            )

        case_dir.mkdir(parents=True, exist_ok=True)
        (case_dir / "before").mkdir(exist_ok=True)
        (case_dir / "feedback").mkdir(exist_ok=True)
        (case_dir / "after").mkdir(exist_ok=True)
        (case_dir / "comparison").mkdir(exist_ok=True)

        manifest = {
            "case_id": case_dir.name,
            "status": status,
            "intended_script": intended_script.strip(),
            "target_spans": target_spans or [],
            "speaker_group_id": speaker_group_id,
            "consent_classification": consent_classification,
            "created_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "notes": notes
        }

        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        script_path.write_text(intended_script.strip() + "\n", encoding="utf-8")

        return case_dir

    def store_phase_run(
        self,
        case_id: str,
        phase: str,
        audio_bytes: bytes,
        raw_provider_resp: Dict[str, Any],
        cvd_result: Optional[Union[CVDResult, Dict[str, Any]]] = None,
        qa_report: Optional[AudioQualityReport] = None,
        provenance: Optional[AudioProvenance] = None,
        provider_round_trip_ms: Optional[int] = None,
        model: str = "openai/whisper-large-v3-turbo",
        provider: str = "Groq Cloud LPU (Whisper Large-v3-Turbo)",
        filename: str = "audio.wav",
        evidence_store_ref: Optional[str] = None,
        source_audio_store_ref: Optional[str] = None,
        canonical_audio_store_ref: Optional[str] = None,
        canonical_audio_bytes: Optional[bytes] = None,
        adapter_calls: int = 0,
        is_simulated: bool = False,
        execution_mode: Optional[str] = None,
        force: bool = False
    ) -> Dict[str, Any]:
        """Store run artifacts for BEFORE or AFTER phase (or retake revision e.g. BEFORE-R2).
        
        Guarantees:
        - Strict append-only evidence: runs cannot be destructively overwritten.
        - Source audio provenance is strictly separated from canonical audio provenance.
        - CVD is advisory-only (is_shadow is strictly True, resolved_transcript == baseline_transcript).
        - Word probability absence is explicitly recorded, not synthesized.
        - Canonical playback audio (canonical_audio.wav) contains actual canonical WAV bytes.
        - Simulation metadata (is_simulated, execution_mode, adapter_calls=0) persisted in run.json.
        """
        norm_phase = phase.strip().upper()
        if not re.match(r"^(BEFORE|AFTER)(-R\d+)?$", norm_phase):
            raise ValueError(f"Phase must be 'BEFORE', 'AFTER', or retake revision like 'BEFORE-R2', got '{phase}'")

        case_dir = self.get_case_dir(case_id)
        if not case_dir.exists():
            raise FileNotFoundError(f"Case directory does not exist: {case_dir}")

        phase_dir = case_dir / norm_phase.lower()
        phase_dir.mkdir(parents=True, exist_ok=True)

        run_path = phase_dir / "run.json"
        if run_path.exists():
            raise FileExistsError(
                f"Phase '{norm_phase}' run artifact already exists for {case_dir.name}. "
                f"Evidence is strictly immutable and append-only. Destructive overwrite is forbidden; "
                f"use a retake revision identity (e.g. '{norm_phase}-R2') instead."
            )

        # Hashes & Provenance Separation (C-01, C-04)
        if not audio_bytes or len(audio_bytes) == 0:
            raise ValueError("audio_bytes is required and cannot be empty")
        source_audio_sha256 = hashlib.sha256(audio_bytes).hexdigest()

        # Authentic canonical bytes handling (C-04, C2-01, C2-02)
        if canonical_audio_bytes is not None:
            # Caller supplied explicit canonical bytes -> MUST validate strict SEAP canonical format
            validate_canonical_wav(canonical_audio_bytes)
            canonical_audio_sha256 = hashlib.sha256(canonical_audio_bytes).hexdigest()
        elif is_canonical_seap_wav(audio_bytes):
            # Source audio is ALREADY a valid SEAP canonical WAV (16kHz mono 16-bit PCM)
            canonical_audio_bytes = audio_bytes
            canonical_audio_sha256 = source_audio_sha256
        else:
            # Source audio is non-canonical (e.g. WebM/Opus, 44.1kHz WAV, stereo WAV, 24-bit WAV)
            # Perform canonicalization to produce authentic 16kHz mono 16-bit PCM WAV
            canon_res = canonicalize_audio(audio_bytes, filename=filename)
            if canon_res.success and canon_res.canonical_bytes and is_canonical_seap_wav(canon_res.canonical_bytes):
                canonical_audio_bytes = canon_res.canonical_bytes
                canonical_audio_sha256 = hashlib.sha256(canonical_audio_bytes).hexdigest()
            else:
                raise ValueError(
                    f"Audio input ('{filename}') is not canonical SEAP WAV and could not be canonicalized. "
                    "Refusing dangerous fallback of relabeling arbitrary source bytes as canonical."
                )

        # Strategy A - Global Content-Addressed Store persistence & validation (C-01, C-03)
        # 1. Source ref & artifact
        if source_audio_store_ref:
            src_disk_path = self.resolve_evidence_ref(source_audio_store_ref)
            if not src_disk_path.exists():
                raise FileNotFoundError(f"Supplied source_audio_store_ref does not exist: {source_audio_store_ref} (checked: {src_disk_path})")
            actual_src_sha = hashlib.sha256(src_disk_path.read_bytes()).hexdigest()
            if actual_src_sha != source_audio_sha256:
                raise ValueError(f"Supplied source_audio_store_ref hash mismatch: expected {source_audio_sha256}, got {actual_src_sha}")
            resolved_source_ref = source_audio_store_ref
        else:
            resolved_source_ref = f"demo_app/evidence_store/{source_audio_sha256}.raw"
            src_disk_path = self.evidence_store_dir / f"{source_audio_sha256}.raw"
            if not src_disk_path.exists():
                src_disk_path.write_bytes(audio_bytes)
            if not src_disk_path.exists() or hashlib.sha256(src_disk_path.read_bytes()).hexdigest() != source_audio_sha256:
                raise RuntimeError(f"Failed to persist or verify source audio artifact at {src_disk_path}")

        # 2. Canonical ref & artifact
        if canonical_audio_store_ref:
            can_disk_path = self.resolve_evidence_ref(canonical_audio_store_ref)
            if not can_disk_path.exists():
                raise FileNotFoundError(f"Supplied canonical_audio_store_ref does not exist: {canonical_audio_store_ref} (checked: {can_disk_path})")
            actual_can_sha = hashlib.sha256(can_disk_path.read_bytes()).hexdigest()
            if actual_can_sha != canonical_audio_sha256:
                raise ValueError(f"Supplied canonical_audio_store_ref hash mismatch: expected {canonical_audio_sha256}, got {actual_can_sha}")
            resolved_canon_ref = canonical_audio_store_ref
        else:
            resolved_canon_ref = f"demo_app/evidence_store/{canonical_audio_sha256}.raw"
            can_disk_path = self.evidence_store_dir / f"{canonical_audio_sha256}.raw"
            if not can_disk_path.exists():
                can_disk_path.write_bytes(canonical_audio_bytes)
            if not can_disk_path.exists() or hashlib.sha256(can_disk_path.read_bytes()).hexdigest() != canonical_audio_sha256:
                raise RuntimeError(f"Failed to persist or verify canonical audio artifact at {can_disk_path}")

        # 3. Contract: evidence_store_ref == canonical_audio_store_ref (C-02, C2-03)
        if evidence_store_ref is not None and evidence_store_ref != resolved_canon_ref:
            raise ValueError(
                f"Strict contract violation: evidence_store_ref ('{evidence_store_ref}') must strictly equal "
                f"canonical_audio_store_ref ('{resolved_canon_ref}'). Divergent references are forbidden, "
                f"even if pointing to identical content."
            )
        resolved_evidence_ref = resolved_canon_ref

        # Phase audio files written BEFORE run.json (C-01, C-04)
        canon_audio_file = phase_dir / "canonical_audio.wav"
        canon_audio_file.write_bytes(canonical_audio_bytes)

        # Legacy audio.wav copy for backwards compatibility
        audio_file = phase_dir / "audio.wav"
        audio_file.write_bytes(canonical_audio_bytes)

        # Source audio recording with truthful extension
        src_ext = Path(filename).suffix.lower() if filename and Path(filename).suffix else ".raw"
        source_file = phase_dir / f"source_audio{src_ext}"
        source_file.write_bytes(audio_bytes)

        # Invariant Pre-check before persisting run.json (C-01, C-03)
        if not src_disk_path.exists() or hashlib.sha256(src_disk_path.read_bytes()).hexdigest() != source_audio_sha256:
            raise RuntimeError("Pre-persistence invariant failed: source artifact invalid or missing")
        if not can_disk_path.exists() or hashlib.sha256(can_disk_path.read_bytes()).hexdigest() != canonical_audio_sha256:
            raise RuntimeError("Pre-persistence invariant failed: canonical artifact invalid or missing")
        if not canon_audio_file.exists() or not canon_audio_file.read_bytes().startswith(b"RIFF") or hashlib.sha256(canon_audio_file.read_bytes()).hexdigest() != canonical_audio_sha256:
            raise RuntimeError("Pre-persistence invariant failed: canonical_audio.wav invalid or hash mismatch")

        # Git metadata
        git_head, git_dirty = get_git_metadata()

        # Audit provider probability features
        prob_audit = audit_provider_probabilities(raw_provider_resp)

        # Parse normalized representations
        text = raw_provider_resp.get("text", "").strip()
        segments_parsed = parse_segments_from_groq(raw_provider_resp)
        words_parsed = parse_words_from_groq(raw_provider_resp, TimestampCoordinate.UTTERANCE_GLOBAL)
        duration_sec = raw_provider_resp.get("duration", 0.0)
        if not duration_sec and segments_parsed:
            duration_sec = segments_parsed[-1].end_sec

        run_id = f"RUN-{case_dir.name}-{norm_phase}-{int(datetime.datetime.now(datetime.timezone.utc).timestamp())}"
        exec_mode = execution_mode or ("SIMULATION_FIXTURE" if is_simulated else "LIVE_PROVIDER")

        run_data = {
            "run_id": run_id,
            "case_id": case_dir.name,
            "phase": norm_phase,
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "git_head": git_head,
            "git_dirty": git_dirty,
            "is_simulated": is_simulated,
            "execution_mode": exec_mode,
            "source_audio_sha256": source_audio_sha256,
            "source_audio_store_ref": resolved_source_ref,
            "canonical_audio_sha256": canonical_audio_sha256,
            "canonical_audio_store_ref": resolved_canon_ref,
            "audio_sha256": canonical_audio_sha256,
            "duration_sec": round(float(duration_sec), 2),
            "audio_qa_status": qa_report.quality_status if qa_report else "UNKNOWN",
            "audio_qa_issues": qa_report.issues if qa_report else [],
            "model": model,
            "provider": provider,
            "provider_round_trip_ms": provider_round_trip_ms,
            "response_format": "verbose_json",
            "timestamp_granularities_requested": ["segment", "word"],
            "language": raw_provider_resp.get("language", "en"),
            "prompt_present": bool(raw_provider_resp.get("prompt")),
            "segment_count": prob_audit["segment_count"],
            "word_count": len(words_parsed) if words_parsed else len(text.split()),
            "word_probability_present": prob_audit["word_probability_present"],
            "segment_avg_logprob_present": prob_audit["segment_avg_logprob_present"],
            "no_speech_prob_present": prob_audit["no_speech_prob_present"],
            "adapter_calls": adapter_calls,
            "success": True,
            "evidence_store_ref": resolved_evidence_ref
        }

        # 1. Write run.json ONLY after all invariants pass
        run_path.write_text(json.dumps(run_data, indent=2, ensure_ascii=False), encoding="utf-8")

        # 2. Write provider_raw_sanitized.json
        sanitized_raw = sanitize_provider_response(raw_provider_resp)
        raw_path = phase_dir / "provider_raw_sanitized.json"
        raw_path.write_text(json.dumps(sanitized_raw, indent=2, ensure_ascii=False), encoding="utf-8")

        # 3. Write normalized_asr.json
        normalized_data = {
            "run_id": run_id,
            "case_id": case_dir.name,
            "phase": norm_phase,
            "text": text,
            "duration_sec": duration_sec,
            "word_count": len(words_parsed) if words_parsed else len(text.split()),
            "segments": [s.to_dict() for s in segments_parsed],
            "words": [w.to_dict() for w in words_parsed],
            "provenance": provenance.to_dict() if provenance else None
        }
        norm_path = phase_dir / "normalized_asr.json"
        norm_path.write_text(json.dumps(normalized_data, indent=2, ensure_ascii=False), encoding="utf-8")

        # 4. Write cvd_result.json (ADVISORY-ONLY SAFETY INVARIANT)
        # CVD is strictly shadow/advisory during VERIFY00. No text replacement permitted.
        cvd_dict: Dict[str, Any] = {}
        if isinstance(cvd_result, CVDResult):
            cvd_dict = cvd_result.to_dict()
        elif isinstance(cvd_result, dict):
            cvd_dict = dict(cvd_result)
        else:
            cvd_dict = {
                "utterance_id": run_id,
                "pipeline_status": "COMPLETED",
                "is_shadow": True,
                "baseline_transcript": text,
                "resolved_transcript": text,
                "spans_evaluated": 0,
                "decisions": [],
                "advisory_only": True
            }

        # Force CVD safety invariants:
        cvd_dict["is_shadow"] = True
        cvd_dict["resolved_transcript"] = text
        cvd_dict["advisory_only"] = True
        cvd_dict["automatic_replacement_blocked"] = True

        cvd_path = phase_dir / "cvd_result.json"
        cvd_path.write_text(json.dumps(cvd_dict, indent=2, ensure_ascii=False), encoding="utf-8")

        return run_data

    def store_human_verbatim(
        self,
        case_id: str,
        phase: str,
        transcript: str,
        reviewer_alias: str,
        uncertain_spans: Optional[List[Dict[str, Any]]] = None,
        unresolved_notes: Optional[List[Union[str, Dict[str, Any]]]] = None,
        audio_duration: Optional[float] = None,
        notes: str = "",
        revision: Optional[int] = None
    ) -> Dict[str, Any]:
        """Store human verbatim transcript, validated uncertain spans, and unresolved notes."""
        norm_phase = phase.strip().upper()
        if not re.match(r"^(BEFORE|AFTER)(-R\d+)?$", norm_phase):
            raise ValueError(f"Phase must be 'BEFORE', 'AFTER', or retake revision like 'BEFORE-R2', got '{phase}'")

        case_dir = self.get_case_dir(case_id)
        phase_dir = case_dir / norm_phase.lower()
        phase_dir.mkdir(parents=True, exist_ok=True)

        # Lookup duration from run.json if not provided
        if audio_duration is None:
            run_file = phase_dir / "run.json"
            if run_file.exists():
                try:
                    run_info = json.loads(run_file.read_text(encoding="utf-8"))
                    audio_duration = run_info.get("duration_sec")
                except Exception:
                    pass

        # Validate uncertain spans strictly (P1-02)
        validated_spans = []
        if uncertain_spans:
            for span in uncertain_spans:
                validated_spans.append(validate_uncertain_span(span, audio_duration=audio_duration))

        # Normalize unresolved notes (P1-02)
        normalized_unresolved = []
        if unresolved_notes:
            for item in unresolved_notes:
                if isinstance(item, str):
                    if item.strip():
                        normalized_unresolved.append({"note": item.strip(), "source": "HUMAN_OBSERVATION"})
                elif isinstance(item, dict):
                    note_text = item.get("human_note") or item.get("note") or ""
                    if str(note_text).strip():
                        d = dict(item)
                        d["note"] = str(note_text).strip()
                        normalized_unresolved.append(d)

        human_data = {
            "case_id": case_dir.name,
            "phase": norm_phase,
            "revision": revision if revision is not None else 1,
            "transcript": transcript.strip(),
            "reviewer_id_or_alias": reviewer_alias.strip(),
            "reviewed_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "uncertain_spans": validated_spans,
            "unresolved_notes": normalized_unresolved,
            "notes": notes
        }

        if revision is not None and revision > 1:
            target_filename = f"human_verbatim-r{revision}.json"
        else:
            target_filename = "human_verbatim.json"

        human_path = phase_dir / target_filename
        if human_path.exists():
            raise FileExistsError(
                f"Human verbatim artifact '{target_filename}' already exists for {case_dir.name} in phase '{norm_phase}'. "
                f"Evidence is strictly immutable and append-only. Use revision (e.g. revision=2) to store a subsequent review."
            )

        human_path.write_text(json.dumps(human_data, indent=2, ensure_ascii=False), encoding="utf-8")
        return human_data

    def store_reviewer_feedback(
        self,
        case_id: str,
        reviewer_alias: str,
        classification: str,
        feedback_to_speaker: str = "",
        disputed_spans: Optional[List[Dict[str, Any]]] = None,
        notes: str = "",
        revision: Optional[int] = None
    ) -> Dict[str, Any]:
        """Store reviewer assessment and feedback before TAKE-02."""
        norm_cls = classification.strip().upper()
        if norm_cls not in VALID_CLASSIFICATIONS:
            raise ValueError(f"Classification '{classification}' not in valid set: {VALID_CLASSIFICATIONS}")

        case_dir = self.get_case_dir(case_id)
        feedback_dir = case_dir / "feedback"
        feedback_dir.mkdir(parents=True, exist_ok=True)

        if revision is not None and revision > 1:
            target_filename = f"reviewer_assessment-r{revision}.json"
        else:
            target_filename = "reviewer_assessment.json"

        assessment_path = feedback_dir / target_filename
        if assessment_path.exists():
            raise FileExistsError(
                f"Reviewer assessment artifact '{target_filename}' already exists for {case_dir.name}. "
                f"Evidence is strictly immutable and append-only. Use revision (e.g. revision=2) to store a subsequent review."
            )

        assessment = {
            "case_id": case_dir.name,
            "revision": revision if revision is not None else 1,
            "reviewer_id_or_alias": reviewer_alias.strip(),
            "reviewed_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "overall_classification": norm_cls,
            "feedback_to_speaker": feedback_to_speaker.strip(),
            "disputed_spans": disputed_spans or [],
            "notes": notes
        }

        assessment_path.write_text(json.dumps(assessment, indent=2, ensure_ascii=False), encoding="utf-8")
        return assessment

    def build_comparison(
        self,
        case_id: str,
        notes: str = "",
        before_human_revision: Optional[int] = None,
        after_human_revision: Optional[int] = None,
        feedback_revision: Optional[int] = None
    ) -> Dict[str, Any]:
        """Build before_after_comparison.json referencing exact run IDs, diffs, and revision provenance.
        
        Guarantees (UI-P1-05 & UI-P2-01):
        - Explicitly resolves the latest (or targeted) Human Verbatim and Feedback revisions.
        - Records exact revision IDs and evidence filenames used.
        - Option B revisioning: Generates append-only before_after_comparison-r{N}.json when revisions exist,
          never destructively overwriting previous comparisons.
        """
        case_dir = self.get_case_dir(case_id)
        manifest_file = case_dir / "case_manifest.json"
        before_run_file = case_dir / "before" / "run.json"
        after_run_file = case_dir / "after" / "run.json"
        before_norm_file = case_dir / "before" / "normalized_asr.json"
        after_norm_file = case_dir / "after" / "normalized_asr.json"

        if not manifest_file.exists():
            raise FileNotFoundError(f"Missing case_manifest.json in {case_dir}")
        if not before_run_file.exists() or not after_run_file.exists():
            raise FileNotFoundError(f"Both before/run.json and after/run.json are required for comparison in {case_dir}")

        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        before_run = json.loads(before_run_file.read_text(encoding="utf-8"))
        after_run = json.loads(after_run_file.read_text(encoding="utf-8"))

        before_asr_text = ""
        if before_norm_file.exists():
            before_asr_text = json.loads(before_norm_file.read_text(encoding="utf-8")).get("text", "")

        after_asr_text = ""
        if after_norm_file.exists():
            after_asr_text = json.loads(after_norm_file.read_text(encoding="utf-8")).get("text", "")

        # Helper to discover and resolve exact verbatim revision
        def _resolve_verbatim_revision(p_dir: Path, requested_rev: Optional[int]) -> Tuple[Dict[str, Any], int, str]:
            if not p_dir.exists():
                return {}, 1, "human_verbatim.json"
            files = list(p_dir.glob("human_verbatim*.json"))
            if not files:
                return {}, 1, "human_verbatim.json"
            items = []
            for f in files:
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                    r = extract_numeric_revision(f, d)
                    items.append((r, f.name, d))
                except Exception:
                    pass
            if not items:
                return {}, 1, "human_verbatim.json"
            items.sort(key=lambda x: x[0])
            if requested_rev is not None:
                for r, fn, d in items:
                    if r == requested_rev:
                        return d, r, fn
            # Default to highest numeric revision
            return items[-1][2], items[-1][0], items[-1][1]

        # Helper to discover and resolve exact feedback revision
        def _resolve_feedback_revision(fb_dir: Path, requested_rev: Optional[int]) -> Tuple[Dict[str, Any], int, str]:
            if not fb_dir.exists():
                return {}, 1, "reviewer_assessment.json"
            files = list(fb_dir.glob("reviewer_assessment*.json"))
            if not files:
                return {}, 1, "reviewer_assessment.json"
            items = []
            for f in files:
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                    r = extract_numeric_revision(f, d)
                    items.append((r, f.name, d))
                except Exception:
                    pass
            if not items:
                return {}, 1, "reviewer_assessment.json"
            items.sort(key=lambda x: x[0])
            if requested_rev is not None:
                for r, fn, d in items:
                    if r == requested_rev:
                        return d, r, fn
            return items[-1][2], items[-1][0], items[-1][1]

        before_human, b_rev, b_file = _resolve_verbatim_revision(case_dir / "before", before_human_revision)
        after_human, a_rev, a_file = _resolve_verbatim_revision(case_dir / "after", after_human_revision)
        feedback, fb_rev, fb_file = _resolve_feedback_revision(case_dir / "feedback", feedback_revision)

        intended = manifest.get("intended_script", "")
        b_human_text = before_human.get("transcript", "")
        a_human_text = after_human.get("transcript", "")

        # Compute token differences
        b_tokens_asr = before_asr_text.split()
        b_tokens_human = b_human_text.split()
        b_diff = list(difflib.ndiff(b_tokens_human, b_tokens_asr))

        a_tokens_asr = after_asr_text.split()
        a_tokens_human = a_human_text.split()
        a_diff = list(difflib.ndiff(a_tokens_human, a_tokens_asr))

        # Evaluate target spans
        target_spans = manifest.get("target_spans", [])
        target_outcomes = []
        for span in target_spans:
            norm_span = span.strip().lower()
            in_b_human = norm_span in b_human_text.lower()
            in_b_asr = norm_span in before_asr_text.lower()
            in_a_human = norm_span in a_human_text.lower()
            in_a_asr = norm_span in after_asr_text.lower()

            target_outcomes.append({
                "target_span": span,
                "before_in_human": in_b_human,
                "before_in_asr": in_b_asr,
                "after_in_human": in_a_human,
                "after_in_asr": in_a_asr,
                "improved_in_after": (not in_b_asr and in_a_asr)
            })

        comparison_dir = case_dir / "comparison"
        comparison_dir.mkdir(parents=True, exist_ok=True)

        # Option B Revision Resolution
        existing_comps = list(comparison_dir.glob("before_after_comparison*.json"))
        if not existing_comps:
            comp_rev = 1
            target_comp_file = comparison_dir / "before_after_comparison.json"
        else:
            rev_nums = [extract_numeric_revision(cf) for cf in existing_comps]
            comp_rev = max(rev_nums) + 1
            target_comp_file = comparison_dir / f"before_after_comparison-r{comp_rev}.json"

        comparison = {
            "case_id": case_dir.name,
            "revision": comp_rev,
            "comparison_file": target_comp_file.name,
            "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "before_run_id": before_run.get("run_id"),
            "after_run_id": after_run.get("run_id"),
            "before_human_revision": b_rev,
            "before_human_evidence_file": b_file,
            "after_human_revision": a_rev,
            "after_human_evidence_file": a_file,
            "feedback_revision": fb_rev,
            "feedback_evidence_file": fb_file,
            "intended_script": intended,
            "before_human_verbatim": b_human_text,
            "before_asr": before_asr_text,
            "before_classification": feedback.get("overall_classification", "UNCERTAIN"),
            "before_uncertain_spans": before_human.get("uncertain_spans", []),
            "after_human_verbatim": a_human_text,
            "after_asr": after_asr_text,
            "after_classification": "PENDING_VERDICT",
            "after_uncertain_spans": after_human.get("uncertain_spans", []),
            "before_asr_vs_human_diff": b_diff,
            "after_asr_vs_human_diff": a_diff,
            "target_span_outcomes": target_outcomes,
            "notes": notes or "Automated paired comparison generated by SEAP audio_verify_store."
        }

        target_comp_file.write_text(json.dumps(comparison, indent=2, ensure_ascii=False), encoding="utf-8")
        return comparison

    def get_case_data(self, case_id: str) -> Dict[str, Any]:
        """Load complete case bundle with manifest, runs, human reviews, and comparison.
        
        Guarantees (UI-P1-04, UI-P1-05, UI-P2-01):
        - Deterministic numeric ordering of revisions (R10 outranks R2).
        - Authoritative latest_human_verbatim and latest_feedback selection.
        - Multiple comparison revision discovery and latest_comparison resolution.
        """
        case_dir = self.get_case_dir(case_id)
        if not case_dir.exists():
            raise FileNotFoundError(f"Case directory not found: {case_dir}")

        manifest_file = case_dir / "case_manifest.json"
        manifest = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.exists() else {}

        # Discover all phases (before, after, retakes)
        phases_data = {}
        for p_dir in case_dir.iterdir():
            if p_dir.is_dir() and (p_dir.name.startswith("before") or p_dir.name.startswith("after")):
                phase_name = p_dir.name.upper()
                run_file = p_dir / "run.json"
                norm_file = p_dir / "normalized_asr.json"
                cvd_file = p_dir / "cvd_result.json"

                # Human verbatims and revisions (Strict Numeric Sorting)
                verbatims = []
                for hvf in p_dir.glob("human_verbatim*.json"):
                    try:
                        v_data = json.loads(hvf.read_text(encoding="utf-8"))
                        if "revision" not in v_data or v_data["revision"] is None:
                            v_data["revision"] = extract_numeric_revision(hvf, v_data)
                        v_data["_filename"] = hvf.name
                        verbatims.append(v_data)
                    except Exception:
                        pass

                verbatims = sort_artifacts_by_numeric_revision(verbatims)
                latest_hv = select_latest_revision(verbatims)

                phases_data[phase_name] = {
                    "phase": phase_name,
                    "run": json.loads(run_file.read_text(encoding="utf-8")) if run_file.exists() else None,
                    "normalized_asr": json.loads(norm_file.read_text(encoding="utf-8")) if norm_file.exists() else None,
                    "cvd_result": json.loads(cvd_file.read_text(encoding="utf-8")) if cvd_file.exists() else None,
                    "human_verbatims": verbatims,
                    "latest_human_verbatim": latest_hv,
                }

        # Feedback and revisions (Strict Numeric Sorting)
        feedback_dir = case_dir / "feedback"
        feedbacks = []
        if feedback_dir.exists():
            for fbf in feedback_dir.glob("reviewer_assessment*.json"):
                try:
                    f_data = json.loads(fbf.read_text(encoding="utf-8"))
                    if "revision" not in f_data or f_data["revision"] is None:
                        f_data["revision"] = extract_numeric_revision(fbf, f_data)
                    f_data["_filename"] = fbf.name
                    feedbacks.append(f_data)
                except Exception:
                    pass

        feedbacks = sort_artifacts_by_numeric_revision(feedbacks)
        latest_feedback = select_latest_revision(feedbacks)

        # Comparisons (Strict Numeric Sorting)
        comparison_dir = case_dir / "comparison"
        comparisons = []
        if comparison_dir.exists():
            for cf in comparison_dir.glob("before_after_comparison*.json"):
                try:
                    c_data = json.loads(cf.read_text(encoding="utf-8"))
                    if "revision" not in c_data or c_data["revision"] is None:
                        c_data["revision"] = extract_numeric_revision(cf, c_data)
                    c_data["_filename"] = cf.name
                    comparisons.append(c_data)
                except Exception:
                    pass

        comparisons = sort_artifacts_by_numeric_revision(comparisons)
        latest_comparison = select_latest_revision(comparisons)

        # Determine workflow status
        has_before_run = "BEFORE" in phases_data and phases_data["BEFORE"]["run"] is not None
        has_before_human = "BEFORE" in phases_data and bool(phases_data["BEFORE"]["human_verbatims"])
        has_feedback = bool(feedbacks)
        has_after_run = "AFTER" in phases_data and phases_data["AFTER"]["run"] is not None
        has_after_human = "AFTER" in phases_data and bool(phases_data["AFTER"]["human_verbatims"])

        if latest_comparison is not None:
            workflow_status = "COMPARISON READY"
        elif has_after_run and has_after_human:
            workflow_status = "COMPARISON READY"
        elif has_after_run:
            workflow_status = "AFTER ASR COMPLETE"
        elif has_feedback:
            workflow_status = "AFTER REQUIRED"
        elif has_before_human:
            workflow_status = "HUMAN REVIEW COMPLETE"
        elif has_before_run:
            workflow_status = "HUMAN REVIEW REQUIRED"
        else:
            workflow_status = "NOT STARTED"

        return {
            "case_id": case_dir.name,
            "workflow_status": workflow_status,
            "manifest": manifest,
            "phases": phases_data,
            "feedbacks": feedbacks,
            "latest_feedback": latest_feedback,
            "comparisons": comparisons,
            "latest_comparison": latest_comparison,
            "comparison": latest_comparison,
        }

    def list_cases(self) -> List[Dict[str, Any]]:
        """List all cases in store with summary status."""
        cases = []
        if not self.root_dir.exists():
            return []
        for c_dir in sorted(self.root_dir.iterdir()):
            if c_dir.is_dir() and (c_dir.name.startswith("CASE-") or (c_dir / "case_manifest.json").exists()):
                try:
                    case_data = self.get_case_data(c_dir.name)
                    cases.append({
                        "case_id": case_data["case_id"],
                        "workflow_status": case_data["workflow_status"],
                        "intended_script": case_data["manifest"].get("intended_script", ""),
                        "created_at_utc": case_data["manifest"].get("created_at_utc", ""),
                        "speaker_group_id": case_data["manifest"].get("speaker_group_id", "PILOT-A"),
                        "has_before": "BEFORE" in case_data["phases"],
                        "has_after": "AFTER" in case_data["phases"],
                        "has_comparison": case_data["comparison"] is not None,
                    })
                except Exception:
                    pass
        return cases
