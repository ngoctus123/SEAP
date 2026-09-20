"""
Unit Tests for SEAP FLR-RUN01 HITL Domain Models and Invariants.
Verifies RubricRevision, RubricCriterion, Evidence, ScoreProposal, and ReviewDecision.
"""

import unittest
import uuid
from datetime import datetime, timezone

from seap.domain.enums import ReviewAction
from seap.domain.exceptions import (
    InvariantViolationError,
    RubricBoundsError,
    InvalidProposalError,
    InvalidEvidenceIntervalError,
    StaleReviewRevisionError,
)
from seap.domain.rubric import (
    RubricRevisionStatus,
    RubricRevision,
    RubricCriterion,
)
from seap.domain.evidence import (
    EvidenceStatus,
    EvidenceType,
    Evidence,
)
from seap.domain.proposal import (
    ProposalStatus,
    ScoreProposal,
)
from seap.domain.review import (
    ReviewDecision,
)


class TestFLRRubricDomain(unittest.TestCase):
    """
    Unit tests validating core domain invariants mandated by Astra Master Plan (FLR-RUN01).
    """

    def setUp(self):
        self.tenant_id = str(uuid.uuid4())
        self.rubric_rev_id = str(uuid.uuid4())
        self.criterion_id = str(uuid.uuid4())
        self.run_id = str(uuid.uuid4())
        self.proposal_id = str(uuid.uuid4())
        self.reviewer_id = str(uuid.uuid4())
        self.valid_hash = "a" * 64

    # -------------------------------------------------------------------------
    # 1. RubricRevision & RubricCriterion Invariants
    # -------------------------------------------------------------------------
    def test_rubric_revision_valid(self):
        rev = RubricRevision(
            id=self.rubric_rev_id,
            tenant_id=self.tenant_id,
            rubric_key="PRESENTATION_STANDARD_V1",
            revision=1,
            title="Presentation Rubric Standard V1",
            content_hash=self.valid_hash,
            status=RubricRevisionStatus.PUBLISHED,
        )
        self.assertEqual(rev.revision, 1)
        self.assertEqual(rev.status, RubricRevisionStatus.PUBLISHED)
        self.assertIsNotNone(rev.created_at)

    def test_rubric_revision_invalid_hash_or_revision(self):
        # Revision must be >= 1
        with self.assertRaises(InvariantViolationError):
            RubricRevision(
                id=self.rubric_rev_id,
                tenant_id=self.tenant_id,
                rubric_key="RUBRIC_KEY",
                revision=0,
                title="Invalid Revision",
                content_hash=self.valid_hash,
            )

        # Hash must be 64-character hex
        with self.assertRaises(InvariantViolationError):
            RubricRevision(
                id=self.rubric_rev_id,
                tenant_id=self.tenant_id,
                rubric_key="RUBRIC_KEY",
                revision=1,
                title="Invalid Hash",
                content_hash="too_short_hash",
            )

    def test_rubric_criterion_bounds_validation(self):
        criterion = RubricCriterion(
            id=self.criterion_id,
            tenant_id=self.tenant_id,
            rubric_revision_id=self.rubric_rev_id,
            criterion_key="FLUENCY",
            title="Fluency and Coherence",
            min_value=0.0,
            max_value=10.0,
            weight=1.5,
            ordinal_position=1,
        )
        # Valid scores inside bounds
        criterion.validate_score(0.0)
        criterion.validate_score(5.5)
        criterion.validate_score(10.0)

        # Score out of bounds (< min_value)
        with self.assertRaises(RubricBoundsError):
            criterion.validate_score(-0.1)

        # Score out of bounds (> max_value)
        with self.assertRaises(RubricBoundsError):
            criterion.validate_score(10.01)

        # Null score rejected
        with self.assertRaises(RubricBoundsError):
            criterion.validate_score(None)

    def test_rubric_criterion_invalid_min_max_or_weight(self):
        # min_value > max_value rejected
        with self.assertRaises(InvariantViolationError):
            RubricCriterion(
                id=self.criterion_id,
                tenant_id=self.tenant_id,
                rubric_revision_id=self.rubric_rev_id,
                criterion_key="CONTENT",
                title="Content",
                min_value=10.0,
                max_value=5.0,
            )

        # Negative weight rejected
        with self.assertRaises(InvariantViolationError):
            RubricCriterion(
                id=self.criterion_id,
                tenant_id=self.tenant_id,
                rubric_revision_id=self.rubric_rev_id,
                criterion_key="CONTENT",
                title="Content",
                min_value=0.0,
                max_value=10.0,
                weight=-0.5,
            )

    # -------------------------------------------------------------------------
    # 2. Evidence Interval & Typed Absence Invariants (P1-03)
    # -------------------------------------------------------------------------
    def test_valid_evidence_with_audio_span(self):
        ev = Evidence(
            id=str(uuid.uuid4()),
            tenant_id=self.tenant_id,
            run_id=self.run_id,
            criterion_id=self.criterion_id,
            rubric_revision_id=self.rubric_rev_id,
            source_revision=1,
            word_ids=("w1", "w2", "w3"),
            audio_start_ms=1200,
            audio_end_ms=4500,
            method_revision="v1",
            status=EvidenceStatus.VALID,
            evidence_type=EvidenceType.SPAN_DIRECT,
        )
        self.assertEqual(ev.audio_start_ms, 1200)
        self.assertEqual(ev.audio_end_ms, 4500)
        # Validate against enclosing asset duration
        ev.validate_bounds(5000)
        with self.assertRaises(InvalidEvidenceIntervalError):
            ev.validate_bounds(4000)

    def test_evidence_typed_absence_accepted_without_fabricated_span(self):
        # Master Plan & P1-03: Do not fabricate word/audio spans for 'missing content' evidence.
        # Coverage scope is required.
        ev_absence = Evidence(
            id=str(uuid.uuid4()),
            tenant_id=self.tenant_id,
            run_id=self.run_id,
            criterion_id=self.criterion_id,
            rubric_revision_id=self.rubric_rev_id,
            source_revision=1,
            word_ids=(),
            audio_start_ms=None,
            audio_end_ms=None,
            method_revision="v1",
            status=EvidenceStatus.VALID,
            evidence_type=EvidenceType.ABSENCE_OBSERVED,
            coverage_scope="Inspected entire speech transcript; key greeting was missing",
        )
        self.assertIsNone(ev_absence.audio_start_ms)
        self.assertIsNone(ev_absence.audio_end_ms)
        self.assertEqual(ev_absence.evidence_type, EvidenceType.ABSENCE_OBSERVED)
        self.assertEqual(ev_absence.coverage_scope, "Inspected entire speech transcript; key greeting was missing")
        # Bounds check passes cleanly on absence evidence
        ev_absence.validate_bounds(1000)

    def test_evidence_type_anchor_invariants(self):
        # SPAN_DIRECT with neither words nor audio span is rejected (P1-03)
        with self.assertRaises(InvariantViolationError):
            Evidence(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                word_ids=(),
                audio_start_ms=None,
                audio_end_ms=None,
                evidence_type=EvidenceType.SPAN_DIRECT,
            )

        # ABSENCE_OBSERVED with fabricated audio span is rejected
        with self.assertRaises(InvariantViolationError):
            Evidence(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                audio_start_ms=100,
                audio_end_ms=500,
                evidence_type=EvidenceType.ABSENCE_OBSERVED,
                coverage_scope="Inspected scope",
            )

        # ABSENCE_OBSERVED with fabricated word_ids is rejected
        with self.assertRaises(InvariantViolationError):
            Evidence(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                word_ids=("w1",),
                evidence_type=EvidenceType.ABSENCE_OBSERVED,
                coverage_scope="Inspected scope",
            )

        # ABSENCE_OBSERVED without coverage_scope is rejected
        with self.assertRaises(InvariantViolationError):
            Evidence(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                evidence_type=EvidenceType.ABSENCE_OBSERVED,
                coverage_scope=None,
            )

    def test_invalid_evidence_interval_rejected(self):
        # Negative start_ms
        with self.assertRaises(InvalidEvidenceIntervalError):
            Evidence(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                audio_start_ms=-10,
                audio_end_ms=100,
            )

        # start_ms >= end_ms
        with self.assertRaises(InvalidEvidenceIntervalError):
            Evidence(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                audio_start_ms=500,
                audio_end_ms=500,
            )

        with self.assertRaises(InvalidEvidenceIntervalError):
            Evidence(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                audio_start_ms=1000,
                audio_end_ms=500,
            )

        # Partial span (start without end)
        with self.assertRaises(InvalidEvidenceIntervalError):
            Evidence(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                audio_start_ms=100,
                audio_end_ms=None,
            )

    # -------------------------------------------------------------------------
    # 3. ScoreProposal Invariants (Abstention & Rubric Binding)
    # -------------------------------------------------------------------------
    def test_score_proposal_abstention_with_null_value(self):
        # Master Plan: "proposed_value = NULL is valid when the evaluator abstains."
        prop = ScoreProposal(
            id=self.proposal_id,
            tenant_id=self.tenant_id,
            run_id=self.run_id,
            criterion_id=self.criterion_id,
            rubric_revision_id=self.rubric_rev_id,
            model_revision="whisper-large-v3:rubric-eval-v1",
            proposed_value=None,
            rationale="Insufficient acoustic or presentation evidence to evaluate.",
            confidence=None,
        )
        self.assertIsNone(prop.proposed_value)
        self.assertEqual(prop.status, ProposalStatus.ABSTAINED)

    def test_score_proposal_with_value_and_confidence(self):
        prop = ScoreProposal(
            id=self.proposal_id,
            tenant_id=self.tenant_id,
            run_id=self.run_id,
            criterion_id=self.criterion_id,
            rubric_revision_id=self.rubric_rev_id,
            model_revision="whisper-large-v3:rubric-eval-v1",
            proposed_value=8.5,
            rationale="Strong clarity, consistent delivery, clear evidence spans.",
            confidence=0.92,
        )
        self.assertEqual(prop.proposed_value, 8.5)
        self.assertEqual(prop.confidence, 0.92)
        self.assertEqual(prop.status, ProposalStatus.PROPOSED)

        # Invalid confidence out of range [0.0, 1.0]
        with self.assertRaises(InvariantViolationError):
            ScoreProposal(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                run_id=self.run_id,
                criterion_id=self.criterion_id,
                rubric_revision_id=self.rubric_rev_id,
                model_revision="model-v1",
                proposed_value=7.0,
                confidence=1.05,
            )

    def test_proposal_references_fixed_rubric_revision(self):
        criterion = RubricCriterion(
            id=self.criterion_id,
            tenant_id=self.tenant_id,
            rubric_revision_id=self.rubric_rev_id,
            criterion_key="FLUENCY",
            title="Fluency",
            min_value=0.0,
            max_value=10.0,
        )

        valid_prop = ScoreProposal(
            id=self.proposal_id,
            tenant_id=self.tenant_id,
            run_id=self.run_id,
            criterion_id=self.criterion_id,
            rubric_revision_id=self.rubric_rev_id,
            model_revision="eval-v1",
            proposed_value=7.5,
        )
        valid_prop.validate_against_criterion(criterion)

        # Mismatched rubric revision
        other_rev_id = str(uuid.uuid4())
        mismatched_prop = ScoreProposal(
            id=str(uuid.uuid4()),
            tenant_id=self.tenant_id,
            run_id=self.run_id,
            criterion_id=self.criterion_id,
            rubric_revision_id=other_rev_id,
            model_revision="eval-v1",
            proposed_value=7.5,
        )
        with self.assertRaises(InvalidProposalError):
            mismatched_prop.validate_against_criterion(criterion)

    # -------------------------------------------------------------------------
    # 4. ReviewDecision Invariants (ACCEPT, REJECT, OVERRIDE, Optimistic Revision)
    # -------------------------------------------------------------------------
    def test_accept_decision_preserves_proposed_value(self):
        prop = ScoreProposal(
            id=self.proposal_id,
            tenant_id=self.tenant_id,
            run_id=self.run_id,
            criterion_id=self.criterion_id,
            rubric_revision_id=self.rubric_rev_id,
            model_revision="eval-v1",
            proposed_value=8.0,
        )
        crit = RubricCriterion(
            id=self.criterion_id,
            tenant_id=self.tenant_id,
            rubric_revision_id=self.rubric_rev_id,
            criterion_key="FLUENCY",
            title="Fluency",
            min_value=0.0,
            max_value=10.0,
        )

        # ACCEPT with None final_value: valid, preserves proposal
        decision = ReviewDecision(
            id=str(uuid.uuid4()),
            tenant_id=self.tenant_id,
            proposal_id=self.proposal_id,
            reviewer_id=self.reviewer_id,
            expected_revision=0,
            decision_revision=1,
            action=ReviewAction.ACCEPT,
            reason="Agreed with AI assessment",
            final_value=None,
        )
        decision.validate_against_context(prop, crit)
        self.assertEqual(decision.action, ReviewAction.ACCEPT)

        # ACCEPT with conflicting value: rejected
        bad_accept = ReviewDecision(
            id=str(uuid.uuid4()),
            tenant_id=self.tenant_id,
            proposal_id=self.proposal_id,
            reviewer_id=self.reviewer_id,
            expected_revision=0,
            decision_revision=1,
            action=ReviewAction.ACCEPT,
            final_value=6.0,  # AI proposed 8.0, cannot tamper under ACCEPT
        )
        with self.assertRaises(InvariantViolationError):
            bad_accept.validate_against_context(prop, crit)

    def test_reject_decision_requires_reason_and_null_value(self):
        # REJECT without reason: rejected
        with self.assertRaises(InvariantViolationError):
            ReviewDecision(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                proposal_id=self.proposal_id,
                reviewer_id=self.reviewer_id,
                expected_revision=0,
                decision_revision=1,
                action=ReviewAction.REJECT,
                reason=None,
            )

        # REJECT with final_value: rejected
        with self.assertRaises(InvariantViolationError):
            ReviewDecision(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                proposal_id=self.proposal_id,
                reviewer_id=self.reviewer_id,
                expected_revision=0,
                decision_revision=1,
                action=ReviewAction.REJECT,
                reason="Audio contains foreign language speech",
                final_value=0.0,
            )

        # Valid REJECT
        valid_reject = ReviewDecision(
            id=str(uuid.uuid4()),
            tenant_id=self.tenant_id,
            proposal_id=self.proposal_id,
            reviewer_id=self.reviewer_id,
            expected_revision=0,
            decision_revision=1,
            action=ReviewAction.REJECT,
            reason="Evidence spans belong to introductory greeting, not main presentation body.",
            final_value=None,
        )
        self.assertEqual(valid_reject.action, ReviewAction.REJECT)

    def test_override_decision_requires_reason_and_bounded_value(self):
        crit = RubricCriterion(
            id=self.criterion_id,
            tenant_id=self.tenant_id,
            rubric_revision_id=self.rubric_rev_id,
            criterion_key="PRONUNCIATION",
            title="Pronunciation",
            min_value=0.0,
            max_value=10.0,
        )
        prop = ScoreProposal(
            id=self.proposal_id,
            tenant_id=self.tenant_id,
            run_id=self.run_id,
            criterion_id=self.criterion_id,
            rubric_revision_id=self.rubric_rev_id,
            model_revision="eval-v1",
            proposed_value=5.0,
        )

        # OVERRIDE without reason: rejected
        with self.assertRaises(InvariantViolationError):
            ReviewDecision(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                proposal_id=self.proposal_id,
                reviewer_id=self.reviewer_id,
                expected_revision=0,
                decision_revision=1,
                action=ReviewAction.OVERRIDE,
                reason=None,
                final_value=8.0,
            )

        # OVERRIDE without final_value: rejected
        with self.assertRaises(InvariantViolationError):
            ReviewDecision(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                proposal_id=self.proposal_id,
                reviewer_id=self.reviewer_id,
                expected_revision=0,
                decision_revision=1,
                action=ReviewAction.OVERRIDE,
                reason="Correction needed",
                final_value=None,
            )

        # OVERRIDE with score outside criterion bounds [0.0, 10.0]: rejected
        out_of_bounds_override = ReviewDecision(
            id=str(uuid.uuid4()),
            tenant_id=self.tenant_id,
            proposal_id=self.proposal_id,
            reviewer_id=self.reviewer_id,
            expected_revision=0,
            decision_revision=1,
            action=ReviewAction.OVERRIDE,
            reason="Extra credit given",
            final_value=12.5,
        )
        with self.assertRaises(RubricBoundsError):
            out_of_bounds_override.validate_against_context(prop, crit)

        # Valid OVERRIDE
        valid_override = ReviewDecision(
            id=str(uuid.uuid4()),
            tenant_id=self.tenant_id,
            proposal_id=self.proposal_id,
            reviewer_id=self.reviewer_id,
            expected_revision=0,
            decision_revision=1,
            action=ReviewAction.OVERRIDE,
            reason="Candidate demonstrated superior intonation missed by segmenter.",
            final_value=8.5,
        )
        valid_override.validate_against_context(prop, crit)
        self.assertEqual(valid_override.final_value, 8.5)

    def test_stale_review_revision_rejected(self):
        # decision_revision must strictly equal expected_revision + 1
        with self.assertRaises(InvariantViolationError):
            ReviewDecision(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                proposal_id=self.proposal_id,
                reviewer_id=self.reviewer_id,
                expected_revision=1,
                decision_revision=1,  # expected + 1 is 2, got 1
                action=ReviewAction.ACCEPT,
            )

        with self.assertRaises(InvariantViolationError):
            ReviewDecision(
                id=str(uuid.uuid4()),
                tenant_id=self.tenant_id,
                proposal_id=self.proposal_id,
                reviewer_id=self.reviewer_id,
                expected_revision=1,
                decision_revision=3,  # expected + 1 is 2, got 3
                action=ReviewAction.ACCEPT,
            )


if __name__ == "__main__":
    unittest.main()
