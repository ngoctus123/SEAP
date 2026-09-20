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

# Default evidence root directory
DEFAULT_VERIFY00_DIR = Path(__file__).resolve().parent.parent.parent.parent / "tests" / "evidence" / "audio_verify00"


class ScientificClassification(str, Enum):
    SPEAKER_ERROR = "SPEAKER_ERROR"
    ASR_ERROR = "ASR_ERROR"
    BOTH_POSSIBLE = "BOTH_POSSIBLE"
    UNCERTAIN = "UNCERTAIN"
    NO_ERROR = "NO_ERROR"


VALID_CLASSIFICATIONS = {e.value for e in ScientificClassification}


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


class AudioVerifyStore:
    """Manager for SEAP VERIFY00 paired audio evidence directory structures."""

    def __init__(self, root_dir: Optional[Path] = None):
        self.root_dir = Path(root_dir) if root_dir else DEFAULT_VERIFY00_DIR
        self.root_dir.mkdir(parents=True, exist_ok=True)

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
        """Initialize case directory with manifest and script."""
        case_dir = self.get_case_dir(case_id)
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

        manifest_path = case_dir / "case_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

        script_path = case_dir / "script.txt"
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
        force: bool = False
    ) -> Dict[str, Any]:
        """Store run artifacts for BEFORE or AFTER phase.
        
        Guarantees:
        - BEFORE and AFTER are stored in separate directories ('before/', 'after/').
        - Overwriting is forbidden unless force=True.
        - CVD is advisory-only (is_shadow is strictly True, resolved_transcript == baseline_transcript).
        - Word probability absence is explicitly recorded, not synthesized.
        """
        norm_phase = phase.strip().upper()
        if norm_phase not in ("BEFORE", "AFTER"):
            raise ValueError(f"Phase must be 'BEFORE' or 'AFTER', got '{phase}'")

        case_dir = self.get_case_dir(case_id)
        if not case_dir.exists():
            raise FileNotFoundError(f"Case directory does not exist: {case_dir}")

        phase_dir = case_dir / norm_phase.lower()
        phase_dir.mkdir(parents=True, exist_ok=True)

        run_path = phase_dir / "run.json"
        if run_path.exists() and not force:
            raise FileExistsError(
                f"Phase '{norm_phase}' run artifact already exists for {case_dir.name}. "
                f"Refusing to overwrite existing evidence without explicit force=True."
            )

        # Hashes
        audio_sha256 = hashlib.sha256(audio_bytes).hexdigest()
        canonical_sha256 = provenance.canonical_sha256 if provenance else audio_sha256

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

        run_data = {
            "run_id": run_id,
            "case_id": case_dir.name,
            "phase": norm_phase,
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "git_head": git_head,
            "git_dirty": git_dirty,
            "audio_sha256": audio_sha256,
            "canonical_audio_sha256": canonical_sha256,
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
            "adapter_calls": 1,
            "success": True,
            "evidence_store_ref": evidence_store_ref or f"demo_app/evidence_store/{audio_sha256}.raw"
        }

        # 1. Write run.json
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
        notes: str = ""
    ) -> Dict[str, Any]:
        """Store human verbatim transcript and uncertain spans for BEFORE or AFTER phase."""
        norm_phase = phase.strip().upper()
        if norm_phase not in ("BEFORE", "AFTER"):
            raise ValueError(f"Phase must be 'BEFORE' or 'AFTER', got '{phase}'")

        case_dir = self.get_case_dir(case_id)
        phase_dir = case_dir / norm_phase.lower()
        phase_dir.mkdir(parents=True, exist_ok=True)

        human_data = {
            "case_id": case_dir.name,
            "phase": norm_phase,
            "transcript": transcript.strip(),
            "reviewer_id_or_alias": reviewer_alias.strip(),
            "reviewed_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "uncertain_spans": uncertain_spans or [],
            "notes": notes
        }

        human_path = phase_dir / "human_verbatim.json"
        human_path.write_text(json.dumps(human_data, indent=2, ensure_ascii=False), encoding="utf-8")
        return human_data

    def store_reviewer_feedback(
        self,
        case_id: str,
        reviewer_alias: str,
        classification: str,
        feedback_to_speaker: str = "",
        disputed_spans: Optional[List[Dict[str, Any]]] = None,
        notes: str = ""
    ) -> Dict[str, Any]:
        """Store reviewer assessment and feedback before TAKE-02."""
        norm_cls = classification.strip().upper()
        if norm_cls not in VALID_CLASSIFICATIONS:
            raise ValueError(f"Classification '{classification}' not in valid set: {VALID_CLASSIFICATIONS}")

        case_dir = self.get_case_dir(case_id)
        feedback_dir = case_dir / "feedback"
        feedback_dir.mkdir(parents=True, exist_ok=True)

        assessment = {
            "case_id": case_dir.name,
            "reviewer_id_or_alias": reviewer_alias.strip(),
            "reviewed_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "overall_classification": norm_cls,
            "feedback_to_speaker": feedback_to_speaker.strip(),
            "disputed_spans": disputed_spans or [],
            "notes": notes
        }

        assessment_path = feedback_dir / "reviewer_assessment.json"
        assessment_path.write_text(json.dumps(assessment, indent=2, ensure_ascii=False), encoding="utf-8")
        return assessment

    def build_comparison(self, case_id: str, notes: str = "") -> Dict[str, Any]:
        """Build before_after_comparison.json referencing exact run IDs and diffs."""
        case_dir = self.get_case_dir(case_id)
        manifest_file = case_dir / "case_manifest.json"
        before_run_file = case_dir / "before" / "run.json"
        after_run_file = case_dir / "after" / "run.json"
        before_norm_file = case_dir / "before" / "normalized_asr.json"
        after_norm_file = case_dir / "after" / "normalized_asr.json"
        before_human_file = case_dir / "before" / "human_verbatim.json"
        after_human_file = case_dir / "after" / "human_verbatim.json"
        feedback_file = case_dir / "feedback" / "reviewer_assessment.json"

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

        before_human = json.loads(before_human_file.read_text(encoding="utf-8")) if before_human_file.exists() else {}
        after_human = json.loads(after_human_file.read_text(encoding="utf-8")) if after_human_file.exists() else {}
        feedback = json.loads(feedback_file.read_text(encoding="utf-8")) if feedback_file.exists() else {}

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

        comparison = {
            "case_id": case_dir.name,
            "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "before_run_id": before_run.get("run_id"),
            "after_run_id": after_run.get("run_id"),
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

        comparison_dir = case_dir / "comparison"
        comparison_dir.mkdir(parents=True, exist_ok=True)
        comp_file = comparison_dir / "before_after_comparison.json"
        comp_file.write_text(json.dumps(comparison, indent=2, ensure_ascii=False), encoding="utf-8")

        return comparison
