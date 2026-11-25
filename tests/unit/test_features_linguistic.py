"""Unit tests for deterministic linguistic feature extraction (QT-07.2)."""
from __future__ import annotations

import io
import json
import math
import struct
import uuid
import wave
import unittest

from seap.domain.evidence import EvidenceType
from seap.voice.contracts import CVDWordSpan
from seap.features import (
    detect_contextual_fillers,
    detect_structure_markers,
    detect_it_keyword_coverage,
    extract_all_features,
)


def spans_for_text(text: str, duration_sec: float = 60.0):
    tokens = text.split()
    step = duration_sec / max(1, len(tokens))
    return [
        CVDWordSpan(
            word=token,
            start_sec=index * step,
            end_sec=(index + 0.7) * step,
            confidence=0.98,
        )
        for index, token in enumerate(tokens)
    ]


def make_pcm_wav(duration_sec: float = 12.0, sample_rate: int = 16000) -> bytes:
    count = int(duration_sec * sample_rate)
    samples = [
        int(9000 * math.sin(2 * math.pi * 180 * i / sample_rate))
        for i in range(count)
    ]
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    return buffer.getvalue()


class LinguisticFeatureTests(unittest.TestCase):
    def test_contextual_fillers_use_greedy_longest_match_without_overlap(self):
        words = spans_for_text(
            "nói chung là hôm nay kiểu như phần này thì là ổn ừm"
        )
        candidates, summary = detect_contextual_fillers(words, 60000)
        self.assertEqual(summary["filler_count"], 4)
        self.assertEqual(
            summary["detected_fillers"],
            ["nói chung là", "kiểu như", "thì là", "ừm"],
        )
        self.assertEqual(len(candidates), 4)
        self.assertTrue(all(c.rule_code == "OBS-RULE-04" for c in candidates))
        self.assertTrue(all(c.criterion_key == "CRIT-01" for c in candidates))
        ids = [word_id for c in candidates for word_id in c.word_ids]
        self.assertEqual(len(ids), len(set(ids)))

    def test_protected_reduplications_and_standalone_la_are_not_fillers(self):
        words = spans_for_text("từ từ rõ ràng à ơi là nhanh nhanh")
        candidates, summary = detect_contextual_fillers(words, 60000)
        self.assertEqual(summary["filler_count"], 0)
        self.assertEqual(candidates, ())

    def test_structure_markers_detect_opening_transitions_and_conclusion(self):
        words = spans_for_text(
            "xin chào thầy cô hôm nay nhóm em trình bày thứ nhất nội dung "
            "tiếp theo ví dụ tuy nhiên cần lưu ý tóm lại kết luận cảm ơn thầy cô",
            duration_sec=100,
        )
        candidates, summary = detect_structure_markers(words, 100000)
        self.assertTrue(summary["opening_found"])
        self.assertGreaterEqual(summary["opening_count"], 1)
        self.assertGreaterEqual(summary["transition_count"], 2)
        self.assertIn("thứ nhất", summary["transitions"])
        self.assertTrue(summary["conclusion_found"])
        self.assertGreaterEqual(summary["conclusion_count"], 1)
        absence = [c for c in candidates if c.evidence_type == EvidenceType.ABSENCE_OBSERVED]
        self.assertEqual(absence, [])

    def test_missing_opening_and_conclusion_emit_absence_evidence(self):
        words = spans_for_text(
            "nội dung chính được trình bày ở đây với nhiều ví dụ minh họa",
            duration_sec=100,
        )
        candidates, summary = detect_structure_markers(words, 100000)
        self.assertFalse(summary["opening_found"])
        self.assertFalse(summary["conclusion_found"])
        opening = next(c for c in candidates if c.feature_type == "structure_opening")
        closing = next(c for c in candidates if c.feature_type == "structure_conclusion")
        self.assertEqual(opening.evidence_type, EvidenceType.ABSENCE_OBSERVED)
        self.assertEqual(opening.coverage_scope, "opening_0_to_25pct")
        self.assertIsNone(opening.start_ms)
        self.assertIsNone(opening.end_ms)
        self.assertEqual(opening.word_ids, ())
        self.assertEqual(closing.evidence_type, EvidenceType.ABSENCE_OBSERVED)
        self.assertEqual(closing.coverage_scope, "closing_70_to_100pct")
        self.assertIsNone(closing.start_ms)
        self.assertIsNone(closing.end_ms)
        self.assertEqual(closing.word_ids, ())

    def test_keyword_coverage_supports_vietnamese_english_code_switching(self):
        words = spans_for_text(
            "hệ thống sử dụng API Gateway và PostgreSQL làm cơ sở dữ liệu "
            "cho ứng dụng",
            duration_sec=30,
        )
        candidates, summary = detect_it_keyword_coverage(
            words,
            ["API Gateway", "PostgreSQL", "cơ sở dữ liệu", "Docker"],
            30000,
        )
        self.assertEqual(summary["matched_keywords"], [
            "API Gateway", "PostgreSQL", "cơ sở dữ liệu",
        ])
        self.assertEqual(summary["missing_keywords"], ["Docker"])
        self.assertAlmostEqual(summary["keyword_coverage_ratio"], 0.75)
        self.assertEqual(len(candidates), 3)
        self.assertTrue(all(c.rule_code == "OBS-RULE-08" for c in candidates))

    def test_empty_keyword_configuration_is_fail_closed(self):
        candidates, summary = detect_it_keyword_coverage(
            spans_for_text("nội dung trình bày"), [], 60000
        )
        self.assertEqual(candidates, ())
        self.assertFalse(summary["keyword_configured"])
        self.assertIsNone(summary["keyword_coverage_ratio"])

    def test_extract_all_features_accepts_generator_and_serializes_to_json(self):
        words = spans_for_text(
            "xin chào hôm nay nhóm em nói chung là giới thiệu API Gateway "
            "thứ nhất nội dung tiếp theo tóm lại cảm ơn thầy cô",
            duration_sec=12,
        )
        bundle = extract_all_features(
            make_pcm_wav(),
            (word for word in words),
            ["API Gateway", "PostgreSQL"],
            run_key="unit-test-run",
        )
        payload = bundle.to_dict()
        encoded = json.dumps(payload, ensure_ascii=False)
        self.assertTrue(encoded)
        self.assertEqual(bundle.source_revision, 1)
        self.assertEqual(bundle.acoustic.duration_ms, 12000)
        self.assertGreater(bundle.linguistic.features["filler_count"], 0)
        self.assertEqual(bundle.linguistic.features["missing_keywords"], ["PostgreSQL"])

    def test_linguistic_candidate_converts_to_domain_evidence(self):
        words = spans_for_text("nói chung là nội dung quan trọng")
        candidates, _ = detect_contextual_fillers(words, 60000)
        candidate = candidates[0]
        evidence = candidate.to_domain_evidence(
            tenant_id=str(uuid.uuid4()),
            run_id=str(uuid.uuid4()),
            criterion_id=str(uuid.uuid4()),
            rubric_revision_id=str(uuid.uuid4()),
        )
        self.assertEqual(evidence.id, candidate.evidence_id)
        self.assertEqual(evidence.evidence_type, EvidenceType.SPAN_DIRECT)
        self.assertTrue(evidence.word_ids)

    def test_invalid_negative_or_inverted_bounds_fail_closed(self):
        with self.assertRaises(ValueError):
            CVDWordSpan(word="âm", start_sec=-0.1, end_sec=0.2)
        with self.assertRaises(ValueError):
            CVDWordSpan(word="đảo", start_sec=0.8, end_sec=0.2)
        valid = [CVDWordSpan(word="vượt", start_sec=0.1, end_sec=2.0)]
        with self.assertRaises(ValueError):
            detect_contextual_fillers(valid, 1000)


if __name__ == "__main__":
    unittest.main()
