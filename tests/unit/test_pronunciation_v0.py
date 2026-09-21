"""Comprehensive Unit and Integration Test Suite for SEAP-PRONUNCIATION-V0.

Adheres strictly to ASTRA_ANTI_SEAP_PRONUNCIATION_V0_ASSIGNMENT_20260921.md:
- Section 23: Canonical G2P deterministic unit tests
- Section 24: Forced Alignment acoustic tests
- Section 25: Real acoustic path integration test
- Section 26: Scoring & candidate decision tests
- Section 27: Fail-closed negative tests
- Preserves verification_status = "UNVERIFIED" across all findings.
"""

import io
import os
import sys
import wave
import math
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple, Union

# Add project roots
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_REPO_ROOT / "demo_app") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "demo_app"))

from seap.pronunciation import (
    CanonicalG2P,
    G2P_VERSION,
    PROFILE_ID,
    ForcedAligner,
    ALIGNER_VERSION,
    PronunciationScorer,
    SCORE_VERSION,
    DEFAULT_THRESHOLD_PROFILE,
    PronunciationService,
    FixtureAcousticAdapter,
    LocalPretrainedWav2Vec2Adapter,
    PronunciationDecision,
    VerificationStatus,
    AlignmentStatus,
    OperatingMode,
    PronunciationModelUnavailableError,
    G2PTokenNotRepresentableError,
    InvalidCanonicalAudioError,
    AcousticEmissionResult,
    CanonicalWord,
    AlignedWord,
    AlignedPhone,
)


def _generate_synthetic_wav_bytes(
    duration_sec: float = 1.0,
    sample_rate: int = 16000,
    channels: int = 1,
    sampwidth: int = 2
) -> bytes:
    """Generates synthetic in-memory PCM WAV bytes."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sampwidth)
        wf.setframerate(sample_rate)
        num_frames = int(duration_sec * sample_rate)
        # Low-amplitude sine or constant tone
        raw_samples = bytearray(num_frames * channels * sampwidth)
        for i in range(0, len(raw_samples), 2):
            val = int(1000 * math.sin(2 * math.pi * 440 * (i // 2) / sample_rate))
            raw_samples[i:i+2] = val.to_bytes(2, byteorder="little", signed=True)
        wf.writeframes(raw_samples)
    return buf.getvalue()


class TestCanonicalG2PV0(unittest.TestCase):
    """Section 23: Deterministic unit tests for Canonical G2P."""

    def setUp(self):
        self.g2p = CanonicalG2P()

    def test_01_unicode_normalization_nfc_nfd_equivalence(self):
        """Verify NFC and NFD representations yield identical canonical phones and status."""
        import unicodedata
        text_nfc = unicodedata.normalize("NFC", "nghiên cứu khoa học")
        text_nfd = unicodedata.normalize("NFD", "nghiên cứu khoa học")

        words_nfc = self.g2p.convert_text(text_nfc)
        words_nfd = self.g2p.convert_text(text_nfd)

        self.assertEqual(len(words_nfc), len(words_nfd))
        for w1, w2 in zip(words_nfc, words_nfd):
            self.assertEqual(w1.status, "SUPPORTED")
            self.assertEqual(w2.status, "SUPPORTED")
            self.assertEqual(w1.canonical_phones, w2.canonical_phones)
            self.assertEqual(w1.syllables[0].tone, w2.syllables[0].tone)

    def test_02_all_six_tones_preserved(self):
        """Verify all 6 Vietnamese tones are preserved and not discarded."""
        # 1: ngang (ba), 2: huyền (bà), 3: hỏi (bả), 4: ngã (bã), 5: sắc (bá), 6: nặng (bạ)
        tones_text = "ba bà bả bã bá bạ"
        words = self.g2p.convert_text(tones_text)
        self.assertEqual(len(words), 6)

        expected_tones = ["ngang", "huyen", "hoi", "nga", "sac", "nang"]
        expected_codes = ["T1", "T2", "T3", "T4", "T5", "T6"]

        for idx, (w, exp_tone, exp_code) in enumerate(zip(words, expected_tones, expected_codes)):
            self.assertEqual(w.syllables[0].tone, exp_tone, f"Mismatch on {w.reference_word}")
            self.assertIn(exp_code, w.canonical_phones, f"Missing tone code {exp_code} in phones")

    def test_03_initial_nucleus_coda_extraction(self):
        """Verify decomposition into initial consonant, nucleus vowel, and coda."""
        words = self.g2p.convert_text("nghiên cứu học toán")
        
        # 'nghiên': initial 'ngh', nucleus 'iê', coda 'n', tone 'ngang'
        w0 = words[0]
        self.assertEqual(w0.syllables[0].initial, "ngh")
        self.assertEqual(w0.syllables[0].nucleus, "iê")
        self.assertEqual(w0.syllables[0].coda, "n")
        self.assertEqual(w0.syllables[0].tone, "ngang")

        # 'cứu': initial 'c', nucleus 'ưu' (or 'u'), tone 'sac'
        w1 = words[1]
        self.assertEqual(w1.syllables[0].initial, "c")
        self.assertEqual(w1.syllables[0].tone, "sac")

        # 'học': initial 'h', nucleus 'o', coda 'c', tone 'nang'
        w2 = words[2]
        self.assertEqual(w2.syllables[0].initial, "h")
        self.assertEqual(w2.syllables[0].coda, "c")
        self.assertEqual(w2.syllables[0].tone, "nang")

        # 'toán': initial 't', medial 'w', nucleus 'a', coda 'n', tone 'sac'
        w3 = words[3]
        self.assertEqual(w3.syllables[0].initial, "t")
        self.assertIn("w", w3.canonical_phones)
        self.assertEqual(w3.syllables[0].tone, "sac")

    def test_04_repeated_words_preserve_distinct_indices(self):
        """Verify repeated words preserve distinct, consecutive word_index values."""
        text = "ngày lại ngày nghiên cứu nghiên cứu"
        words = self.g2p.convert_text(text)
        self.assertEqual(len(words), 7)

        indices = [w.word_index for w in words]
        self.assertEqual(indices, [0, 1, 2, 3, 4, 5, 6])
        # Even identical words have distinct index identity
        self.assertEqual(words[0].reference_word, words[2].reference_word)
        self.assertNotEqual(words[0].word_index, words[2].word_index)
        self.assertEqual(words[3].reference_word, words[5].reference_word)
        self.assertNotEqual(words[3].word_index, words[5].word_index)

    def test_05_punctuation_does_not_corrupt_phones(self):
        """Verify punctuation at token edges is stripped cleanly without affecting phonetics."""
        raw_punctuated = "Kính chào (thầy cô), và [các bạn]! Hôm nay... nhóm 'em'?"
        clean_words = self.g2p.convert_text("Kính chào thầy cô và các bạn Hôm nay nhóm em")
        punctuated_words = self.g2p.convert_text(raw_punctuated)

        self.assertEqual(len(clean_words), len(punctuated_words))
        for w_clean, w_punc in zip(clean_words, punctuated_words):
            self.assertEqual(w_clean.canonical_phones, w_punc.canonical_phones)
            self.assertEqual(w_clean.status, w_punc.status)

    def test_06_unsupported_tokens_return_unsupported(self):
        """Verify foreign words, numbers, and acronyms return status='UNSUPPORTED' without fake phones."""
        text = "Mô hình Whisper Large-v3-Turbo đạt 99% tại SEAP."
        words = self.g2p.convert_text(text)

        # "Mô" and "hình" are Vietnamese -> SUPPORTED
        self.assertEqual(words[0].status, "SUPPORTED")
        self.assertEqual(words[1].status, "SUPPORTED")

        # "Whisper" is English -> UNSUPPORTED
        w_whisper = next(w for w in words if "Whisper" in w.reference_word)
        self.assertEqual(w_whisper.status, "UNSUPPORTED")
        self.assertEqual(w_whisper.canonical_phones, [])

        # "99%" is numbers/symbols -> UNSUPPORTED
        w_num = next(w for w in words if "99%" in w.reference_word)
        self.assertEqual(w_num.status, "UNSUPPORTED")
        self.assertEqual(w_num.canonical_phones, [])

        # "SEAP" is foreign acronym -> UNSUPPORTED
        w_seap = next(w for w in words if "SEAP" in w.reference_word)
        self.assertEqual(w_seap.status, "UNSUPPORTED")
        self.assertEqual(w_seap.canonical_phones, [])

    def test_07_provenance_metadata_recorded(self):
        """Verify pronunciation_profile_id and g2p_version are recorded on every CanonicalWord."""
        words = self.g2p.convert_text("bài nói")
        for w in words:
            self.assertEqual(w.pronunciation_profile_id, PROFILE_ID)
            self.assertEqual(w.g2p_version, G2P_VERSION)


class TestForcedAlignerV0(unittest.TestCase):
    """Section 24: Acoustic forced alignment unit tests."""

    def setUp(self):
        self.aligner = ForcedAligner()
        self.vocab = ["<pad>", "b", "a", "k", "n", "i", "T1", "T2", "T5", "T6"]
        self.vocab_map = {tok: idx for idx, tok in enumerate(self.vocab)}

    def _make_synthetic_emission(
        self,
        token_sequence: List[str],
        frames_per_token: int = 5,
        blank_frames_between: int = 2
    ) -> List[List[float]]:
        """Generates synthetic emission matrix placing high probability on target tokens."""
        frames: List[List[float]] = []
        vocab_size = len(self.vocab)
        blank_idx = self.vocab_map["<pad>"]

        for tok in token_sequence:
            # Blank frames
            for _ in range(blank_frames_between):
                row = [-5.0] * vocab_size
                row[blank_idx] = 0.0  # High logprob for blank
                frames.append(row)
            # Token frames
            tok_idx = self.vocab_map[tok]
            for _ in range(frames_per_token):
                row = [-5.0] * vocab_size
                row[tok_idx] = 0.0  # High logprob for token
                frames.append(row)

        # Trailing blank frames
        for _ in range(blank_frames_between):
            row = [-5.0] * vocab_size
            row[blank_idx] = 0.0
            frames.append(row)

        return frames

    def test_01_known_synthetic_emissions_align_expected_phones(self):
        """Verify known synthetic emissions align canonical phones to correct temporal spans."""
        phones = ["b", "a", "T1"]
        emissions = self._make_synthetic_emission(phones, frames_per_token=5, blank_frames_between=2)
        
        emission_result = AcousticEmissionResult(
            model_id="synthetic-model",
            model_revision="rev-0",
            model_source="synthetic",
            sample_rate=16000,
            frame_stride_ms=20.0,
            token_inventory=self.vocab,
            emissions=emissions,
            duration_sec=len(emissions) * 0.02,
        )

        canon_word = CanonicalWord(
            word_index=0,
            reference_word="ba",
            syllables=[],
            canonical_phones=phones,
            status="SUPPORTED"
        )

        aligned_words = self.aligner.align([canon_word], emission_result)
        self.assertEqual(len(aligned_words), 1)
        aw = aligned_words[0]

        self.assertEqual(aw.alignment_status, AlignmentStatus.ALIGNED.value)
        self.assertIsNotNone(aw.start_sec)
        self.assertIsNotNone(aw.end_sec)
        self.assertGreater(aw.end_sec, aw.start_sec)

        # Check phone alignments
        self.assertEqual(len(aw.phones), 3)
        for p in aw.phones:
            self.assertIsNotNone(p.start_sec)
            self.assertIsNotNone(p.end_sec)
            self.assertGreater(p.end_sec, p.start_sec)

    def test_02_monotonic_timings_strictly_non_decreasing(self):
        """Verify start and end timestamps never go backwards (monotonic timing)."""
        phones = ["b", "a", "T1", "k", "i", "T5"]
        emissions = self._make_synthetic_emission(phones, frames_per_token=4, blank_frames_between=2)
        emission_result = AcousticEmissionResult(
            model_id="synthetic-model",
            model_revision="rev-0",
            model_source="synthetic",
            sample_rate=16000,
            frame_stride_ms=20.0,
            token_inventory=self.vocab,
            emissions=emissions,
            duration_sec=len(emissions) * 0.02,
        )

        w1 = CanonicalWord(word_index=0, reference_word="ba", syllables=[], canonical_phones=["b", "a", "T1"], status="SUPPORTED")
        w2 = CanonicalWord(word_index=1, reference_word="kí", syllables=[], canonical_phones=["k", "i", "T5"], status="SUPPORTED")

        aligned_words = self.aligner.align([w1, w2], emission_result)
        self.assertEqual(len(aligned_words), 2)

        # Word 1 timing
        self.assertGreater(aligned_words[0].end_sec, aligned_words[0].start_sec)
        # Word 2 timing
        self.assertGreater(aligned_words[1].end_sec, aligned_words[1].start_sec)
        # Word 2 starts at or after Word 1 ends (non-decreasing monotonicity)
        self.assertGreaterEqual(aligned_words[1].start_sec, aligned_words[0].end_sec)

    def test_03_impossible_alignment_returns_unresolved_no_fabricated_timestamps(self):
        """Verify alignment failure sets alignment_status=UNRESOLVED and timestamps to None."""
        # Only 2 frames available for 6 tokens -> impossible alignment
        emissions = [[-1.0] * len(self.vocab), [-1.0] * len(self.vocab)]
        emission_result = AcousticEmissionResult(
            model_id="short-model",
            model_revision="rev-0",
            model_source="synthetic",
            sample_rate=16000,
            frame_stride_ms=20.0,
            token_inventory=self.vocab,
            emissions=emissions,
            duration_sec=0.04,
        )

        w = CanonicalWord(word_index=0, reference_word="ba", syllables=[], canonical_phones=["b", "a", "T1", "k", "i", "T5"], status="SUPPORTED")
        aligned_words = self.aligner.align([w], emission_result)

        self.assertEqual(len(aligned_words), 1)
        aw = aligned_words[0]
        self.assertEqual(aw.alignment_status, AlignmentStatus.UNRESOLVED.value)
        self.assertIsNone(aw.start_sec)
        self.assertIsNone(aw.end_sec)

        for p in aw.phones:
            self.assertIsNone(p.start_sec)
            self.assertIsNone(p.end_sec)


class TestPronunciationScorerV0(unittest.TestCase):
    """Section 26: Acoustic scoring and candidate decision unit tests."""

    def setUp(self):
        self.scorer = PronunciationScorer(candidate_threshold=-0.75)
        self.vocab = ["<pad>", "b", "a", "T1", "k"]

    def test_01_phone_and_word_score_aggregation(self):
        """Verify aligned phone receives likelihood margin score and word score aggregates durations."""
        # 10 frames total: 5 frames for phone 'b' with margin 0.0, 5 frames for 'a' with margin -1.0
        emissions = []
        # Phone 'b' frames: b has max lp, so margin = 0.0
        for _ in range(5):
            emissions.append([0.0, 0.0, -5.0, -5.0, -5.0])
        # Phone 'a' frames: k has max lp 0.0, while a has lp -1.0 -> margin = -1.0
        for _ in range(5):
            emissions.append([-5.0, -5.0, -1.0, -5.0, 0.0])

        emission_result = AcousticEmissionResult(
            model_id="m", model_revision="r", model_source="s", sample_rate=16000,
            frame_stride_ms=20.0, token_inventory=self.vocab, emissions=emissions, duration_sec=0.20
        )

        p1 = AlignedPhone(phone="b", start_sec=0.0, end_sec=0.10)
        p2 = AlignedPhone(phone="a", start_sec=0.10, end_sec=0.20)
        word = AlignedWord(
            word_index=0, reference_word="ba", canonical_phones=["b", "a"],
            start_sec=0.0, end_sec=0.20, alignment_status=AlignmentStatus.ALIGNED.value,
            phones=[p1, p2]
        )

        scored_words = self.scorer.score([word], emission_result)
        sw = scored_words[0]

        # Phone scores: p1 is 0.0, p2 is -1.0
        self.assertAlmostEqual(sw.phones[0].phone_score_raw, 0.0, delta=0.01)
        self.assertAlmostEqual(sw.phones[1].phone_score_raw, -1.0, delta=0.01)

        # Word score is weighted average: (0.0*5 + -1.0*5)/10 = -0.50
        self.assertAlmostEqual(sw.word_score_raw, -0.50, delta=0.01)
        # Score >= -0.75 -> NO_FLAG
        self.assertEqual(sw.decision, PronunciationDecision.NO_FLAG.value)
        self.assertEqual(sw.verification_status, VerificationStatus.UNVERIFIED.value)

    def test_02_low_acoustic_score_produces_candidate_not_error(self):
        """Verify score below candidate_threshold emits PRONUNCIATION_CANDIDATE with status UNVERIFIED."""
        emissions = []
        # All frames have target phone 'a' at -3.0 while max is 0.0 -> margin = -3.0
        for _ in range(10):
            emissions.append([0.0, -5.0, -3.0, -5.0, 0.0])

        emission_result = AcousticEmissionResult(
            model_id="m", model_revision="r", model_source="s", sample_rate=16000,
            frame_stride_ms=20.0, token_inventory=self.vocab, emissions=emissions, duration_sec=0.20
        )

        p1 = AlignedPhone(phone="a", start_sec=0.0, end_sec=0.20)
        word = AlignedWord(
            word_index=0, reference_word="a", canonical_phones=["a"],
            start_sec=0.0, end_sec=0.20, alignment_status=AlignmentStatus.ALIGNED.value,
            phones=[p1]
        )

        scored_words = self.scorer.score([word], emission_result)
        sw = scored_words[0]

        self.assertLess(sw.word_score_raw, -0.75)
        self.assertEqual(sw.decision, PronunciationDecision.PRONUNCIATION_CANDIDATE.value)
        self.assertEqual(sw.verification_status, VerificationStatus.UNVERIFIED.value)

    def test_03_unresolved_alignment_produces_uncertain(self):
        """Verify UNRESOLVED alignment produces UNCERTAIN decision."""
        emissions = [[-1.0] * len(self.vocab)]
        emission_result = AcousticEmissionResult(
            model_id="m", model_revision="r", model_source="s", sample_rate=16000,
            frame_stride_ms=20.0, token_inventory=self.vocab, emissions=emissions, duration_sec=0.02
        )

        word = AlignedWord(
            word_index=0, reference_word="ba", canonical_phones=["b", "a"],
            start_sec=None, end_sec=None, alignment_status=AlignmentStatus.UNRESOLVED.value,
            phones=[]
        )

        scored_words = self.scorer.score([word], emission_result)
        sw = scored_words[0]

        self.assertEqual(sw.decision, PronunciationDecision.UNCERTAIN.value)
        self.assertIsNone(sw.word_score_raw)
        self.assertEqual(sw.verification_status, VerificationStatus.UNVERIFIED.value)


class TestNegativePronunciationV0(unittest.TestCase):
    """Section 27: Fail-closed negative tests."""

    def test_01_empty_reference_text_in_read_aloud_mode_rejected(self):
        """Verify empty reference text in READ_ALOUD mode fails closed."""
        wav_bytes = _generate_synthetic_wav_bytes(1.0)
        service = PronunciationService(acoustic_adapter=FixtureAcousticAdapter())

        with self.assertRaises(ValueError):
            service.analyze(canonical_audio_bytes=wav_bytes, reference_text="", mode=OperatingMode.READ_ALOUD.value)

        with self.assertRaises(ValueError):
            service.analyze(canonical_audio_bytes=wav_bytes, reference_text="   ", mode=OperatingMode.READ_ALOUD.value)

    def test_02_invalid_sample_rate_rejected(self):
        """Verify audio with wrong sample rate (44.1kHz or 22.05kHz) is rejected."""
        wav_44k = _generate_synthetic_wav_bytes(duration_sec=1.0, sample_rate=44100)
        adapter = FixtureAcousticAdapter()

        with self.assertRaises(InvalidCanonicalAudioError):
            adapter.extract_emissions(wav_44k)

    def test_03_stereo_audio_rejected_by_adapter(self):
        """Verify stereo (2-channel) audio is rejected as canonical input."""
        wav_stereo = _generate_synthetic_wav_bytes(duration_sec=1.0, sample_rate=16000, channels=2)
        adapter = FixtureAcousticAdapter()

        with self.assertRaises(InvalidCanonicalAudioError):
            adapter.extract_emissions(wav_stereo)

    def test_04_missing_model_fails_with_pronunciation_model_unavailable(self):
        """Verify missing model path or invalid revision raises PronunciationModelUnavailableError."""
        adapter = LocalPretrainedWav2Vec2Adapter(model_id="non-existent/fake-model-path-xyz")
        wav_bytes = _generate_synthetic_wav_bytes(1.0)

        with self.assertRaises(PronunciationModelUnavailableError) as ctx:
            adapter.extract_emissions(wav_bytes)
        self.assertIn("PRONUNCIATION_MODEL_UNAVAILABLE", ctx.exception.code)


class TestRealAcousticPathIntegration(unittest.TestCase):
    """Section 25: Real acoustic path end-to-end integration test."""

    def setUp(self):
        self.fixture_path = _REPO_ROOT / "demo_app" / "static" / "fixtures" / "seap_intro_fixture.wav"
        self.assertTrue(self.fixture_path.exists(), f"Fixture file not found: {self.fixture_path}")
        with open(self.fixture_path, "rb") as f:
            self.audio_bytes = f.read()

    def test_01_real_acoustic_path_or_honest_skip(self):
        """Tests real pretrained acoustic model end-to-end or honestly records RUNTIME-BLOCKED."""
        adapter = LocalPretrainedWav2Vec2Adapter()
        try:
            adapter._ensure_loaded()
        except PronunciationModelUnavailableError as e:
            self.skipTest(f"RUNTIME-BLOCKED: Pretrained acoustic model weights not cached or available: {e}")

        # Real model is loaded -> Execute full end-to-end pipeline
        service = PronunciationService(acoustic_adapter=adapter)
        reference_text = "Kính chào thầy cô và các bạn."

        result = service.analyze(
            canonical_audio_bytes=self.audio_bytes,
            reference_text=reference_text,
            mode=OperatingMode.READ_ALOUD.value,
            persist_evidence=False
        )

        self.assertIsNotNone(result.pronunciation_analysis_id)
        self.assertEqual(result.reference["mode"], "READ_ALOUD")
        self.assertEqual(result.reference["pronunciation_profile_id"], PROFILE_ID)
        self.assertEqual(result.reference["g2p_version"], G2P_VERSION)
        self.assertEqual(result.alignment["aligner_version"], ALIGNER_VERSION)
        self.assertEqual(result.scoring["score_version"], SCORE_VERSION)
        self.assertGreater(len(result.words), 0)

        # Check that aligned words have genuine timings and acoustic scores
        for w in result.words:
            self.assertIn(w.decision, [PronunciationDecision.NO_FLAG.value, PronunciationDecision.PRONUNCIATION_CANDIDATE.value, PronunciationDecision.UNCERTAIN.value])
            self.assertEqual(w.verification_status, VerificationStatus.UNVERIFIED.value)
            if w.alignment_status == "ALIGNED":
                self.assertGreater(w.end_sec, w.start_sec)
                self.assertIsNotNone(w.word_score_raw)
