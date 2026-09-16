"""Unit tests for SEAP Contextual Voice Decision (CVD) Policy Engine."""

import unittest
from seap.voice.contracts import (
    UncertaintySpan,
    UncertaintyType,
    Candidate,
    CandidateSource,
    DecisionStatus,
    TimingStatus
)
from seap.voice.policy import evaluate_decision, is_protected_token


class TestCVDPolicy(unittest.TestCase):
    def test_protected_token_detection(self):
        self.assertTrue(is_protected_token("not"))
        self.assertTrue(is_protected_token("không"))
        self.assertTrue(is_protected_token("never"))
        self.assertTrue(is_protected_token("chẳng"))
        self.assertTrue(is_protected_token("5"))
        self.assertTrue(is_protected_token("hai"))
        self.assertTrue(is_protected_token("seven"))
        self.assertFalse(is_protected_token("friend"))
        self.assertFalse(is_protected_token("sương"))

    def test_select_alternative_high_confidence(self):
        span = UncertaintySpan(
            span_id="span-en-01",
            token_index=0,
            baseline_text="mine",
            start_sec=1.0,
            end_sec=1.4,
            uncertainty_type=UncertaintyType.HOMOPHONE_CONFUSION,
            confidence=0.60,
            confusion_set=["mine", "my"]
        )
        candidates = [
            Candidate("mine", CandidateSource.BASELINE, confidence=0.60, context_alignment_score=0.4),
            Candidate("my", CandidateSource.GROQ_CHALLENGER, confidence=0.85, context_alignment_score=0.9)
        ]
        decision = evaluate_decision(span, candidates, has_precise_timing=True)
        self.assertEqual(decision.status, DecisionStatus.SELECT_ALTERNATIVE)
        self.assertEqual(decision.selected_text, "my")
        self.assertEqual(decision.timing_status, TimingStatus.PRECISE_ALIGNED)
        self.assertFalse(decision.protected_guard_triggered)
        self.assertGreaterEqual(decision.confidence_delta, 0.15)
        self.assertEqual(len(decision.candidates), 2)

    def test_keep_baseline_when_no_challenger(self):
        span = UncertaintySpan(
            span_id="span-en-02",
            token_index=0,
            baseline_text="right",
            start_sec=0.5,
            end_sec=0.9,
            uncertainty_type=UncertaintyType.HOMOPHONE_CONFUSION,
            confidence=0.80,
            confusion_set=["right", "write"]
        )
        candidates = [
            Candidate("right", CandidateSource.BASELINE, confidence=0.80, context_alignment_score=0.5)
        ]
        decision = evaluate_decision(span, candidates)
        self.assertEqual(decision.status, DecisionStatus.KEEP_BASELINE)
        self.assertEqual(decision.selected_text, "right")
        self.assertEqual(decision.timing_status, TimingStatus.UNALTERED)

    def test_needs_review_on_borderline_delta(self):
        span = UncertaintySpan(
            span_id="span-vi-01",
            token_index=0,
            baseline_text="sương",
            start_sec=2.0,
            end_sec=2.4,
            uncertainty_type=UncertaintyType.HOMOPHONE_CONFUSION,
            confidence=0.70,
            confusion_set=["sương", "xương"]
        )
        # Delta = 0.05, context score = 0.60 (< 0.85)
        candidates = [
            Candidate("sương", CandidateSource.BASELINE, confidence=0.70, context_alignment_score=0.5),
            Candidate("xương", CandidateSource.GROQ_CHALLENGER, confidence=0.75, context_alignment_score=0.6)
        ]
        decision = evaluate_decision(span, candidates)
        self.assertEqual(decision.status, DecisionStatus.NEEDS_REVIEW)
        self.assertEqual(decision.selected_text, "sương")
        self.assertFalse(decision.protected_guard_triggered)

    def test_protected_negation_guard_baseline(self):
        span = UncertaintySpan(
            span_id="span-vi-neg",
            token_index=0,
            baseline_text="không",
            start_sec=0.8,
            end_sec=1.1,
            uncertainty_type=UncertaintyType.LOW_ACOUSTIC_CONFIDENCE,
            confidence=0.50,
            confusion_set=["không", "khuông"]
        )
        candidates = [
            Candidate("không", CandidateSource.BASELINE, confidence=0.50, context_alignment_score=0.5),
            Candidate("khuông", CandidateSource.GROQ_CHALLENGER, confidence=0.90, context_alignment_score=0.9)
        ]
        decision = evaluate_decision(span, candidates)
        self.assertEqual(decision.status, DecisionStatus.NEEDS_REVIEW)
        self.assertTrue(decision.protected_guard_triggered)
        self.assertEqual(decision.selected_text, "không")

    def test_protected_negation_guard_challenger(self):
        span = UncertaintySpan(
            span_id="span-en-swap-neg",
            token_index=0,
            baseline_text="lot",
            start_sec=1.5,
            end_sec=1.8,
            uncertainty_type=UncertaintyType.LOW_ACOUSTIC_CONFIDENCE,
            confidence=0.60,
            confusion_set=["lot", "not"]
        )
        candidates = [
            Candidate("lot", CandidateSource.BASELINE, confidence=0.60, context_alignment_score=0.5),
            Candidate("not", CandidateSource.GROQ_CHALLENGER, confidence=0.95, context_alignment_score=0.9)
        ]
        decision = evaluate_decision(span, candidates)
        self.assertEqual(decision.status, DecisionStatus.NEEDS_REVIEW)
        self.assertTrue(decision.protected_guard_triggered)
        self.assertEqual(decision.selected_text, "lot")


if __name__ == "__main__":
    unittest.main()