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
        repo_root: Optional[Path] = None,
        evidence_store_dir: Optional[Path] = None,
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
        self.repo_root = Path(repo_root) if repo_root else Path(__file__).resolve().parent.parent.parent.parent
        self.evidence_base_dir = Path(evidence_base_dir) if evidence_base_dir else DEFAULT_RUNTIME_EVIDENCE_DIR
        self.evidence_store_dir = Path(evidence_store_dir) if evidence_store_dir else self.repo_root / "demo_app" / "evidence_store"

    def _get_trusted_store_dirs(self) -> List[Path]:
        """Authoritative trusted root directories for resolving audio store references."""
        dirs = [
            self.evidence_base_dir.resolve(),
            (self.evidence_base_dir / "fixtures").resolve(),
            self.evidence_store_dir.resolve(),
            (self.repo_root / "demo_app" / "static" / "fixtures").resolve(),
            (self.repo_root / "demo_app" / "evidence_store").resolve(),
            (self.repo_root / "tests" / "evidence").resolve(),
            (self.repo_root / "data").resolve(),
        ]
        return dirs

    def is_store_path_trusted(self, path: Path) -> bool:
        """Verify that resolved path is strictly within an authorized trusted directory."""
        try:
            resolved = path.resolve()
            for td in self._get_trusted_store_dirs():
                if resolved == td or resolved.is_relative_to(td):
                    return True
        except Exception:
            pass
        return False

    def resolve_store_ref(self, ref: str) -> Optional[Path]:
        """Resolves an audio store reference string to an authoritative filesystem Path strictly within trusted namespaces."""
        if not ref or not isinstance(ref, str) or not ref.strip():
            return None
        r = ref.strip()
        if r.startswith("fixture://"):
            fn = r[len("fixture://"):].lstrip("/\\")
            cands = [
                self.repo_root / "demo_app" / "static" / "fixtures" / fn,
                self.evidence_base_dir / "fixtures" / fn,
                self.evidence_base_dir / fn,
            ]
            for c in cands:
                cand = c.resolve()
                if self.is_store_path_trusted(cand) and cand.is_file():
                    return cand
            return None

        if r.startswith("store://"):
            sub = r[len("store://"):].lstrip("/\\")
            cands = [
                self.evidence_base_dir / sub,
                self.evidence_base_dir / Path(sub).name,
                self.evidence_store_dir / sub,
                self.evidence_store_dir / Path(sub).name,
                self.repo_root / sub,
            ]
            for c in cands:
                cand = c.resolve()
                if self.is_store_path_trusted(cand) and cand.is_file():
                    return cand
            return None

        p = Path(r)
        if p.is_absolute():
            cand = p.resolve()
            if self.is_store_path_trusted(cand) and cand.is_file():
                return cand
            return None

        cands = [
            self.evidence_base_dir / p,
            self.evidence_base_dir / p.name,
            self.evidence_store_dir / p,
            self.evidence_store_dir / p.name,
            self.repo_root / p,
        ]
        for c in cands:
            cand = c.resolve()
            if self.is_store_path_trusted(cand) and cand.is_file():
                return cand
        return None

    def resolve_run_record(self, run_id: str) -> Optional[Path]:
        """Resolves a canonicalization run ID to its authoritative JSON metadata record Path strictly within trusted namespaces."""
        if not run_id or not isinstance(run_id, str) or not run_id.strip():
            return None
        r_id = run_id.strip()
        fn = r_id if r_id.endswith(".json") else f"{r_id}.json"

        trusted_dirs = [
            self.evidence_base_dir.resolve(),
            (self.evidence_base_dir / "canonical_runs").resolve(),
            self.evidence_store_dir.resolve(),
            (self.evidence_store_dir / "canonical_runs").resolve(),
            (self.repo_root / "demo_app" / "evidence_store").resolve(),
            (self.repo_root / "tests" / "evidence" / "pronunciation_v0b" / "RUN-003B").resolve(),
        ]

        p = Path(fn)
        if p.is_absolute():
            resolved_p = p.resolve()
            is_trusted = False
            for td in trusted_dirs:
                try:
                    if resolved_p.is_relative_to(td):
                        is_trusted = True
                        break
                except Exception:
                    pass
            if is_trusted and resolved_p.is_file():
                return resolved_p
            return None

        for td in trusted_dirs:
            cand = (td / fn).resolve()
            try:
                if cand.is_relative_to(td) and cand.is_file():
                    return cand
            except Exception:
                pass
        return None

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
        
        Guarantees (ASTRA P1-01 / P1-02 / P1-03 / RUN-003B):
        - Fails closed if reference_text is empty in READ_ALOUD mode.
        - Preserves strict SHA-256 hash provenance for canonical audio.
        - Recomputes and validates canonical audio hash from analyzed bytes.
        - Provenance status cannot be self-asserted or upgraded merely with caller booleans/refs.
        - Strict type-check: rejects arbitrary duck-typed provenance objects.
        - Verified-by-construction: verifies source ref existence, source disk hash, canonical
          ref existence, canonical disk hash, and authoritative run record bindings.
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
            # Case A: Upstream CanonicalizationProvenance object supplied
            # Invariant: Must strictly be an instance of CanonicalizationProvenance (no duck typing)
            if not isinstance(provenance, CanonicalizationProvenance):
                raise InvalidProvenanceError(
                    f"Provenance must be an instance of CanonicalizationProvenance, got {type(provenance).__name__}",
                    code="INVALID_PROVENANCE_TYPE"
                )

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

            # Validate store references non-empty
            if not provenance.source_store_ref or not isinstance(provenance.source_store_ref, str) or not provenance.source_store_ref.strip():
                raise InvalidProvenanceError("Source audio store reference must be non-empty", code="SOURCE_REF_INVALID")
            if not provenance.canonical_store_ref or not isinstance(provenance.canonical_store_ref, str) or not provenance.canonical_store_ref.strip():
                raise InvalidProvenanceError("Canonical audio store reference must be non-empty", code="SOURCE_REF_INVALID")

            # Resolve source store ref on disk
            source_disk_path = self.resolve_store_ref(provenance.source_store_ref)
            if source_disk_path is None or not source_disk_path.is_file():
                raise InvalidProvenanceError(
                    f"Source audio store ref '{provenance.source_store_ref}' does not exist on disk/store (resolved: {source_disk_path}).",
                    code="SOURCE_REF_NOT_FOUND"
                )

            # Verify source disk bytes hash
            actual_source_disk_sha = hashlib.sha256(source_disk_path.read_bytes()).hexdigest()
            if actual_source_disk_sha.lower() != s_sha.lower():
                raise InvalidProvenanceError(
                    f"Source audio store ref '{provenance.source_store_ref}' hash mismatch: declared '{s_sha}' != actual on disk '{actual_source_disk_sha}'",
                    code="SOURCE_STORE_HASH_MISMATCH"
                )

            # Resolve canonical store ref on disk
            canon_disk_path = self.resolve_store_ref(provenance.canonical_store_ref)
            if canon_disk_path is None or not canon_disk_path.is_file():
                raise InvalidProvenanceError(
                    f"Canonical audio store ref '{provenance.canonical_store_ref}' does not exist on disk/store (resolved: {canon_disk_path}).",
                    code="CANONICAL_REF_NOT_FOUND"
                )

            # Verify canonical disk bytes hash
            actual_canon_disk_sha = hashlib.sha256(canon_disk_path.read_bytes()).hexdigest()
            if actual_canon_disk_sha.lower() != provenance.canonical_sha256.lower():
                raise InvalidProvenanceError(
                    f"Canonical audio store ref '{provenance.canonical_store_ref}' hash mismatch: declared '{provenance.canonical_sha256}' != actual on disk '{actual_canon_disk_sha}'",
                    code="CANONICAL_STORE_HASH_MISMATCH"
                )
            if actual_canon_disk_sha.lower() != actual_canonical_sha256.lower():
                raise InvalidProvenanceError(
                    f"Canonical store ref bytes hash '{actual_canon_disk_sha}' does not match in-memory canonical bytes '{actual_canonical_sha256}'",
                    code="CANONICAL_BYTES_STORE_MISMATCH"
                )

            # Conversion vs Identity checks
            if provenance.conversion_applied or (provenance.source_store_ref != provenance.canonical_store_ref):
                if not provenance.canonicalization_run_id or not str(provenance.canonicalization_run_id).strip():
                    raise InvalidProvenanceError(
                        "Non-identity audio conversion lacks trusted canonicalization run ID evidence.",
                        code="UNTRUSTED_CONVERSION_EVIDENCE"
                    )
                # Resolve authoritative canonicalization run record
                run_rec_path = self.resolve_run_record(provenance.canonicalization_run_id)
                if run_rec_path is None or not run_rec_path.is_file():
                    raise InvalidProvenanceError(
                        f"Canonicalization run ID '{provenance.canonicalization_run_id}' cannot be resolved to an authoritative run record.",
                        code="CANONICALIZATION_RUN_NOT_FOUND"
                    )
                try:
                    run_rec_data = json.loads(run_rec_path.read_text(encoding="utf-8"))
                except Exception as e:
                    raise InvalidProvenanceError(
                        f"Failed to parse canonicalization run record '{run_rec_path}': {e}",
                        code="CANONICALIZATION_RUN_CORRUPT"
                    )

                # Bindings: source_sha256, canonical_sha256, source_store_ref, canonical_store_ref, conversion_applied
                r_src_sha = run_rec_data.get("source_sha256") or run_rec_data.get("source_audio_sha256")
                r_canon_sha = run_rec_data.get("canonical_sha256") or run_rec_data.get("canonical_audio_sha256")
                r_src_ref = run_rec_data.get("source_store_ref") or run_rec_data.get("source_audio_store_ref")
                r_canon_ref = run_rec_data.get("canonical_store_ref") or run_rec_data.get("canonical_audio_store_ref")
                r_conv = run_rec_data.get("conversion_applied")

                if not r_src_sha or r_src_sha.lower() != s_sha.lower():
                    raise InvalidProvenanceError(
                        f"Canonicalization run record '{provenance.canonicalization_run_id}' binds divergent source SHA-256: '{r_src_sha}' != '{s_sha}'",
                        code="RUN_RECORD_BINDING_MISMATCH"
                    )
                if not r_canon_sha or r_canon_sha.lower() != actual_canonical_sha256.lower():
                    raise InvalidProvenanceError(
                        f"Canonicalization run record '{provenance.canonicalization_run_id}' binds divergent canonical SHA-256: '{r_canon_sha}' != '{actual_canonical_sha256}'",
                        code="RUN_RECORD_BINDING_MISMATCH"
                    )
                if not r_src_ref or r_src_ref.strip() != provenance.source_store_ref.strip():
                    raise InvalidProvenanceError(
                        f"Canonicalization run record '{provenance.canonicalization_run_id}' binds divergent source store ref: '{r_src_ref}' != '{provenance.source_store_ref}'",
                        code="RUN_RECORD_BINDING_MISMATCH"
                    )
                if not r_canon_ref or r_canon_ref.strip() != provenance.canonical_store_ref.strip():
                    raise InvalidProvenanceError(
                        f"Canonicalization run record '{provenance.canonicalization_run_id}' binds divergent canonical store ref: '{r_canon_ref}' != '{provenance.canonical_store_ref}'",
                        code="RUN_RECORD_BINDING_MISMATCH"
                    )
                if r_conv is None or bool(r_conv) is not True:
                    raise InvalidProvenanceError(
                        f"Canonicalization run record '{provenance.canonicalization_run_id}' binds divergent conversion state: {r_conv} != {provenance.conversion_applied}",
                        code="RUN_RECORD_BINDING_MISMATCH"
                    )
            else:
                # Identity check
                if s_sha != actual_canonical_sha256:
                    raise InvalidProvenanceError(
                        f"Identity provenance violation: source_audio_sha256 '{s_sha}' does not match "
                        f"canonical bytes '{actual_canonical_sha256}' and no conversion was declared.",
                        code="PROVENANCE_IDENTITY_MISMATCH"
                    )
                if provenance.canonicalization_run_id and str(provenance.canonicalization_run_id).strip():
                    run_rec_path = self.resolve_run_record(provenance.canonicalization_run_id)
                    if run_rec_path is None or not run_rec_path.is_file():
                        raise InvalidProvenanceError(
                            f"Canonicalization run ID '{provenance.canonicalization_run_id}' cannot be resolved to an authoritative run record.",
                            code="CANONICALIZATION_RUN_NOT_FOUND"
                        )
                    try:
                        run_rec_data = json.loads(run_rec_path.read_text(encoding="utf-8"))
                    except Exception as e:
                        raise InvalidProvenanceError(
                            f"Failed to parse canonicalization run record '{run_rec_path}': {e}",
                            code="CANONICALIZATION_RUN_CORRUPT"
                        )
                    if not isinstance(run_rec_data, dict) or not run_rec_data:
                        raise InvalidProvenanceError(
                            f"Canonicalization run record '{provenance.canonicalization_run_id}' is empty or not a valid JSON object.",
                            code="RUN_RECORD_BINDING_MISMATCH"
                        )
                    r_src_sha = run_rec_data.get("source_sha256") or run_rec_data.get("source_audio_sha256")
                    r_canon_sha = run_rec_data.get("canonical_sha256") or run_rec_data.get("canonical_audio_sha256")
                    r_conv = run_rec_data.get("conversion_applied")
                    if not r_src_sha or r_src_sha.lower() != s_sha.lower():
                        raise InvalidProvenanceError(
                            f"Canonicalization run record '{provenance.canonicalization_run_id}' missing or divergent source SHA-256: '{r_src_sha}' != '{s_sha}'.",
                            code="RUN_RECORD_BINDING_MISMATCH"
                        )
                    if not r_canon_sha or r_canon_sha.lower() != actual_canonical_sha256.lower():
                        raise InvalidProvenanceError(
                            f"Canonicalization run record '{provenance.canonicalization_run_id}' missing or divergent canonical SHA-256: '{r_canon_sha}' != '{actual_canonical_sha256}'.",
                            code="RUN_RECORD_BINDING_MISMATCH"
                        )
                    if r_conv is None or bool(r_conv) is not False:
                        raise InvalidProvenanceError(
                            f"Canonicalization run record '{provenance.canonicalization_run_id}' binds divergent conversion state: {r_conv} != False.",
                            code="RUN_RECORD_BINDING_MISMATCH"
                        )
                    r_src_ref = run_rec_data.get("source_store_ref") or run_rec_data.get("source_audio_store_ref")
                    r_canon_ref = run_rec_data.get("canonical_store_ref") or run_rec_data.get("canonical_audio_store_ref")
                    if r_src_ref and r_src_ref.strip() != provenance.source_store_ref.strip():
                        raise InvalidProvenanceError(
                            f"Canonicalization run record '{provenance.canonicalization_run_id}' binds divergent source store ref: '{r_src_ref}' != '{provenance.source_store_ref}'.",
                            code="RUN_RECORD_BINDING_MISMATCH"
                        )
                    if r_canon_ref and r_canon_ref.strip() != provenance.canonical_store_ref.strip():
                        raise InvalidProvenanceError(
                            f"Canonicalization run record '{provenance.canonicalization_run_id}' binds divergent canonical store ref: '{r_canon_ref}' != '{provenance.canonical_store_ref}'.",
                            code="RUN_RECORD_BINDING_MISMATCH"
                        )

            final_src_sha = s_sha
            final_src_ref = provenance.source_store_ref
            final_canon_ref = provenance.canonical_store_ref
            final_conversion = provenance.conversion_applied
            canon_run_id = provenance.canonicalization_run_id
            # Authenticated by on-disk verification:
            provenance_status = "VERIFIED"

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

            # Strict disk validation for non-memory store references in loose caller path
            if source_audio_store_ref and not source_audio_store_ref.startswith("memory://"):
                s_disk = self.resolve_store_ref(source_audio_store_ref)
                if s_disk is None or not s_disk.is_file():
                    raise InvalidProvenanceError(
                        f"Source audio store ref '{source_audio_store_ref}' does not exist on disk/store or is untrusted.",
                        code="SOURCE_REF_NOT_FOUND"
                    )
                if source_audio_sha256 is not None:
                    actual_s_disk_sha = hashlib.sha256(s_disk.read_bytes()).hexdigest()
                    if actual_s_disk_sha.lower() != s_sha.lower():
                        raise InvalidProvenanceError(
                            f"Source audio store ref '{source_audio_store_ref}' hash mismatch: declared '{s_sha}' != actual on disk '{actual_s_disk_sha}'",
                            code="SOURCE_STORE_HASH_MISMATCH"
                        )

            if canonical_audio_store_ref and not canonical_audio_store_ref.startswith("memory://"):
                c_disk = self.resolve_store_ref(canonical_audio_store_ref)
                if c_disk is None or not c_disk.is_file():
                    raise InvalidProvenanceError(
                        f"Canonical audio store ref '{canonical_audio_store_ref}' does not exist on disk/store or is untrusted.",
                        code="CANONICAL_REF_NOT_FOUND"
                    )
                actual_c_disk_sha = hashlib.sha256(c_disk.read_bytes()).hexdigest()
                if actual_c_disk_sha.lower() != actual_canonical_sha256.lower():
                    raise InvalidProvenanceError(
                        f"Canonical audio store ref '{canonical_audio_store_ref}' hash mismatch: declared '{actual_canonical_sha256}' != actual on disk '{actual_c_disk_sha}'",
                        code="CANONICAL_STORE_HASH_MISMATCH"
                    )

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
        """Persists append-only pronunciation analysis JSON artifact without overwriting.
        
        Guarantees:
        - Atomic exclusive creation ('xb' mode).
        - If base 'pronunciation_analysis.json' exists, attempts revisioned files:
          'pronunciation_analysis_rev_{timestamp}.json', followed by collision sequence
          'pronunciation_analysis_rev_{timestamp}_{seq}.json' if collisions occur.
        - Existing files are NEVER overwritten or truncated.
        """
        target_dir = self.evidence_base_dir / result.pronunciation_analysis_id
        target_dir.mkdir(parents=True, exist_ok=True)

        payload_bytes = json.dumps(result.to_dict(), ensure_ascii=False, indent=2).encode("utf-8")

        # 1. Attempt writing base file exclusively
        base_file = target_dir / "pronunciation_analysis.json"
        try:
            with open(base_file, "xb") as f:
                f.write(payload_bytes)
            return base_file
        except FileExistsError:
            pass

        # 2. Base exists: generate revisioned files exclusively
        now_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
        seq = 1
        while True:
            suffix = f"_{seq}" if seq > 1 else ""
            rev_file = target_dir / f"pronunciation_analysis_rev_{now_ts}{suffix}.json"
            try:
                with open(rev_file, "xb") as f:
                    f.write(payload_bytes)
                return rev_file
            except FileExistsError:
                seq += 1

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
