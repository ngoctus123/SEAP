"""
Unit tests for FLR-RUN02 & FLR-RUN02B Feedback Ledger, Error Taxonomy, and Annotation Use Case.
Zero network / database IO.
"""

from datetime import datetime, timezone
import unittest
import uuid
from unittest.mock import MagicMock, patch

from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.auth.resource_authorizer import ResourceAction
from seap.domain.enums import ReviewAction
from seap.domain.exceptions import (
    InvariantViolationError,
    TenantIsolationError,
    StaleFeedbackAnnotationRevisionError,
    InvalidFeedbackAnnotationError,
)
from seap.domain.feedback import (
    FeedbackStage,
    FeedbackErrorType,
    FeedbackVerificationStatus,
    FeedbackEvent,
    FeedbackAnnotation,
)
from seap.application.use_cases.create_feedback_annotation import (
    CreateFeedbackAnnotationCommand,
    CreateFeedbackAnnotationUseCase,
)
from seap.application.services.feedback_metrics_service import FeedbackMetricsService


class TestFLRFeedbackLedgerUnit(unittest.TestCase):
    def setUp(self):
        self.tenant_id = uuid.uuid4()
        self.user_id = uuid.uuid4()

    # -------------------------------------------------------------------------
    # 1. FeedbackEvent Value Semantics
    # -------------------------------------------------------------------------
    def test_feedback_event_accept_scored_valid(self):
        ev = FeedbackEvent(
            id=uuid.uuid4(),
            tenant_id=self.tenant_id,
            submission_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            proposal_id=uuid.uuid4(),
            review_decision_id=uuid.uuid4(),
            criterion_id=uuid.uuid4(),
            rubric_revision_id=uuid.uuid4(),
            review_action=ReviewAction.ACCEPT,
            ai_value=8.5,
            human_value=8.5,
            ai_confidence=0.92,
            model_revision="m1",
            prompt_revision="p1",
            input_revision=1,
            proposal_revision=1,
            decision_revision=1,
            config_hash="h" * 64,
            trace_id="t1",
            created_at=datetime.now(timezone.utc),
        )
        self.assertEqual(ev.ai_value, 8.5)
        self.assertEqual(ev.human_value, 8.5)
        self.assertEqual(ev.input_revision, 1)

    def test_feedback_event_accept_abstention_valid(self):
        ev = FeedbackEvent(
            id=uuid.uuid4(),
            tenant_id=self.tenant_id,
            submission_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            proposal_id=uuid.uuid4(),
            review_decision_id=uuid.uuid4(),
            criterion_id=uuid.uuid4(),
            rubric_revision_id=uuid.uuid4(),
            review_action=ReviewAction.ACCEPT,
            ai_value=None,
            human_value=None,
            ai_confidence=None,
            model_revision="m1",
            prompt_revision=None,
            input_revision=1,
            proposal_revision=1,
            decision_revision=1,
            config_hash="h" * 64,
            trace_id=None,
            created_at=datetime.now(timezone.utc),
        )
        self.assertIsNone(ev.ai_value)
        self.assertIsNone(ev.human_value)
        self.assertEqual(ev.input_revision, 1)

    def test_feedback_event_accept_mismatch_raises_error(self):
        with self.assertRaises(InvariantViolationError):
            FeedbackEvent(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                submission_id=uuid.uuid4(),
                run_id=uuid.uuid4(),
                proposal_id=uuid.uuid4(),
                review_decision_id=uuid.uuid4(),
                criterion_id=uuid.uuid4(),
                rubric_revision_id=uuid.uuid4(),
                review_action=ReviewAction.ACCEPT,
                ai_value=8.5,
                human_value=9.0,  # Mismatch for ACCEPT
                ai_confidence=0.9,
                model_revision="m1",
                prompt_revision=None,
                input_revision=1,
                proposal_revision=1,
                decision_revision=1,
                config_hash="h" * 64,
                trace_id=None,
                created_at=datetime.now(timezone.utc),
            )

    def test_feedback_event_reject_with_score_raises_error(self):
        with self.assertRaises(InvariantViolationError):
            FeedbackEvent(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                submission_id=uuid.uuid4(),
                run_id=uuid.uuid4(),
                proposal_id=uuid.uuid4(),
                review_decision_id=uuid.uuid4(),
                criterion_id=uuid.uuid4(),
                rubric_revision_id=uuid.uuid4(),
                review_action=ReviewAction.REJECT,
                ai_value=8.0,
                human_value=7.0,  # REJECT forbids human_value
                ai_confidence=0.8,
                model_revision="m1",
                prompt_revision=None,
                input_revision=1,
                proposal_revision=1,
                decision_revision=1,
                config_hash="h" * 64,
                trace_id=None,
                created_at=datetime.now(timezone.utc),
            )

    def test_feedback_event_override_without_score_raises_error(self):
        with self.assertRaises(InvariantViolationError):
            FeedbackEvent(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                submission_id=uuid.uuid4(),
                run_id=uuid.uuid4(),
                proposal_id=uuid.uuid4(),
                review_decision_id=uuid.uuid4(),
                criterion_id=uuid.uuid4(),
                rubric_revision_id=uuid.uuid4(),
                review_action=ReviewAction.OVERRIDE,
                ai_value=8.0,
                human_value=None,  # OVERRIDE requires human_value
                ai_confidence=0.8,
                model_revision="m1",
                prompt_revision=None,
                input_revision=1,
                proposal_revision=1,
                decision_revision=1,
                config_hash="h" * 64,
                trace_id=None,
                created_at=datetime.now(timezone.utc),
            )

    def test_feedback_event_input_revision_zero_rejected(self):
        """Workstream D / P1-01: input_revision = 0 must be rejected."""
        with self.assertRaises(InvariantViolationError) as cm:
            FeedbackEvent(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                submission_id=uuid.uuid4(),
                run_id=uuid.uuid4(),
                proposal_id=uuid.uuid4(),
                review_decision_id=uuid.uuid4(),
                criterion_id=uuid.uuid4(),
                rubric_revision_id=uuid.uuid4(),
                review_action=ReviewAction.ACCEPT,
                ai_value=8.0,
                human_value=8.0,
                ai_confidence=0.9,
                model_revision="m1",
                prompt_revision=None,
                input_revision=0,
                proposal_revision=1,
                decision_revision=1,
                config_hash="h" * 64,
                trace_id=None,
                created_at=datetime.now(timezone.utc),
            )
        self.assertIn("input_revision must be >= 1", str(cm.exception))

    def test_feedback_event_input_revision_negative_rejected(self):
        """Workstream D / P1-01: input_revision < 0 must be rejected."""
        with self.assertRaises(InvariantViolationError) as cm:
            FeedbackEvent(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                submission_id=uuid.uuid4(),
                run_id=uuid.uuid4(),
                proposal_id=uuid.uuid4(),
                review_decision_id=uuid.uuid4(),
                criterion_id=uuid.uuid4(),
                rubric_revision_id=uuid.uuid4(),
                review_action=ReviewAction.ACCEPT,
                ai_value=8.0,
                human_value=8.0,
                ai_confidence=0.9,
                model_revision="m1",
                prompt_revision=None,
                input_revision=-1,
                proposal_revision=1,
                decision_revision=1,
                config_hash="h" * 64,
                trace_id=None,
                created_at=datetime.now(timezone.utc),
            )
        self.assertIn("input_revision must be >= 1", str(cm.exception))

    def test_feedback_event_input_revision_bool_rejected(self):
        """Workstream D / P1-01: input_revision as bool (True/False) must be rejected."""
        with self.assertRaises(InvariantViolationError) as cm:
            FeedbackEvent(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                submission_id=uuid.uuid4(),
                run_id=uuid.uuid4(),
                proposal_id=uuid.uuid4(),
                review_decision_id=uuid.uuid4(),
                criterion_id=uuid.uuid4(),
                rubric_revision_id=uuid.uuid4(),
                review_action=ReviewAction.ACCEPT,
                ai_value=8.0,
                human_value=8.0,
                ai_confidence=0.9,
                model_revision="m1",
                prompt_revision=None,
                input_revision=True,
                proposal_revision=1,
                decision_revision=1,
                config_hash="h" * 64,
                trace_id=None,
                created_at=datetime.now(timezone.utc),
            )
        self.assertIn("bool not allowed", str(cm.exception))

    def test_feedback_event_input_revision_string_rejected(self):
        """Workstream D / P1-01: input_revision as string must NOT be coerced and must be rejected."""
        with self.assertRaises(InvariantViolationError) as cm:
            FeedbackEvent(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                submission_id=uuid.uuid4(),
                run_id=uuid.uuid4(),
                proposal_id=uuid.uuid4(),
                review_decision_id=uuid.uuid4(),
                criterion_id=uuid.uuid4(),
                rubric_revision_id=uuid.uuid4(),
                review_action=ReviewAction.ACCEPT,
                ai_value=8.0,
                human_value=8.0,
                ai_confidence=0.9,
                model_revision="m1",
                prompt_revision=None,
                input_revision="1",
                proposal_revision=1,
                decision_revision=1,
                config_hash="h" * 64,
                trace_id=None,
                created_at=datetime.now(timezone.utc),
            )
        self.assertIn("must be a real integer", str(cm.exception))

    def test_feedback_event_positive_input_revision_accepted(self):
        """Workstream D / P1-01: input_revision >= 1 integer must be accepted."""
        ev = FeedbackEvent(
            id=uuid.uuid4(),
            tenant_id=self.tenant_id,
            submission_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            proposal_id=uuid.uuid4(),
            review_decision_id=uuid.uuid4(),
            criterion_id=uuid.uuid4(),
            rubric_revision_id=uuid.uuid4(),
            review_action=ReviewAction.ACCEPT,
            ai_value=8.0,
            human_value=8.0,
            ai_confidence=0.9,
            model_revision="m1",
            prompt_revision=None,
            input_revision=5,
            proposal_revision=1,
            decision_revision=1,
            config_hash="h" * 64,
            trace_id=None,
            created_at=datetime.now(timezone.utc),
        )
        self.assertEqual(ev.input_revision, 5)
        self.assertIsInstance(ev.input_revision, int)

    # -------------------------------------------------------------------------
    # 2. FeedbackAnnotation Invariants
    # -------------------------------------------------------------------------
    def test_annotation_excluded_without_comment_rejected(self):
        with self.assertRaises(InvalidFeedbackAnnotationError):
            FeedbackAnnotation(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                feedback_event_id=uuid.uuid4(),
                expected_revision=0,
                annotation_revision=1,
                stage=FeedbackStage.SCORING,
                error_type=FeedbackErrorType.WRONG_VALUE,
                reason_code="EXC1",
                reviewer_comment="",  # Empty comment on EXCLUDED
                verification_status=FeedbackVerificationStatus.EXCLUDED,
                actor_id=self.user_id,
                created_at=datetime.now(timezone.utc),
            )

    def test_annotation_invalid_revision_increment_rejected(self):
        with self.assertRaises(InvalidFeedbackAnnotationError):
            FeedbackAnnotation(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                feedback_event_id=uuid.uuid4(),
                expected_revision=0,
                annotation_revision=2,  # Must be expected + 1 = 1
                stage=FeedbackStage.SCORING,
                error_type=FeedbackErrorType.WRONG_VALUE,
                reason_code=None,
                reviewer_comment="Note",
                verification_status=FeedbackVerificationStatus.REVIEWED,
                actor_id=self.user_id,
                created_at=datetime.now(timezone.utc),
            )

    def test_annotation_raw_status_rejected_domain(self):
        """P0-01 Workstream A: FeedbackAnnotation domain entity rejects RAW status."""
        with self.assertRaises(InvalidFeedbackAnnotationError) as cm:
            FeedbackAnnotation(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                feedback_event_id=uuid.uuid4(),
                expected_revision=0,
                annotation_revision=1,
                stage=FeedbackStage.SCORING,
                error_type=FeedbackErrorType.WRONG_VALUE,
                reason_code=None,
                reviewer_comment="Attempting to persist RAW",
                verification_status=FeedbackVerificationStatus.RAW,
                actor_id=self.user_id,
                created_at=datetime.now(timezone.utc),
            )
        self.assertIn("RAW", str(cm.exception))

    def test_other_error_type_requires_comment_domain(self):
        """P1-03 Workstream D: error_type == OTHER requires non-empty comment in domain."""
        with self.assertRaises(InvalidFeedbackAnnotationError) as cm:
            FeedbackAnnotation(
                id=uuid.uuid4(),
                tenant_id=self.tenant_id,
                feedback_event_id=uuid.uuid4(),
                expected_revision=0,
                annotation_revision=1,
                stage=FeedbackStage.SYSTEM,
                error_type=FeedbackErrorType.OTHER,
                reason_code="OTHER1",
                reviewer_comment="   ",  # Whitespace only
                verification_status=FeedbackVerificationStatus.REVIEWED,
                actor_id=self.user_id,
                created_at=datetime.now(timezone.utc),
            )
        self.assertIn("OTHER", str(cm.exception))

    def test_other_error_type_with_comment_succeeds(self):
        """P1-03 Workstream D: error_type == OTHER succeeds with non-empty comment."""
        ann = FeedbackAnnotation(
            id=uuid.uuid4(),
            tenant_id=self.tenant_id,
            feedback_event_id=uuid.uuid4(),
            expected_revision=0,
            annotation_revision=1,
            stage=FeedbackStage.SYSTEM,
            error_type=FeedbackErrorType.OTHER,
            reason_code="OTHER1",
            reviewer_comment="Observed edge-case token segmentation glitch",
            verification_status=FeedbackVerificationStatus.REVIEWED,
            actor_id=self.user_id,
            created_at=datetime.now(timezone.utc),
        )
        self.assertEqual(ann.error_type, FeedbackErrorType.OTHER)
        self.assertIsNotNone(ann.reviewer_comment)

    # -------------------------------------------------------------------------
    # 3. CreateFeedbackAnnotationUseCase Role & Concurrency Gating
    # -------------------------------------------------------------------------
    def _create_mock_conn(self, latest_rev=0):
        conn = MagicMock()
        cur = MagicMock()
        # 1. event lookup query -> returns (id, submission_id)
        # 2. max annotation revision query -> returns (latest_rev,)
        cur.fetchone.side_effect = [
            (str(uuid.uuid4()), str(uuid.uuid4())),
            (latest_rev,),
        ]
        conn.cursor.return_value.__enter__.return_value = cur
        return conn

    def test_annotation_raw_status_rejected_use_case(self):
        """P0-01 Workstream A: CreateFeedbackAnnotationCommand & UseCase reject RAW status."""
        principal = AuthenticatedPrincipal(
            subject="ADM1",
            issuer="https://auth.seap.edu",
            tenant_id=self.tenant_id,
            role=UserRole.ADMIN,
            internal_user_id=self.user_id,
        )
        with self.assertRaises(InvalidFeedbackAnnotationError) as cm:
            CreateFeedbackAnnotationCommand(
                tenant_id=self.tenant_id,
                feedback_event_id=uuid.uuid4(),
                principal=principal,
                expected_revision=0,
                verification_status=FeedbackVerificationStatus.RAW,
            )
        self.assertIn("RAW", str(cm.exception))

        # UseCase direct check
        uc = CreateFeedbackAnnotationUseCase()
        conn = MagicMock()
        mock_cmd = MagicMock()
        mock_cmd.verification_status = FeedbackVerificationStatus.RAW
        mock_cmd.tenant_id = self.tenant_id
        mock_cmd.feedback_event_id = uuid.uuid4()
        mock_cmd.principal = principal
        with self.assertRaises(InvalidFeedbackAnnotationError):
            uc.execute(conn, mock_cmd)

    @patch("seap.application.use_cases.create_feedback_annotation.tenant_transaction_scope")
    def test_use_case_student_role_denied(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        principal = AuthenticatedPrincipal(
            subject="STU1",
            issuer="https://auth.seap.edu",
            tenant_id=self.tenant_id,
            role=UserRole.STUDENT,
            internal_user_id=self.user_id,
        )
        cmd = CreateFeedbackAnnotationCommand(
            tenant_id=self.tenant_id,
            feedback_event_id=uuid.uuid4(),
            principal=principal,
            expected_revision=0,
            verification_status=FeedbackVerificationStatus.REVIEWED,
            stage=FeedbackStage.ASR,
            error_type=FeedbackErrorType.WRONG_VALUE,
        )
        resolver = MagicMock()
        resolver.resolve.return_value = principal
        uc = CreateFeedbackAnnotationUseCase(identity_resolver=resolver)
        conn = self._create_mock_conn()

        with self.assertRaises(PermissionDeniedError) as cm:
            uc.execute(conn, cmd)
        self.assertIn("Students are not permitted", str(cm.exception))

    @patch("seap.application.use_cases.create_feedback_annotation.tenant_transaction_scope")
    def test_use_case_instructor_adjudicated_denied(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        principal = AuthenticatedPrincipal(
            subject="INST1",
            issuer="https://auth.seap.edu",
            tenant_id=self.tenant_id,
            role=UserRole.INSTRUCTOR,
            internal_user_id=self.user_id,
        )
        cmd = CreateFeedbackAnnotationCommand(
            tenant_id=self.tenant_id,
            feedback_event_id=uuid.uuid4(),
            principal=principal,
            expected_revision=0,
            verification_status=FeedbackVerificationStatus.ADJUDICATED,
            stage=FeedbackStage.ASR,
            error_type=FeedbackErrorType.WRONG_VALUE,
        )
        resolver = MagicMock()
        resolver.resolve.return_value = principal
        uc = CreateFeedbackAnnotationUseCase(identity_resolver=resolver)
        conn = self._create_mock_conn()

        with self.assertRaises(PermissionDeniedError) as cm:
            uc.execute(conn, cmd)
        self.assertIn("Only tenant administrators may adjudicate", str(cm.exception))

    @patch("seap.application.use_cases.create_feedback_annotation.tenant_transaction_scope")
    def test_use_case_stale_revision_detected(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        admin_principal = AuthenticatedPrincipal(
            subject="ADM1",
            issuer="https://auth.seap.edu",
            tenant_id=self.tenant_id,
            role=UserRole.ADMIN,
            internal_user_id=self.user_id,
        )
        cmd = CreateFeedbackAnnotationCommand(
            tenant_id=self.tenant_id,
            feedback_event_id=uuid.uuid4(),
            principal=admin_principal,
            expected_revision=0,  # Expects 0
            verification_status=FeedbackVerificationStatus.ADJUDICATED,
            stage=FeedbackStage.ASR,
            error_type=FeedbackErrorType.WRONG_VALUE,
        )
        resolver = MagicMock()
        resolver.resolve.return_value = admin_principal
        uc = CreateFeedbackAnnotationUseCase(identity_resolver=resolver)
        # DB has latest_rev = 1
        conn = self._create_mock_conn(latest_rev=1)

        with self.assertRaises(StaleFeedbackAnnotationRevisionError):
            uc.execute(conn, cmd)

    @patch("seap.application.use_cases.create_feedback_annotation.tenant_transaction_scope")
    def test_use_case_admin_adjudicated_success(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        admin_principal = AuthenticatedPrincipal(
            subject="ADM1",
            issuer="https://auth.seap.edu",
            tenant_id=self.tenant_id,
            role=UserRole.ADMIN,
            internal_user_id=self.user_id,
        )
        cmd = CreateFeedbackAnnotationCommand(
            tenant_id=self.tenant_id,
            feedback_event_id=uuid.uuid4(),
            principal=admin_principal,
            expected_revision=0,
            verification_status=FeedbackVerificationStatus.ADJUDICATED,
            stage=FeedbackStage.SCORING,
            error_type=FeedbackErrorType.WRONG_VALUE,
            reviewer_comment="Verified error by senior reviewer",
        )
        resolver = MagicMock()
        resolver.resolve.return_value = admin_principal
        uc = CreateFeedbackAnnotationUseCase(identity_resolver=resolver)
        conn = self._create_mock_conn(latest_rev=0)

        annotation = uc.execute(conn, cmd)
        self.assertEqual(annotation.annotation_revision, 1)
        self.assertEqual(annotation.verification_status, FeedbackVerificationStatus.ADJUDICATED)
        self.assertEqual(annotation.error_type, FeedbackErrorType.WRONG_VALUE)

    # -------------------------------------------------------------------------
    # 4. Metrics Confidence Threshold Validation (P2-02 Workstream E)
    # -------------------------------------------------------------------------
    def test_confidence_threshold_below_zero_rejected(self):
        service = FeedbackMetricsService()
        conn = MagicMock()
        with self.assertRaises(ValueError) as cm:
            service.compute_metrics(conn, self.tenant_id, confidence_threshold=-0.1)
        self.assertIn("within [0.0, 1.0]", str(cm.exception))

    def test_confidence_threshold_above_one_rejected(self):
        service = FeedbackMetricsService()
        conn = MagicMock()
        with self.assertRaises(ValueError) as cm:
            service.compute_metrics(conn, self.tenant_id, confidence_threshold=1.05)
        self.assertIn("within [0.0, 1.0]", str(cm.exception))

    def test_confidence_threshold_nan_rejected(self):
        service = FeedbackMetricsService()
        conn = MagicMock()
        with self.assertRaises(ValueError) as cm:
            service.compute_metrics(conn, self.tenant_id, confidence_threshold=float("nan"))
        self.assertIn("finite numeric", str(cm.exception))

        with self.assertRaises(ValueError) as cm2:
            service.compute_metrics(conn, self.tenant_id, confidence_threshold=float("inf"))
        self.assertIn("finite numeric", str(cm2.exception))


if __name__ == "__main__":
    unittest.main()
