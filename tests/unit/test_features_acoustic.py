"""Unit tests for deterministic acoustic feature extraction (QT-07.2)."""
from __future__ import annotations

import io
import math
import struct
import unittest
import uuid
import wave

from seap.domain.evidence import EvidenceType
from seap.voice.contracts import CVDWordSpan
from seap.features.acoustic_features import (
    detect_waveform_pauses,
    extract_acoustic_features,
    extract_speech_rate_features,
)
from seap.features.contracts import make_candidate_evidence_id


def make_words(count: int, duration_sec: float, *, start_sec: float = 0.0):
    """Create non-overlapping, timestamped one-syllable Vietnamese spans."""
    step = duration_sec / count
    return [
        CVDWordSpan(
            word="tốt",
            start_sec=start_sec + index * step,
            end_sec=start_sec + (index + 0.5) * step,
            confidence=0.99,
        )
        for index in range(count)
    ]


def make_pcm_wav(segments, sample_rate: int = 16000) -> bytes:
    """segments is an iterable of (duration_seconds, amplitude); 0 is silence."""
    samples = []
    for duration, amplitude in segments:
        count = int(round(duration * sample_rate))
        if amplitude == 0:
            samples.extend([0] * count)
        else:
            samples.extend(
                int(amplitude * math.sin(2 * math.pi * 220 * i / sample_rate))
                for i in range(count)
            )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    return buffer.getvalue()


class AcousticFeatureTests(unittest.TestCase):
    def test_speech_rate_global_emits_rule_01_and_metadata(self):
        words = make_words(60, 60)
        result = extract_speech_rate_features(words, 60000)

        self.assertFalse(result.insufficient_data)
        self.assertEqual(result.duration_ms, 60000)
        self.assertAlmostEqual(result.speech_rate_global, 60.0)
        self.assertEqual(result.metadata["unit"], "syllables_per_min")
        self.assertEqual(result.metadata["tokenizer_revision"], "vi_whitespace_syllable_v1")
        global_candidates = [c for c in result.candidates if c.rule_code == "OBS-RULE-01"]
        self.assertEqual(len(global_candidates), 1)
        self.assertEqual(global_candidates[0].feature_type, "speech_rate_global")
        self.assertEqual(global_candidates[0].start_ms, 0)
        self.assertEqual(global_candidates[0].end_ms, 60000)
        self.assertFalse(global_candidates[0].feature_value["within_optimal"])

    def test_sliding_window_emits_low_and_high_anomalies(self):
        low = extract_speech_rate_features(make_words(30, 30), 30000)
        high = extract_speech_rate_features(make_words(120, 30), 30000)

        low_anomalies = [c for c in low.candidates if c.rule_code == "OBS-RULE-02"]
        high_anomalies = [c for c in high.candidates if c.rule_code == "OBS-RULE-02"]
        self.assertTrue(low_anomalies)
        self.assertTrue(high_anomalies)
        self.assertTrue(all(c.feature_value["value"] < 100 for c in low_anomalies))
        self.assertTrue(all(c.feature_value["value"] > 210 for c in high_anomalies))

    def test_speech_rate_cv_is_computed_from_multiple_usable_windows(self):
        # 60-second recording yields overlapping 30-second windows; rates differ.
        words = make_words(30, 30) + make_words(90, 30, start_sec=30)
        result = extract_speech_rate_features(words, 60000)
        self.assertGreaterEqual(len(result.speech_rate_windows), 2)
        self.assertIsNotNone(result.speech_rate_cv)
        self.assertGreater(result.speech_rate_cv, 0.0)

    def test_empty_words_is_insufficient_data(self):
        result = extract_speech_rate_features([], 12000)
        self.assertTrue(result.insufficient_data)
        self.assertIsNone(result.speech_rate_global)
        self.assertEqual(result.candidates, ())

    def test_invalid_duration_and_invalid_word_bounds_fail_closed(self):
        with self.assertRaises(ValueError):
            extract_speech_rate_features([], -1)
        with self.assertRaises(ValueError):
            CVDWordSpan(word="x", start_sec=-0.1, end_sec=0.2)
        with self.assertRaises(ValueError):
            CVDWordSpan(word="x", start_sec=0.5, end_sec=0.2)
        # A valid span extending beyond the supplied audio duration is rejected.
        with self.assertRaises(ValueError):
            extract_speech_rate_features(
                [CVDWordSpan(word="x", start_sec=0.1, end_sec=0.9)],
                500,
            )

    def test_deterministic_uuid5_candidate_ids(self):
        first = make_candidate_evidence_id("run-1:revision-1:rule-1")
        second = make_candidate_evidence_id("run-1:revision-1:rule-1")
        self.assertEqual(first, second)
        self.assertEqual(uuid.UUID(first).version, 5)

    def test_candidate_converts_to_domain_evidence(self):
        result = extract_speech_rate_features(make_words(60, 60), 60000)
        candidate = next(c for c in result.candidates if c.rule_code == "OBS-RULE-01")
        domain = candidate.to_domain_evidence(
            tenant_id=str(uuid.uuid4()),
            run_id=str(uuid.uuid4()),
            criterion_id=str(uuid.uuid4()),
            rubric_revision_id=str(uuid.uuid4()),
        )
        self.assertEqual(domain.id, candidate.evidence_id)
        self.assertEqual(domain.evidence_type, EvidenceType.SPAN_DIRECT)
        self.assertEqual(domain.audio_start_ms, 0)
        self.assertEqual(domain.audio_end_ms, 60000)

    def test_waveform_pause_detection_finds_moderate_and_severe_internal_pauses(self):
        wav_bytes = make_pcm_wav([
            (3.0, 0),       # leading silence: trimmed
            (2.0, 12000),
            (2.8, 0),       # MODERATE internal pause
            (2.0, 12000),
            (4.5, 0),       # SEVERE internal pause
            (2.0, 12000),
            (3.0, 0),       # trailing silence: trimmed
        ])
        pauses = detect_waveform_pauses(wav_bytes, trim_edge_silence=True)
        self.assertEqual(len(pauses), 2)
        severities = {item.feature_value["severity"] for item in pauses}
        self.assertEqual(severities, {"MODERATE", "SEVERE"})
        durations = sorted(item.feature_value["duration_ms"] for item in pauses)
        self.assertGreaterEqual(durations[0], 2500)
        self.assertGreaterEqual(durations[1], 4000)
        self.assertTrue(all(item.rule_code == "OBS-RULE-03" for item in pauses))
        self.assertTrue(all(item.start_ms is not None and item.end_ms is not None for item in pauses))

    def test_corrupt_empty_and_non_pcm_wav_are_rejected(self):
        with self.assertRaises(ValueError):
            detect_waveform_pauses(b"not a wav")
        empty_wav = make_pcm_wav([])
        with self.assertRaises(ValueError):
            detect_waveform_pauses(empty_wav)
        pcm = make_pcm_wav([(0.2, 10000)])
        non_pcm = bytearray(pcm)
        # WAVE fmt chunk: audio format field at byte offset 20; 6 denotes A-law.
        non_pcm[20:22] = struct.pack("<H", 6)
        with self.assertRaises(ValueError):
            detect_waveform_pauses(bytes(non_pcm))

    def test_combined_acoustic_extractor_reports_pause_metrics(self):
        wav_bytes = make_pcm_wav([(1.0, 10000), (2.8, 0), (1.0, 10000)])
        words = [
            CVDWordSpan(word="xin", start_sec=0.1, end_sec=0.3),
            CVDWordSpan(word="chào", start_sec=0.4, end_sec=0.7),
            CVDWordSpan(word="bạn", start_sec=3.9, end_sec=4.2),
        ]
        result = extract_acoustic_features(wav_bytes, words)
        self.assertEqual(result.pause_count, 1)
        self.assertGreaterEqual(result.pause_total_ms, 2500)
        self.assertTrue(any(c.rule_code == "OBS-RULE-03" for c in result.candidates))


if __name__ == "__main__":
    unittest.main()
