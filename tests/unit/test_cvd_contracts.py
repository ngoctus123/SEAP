import os
import sys
import unittest
import json
import jsonschema

# Bootstrap sys.path for direct unittest discovery
TEST_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.abspath(os.path.join(TEST_DIR, "..", "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from seap.voice.contracts import (
    AudioQualityReport,
    CVDWordSpan,
    UncertaintySpan,
    UncertaintyType,
    Candidate,
    CandidateSource,
    Decision,
    DecisionStatus,
    TimingStatus,
    PipelineStatus,
    CVDResult,
    CVDInput,
    ASRSegmentEvidence,
    ParsedASRWords,
    TimestampCoordinate
)


class TestCVDContracts(unittest.TestCase):
    def setUp(self):
        with open("docs/cvd/contracts_schema.json", "r", encoding="utf-8") as f:
            self.schema = json.load(f)
        self.validator = jsonschema.Draft7Validator(self.schema)

    def test_audio_quality_report_serialization(self):
        report = AudioQualityReport(
            is_valid=True,
            duration_sec=3.5,
            sample_rate_hz=16000,
            channels=1,
            peak_ratio=0.85,
            rms_dbfs=-20.0,
            issues=[]
        )
        d = report.to_dict()
        self.assertTrue(d["is_valid"])
        self.assertEqual(d["duration_sec"], 3.5)
        self.assertEqual(d["sample_rate_hz"], 16000)

    def test_cvd_result_schema_compliance(self):
        report = AudioQualityReport(
            is_valid=True,
            duration_sec=2.1,
            sample_rate_hz=16000,
            channels=1,
            peak_ratio=0.72,
            rms_dbfs=-21.5,
            issues=[]
        )
        candidates = [
            Candidate("mine", CandidateSource.BASELINE, confidence=0.60, context_alignment_score=0.5),
            Candidate("my", CandidateSource.GROQ_CHALLENGER, confidence=0.85, context_alignment_score=0.9)
        ]
        decision = Decision(
            span_id="span-test-01",
            token_index=3,
            status=DecisionStatus.SELECT_ALTERNATIVE,
            selected_text="my",
            confidence_delta=0.25,
            rationale="Challenger selected my",
            timing_status=TimingStatus.PRECISE_ALIGNED,
            protected_guard_triggered=False,
            candidates=candidates
        )
        result = CVDResult(
            utterance_id="utt-test-01",
            tenant_id="tenant-01",
            asset_hash="sha256:abc12345",
            pipeline_status=PipelineStatus.COMPLETED,
            simulation=True,
            is_shadow=False,
            quality_report=report,
            baseline_transcript="This is mine car",
            resolved_transcript="This is my car",
            spans_evaluated=1,
            decisions=[decision],
            degradation_reason=None
        )

        wrapped = {
            "version": "1.0.0",
            "cvd_result": result.to_dict()
        }
        errors = list(self.validator.iter_errors(wrapped))
        self.assertEqual(errors, [], f"Schema validation failed: {errors}")

    def test_cvd_word_span_runtime_validation(self):
        # Valid span
        w = CVDWordSpan("valid", 0.0, 1.0, 0.95)
        self.assertEqual(w.word, "valid")

        # Negative start
        with self.assertRaises(ValueError):
            CVDWordSpan("bad", -1.0, 1.0, 0.95)

        # end < start
        with self.assertRaises(ValueError):
            CVDWordSpan("bad", 2.0, 1.0, 0.95)

        # confidence > 1.0
        with self.assertRaises(ValueError):
            CVDWordSpan("bad", 0.0, 1.0, 9.0)

        # confidence < 0.0
        with self.assertRaises(ValueError):
            CVDWordSpan("bad", 0.0, 1.0, -0.5)

    def test_rejected_audio_schema_compliance(self):
        from seap.voice.quality import analyze_audio_file
        bad_report = analyze_audio_file("nonexistent.wav")
        bad_result = CVDResult(
            utterance_id="utt-bad",
            pipeline_status=PipelineStatus.REJECTED_AUDIO,
            simulation=False,
            is_shadow=True,
            quality_report=bad_report,
            baseline_transcript="",
            resolved_transcript="",
            spans_evaluated=0,
            decisions=[],
            degradation_reason="File not found"
        )
        wrapped = {
            "version": "1.0.0",
            "cvd_result": bad_result.to_dict()
        }
        errors = list(self.validator.iter_errors(wrapped))
        self.assertEqual(errors, [], f"Schema validation failed for rejected audio: {errors}")

    def test_asr_segment_evidence_runtime_validation(self):
        # Valid segment evidence
        seg = ASRSegmentEvidence(
            id=0,
            start_sec=0.0,
            end_sec=2.5,
            text="Valid speech segment",
            avg_logprob=-0.25,
            no_speech_prob=0.01,
            compression_ratio=1.1,
            temperature=0.0
        )
        self.assertEqual(seg.id, 0)
        self.assertEqual(seg.start_sec, 0.0)

        # Negative start
        with self.assertRaises(ValueError):
            ASRSegmentEvidence(id=1, start_sec=-0.5, end_sec=2.0, text="Invalid negative start")

        # end < start
        with self.assertRaises(ValueError):
            ASRSegmentEvidence(id=2, start_sec=3.0, end_sec=2.0, text="Invalid inverted interval")

        # no_speech_prob > 1.0
        with self.assertRaises(ValueError):
            ASRSegmentEvidence(id=3, start_sec=0.0, end_sec=2.0, text="Bad prob", no_speech_prob=1.5)

        # no_speech_prob < 0.0
        with self.assertRaises(ValueError):
            ASRSegmentEvidence(id=4, start_sec=0.0, end_sec=2.0, text="Bad prob", no_speech_prob=-0.1)

        # compression_ratio < 0.0
        with self.assertRaises(ValueError):
            ASRSegmentEvidence(id=5, start_sec=0.0, end_sec=2.0, text="Bad ratio", compression_ratio=-1.0)

        # Non-finite start (NaN / Inf)
        with self.assertRaises(ValueError):
            ASRSegmentEvidence(id=6, start_sec=float("nan"), end_sec=2.0, text="NaN start")

    def test_parsed_asr_words_structure(self):
        words = [
            CVDWordSpan("xin", 0.1, 0.4, 0.98, TimestampCoordinate.CROP_LOCAL),
            CVDWordSpan("chào", 0.4, 0.8, 0.95, TimestampCoordinate.CROP_LOCAL)
        ]
        parsed = ParsedASRWords(words=words, coordinate=TimestampCoordinate.CROP_LOCAL)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed.coordinate, TimestampCoordinate.CROP_LOCAL)
        self.assertEqual(parsed[0].word, "xin")
        self.assertEqual(parsed[1].word, "chào")
        self.assertTrue(bool(parsed))
        self.assertEqual(list(iter(parsed)), words)


if __name__ == "__main__":
    unittest.main()