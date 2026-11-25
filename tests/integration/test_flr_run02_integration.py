"""
PostgreSQL 16 FLR-RUN02 Feedback Ledger and Error Taxonomy Integration Tests.
Verifies real database enforcement:
1. Migration 004 upgrade creates feedback_events and feedback_annotations with RLS enabled & forced.
2. Atomic 4-table creation & failure rollback (ReviewDecision + AuditEvent + OutboxEvent + FeedbackEvent).
3. Idempotency guard: UNIQUE (tenant_id, review_decision_id) rejects duplicate raw feedback.
4. Exact value semantics: ACCEPT, OVERRIDE, REJECT for scored proposals and AI abstentions.
5. Lineage integrity & cross-tenant composite FK rejection (SQLSTATE 23503).
6. RLS fail-closed when context unset & cross-tenant isolation.
7. Kernel immutability: seap_app_user denied UPDATE/DELETE on ledger tables (SQLSTATE 42501).
8. Annotation concurrency race: exactly 1 winner, 1 stale revision loser.
9. Annotation role permissions: student denied, unassigned instructor denied, assigned instructor REVIEWED allowed, admin ADJUDICATED/EXCLUDED allowed.
10. Taxonomy check constraints & EXCLUDED comment requirement.
11. Effective metrics deduplication: proposals with multiple review revisions counted once using latest decision.
12. Parametric high-confidence metrics: prove parametric sensitivity across varying thresholds (0.70 vs 0.90).
13. Effective feedback service query returning latest decision + raw snapshot + latest annotation.
"""

import concurrent.futures
import json
import os
import sys
import unittest
import urllib.parse
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))

try:
    import psycopg2
    import psycopg2.extras
    import psycopg2.errors
    from alembic.config import Config
    from alembic import command
    POSTGRES_AVAILABLE = True
except ImportError:
    psycopg2 = None
    Config = None
    command = None
    POSTGRES_AVAILABLE = False

from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.auth.tenant_context import (
    tenant_transaction_scope,
    set_transaction_tenant_context,
)
from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.application.use_cases.review_proposal import (
    SubmitReviewCommand,
    ReviewProposalUseCase,
)
from seap.application.use_cases.create_feedback_annotation import (
    CreateFeedbackAnnotationCommand,
    CreateFeedbackAnnotationUseCase,
)
from seap.application.services.effective_feedback_service import EffectiveFeedbackService
from seap.application.services.feedback_metrics_service import FeedbackMetricsService
from seap.domain.enums import ReviewAction
from seap.domain.feedback import (
    FeedbackStage,
    FeedbackErrorType,
    FeedbackVerificationStatus,
)
from seap.domain.exceptions import (
    StaleReviewRevisionError,
    StaleFeedbackAnnotationRevisionError,
    InvalidFeedbackAnnotationError,
    InvalidFeedbackEventError,
)

PG_HOST = os.environ.get("SEAP_PG_HOST", "127.0.0.1")
PG_PORT = int(os.environ.get("SEAP_PG_PORT", "5432"))
TEST_DB_NAME = os.environ.get("SEAP_TEST_DB", "seap_test")

DEFAULT_ADMIN_URL = f"postgresql://seap_admin:seap_secure_dev_password_only@{PG_HOST}:{PG_PORT}/{TEST_DB_NAME}"
DEFAULT_APP_URL = f"postgresql://seap_app_user:seap_app_dev_password_only@{PG_HOST}:{PG_PORT}/{TEST_DB_NAME}"

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", DEFAULT_ADMIN_URL)
if "TEST_APP_DATABASE_URL" in os.environ:
    TEST_APP_DATABASE_URL = os.environ["TEST_APP_DATABASE_URL"]
else:
    _p = urllib.parse.urlparse(TEST_DATABASE_URL)
    _host = _p.hostname or "127.0.0.1"
    _port = _p.port or 5432
    _db = _p.path.lstrip("/") or "seap_test"
    TEST_APP_DATABASE_URL = f"postgresql://seap_app_user:seap_app_dev_password_only@{_host}:{_port}/{_db}"


def assert_test_database_safe(db_url: str):
    parsed = urllib.parse.urlparse(db_url)
    db_name = parsed.path.lstrip("/")
    if db_name not in ("seap_test", "seap_test_db", "test_seap"):
        raise ValueError(
            f"SECURITY GUARD REFUSAL: Target database is '{db_name}'. "
            "Integration test suite will ONLY run against designated test databases."
        )


def format_safe_error_summary(exc: BaseException) -> str:
    err_type = type(exc).__name__
    pgcode = getattr(exc, "pgcode", None)
    if pgcode:
        return f"{err_type} [SQLSTATE {pgcode}]"
    return err_type


class TestFLRRun02Integration(unittest.TestCase):
    """
    Integration tests on PostgreSQL 16 verifying FLR-RUN02 Feedback Ledger and Error Taxonomy.
    """
    test_schema = None
    _schema_created = False
    admin_db_url = None
    app_db_url = None
    _setup_error = None

    @classmethod
    def setUpClass(cls):
        if not POSTGRES_AVAILABLE:
            return

        cls.admin_db_url = TEST_DATABASE_URL
        cls.app_db_url = TEST_APP_DATABASE_URL

        assert_test_database_safe(cls.admin_db_url)
        assert_test_database_safe(cls.app_db_url)

        conn = None
        setup_phase = "init"
        try:
            try:
                conn = psycopg2.connect(cls.admin_db_url)
            except Exception as e:
                cls._setup_error = f"Database connection unavailable: {format_safe_error_summary(e)}"
                return

            cls.test_schema = f"seap_test_flr02_{uuid.uuid4().hex[:12]}"
            conn.autocommit = True
            with conn.cursor() as cur:
                setup_phase = "create_extension_pgcrypto"
                cur.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto";')
                setup_phase = "create_schema"
                cur.execute(f'CREATE SCHEMA "{cls.test_schema}";')
                cls._schema_created = True
                setup_phase = "grant_admin_schema"
                cur.execute(f'GRANT ALL ON SCHEMA "{cls.test_schema}" TO CURRENT_USER;')

            # Execute real Alembic migration upgrade to head (004_flr_run02_feedback_ledger)
            setup_phase = "alembic_upgrade"
            alembic_ini_path = os.path.join(BASE_DIR, "alembic.ini")
            alembic_cfg = Config(alembic_ini_path)

            target_sqlalchemy_url = cls.admin_db_url
            if target_sqlalchemy_url.startswith("postgresql://"):
                target_sqlalchemy_url = target_sqlalchemy_url.replace("postgresql://", "postgresql+psycopg2://", 1)

            escaped_url = target_sqlalchemy_url.replace("%", "%%")
            alembic_cfg.set_main_option("sqlalchemy.url", escaped_url)

            old_db_url = os.environ.get("DATABASE_URL")
            old_schema = os.environ.get("ALEMBIC_VERSION_TABLE_SCHEMA")
            try:
                os.environ["DATABASE_URL"] = target_sqlalchemy_url
                os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = cls.test_schema
                command.upgrade(alembic_cfg, "head")
            finally:
                if old_db_url is not None:
                    os.environ["DATABASE_URL"] = old_db_url
                else:
                    os.environ.pop("DATABASE_URL", None)
                if old_schema is not None:
                    os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = old_schema
                else:
                    os.environ.pop("ALEMBIC_VERSION_TABLE_SCHEMA", None)

            # Verify migration reached 004_flr_run02_feedback_ledger
            setup_phase = "verify_migration_commit"
            verify_conn = psycopg2.connect(
                cls.admin_db_url,
                options=f"-c search_path={cls.test_schema},public"
            )
            verify_conn.autocommit = True
            try:
                with verify_conn.cursor() as cur:
                    cur.execute("SELECT version_num FROM alembic_version;")
                    row = cur.fetchone()
                    if not row or row[0] not in ("004_flr_run02_feedback_ledger", "005_flr_run02b_integrity_fixes", "006_flr_run02c_provenance_hardening", "007_rubric_levels_rules_and_reports"):
                        raise RuntimeError(
                            f"Alembic migration failed: expected '007_rubric_levels_rules_and_reports', got '{row}'"
                        )
                    setup_phase = "grant_app_role_usage"
                    cur.execute(f'GRANT USAGE ON SCHEMA "{cls.test_schema}" TO seap_app_role;')
            finally:
                verify_conn.close()

        except Exception as setup_exc:
            safe_setup_info = format_safe_error_summary(setup_exc)
            if getattr(cls, "_schema_created", False):
                try:
                    cls._cleanup_test_schema()
                except Exception as cleanup_exc:
                    safe_cleanup_info = format_safe_error_summary(cleanup_exc)
                    raise RuntimeError(
                        f"Integration harness setUpClass failed at phase '{setup_phase}' ({safe_setup_info}) "
                        f"and cleanup also failed ({safe_cleanup_info})"
                    ) from None
                raise RuntimeError(
                    f"Integration harness setUpClass failed at phase '{setup_phase}' ({safe_setup_info}) "
                    f"for schema '{cls.test_schema}'. Schema cleanup succeeded."
                ) from None
            raise RuntimeError(
                f"Integration harness setUpClass failed at phase '{setup_phase}' ({safe_setup_info}) "
                f"before schema was created."
            ) from None
        finally:
            if conn and not conn.closed:
                conn.close()

    @classmethod
    def _cleanup_test_schema(cls):
        if not hasattr(cls, "test_schema") or not cls.test_schema:
            return
        if not hasattr(cls, "admin_db_url") or not cls.admin_db_url:
            return

        try:
            cleanup_conn = psycopg2.connect(cls.admin_db_url)
            cleanup_conn.autocommit = True
            try:
                with cleanup_conn.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{cls.test_schema}" CASCADE;')
            finally:
                cleanup_conn.close()
            cls._schema_created = False
        except Exception as e:
            safe_err = format_safe_error_summary(e)
            raise RuntimeError(f"Failed to clean up schema '{cls.test_schema}': {safe_err}") from None

    @classmethod
    def tearDownClass(cls):
        if not POSTGRES_AVAILABLE or not getattr(cls, "_schema_created", False):
            return
        cls._cleanup_test_schema()

    def _check_env(self):
        if not POSTGRES_AVAILABLE or not self._schema_created:
            reason = self._setup_error or "PostgreSQL driver or live test database is unavailable"
            self.skipTest(f"NOT RUN (BLOCKED BY RUNTIME): {reason}")

    def _get_admin_conn(self):
        return psycopg2.connect(
            self.admin_db_url,
            options=f"-c search_path={self.test_schema},public"
        )

    def _get_app_conn(self):
        return psycopg2.connect(
            self.app_db_url,
            options=f"-c search_path={self.test_schema},public"
        )

    def _create_test_fixture(
        self,
        tenant_id=None,
        proposed_value=7.0,
        confidence=0.88,
        rubric_min=0.0,
        rubric_max=10.0,
        config_hash="c" * 64,
        submission_status="READY_FOR_REVIEW",
        input_revision=1,
    ):
        """Creates complete relational hierarchy for a proposal."""
        if tenant_id is None:
            tenant_id = uuid.uuid4()
        submission_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        criterion_id = uuid.uuid4()
        proposal_id = uuid.uuid4()
        assigned_user_id = uuid.uuid4()
        admin_user_id = uuid.uuid4()
        student_user_id = uuid.uuid4()
        user_suffix = uuid.uuid4().hex[:8]
        ins_email = f"instructor_{user_suffix}@seap.edu"
        adm_email = f"admin_{user_suffix}@seap.edu"
        stu_email = f"student_{user_suffix}@seap.edu"
        ins_subj = f"SUBJ_INS_{user_suffix}"
        adm_subj = f"SUBJ_ADM_{user_suffix}"
        stu_subj = f"SUBJ_STU_{user_suffix}"

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO tenants (id, name) VALUES (%s, 'FLR02 Test Tenant') ON CONFLICT DO NOTHING;",
                    (str(tenant_id),),
                )
                cur.execute(
                    """
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, %s, 'INSTRUCTOR', true),
                           (%s, %s, %s, 'ADMIN', true),
                           (%s, %s, %s, 'STUDENT', true);
                    """,
                    (
                        str(assigned_user_id), str(tenant_id), ins_email,
                        str(admin_user_id), str(tenant_id), adm_email,
                        str(student_user_id), str(tenant_id), stu_email,
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', %s),
                           (%s, %s, 'https://auth.seap.edu', %s),
                           (%s, %s, 'https://auth.seap.edu', %s);
                    """,
                    (
                        str(tenant_id), str(assigned_user_id), ins_subj,
                        str(tenant_id), str(admin_user_id), adm_subj,
                        str(tenant_id), str(student_user_id), stu_subj,
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'STU01', 'https://auth.seap.edu', %s);
                    """,
                    (str(submission_id), str(tenant_id), submission_status),
                )
                cur.execute(
                    """
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                    """,
                    (str(tenant_id), str(submission_id), str(assigned_user_id)),
                )
                cur.execute(
                    """
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, %s, 1, 'General Rubric', %s);
                    """,
                    (str(rubric_id), str(tenant_id), f"RUBRIC_{user_suffix}", "r" * 64),
                )
                cur.execute(
                    """
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, %s, 'Criterion 1', %s, %s);
                    """,
                    (str(criterion_id), str(tenant_id), str(rubric_id), f"CRIT_{user_suffix}", rubric_min, rubric_max),
                )
                cur.execute(
                    """
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id, input_revision)
                    VALUES (%s, %s, %s, %s, %s, %s);
                    """,
                    (str(run_id), str(tenant_id), str(submission_id), config_hash, str(rubric_id), input_revision),
                )
                cur.execute(
                    """
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, rationale, confidence, model_revision, prompt_revision, proposal_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'AI proposal rationale', %s, 'whisper-v3', 'prompt-v1', 1);
                    """,
                    (
                        str(proposal_id), str(tenant_id), str(run_id), str(criterion_id), str(rubric_id),
                        proposed_value, confidence,
                    ),
                )
                if proposed_value is not None:
                    ev_id = uuid.uuid4()
                    cur.execute(
                        """
                        INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                        VALUES (%s, %s, %s, %s, %s, 100, 500);
                        """,
                        (str(ev_id), str(tenant_id), str(run_id), str(criterion_id), str(rubric_id)),
                    )
                    cur.execute(
                        """
                        INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                        VALUES (%s, %s, %s, %s, %s, %s);
                        """,
                        (str(tenant_id), str(proposal_id), str(ev_id), str(run_id), str(criterion_id), str(rubric_id)),
                    )

        instructor_principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject=ins_subj,
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=assigned_user_id,
        )
        admin_principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject=adm_subj,
            role=UserRole.ADMIN,
            scopes=frozenset({"admin:all", "submission:review"}),
            internal_user_id=admin_user_id,
        )
        student_principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject=stu_subj,
            role=UserRole.STUDENT,
            scopes=frozenset({"submission:view"}),
            internal_user_id=student_user_id,
        )

        return {
            "tenant_id": tenant_id,
            "submission_id": submission_id,
            "run_id": run_id,
            "rubric_id": rubric_id,
            "criterion_id": criterion_id,
            "proposal_id": proposal_id,
            "assigned_user_id": assigned_user_id,
            "admin_user_id": admin_user_id,
            "student_user_id": student_user_id,
            "instructor_principal": instructor_principal,
            "admin_principal": admin_principal,
            "student_principal": student_principal,
            "config_hash": config_hash,
        }

    # -------------------------------------------------------------------------
    # Test 1: Tables Created and RLS Enabled
    # -------------------------------------------------------------------------
    def test_migration_004_tables_and_rls_enabled(self):
        """Verify migration 004 creates feedback_events and feedback_annotations with RLS enabled and forced."""
        self._check_env()
        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT table_name FROM information_schema.tables 
                    WHERE table_schema = %s AND table_name IN ('feedback_events', 'feedback_annotations');
                    """,
                    (self.test_schema,),
                )
                tables = {row[0] for row in cur.fetchall()}
                self.assertIn("feedback_events", tables)
                self.assertIn("feedback_annotations", tables)

                flr02_tables = ["feedback_events", "feedback_annotations"]
                cur.execute(
                    """
                    SELECT relname, relrowsecurity, relforcerowsecurity 
                    FROM pg_class c 
                    JOIN pg_namespace n ON n.oid = c.relnamespace 
                    WHERE n.nspname = %s AND c.relname = ANY(%s);
                    """,
                    (self.test_schema, flr02_tables),
                )
                rls_map = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
                for tbl in flr02_tables:
                    enabled, forced = rls_map.get(tbl, (False, False))
                    self.assertTrue(enabled, f"RLS must be enabled on {tbl}")
                    self.assertTrue(forced, f"FORCE RLS must be enabled on {tbl}")

    # -------------------------------------------------------------------------
    # Test 2: Atomic Feedback Creation (4-table atomic transaction)
    # -------------------------------------------------------------------------
    def test_atomic_feedback_creation_success(self):
        """Successful review commits ReviewDecision + AuditEvent + OutboxEvent + FeedbackEvent atomically."""
        self._check_env()
        fixture = self._create_test_fixture(proposed_value=7.5, confidence=0.92)
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=fixture["tenant_id"],
                proposal_id=fixture["proposal_id"],
                principal=fixture["instructor_principal"],
                expected_revision=0,
                action=ReviewAction.ACCEPT,
                reason="Accurate score",
            )
            decision = use_case.execute(app_conn, cmd)

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                # 1. ReviewDecision
                cur.execute("SELECT id, action, final_value FROM review_decisions WHERE id = %s;", (decision.id,))
                d_row = cur.fetchone()
                self.assertIsNotNone(d_row)
                self.assertEqual(d_row[1], "ACCEPT")

                # 2. AuditEvent
                cur.execute("SELECT id, action FROM audit_events WHERE resource_id = %s;", (str(fixture["proposal_id"]),))
                a_row = cur.fetchone()
                self.assertIsNotNone(a_row)

                # 3. OutboxEvent
                cur.execute("SELECT id, event_type FROM outbox_events WHERE aggregate_id = %s;", (decision.id,))
                o_row = cur.fetchone()
                self.assertIsNotNone(o_row)

                # 4. FeedbackEvent
                cur.execute(
                    """
                    SELECT id, tenant_id, review_decision_id, proposal_id, review_action,
                           ai_value, human_value, ai_confidence, model_revision, config_hash
                    FROM feedback_events WHERE review_decision_id = %s;
                    """,
                    (decision.id,),
                )
                f_row = cur.fetchone()
                self.assertIsNotNone(f_row, "FeedbackEvent must be atomically committed with ReviewDecision")
                self.assertEqual(str(f_row[1]), str(fixture["tenant_id"]))
                self.assertEqual(str(f_row[2]), str(decision.id))
                self.assertEqual(str(f_row[3]), str(fixture["proposal_id"]))
                self.assertEqual(f_row[4], "ACCEPT")
                self.assertEqual(float(f_row[5]), 7.5)
                self.assertEqual(float(f_row[6]), 7.5)
                self.assertEqual(float(f_row[7]), 0.92)
                self.assertEqual(f_row[8], "whisper-v3")
                self.assertEqual(f_row[9], fixture["config_hash"])

    # -------------------------------------------------------------------------
    # Test 3: Atomic Feedback Failure Rollback
    # -------------------------------------------------------------------------
    def test_atomic_feedback_creation_rollback_on_failure(self):
        """If FeedbackEvent insertion fails, all 4 effects roll back completely."""
        self._check_env()
        fixture = self._create_test_fixture(proposed_value=6.0)
        use_case = ReviewProposalUseCase()

        with patch("seap.application.use_cases.review_proposal.FeedbackEvent", side_effect=RuntimeError("Simulated DB Crash")):
            with self._get_app_conn() as app_conn:
                cmd = SubmitReviewCommand(
                    tenant_id=fixture["tenant_id"],
                    proposal_id=fixture["proposal_id"],
                    principal=fixture["instructor_principal"],
                    expected_revision=0,
                    action=ReviewAction.ACCEPT,
                )
                with self.assertRaises(RuntimeError):
                    use_case.execute(app_conn, cmd)

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM review_decisions WHERE proposal_id = %s;", (str(fixture["proposal_id"]),))
                self.assertEqual(cur.fetchone()[0], 0, "ReviewDecision must be rolled back")

                cur.execute("SELECT COUNT(*) FROM audit_events WHERE resource_id = %s;", (str(fixture["proposal_id"]),))
                self.assertEqual(cur.fetchone()[0], 0, "AuditEvent must be rolled back")

                cur.execute("SELECT COUNT(*) FROM outbox_events WHERE aggregate_id = %s;", (str(fixture["proposal_id"]),))
                self.assertEqual(cur.fetchone()[0], 0, "OutboxEvent must be rolled back")

                cur.execute("SELECT COUNT(*) FROM feedback_events WHERE proposal_id = %s;", (str(fixture["proposal_id"]),))
                self.assertEqual(cur.fetchone()[0], 0, "FeedbackEvent must be rolled back")

    # -------------------------------------------------------------------------
    # Test 4: Idempotency Guard (Unique Constraint)
    # -------------------------------------------------------------------------
    def test_feedback_event_idempotency_unique_constraint(self):
        """Attempting to insert a duplicate FeedbackEvent for the same ReviewDecision violates UNIQUE constraint."""
        self._check_env()
        fixture = self._create_test_fixture(proposed_value=7.0)
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=fixture["tenant_id"],
                proposal_id=fixture["proposal_id"],
                principal=fixture["instructor_principal"],
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            decision = use_case.execute(app_conn, cmd)

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.UniqueViolation) as cm:
                    cur.execute(
                        """
                        INSERT INTO feedback_events (
                            id, tenant_id, submission_id, run_id, proposal_id, review_decision_id,
                            criterion_id, rubric_revision_id, review_action, ai_value, human_value,
                            model_revision, input_revision, proposal_revision, decision_revision, config_hash
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'ACCEPT', 7.0, 7.0, 'model', 1, 1, 1, %s);
                        """,
                        (
                            str(uuid.uuid4()), str(fixture["tenant_id"]), str(fixture["submission_id"]),
                            str(fixture["run_id"]), str(fixture["proposal_id"]), decision.id,
                            str(fixture["criterion_id"]), str(fixture["rubric_id"]), fixture["config_hash"],
                        ),
                    )
                self.assertEqual(cm.exception.pgcode, "23505")

    # -------------------------------------------------------------------------
    # Test 5: Exact Value Semantics (All 6 Variants)
    # -------------------------------------------------------------------------
    def test_feedback_value_semantics_all_variants(self):
        """Verify ai_value and human_value semantics across ACCEPT, OVERRIDE, REJECT for scored and abstained."""
        self._check_env()
        use_case = ReviewProposalUseCase()

        # 1. ACCEPT scored proposal
        f1 = self._create_test_fixture(proposed_value=8.0)
        with self._get_app_conn() as conn:
            d1 = use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f1["tenant_id"], proposal_id=f1["proposal_id"], principal=f1["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        # 2. ACCEPT AI abstention
        f2 = self._create_test_fixture(proposed_value=None)
        with self._get_app_conn() as conn:
            d2 = use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f2["tenant_id"], proposal_id=f2["proposal_id"], principal=f2["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        # 3. OVERRIDE scored proposal
        f3 = self._create_test_fixture(proposed_value=8.0)
        with self._get_app_conn() as conn:
            d3 = use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f3["tenant_id"], proposal_id=f3["proposal_id"], principal=f3["instructor_principal"],
                expected_revision=0, action=ReviewAction.OVERRIDE, final_value=5.0, reason="Too generous"
            ))

        # 4. OVERRIDE AI abstention
        f4 = self._create_test_fixture(proposed_value=None)
        with self._get_app_conn() as conn:
            d4 = use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f4["tenant_id"], proposal_id=f4["proposal_id"], principal=f4["instructor_principal"],
                expected_revision=0, action=ReviewAction.OVERRIDE, final_value=6.5, reason="Human graded"
            ))

        # 5. REJECT scored proposal
        f5 = self._create_test_fixture(proposed_value=8.0)
        with self._get_app_conn() as conn:
            d5 = use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f5["tenant_id"], proposal_id=f5["proposal_id"], principal=f5["instructor_principal"],
                expected_revision=0, action=ReviewAction.REJECT, reason="Hallucinated evidence"
            ))

        # 6. REJECT AI abstention
        f6 = self._create_test_fixture(proposed_value=None)
        with self._get_app_conn() as conn:
            d6 = use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f6["tenant_id"], proposal_id=f6["proposal_id"], principal=f6["instructor_principal"],
                expected_revision=0, action=ReviewAction.REJECT, reason="Abstention rejected"
            ))

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                def get_feedback_row(decision_id):
                    cur.execute("SELECT review_action, ai_value, human_value FROM feedback_events WHERE review_decision_id = %s;", (decision_id,))
                    return cur.fetchone()

                # Case 1
                row1 = get_feedback_row(d1.id)
                self.assertEqual(row1[0], "ACCEPT")
                self.assertEqual(float(row1[1]), 8.0)
                self.assertEqual(float(row1[2]), 8.0)

                # Case 2
                row2 = get_feedback_row(d2.id)
                self.assertEqual(row2[0], "ACCEPT")
                self.assertIsNone(row2[1])
                self.assertIsNone(row2[2])

                # Case 3
                row3 = get_feedback_row(d3.id)
                self.assertEqual(row3[0], "OVERRIDE")
                self.assertEqual(float(row3[1]), 8.0)
                self.assertEqual(float(row3[2]), 5.0)

                # Case 4
                row4 = get_feedback_row(d4.id)
                self.assertEqual(row4[0], "OVERRIDE")
                self.assertIsNone(row4[1])
                self.assertEqual(float(row4[2]), 6.5)

                # Case 5
                row5 = get_feedback_row(d5.id)
                self.assertEqual(row5[0], "REJECT")
                self.assertEqual(float(row5[1]), 8.0)
                self.assertIsNone(row5[2])

                # Case 6
                row6 = get_feedback_row(d6.id)
                self.assertEqual(row6[0], "REJECT")
                self.assertIsNone(row6[1])
                self.assertIsNone(row6[2])

    # -------------------------------------------------------------------------
    # Test 6: Lineage Integrity & Cross-Tenant FK Rejection
    # -------------------------------------------------------------------------
    def test_lineage_integrity_and_cross_tenant_fk_rejection(self):
        """FeedbackEvent composite FKs reject cross-tenant and corrupt relational lineage."""
        self._check_env()
        f_a = self._create_test_fixture()
        f_b = self._create_test_fixture()
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as conn:
            d_a = use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f_a["tenant_id"], proposal_id=f_a["proposal_id"], principal=f_a["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                # Cross-tenant FK: Insert row in Tenant B referencing decision from Tenant A
                with self.assertRaises(psycopg2.errors.ForeignKeyViolation) as cm:
                    cur.execute(
                        """
                        INSERT INTO feedback_events (
                            id, tenant_id, submission_id, run_id, proposal_id, review_decision_id,
                            criterion_id, rubric_revision_id, review_action, ai_value, human_value,
                            model_revision, input_revision, proposal_revision, decision_revision, config_hash
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'ACCEPT', 7.0, 7.0, 'model', 1, 1, 1, %s);
                        """,
                        (
                            str(uuid.uuid4()), str(f_b["tenant_id"]), str(f_b["submission_id"]),
                            str(f_b["run_id"]), str(f_b["proposal_id"]), d_a.id,
                            str(f_b["criterion_id"]), str(f_b["rubric_id"]), f_b["config_hash"],
                        ),
                    )
                self.assertEqual(cm.exception.pgcode, "23503")

    # -------------------------------------------------------------------------
    # Test 7: RLS Fail-Closed and Cross-Tenant Isolation
    # -------------------------------------------------------------------------
    def test_rls_fail_closed_and_cross_tenant_isolation(self):
        """Without tenant context 0 rows are visible. Tenant A cannot see Tenant B's feedback."""
        self._check_env()
        f_a = self._create_test_fixture()
        f_b = self._create_test_fixture()
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f_a["tenant_id"], proposal_id=f_a["proposal_id"], principal=f_a["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f_b["tenant_id"], proposal_id=f_b["proposal_id"], principal=f_b["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        # 1. Unset context returns 0 rows (fail closed)
        with self._get_app_conn() as app_conn:
            with app_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM feedback_events;")
                self.assertEqual(cur.fetchone()[0], 0)
                cur.execute("SELECT COUNT(*) FROM feedback_annotations;")
                self.assertEqual(cur.fetchone()[0], 0)

        # 2. Context A sees only Tenant A rows
        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, f_a["tenant_id"]):
                with app_conn.cursor() as cur:
                    cur.execute("SELECT tenant_id FROM feedback_events;")
                    rows = cur.fetchall()
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(str(rows[0][0]), str(f_a["tenant_id"]))

        # 3. Context B sees only Tenant B rows
        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, f_b["tenant_id"]):
                with app_conn.cursor() as cur:
                    cur.execute("SELECT tenant_id FROM feedback_events;")
                    rows = cur.fetchall()
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(str(rows[0][0]), str(f_b["tenant_id"]))

    # -------------------------------------------------------------------------
    # Test 8: Kernel Immutability (UPDATE/DELETE Denied)
    # -------------------------------------------------------------------------
    def test_kernel_immutability_app_user_denied_update_delete(self):
        """Runtime seap_app_user is strictly denied UPDATE and DELETE on feedback tables (SQLSTATE 42501)."""
        self._check_env()
        f = self._create_test_fixture()
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f["tenant_id"], proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, f["tenant_id"]):
                with app_conn.cursor() as cur:
                    # Attempt UPDATE on feedback_events
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege) as cm:
                        cur.execute("UPDATE feedback_events SET review_action = 'OVERRIDE';")
                    self.assertEqual(cm.exception.pgcode, "42501")

        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, f["tenant_id"]):
                with app_conn.cursor() as cur:
                    # Attempt DELETE on feedback_events
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege) as cm:
                        cur.execute("DELETE FROM feedback_events;")
                    self.assertEqual(cm.exception.pgcode, "42501")

        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, f["tenant_id"]):
                with app_conn.cursor() as cur:
                    # Attempt UPDATE on feedback_annotations
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege) as cm:
                        cur.execute("UPDATE feedback_annotations SET stage = 'SCORING';")
                    self.assertEqual(cm.exception.pgcode, "42501")

        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, f["tenant_id"]):
                with app_conn.cursor() as cur:
                    # Attempt DELETE on feedback_annotations
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege) as cm:
                        cur.execute("DELETE FROM feedback_annotations;")
                    self.assertEqual(cm.exception.pgcode, "42501")

    # -------------------------------------------------------------------------
    # Test 9: Annotation Concurrency Race Condition
    # -------------------------------------------------------------------------
    def test_annotation_concurrency_race_condition(self):
        """Two concurrent annotations on expected_revision=0 result in exactly 1 winner and 1 stale conflict."""
        self._check_env()
        f = self._create_test_fixture()
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f["tenant_id"], proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT id FROM feedback_events WHERE proposal_id = %s;", (str(f["proposal_id"]),))
                fe_id = cur.fetchone()[0]

        annotation_use_case = CreateFeedbackAnnotationUseCase()

        def submit_annotation(stage, error_type):
            conn = self._get_app_conn()
            try:
                cmd = CreateFeedbackAnnotationCommand(
                    tenant_id=f["tenant_id"],
                    feedback_event_id=fe_id,
                    principal=f["instructor_principal"],
                    expected_revision=0,
                    verification_status=FeedbackVerificationStatus.REVIEWED,
                    stage=stage,
                    error_type=error_type,
                )
                return annotation_use_case.execute(conn, cmd)
            finally:
                conn.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            fut1 = executor.submit(submit_annotation, FeedbackStage.SCORING, FeedbackErrorType.WRONG_VALUE)
            fut2 = executor.submit(submit_annotation, FeedbackStage.ASR, FeedbackErrorType.WRONG_SPAN)
            results = []
            exceptions = []
            for fut in (fut1, fut2):
                try:
                    res = fut.result()
                    results.append(res)
                except Exception as exc:
                    exceptions.append(exc)

        self.assertEqual(len(results), 1, "Exactly 1 concurrent annotation must succeed")
        self.assertEqual(len(exceptions), 1, "Exactly 1 concurrent annotation must fail")
        self.assertIsInstance(exceptions[0], StaleFeedbackAnnotationRevisionError)

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM feedback_annotations WHERE feedback_event_id = %s;", (fe_id,))
                self.assertEqual(cur.fetchone()[0], 1)

    # -------------------------------------------------------------------------
    # Test 10: Annotation Role Permissions Matrix
    # -------------------------------------------------------------------------
    def test_annotation_role_permissions_matrix(self):
        """Enforces student denied, unassigned instructor denied, assigned REVIEWED allowed, admin ADJUDICATED/EXCLUDED allowed."""
        self._check_env()
        f = self._create_test_fixture()
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f["tenant_id"], proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT id FROM feedback_events WHERE proposal_id = %s;", (str(f["proposal_id"]),))
                fe_id = cur.fetchone()[0]

        ann_use_case = CreateFeedbackAnnotationUseCase()

        # 1. Student denied
        with self._get_app_conn() as conn:
            with self.assertRaises(PermissionDeniedError):
                ann_use_case.execute(conn, CreateFeedbackAnnotationCommand(
                    tenant_id=f["tenant_id"], feedback_event_id=fe_id, principal=f["student_principal"],
                    expected_revision=0, verification_status=FeedbackVerificationStatus.REVIEWED
                ))

        # 2. Unassigned instructor denied
        unassigned_id = uuid.uuid4()
        unassigned_principal = AuthenticatedPrincipal(
            tenant_id=f["tenant_id"], issuer="https://auth.seap.edu", subject="SUBJ_UNASS",
            role=UserRole.INSTRUCTOR, scopes=frozenset({"submission:review"}), internal_user_id=unassigned_id
        )
        with self._get_app_conn() as conn:
            with self.assertRaises(PermissionDeniedError):
                ann_use_case.execute(conn, CreateFeedbackAnnotationCommand(
                    tenant_id=f["tenant_id"], feedback_event_id=fe_id, principal=unassigned_principal,
                    expected_revision=0, verification_status=FeedbackVerificationStatus.REVIEWED
                ))

        # 3. Instructor ADJUDICATED denied
        with self._get_app_conn() as conn:
            with self.assertRaises(PermissionDeniedError):
                ann_use_case.execute(conn, CreateFeedbackAnnotationCommand(
                    tenant_id=f["tenant_id"], feedback_event_id=fe_id, principal=f["instructor_principal"],
                    expected_revision=0, verification_status=FeedbackVerificationStatus.ADJUDICATED
                ))

        # 4. Assigned instructor REVIEWED succeeds
        with self._get_app_conn() as conn:
            ann1 = ann_use_case.execute(conn, CreateFeedbackAnnotationCommand(
                tenant_id=f["tenant_id"], feedback_event_id=fe_id, principal=f["instructor_principal"],
                expected_revision=0, verification_status=FeedbackVerificationStatus.REVIEWED,
                stage=FeedbackStage.SCORING, error_type=FeedbackErrorType.WRONG_VALUE
            ))
            self.assertEqual(ann1.annotation_revision, 1)

        # 5. Tenant admin ADJUDICATED succeeds
        with self._get_app_conn() as conn:
            ann2 = ann_use_case.execute(conn, CreateFeedbackAnnotationCommand(
                tenant_id=f["tenant_id"], feedback_event_id=fe_id, principal=f["admin_principal"],
                expected_revision=1, verification_status=FeedbackVerificationStatus.ADJUDICATED,
                stage=FeedbackStage.SCORING, error_type=FeedbackErrorType.WRONG_VALUE
            ))
            self.assertEqual(ann2.annotation_revision, 2)

        # 6. Tenant admin EXCLUDED succeeds (with non-empty comment)
        with self._get_app_conn() as conn:
            ann3 = ann_use_case.execute(conn, CreateFeedbackAnnotationCommand(
                tenant_id=f["tenant_id"], feedback_event_id=fe_id, principal=f["admin_principal"],
                expected_revision=2, verification_status=FeedbackVerificationStatus.EXCLUDED,
                reviewer_comment="Corrupted audio fixture"
            ))
            self.assertEqual(ann3.annotation_revision, 3)

    # -------------------------------------------------------------------------
    # Test 11: Taxonomy Check Constraints and EXCLUDED Comment Requirement
    # -------------------------------------------------------------------------
    def test_taxonomy_db_check_constraints(self):
        """Database check constraints reject invalid stages, error types, statuses, and EXCLUDED without comment."""
        self._check_env()
        f = self._create_test_fixture()
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f["tenant_id"], proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT id FROM feedback_events WHERE proposal_id = %s;", (str(f["proposal_id"]),))
                fe_id = cur.fetchone()[0]

                # 1. Invalid stage
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute(
                        """
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision, annotation_revision,
                            stage, error_type, verification_status, actor_id
                        ) VALUES (%s, %s, %s, 0, 1, 'BOGUS_STAGE', 'WRONG_VALUE', 'REVIEWED', %s);
                        """,
                        (str(uuid.uuid4()), str(f["tenant_id"]), fe_id, str(f["assigned_user_id"])),
                    )
                self.assertEqual(cm.exception.pgcode, "23514")
                admin_conn.rollback()

                # 2. Invalid error_type
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute(
                        """
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision, annotation_revision,
                            stage, error_type, verification_status, actor_id
                        ) VALUES (%s, %s, %s, 0, 1, 'SCORING', 'BOGUS_ERROR', 'REVIEWED', %s);
                        """,
                        (str(uuid.uuid4()), str(f["tenant_id"]), fe_id, str(f["assigned_user_id"])),
                    )
                self.assertEqual(cm.exception.pgcode, "23514")
                admin_conn.rollback()

                # 3. Invalid verification_status
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute(
                        """
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision, annotation_revision,
                            stage, error_type, verification_status, actor_id
                        ) VALUES (%s, %s, %s, 0, 1, 'SCORING', 'WRONG_VALUE', 'BOGUS_STATUS', %s);
                        """,
                        (str(uuid.uuid4()), str(f["tenant_id"]), fe_id, str(f["assigned_user_id"])),
                    )
                self.assertEqual(cm.exception.pgcode, "23514")
                admin_conn.rollback()

                # 4. EXCLUDED status without comment rejected
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute(
                        """
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision, annotation_revision,
                            verification_status, actor_id, reviewer_comment
                        ) VALUES (%s, %s, %s, 0, 1, 'EXCLUDED', %s, '   ');
                        """,
                        (str(uuid.uuid4()), str(f["tenant_id"]), fe_id, str(f["assigned_user_id"])),
                    )
                self.assertEqual(cm.exception.pgcode, "23514")
                admin_conn.rollback()

                # 5. Invalid revision step (expected 0, annotation 2)
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute(
                        """
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision, annotation_revision,
                            verification_status, actor_id
                        ) VALUES (%s, %s, %s, 0, 2, 'REVIEWED', %s);
                        """,
                        (str(uuid.uuid4()), str(f["tenant_id"]), fe_id, str(f["assigned_user_id"])),
                    )
                self.assertEqual(cm.exception.pgcode, "23514")
                admin_conn.rollback()

    # -------------------------------------------------------------------------
    # Test 12: Effective Feedback Service Query
    # -------------------------------------------------------------------------
    def test_effective_feedback_service_query(self):
        """Effective feedback query returns latest decision, raw snapshot, latest annotation, and effective status."""
        self._check_env()
        f = self._create_test_fixture(proposed_value=7.0)
        use_case = ReviewProposalUseCase()

        # Decision 1: ACCEPT
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f["tenant_id"], proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        # Decision 2: OVERRIDE
        with self._get_app_conn() as conn:
            d2 = use_case.execute(conn, SubmitReviewCommand(
                tenant_id=f["tenant_id"], proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=1, action=ReviewAction.OVERRIDE, final_value=5.0, reason="Adjusted"
            ))

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM feedback_events WHERE review_decision_id = %s;",
                    (d2.id,),
                )
                fe2_id = cur.fetchone()[0]

        # Annotate decision 2
        ann_use_case = CreateFeedbackAnnotationUseCase()
        with self._get_app_conn() as conn:
            ann_use_case.execute(conn, CreateFeedbackAnnotationCommand(
                tenant_id=f["tenant_id"], feedback_event_id=fe2_id, principal=f["admin_principal"],
                expected_revision=0, verification_status=FeedbackVerificationStatus.ADJUDICATED,
                stage=FeedbackStage.SCORING, error_type=FeedbackErrorType.WRONG_VALUE
            ))

        # Query effective feedback
        service = EffectiveFeedbackService()
        with self._get_app_conn() as app_conn:
            records = service.get_effective_feedback(
                app_conn, f["tenant_id"], proposal_id=f["proposal_id"]
            )
            self.assertEqual(len(records), 1)
            rec = records[0]
            self.assertEqual(rec.decision_revision, 2)
            self.assertEqual(rec.review_action, ReviewAction.OVERRIDE)
            self.assertEqual(float(rec.human_value), 5.0)
            self.assertEqual(rec.effective_status, FeedbackVerificationStatus.ADJUDICATED)
            self.assertEqual(rec.annotation_revision, 1)
            self.assertEqual(rec.stage, FeedbackStage.SCORING)
            self.assertEqual(rec.error_type, FeedbackErrorType.WRONG_VALUE)

    # -------------------------------------------------------------------------
    # Test 13: Effective Metrics Deduplication Across Revision History
    # -------------------------------------------------------------------------
    def test_effective_metrics_deduplication(self):
        """Proposals with multiple review decisions are counted ONCE using latest decision in default metrics."""
        self._check_env()
        tenant_id = uuid.uuid4()
        f1 = self._create_test_fixture(tenant_id=tenant_id, proposed_value=7.0)
        f2 = self._create_test_fixture(tenant_id=tenant_id, proposed_value=8.0)
        use_case = ReviewProposalUseCase()

        # Proposal 1: Rev 1 ACCEPT, Rev 2 OVERRIDE (delta = 9.0 - 7.0 = 2.0)
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f1["proposal_id"], principal=f1["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f1["proposal_id"], principal=f1["instructor_principal"],
                expected_revision=1, action=ReviewAction.OVERRIDE, final_value=9.0, reason="Bonus point"
            ))

        # Proposal 2: Rev 1 ACCEPT
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f2["proposal_id"], principal=f2["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        metrics_service = FeedbackMetricsService()
        with self._get_app_conn() as conn:
            metrics = metrics_service.compute_metrics(conn, tenant_id)
            self.assertEqual(metrics.total_proposals, 2, "Must evaluate exactly 2 unique proposals")
            self.assertEqual(metrics.accept_count, 1, "P1 must not be counted as ACCEPT (superseded by OVERRIDE)")
            self.assertEqual(metrics.override_count, 1, "P1 must be counted as OVERRIDE")
            self.assertEqual(metrics.reject_count, 0)
            self.assertEqual(metrics.accept_rate, 0.5)
            self.assertEqual(metrics.override_rate, 0.5)
            self.assertEqual(metrics.mean_absolute_delta, 2.0)

            # Historical metrics counts both revisions when explicitly requested
            historical = metrics_service.compute_historical_event_counts(conn, tenant_id)
            self.assertEqual(historical["total_events"], 3)
            self.assertEqual(historical["accept_count"], 2)
            self.assertEqual(historical["override_count"], 1)

    # -------------------------------------------------------------------------
    # Test 14: Parametric High-Confidence Metric Sensitivity
    # -------------------------------------------------------------------------
    def test_parametric_high_confidence_metric_sensitivity(self):
        """High-confidence correction rate shifts dynamically when threshold changes (0.70 vs 0.90)."""
        self._check_env()
        tenant_id = uuid.uuid4()
        # P1: conf = 0.75, action = OVERRIDE
        f1 = self._create_test_fixture(tenant_id=tenant_id, proposed_value=7.0, confidence=0.75)
        # P2: conf = 0.95, action = OVERRIDE
        f2 = self._create_test_fixture(tenant_id=tenant_id, proposed_value=6.0, confidence=0.95)
        # P3: conf = 0.85, action = ACCEPT
        f3 = self._create_test_fixture(tenant_id=tenant_id, proposed_value=8.0, confidence=0.85)

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f1["proposal_id"], principal=f1["instructor_principal"],
                expected_revision=0, action=ReviewAction.OVERRIDE, final_value=5.0, reason="Correction 1"
            ))
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f2["proposal_id"], principal=f2["instructor_principal"],
                expected_revision=0, action=ReviewAction.OVERRIDE, final_value=4.0, reason="Correction 2"
            ))
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f3["proposal_id"], principal=f3["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        metrics_service = FeedbackMetricsService()
        with self._get_app_conn() as conn:
            # At threshold 0.70: P1 (0.75), P2 (0.95), P3 (0.85) all qualify (3 proposals). Corrections = P1, P2 (2). Rate = 2/3.
            m_70 = metrics_service.compute_metrics(conn, tenant_id, confidence_threshold=0.70)
            self.assertEqual(m_70.confidence_threshold, 0.70)
            self.assertAlmostEqual(m_70.high_confidence_correction_rate, 2.0 / 3.0, places=4)

            # At threshold 0.90: Only P2 (0.95) qualifies (1 proposal). Corrections = P2 (1). Rate = 1/1 = 1.0.
            m_90 = metrics_service.compute_metrics(conn, tenant_id, confidence_threshold=0.90)
            self.assertEqual(m_90.confidence_threshold, 0.90)
            self.assertEqual(m_90.high_confidence_correction_rate, 1.0)

            # Proves threshold is parametric, not hardcoded
            self.assertNotEqual(m_70.high_confidence_correction_rate, m_90.high_confidence_correction_rate)

    # -------------------------------------------------------------------------
    # RUN02B Mandatory Tests - RAW Semantics
    # -------------------------------------------------------------------------
    def test_annotation_raw_status_rejected_by_db_constraint(self):
        """P0-01 Workstream A: Database CHECK constraint chk_feedback_annotations_status rejects RAW."""
        self._check_env()
        f = self._create_test_fixture()
        tenant_id = f["tenant_id"]

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM feedback_events WHERE tenant_id = %s AND proposal_id = %s;", (str(tenant_id), str(f["proposal_id"])))
                event_id = cur.fetchone()[0]

                # Attempt raw direct SQL insert with verification_status = 'RAW'
                with self.assertRaises(Exception) as cm:
                    cur.execute("""
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision,
                            annotation_revision, verification_status, actor_id
                        )
                        VALUES (%s, %s, %s, 0, 1, 'RAW', %s);
                    """, (str(uuid.uuid4()), str(tenant_id), str(event_id), str(f["instructor_principal"].internal_user_id)))
                self.assertIn("chk_feedback_annotations_status", str(cm.exception))

    def test_unassigned_instructor_cannot_bypass_assignment_with_raw(self):
        """P0-01 Workstream A: Unassigned instructor cannot record RAW annotation revision."""
        self._check_env()
        f = self._create_test_fixture()
        tenant_id = f["tenant_id"]

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        # Create unassigned instructor in same tenant
        unassigned_user_id = uuid.uuid4()
        unassigned_subj = f"SUBJ_UNASSIGNED_{uuid.uuid4().hex[:8]}"
        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO users (id, tenant_id, email, role, is_active) VALUES (%s, %s, %s, 'INSTRUCTOR', true);",
                    (str(unassigned_user_id), str(tenant_id), f"unassigned_{uuid.uuid4().hex[:6]}@seap.edu")
                )
                cur.execute(
                    "INSERT INTO user_identities (tenant_id, user_id, issuer, subject) VALUES (%s, %s, 'https://auth.seap.edu', %s);",
                    (str(tenant_id), str(unassigned_user_id), unassigned_subj)
                )

        unassigned_principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject=unassigned_subj,
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=unassigned_user_id,
        )

        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM feedback_events WHERE tenant_id = %s AND proposal_id = %s;", (str(tenant_id), str(f["proposal_id"])))
                event_id = uuid.UUID(str(cur.fetchone()[0]))

        annotation_use_case = CreateFeedbackAnnotationUseCase()
        with self._get_app_conn() as conn:
            # Unassigned instructor attempts to persist RAW status -> rejected with InvalidFeedbackAnnotationError
            with self.assertRaises(InvalidFeedbackAnnotationError):
                annotation_use_case.execute(conn, CreateFeedbackAnnotationCommand(
                    tenant_id=tenant_id,
                    feedback_event_id=event_id,
                    principal=unassigned_principal,
                    expected_revision=0,
                    verification_status=FeedbackVerificationStatus.RAW
                ))

            # Verify 0 annotations were created
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM feedback_annotations WHERE tenant_id = %s AND feedback_event_id = %s;", (str(tenant_id), str(event_id)))
                self.assertEqual(cur.fetchone()[0], 0)

    def test_effective_feedback_without_annotation_is_raw(self):
        """P0-01 Workstream A: Proposal feedback without annotation returns effective_status RAW."""
        self._check_env()
        f = self._create_test_fixture()
        tenant_id = f["tenant_id"]

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        service = EffectiveFeedbackService()
        with self._get_app_conn() as conn:
            records = service.get_effective_feedback(conn, tenant_id, f["proposal_id"])
            self.assertEqual(len(records), 1)
            rec = records[0]
            self.assertEqual(rec.effective_status, FeedbackVerificationStatus.RAW)
            self.assertEqual(rec.annotation_revision, 0)
            self.assertIsNone(rec.latest_annotation_id)

    # -------------------------------------------------------------------------
    # RUN02B Mandatory Tests - Exclusion Analytics Boundary
    # -------------------------------------------------------------------------
    def _create_p1_p2_p3_fixture(self):
        """Helper to create P1 (ACCEPT), P2 (OVERRIDE + ADJUDICATED), P3 (REJECT + EXCLUDED)."""
        tenant_id = uuid.uuid4()
        f1 = self._create_test_fixture(tenant_id=tenant_id, proposed_value=8.0, confidence=0.70)
        f2 = self._create_test_fixture(tenant_id=tenant_id, proposed_value=6.0, confidence=0.90)
        f3 = self._create_test_fixture(tenant_id=tenant_id, proposed_value=7.0, confidence=0.95)

        review_uc = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            # P1: ACCEPT
            review_uc.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f1["proposal_id"], principal=f1["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))
            # P2: OVERRIDE
            review_uc.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f2["proposal_id"], principal=f2["instructor_principal"],
                expected_revision=0, action=ReviewAction.OVERRIDE, final_value=5.0, reason="Score adjustment"
            ))
            # P3: REJECT
            review_uc.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f3["proposal_id"], principal=f3["instructor_principal"],
                expected_revision=0, action=ReviewAction.REJECT, reason="Inaudible speech"
            ))

        # Retrieve event IDs
        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM feedback_events WHERE tenant_id = %s AND proposal_id = %s;", (str(tenant_id), str(f2["proposal_id"])))
                e2_id = uuid.UUID(str(cur.fetchone()[0]))
                cur.execute("SELECT id FROM feedback_events WHERE tenant_id = %s AND proposal_id = %s;", (str(tenant_id), str(f3["proposal_id"])))
                e3_id = uuid.UUID(str(cur.fetchone()[0]))

        annotation_uc = CreateFeedbackAnnotationUseCase()
        with self._get_app_conn() as conn:
            # Annotate P2: ADJUDICATED
            annotation_uc.execute(conn, CreateFeedbackAnnotationCommand(
                tenant_id=tenant_id,
                feedback_event_id=e2_id,
                principal=f2["admin_principal"],
                expected_revision=0,
                verification_status=FeedbackVerificationStatus.ADJUDICATED,
                stage=FeedbackStage.SCORING,
                error_type=FeedbackErrorType.WRONG_VALUE,
                reviewer_comment="Verified scoring error by senior reviewer"
            ))
            # Annotate P3: EXCLUDED
            annotation_uc.execute(conn, CreateFeedbackAnnotationCommand(
                tenant_id=tenant_id,
                feedback_event_id=e3_id,
                principal=f3["admin_principal"],
                expected_revision=0,
                verification_status=FeedbackVerificationStatus.EXCLUDED,
                stage=FeedbackStage.AUDIO_QA,
                error_type=FeedbackErrorType.UNSUPPORTED_GROUNDING,
                reviewer_comment="Corrupted recording test sample excluded from analytics"
            ))

        return tenant_id, f1, f2, f3

    def test_excluded_feedback_removed_from_default_metric_denominators(self):
        """P1-01 Workstream B: EXCLUDED proposals are excluded from total_proposals denominator."""
        self._check_env()
        tenant_id, f1, f2, f3 = self._create_p1_p2_p3_fixture()

        service = FeedbackMetricsService()
        with self._get_app_conn() as conn:
            report = service.compute_metrics(conn, tenant_id)
            # P1 and P2 are valid; P3 is EXCLUDED -> total_proposals denominator is exactly 2, not 3
            self.assertEqual(report.total_proposals, 2)
            self.assertEqual(report.excluded_count, 1)

    def test_excluded_feedback_not_counted_in_action_rates(self):
        """P1-01 Workstream B: EXCLUDED proposals do not affect action rates."""
        self._check_env()
        tenant_id, f1, f2, f3 = self._create_p1_p2_p3_fixture()

        service = FeedbackMetricsService()
        with self._get_app_conn() as conn:
            report = service.compute_metrics(conn, tenant_id)
            # Total non-excluded = 2 (P1: ACCEPT, P2: OVERRIDE). P3: REJECT is excluded.
            self.assertEqual(report.accept_count, 1)
            self.assertEqual(report.override_count, 1)
            self.assertEqual(report.reject_count, 0)
            self.assertEqual(report.accept_rate, 0.5)
            self.assertEqual(report.override_rate, 0.5)
            self.assertEqual(report.reject_rate, 0.0)

    def test_excluded_feedback_not_counted_in_taxonomy_breakdowns(self):
        """P1-01 Workstream B: Taxonomy breakdown excludes stages and error types from EXCLUDED records."""
        self._check_env()
        tenant_id, f1, f2, f3 = self._create_p1_p2_p3_fixture()

        service = FeedbackMetricsService()
        with self._get_app_conn() as conn:
            report = service.compute_metrics(conn, tenant_id)
            # P2 was annotated SCORING / WRONG_VALUE.
            # P3 was annotated AUDIO_QA / UNSUPPORTED_GROUNDING, but is EXCLUDED.
            self.assertEqual(report.error_count_by_stage, {"SCORING": 1})
            self.assertEqual(report.error_count_by_type, {"WRONG_VALUE": 1})
            self.assertNotIn("AUDIO_QA", report.error_count_by_stage)
            self.assertNotIn("UNSUPPORTED_GROUNDING", report.error_count_by_type)

    def test_excluded_feedback_not_counted_in_high_confidence_metrics(self):
        """P1-01 Workstream B: EXCLUDED records do not enter high-confidence metric calculations."""
        self._check_env()
        tenant_id, f1, f2, f3 = self._create_p1_p2_p3_fixture()

        service = FeedbackMetricsService()
        with self._get_app_conn() as conn:
            # Threshold 0.85: P2 (0.90, OVERRIDE, ADJUDICATED) qualifies.
            # P3 (0.95, REJECT, EXCLUDED) MUST NOT qualify despite conf >= 0.85.
            report = service.compute_metrics(conn, tenant_id, confidence_threshold=0.85)
            # High confidence total = 1 (only P2)
            self.assertEqual(report.high_confidence_correction_rate, 1.0)
            # Adjudicated high confidence error rate: P2 has error_type WRONG_VALUE -> 1.0
            self.assertEqual(report.adjudicated_high_confidence_error_rate, 1.0)

    def test_historical_raw_counts_remain_explicitly_raw(self):
        """P1-01 Workstream B: Raw event history retains all records including EXCLUDED."""
        self._check_env()
        tenant_id, f1, f2, f3 = self._create_p1_p2_p3_fixture()

        service = FeedbackMetricsService()
        with self._get_app_conn() as conn:
            raw_history = service.compute_historical_event_counts(conn, tenant_id)
            # Raw history deliberately does NOT filter exclusions: counts P1 (ACCEPT), P2 (OVERRIDE), P3 (REJECT)
            self.assertEqual(raw_history["total_events"], 3)
            self.assertEqual(raw_history["accept_count"], 1)
            self.assertEqual(raw_history["override_count"], 1)
            self.assertEqual(raw_history["reject_count"], 1)

    # -------------------------------------------------------------------------
    # RUN02B Mandatory Tests - Input Revision Lineage
    # -------------------------------------------------------------------------
    def test_feedback_event_captures_actual_pipeline_input_revision(self):
        """P1-02 Workstream C: FeedbackEvent stores actual pipeline_runs.input_revision integer."""
        self._check_env()
        # Create pipeline run with non-default input_revision = 7
        f = self._create_test_fixture(input_revision=7)
        tenant_id = f["tenant_id"]

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT input_revision FROM feedback_events WHERE tenant_id = %s AND proposal_id = %s;",
                    (str(tenant_id), str(f["proposal_id"]))
                )
                row = cur.fetchone()
                self.assertIsNotNone(row)
                self.assertEqual(row[0], 7)
                self.assertIsInstance(row[0], int)

    def test_feedback_event_input_revision_not_request_controlled(self):
        """P1-02 Workstream C: SubmitReviewCommand cannot tamper with input_revision provenance."""
        self._check_env()
        f = self._create_test_fixture(input_revision=5)
        tenant_id = f["tenant_id"]

        cmd = SubmitReviewCommand(
            tenant_id=tenant_id,
            proposal_id=f["proposal_id"],
            principal=f["instructor_principal"],
            expected_revision=0,
            action=ReviewAction.ACCEPT
        )
        # Verify SubmitReviewCommand has no input_revision attribute
        self.assertFalse(hasattr(cmd, "input_revision"))

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, cmd)

        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT input_revision FROM feedback_events WHERE tenant_id = %s AND proposal_id = %s;",
                    (str(tenant_id), str(f["proposal_id"]))
                )
                self.assertEqual(cur.fetchone()[0], 5)

    def test_feedback_lineage_survives_non_default_input_revision(self):
        """P1-02 Workstream C: Feedback lineage across multiple revisions preserves non-default input_revision."""
        self._check_env()
        f = self._create_test_fixture(input_revision=42)
        tenant_id = f["tenant_id"]

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            # Revision 1: ACCEPT
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))
            # Revision 2: OVERRIDE
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=1, action=ReviewAction.OVERRIDE, final_value=9.0, reason="Re-evaluation"
            ))

        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT decision_revision, input_revision FROM feedback_events WHERE tenant_id = %s AND proposal_id = %s ORDER BY decision_revision;",
                    (str(tenant_id), str(f["proposal_id"]))
                )
                rows = cur.fetchall()
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[0], (1, 42))
                self.assertEqual(rows[1], (2, 42))

    # -------------------------------------------------------------------------
    # RUN02B Mandatory Tests - OTHER Taxonomy Invariant
    # -------------------------------------------------------------------------
    def test_other_error_type_requires_comment_db(self):
        """P1-03 Workstream D: Database CHECK constraint chk_feedback_annotations_other_comment enforces note."""
        self._check_env()
        f = self._create_test_fixture()
        tenant_id = f["tenant_id"]

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM feedback_events WHERE tenant_id = %s AND proposal_id = %s;", (str(tenant_id), str(f["proposal_id"])))
                event_id = cur.fetchone()[0]

                # 1. Attempt raw SQL INSERT with error_type = 'OTHER' and NULL reviewer_comment -> must fail
                with self.assertRaises(Exception) as cm:
                    cur.execute("""
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision,
                            annotation_revision, stage, error_type, reviewer_comment,
                            verification_status, actor_id
                        )
                        VALUES (%s, %s, %s, 0, 1, 'SYSTEM', 'OTHER', NULL, 'REVIEWED', %s);
                    """, (str(uuid.uuid4()), str(tenant_id), str(event_id), str(f["instructor_principal"].internal_user_id)))
                self.assertIn("chk_feedback_annotations_other_comment", str(cm.exception))
                conn.rollback()

                # 2. Attempt raw SQL INSERT with error_type = 'OTHER' and whitespace reviewer_comment -> must fail
                with self.assertRaises(Exception) as cm2:
                    cur.execute("""
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision,
                            annotation_revision, stage, error_type, reviewer_comment,
                            verification_status, actor_id
                        )
                        VALUES (%s, %s, %s, 0, 1, 'SYSTEM', 'OTHER', '   ', 'REVIEWED', %s);
                    """, (str(uuid.uuid4()), str(tenant_id), str(event_id), str(f["instructor_principal"].internal_user_id)))
                self.assertIn("chk_feedback_annotations_other_comment", str(cm2.exception))
                conn.rollback()

                # 3. Raw SQL INSERT with error_type = 'OTHER' and valid reviewer_comment -> succeeds
                cur.execute("""
                    INSERT INTO feedback_annotations (
                        id, tenant_id, feedback_event_id, expected_revision,
                        annotation_revision, stage, error_type, reviewer_comment,
                        verification_status, actor_id
                    )
                    VALUES (%s, %s, %s, 0, 1, 'SYSTEM', 'OTHER', 'Observed unlisted error nuance', 'REVIEWED', %s);
                """, (str(uuid.uuid4()), str(tenant_id), str(event_id), str(f["instructor_principal"].internal_user_id)))
                conn.commit()
                cur.execute("SELECT COUNT(*) FROM feedback_annotations WHERE tenant_id = %s AND feedback_event_id = %s;", (str(tenant_id), str(event_id)))
                self.assertEqual(cur.fetchone()[0], 1)

    # -------------------------------------------------------------------------
    # RUN02C Mandatory Tests - Positive input_revision DB Invariant
    # -------------------------------------------------------------------------
    def test_feedback_events_db_rejects_zero_input_revision(self):
        """Workstream D / P1-02: Database CHECK constraint chk_feedback_events_input_revision rejects input_revision = 0."""
        self._check_env()
        f = self._create_test_fixture()
        tenant_id = f["tenant_id"]

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT submission_id, run_id, rubric_revision_id, criterion_id, review_decision_id FROM feedback_events WHERE tenant_id = %s LIMIT 1;", (str(tenant_id),))
                row = cur.fetchone()
                self.assertIsNotNone(row)

                with self.assertRaises(Exception) as cm:
                    cur.execute("""
                        INSERT INTO feedback_events (
                            id, tenant_id, submission_id, run_id, proposal_id,
                            review_decision_id, criterion_id, rubric_revision_id,
                            review_action, ai_value, human_value, ai_confidence,
                            model_revision, prompt_revision, input_revision,
                            proposal_revision, decision_revision, config_hash,
                            created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'ACCEPT', 5.0, 5.0, 0.9, 'm1', 'p1', 0, 1, 99, 'c' || repeat('0', 63), CURRENT_TIMESTAMP);
                    """, (str(uuid.uuid4()), str(tenant_id), str(row[0]), str(row[1]), str(f["proposal_id"]), str(row[4]), str(row[3]), str(row[2])))
                self.assertIn("chk_feedback_events_input_revision", str(cm.exception))
                conn.rollback()

    def test_feedback_events_db_rejects_negative_input_revision(self):
        """Workstream D / P1-02: Database CHECK constraint chk_feedback_events_input_revision rejects input_revision < 0."""
        self._check_env()
        f = self._create_test_fixture()
        tenant_id = f["tenant_id"]

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as conn:
            use_case.execute(conn, SubmitReviewCommand(
                tenant_id=tenant_id, proposal_id=f["proposal_id"], principal=f["instructor_principal"],
                expected_revision=0, action=ReviewAction.ACCEPT
            ))

        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT submission_id, run_id, rubric_revision_id, criterion_id, review_decision_id FROM feedback_events WHERE tenant_id = %s LIMIT 1;", (str(tenant_id),))
                row = cur.fetchone()
                self.assertIsNotNone(row)

                with self.assertRaises(Exception) as cm:
                    cur.execute("""
                        INSERT INTO feedback_events (
                            id, tenant_id, submission_id, run_id, proposal_id,
                            review_decision_id, criterion_id, rubric_revision_id,
                            review_action, ai_value, human_value, ai_confidence,
                            model_revision, prompt_revision, input_revision,
                            proposal_revision, decision_revision, config_hash,
                            created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'ACCEPT', 5.0, 5.0, 0.9, 'm1', 'p1', -1, 1, 99, 'c' || repeat('0', 63), CURRENT_TIMESTAMP);
                    """, (str(uuid.uuid4()), str(tenant_id), str(row[0]), str(row[1]), str(f["proposal_id"]), str(row[4]), str(row[3]), str(row[2])))
                self.assertIn("chk_feedback_events_input_revision", str(cm.exception))
                conn.rollback()


if __name__ == "__main__":
    unittest.main()
