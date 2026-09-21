"""High-level Orchestration Service for SEAP-PRONUNCIATION-V0.

Coordinates:
1. Canonical Audio validation & hashing (SHA-256)
2. Canonical G2P conversion (seap-vi-g2p-v0 / vi_reference_v0)
3. Acoustic Model emission extraction (pluggable adapter)
4. Forced Alignment (seap-align-v0)
5. Acoustic Scoring & Candidate Decision (seap-pron-score-v0 / pron-threshold-v0)
6. Append-only evidence persistence (pronunciation_analysis.json)
7. Generation of CorrectionCandidate objects for Student UI integration
"""

from __future__ import annotations

import os
import json
import uuid
import hashlib
import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional, Union, Tuple

from seap.pronunciation.contracts import (
    CanonicalWord,
    AlignedWord,
    PronunciationAnalysisResult,
    PronunciationDecision,
    VerificationStatus,
    OperatingMode,
    InvalidCanonicalAudioError,
)
from seap.pronunciation.phoneme_inventory import PROFILE_ID
from seap.pronunciation.canonical_g2p import CanonicalG2P, G2P_VERSION
from seap.pronunciation.forced_aligner import ForcedAligner, ALIGNER_VERSION
from seap.pronunciation.scorer import PronunciationScorer, SCORE_VERSION, DEFAULT_THRESHOLD_PROFILE
from seap.pronunciation.acoustic_adapter import BaseAcousticModelAdapter, LocalPretrainedWav2Vec2Adapter, FixtureAcousticAdapter


class PronunciationService:
    """End-to-end Pronunciation Assessment Service for SEAP."""

    def __init__(
        self,
        acoustic_adapter: Optional[BaseAcousticModelAdapter] = None,
        candidate_threshold: float = -0.75,
        evidence_base_dir: Optional[Path] = None,
    ):
        self.acoustic_adapter = acoustic_adapter or LocalPretrainedWav2Vec2Adapter()
        self.g2p = CanonicalG2P(profile_id=PROFILE_ID)
        self.aligner = ForcedAligner(aligner_version=ALIGNER_VERSION)
        self.scorer = PronunciationScorer(
            candidate_threshold=candidate_threshold,
            score_version=SCORE_VERSION,
            threshold_profile=DEFAULT_THRESHOLD_PROFILE,
        )
        self.evidence_base_dir = evidence_base_dir or (Path(__file__).resolve().parent.parent.parent.parent / "tests" / "evidence" / "pronunciation_v0")

    def analyze(
        self,
        canonical_audio_bytes: bytes,
        reference_text: str,
        mode: str = OperatingMode.READ_ALOUD.value,
        source_audio_sha256: Optional[str] = None,
        source_audio_store_ref: Optional[str] = None,
        canonical_audio_store_ref: Optional[str] = None,
        persist_evidence: bool = True,
        analysis_id: Optional[str] = None,
    ) -> PronunciationAnalysisResult:
        """Executes full pronunciation analysis on canonical audio and reference text.
        
        Guarantees:
        - Fails closed if reference_text is empty in READ_ALOUD mode.
        - Preserves strict SHA-256 hash provenance for canonical audio.
        - Produces append-only pronunciation_analysis.json evidence without overwrite.
        - All candidate findings remain strictly verification_status = "UNVERIFIED".
        """
        # 1. Mode and text validation
        if mode == OperatingMode.READ_ALOUD.value and (not reference_text or not reference_text.strip()):
            raise ValueError("Reference text is required and cannot be empty in READ_ALOUD mode")

        # 2. Canonical audio SHA-256 calculation
        canonical_audio_sha256 = hashlib.sha256(canonical_audio_bytes).hexdigest()
        src_sha = source_audio_sha256 or canonical_audio_sha256

        # 3. Canonical G2P
        canonical_words = self.g2p.convert_text(reference_text)

        # 4. Acoustic Emissions Extraction
        emission_result = self.acoustic_adapter.extract_emissions(canonical_audio_bytes)

        # 5. Forced Alignment
        aligned_words = self.aligner.align(canonical_words, emission_result)

        # 6. Acoustic Scoring & Decisions
        scored_words = self.scorer.score(aligned_words, emission_result)

        # 7. Build summary metrics
        total_words = len(scored_words)
        aligned_count = sum(1 for w in scored_words if w.alignment_status == "ALIGNED")
        candidates_count = sum(1 for w in scored_words if w.decision == PronunciationDecision.PRONUNCIATION_CANDIDATE.value)
        uncertain_count = sum(1 for w in scored_words if w.decision == PronunciationDecision.UNCERTAIN.value)
        no_flag_count = sum(1 for w in scored_words if w.decision == PronunciationDecision.NO_FLAG.value)

        # 8. Create Analysis Result
        pron_id = analysis_id or f"PRON-{uuid.uuid4().hex[:12].upper()}"
        created_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()

        result = PronunciationAnalysisResult(
            pronunciation_analysis_id=pron_id,
            created_at_utc=created_utc,
            audio={
                "source_audio_sha256": src_sha,
                "source_audio_store_ref": source_audio_store_ref,
                "canonical_audio_sha256": canonical_audio_sha256,
                "canonical_audio_store_ref": canonical_audio_store_ref,
            },
            reference={
                "mode": mode,
                "text": reference_text,
                "source": "intended_script" if mode == OperatingMode.READ_ALOUD.value else "asr_hypothesis",
                "pronunciation_profile_id": PROFILE_ID,
                "g2p_version": G2P_VERSION,
            },
            acoustic_model=emission_result.to_provenance_dict(),
            alignment={
                "aligner_version": ALIGNER_VERSION,
            },
            scoring={
                "score_version": SCORE_VERSION,
                "threshold_profile": DEFAULT_THRESHOLD_PROFILE,
                "candidate_threshold": self.scorer.candidate_threshold,
            },
            words=scored_words,
            summary={
                "total_words": total_words,
                "aligned_words": aligned_count,
                "candidates_count": candidates_count,
                "uncertain_count": uncertain_count,
                "no_flag_count": no_flag_count,
                "candidate_ratio": round(candidates_count / float(total_words), 4) if total_words > 0 else 0.0,
            },
        )

        # 9. Persist evidence append-only if requested
        if persist_evidence:
            self._persist_evidence(result)

        return result

    def _persist_evidence(self, result: PronunciationAnalysisResult) -> Path:
        """Persists append-only pronunciation analysis JSON artifact without overwriting."""
        target_dir = self.evidence_base_dir / result.pronunciation_analysis_id
        target_dir.mkdir(parents=True, exist_ok=True)

        artifact_file = target_dir / "pronunciation_analysis.json"
        # Append-only check: if file already exists, raise or write revisioned copy
        if artifact_file.exists():
            rev_id = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
            artifact_file = target_dir / f"pronunciation_analysis_rev_{rev_id}.json"

        with open(artifact_file, "w", encoding="utf-8") as f:
            json.dump(result.to_dict(), f, ensure_ascii=False, indent=2)

        return artifact_file

    def to_correction_candidates(
        self,
        analysis_result: PronunciationAnalysisResult,
        id_prefix: str = "C"
    ) -> List[Dict[str, Any]]:
        """Extracts PRONUNCIATION_CANDIDATE objects formatted for Student UI / Corrector."""
        candidates: List[Dict[str, Any]] = []
        counter = 1

        for w in analysis_result.words:
            if w.decision == PronunciationDecision.PRONUNCIATION_CANDIDATE.value:
                cand = {
                    "correction_id": f"{id_prefix}{counter:03d}",
                    "original": w.reference_word,
                    "suggested": w.reference_word,  # Pronunciation issue preserves word spelling
                    "category": PronunciationDecision.PRONUNCIATION_CANDIDATE.value,
                    "status": VerificationStatus.UNVERIFIED.value,
                    "start_sec": w.start_sec,
                    "end_sec": w.end_sec,
                    "source": "PRONUNCIATION_V0",
                    "pronunciation_analysis_id": analysis_result.pronunciation_analysis_id,
                    "reference_word_index": w.word_index,
                    "word_score_raw": w.word_score_raw,
                    "score_version": analysis_result.scoring.get("score_version", SCORE_VERSION),
                }
                candidates.append(cand)
                counter += 1

        return candidates
