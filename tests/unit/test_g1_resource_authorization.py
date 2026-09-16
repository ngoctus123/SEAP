"""
Unit Tests for SEAP Resource Authorization Matrix, Identity Resolver, and Scope Helper (Gate 1.4).
Validates:
- Complete role-action allowlist matrix across Student, Instructor, and Admin
- Explicit rejection of unauthorized actions (e.g. Admin UPLOAD/DELETE, Student REVIEW/MANAGE)
- 404 Concealment on cross-tenant requests
- IdentityResolver unit contracts (student pass-through, instructor/admin lookup, role mismatch, inactive user)
- SubmissionAuthorizationService pipeline (end-to-end resolution, assignment check, untrusted body defense)
- tenant_transaction_scope guards (autocommit check, nested scope check, error resilience)
"""

import os
import sys
import unittest
import uuid

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))

from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.auth.resource_authorizer import (
    ResourceAction,
    ResourceAuthorizer,
    SubmissionResourceContext,
)
from seap.auth.identity_resolver import IdentityResolver
from seap.auth.authorization_service import SubmissionAuthorizationService
from seap.auth.tenant_context import (
    tenant_transaction_scope,
    set_transaction_tenant_context,
    clear_transaction_tenant_context,
)
from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError


class MockCursor:
    def __init__(self, fetch_result=None, fetchall_result=None, query_handlers=None):
        self.fetch_result = fetch_result
        self.fetchall_result = fetchall_result or []
        self.query_handlers = query_handlers or {}
        self.executed_queries = []
        self._current_fetch = fetch_result
        self._current_fetchall = fetchall_result or []

    def execute(self, sql, params=None):
        self.executed_queries.append((sql, params))
        sql_str = str(sql)
        for key, val in self.query_handlers.items():
            if key in sql_str:
                if isinstance(val, tuple) and len(val) == 2 and isinstance(val[1], list):
                    self._current_fetch, self._current_fetchall = val
                elif isinstance(val, list):
                    self._current_fetchall = val
                    self._current_fetch = val[0] if val else None
                else:
                    self._current_fetch = val
                break

    def fetchone(self):
        return self._current_fetch

    def fetchall(self):
        return self._current_fetchall

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        pass


class MockConnection:
    def __init__(self, autocommit=False, cursor_fetch=None, cursor_fetchall=None, query_handlers=None):
        self.autocommit = autocommit
        self.cursor_fetch = cursor_fetch
        self.cursor_fetchall = cursor_fetchall
        self.cursor_obj = MockCursor(cursor_fetch, cursor_fetchall, query_handlers=query_handlers)
        # Default transaction_status = 2 (INTRANS - active transaction)
        self.info = type("Info", (), {"transaction_status": 2})()
        self.closed = False
        self.rollback_called = False
        self.close_called = False

    def cursor(self):
        return self.cursor_obj

    def rollback(self):
        self.rollback_called = True

    def close(self):
        self.close_called = True
        self.closed = True


class TestResourceAuthorization(unittest.TestCase):
    """
    Test authorization matrix across Student, Instructor, and Tenant Admin roles.
    """

    def setUp(self):
        self.tenant_a = uuid.uuid4()
        self.tenant_b = uuid.uuid4()

        self.student_a_sub = "SV1001"
        self.student_b_sub = "SV1002"
        self.issuer = "https://auth.seap.edu"

        # Principal: Student A in Tenant A
        self.student_a = AuthenticatedPrincipal(
            subject=self.student_a_sub,
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.STUDENT,
        )

        # Principal: Student B in Tenant A
        self.student_b = AuthenticatedPrincipal(
            subject=self.student_b_sub,
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.STUDENT,
        )

        # Principal: Instructor in Tenant A
        self.instructor_user_id = uuid.uuid4()
        self.instructor_a = AuthenticatedPrincipal(
            subject="INST_01",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
            internal_user_id=self.instructor_user_id,
        )

        # Principal: Tenant Admin for Tenant A
        self.admin_a = AuthenticatedPrincipal(
            subject="ADMIN_01",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.ADMIN,
        )

        # Submission owned by Student A in Tenant A
        self.submission_a = SubmissionResourceContext(
            id=uuid.uuid4(),
            tenant_id=self.tenant_a,
            student_id=self.student_a_sub,
            student_identity_issuer=self.issuer,
            status="READY_FOR_REVIEW",
        )

        # Submission in Tenant B
        self.submission_b = SubmissionResourceContext(
            id=uuid.uuid4(),
            tenant_id=self.tenant_b,
            student_id="SV2001",
            student_identity_issuer=self.issuer,
            status="READY_FOR_REVIEW",
        )

    # --- STUDENT ROLE TESTS ---

    def test_student_owner_can_read_and_upload_own_submission(self):
        self.assertTrue(ResourceAuthorizer.authorize_submission_access(self.student_a, self.submission_a, ResourceAction.READ))
        self.assertTrue(ResourceAuthorizer.authorize_submission_access(self.student_a, self.submission_a, ResourceAction.UPLOAD))

    def test_student_denied_other_student_same_tenant_403(self):
        with self.assertRaises(PermissionDeniedError) as ctx:
            ResourceAuthorizer.authorize_submission_access(self.student_b, self.submission_a, ResourceAction.READ)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("not the owner", str(ctx.exception))

    def test_student_denied_cross_tenant_submission_concealed_as_404(self):
        with self.assertRaises(ResourceNotFoundError) as ctx:
            ResourceAuthorizer.authorize_submission_access(self.student_a, self.submission_b, ResourceAction.READ)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_student_denied_review_delete_manage_actions_403(self):
        for action in [ResourceAction.REVIEW, ResourceAction.DELETE, ResourceAction.MANAGE]:
            with self.assertRaises(PermissionDeniedError) as ctx:
                ResourceAuthorizer.authorize_submission_access(self.student_a, self.submission_a, action)
            self.assertEqual(ctx.exception.status_code, 403)

    # --- INSTRUCTOR ROLE TESTS ---

    def test_instructor_assigned_can_read_and_review(self):
        assigned_reviewers = {self.instructor_user_id}
        self.assertTrue(ResourceAuthorizer.authorize_submission_access(self.instructor_a, self.submission_a, ResourceAction.READ, assigned_reviewer_user_ids=assigned_reviewers))
        self.assertTrue(ResourceAuthorizer.authorize_submission_access(self.instructor_a, self.submission_a, ResourceAction.REVIEW, assigned_reviewer_user_ids=assigned_reviewers))

    def test_instructor_unassigned_denied_403(self):
        other_instructor_id = uuid.uuid4()
        assigned_reviewers = {other_instructor_id}
        with self.assertRaises(PermissionDeniedError) as ctx:
            ResourceAuthorizer.authorize_submission_access(self.instructor_a, self.submission_a, ResourceAction.REVIEW, assigned_reviewer_user_ids=assigned_reviewers)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("not assigned to review", str(ctx.exception))

    def test_instructor_tenant_wide_scope_can_review_any_in_tenant(self):
        head_instructor = AuthenticatedPrincipal(
            subject="HEAD_INST",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
            internal_user_id=uuid.uuid4(),
            scopes=frozenset(["tenant:reviewer:all"]),
        )
        self.assertTrue(ResourceAuthorizer.authorize_submission_access(head_instructor, self.submission_a, ResourceAction.REVIEW, assigned_reviewer_user_ids=set()))

    def test_instructor_denied_cross_tenant_concealed_as_404(self):
        with self.assertRaises(ResourceNotFoundError) as ctx:
            ResourceAuthorizer.authorize_submission_access(self.instructor_a, self.submission_b, ResourceAction.READ)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_instructor_denied_upload_delete_manage_actions(self):
        assigned_reviewers = {self.instructor_user_id}
        for action in [ResourceAction.UPLOAD, ResourceAction.DELETE, ResourceAction.MANAGE]:
            with self.assertRaises(PermissionDeniedError) as ctx:
                ResourceAuthorizer.authorize_submission_access(self.instructor_a, self.submission_a, action, assigned_reviewer_user_ids=assigned_reviewers)
            self.assertEqual(ctx.exception.status_code, 403)

    # --- TENANT ADMIN ROLE TESTS (ASTRA FINDING P2) ---

    def test_tenant_admin_allowlist_read_review_manage_permitted(self):
        self.assertTrue(ResourceAuthorizer.authorize_submission_access(self.admin_a, self.submission_a, ResourceAction.READ))
        self.assertTrue(ResourceAuthorizer.authorize_submission_access(self.admin_a, self.submission_a, ResourceAction.REVIEW))
        self.assertTrue(ResourceAuthorizer.authorize_submission_access(self.admin_a, self.submission_a, ResourceAction.MANAGE))

    def test_tenant_admin_prohibited_actions_upload_delete_403(self):
        """Astra finding P2: Admin must NOT have unconditional grant; UPLOAD and DELETE must be rejected with 403."""
        for action in [ResourceAction.UPLOAD, ResourceAction.DELETE]:
            with self.assertRaises(PermissionDeniedError) as ctx:
                ResourceAuthorizer.authorize_submission_access(self.admin_a, self.submission_a, action)
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("Admins are not permitted", str(ctx.exception))

    def test_tenant_admin_denied_cross_tenant_concealed_as_404(self):
        with self.assertRaises(ResourceNotFoundError) as ctx:
            ResourceAuthorizer.authorize_submission_access(self.admin_a, self.submission_b, ResourceAction.READ)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_invalid_action_rejected(self):
        with self.assertRaises(PermissionDeniedError):
            ResourceAuthorizer.authorize_submission_access(self.admin_a, self.submission_a, "UNRECOGNIZED_ACTION")

    # --- IDENTITY RESOLVER & AUTHORIZATION SERVICE UNIT TESTS (ASTRA FINDING P1) ---

    def test_identity_resolver_student_passthrough(self):
        resolver = IdentityResolver()
        mock_conn = MockConnection()
        resolved = resolver.resolve(mock_conn, self.student_a)
        self.assertEqual(resolved.subject, self.student_a.subject)
        self.assertIsNone(resolved.internal_user_id)

    def test_identity_resolver_instructor_success(self):
        resolver = IdentityResolver()
        mapped_uid = uuid.uuid4()
        # Row format: (u.id, u.tenant_id, u.role, u.is_active)
        mock_conn = MockConnection(cursor_fetch=(mapped_uid, self.tenant_a, "INSTRUCTOR", True))
        principal_without_uid = AuthenticatedPrincipal(
            subject="prof_tran",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
        )
        resolved = resolver.resolve(mock_conn, principal_without_uid)
        self.assertEqual(resolved.internal_user_id, mapped_uid)

    def test_identity_resolver_missing_mapping_fails_closed(self):
        resolver = IdentityResolver()
        mock_conn = MockConnection(cursor_fetch=None)
        principal = AuthenticatedPrincipal(
            subject="unknown_prof",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
        )
        with self.assertRaises(PermissionDeniedError) as ctx:
            resolver.resolve(mock_conn, principal)
        self.assertIn("No internal user identity mapping found", str(ctx.exception))

    def test_identity_resolver_inactive_user_fails_closed(self):
        resolver = IdentityResolver()
        mock_conn = MockConnection(cursor_fetch=(uuid.uuid4(), self.tenant_a, "INSTRUCTOR", False))
        principal = AuthenticatedPrincipal(
            subject="inactive_prof",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
        )
        with self.assertRaises(PermissionDeniedError) as ctx:
            resolver.resolve(mock_conn, principal)
        self.assertIn("is deactivated", str(ctx.exception))

    def test_identity_resolver_role_mismatch_fails_closed(self):
        resolver = IdentityResolver()
        # Internal role is STUDENT, but token asserts INSTRUCTOR
        mock_conn = MockConnection(cursor_fetch=(uuid.uuid4(), self.tenant_a, "STUDENT", True))
        principal = AuthenticatedPrincipal(
            subject="fake_prof",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
        )
        with self.assertRaises(PermissionDeniedError) as ctx:
            resolver.resolve(mock_conn, principal)
        self.assertIn("Role mismatch", str(ctx.exception))

    def test_identity_resolver_wrong_tenant_fails_closed(self):
        """When user mapping belongs to a different tenant, query returns None and fails closed."""
        resolver = IdentityResolver()
        mock_conn = MockConnection(cursor_fetch=None)
        principal = AuthenticatedPrincipal(
            subject="prof_in_tenant_b",
            issuer=self.issuer,
            tenant_id=self.tenant_a,  # Asserting tenant A, but only mapped in B
            role=UserRole.INSTRUCTOR,
        )
        with self.assertRaises(PermissionDeniedError) as ctx:
            resolver.resolve(mock_conn, principal)
        self.assertIn("No internal user identity mapping found", str(ctx.exception))

    def test_identity_resolver_uid_claim_in_token_cannot_escalate_privilege(self):
        """Token presenting a forged uid claim is overridden by trusted DB mapping."""
        resolver = IdentityResolver()
        real_db_user_id = uuid.uuid4()
        forged_token_user_id = uuid.uuid4()
        mock_conn = MockConnection(cursor_fetch=(real_db_user_id, self.tenant_a, "INSTRUCTOR", True))
        principal_with_forged_uid = AuthenticatedPrincipal(
            subject="prof_tran",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
            internal_user_id=forged_token_user_id,
        )
        resolved = resolver.resolve(mock_conn, principal_with_forged_uid)
        self.assertEqual(resolved.internal_user_id, real_db_user_id)
        self.assertNotEqual(resolved.internal_user_id, forged_token_user_id)

    def test_submission_authorization_service_tampered_untrusted_body(self):
        """Untrusted body attempting to pass different tenant_id is rejected."""
        mock_resolver = IdentityResolver()
        service = SubmissionAuthorizationService(identity_resolver=mock_resolver)
        mock_conn = MockConnection(
            cursor_fetch=(self.submission_a.id, self.tenant_a, self.student_a_sub, self.issuer, "READY_FOR_REVIEW")
        )
        with self.assertRaises(PermissionDeniedError) as ctx:
            service.authorize_submission_access(
                connection=mock_conn,
                principal=self.student_a,
                submission_id=self.submission_a.id,
                action=ResourceAction.READ,
                untrusted_body={"tenant_id": str(self.tenant_b)}  # Tampered tenant_id!
            )
        self.assertIn("foreign tenant_id", str(ctx.exception))

    def test_submission_authorization_service_instructor_assigned_allowed(self):
        """Instructor mapped via DB and explicitly assigned to submission is granted REVIEW access."""
        mock_resolver = IdentityResolver()
        service = SubmissionAuthorizationService(identity_resolver=mock_resolver)
        real_inst_uid = uuid.uuid4()
        query_handlers = {
            "user_identities": (real_inst_uid, self.tenant_a, "INSTRUCTOR", True),
            "submissions": (self.submission_a.id, self.tenant_a, self.student_a_sub, self.issuer, "READY_FOR_REVIEW"),
            "reviewer_assignments": [(real_inst_uid,)],
        }
        mock_conn = MockConnection(query_handlers=query_handlers)
        principal = AuthenticatedPrincipal(
            subject="prof_assigned",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
        )
        resolved = service.authorize_submission_access(
            connection=mock_conn,
            principal=principal,
            submission_id=self.submission_a.id,
            action=ResourceAction.REVIEW,
        )
        self.assertEqual(resolved.internal_user_id, real_inst_uid)

    def test_submission_authorization_service_instructor_unassigned_denied_403(self):
        """Instructor mapped via DB but NOT assigned to submission is denied with 403."""
        mock_resolver = IdentityResolver()
        service = SubmissionAuthorizationService(identity_resolver=mock_resolver)
        real_inst_uid = uuid.uuid4()
        other_reviewer_uid = uuid.uuid4()
        query_handlers = {
            "user_identities": (real_inst_uid, self.tenant_a, "INSTRUCTOR", True),
            "submissions": (self.submission_a.id, self.tenant_a, self.student_a_sub, self.issuer, "READY_FOR_REVIEW"),
            "reviewer_assignments": [(other_reviewer_uid,)],
        }
        mock_conn = MockConnection(query_handlers=query_handlers)
        principal = AuthenticatedPrincipal(
            subject="prof_unassigned",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
        )
        with self.assertRaises(PermissionDeniedError) as ctx:
            service.authorize_submission_access(
                connection=mock_conn,
                principal=principal,
                submission_id=self.submission_a.id,
                action=ResourceAction.REVIEW,
            )
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("not assigned to review", str(ctx.exception))

    def test_submission_authorization_service_instructor_forged_uid_cannot_escalate(self):
        """Forged token uid claim cannot bypass reviewer assignment check."""
        mock_resolver = IdentityResolver()
        service = SubmissionAuthorizationService(identity_resolver=mock_resolver)
        real_inst_uid = uuid.uuid4()
        assigned_reviewer_uid = uuid.uuid4()
        query_handlers = {
            "user_identities": (real_inst_uid, self.tenant_a, "INSTRUCTOR", True),
            "submissions": (self.submission_a.id, self.tenant_a, self.student_a_sub, self.issuer, "READY_FOR_REVIEW"),
            "reviewer_assignments": [(assigned_reviewer_uid,)],
        }
        mock_conn = MockConnection(query_handlers=query_handlers)
        # Principal claims in token to have assigned_reviewer_uid
        forged_principal = AuthenticatedPrincipal(
            subject="prof_attacker",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
            internal_user_id=assigned_reviewer_uid,
        )
        with self.assertRaises(PermissionDeniedError) as ctx:
            service.authorize_submission_access(
                connection=mock_conn,
                principal=forged_principal,
                submission_id=self.submission_a.id,
                action=ResourceAction.REVIEW,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    def test_submission_authorization_service_sets_tenant_context_before_identity_lookup(self):
        """
        Astra P1 Finding: Verify that SubmissionAuthorizationService establishes the database
        tenant context (SET LOCAL seap.current_tenant_id) BEFORE calling IdentityResolver.resolve.
        This prevents RLS fail-closed policies on user_identities and users from hiding rows
        on a clean connection.
        """
        mock_resolver = IdentityResolver()
        service = SubmissionAuthorizationService(identity_resolver=mock_resolver)
        real_inst_uid = uuid.uuid4()
        query_handlers = {
            "user_identities": (real_inst_uid, self.tenant_a, "INSTRUCTOR", True),
            "submissions": (self.submission_a.id, self.tenant_a, self.student_a_sub, self.issuer, "READY_FOR_REVIEW"),
            "reviewer_assignments": [(real_inst_uid,)],
        }
        mock_conn = MockConnection(query_handlers=query_handlers)
        principal = AuthenticatedPrincipal(
            subject="prof_ordered",
            issuer=self.issuer,
            tenant_id=self.tenant_a,
            role=UserRole.INSTRUCTOR,
        )
        service.authorize_submission_access(
            connection=mock_conn,
            principal=principal,
            submission_id=self.submission_a.id,
            action=ResourceAction.REVIEW,
        )

        executed_sqls = [str(q[0]) for q in mock_conn.cursor_obj.executed_queries]
        set_tenant_idx = -1
        identity_query_idx = -1
        for idx, sql in enumerate(executed_sqls):
            if "seap.current_tenant_id" in sql and "SET LOCAL" in sql:
                set_tenant_idx = idx
                break
        for idx, sql in enumerate(executed_sqls):
            if "user_identities" in sql:
                identity_query_idx = idx
                break

        self.assertNotEqual(set_tenant_idx, -1, "SET LOCAL seap.current_tenant_id was never executed!")
        self.assertNotEqual(identity_query_idx, -1, "user_identities query was never executed!")
        self.assertLess(
            set_tenant_idx,
            identity_query_idx,
            "CRITICAL SECURITY ORDER VIOLATION: user_identities query executed BEFORE setting tenant context!"
        )

    # --- TENANT TRANSACTION SCOPE GUARDS & LIFECYCLE (ASTRA FINDING P1 & P2) ---

    def test_tenant_context_autocommit_rejected(self):
        """Autocommit connections cannot use tenant_transaction_scope."""
        mock_conn = MockConnection(autocommit=True)
        with self.assertRaises(ValueError) as ctx:
            with tenant_transaction_scope(mock_conn, self.tenant_a):
                pass
        self.assertIn("autocommit connection", str(ctx.exception))

    def test_tenant_context_cross_tenant_nested_scope_rejected(self):
        """Nesting different tenant scopes is strictly prohibited."""
        mock_conn = MockConnection(autocommit=False)
        with self.assertRaises(ValueError) as ctx:
            with tenant_transaction_scope(mock_conn, self.tenant_a):
                with tenant_transaction_scope(mock_conn, self.tenant_b):
                    pass
        self.assertIn("Cross-tenant nested scopes are strictly prohibited", str(ctx.exception))

    def test_tenant_context_reentrant_same_tenant_allowed(self):
        """Re-entering scope with the exact same tenant ID is allowed."""
        mock_conn = MockConnection(autocommit=False)
        with tenant_transaction_scope(mock_conn, self.tenant_a):
            with tenant_transaction_scope(mock_conn, self.tenant_a):
                pass

    def test_tenant_context_aborted_transaction_does_not_mask_error(self):
        """Inner SQL exception is propagated cleanly and not masked by cleanup."""
        mock_conn = MockConnection(autocommit=False)
        # Simulate Postgres 25P02 aborted transaction
        mock_conn.info.transaction_status = 3  # TRANSACTION_STATUS_ERROR
        with self.assertRaises(ZeroDivisionError):
            with tenant_transaction_scope(mock_conn, self.tenant_a):
                1 / 0

    def test_tenant_context_cleanup_failure_invalidates_dbapi_and_zero_secret_leakage(self):
        """
        Astra P2 Finding: If cleanup fails on DBAPI connection:
        1. Must raise RuntimeError alerting caller.
        2. Must actively invalidate connection (rollback + close) so dirty state is not reused.
        3. Must NOT leak raw database credentials or synthetic secrets in message or __cause__.
        """
        synthetic_secret = "super_secret_db_password_xyz987"

        class SecretLeakingCleanupCursor(MockCursor):
            def execute(self, sql, params=None):
                sql_str = str(sql)
                if "seap.current_tenant_id" in sql_str and ("''" in sql_str or "RESET" in sql_str):
                    raise RuntimeError(f"Database error with credentials: password={synthetic_secret} host=db.internal")
                super().execute(sql, params)

        class SecretLeakingConn(MockConnection):
            def cursor(self):
                return SecretLeakingCleanupCursor()

        conn = SecretLeakingConn(autocommit=False)
        from seap.auth.tenant_context import _ACTIVE_TENANT_CONTEXTS

        with self.assertRaises(RuntimeError) as ctx:
            with tenant_transaction_scope(conn, self.tenant_a):
                pass  # body succeeds

        # 1. Error message contains sanitized summary
        self.assertIn("Failed to clear tenant context on connection", str(ctx.exception))
        self.assertIn("Connection invalidated", str(ctx.exception))

        # 2. Zero secret leakage in message string or chained cause
        self.assertNotIn(synthetic_secret, str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__, "Traceback must not chain raw exception with secrets")

        # 3. Active invalidation called
        self.assertTrue(conn.rollback_called)
        self.assertTrue(conn.close_called)
        self.assertTrue(conn.closed)

        # 4. In-memory registry cleared
        self.assertNotIn(id(conn), _ACTIVE_TENANT_CONTEXTS)

    def test_tenant_context_cleanup_failure_invalidates_sqlalchemy_connection(self):
        """
        Astra P2 Finding: When SQLAlchemy connection cleanup fails, connection.invalidate() must be invoked.
        """
        class MockSQLAlchemyConnection:
            def __init__(self):
                self.invalidated = False
                self._in_trans = True

            def in_transaction(self):
                return self._in_trans

            def execute(self, statement, params=None):
                stmt_str = str(statement)
                if "seap.current_tenant_id" in stmt_str:
                    if "''" in stmt_str or "RESET" in stmt_str:
                        raise RuntimeError("SQLAlchemy connection pool disconnect during cleanup")

            def invalidate(self):
                self.invalidated = True
                self._in_trans = False

        sa_conn = MockSQLAlchemyConnection()
        from seap.auth.tenant_context import _ACTIVE_TENANT_CONTEXTS

        with self.assertRaises(RuntimeError) as ctx:
            with tenant_transaction_scope(sa_conn, self.tenant_a):
                pass

        self.assertIn("Connection invalidated", str(ctx.exception))
        self.assertTrue(sa_conn.invalidated, "SQLAlchemy connection.invalidate() was not called!")
        self.assertNotIn(id(sa_conn), _ACTIVE_TENANT_CONTEXTS)

    def test_tenant_context_cleanup_preserves_body_exception_when_cleanup_fails(self):
        """
        If the body raises an exception, that original exception MUST be propagated cleanly,
        while the connection is still actively invalidated.
        """
        class FailingCleanupCursor(MockCursor):
            def execute(self, sql, params=None):
                sql_str = str(sql)
                if "seap.current_tenant_id" in sql_str and ("''" in sql_str or "RESET" in sql_str):
                    raise RuntimeError("Database error during tenant context cleanup")
                super().execute(sql, params)

        class FailingCleanupConn(MockConnection):
            def cursor(self):
                return FailingCleanupCursor()

        conn = FailingCleanupConn(autocommit=False)
        from seap.auth.tenant_context import _ACTIVE_TENANT_CONTEXTS

        with self.assertRaises(ValueError) as ctx:
            with tenant_transaction_scope(conn, self.tenant_a):
                raise ValueError("Original business logic error")

        self.assertEqual(str(ctx.exception), "Original business logic error")
        self.assertTrue(conn.close_called, "Connection must be invalidated even if body exception occurred")
        self.assertNotIn(id(conn), _ACTIVE_TENANT_CONTEXTS)

    def test_tenant_context_connection_reuse_lifecycle(self):
        """
        Verify tenant_transaction_scope lifecycle across multiple sequential uses
        of the same connection object:
        1. Tenant A success -> context reset
        2. Tenant B failure -> context reset and error propagated
        3. Tenant B success -> context set and reset cleanly
        """
        conn = MockConnection(autocommit=False)
        from seap.auth.tenant_context import _ACTIVE_TENANT_CONTEXTS, get_current_tenant_id

        # 1. Success Tenant A
        with tenant_transaction_scope(conn, self.tenant_a):
            self.assertEqual(get_current_tenant_id(conn), str(self.tenant_a))
        self.assertIsNone(get_current_tenant_id(conn))
        self.assertNotIn(id(conn), _ACTIVE_TENANT_CONTEXTS)

        # 2. Failure Tenant B
        try:
            with tenant_transaction_scope(conn, self.tenant_b):
                self.assertEqual(get_current_tenant_id(conn), str(self.tenant_b))
                raise KeyError("simulated failure")
        except KeyError:
            pass
        self.assertIsNone(get_current_tenant_id(conn))
        self.assertNotIn(id(conn), _ACTIVE_TENANT_CONTEXTS)

        # 3. Subsequent success Tenant B
        with tenant_transaction_scope(conn, self.tenant_b):
            self.assertEqual(get_current_tenant_id(conn), str(self.tenant_b))
        self.assertIsNone(get_current_tenant_id(conn))
        self.assertNotIn(id(conn), _ACTIVE_TENANT_CONTEXTS)

    def test_nested_same_tenant_reissues_set_local_if_transaction_reset(self):
        """
        If a nested same-tenant scope detects that the prior transaction committed
        (transaction_status == 0), it re-issues SET LOCAL for the new transaction.
        """
        conn = MockConnection(autocommit=False)
        with tenant_transaction_scope(conn, self.tenant_a):
            # Simulate transaction commit happening inside
            conn.info.transaction_status = 0
            with tenant_transaction_scope(conn, self.tenant_a):
                pass
        
        # Verify SET LOCAL was issued twice
        set_sqls = [q[0] for q in conn.cursor_obj.executed_queries if "SET LOCAL seap.current_tenant_id = %s" in str(q[0])]
        self.assertGreaterEqual(len(set_sqls), 2)

    def test_safe_error_summary_sqlstate_allowlist_and_injection_rejection(self):
        """
        Astra P2 Finding: Verify _safe_error_summary validates SQLSTATE with strict allowlist
        and rejects arbitrary injection / synthetic markers.
        """
        from seap.auth.tenant_context import _safe_error_summary

        # Valid SQLSTATE strings (5-char uppercase alphanumeric)
        for valid_code in ["42501", "25P02", "08006", "23505", "42703"]:
            err = RuntimeError("unused")
            err.pgcode = valid_code
            self.assertEqual(_safe_error_summary(err), f"RuntimeError [SQLSTATE {valid_code}]")

        # Invalid / synthetic / injection markers must be rejected
        for invalid_code in ["SYNTHETIC_REVIEW_MARKER", "42501;DROP", "42p01", "1234", "123456", 12345]:
            err = RuntimeError("unused")
            err.pgcode = invalid_code
            self.assertEqual(_safe_error_summary(err), "RuntimeError")

    def test_tenant_context_cleanup_purges_context_and_cause_for_zero_leak(self):
        """
        Astra P2 Finding: Verify that when cleanup fails, __context__ and __cause__ are completely
        purged from the raised RuntimeError, ensuring zero secret leakage across the object graph.
        """
        import traceback
        secret = "SYNTHETIC_SECRET_TOKEN_XYZ_123"

        class SecretLeakCursor(MockCursor):
            def execute(self, sql, params=None):
                if "= ''" in str(sql):
                    raise RuntimeError(secret)
                super().execute(sql, params)

        class SecretLeakConn(MockConnection):
            def cursor(self):
                return SecretLeakCursor()

        conn = SecretLeakConn(autocommit=False)
        with self.assertRaises(RuntimeError) as ctx:
            with tenant_transaction_scope(conn, self.tenant_a):
                pass

        exc = ctx.exception
        # Formatted trace must not contain the secret
        formatted_trace = "".join(traceback.format_exception(exc))
        self.assertNotIn(secret, formatted_trace)
        # exc.__context__ and exc.__cause__ must be None (zero leak in object graph)
        self.assertIsNone(exc.__cause__)
        self.assertIsNone(exc.__context__)
        self.assertNotIn(secret, str(exc.__context__))

    def test_nested_same_tenant_replays_context_when_sqlalchemy_transaction_ended(self):
        """
        Astra P2 Finding: In SQLAlchemy, if transaction was committed inside outer scope,
        entering nested same-tenant scope re-opens transaction and re-issues SET LOCAL.
        """
        executed = []

        class MockSaConn:
            def __init__(self):
                self._in_trans = True
                self.invalidated = False

            def in_transaction(self):
                return self._in_trans

            def begin(self):
                self._in_trans = True
                executed.append("BEGIN")

            def execute(self, stmt, params=None):
                executed.append((str(stmt), params))

        sa_conn = MockSaConn()
        with tenant_transaction_scope(sa_conn, self.tenant_a):
            # Outer scope issued SET LOCAL
            self.assertEqual(len(executed), 1)
            # Simulate transaction commit inside
            sa_conn._in_trans = False
            with tenant_transaction_scope(sa_conn, self.tenant_a):
                # Nested scope detected transaction ended: called begin() and SET LOCAL
                self.assertTrue(sa_conn.in_transaction())
                self.assertIn("BEGIN", executed)
                set_local_count = sum(1 for q in executed if isinstance(q, tuple) and "seap.current_tenant_id" in q[0])
                self.assertEqual(set_local_count, 2)

    def test_type_annotations_resolution_across_all_seap_modules(self):
        """
        Astra P1 Regression Test: Verify that typing.get_type_hints succeeds
        without NameError across all modules in seap (ensuring compatibility with Python 3.11+).
        """
        import importlib
        import typing

        seap_modules = [
            "seap.domain.enums",
            "seap.domain.entities",
            "seap.domain.state_machine",
            "seap.auth.exceptions",
            "seap.auth.principal",
            "seap.auth.jwt_verifier",
            "seap.auth.resource_authorizer",
            "seap.auth.tenant_context",
            "seap.auth.identity_resolver",
            "seap.auth.authorization_service",
            "seap.auth",
        ]
        for mod_name in seap_modules:
            with self.subTest(module=mod_name):
                mod = importlib.import_module(mod_name)
                hints = typing.get_type_hints(mod)
                self.assertIsInstance(hints, dict)


if __name__ == "__main__":
    unittest.main()
