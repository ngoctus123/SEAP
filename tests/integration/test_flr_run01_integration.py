"""
PostgreSQL 16 FLR-RUN01B Lineage and Immutability Integration Tests.
Verifies real database enforcement:
1. Migration 003 upgrade creates all 6 FLR tables with RLS enabled & forced.
2. RLS fail-closed behavior when tenant context is unset (0 rows visible on SELECT).
3. Cross-tenant read and query isolation.
4. Cross-tenant composite foreign-key rejection (SQLSTATE 23503).
5. Concrete rubric lineage: pipeline run bound to RubricRevision (P0-01).
6. Rubric lineage enforcement: proposals cannot mix criteria from different rubrics (P0-02).
7. Relational evidence provenance in score_proposal_evidence (P0-03).
8. Kernel-level append-only immutability for rubrics, criteria, proposals, and decisions (P0-04, P0-05).
9. DB check constraints on review action variants (P1-02).
10. DB check constraints on evidence types (P1-03).
11. Submission lifecycle gating in review use case (P1-04).
12. ReviewProposalUseCase fail-closed on out-of-bounds AI score or corrupt lineage.
13. Concurrency race: exactly 1 winner with exactly 1 decision, 1 audit, 1 outbox event (P1-05).
"""

import concurrent.futures
import json
import os
import sys
import unittest
import urllib.parse
import uuid
from datetime import datetime, timezone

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
from seap.auth.resource_authorizer import ResourceAction
from seap.auth.identity_resolver import IdentityResolver
from seap.auth.authorization_service import SubmissionAuthorizationService
from seap.auth.tenant_context import (
    tenant_transaction_scope,
    set_transaction_tenant_context,
)
from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.application.use_cases.review_proposal import (
    SubmitReviewCommand,
    ReviewProposalUseCase,
)
from seap.domain.enums import ReviewAction
from seap.domain.exceptions import (
    StaleReviewRevisionError,
    CorruptProposalLineageError,
    InvalidSubmissionStateError,
    RubricBoundsError,
    UngroundedProposalError,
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


class TestFLRRun01Integration(unittest.TestCase):
    """
    Integration tests on PostgreSQL 16 verifying FLR-RUN01B Lineage and Immutability Hardening.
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

            cls.test_schema = f"seap_test_flr_{uuid.uuid4().hex[:12]}"
            conn.autocommit = True
            with conn.cursor() as cur:
                setup_phase = "create_extension_pgcrypto"
                cur.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto";')
                setup_phase = "create_schema"
                cur.execute(f'CREATE SCHEMA "{cls.test_schema}";')
                cls._schema_created = True
                setup_phase = "grant_admin_schema"
                cur.execute(f'GRANT ALL ON SCHEMA "{cls.test_schema}" TO CURRENT_USER;')

            # Execute real Alembic migration upgrade to head (003_flr_run01_hitl_foundation)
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

            # Verify migration reached 003_flr_run01_hitl_foundation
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
                    if not row or row[0] not in (
                        "003_flr_run01_hitl_foundation",
                        "004_flr_run02_feedback_ledger",
                        "005_flr_run02b_integrity_fixes",
                        "006_flr_run02c_provenance_hardening",
                        "007_rubric_levels_rules_and_reports",
                    ):
                        raise RuntimeError(
                            f"Alembic migration failed: expected '003_flr_run01_hitl_foundation', '004_flr_run02_feedback_ledger', '005_flr_run02b_integrity_fixes', '006_flr_run02c_provenance_hardening', or '007_rubric_levels_rules_and_reports', got '{row}'"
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

    # -------------------------------------------------------------------------
    # Test 1: Tables Created and RLS Enabled
    # -------------------------------------------------------------------------
    def test_migration_003_tables_and_rls_enabled(self):
        """Verify migration 003 creates all 6 FLR tables with RLS enabled and pipeline_runs column."""
        self._check_env()
        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT table_name FROM information_schema.tables 
                    WHERE table_schema = %s AND table_name IN (
                        'rubric_revisions', 'rubric_criteria', 'evidence', 
                        'score_proposals', 'score_proposal_evidence', 'review_decisions'
                    );
                """, (self.test_schema,))
                tables = {row[0] for row in cur.fetchall()}
                self.assertIn("rubric_revisions", tables)
                self.assertIn("rubric_criteria", tables)
                self.assertIn("evidence", tables)
                self.assertIn("score_proposals", tables)
                self.assertIn("score_proposal_evidence", tables)
                self.assertIn("review_decisions", tables)

                # Column rubric_revision_id on pipeline_runs
                cur.execute("""
                    SELECT column_name FROM information_schema.columns
                    WHERE table_schema = %s AND table_name = 'pipeline_runs' AND column_name = 'rubric_revision_id';
                """, (self.test_schema,))
                col = cur.fetchone()
                self.assertIsNotNone(col, "pipeline_runs must have rubric_revision_id column")

                flr_tables = [
                    'rubric_revisions', 'rubric_criteria', 'evidence',
                    'score_proposals', 'score_proposal_evidence', 'review_decisions'
                ]
                cur.execute("""
                    SELECT relname, relrowsecurity, relforcerowsecurity 
                    FROM pg_class c 
                    JOIN pg_namespace n ON n.oid = c.relnamespace 
                    WHERE n.nspname = %s AND c.relname = ANY(%s);
                """, (self.test_schema, flr_tables))
                rls_map = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
                for tbl in flr_tables:
                    enabled, forced = rls_map.get(tbl, (False, False))
                    self.assertTrue(enabled, f"RLS must be enabled on table {tbl}")
                    self.assertTrue(forced, f"FORCE RLS must be enabled on table {tbl}")

    # -------------------------------------------------------------------------
    # Test 2: RLS Fail-Closed When Context is Unset
    # -------------------------------------------------------------------------
    def test_rls_fail_closed_when_tenant_context_unset(self):
        """When tenant context is unset, queries from seap_app_user must return 0 rows (fail closed)."""
        self._check_env()
        tenant_id = uuid.uuid4()
        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant FailClosed');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'KEY_FC', 1, 'FC Rubric', %s);
                """, (str(uuid.uuid4()), str(tenant_id), "f" * 64))

        with self._get_app_conn() as app_conn:
            with app_conn.cursor() as cur:
                for tbl in [
                    'rubric_revisions', 'rubric_criteria', 'evidence',
                    'score_proposals', 'score_proposal_evidence', 'review_decisions'
                ]:
                    cur.execute(f"SELECT COUNT(*) FROM {tbl};")
                    count = cur.fetchone()[0]
                    self.assertEqual(count, 0, f"Table {tbl} must return 0 rows when tenant context is unset")

    # -------------------------------------------------------------------------
    # Test 3: Cross-Tenant Isolation Across FLR Tables
    # -------------------------------------------------------------------------
    def test_cross_tenant_isolation_on_flr_tables(self):
        """Setting tenant context permits viewing own tenant data and isolates cross-tenant data."""
        self._check_env()
        tenant_a = uuid.uuid4()
        tenant_b = uuid.uuid4()
        rubric_a_id = uuid.uuid4()
        rubric_b_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant A'), (%s, 'Tenant B');", (str(tenant_a), str(tenant_b)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'KEY_A', 1, 'Rubric A', %s),
                           (%s, %s, 'KEY_B', 1, 'Rubric B', %s);
                """, (str(rubric_a_id), str(tenant_a), "a" * 64, str(rubric_b_id), str(tenant_b), "b" * 64))

        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    cur.execute("SELECT id FROM rubric_revisions;")
                    rows = cur.fetchall()
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(str(rows[0][0]), str(rubric_a_id))

        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, tenant_b):
                with app_conn.cursor() as cur:
                    cur.execute("SELECT id FROM rubric_revisions;")
                    rows = cur.fetchall()
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(str(rows[0][0]), str(rubric_b_id))

    # -------------------------------------------------------------------------
    # Test 4: Cross-Tenant Foreign Key Rejection (P1-05 Empirical Proof)
    # -------------------------------------------------------------------------
    def test_cross_tenant_fk_rejection(self):
        """Attempting to insert a child row with a foreign key from another tenant fails with SQLSTATE 23503."""
        self._check_env()
        tenant_a = uuid.uuid4()
        tenant_b = uuid.uuid4()
        rubric_a = uuid.uuid4()
        rubric_b = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'FK Tenant A'), (%s, 'FK Tenant B');", (str(tenant_a), str(tenant_b)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RA', 1, 'Rubric A', %s),
                           (%s, %s, 'RB', 1, 'Rubric B', %s);
                """, (str(rubric_a), str(tenant_a), "1" * 64, str(rubric_b), str(tenant_b), "2" * 64))

                # Attempt to insert rubric_criteria in Tenant A referencing Rubric B in Tenant B
                with self.assertRaises(psycopg2.errors.ForeignKeyViolation) as cm:
                    cur.execute("""
                        INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                        VALUES (%s, %s, %s, 'CRIT_X', 'Cross Tenant Criterion');
                    """, (str(uuid.uuid4()), str(tenant_a), str(rubric_b)))
                self.assertEqual(cm.exception.pgcode, "23503")

    # -------------------------------------------------------------------------
    # Test 5: Rubric Lineage Invariants (P0-01, P0-02)
    # -------------------------------------------------------------------------
    def test_rubric_lineage_wrong_rubric_revision_for_run_rejected(self):
        """A proposal cannot link to a pipeline run that was evaluated against a different rubric revision."""
        self._check_env()
        tenant_id = uuid.uuid4()
        rubric_1 = uuid.uuid4()
        rubric_2 = uuid.uuid4()
        submission_id = uuid.uuid4()
        run_id = uuid.uuid4()
        criterion_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Lineage Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'R_KEY', 1, 'Rev 1', %s),
                           (%s, %s, 'R_KEY', 2, 'Rev 2', %s);
                """, (str(rubric_1), str(tenant_id), "1" * 64, str(rubric_2), str(tenant_id), "2" * 64))

                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'STU01', 'iss', 'READY_FOR_REVIEW');
                """, (str(submission_id), str(tenant_id)))

                # Run is bound to rubric_1
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(submission_id), "c" * 64, str(rubric_1)))

                # Criterion belongs to rubric_2
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                    VALUES (%s, %s, %s, 'CRIT_1', 'Crit 1');
                """, (str(criterion_id), str(tenant_id), str(rubric_2)))

                # Proposal claims run_id (rubric 1) but specifies rubric_2 -> FK violation on pipeline_runs
                with self.assertRaises(psycopg2.errors.ForeignKeyViolation) as cm:
                    cur.execute("""
                        INSERT INTO score_proposals (
                            id, tenant_id, run_id, criterion_id, rubric_revision_id,
                            proposed_value, model_revision
                        )
                        VALUES (%s, %s, %s, %s, %s, 8.0, 'model-v1');
                    """, (str(uuid.uuid4()), str(tenant_id), str(run_id), str(criterion_id), str(rubric_2)))
                self.assertEqual(cm.exception.pgcode, "23503")

    def test_rubric_lineage_wrong_criterion_rubric_revision_rejected(self):
        """A proposal cannot link to a criterion that belongs to a different rubric revision than the proposal."""
        self._check_env()
        tenant_id = uuid.uuid4()
        rubric_1 = uuid.uuid4()
        rubric_2 = uuid.uuid4()
        submission_id = uuid.uuid4()
        run_id = uuid.uuid4()
        criterion_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Lineage Tenant 2');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'R_KEY', 1, 'Rev 1', %s),
                           (%s, %s, 'R_KEY', 2, 'Rev 2', %s);
                """, (str(rubric_1), str(tenant_id), "1" * 64, str(rubric_2), str(tenant_id), "2" * 64))

                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'STU01', 'iss', 'READY_FOR_REVIEW');
                """, (str(submission_id), str(tenant_id)))

                # Run is bound to rubric_1
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(submission_id), "c" * 64, str(rubric_1)))

                # Criterion belongs to rubric_2
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                    VALUES (%s, %s, %s, 'CRIT_1', 'Crit 1');
                """, (str(criterion_id), str(tenant_id), str(rubric_2)))

                # Proposal claims rubric_1 (matches run) but criterion belongs to rubric_2 -> FK violation on rubric_criteria
                with self.assertRaises(psycopg2.errors.ForeignKeyViolation) as cm:
                    cur.execute("""
                        INSERT INTO score_proposals (
                            id, tenant_id, run_id, criterion_id, rubric_revision_id,
                            proposed_value, model_revision
                        )
                        VALUES (%s, %s, %s, %s, %s, 8.0, 'model-v1');
                    """, (str(uuid.uuid4()), str(tenant_id), str(run_id), str(criterion_id), str(rubric_1)))
                self.assertEqual(cm.exception.pgcode, "23503")

    # -------------------------------------------------------------------------
    # Test 6: Evidence Provenance & Association Table (P0-03 Relational Integrity)
    # -------------------------------------------------------------------------
    def test_evidence_provenance_relational_integrity(self):
        """
        score_proposal_evidence guarantees that proposals only link to evidence
        matching the exact tenant, run, criterion, and rubric revision.
        """
        self._check_env()
        tenant_a = uuid.uuid4()
        tenant_b = uuid.uuid4()
        rubric_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_1 = uuid.uuid4()
        run_2 = uuid.uuid4()
        crit_1 = uuid.uuid4()
        crit_2 = uuid.uuid4()
        prop_1 = uuid.uuid4()

        ev_valid = uuid.uuid4()
        ev_wrong_run = uuid.uuid4()
        ev_wrong_crit = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            admin_conn.autocommit = True
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Prov A'), (%s, 'Prov B');", (str(tenant_a), str(tenant_b)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB', 1, 'Rubric', %s),
                           (%s, %s, 'RUB', 1, 'Rubric B', %s);
                """, (str(rubric_id), str(tenant_a), "a" * 64, str(uuid.uuid4()), str(tenant_b), "b" * 64))

                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S1', 'iss', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_a)))

                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s),
                           (%s, %s, %s, %s, %s);
                """, (str(run_1), str(tenant_a), str(sub_id), "1" * 64, str(rubric_id),
                      str(run_2), str(tenant_a), str(sub_id), "2" * 64, str(rubric_id)))

                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                    VALUES (%s, %s, %s, 'C1', 'Crit 1'),
                           (%s, %s, %s, 'C2', 'Crit 2');
                """, (str(crit_1), str(tenant_a), str(rubric_id), str(crit_2), str(tenant_a), str(rubric_id)))

                # Proposal for run_1, crit_1, rubric_id
                cur.execute("""
                    INSERT INTO score_proposals (id, tenant_id, run_id, criterion_id, rubric_revision_id, proposed_value, model_revision)
                    VALUES (%s, %s, %s, %s, %s, 7.0, 'm1');
                """, (str(prop_1), str(tenant_a), str(run_1), str(crit_1), str(rubric_id)))

                # Evidence 1: Valid matching evidence
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_valid), str(tenant_a), str(run_1), str(crit_1), str(rubric_id)))

                # Evidence 2: Wrong run
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_wrong_run), str(tenant_a), str(run_2), str(crit_1), str(rubric_id)))

                # Evidence 3: Wrong criterion
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_wrong_crit), str(tenant_a), str(run_1), str(crit_2), str(rubric_id)))
            admin_conn.commit()

            # 1. Non-existent evidence association rejected (SQLSTATE 23503)
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.ForeignKeyViolation) as cm:
                    cur.execute("""
                        INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                        VALUES (%s, %s, %s, %s, %s, %s);
                    """, (str(tenant_a), str(prop_1), str(uuid.uuid4()), str(run_1), str(crit_1), str(rubric_id)))
                self.assertEqual(cm.exception.pgcode, "23503")
            admin_conn.rollback()

            # 2. Wrong run evidence association rejected (SQLSTATE 23503)
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.ForeignKeyViolation) as cm:
                    cur.execute("""
                        INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                        VALUES (%s, %s, %s, %s, %s, %s);
                    """, (str(tenant_a), str(prop_1), str(ev_wrong_run), str(run_1), str(crit_1), str(rubric_id)))
                self.assertEqual(cm.exception.pgcode, "23503")
            admin_conn.rollback()

            # 3. Wrong criterion evidence association rejected (SQLSTATE 23503)
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.ForeignKeyViolation) as cm:
                    cur.execute("""
                        INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                        VALUES (%s, %s, %s, %s, %s, %s);
                    """, (str(tenant_a), str(prop_1), str(ev_wrong_crit), str(run_1), str(crit_1), str(rubric_id)))
                self.assertEqual(cm.exception.pgcode, "23503")
            admin_conn.rollback()

            # 4. Valid association succeeds
            with admin_conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_a), str(prop_1), str(ev_valid), str(run_1), str(crit_1), str(rubric_id)))
            admin_conn.commit()

    # -------------------------------------------------------------------------
    # Test 7: Kernel-Level Immutability Under seap_app_user (P0-04, P0-05)
    # -------------------------------------------------------------------------
    def test_kernel_immutability_app_user_cannot_mutate_published_tables(self):
        """
        Verify that seap_app_user has strictly SELECT and INSERT permissions.
        UPDATE and DELETE attempts on rubric_revisions, rubric_criteria, evidence,
        score_proposals, score_proposal_evidence, and review_decisions fail with SQLSTATE 42501.
        """
        self._check_env()
        tables_to_test = [
            "rubric_revisions",
            "rubric_criteria",
            "evidence",
            "score_proposals",
            "score_proposal_evidence",
            "review_decisions",
        ]
        for tbl in tables_to_test:
            with self._get_app_conn() as app_conn:
                with app_conn.cursor() as cur:
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege, msg=f"UPDATE on {tbl} must fail") as cm:
                        cur.execute(f"UPDATE {tbl} SET tenant_id = gen_random_uuid() WHERE tenant_id = gen_random_uuid();")
                    self.assertEqual(cm.exception.pgcode, "42501")

            with self._get_app_conn() as app_conn:
                with app_conn.cursor() as cur:
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege, msg=f"DELETE on {tbl} must fail") as cm:
                        cur.execute(f"DELETE FROM {tbl} WHERE tenant_id = gen_random_uuid();")
                    self.assertEqual(cm.exception.pgcode, "42501")

    # -------------------------------------------------------------------------
    # Test 8: DB Check Constraints on Review Decisions (P1-02)
    # -------------------------------------------------------------------------
    def test_db_check_constraints_on_review_actions(self):
        """Database CHECK constraints prevent invalid review action payloads at row level."""
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        prop_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Check Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'u@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'R', 1, 'R', %s);
                """, (str(rubric_id), str(tenant_id), "c" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                    VALUES (%s, %s, %s, 'C', 'C');
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S', 'i', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "h" * 64, str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposals (id, tenant_id, run_id, criterion_id, rubric_revision_id, proposed_value, model_revision)
                    VALUES (%s, %s, %s, %s, %s, 7.0, 'm');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
            admin_conn.commit()

            # 1. REJECT with final_value -> rejected (SQLSTATE 23514)
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute("""
                        INSERT INTO review_decisions (id, tenant_id, proposal_id, reviewer_id, expected_revision, decision_revision, action, reason, final_value)
                        VALUES (%s, %s, %s, %s, 0, 1, 'REJECT', 'Reason', 5.0);
                    """, (str(uuid.uuid4()), str(tenant_id), str(prop_id), str(user_id)))
                self.assertEqual(cm.exception.pgcode, "23514")
            admin_conn.rollback()

            # 2. OVERRIDE with NULL final_value -> rejected (SQLSTATE 23514)
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute("""
                        INSERT INTO review_decisions (id, tenant_id, proposal_id, reviewer_id, expected_revision, decision_revision, action, reason, final_value)
                        VALUES (%s, %s, %s, %s, 0, 1, 'OVERRIDE', 'Reason', NULL);
                    """, (str(uuid.uuid4()), str(tenant_id), str(prop_id), str(user_id)))
                self.assertEqual(cm.exception.pgcode, "23514")
            admin_conn.rollback()

            # 3. Negative expected_revision -> rejected (SQLSTATE 23514)
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute("""
                        INSERT INTO review_decisions (id, tenant_id, proposal_id, reviewer_id, expected_revision, decision_revision, action, reason, final_value)
                        VALUES (%s, %s, %s, %s, -1, 0, 'ACCEPT', 'OK', 7.0);
                    """, (str(uuid.uuid4()), str(tenant_id), str(prop_id), str(user_id)))
                self.assertEqual(cm.exception.pgcode, "23514")
            admin_conn.rollback()

    # -------------------------------------------------------------------------
    # Test 9: DB Check Constraints on Evidence Types (P1-03)
    # -------------------------------------------------------------------------
    def test_db_check_constraints_on_evidence_types(self):
        """Database CHECK constraints enforce anchor requirements on SPAN_DIRECT and ABSENCE_OBSERVED."""
        self._check_env()
        tenant_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'EvCheck Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'R', 1, 'R', %s);
                """, (str(rubric_id), str(tenant_id), "e" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                    VALUES (%s, %s, %s, 'C', 'C');
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S', 'i', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "e" * 64, str(rubric_id)))
            admin_conn.commit()

            # 1. SPAN_DIRECT with no words and no audio span -> rejected
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute("""
                        INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, evidence_type, word_ids, audio_start_ms, audio_end_ms)
                        VALUES (%s, %s, %s, %s, %s, 'SPAN_DIRECT', '[]'::jsonb, NULL, NULL);
                    """, (str(uuid.uuid4()), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                self.assertEqual(cm.exception.pgcode, "23514")
            admin_conn.rollback()

            # 2. ABSENCE_OBSERVED with fabricated audio span -> rejected
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute("""
                        INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, evidence_type, audio_start_ms, audio_end_ms, coverage_scope)
                        VALUES (%s, %s, %s, %s, %s, 'ABSENCE_OBSERVED', 100, 500, 'Scope description');
                    """, (str(uuid.uuid4()), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                self.assertEqual(cm.exception.pgcode, "23514")
            admin_conn.rollback()

            # 3. ABSENCE_OBSERVED without coverage_scope -> rejected
            with admin_conn.cursor() as cur:
                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute("""
                        INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, evidence_type, audio_start_ms, audio_end_ms, coverage_scope)
                        VALUES (%s, %s, %s, %s, %s, 'ABSENCE_OBSERVED', NULL, NULL, NULL);
                    """, (str(uuid.uuid4()), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                self.assertEqual(cm.exception.pgcode, "23514")
            admin_conn.rollback()

    # -------------------------------------------------------------------------
    # Test 10: AI Proposed Score Bounds Validation (P0-02)
    # -------------------------------------------------------------------------
    def test_ai_proposed_score_bounds_validation_during_review(self):
        """Review fails closed when AI proposal score is out of bounds, preventing invalid acceptance."""
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        prop_id = uuid.uuid4()
        ev_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Bounds Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'b@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'REV_BOUNDS');
                """, (str(tenant_id), str(user_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S', 'i', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(sub_id), str(user_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'R', 1, 'R', %s);
                """, (str(rubric_id), str(tenant_id), "b" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'C', 'C', 0.0, 10.0);
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "b" * 64, str(rubric_id)))
                # Proposal with 15.0 (exceeds max_value 10.0)
                cur.execute("""
                    INSERT INTO score_proposals (id, tenant_id, run_id, criterion_id, rubric_revision_id, proposed_value, model_revision)
                    VALUES (%s, %s, %s, %s, %s, 15.0, 'm');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(prop_id), str(ev_id), str(run_id), str(crit_id), str(rubric_id)))

        principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="REV_BOUNDS",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=user_id,
        )

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_id,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            with self.assertRaises(RubricBoundsError):
                use_case.execute(app_conn, cmd)

        # Confirm zero decision rows written
        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM review_decisions WHERE proposal_id = %s;", (str(prop_id),))
                self.assertEqual(cur.fetchone()[0], 0)

    # -------------------------------------------------------------------------
    # Test 11: Submission Lifecycle Gating (P1-04)
    # -------------------------------------------------------------------------
    def test_submission_lifecycle_enforcement_in_use_case(self):
        """ReviewProposalUseCase only permits reviewing submissions in READY_FOR_REVIEW or IN_REVIEW."""
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        sub_proc = uuid.uuid4()
        sub_ready = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        run_proc = uuid.uuid4()
        run_ready = uuid.uuid4()
        prop_proc = uuid.uuid4()
        prop_ready = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Life Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'life@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'REV_LIFE');
                """, (str(tenant_id), str(user_id)))

                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'R', 1, 'R', %s);
                """, (str(rubric_id), str(tenant_id), "l" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                    VALUES (%s, %s, %s, 'C', 'C');
                """, (str(crit_id), str(tenant_id), str(rubric_id)))

                # Submissions
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S1', 'i', 'PROCESSING'),
                           (%s, %s, 'S2', 'i', 'READY_FOR_REVIEW');
                """, (str(sub_proc), str(tenant_id), str(sub_ready), str(tenant_id)))

                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s), (%s, %s, %s);
                """, (str(tenant_id), str(sub_proc), str(user_id), str(tenant_id), str(sub_ready), str(user_id)))

                # Runs
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s), (%s, %s, %s, %s, %s);
                """, (str(run_proc), str(tenant_id), str(sub_proc), "1" * 64, str(rubric_id),
                      str(run_ready), str(tenant_id), str(sub_ready), "2" * 64, str(rubric_id)))

                # Proposals
                cur.execute("""
                    INSERT INTO score_proposals (id, tenant_id, run_id, criterion_id, rubric_revision_id, proposed_value, model_revision)
                    VALUES (%s, %s, %s, %s, %s, 7.0, 'm'),
                           (%s, %s, %s, %s, %s, 8.0, 'm');
                """, (str(prop_proc), str(tenant_id), str(run_proc), str(crit_id), str(rubric_id),
                      str(prop_ready), str(tenant_id), str(run_ready), str(crit_id), str(rubric_id)))

                ev_proc = uuid.uuid4()
                ev_ready = uuid.uuid4()
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500),
                           (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_proc), str(tenant_id), str(run_proc), str(crit_id), str(rubric_id),
                      str(ev_ready), str(tenant_id), str(run_ready), str(crit_id), str(rubric_id)))

                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s),
                           (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(prop_proc), str(ev_proc), str(run_proc), str(crit_id), str(rubric_id),
                      str(tenant_id), str(prop_ready), str(ev_ready), str(run_ready), str(crit_id), str(rubric_id)))

        principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="REV_LIFE",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=user_id,
        )
        use_case = ReviewProposalUseCase()

        # 1. Proposal for PROCESSING submission must be rejected
        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_proc,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            with self.assertRaises(InvalidSubmissionStateError):
                use_case.execute(app_conn, cmd)

        # 2. Proposal for READY_FOR_REVIEW submission succeeds
        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_ready,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            decision = use_case.execute(app_conn, cmd)
            self.assertEqual(decision.action, ReviewAction.ACCEPT)
            self.assertEqual(decision.final_value, 8.0)

    # -------------------------------------------------------------------------
    # Test 12: End-to-End Review Proposal Use Case & Authorization Boundary
    # -------------------------------------------------------------------------
    def test_review_proposal_use_case_and_authorization(self):
        """Verify instructor assignment authorization, decision persistence, audit and outbox emission."""
        self._check_env()
        tenant_id = uuid.uuid4()
        submission_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        criterion_id = uuid.uuid4()
        proposal_id = uuid.uuid4()

        assigned_user_id = uuid.uuid4()
        unassigned_user_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Test University');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'assigned@seap.edu', 'INSTRUCTOR', true),
                           (%s, %s, 'unassigned@seap.edu', 'INSTRUCTOR', true);
                """, (str(assigned_user_id), str(tenant_id), str(unassigned_user_id), str(tenant_id)))

                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'INS_ASSIGNED'),
                           (%s, %s, 'https://auth.seap.edu', 'INS_UNASSIGNED');
                """, (str(tenant_id), str(assigned_user_id), str(tenant_id), str(unassigned_user_id)))

                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV001', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(submission_id), str(tenant_id)))

                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(submission_id), str(assigned_user_id)))

                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUBRIC_01', 1, 'General Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "r" * 64))

                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_01', 'Fluency', 0.0, 10.0);
                """, (str(criterion_id), str(tenant_id), str(rubric_id)))

                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(submission_id), "c" * 64, str(rubric_id)))

                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, rationale, confidence, model_revision, proposal_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 7.0, 'Good pacing', 0.88, 'whisper-v3', 1);
                """, (str(proposal_id), str(tenant_id), str(run_id), str(criterion_id), str(rubric_id)))

                ev_id = uuid.uuid4()
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_id), str(tenant_id), str(run_id), str(criterion_id), str(rubric_id)))

                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(proposal_id), str(ev_id), str(run_id), str(criterion_id), str(rubric_id)))

        assigned_principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="INS_ASSIGNED",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=assigned_user_id,
        )

        unassigned_principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="INS_UNASSIGNED",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=unassigned_user_id,
        )

        use_case = ReviewProposalUseCase()

        # 1. Unassigned instructor is rejected
        with self._get_app_conn() as app_conn:
            unassigned_cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=proposal_id,
                principal=unassigned_principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            with self.assertRaises(PermissionDeniedError):
                use_case.execute(app_conn, unassigned_cmd)

        # 2. Assigned instructor succeeds
        with self._get_app_conn() as app_conn:
            assigned_cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=proposal_id,
                principal=assigned_principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
                reason="Concur with proposal",
            )
            decision = use_case.execute(app_conn, assigned_cmd)
            self.assertEqual(decision.action, ReviewAction.ACCEPT)
            self.assertEqual(decision.decision_revision, 1)
            self.assertEqual(decision.final_value, 7.0)

        # 3. Verify database persistence of decision, audit, outbox
        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT action, final_value, decision_revision FROM review_decisions WHERE id = %s;", (decision.id,))
                d_row = cur.fetchone()
                self.assertIsNotNone(d_row)
                self.assertEqual(d_row[0], "ACCEPT")
                self.assertEqual(float(d_row[1]), 7.0)

                cur.execute("SELECT action, actor_id, resource_id, previous_revision, new_revision FROM audit_events WHERE resource_id = %s;", (str(proposal_id),))
                a_row = cur.fetchone()
                self.assertIsNotNone(a_row)
                self.assertEqual(a_row[0], "REVIEW_DECISION_ACCEPT")

                cur.execute("SELECT aggregate_type, aggregate_id FROM outbox_events WHERE aggregate_id = %s;", (decision.id,))
                o_row = cur.fetchone()
                self.assertIsNotNone(o_row)
                self.assertEqual(o_row[0], "ReviewDecision")

    # -------------------------------------------------------------------------
    # Test 13: Historical AI ScoreProposal Immutability After Override
    # -------------------------------------------------------------------------
    def test_historical_proposal_unchanged_after_human_override(self):
        """An OVERRIDE decision never modifies the original score_proposals row."""
        self._check_env()
        tenant_id = uuid.uuid4()
        submission_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        criterion_id = uuid.uuid4()
        proposal_id = uuid.uuid4()
        reviewer_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant Immutability');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'rev@seap.edu', 'INSTRUCTOR', true);
                """, (str(reviewer_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'REV_IMM');
                """, (str(tenant_id), str(reviewer_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV002', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(submission_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(submission_id), str(reviewer_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUBRIC_IMM', 1, 'Imm Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "i" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_IMM', 'Vocabulary', 0.0, 10.0);
                """, (str(criterion_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(submission_id), "m" * 64, str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, rationale, confidence, model_revision, proposal_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 5.0, 'Baseline AI vocabulary rationale', 0.75, 'whisper-v3', 1);
                """, (str(proposal_id), str(tenant_id), str(run_id), str(criterion_id), str(rubric_id)))

                ev_id = uuid.uuid4()
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_id), str(tenant_id), str(run_id), str(criterion_id), str(rubric_id)))

                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(proposal_id), str(ev_id), str(run_id), str(criterion_id), str(rubric_id)))

        reviewer_principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="REV_IMM",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=reviewer_id,
        )

        use_case = ReviewProposalUseCase()
        with self._get_app_conn() as app_conn:
            override_cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=proposal_id,
                principal=reviewer_principal,
                expected_revision=0,
                action=ReviewAction.OVERRIDE,
                reason="Candidate used advanced academic discourse markers.",
                final_value=9.0,
            )
            decision = use_case.execute(app_conn, override_cmd)
            self.assertEqual(decision.action, ReviewAction.OVERRIDE)
            self.assertEqual(decision.final_value, 9.0)

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT proposed_value, rationale FROM score_proposals WHERE id = %s;", (str(proposal_id),))
                prop_row = cur.fetchone()
                self.assertEqual(float(prop_row[0]), 5.0, "Original AI proposed_value MUST NOT be mutated")
                self.assertEqual(prop_row[1], "Baseline AI vocabulary rationale")

    # -------------------------------------------------------------------------
    # Test 14: Concurrent Review Race Condition (Real PostgreSQL Concurrency, P1-05)
    # -------------------------------------------------------------------------
    def test_concurrent_review_submission_race_condition(self):
        """
        Concurrency Invariant:
        Multiple reviewers submitting against expected_revision = 0.
        Exactly one commit succeeds, others fail cleanly with StaleReviewRevisionError.
        Asserts exactly 1 review_decision, 1 audit_event, and 1 outbox_event (P1-05).
        """
        self._check_env()
        tenant_id = uuid.uuid4()
        submission_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        criterion_id = uuid.uuid4()
        proposal_id = uuid.uuid4()

        reviewer_1_id = uuid.uuid4()
        reviewer_2_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Race Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'r1@seap.edu', 'INSTRUCTOR', true),
                           (%s, %s, 'r2@seap.edu', 'INSTRUCTOR', true);
                """, (str(reviewer_1_id), str(tenant_id), str(reviewer_2_id), str(tenant_id)))

                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'RACE_REV_1'),
                           (%s, %s, 'https://auth.seap.edu', 'RACE_REV_2');
                """, (str(tenant_id), str(reviewer_1_id), str(tenant_id), str(reviewer_2_id)))

                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV003', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(submission_id), str(tenant_id)))

                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s), (%s, %s, %s);
                """, (str(tenant_id), str(submission_id), str(reviewer_1_id), str(tenant_id), str(submission_id), str(reviewer_2_id)))

                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUBRIC_RACE', 1, 'Race Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "w" * 64))

                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_RACE', 'Race Criterion', 0.0, 10.0);
                """, (str(criterion_id), str(tenant_id), str(rubric_id)))

                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(submission_id), "k" * 64, str(rubric_id)))

                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, rationale, confidence, model_revision, proposal_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 6.0, 'AI baseline', 0.80, 'whisper-v3', 1);
                """, (str(proposal_id), str(tenant_id), str(run_id), str(criterion_id), str(rubric_id)))

                ev_id = uuid.uuid4()
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_id), str(tenant_id), str(run_id), str(criterion_id), str(rubric_id)))

                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(proposal_id), str(ev_id), str(run_id), str(criterion_id), str(rubric_id)))

        p1 = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="RACE_REV_1",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=reviewer_1_id,
        )

        p2 = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="RACE_REV_2",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=reviewer_2_id,
        )

        cmd1 = SubmitReviewCommand(
            tenant_id=tenant_id,
            proposal_id=proposal_id,
            principal=p1,
            expected_revision=0,
            action=ReviewAction.ACCEPT,
            reason="Reviewer 1 agrees",
        )

        cmd2 = SubmitReviewCommand(
            tenant_id=tenant_id,
            proposal_id=proposal_id,
            principal=p2,
            expected_revision=0,
            action=ReviewAction.OVERRIDE,
            reason="Reviewer 2 overrides",
            final_value=8.5,
        )

        results = []
        errors = []

        def submit_worker(cmd):
            conn = self._get_app_conn()
            try:
                uc = ReviewProposalUseCase()
                res = uc.execute(conn, cmd)
                return ("OK", res)
            except Exception as exc:
                return ("ERR", exc)
            finally:
                conn.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(submit_worker, cmd1)
            f2 = executor.submit(submit_worker, cmd2)
            out1 = f1.result()
            out2 = f2.result()

        for status, val in [out1, out2]:
            if status == "OK":
                results.append(val)
            else:
                errors.append(val)

        self.assertEqual(len(results), 1, f"Expected exactly 1 winner, got {len(results)}")
        self.assertEqual(len(errors), 1, f"Expected exactly 1 loser, got {len(errors)}")
        self.assertIsInstance(errors[0], StaleReviewRevisionError)

        winning_decision = results[0]

        # Assert exactly 1 decision, exactly 1 audit event, and exactly 1 outbox event (P1-05)
        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM review_decisions WHERE proposal_id = %s;", (str(proposal_id),))
                self.assertEqual(cur.fetchone()[0], 1, "Exactly 1 review decision must be persisted")

                cur.execute("SELECT COUNT(*) FROM audit_events WHERE resource_id = %s;", (str(proposal_id),))
                self.assertEqual(cur.fetchone()[0], 1, "Exactly 1 audit event must be persisted")

                cur.execute("SELECT COUNT(*) FROM outbox_events WHERE aggregate_id = %s;", (winning_decision.id,))
                self.assertEqual(cur.fetchone()[0], 1, "Exactly 1 outbox event must be persisted for winning decision")

    # -------------------------------------------------------------------------
    # Test 16: Authoritative Association Bypass Rejected (Workstream A & B, P0-01)
    # -------------------------------------------------------------------------
    def test_authoritative_association_bypass_rejected(self):
        """
        Valid evidence E1 exists, proposal JSON claims [E1], but NO score_proposal_evidence row.
        Scored proposal review must fail closed with UngroundedProposalError.
        Asserts 0 review_decisions, 0 audit_events, 0 outbox_events.
        """
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        prop_id = uuid.uuid4()
        ev_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Bypass Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'byp@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'BYP_USER');
                """, (str(tenant_id), str(user_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_BYP', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(sub_id), str(user_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_BYP', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "b" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_BYP', 'Crit', 0.0, 10.0);
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "h" * 64, str(rubric_id)))
                # Evidence exists in database and matches lineage
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                # Proposal JSON claims [ev_id], but NO row inserted into score_proposal_evidence
                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, evidence_ids, model_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 7.0, %s, 'm');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id), json.dumps([str(ev_id)])))

        principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="BYP_USER",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=user_id,
        )
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_id,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            with self.assertRaises(UngroundedProposalError):
                use_case.execute(app_conn, cmd)

        # Verify 0 decisions, 0 audit events, 0 outbox events
        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM review_decisions WHERE proposal_id = %s;", (str(prop_id),))
                self.assertEqual(cur.fetchone()[0], 0)
                cur.execute("SELECT COUNT(*) FROM audit_events WHERE resource_id = %s;", (str(prop_id),))
                self.assertEqual(cur.fetchone()[0], 0)
                cur.execute("SELECT COUNT(*) FROM outbox_events WHERE aggregate_id = %s;", (str(prop_id),))
                self.assertEqual(cur.fetchone()[0], 0)

    # -------------------------------------------------------------------------
    # Test 17: JSON Disagreement Uses Authoritative Relation (Workstream A & E)
    # -------------------------------------------------------------------------
    def test_json_disagreement_uses_authoritative_relation(self):
        """
        JSON column says [E1], but score_proposal_evidence links [E2].
        Review path uses authoritative relation [E2] and succeeds.
        """
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        prop_id = uuid.uuid4()
        ev_dummy = uuid.uuid4()
        ev_real = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'JSON Disagree Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'jd@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'JD_USER');
                """, (str(tenant_id), str(user_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_JD', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(sub_id), str(user_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_JD', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "d" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_JD', 'Crit', 0.0, 10.0);
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "h" * 64, str(rubric_id)))
                # Real valid evidence E2
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_real), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                # Proposal JSON claims [ev_dummy]
                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, evidence_ids, model_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 8.0, %s, 'm');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id), json.dumps([str(ev_dummy)])))
                # But authoritative relational table links proposal -> ev_real
                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(prop_id), str(ev_real), str(run_id), str(crit_id), str(rubric_id)))

        principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="JD_USER",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=user_id,
        )
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_id,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            decision = use_case.execute(app_conn, cmd)
            self.assertEqual(decision.action, ReviewAction.ACCEPT)
            self.assertEqual(decision.final_value, 8.0)

    # -------------------------------------------------------------------------
    # Test 18: Scored Proposal with Zero Evidence Rejected (Workstream B)
    # -------------------------------------------------------------------------
    def test_no_evidence_scored_proposal_rejected(self):
        """proposed_value = 7.0 and 0 authoritative evidence links -> rejected with UngroundedProposalError."""
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        prop_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Zero Ev Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'ze@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'ZE_USER');
                """, (str(tenant_id), str(user_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_ZE', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(sub_id), str(user_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_ZE', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "z" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_ZE', 'Crit', 0.0, 10.0);
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "h" * 64, str(rubric_id)))
                # Proposal with 7.0 score and no evidence rows at all
                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, model_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 7.0, 'm');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))

        principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="ZE_USER",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=user_id,
        )
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_id,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            with self.assertRaises(UngroundedProposalError):
                use_case.execute(app_conn, cmd)

    # -------------------------------------------------------------------------
    # Test 19: Abstention Accepted Without Evidence (Workstream B & P1-03)
    # -------------------------------------------------------------------------
    def test_abstention_accepted_without_evidence(self):
        """proposed_value = NULL (abstained) and 0 evidence links -> review path accepts abstention."""
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        prop_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Abstain Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'abs@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'ABS_USER');
                """, (str(tenant_id), str(user_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_ABS', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(sub_id), str(user_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_ABS', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "a" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_ABS', 'Crit', 0.0, 10.0);
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "h" * 64, str(rubric_id)))
                # Proposal with NULL proposed_value (abstained) and no evidence
                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, model_revision, status
                    )
                    VALUES (%s, %s, %s, %s, %s, NULL, 'm', 'ABSTAINED');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))

        principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="ABS_USER",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=user_id,
        )
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_id,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.REJECT,
                reason="Confirmed abstention: no speech detected for criterion.",
            )
            decision = use_case.execute(app_conn, cmd)
            self.assertEqual(decision.action, ReviewAction.REJECT)
            self.assertIsNone(decision.final_value)

    # -------------------------------------------------------------------------
    # Test 20: Stale Evidence Blocks Review (Workstream C, P0-03)
    # -------------------------------------------------------------------------
    def test_stale_evidence_blocks_review(self):
        """Proposal linking to evidence with status = STALE must fail closed with 0 writes."""
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        prop_id = uuid.uuid4()
        ev_stale = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Stale Ev Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'stale@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'STALE_USER');
                """, (str(tenant_id), str(user_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_STALE', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(sub_id), str(user_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_STALE', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "s" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_STALE', 'Crit', 0.0, 10.0);
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "h" * 64, str(rubric_id)))
                # Evidence with STALE status
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms, status)
                    VALUES (%s, %s, %s, %s, %s, 100, 500, 'STALE');
                """, (str(ev_stale), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, model_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 7.0, 'm');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(prop_id), str(ev_stale), str(run_id), str(crit_id), str(rubric_id)))

        principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="STALE_USER",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=user_id,
        )
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_id,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            with self.assertRaises(CorruptProposalLineageError) as cm:
                use_case.execute(app_conn, cmd)
            self.assertIn("STALE", str(cm.exception))

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM review_decisions WHERE proposal_id = %s;", (str(prop_id),))
                self.assertEqual(cur.fetchone()[0], 0)
                cur.execute("SELECT COUNT(*) FROM audit_events WHERE resource_id = %s;", (str(prop_id),))
                self.assertEqual(cur.fetchone()[0], 0)
                cur.execute("SELECT COUNT(*) FROM outbox_events WHERE aggregate_id = %s OR (payload->>'proposal_id') = %s;", (str(prop_id), str(prop_id)))
                self.assertEqual(cur.fetchone()[0], 0)

    # -------------------------------------------------------------------------
    # Test 21: Invalidated Evidence Blocks Review (Workstream C, P0-03)
    # -------------------------------------------------------------------------
    def test_invalidated_evidence_blocks_review(self):
        """Proposal linking to evidence with status = INVALIDATED must fail closed with 0 writes."""
        self._check_env()
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        prop_id = uuid.uuid4()
        ev_inv = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Inv Ev Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'inv@seap.edu', 'INSTRUCTOR', true);
                """, (str(user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'INV_USER');
                """, (str(tenant_id), str(user_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_INV', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(sub_id), str(user_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_INV', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "i" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_INV', 'Crit', 0.0, 10.0);
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "h" * 64, str(rubric_id)))
                # Evidence with INVALIDATED status
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms, status)
                    VALUES (%s, %s, %s, %s, %s, 100, 500, 'INVALIDATED');
                """, (str(ev_inv), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, model_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 7.0, 'm');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(prop_id), str(ev_inv), str(run_id), str(crit_id), str(rubric_id)))

        principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="INV_USER",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=user_id,
        )
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_id,
                principal=principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            with self.assertRaises(CorruptProposalLineageError) as cm:
                use_case.execute(app_conn, cmd)
            self.assertIn("INVALIDATED", str(cm.exception))

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM review_decisions WHERE proposal_id = %s;", (str(prop_id),))
                self.assertEqual(cur.fetchone()[0], 0)
                cur.execute("SELECT COUNT(*) FROM audit_events WHERE resource_id = %s;", (str(prop_id),))
                self.assertEqual(cur.fetchone()[0], 0)
                cur.execute("SELECT COUNT(*) FROM outbox_events WHERE aggregate_id = %s OR (payload->>'proposal_id') = %s;", (str(prop_id), str(prop_id)))
                self.assertEqual(cur.fetchone()[0], 0)

    # -------------------------------------------------------------------------
    # Test 22: Authorization Ordering Before Lifecycle Check (Workstream D, P1-01)
    # -------------------------------------------------------------------------
    def test_authorization_ordering_unassigned_instructor_fails_before_lifecycle_check(self):
        """
        Same-tenant unassigned instructor submits review for a FAILED submission.
        Must raise PermissionDeniedError, NOT InvalidSubmissionStateError.
        """
        self._check_env()
        tenant_id = uuid.uuid4()
        assigned_user_id = uuid.uuid4()
        unassigned_user_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        prop_id = uuid.uuid4()
        ev_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Auth Order Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'asgn@seap.edu', 'INSTRUCTOR', true),
                           (%s, %s, 'unasgn@seap.edu', 'INSTRUCTOR', true);
                """, (str(assigned_user_id), str(tenant_id), str(unassigned_user_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, 'https://auth.seap.edu', 'ASGN_USER'),
                           (%s, %s, 'https://auth.seap.edu', 'UNASGN_USER');
                """, (str(tenant_id), str(assigned_user_id), str(tenant_id), str(unassigned_user_id)))
                # Submission is in FAILED lifecycle state
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_FAIL', 'https://auth.seap.edu', 'FAILED');
                """, (str(sub_id), str(tenant_id)))
                # Only assigned_user_id is assigned
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_id), str(sub_id), str(assigned_user_id)))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_AO', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "o" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title, min_value, max_value)
                    VALUES (%s, %s, %s, 'CRIT_AO', 'Crit', 0.0, 10.0);
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "h" * 64, str(rubric_id)))
                cur.execute("""
                    INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms)
                    VALUES (%s, %s, %s, %s, %s, 100, 500);
                """, (str(ev_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposals (
                        id, tenant_id, run_id, criterion_id, rubric_revision_id,
                        proposed_value, model_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, 7.0, 'm');
                """, (str(prop_id), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO score_proposal_evidence (tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s, %s);
                """, (str(tenant_id), str(prop_id), str(ev_id), str(run_id), str(crit_id), str(rubric_id)))

        unassigned_principal = AuthenticatedPrincipal(
            tenant_id=tenant_id,
            issuer="https://auth.seap.edu",
            subject="UNASGN_USER",
            role=UserRole.INSTRUCTOR,
            scopes=frozenset({"submission:review"}),
            internal_user_id=unassigned_user_id,
        )
        use_case = ReviewProposalUseCase()

        with self._get_app_conn() as app_conn:
            cmd = SubmitReviewCommand(
                tenant_id=tenant_id,
                proposal_id=prop_id,
                principal=unassigned_principal,
                expected_revision=0,
                action=ReviewAction.ACCEPT,
            )
            # Must raise PermissionDeniedError, NOT InvalidSubmissionStateError
            with self.assertRaises(PermissionDeniedError):
                use_case.execute(app_conn, cmd)

    # -------------------------------------------------------------------------
    # Test 23: Null Rubric Legacy Run Cannot Bind Scored Proposal (P1-02, Section 9)
    # -------------------------------------------------------------------------
    def test_null_rubric_legacy_run_rejected(self):
        """
        pipeline_runs.rubric_revision_id is nullable for legacy schema compatibility,
        but attempting to insert a score proposal linked to a run with rubric_revision_id=NULL
        is rejected by composite FK (SQLSTATE 23503).
        """
        self._check_env()
        tenant_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Legacy Run Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_LEG', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "l" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                    VALUES (%s, %s, %s, 'CRIT_LEG', 'Crit');
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_LEG', 'iss', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                # Legacy pipeline run without rubric_revision_id (NULL)
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, NULL);
                """, (str(run_id), str(tenant_id), str(sub_id), "c" * 64))

                # Attempting to insert a score proposal bound to this legacy run fails
                with self.assertRaises(psycopg2.errors.ForeignKeyViolation) as cm:
                    cur.execute("""
                        INSERT INTO score_proposals (
                            id, tenant_id, run_id, criterion_id, rubric_revision_id, proposed_value, model_revision
                        )
                        VALUES (%s, %s, %s, %s, %s, 7.0, 'model-v1');
                    """, (str(uuid.uuid4()), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                self.assertEqual(cm.exception.pgcode, "23503")

    # -------------------------------------------------------------------------
    # Test 24: DB Check Constraint on Evidence Status (Workstream C, Section 9)
    # -------------------------------------------------------------------------
    def test_db_check_constraint_evidence_status(self):
        """Database CHECK constraint chk_evidence_status rejects invalid status values with SQLSTATE 23514."""
        self._check_env()
        tenant_id = uuid.uuid4()
        rubric_id = uuid.uuid4()
        crit_id = uuid.uuid4()
        sub_id = uuid.uuid4()
        run_id = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Status Check Tenant');", (str(tenant_id),))
                cur.execute("""
                    INSERT INTO rubric_revisions (id, tenant_id, rubric_key, revision, title, content_hash)
                    VALUES (%s, %s, 'RUB_SC', 1, 'Rubric', %s);
                """, (str(rubric_id), str(tenant_id), "s" * 64))
                cur.execute("""
                    INSERT INTO rubric_criteria (id, tenant_id, rubric_revision_id, criterion_key, title)
                    VALUES (%s, %s, %s, 'CRIT_SC', 'Crit');
                """, (str(crit_id), str(tenant_id), str(rubric_id)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'S_SC', 'iss', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_id)))
                cur.execute("""
                    INSERT INTO pipeline_runs (id, tenant_id, submission_id, config_hash, rubric_revision_id)
                    VALUES (%s, %s, %s, %s, %s);
                """, (str(run_id), str(tenant_id), str(sub_id), "s" * 64, str(rubric_id)))

                with self.assertRaises(psycopg2.errors.CheckViolation) as cm:
                    cur.execute("""
                        INSERT INTO evidence (id, tenant_id, run_id, criterion_id, rubric_revision_id, audio_start_ms, audio_end_ms, status)
                        VALUES (%s, %s, %s, %s, %s, 100, 500, 'DEPRECATED');
                    """, (str(uuid.uuid4()), str(tenant_id), str(run_id), str(crit_id), str(rubric_id)))
                self.assertEqual(cm.exception.pgcode, "23514")


if __name__ == "__main__":
    unittest.main()

