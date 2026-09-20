"""
Unit Tests for ReviewProposalUseCase (FLR-RUN01).
Verifies authorization boundaries, optimistic concurrency, and tamper resistance.
"""

import unittest
import uuid
from unittest.mock import MagicMock, patch

from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.auth.authorization_service import SubmissionAuthorizationService
from seap.application.use_cases.review_proposal import (
    SubmitReviewCommand,
    ReviewProposalUseCase,
)
from seap.domain.enums import ReviewAction
from seap.domain.exceptions import (
    InvariantViolationError,
    RubricBoundsError,
    StaleReviewRevisionError,
    TenantIsolationError,
    CorruptProposalLineageError,
    InvalidSubmissionStateError,
    UngroundedProposalError,
)


class TestFLRReviewUseCase(unittest.TestCase):
    """
    Unit test suite verifying application layer review workflow and authorization.
    """

    def setUp(self):
        self.tenant_a = uuid.uuid4()
        self.tenant_b = uuid.uuid4()
        self.submission_id = uuid.uuid4()
        self.proposal_id = uuid.uuid4()
        self.run_id = uuid.uuid4()
        self.criterion_id = uuid.uuid4()
        self.rubric_rev_id = uuid.uuid4()

        self.instructor_user_id = uuid.uuid4()
        self.instructor_principal = AuthenticatedPrincipal(
            tenant_id=self.tenant_a,
            issuer="https://auth.seap.edu",
            subject="INS_001",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=self.instructor_user_id,
        )

        self.student_principal = AuthenticatedPrincipal(
            tenant_id=self.tenant_a,
            issuer="https://auth.seap.edu",
            subject="STU_001",
            role=UserRole.STUDENT,
            scopes=frozenset({"submission:read"}),
            internal_user_id=uuid.uuid4(),
        )

        self.admin_user_id = uuid.uuid4()
        self.admin_principal = AuthenticatedPrincipal(
            tenant_id=self.tenant_a,
            issuer="https://auth.seap.edu",
            subject="ADMIN_001",
            role=UserRole.ADMIN,
            scopes=frozenset({"tenant:admin"}),
            internal_user_id=self.admin_user_id,
        )

    def _create_mock_conn(
        self,
        latest_decision_revision=0,
        submission_status="READY_FOR_REVIEW",
        run_rubric_rev_id=None,
        criterion_rubric_rev_id=None,
        proposed_value=7.5,
        evidence_rows=None,
        input_revision=1,
    ):
        """Build mock connection returning standard proposal, criterion, evidence, and concurrency rows."""
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur

        if run_rubric_rev_id is None:
            run_rubric_rev_id = self.rubric_rev_id
        if criterion_rubric_rev_id is None:
            criterion_rubric_rev_id = self.rubric_rev_id

        # Mock query sequence:
        # 1. Fetch proposal row (18 columns: includes input_revision)
        proposal_row = (
            str(self.proposal_id),
            str(self.tenant_a),
            str(self.run_id),
            str(self.criterion_id),
            str(self.rubric_rev_id),
            proposed_value,  # proposed_value
            "Good delivery",  # rationale
            0.85,  # confidence
            "model-v1",  # model_revision
            "prompt-v1",  # prompt_revision
            1,  # proposal_revision
            "PROPOSED",  # status
            [],  # evidence_ids (JSON column, ignored for authoritative review)
            str(self.submission_id),  # submission_id
            str(run_rubric_rev_id),  # run_rubric_revision_id
            submission_status,  # submission_status
            "c" * 64,  # config_hash
            input_revision,  # input_revision (authoritative from pipeline_runs)
        )

        # 2. Fetch criterion row
        criterion_row = (
            str(self.criterion_id),
            str(self.tenant_a),
            str(criterion_rubric_rev_id),
            "FLUENCY",
            "Fluency",
            "Fluency criterion",
            0.0,  # min_value
            10.0,  # max_value
            1.0,  # weight
            1,  # ordinal_position
        )

        # 3. Latest revision query
        concurrency_row = (latest_decision_revision,)

        cur.fetchone.side_effect = [
            proposal_row,
            criterion_row,
            concurrency_row,
        ]

        # Authoritative evidence query from score_proposal_evidence JOIN evidence
        if evidence_rows is None:
            # Default: 1 valid evidence row
            evidence_rows = [
                (str(uuid.uuid4()), "VALID", "SPAN_DIRECT", ["w1"], 100, 500, None)
            ]
        cur.fetchall.return_value = evidence_rows

        return conn

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_instructor_assigned_review_accept_success(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = self._create_mock_conn(latest_decision_revision=0)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        decision = use_case.execute(conn, cmd)

        self.assertEqual(decision.action, ReviewAction.ACCEPT)
        self.assertEqual(decision.decision_revision, 1)
        self.assertEqual(decision.reviewer_id, str(self.instructor_user_id))
        self.assertEqual(decision.final_value, 7.5)  # Preserved from proposal
        mock_auth.authorize_submission_access.assert_called_once()

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_instructor_override_with_valid_score_and_reason(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = self._create_mock_conn(latest_decision_revision=0)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.OVERRIDE,
            reason="Pronunciation issues not reflected in baseline score",
            final_value=6.0,
        )

        decision = use_case.execute(conn, cmd)
        self.assertEqual(decision.action, ReviewAction.OVERRIDE)
        self.assertEqual(decision.final_value, 6.0)
        self.assertEqual(decision.reason, "Pronunciation issues not reflected in baseline score")

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_unauthorized_student_role_rejected(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.student_principal
        mock_auth.authorize_submission_access.side_effect = PermissionDeniedError(
            "Students are not permitted to perform action 'REVIEW'", action="REVIEW"
        )

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = self._create_mock_conn()

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.student_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(PermissionDeniedError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_stale_expected_revision_triggers_concurrency_conflict(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        # Database already has decision_revision = 1, but reviewer submitted expected_revision = 0
        conn = self._create_mock_conn(latest_decision_revision=1)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(StaleReviewRevisionError):
            use_case.execute(conn, cmd)

    def test_cross_tenant_command_rejected_immediately(self):
        # Caller principal belongs to tenant A, but command specifies tenant B
        with self.assertRaises(TenantIsolationError):
            SubmitReviewCommand(
                tenant_id=self.tenant_b,
                proposal_id=self.proposal_id,
                principal=self.instructor_principal,  # Tenant A
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_proposal_not_found_raises_404(self, mock_scope):
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        cur.fetchone.return_value = None  # Proposal not found in this tenant

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(ResourceNotFoundError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_submission_lifecycle_processing_rejected(self, mock_scope):
        # P1-04: Submission in PROCESSING must fail closed
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = self._create_mock_conn(submission_status="PROCESSING")

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(InvalidSubmissionStateError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_submission_lifecycle_failed_rejected(self, mock_scope):
        # P1-04: Submission in FAILED must fail closed
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = self._create_mock_conn(submission_status="FAILED")

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(InvalidSubmissionStateError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_corrupt_lineage_run_rubric_mismatch_rejected(self, mock_scope):
        # P0-01, P0-02: Run rubric revision != proposal rubric revision
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        different_rubric_id = uuid.uuid4()
        conn = self._create_mock_conn(run_rubric_rev_id=different_rubric_id)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(CorruptProposalLineageError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_corrupt_lineage_criterion_rubric_mismatch_rejected(self, mock_scope):
        # P0-02: Criterion rubric revision != proposal rubric revision
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        different_rubric_id = uuid.uuid4()
        conn = self._create_mock_conn(criterion_rubric_rev_id=different_rubric_id)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(CorruptProposalLineageError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_out_of_bounds_proposed_score_rejected(self, mock_scope):
        # P0-02: AI proposed score out of bounds fails before constructing review decision
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = self._create_mock_conn(proposed_value=15.0)  # max is 10.0

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(RubricBoundsError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_unassigned_instructor_denied_before_lifecycle_check(self, mock_scope):
        """
        P1-01 / Workstream D: Authorization check occurs before revealing
        submission lifecycle details (e.g. FAILED status).
        """
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal
        # Instructor is NOT assigned to this submission
        mock_auth.authorize_submission_access.side_effect = PermissionDeniedError(
            "Instructor is not assigned to submission", action="REVIEW"
        )

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        # Even though submission is FAILED, authorization check must trigger FIRST
        conn = self._create_mock_conn(submission_status="FAILED")

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(PermissionDeniedError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_scored_proposal_with_zero_evidence_raises_ungrounded_error(self, mock_scope):
        """
        P0-02 / Workstream B: Scored proposal with zero authoritative evidence
        dependencies must fail closed with UngroundedProposalError.
        """
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        # Proposal has score 7.5, but 0 evidence rows returned from score_proposal_evidence
        conn = self._create_mock_conn(proposed_value=7.5, evidence_rows=[])

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(UngroundedProposalError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_abstained_proposal_with_zero_evidence_accepted(self, mock_scope):
        """
        P0-02 / Workstream B: Abstained proposal (proposed_value=None) allows
        0 evidence dependencies without error.
        """
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        # Abstained proposal with 0 evidence rows
        conn = self._create_mock_conn(proposed_value=None, evidence_rows=[])

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.REJECT,
            reason="Abstention accepted as no speech detected",
        )

        decision = use_case.execute(conn, cmd)
        self.assertEqual(decision.action, ReviewAction.REJECT)
        self.assertIsNone(decision.final_value)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_stale_evidence_blocks_review(self, mock_scope):
        """
        P0-03 / Workstream C: Evidence with status STALE fails closed.
        """
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        stale_ev = [(str(uuid.uuid4()), "STALE", "SPAN_DIRECT", ["w1"], 100, 500, None)]
        conn = self._create_mock_conn(proposed_value=7.0, evidence_rows=stale_ev)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(CorruptProposalLineageError) as cm:
            use_case.execute(conn, cmd)
        self.assertIn("non-usable status 'STALE'", str(cm.exception))

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_invalidated_evidence_blocks_review(self, mock_scope):
        """
        P0-03 / Workstream C: Evidence with status INVALIDATED fails closed.
        """
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        inv_ev = [(str(uuid.uuid4()), "INVALIDATED", "SPAN_DIRECT", ["w1"], 100, 500, None)]
        conn = self._create_mock_conn(proposed_value=7.0, evidence_rows=inv_ev)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(CorruptProposalLineageError) as cm:
            use_case.execute(conn, cmd)
        self.assertIn("non-usable status 'INVALIDATED'", str(cm.exception))

    # -------------------------------------------------------------------------
    # RUN02C Mandatory Tests - Authoritative Lineage Invariant
    # -------------------------------------------------------------------------
    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_review_rejects_missing_pipeline_input_revision(self, mock_scope):
        """Workstream D / P1-03: Missing pipeline_runs.input_revision fails closed."""
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = self._create_mock_conn(input_revision=None)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(CorruptProposalLineageError) as cm:
            use_case.execute(conn, cmd)
        self.assertIn("Authoritative pipeline_runs.input_revision is missing", str(cm.exception))

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_review_rejects_non_positive_pipeline_input_revision(self, mock_scope):
        """Workstream D / P1-03: input_revision <= 0 or bool fails closed."""
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)

        # Test zero
        conn_zero = self._create_mock_conn(input_revision=0)
        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )
        with self.assertRaises(CorruptProposalLineageError) as cm_zero:
            use_case.execute(conn_zero, cmd)
        self.assertIn("non-positive", str(cm_zero.exception))

        # Test negative
        conn_neg = self._create_mock_conn(input_revision=-5)
        with self.assertRaises(CorruptProposalLineageError) as cm_neg:
            use_case.execute(conn_neg, cmd)
        self.assertIn("non-positive", str(cm_neg.exception))

        # Test boolean
        conn_bool = self._create_mock_conn(input_revision=True)
        with self.assertRaises(CorruptProposalLineageError) as cm_bool:
            use_case.execute(conn_bool, cmd)
        self.assertIn("non-integer", str(cm_bool.exception))

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_review_preserves_authoritative_positive_input_revision(self, mock_scope):
        """Workstream D / P1-03: Authoritative positive integer input_revision is strictly preserved."""
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        conn = self._create_mock_conn(input_revision=42)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        decision = use_case.execute(conn, cmd)
        self.assertIsNotNone(decision)
        # Verify from cursor execute arguments that feedback_events received input_revision=42
        cur = conn.cursor.return_value.__enter__.return_value
        feedback_insert_call = None
        for call in cur.execute.call_args_list:
            sql, params = call[0]
            if "INSERT INTO feedback_events" in sql:
                feedback_insert_call = params
                break

        self.assertIsNotNone(feedback_insert_call, "feedback_events insert must have been executed")
        # index 14 in insert_feedback_sql is input_revision
        self.assertEqual(feedback_insert_call[14], 42)

    # -------------------------------------------------------------------------
    # RUN02D Mandatory Tests - Authorization-First Security Invariant
    # -------------------------------------------------------------------------
    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_unassigned_instructor_denied_before_input_revision_lineage_check(self, mock_scope):
        """
        RUN02D / Workstream B: Authorization failure triggers BEFORE validating
        input_revision lineage. Unassigned instructor receives PermissionDeniedError,
        not CorruptProposalLineageError, even when input_revision is invalid (0).
        """
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal
        mock_auth.authorize_submission_access.side_effect = PermissionDeniedError(
            "Instructor is not assigned to submission", action="REVIEW"
        )

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        # Invalid input_revision = 0 in pipeline_runs
        conn = self._create_mock_conn(input_revision=0)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(PermissionDeniedError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_unauthorized_caller_cannot_observe_missing_input_revision(self, mock_scope):
        """
        RUN02D / Workstream B: Unauthorized caller cannot observe missing input_revision.
        Receives PermissionDeniedError, not CorruptProposalLineageError.
        """
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.student_principal
        mock_auth.authorize_submission_access.side_effect = PermissionDeniedError(
            "Students are not permitted to perform action 'REVIEW'", action="REVIEW"
        )

        use_case = ReviewProposalUseCase(auth_service=mock_auth)
        # Authoritative pipeline_runs.input_revision is None
        conn = self._create_mock_conn(input_revision=None)

        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.student_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )

        with self.assertRaises(PermissionDeniedError):
            use_case.execute(conn, cmd)

    @patch("seap.application.use_cases.review_proposal.tenant_transaction_scope")
    def test_unauthorized_caller_cannot_observe_non_positive_input_revision(self, mock_scope):
        """
        RUN02D / Workstream B: Unauthorized caller cannot observe negative or boolean
        input_revision corruption. Receives PermissionDeniedError.
        """
        mock_scope.return_value.__enter__.return_value = None
        mock_auth = MagicMock()
        mock_auth._identity_resolver.resolve.return_value = self.instructor_principal
        mock_auth.authorize_submission_access.side_effect = PermissionDeniedError(
            "Instructor is not assigned to submission", action="REVIEW"
        )

        use_case = ReviewProposalUseCase(auth_service=mock_auth)

        # Test negative integer
        conn_neg = self._create_mock_conn(input_revision=-1)
        cmd = SubmitReviewCommand(
            tenant_id=self.tenant_a,
            proposal_id=self.proposal_id,
            principal=self.instructor_principal,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
        )
        with self.assertRaises(PermissionDeniedError):
            use_case.execute(conn_neg, cmd)

        # Test boolean
        conn_bool = self._create_mock_conn(input_revision=False)
        with self.assertRaises(PermissionDeniedError):
            use_case.execute(conn_bool, cmd)


if __name__ == "__main__":
    unittest.main()

