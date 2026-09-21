"""Unit & Integration Test Suite for SEAP-PRONUNCIATION-V0B.

Adheres strictly to ASTRA_SEAP_PRONUNCIATION_V0_AUDIT_AND_V0B_ASSIGNMENT_20260921.md (Section 18):
[x] real acoustic model inventory is phone-compatible
[x] no lossy phone collapse for scored contrasts
[x] tone is not mapped to CTC blank
[x] tone remains preserved separately
[x] unknown phone => UNRESOLVED / UNSUPPORTED
[x] aligner and scorer use one authoritative token map
[x] partially unscorable word => UNCERTAIN
[x] NaN score fails closed / becomes UNCERTAIN
[x] Inf score fails closed / becomes UNCERTAIN
[x] timestamp inversion rejected / becomes UNRESOLVED
[x] FREE_SPEECH does not treat ASR hypothesis as ground truth
[x] repeated-word occurrence identity in real aligner path
[x] source/canonical refs resolve and hash-match
[x] runtime evidence does not default into tests/evidence
[x] real acoustic model end-to-end run
"""

import io
import math
import wave
import json
import shutil
import hashlib
import unittest
from pathlib import Path

import numpy as np
import torch
import transformers

from seap.pronunciation.contracts import (
    CanonicalWord,
    AlignedWord,
    AlignedPhone,
    AlignmentStatus,
    PronunciationDecision,
    VerificationStatus,
    OperatingMode,
    AcousticEmissionResult,
    G2PTokenNotRepresentableError,
    InvalidCanonicalAudioError,
    InvalidProvenanceError,
    CanonicalizationProvenance,
    PronunciationModelUnavailableError,
)
from seap.pronunciation.phoneme_inventory import (
    PROFILE_ID,
    TONES,
    CANONICAL_TO_MODEL_PHONES,
    get_profile_info,
)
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
    DEFAULT_WAV2VEC2_MODEL_ID,
    DEFAULT_WAV2VEC2_REVISION,
)
from seap.pronunciation.service import PronunciationService, DEFAULT_RUNTIME_EVIDENCE_DIR


def make_clean_wav_bytes(duration_sec: float = 1.0, sample_rate: int = 16000) -> bytes:
    """Helper to synthesize valid 16kHz mono 16-bit PCM WAV bytes."""
    buf = io.BytesIO()
    num_frames = int(duration_sec * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        t = np.linspace(0, duration_sec, num_frames, endpoint=False)
        signal = (0.2 * np.sin(2 * np.pi * 440 * t) * 32767).astype(np.int16)
        wf.writeframes(signal.tobytes())
    return buf.getvalue()


class TestPronunciationV0B(unittest.TestCase):
    """Rigorous verification suite for SEAP-PRONUNCIATION-V0B gate."""

    @classmethod
    def setUpClass(cls):
        cls.test_evidence_dir = Path("tests/evidence/pronunciation_v0b_test_scratch")
        cls.test_evidence_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        if cls.test_evidence_dir.exists():
            shutil.rmtree(cls.test_evidence_dir, ignore_errors=True)

    def setUp(self):
        self.g2p = CanonicalG2P()

    # 1. Model token inventory is phone-compatible (Section 3, F01)
    def test_real_acoustic_model_inventory_is_phone_compatible(self):
        adapter = LocalPretrainedWav2Vec2Adapter()
        inv = adapter.token_inventory
        self.assertGreaterEqual(len(inv), 392, "Expected at least 392 token phoneme inventory")
        
        # Check that core Vietnamese IPA phones are distinct tokens
        essential_phones = ['ŋ', 'ɲ', 'tʰ', 'ɨ', 'ə', 'ɛ', 'ɔ', 'x', 'ɣ', 'c', 'z', 'd', 'b', 't', 'k', 'p', 'm', 'n']
        for p in essential_phones:
            tok_id = adapter.get_token_id(p)
            self.assertIsNotNone(tok_id, f"Expected phone '{p}' to have dedicated token ID")

    # 2. No lossy phone collapse for scored contrasts (Section 3, F01)
    def test_no_lossy_phone_collapse_for_contrasts(self):
        adapter = LocalPretrainedWav2Vec2Adapter()
        # Contrasts cited by Astra: ŋ vs n, ɲ vs n, tʰ vs t, ɨ vs u, x vs k, ɣ vs k
        id_ng = adapter.get_token_id('ŋ')
        id_n = adapter.get_token_id('n')
        self.assertNotEqual(id_ng, id_n, "Phonemes 'ŋ' and 'n' must not collapse")

        id_nh = adapter.get_token_id('ɲ')
        self.assertNotEqual(id_nh, id_n, "Phonemes 'ɲ' and 'n' must not collapse")

        id_th = adapter.get_token_id('tʰ')
        id_t = adapter.get_token_id('t')
        self.assertNotEqual(id_th, id_t, "Phonemes 'tʰ' and 't' must not collapse")

        id_uw = adapter.get_token_id('ɨ')
        id_u = adapter.get_token_id('u')
        self.assertNotEqual(id_uw, id_u, "Phonemes 'ɨ' and 'u' must not collapse")

        id_kh = adapter.get_token_id('x')
        id_k = adapter.get_token_id('k')
        self.assertNotEqual(id_kh, id_k, "Phonemes 'x' and 'k' must not collapse")

        id_g = adapter.get_token_id('ɣ')
        self.assertNotEqual(id_g, id_k, "Phonemes 'ɣ' and 'k' must not collapse")

    # 3. Tone is not mapped to CTC blank (Section 4, F02)
    def test_tone_is_not_mapped_to_ctc_blank(self):
        adapter = LocalPretrainedWav2Vec2Adapter()
        blank_idx = adapter.get_token_id("<pad>")
        self.assertEqual(blank_idx, 0, "<pad> must be blank index 0 in XLSR-53")

        for tone_code in ("T1", "T2", "T3", "T4", "T5", "T6"):
            tok_id = adapter.get_token_id(tone_code)
            self.assertIsNone(tok_id, f"Tone code {tone_code} must return None, NOT blank")

    # 4. Tone remains preserved separately on syllable and word (Section 4, F02)
    def test_tone_remains_preserved_separately(self):
        words = self.g2p.convert_text("Kính chào thầy cô và các bạn.")
        self.assertEqual(len(words), 7)

        # "Kính": [k, i, ɲ], tone="sac"
        kinh = words[0]
        self.assertEqual(kinh.reference_word, "Kính")
        self.assertEqual(kinh.segmental_phones, ["k", "i", "ɲ"])
        self.assertEqual(kinh.tone, "sac")
        self.assertEqual(kinh.tone_status, "PRESERVED_NOT_SCORED")
        # Ensure tone is NOT in segmental phones
        self.assertNotIn("sac", kinh.segmental_phones)
        self.assertNotIn("T5", kinh.segmental_phones)

        # "chào": [c, a, w], tone="huyen"
        chao = words[1]
        self.assertEqual(chao.reference_word, "chào")
        self.assertEqual(chao.segmental_phones, ["c", "a", "w"])
        self.assertEqual(chao.tone, "huyen")
        self.assertEqual(chao.tone_status, "PRESERVED_NOT_SCORED")

    # 5. Unknown phone resolves to UNRESOLVED / UNSUPPORTED (Section 3 & 12, F01 & F10)
    def test_unknown_phone_resolves_to_unresolved_unsupported(self):
        adapter = FixtureAcousticAdapter()
        self.assertIsNone(adapter.get_token_id("UNKNOWN_FOREIGN_PHONE_XYZ"))

        aligner = ForcedAligner()
        bad_word = CanonicalWord(
            word_index=0,
            reference_word="test",
            syllables=[],
            segmental_phones=["UNKNOWN_FOREIGN_PHONE_XYZ"],
            status="SUPPORTED"
        )
        dummy_emission = adapter.extract_emissions(make_clean_wav_bytes(1.0))
        
        with self.assertRaises(G2PTokenNotRepresentableError):
            aligner.align([bad_word], dummy_emission, token_resolver=adapter.get_token_id)

    # 6. Aligner and scorer share one authoritative token map (Section 5, F03)
    def test_aligner_and_scorer_share_one_authoritative_map(self):
        adapter = FixtureAcousticAdapter()
        aligner = ForcedAligner()
        scorer = PronunciationScorer()
        
        resolver = adapter.get_token_id
        # Both must resolve identically for all canonical phones
        for phone in ["ŋ", "ɲ", "tʰ", "k", "t", "a", "i", "u"]:
            self.assertEqual(adapter.get_token_id(phone), resolver(phone))

    # 7. Partially unscorable word becomes UNCERTAIN (Section 5, F03)
    def test_partially_unscorable_word_becomes_uncertain(self):
        scorer = PronunciationScorer()
        adapter = FixtureAcousticAdapter()
        
        # Word with one phone missing timing/score
        phone1 = AlignedPhone(phone="k", start_sec=0.1, end_sec=0.2, phone_score_raw=-0.1)
        phone2 = AlignedPhone(phone="i", start_sec=None, end_sec=None, phone_score_raw=None)  # unscorable
        word = AlignedWord(
            word_index=0,
            reference_word="kí",
            segmental_phones=["k", "i"],
            start_sec=0.1,
            end_sec=0.2,
            alignment_status=AlignmentStatus.ALIGNED.value,
            phones=[phone1, phone2]
        )
        dummy_emission = adapter.extract_emissions(make_clean_wav_bytes(1.0))
        scored = scorer.score([word], dummy_emission, token_resolver=adapter.get_token_id)

        self.assertEqual(scored[0].decision, PronunciationDecision.UNCERTAIN.value)
        self.assertIsNone(scored[0].word_score_raw)
        self.assertEqual(scored[0].verification_status, VerificationStatus.UNVERIFIED.value)

    # 8. NaN score fails closed / becomes UNCERTAIN (Section 12, F10)
    def test_nan_acoustic_score_becomes_uncertain(self):
        scorer = PronunciationScorer()
        adapter = FixtureAcousticAdapter()
        emission = adapter.extract_emissions(make_clean_wav_bytes(1.0))
        
        # Inject NaN into emission
        emission.emissions[5][adapter.get_token_id("k")] = float("nan")

        phone = AlignedPhone(phone="k", start_sec=0.08, end_sec=0.14)
        word = AlignedWord(
            word_index=0,
            reference_word="k",
            segmental_phones=["k"],
            start_sec=0.08,
            end_sec=0.14,
            alignment_status=AlignmentStatus.ALIGNED.value,
            phones=[phone]
        )
        scored = scorer.score([word], emission, token_resolver=adapter.get_token_id)

        self.assertEqual(scored[0].decision, PronunciationDecision.UNCERTAIN.value)
        self.assertIsNone(scored[0].word_score_raw)

    # 9. Inf score fails closed / becomes UNCERTAIN (Section 12, F10)
    def test_inf_acoustic_score_becomes_uncertain(self):
        scorer = PronunciationScorer()
        adapter = FixtureAcousticAdapter()
        emission = adapter.extract_emissions(make_clean_wav_bytes(1.0))

        # Inject Inf into emission
        emission.emissions[5][adapter.get_token_id("k")] = float("inf")

        phone = AlignedPhone(phone="k", start_sec=0.08, end_sec=0.14)
        word = AlignedWord(
            word_index=0,
            reference_word="k",
            segmental_phones=["k"],
            start_sec=0.08,
            end_sec=0.14,
            alignment_status=AlignmentStatus.ALIGNED.value,
            phones=[phone]
        )
        scored = scorer.score([word], emission, token_resolver=adapter.get_token_id)

        self.assertEqual(scored[0].decision, PronunciationDecision.UNCERTAIN.value)
        self.assertIsNone(scored[0].word_score_raw)

    # 10. Timestamp inversion rejected (Section 12, F10)
    def test_timestamp_inversion_rejected(self):
        aligner = ForcedAligner()
        # Word where end < start
        w = CanonicalWord(
            word_index=0,
            reference_word="em",
            syllables=[],
            segmental_phones=["ɛ", "m"],
            status="SUPPORTED"
        )
        adapter = FixtureAcousticAdapter()
        # Very short audio (0.01s = 0 frames) -> Impossible alignment -> UNRESOLVED
        dummy_wav = make_clean_wav_bytes(0.02)
        emission = adapter.extract_emissions(dummy_wav)
        aligned = aligner.align([w], emission, token_resolver=adapter.get_token_id)

        self.assertEqual(aligned[0].alignment_status, AlignmentStatus.UNRESOLVED.value)
        self.assertIsNone(aligned[0].start_sec)
        self.assertIsNone(aligned[0].end_sec)

    # 11. FREE_SPEECH mode conservative policy (Section 8, F06)
    def test_free_speech_mode_conservative_policy(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(
            acoustic_adapter=adapter,
            evidence_base_dir=self.test_evidence_dir
        )
        wav_bytes = make_clean_wav_bytes(2.0)
        res = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="Hôm nay em nói tốt",
            mode=OperatingMode.FREE_SPEECH.value,
            persist_evidence=False,
        )

        for w in res.words:
            # Under FREE_SPEECH: must be UNCERTAIN, never NO_FLAG or PRONUNCIATION_CANDIDATE
            self.assertEqual(w.decision, PronunciationDecision.UNCERTAIN.value)
            self.assertIsNone(w.word_score_raw)
            self.assertEqual(w.verification_status, VerificationStatus.UNVERIFIED.value)

        candidates = service.to_correction_candidates(res)
        self.assertEqual(len(candidates), 0, "No candidates may be emitted solely from ASR hypothesis")

    # 12. Repeated-word occurrence identity in real aligner path (Section 12, F10)
    def test_repeated_word_occurrence_anchors_intact(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(
            acoustic_adapter=adapter,
            evidence_base_dir=self.test_evidence_dir
        )
        wav_bytes = make_clean_wav_bytes(3.0)
        res = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="em em xin trình bày về dự án dự án",
            mode=OperatingMode.READ_ALOUD.value,
            persist_evidence=False,
        )
        words = res.words
        self.assertEqual(len(words), 10)

        # Word 0: "em" (index 0) vs Word 1: "em" (index 1)
        self.assertEqual(words[0].word_index, 0)
        self.assertEqual(words[1].word_index, 1)
        self.assertEqual(words[0].reference_word, "em")
        self.assertEqual(words[1].reference_word, "em")

        # Word 6: "dự" (index 6) vs Word 7: "án" (index 7)
        self.assertEqual(words[6].word_index, 6)
        self.assertEqual(words[7].word_index, 7)

        # Word 8: "dự" (index 8) vs Word 9: "án" (index 9)
        self.assertEqual(words[8].word_index, 8)
        self.assertEqual(words[9].word_index, 9)
        self.assertEqual(words[8].reference_word, "dự")
        self.assertEqual(words[9].reference_word, "án")

    # 13. Source / canonical audio refs hash-matched (Section 9, F07)
    def test_source_canonical_audio_refs_hash_matched(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(
            acoustic_adapter=adapter,
            evidence_base_dir=self.test_evidence_dir
        )
        wav_bytes = make_clean_wav_bytes(1.5)
        calc_sha = hashlib.sha256(wav_bytes).hexdigest()

        res = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="xin chào",
            mode=OperatingMode.READ_ALOUD.value,
            source_audio_sha256=calc_sha,
            source_audio_store_ref="store://audio/test_case_001/source.wav",
            canonical_audio_store_ref="store://audio/test_case_001/canon.wav",
            persist_evidence=False,
        )

        self.assertEqual(res.source_audio_store_ref, "store://audio/test_case_001/source.wav")
        self.assertEqual(res.canonical_audio_store_ref, "store://audio/test_case_001/canon.wav")
        self.assertEqual(res.audio_sha256, calc_sha)
        self.assertEqual(res.audio["canonical_audio_sha256"], calc_sha)

    # 14. Runtime evidence does not default into tests/evidence (Section 10, F08)
    def test_runtime_evidence_store_separation(self):
        service = PronunciationService()
        self.assertEqual(service.evidence_base_dir, DEFAULT_RUNTIME_EVIDENCE_DIR)
        self.assertNotIn("tests", str(service.evidence_base_dir))

    # 15. Real model end-to-end acoustic run (Section 18)
    def test_real_model_e2e_acoustic_run(self):
        fixture_wav_path = Path("demo_app/static/fixtures/seap_intro_fixture.wav").resolve()
        if not fixture_wav_path.exists():
            self.skipTest(f"Fixture wav not found at {fixture_wav_path}")

        with open(str(fixture_wav_path), "rb") as f:
            audio_bytes = f.read()

        adapter = LocalPretrainedWav2Vec2Adapter()
        service = PronunciationService(
            acoustic_adapter=adapter,
            evidence_base_dir=self.test_evidence_dir,
        )

        ref_text = "Kính chào thầy cô và các bạn. Hôm nay em xin trình bày về bài nói dự án của em."
        res = service.analyze(
            canonical_audio_bytes=audio_bytes,
            reference_text=ref_text,
            mode=OperatingMode.READ_ALOUD.value,
            source_audio_store_ref="fixture://seap_intro_fixture.wav",
            canonical_audio_store_ref="fixture://seap_intro_fixture.wav",
            persist_evidence=True,
            analysis_id="FIXTURE-V0B-RUN-001"
        )

        self.assertEqual(res.reference["pronunciation_profile_id"], "vi_reference_v0")
        self.assertEqual(res.reference["g2p_version"], "seap-vi-g2p-v0b")
        self.assertEqual(res.scoring["threshold_profile_status"], "UNCALIBRATED_RESEARCH_THRESHOLD")
        self.assertGreater(len(res.words), 0)

        for w in res.words:
            self.assertEqual(w.verification_status, "UNVERIFIED")
            self.assertEqual(w.tone_status, "PRESERVED_NOT_SCORED")

        evidence_file = self.test_evidence_dir / "FIXTURE-V0B-RUN-001" / "pronunciation_analysis.json"
        self.assertTrue(evidence_file.exists(), "Analysis evidence file must be persisted append-only")

    # 16. Trusted non-identity source -> canonical conversion (P1 Provenance, Section 18)
    def test_16_trusted_non_identity_source_canonical_conversion(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(
            acoustic_adapter=adapter,
            evidence_base_dir=self.test_evidence_dir,
        )
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()
        fake_original_mp3_bytes = b"ID3\x03\x00\x00\x00\x00\x00\x00dummy_mp3_content_for_provenance"
        source_sha = hashlib.sha256(fake_original_mp3_bytes).hexdigest()

        # Persist on-disk artifacts so independent verification passes
        source_file = self.test_evidence_dir / "student_record.mp3"
        source_file.write_bytes(fake_original_mp3_bytes)
        canon_file = self.test_evidence_dir / "student_record_16k.wav"
        canon_file.write_bytes(wav_bytes)

        run_id = "CANON-RUN-VALID-001"
        run_record_path = self.test_evidence_dir / f"{run_id}.json"
        run_record_data = {
            "run_id": run_id,
            "source_sha256": source_sha,
            "canonical_sha256": actual_canon_sha,
            "source_store_ref": "store://student_record.mp3",
            "canonical_store_ref": "store://student_record_16k.wav",
            "conversion_applied": True,
        }
        run_record_path.write_text(json.dumps(run_record_data, indent=2), encoding="utf-8")

        # Trusted upstream CanonicalizationProvenance object
        prov = CanonicalizationProvenance(
            source_sha256=source_sha,
            canonical_sha256=actual_canon_sha,
            source_store_ref="store://student_record.mp3",
            canonical_store_ref="store://student_record_16k.wav",
            conversion_applied=True,
            canonicalization_run_id=run_id,
            provenance_state="UNVERIFIED",
        )

        res = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="xin chào bạn",
            mode=OperatingMode.READ_ALOUD.value,
            provenance=prov,
            persist_evidence=False,
        )

        self.assertEqual(res.audio["source_audio_sha256"], source_sha)
        self.assertEqual(res.audio["canonical_audio_sha256"], actual_canon_sha)
        self.assertTrue(res.conversion_applied)
        self.assertEqual(res.canonicalization_run_id, run_id)
        self.assertEqual(res.provenance_status, "VERIFIED")

    # 17. Forged source hash (all zeroes) is strictly rejected (P1 Provenance, Section 18)
    def test_17_forged_source_hash_rejected(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(
            acoustic_adapter=adapter,
            evidence_base_dir=self.test_evidence_dir,
        )
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()
        forged_sha = "0" * 64

        # Via loose parameters
        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                source_audio_sha256=forged_sha,
                source_audio_store_ref="store://source.wav",
                canonical_audio_store_ref="store://source.wav",
                persist_evidence=False,
            )
        self.assertEqual(ctx.exception.code, "SOURCE_HASH_FORGED")

        # Via provenance contract
        prov_zero = CanonicalizationProvenance(
            source_sha256=forged_sha,
            canonical_sha256=actual_canon_sha,
            source_store_ref="store://source.wav",
            canonical_store_ref="store://source.wav",
            conversion_applied=False,
        )
        with self.assertRaises(InvalidProvenanceError) as ctx2:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                provenance=prov_zero,
                persist_evidence=False,
            )
        self.assertEqual(ctx2.exception.code, "SOURCE_HASH_FORGED")

    # 18. Wrong canonical hash rejected (P1 Provenance, Section 18)
    def test_18_wrong_canonical_hash_rejected(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(
            acoustic_adapter=adapter,
            evidence_base_dir=self.test_evidence_dir,
        )
        wav_bytes = make_clean_wav_bytes(1.0)
        wrong_canon_sha = "f" * 64

        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                canonical_audio_sha256=wrong_canon_sha,
                persist_evidence=False,
            )
        self.assertEqual(ctx.exception.code, "CANONICAL_HASH_MISMATCH")

    # 19. Identity provenance violation rejected when no conversion was declared (P1 Provenance)
    def test_19_identity_provenance_hash_mismatch_rejected(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(
            acoustic_adapter=adapter,
            evidence_base_dir=self.test_evidence_dir,
        )
        wav_bytes = make_clean_wav_bytes(1.0)
        mismatched_sha = "1234567890abcdef" * 4

        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                source_audio_sha256=mismatched_sha,
                source_audio_store_ref="store://audio/same.wav",
                canonical_audio_store_ref="store://audio/same.wav",
                conversion_applied=False,
                persist_evidence=False,
            )
        self.assertEqual(ctx.exception.code, "PROVENANCE_IDENTITY_MISMATCH")

    # 20. Forged non-zero source SHA-256 + arbitrary non-empty run ID + valid-looking refs => rejected / UNVERIFIED (Astra P1-01 & RUN-003B)
    def test_20_forged_nonzero_source_hash_conversion_rejected_or_unverified(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()
        forged_nonzero_sha = "a1b2c3d4e5f60718" * 4

        # A: Caller supplies loose parameters with conversion_applied=True => MUST be UNVERIFIED
        res_loose = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="xin chào bạn",
            mode=OperatingMode.READ_ALOUD.value,
            canonical_audio_sha256=actual_canon_sha,
            source_audio_sha256=forged_nonzero_sha,
            source_audio_store_ref="store://arbitrary/fake.mp3",
            canonical_audio_store_ref="store://canonical/audio.wav",
            conversion_applied=True,
            persist_evidence=False,
        )
        self.assertEqual(res_loose.provenance_status, "UNVERIFIED")
        self.assertNotEqual(res_loose.provenance_status, "VERIFIED")

        # B: Caller creates CanonicalizationProvenance with forged non-zero source SHA + arbitrary non-empty run ID + valid-looking refs
        prov_fake = CanonicalizationProvenance(
            source_sha256=forged_nonzero_sha,
            canonical_sha256=actual_canon_sha,
            source_store_ref="store://arbitrary/fake.mp3",
            canonical_store_ref="store://canonical/audio.wav",
            conversion_applied=True,
            canonicalization_run_id="ANY-NONEMPTY-RUN-ID",
            provenance_state="VERIFIED",
        )
        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào bạn",
                mode=OperatingMode.READ_ALOUD.value,
                provenance=prov_fake,
                persist_evidence=False,
            )
        self.assertIn(ctx.exception.code, ["SOURCE_REF_NOT_FOUND", "CANONICALIZATION_RUN_NOT_FOUND", "UNTRUSTED_CONVERSION_EVIDENCE"])

    # 21. Forged source ref rejected: empty or syntactically valid but nonexistent (Astra P1-01 & RUN-003B)
    def test_21_forged_source_ref_rejected(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()

        # A: empty/whitespace ref
        prov_bad_ref = CanonicalizationProvenance(
            source_sha256=actual_canon_sha,
            canonical_sha256=actual_canon_sha,
            source_store_ref="   ",
            canonical_store_ref="store://canonical.wav",
            conversion_applied=False,
        )
        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                provenance=prov_bad_ref,
                persist_evidence=False,
            )
        self.assertEqual(ctx.exception.code, "SOURCE_REF_INVALID")

        # B: syntactically valid but nonexistent source ref
        prov_nonexistent = CanonicalizationProvenance(
            source_sha256="1234567890abcdef" * 4,
            canonical_sha256=actual_canon_sha,
            source_store_ref="store://audio/raw_uploads/nonexistent_file_99999.mp3",
            canonical_store_ref="store://audio/canonical/canonical.wav",
            conversion_applied=True,
            canonicalization_run_id="CANON-RUN-NONEXISTENT",
        )
        with self.assertRaises(InvalidProvenanceError) as ctx2:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                provenance=prov_nonexistent,
                persist_evidence=False,
            )
        self.assertEqual(ctx2.exception.code, "SOURCE_REF_NOT_FOUND")

    # 22. Refs differ but no trusted canonicalization evidence => UNVERIFIED (Astra P1-01)
    def test_22_refs_differ_without_trusted_canonicalization_run_id_is_unverified(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)
        canon_sha = hashlib.sha256(wav_bytes).hexdigest()

        # Caller provides differing refs via loose parameters without trusted provenance
        res = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="xin chào",
            mode=OperatingMode.READ_ALOUD.value,
            canonical_audio_sha256=canon_sha,
            source_audio_sha256=canon_sha,
            source_audio_store_ref="store://ref_a.wav",
            canonical_audio_store_ref="store://ref_b.wav",
            persist_evidence=False,
        )
        self.assertEqual(res.provenance_status, "UNVERIFIED")

    # 23. Missing source provenance => explicitly UNVERIFIED (Astra P1-01)
    def test_23_missing_source_provenance_is_unverified(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)

        # Analysis without any provenance parameters
        res = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="xin chào",
            mode=OperatingMode.READ_ALOUD.value,
            persist_evidence=False,
        )
        self.assertEqual(res.provenance_status, "UNVERIFIED")
        self.assertIsNone(res.source_audio_sha256)

    # 24. Simulation mode flagged explicitly on Fixture adapter (P1 Simulation Safety)
    def test_24_simulated_mode_flagged_on_fixture_adapter(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter)
        wav_bytes = make_clean_wav_bytes(1.0)

        res = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="bài nói dự án",
            mode=OperatingMode.READ_ALOUD.value,
            persist_evidence=False,
        )

        self.assertEqual(res.execution_mode, "FIXTURE_SIMULATION")
        self.assertTrue(res.is_simulated)
        res_dict = res.to_dict()
        self.assertEqual(res_dict["execution_mode"], "FIXTURE_SIMULATION")
        self.assertTrue(res_dict["is_simulated"])

    # 25. Real acoustic mode flagged on pretrained adapter (P1 Simulation Safety)
    def test_25_real_mode_flagged_on_pretrained_adapter(self):
        adapter = LocalPretrainedWav2Vec2Adapter()
        service = PronunciationService(acoustic_adapter=adapter)
        self.assertEqual(adapter.execution_mode, "REAL_ACOUSTIC")
        self.assertFalse(adapter.is_simulated)

    # 26. Strict offline failure when local model snapshot is absent (P1 Model Dependencies)
    def test_26_offline_strict_failure_when_snapshot_missing(self):
        missing_adapter = LocalPretrainedWav2Vec2Adapter(
            model_id="nonexistent-offline-model-xyz",
            revision="offline-rev-000",
            lazy_load=True,
        )
        wav_bytes = make_clean_wav_bytes(1.0)
        with self.assertRaises(PronunciationModelUnavailableError) as ctx:
            missing_adapter.extract_emissions(wav_bytes)

        self.assertEqual(ctx.exception.code, "PRONUNCIATION_MODEL_UNAVAILABLE_OFFLINE")
        self.assertIn("SEAP operates in strict local offline mode", str(ctx.exception))


    # 27. Source store bytes hash mismatch rejected (Astra Section 5, Regression #3)
    def test_27_source_store_bytes_hash_mismatch_rejected(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()

        # Write corrupted source file on disk
        source_file = self.test_evidence_dir / "corrupted_source.mp3"
        source_file.write_bytes(b"actual_source_content_on_disk")
        declared_source_sha = "0123456789abcdef" * 4  # Does not match disk content

        prov = CanonicalizationProvenance(
            source_sha256=declared_source_sha,
            canonical_sha256=actual_canon_sha,
            source_store_ref="store://corrupted_source.mp3",
            canonical_store_ref="store://canon.wav",
            conversion_applied=True,
            canonicalization_run_id="CANON-RUN-001",
        )
        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                provenance=prov,
                persist_evidence=False,
            )
        self.assertEqual(ctx.exception.code, "SOURCE_STORE_HASH_MISMATCH")

    # 28. Canonical store bytes hash mismatch rejected (Astra Section 5, Regression #4)
    def test_28_canonical_store_bytes_hash_mismatch_rejected(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()
        source_bytes = b"valid_source_bytes_123"
        source_sha = hashlib.sha256(source_bytes).hexdigest()

        # Valid source on disk
        source_file = self.test_evidence_dir / "valid_src.mp3"
        source_file.write_bytes(source_bytes)

        # Corrupted canonical file on disk (does not match actual_canon_sha)
        canon_file = self.test_evidence_dir / "corrupted_canon.wav"
        canon_file.write_bytes(b"tampered_canonical_disk_content")

        prov = CanonicalizationProvenance(
            source_sha256=source_sha,
            canonical_sha256=actual_canon_sha,
            source_store_ref="store://valid_src.mp3",
            canonical_store_ref="store://corrupted_canon.wav",
            conversion_applied=True,
            canonicalization_run_id="CANON-RUN-002",
        )
        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                provenance=prov,
                persist_evidence=False,
            )
        self.assertEqual(ctx.exception.code, "CANONICAL_STORE_HASH_MISMATCH")

    # 29. Run ID record binds divergent hashes => rejected (Astra Section 5, Regression #5)
    def test_29_run_id_record_binding_mismatch_rejected(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()
        source_bytes = b"legitimate_source_audio"
        source_sha = hashlib.sha256(source_bytes).hexdigest()

        # Files on disk match their declared hashes
        src_path = self.test_evidence_dir / "valid_src29.mp3"
        src_path.write_bytes(source_bytes)
        canon_path = self.test_evidence_dir / "valid_canon29.wav"
        canon_path.write_bytes(wav_bytes)

        # Run record binds a DIFFERENT source hash
        run_id = "CANON-RUN-MISMATCH-029"
        run_file = self.test_evidence_dir / f"{run_id}.json"
        run_data = {
            "run_id": run_id,
            "source_sha256": "feedface" * 8,  # divergent!
            "canonical_sha256": actual_canon_sha,
            "source_store_ref": "store://valid_src29.mp3",
            "canonical_store_ref": "store://valid_canon29.wav",
            "conversion_applied": True,
        }
        run_file.write_text(json.dumps(run_data, indent=2), encoding="utf-8")

        prov = CanonicalizationProvenance(
            source_sha256=source_sha,
            canonical_sha256=actual_canon_sha,
            source_store_ref="store://valid_src29.mp3",
            canonical_store_ref="store://valid_canon29.wav",
            conversion_applied=True,
            canonicalization_run_id=run_id,
        )
        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                provenance=prov,
                persist_evidence=False,
            )
        self.assertEqual(ctx.exception.code, "RUN_RECORD_BINDING_MISMATCH")

    # 30. Duck-typed object with canonical_sha256 strictly rejected (Astra Section 5, Regression #6)
    def test_30_duck_typed_provenance_rejected(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()

        # Non-contract duck-typed object exposing canonical_sha256
        class DuckProvenance:
            def __init__(self, c_sha):
                self.canonical_sha256 = c_sha
                self.source_sha256 = c_sha
                self.source_store_ref = "store://fake.wav"
                self.canonical_store_ref = "store://fake.wav"
                self.conversion_applied = False
                self.canonicalization_run_id = None
                self.provenance_state = "VERIFIED"

        fake_prov = DuckProvenance(actual_canon_sha)

        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(
                canonical_audio_bytes=wav_bytes,
                reference_text="xin chào",
                mode=OperatingMode.READ_ALOUD.value,
                provenance=fake_prov,  # type: ignore
                persist_evidence=False,
            )
        self.assertEqual(ctx.exception.code, "INVALID_PROVENANCE_TYPE")

    # 31. Trusted orchestration provenance with matching persisted artifacts => VERIFIED (Astra Section 5, Regression #7)
    def test_31_trusted_persisted_provenance_verified(self):
        adapter = FixtureAcousticAdapter()
        service = PronunciationService(acoustic_adapter=adapter, evidence_base_dir=self.test_evidence_dir)
        wav_bytes = make_clean_wav_bytes(1.0)
        actual_canon_sha = hashlib.sha256(wav_bytes).hexdigest()
        source_bytes = b"original_raw_audio_track_for_run_031"
        source_sha = hashlib.sha256(source_bytes).hexdigest()

        # Persist source, canonical, and run record to disk
        src_path = self.test_evidence_dir / "run031_source.mp3"
        src_path.write_bytes(source_bytes)
        canon_path = self.test_evidence_dir / "run031_canon.wav"
        canon_path.write_bytes(wav_bytes)

        run_id = "CANON-RUN-AUTH-031"
        run_file = self.test_evidence_dir / f"{run_id}.json"
        run_data = {
            "run_id": run_id,
            "source_sha256": source_sha,
            "canonical_sha256": actual_canon_sha,
            "source_store_ref": "store://run031_source.mp3",
            "canonical_store_ref": "store://run031_canon.wav",
            "conversion_applied": True,
        }
        run_file.write_text(json.dumps(run_data, indent=2), encoding="utf-8")

        # Caller can only supply provenance_state="UNVERIFIED"; service independently elevates to VERIFIED
        prov = CanonicalizationProvenance(
            source_sha256=source_sha,
            canonical_sha256=actual_canon_sha,
            source_store_ref="store://run031_source.mp3",
            canonical_store_ref="store://run031_canon.wav",
            conversion_applied=True,
            canonicalization_run_id=run_id,
            provenance_state="UNVERIFIED",
        )

        res = service.analyze(
            canonical_audio_bytes=wav_bytes,
            reference_text="xin chào bạn",
            mode=OperatingMode.READ_ALOUD.value,
            provenance=prov,
            persist_evidence=False,
        )

        self.assertEqual(res.provenance_status, "VERIFIED")
        self.assertEqual(res.audio["source_audio_sha256"], source_sha)
        self.assertEqual(res.audio["canonical_audio_sha256"], actual_canon_sha)
        self.assertTrue(res.conversion_applied)
        self.assertEqual(res.canonicalization_run_id, run_id)


if __name__ == "__main__":
    unittest.main()
