"""High-level Orchestration Service for SEAP-PRONUNCIATION-V0B.

Adheres strictly to ASTRA_SEAP_PRONUNCIATION_V0_AUDIT_AND_V0B_ASSIGNMENT_20260921.md:
- Section 3 (F01): Non-lossy phone-compatible acoustic model pipeline
- Section 4 (F02): Separates segmental phones and suprasegmental tones (PRESERVED_NOT_SCORED)
- Section 5 (F03): Shared authoritative token mapping for alignment and scoring
- Section 8 (F06): Conservative FREE_SPEECH policy (UNCERTAIN / NOT_ASSESSED, no fake correctness or error claims)
- Section 9 (F07): Traceable audio store references and hash verification
- Section 10 (F08): Production evidence defaults to data/pronunciation_evidence, separated from test evidence
- Section 11 (F09): Machine-readable structured status for API responses
- Section 26: Append-only evidence persistence (pronunciation_analysis.json)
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
    InvalidProvenanceError,
    CanonicalizationProvenance,
)
from seap.pronunciation.phoneme_inventory import PROFILE_ID
from seap.pronunciation.canonical_g2p import CanonicalG2P, G2P_VERSION
from seap.pronunciation.forced_aligner import ForcedAligner, ALIGNER_VERSION
from seap.pronunciation.scorer import (
    PronunciationScorer,
    SCORE_VERSION,
    DEFAULT_THRESHOLD_PROFILE,
    THRESHOLD_PROFILE_STATUS,
)
from seap.pronunciation.acoustic_adapter import (
    BaseAcousticModelAdapter,
    LocalPretrainedWav2Vec2Adapter,
    FixtureAcousticAdapter,
)

DEFAULT_RUNTIME_EVIDENCE_DIR = Path("data/pronunciation_evidence")


class PronunciationService:
    """End-to-end Pronunciation Assessment Service for SEAP (V0B)."""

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
            threshold_profile_status=THRESHOLD_PROFILE_STATUS,
        )
        # F08: Separate runtime evidence from test evidence fixtures
        self.evidence_base_dir = Path(evidence_base_dir) if evidence_base_dir else DEFAULT_RUNTIME_EVIDENCE_DIR

    def analyze(
        self,
        canonical_audio_bytes: bytes,
        reference_text: str,
        mode: str = OperatingMode.READ_ALOUD.value,
        provenance: Optional[CanonicalizationProvenance] = None,
        canonical_audio_sha256: Optional[str] = None,
        source_audio_sha256: Optional[str] = None,
        source_audio_store_ref: Optional[str] = None,
        canonical_audio_store_ref: Optional[str] = None,
        conversion_applied: bool = False,
        persist_evidence: bool = True,
        analysis_id: Optional[str] = None,
    ) -> PronunciationAnalysisResult:
        """Executes full pronunciation analysis on canonical audio and reference text.
        
        Guarantees (ASTRA P1-01 / P1-02 / P1-03):
        - Fails closed if reference_text is empty in READ_ALOUD mode.
        - Preserves strict SHA-256 hash provenance for canonical audio.
        - Recomputes and validates canonical audio hash from analyzed bytes.
        - Provenance status cannot be self-asserted or upgraded merely with caller booleans/refs.
        - Only trusted, authentic CanonicalizationProvenance produces provenance_status = 'VERIFIED'.
        - Missing provenance or loose caller parameters strictly yield provenance_status = 'UNVERIFIED'.
        - Fails closed on forged hashes or missing conversion evidence.
        - F03: Passes authoritative token resolver to both aligner and scorer.
        - F06: FREE_SPEECH mode enforces strictly conservative UNCERTAIN policy.
        - F08: Persists append-only evidence to injected evidence repository.
        - All candidate findings remain strictly verification_status = 'UNVERIFIED'.
        """
        # 1. Mode and text validation
        if mode == OperatingMode.READ_ALOUD.value and (not reference_text or not reference_text.strip()):
            raise ValueError("Reference text is required and cannot be empty in READ_ALOUD mode")

        # 2. Canonical audio SHA-256 calculation & provenance verification
        actual_canonical_sha256 = hashlib.sha256(canonical_audio_bytes).hexdigest()

        if provenance is not None:
            # Case A: Trusted upstream CanonicalizationProvenance object supplied
            if not isinstance(provenance, CanonicalizationProvenance) and not hasattr(provenance, "canonical_sha256"):
                raise InvalidProvenanceError("Invalid provenance contract provided", code="PROVENANCE_CONTRACT_INVALID")

            # Validate canonical hash against analyzed bytes
            if provenance.canonical_sha256.strip().lower() != actual_canonical_sha256.lower():
                raise InvalidProvenanceError(
                    f"Canonical audio SHA-256 mismatch: declared '{provenance.canonical_sha256}' != actual '{actual_canonical_sha256}'",
                    code="CANONICAL_HASH_MISMATCH"
                )

            # Validate source SHA-256
            s_sha = provenance.source_sha256.strip().lower()
            if len(s_sha) != 64 or not all(c in "0123456789abcdef" for c in s_sha):
                raise InvalidProvenanceError(
                    f"Malformed source audio SHA-256: '{provenance.source_sha256}' (must be 64-char hex string)",
                    code="SOURCE_HASH_MALFORMED"
                )
            if s_sha == "0" * 64:
                raise InvalidProvenanceError(
                    "Forged or uninitialized source audio SHA-256 (all zeroes) is prohibited.",
                    code="SOURCE_HASH_FORGED"
                )

            # Validate store references
            if not provenance.source_store_ref or not isinstance(provenance.source_store_ref, str) or not provenance.source_store_ref.strip():
                raise InvalidProvenanceError("Source audio store reference must be non-empty", code="SOURCE_REF_INVALID")
            if not provenance.canonical_store_ref or not isinstance(provenance.canonical_store_ref, str) or not provenance.canonical_store_ref.strip():
                raise InvalidProvenanceError("Canonical audio store reference must be non-empty", code="SOURCE_REF_INVALID")

            # Check identity vs conversion
            if not provenance.conversion_applied and provenance.source_store_ref == provenance.canonical_store_ref:
                if s_sha != actual_canonical_sha256:
                    raise InvalidProvenanceError(
                        f"Identity provenance violation: source_audio_sha256 '{s_sha}' does not match "
                        f"canonical bytes '{actual_canonical_sha256}' and no conversion was declared.",
                        code="PROVENANCE_IDENTITY_MISMATCH"
                    )
            else:
                # Conversion declared: must have trusted canonicalization_run_id evidence
                if not provenance.canonicalization_run_id or not str(provenance.canonicalization_run_id).strip():
                    raise InvalidProvenanceError(
                        "Non-identity audio conversion lacks trusted canonicalization run ID evidence.",
                        code="UNTRUSTED_CONVERSION_EVIDENCE"
                    )

            final_src_sha = s_sha
            final_src_ref = provenance.source_store_ref
            final_canon_ref = provenance.canonical_store_ref
            final_conversion = provenance.conversion_applied
            canon_run_id = provenance.canonicalization_run_id
            provenance_status = "VERIFIED" if provenance.provenance_state == "VERIFIED" else "UNVERIFIED"

        else:
            # Case B: Loose caller-supplied parameters (or no provenance)
            # Loose caller parameters CANNOT upgrade provenance to VERIFIED!
            provenance_status = "UNVERIFIED"
            canon_run_id = None

            if canonical_audio_sha256 is not None:
                if canonical_audio_sha256.strip().lower() != actual_canonical_sha256.lower():
                    raise InvalidProvenanceError(
                        f"Canonical audio SHA-256 mismatch: declared '{canonical_audio_sha256}' != actual '{actual_canonical_sha256}'",
                        code="CANONICAL_HASH_MISMATCH"
                    )

            if source_audio_sha256 is not None:
                s_sha = source_audio_sha256.strip().lower()
                if len(s_sha) != 64 or not all(c in "0123456789abcdef" for c in s_sha):
                    raise InvalidProvenanceError(
                        f"Malformed source audio SHA-256: '{source_audio_sha256}' (must be 64-char hex string)",
                        code="SOURCE_HASH_MALFORMED"
                    )
                if s_sha == "0" * 64:
                    raise InvalidProvenanceError(
                        "Forged or uninitialized source audio SHA-256 (all zeroes) is prohibited.",
                        code="SOURCE_HASH_FORGED"
                    )

                is_conv = conversion_applied or (
                    source_audio_store_ref is not None
                    and canonical_audio_store_ref is not None
                    and source_audio_store_ref != canonical_audio_store_ref
                )

                if not is_conv and s_sha != actual_canonical_sha256:
                    raise InvalidProvenanceError(
                        f"Identity provenance violation: source_audio_sha256 '{s_sha}' does not match "
                        f"canonical bytes '{actual_canonical_sha256}' and no conversion was declared.",
                        code="PROVENANCE_IDENTITY_MISMATCH"
                    )

                final_src_sha = s_sha
                final_src_ref = source_audio_store_ref
                final_canon_ref = canonical_audio_store_ref
                final_conversion = is_conv
            else:
                # Missing source provenance => explicitly UNVERIFIED
                final_src_sha = None
                final_src_ref = source_audio_store_ref
                final_canon_ref = canonical_audio_store_ref
                final_conversion = False

        # 3. Canonical G2P (emits segmental phones + separate tone)
        canonical_words = self.g2p.convert_text(reference_text)

        # 4. Acoustic Emissions Extraction
        emission_result = self.acoustic_adapter.extract_emissions(canonical_audio_bytes)

        # Authoritative token resolver shared across aligner & scorer (F03)
        token_resolver = self.acoustic_adapter.get_token_id

        # 5. Forced Alignment
        aligned_words = self.aligner.align(canonical_words, emission_result, token_resolver=token_resolver)

        # 6. Acoustic Scoring & Decisions
        scored_words = self.scorer.score(aligned_words, emission_result, token_resolver=token_resolver)

        # 7. Conservative FREE_SPEECH enforcement (F06)
        if mode == OperatingMode.FREE_SPEECH.value:
            # Under free-speech, reference text is derived from ASR hypothesis, not ground truth.
            # Do NOT emit NO_FLAG as proof of correctness. Do NOT emit strong candidates.
            for word in scored_words:
                word.word_score_raw = None
                word.decision = PronunciationDecision.UNCERTAIN.value
                word.verification_status = VerificationStatus.UNVERIFIED.value

        # 8. Build summary metrics
        total_words = len(scored_words)
        aligned_count = sum(1 for w in scored_words if w.alignment_status == "ALIGNED")
        candidates_count = sum(1 for w in scored_words if w.decision == PronunciationDecision.PRONUNCIATION_CANDIDATE.value)
        uncertain_count = sum(1 for w in scored_words if w.decision == PronunciationDecision.UNCERTAIN.value)
        no_flag_count = sum(1 for w in scored_words if w.decision == PronunciationDecision.NO_FLAG.value)

        # 9. Create Analysis Result
        pron_id = analysis_id or f"PRON-{uuid.uuid4().hex[:12].upper()}"
        created_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
        execution_mode = getattr(self.acoustic_adapter, "execution_mode", "REAL_ACOUSTIC")
        is_simulated = getattr(self.acoustic_adapter, "is_simulated", False)

        result = PronunciationAnalysisResult(
            pronunciation_analysis_id=pron_id,
            created_at_utc=created_utc,
            audio={
                "source_audio_sha256": final_src_sha,
                "source_audio_store_ref": final_src_ref,
                "canonical_audio_sha256": actual_canonical_sha256,
                "canonical_audio_store_ref": final_canon_ref,
                "conversion_applied": final_conversion,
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
                "threshold_profile_status": THRESHOLD_PROFILE_STATUS,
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
            source_audio_store_ref=final_src_ref,
            canonical_audio_store_ref=final_canon_ref,
            source_audio_sha256=final_src_sha,
            canonical_audio_sha256=actual_canonical_sha256,
            audio_sha256=actual_canonical_sha256,
            canonicalization_run_id=canon_run_id,
            provenance_status=provenance_status,
            execution_mode=execution_mode,
            is_simulated=is_simulated,
            conversion_applied=final_conversion,
        )

        # 10. Persist evidence append-only if requested
        if persist_evidence:
            self._persist_evidence(result)

        return result

    def _persist_evidence(self, result: PronunciationAnalysisResult) -> Path:
        """Persists append-only pronunciation analysis JSON artifact without overwriting."""
        target_dir = self.evidence_base_dir / result.pronunciation_analysis_id
        target_dir.mkdir(parents=True, exist_ok=True)

        artifact_file = target_dir / "pronunciation_analysis.json"
        # Append-only check: if file already exists, write revisioned copy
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
                    "source": "PRONUNCIATION_V0B",
                    "pronunciation_analysis_id": analysis_result.pronunciation_analysis_id,
                    "reference_word_index": w.word_index,
                    "word_score_raw": w.word_score_raw,
                    "score_version": analysis_result.scoring.get("score_version", SCORE_VERSION),
                }
                candidates.append(cand)
                counter += 1

        return candidates
