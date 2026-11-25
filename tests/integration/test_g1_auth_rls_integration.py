"""
PostgreSQL 16 Multi-Tenant Row-Level Security (RLS) and Authorization Integration Tests (Gate 1.4).
Verifies real database enforcement:
- Migration 002 upgrade to head (002_g1_auth_identity_and_rls)
- seap_app_user least privilege: non-superuser, no BYPASSRLS, non-owner
- Full Row-Level Security (RLS) across all 12 tables (tenants, users, submissions, audit_events, etc.)
- RLS fail-closed behavior when context is unset (0 rows visible on SELECT, 42501 on write)
- Cross-tenant isolation on SELECT, INSERT, UPDATE, and DELETE
- Cross-tenant audit_events read isolation & strict append-only immutability
- Production helper tenant_transaction_scope lifecycle, commit/rollback pool reuse, and nested scope guards
- IdentityResolver & SubmissionAuthorizationService integration:
  * Identity mapping lookup from user_identities JOIN users
  * Missing / mismatched identity mapping fails closed
  * Token uid claim cannot override DB mapped user
  * Reviewer assignment verification
  * Untrusted body tamper protection
"""

import os
import re
import sys
import unittest
import urllib.parse
import uuid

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
    clear_transaction_tenant_context,
)
from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError


PG_HOST = os.environ.get("SEAP_PG_HOST", "127.0.0.1")
PG_PORT = int(os.environ.get("SEAP_PG_PORT", "5432"))
TEST_DB_NAME = os.environ.get("SEAP_TEST_DB", "seap_test")

DEFAULT_ADMIN_URL = f"postgresql://seap_admin:seap_secure_dev_password_only@{PG_HOST}:{PG_PORT}/{TEST_DB_NAME}"
DEFAULT_APP_URL = f"postgresql://seap_app_user:seap_app_dev_password_only@{PG_HOST}:{PG_PORT}/{TEST_DB_NAME}"

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", DEFAULT_ADMIN_URL)
if "TEST_APP_DATABASE_URL" in os.environ:
    TEST_APP_DATABASE_URL = os.environ["TEST_APP_DATABASE_URL"]
else:
    # Match host, port, db of TEST_DATABASE_URL for app role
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


class TestAuthRLSIntegration(unittest.TestCase):
    """
    Integration tests on PostgreSQL 16 verifying RLS policies, identity mapping, and tenant context.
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

        # Verify admin and app URLs target the exact same database and host
        p_admin = urllib.parse.urlparse(cls.admin_db_url)
        p_app = urllib.parse.urlparse(cls.app_db_url)
        def _norm_h(h):
            return "127.0.0.1" if h in ("127.0.0.1", "localhost", "::1") else (h or "")
        if (_norm_h(p_admin.hostname), p_admin.port or 5432, p_admin.path) != (_norm_h(p_app.hostname), p_app.port or 5432, p_app.path):
            cls._setup_error = "Admin and app database URLs point to different targets!"
            return

        conn = None
        setup_phase = "init"
        try:
            try:
                conn = psycopg2.connect(cls.admin_db_url)
            except Exception as e:
                cls._setup_error = f"Database connection unavailable: {format_safe_error_summary(e)}"
                return

            cls.test_schema = f"seap_test_run_{uuid.uuid4().hex[:12]}"
            conn.autocommit = True
            with conn.cursor() as cur:
                setup_phase = "create_extension_pgcrypto"
                cur.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto";')
                setup_phase = "create_schema"
                cur.execute(f'CREATE SCHEMA "{cls.test_schema}";')
                cls._schema_created = True
                setup_phase = "grant_admin_schema"
                cur.execute(f'GRANT ALL ON SCHEMA "{cls.test_schema}" TO CURRENT_USER;')

            # Execute real Alembic migration upgrade to head (002_g1_auth_identity_and_rls)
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
                # Restore upgrade to head (P1-01)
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

            # Verify migration reached current head (003_flr_run01_hitl_foundation)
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
                    # Grant strictly schema USAGE on the isolated test schema to seap_app_role.
                    # CRITICAL LEAST PRIVILEGE: NEVER grant DML on all tables here; test permissions granted by migration!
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
                        f"and cleanup also failed ({safe_cleanup_info}) for schema '{cls.test_schema}'"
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
        if not re.match(r"^seap_test_run_[a-f0-9]{12}$", cls.test_schema):
            raise ValueError(f"Refusing to drop schema '{cls.test_schema}': invalid pattern")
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

    def test_migration_002_tables_and_all_twelve_rls_enabled(self):
        """
        Verify migration 002 creates user_identities and reviewer_assignments,
        and enables RLS across all 12 sensitive tables.
        Also asserts seap_app_user is NOT superuser and has NO BYPASSRLS.
        """
        self._check_env()
        with self._get_admin_conn() as conn:
            with conn.cursor() as cur:
                # 1. Tables exist
                cur.execute("""
                    SELECT table_name FROM information_schema.tables 
                    WHERE table_schema = %s AND table_name IN ('user_identities', 'reviewer_assignments');
                """, (self.test_schema,))
                tables = {row[0] for row in cur.fetchall()}
                self.assertIn("user_identities", tables)
                self.assertIn("reviewer_assignments", tables)

                # 2. All 12 tables have RLS enabled
                all_12_tables = [
                    'tenants', 'users', 'submissions', 'upload_sessions',
                    'audio_assets', 'pipeline_runs', 'stage_executions',
                    'user_identities', 'reviewer_assignments',
                    'audit_events', 'outbox_events', 'inbox_events'
                ]
                cur.execute("""
                    SELECT relname, relrowsecurity 
                    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = %s AND relname = ANY(%s);
                """, (self.test_schema, all_12_tables))
                rls_map = {row[0]: row[1] for row in cur.fetchall()}
                for tbl in all_12_tables:
                    self.assertTrue(rls_map.get(tbl), f"RLS is NOT enabled on table '{tbl}'!")

                # 3. seap_app_user least-privilege assertions
                cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'seap_app_user';")
                role_row = cur.fetchone()
                self.assertIsNotNone(role_row, "seap_app_user role does not exist")
                self.assertFalse(role_row[0], "SECURITY VIOLATION: seap_app_user must NOT have SUPERUSER")
                self.assertFalse(role_row[1], "SECURITY VIOLATION: seap_app_user must NOT have BYPASSRLS")

                # 4. Table ownership assertion: seap_app_user must NOT own any table (owners bypass RLS by default)
                cur.execute("""
                    SELECT tablename, tableowner FROM pg_tables 
                    WHERE schemaname = %s AND tablename = ANY(%s);
                """, (self.test_schema, all_12_tables))
                for tbl, owner in cur.fetchall():
                    self.assertNotEqual(owner, "seap_app_user", f"SECURITY VIOLATION: seap_app_user must NOT own table '{tbl}'")

    def test_rls_fail_closed_when_tenant_context_unset(self):
        """
        When tenant context is unset, queries from seap_app_user must return 0 rows (fail closed).
        Writes must also fail closed with 42501.
        """
        self._check_env()
        tenant_a = uuid.uuid4()
        sub_id = uuid.uuid4()

        # Admin seeds data
        with self._get_admin_conn() as admin_conn:
            admin_conn.autocommit = True
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant A');", (str(tenant_a),))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV001', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_id), str(tenant_a)))

        # App user connects WITHOUT setting seap.current_tenant_id
        with self._get_app_conn() as app_conn:
            with app_conn.cursor() as cur:
                # SELECT returns 0 rows
                cur.execute("SELECT id FROM submissions WHERE id = %s;", (str(sub_id),))
                rows = cur.fetchall()
                self.assertEqual(len(rows), 0, "RLS failed to fail-closed on SELECT when tenant context was unset!")

                # INSERT without context fails closed with SQLSTATE 42501
                # Use savepoint recovery so aborted insert does not invalidate subsequent assertions in transaction
                cur.execute("SAVEPOINT fail_closed_insert;")
                with self.assertRaises(psycopg2.errors.InsufficientPrivilege) as ctx_ins:
                    cur.execute("""
                        INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                        VALUES (%s, %s, 'SV_NOCONTEXT', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                    """, (str(uuid.uuid4()), str(tenant_a)))
                self.assertEqual(ctx_ins.exception.pgcode, "42501")
                cur.execute("ROLLBACK TO SAVEPOINT fail_closed_insert;")

                # UPDATE without context affects 0 rows (fail-closed)
                cur.execute("UPDATE submissions SET status = 'FAILED' WHERE id = %s;", (str(sub_id),))
                self.assertEqual(cur.rowcount, 0, "RLS failed to fail-closed on UPDATE when tenant context was unset!")

                # DELETE without context affects 0 rows (fail-closed)
                cur.execute("DELETE FROM submissions WHERE id = %s;", (str(sub_id),))
                self.assertEqual(cur.rowcount, 0, "RLS failed to fail-closed on DELETE when tenant context was unset!")

    def test_rls_isolates_tenant_queries_across_sensitive_tables(self):
        """
        Setting tenant context permits viewing own tenant data and isolates cross-tenant data
        across submissions, users, tenants, and audit_events.
        """
        self._check_env()
        tenant_a = uuid.uuid4()
        tenant_b = uuid.uuid4()
        user_a = uuid.uuid4()
        user_b = uuid.uuid4()
        sub_a = uuid.uuid4()
        sub_b = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            admin_conn.autocommit = True
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant A');", (str(tenant_a),))
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant B');", (str(tenant_b),))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role)
                    VALUES (%s, %s, 'userA@a.edu', 'INSTRUCTOR'),
                           (%s, %s, 'userB@b.edu', 'INSTRUCTOR');
                """, (str(user_a), str(tenant_a), str(user_b), str(tenant_b)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV001', 'https://auth.seap.edu', 'READY_FOR_REVIEW'),
                           (%s, %s, 'SV002', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_a), str(tenant_a), str(sub_b), str(tenant_b)))

        with self._get_app_conn() as app_conn:
            # 1. Context Tenant A
            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    # Submissions isolated
                    cur.execute("SELECT id FROM submissions;")
                    subs = [uuid.UUID(str(r[0])) for r in cur.fetchall()]
                    self.assertEqual(subs, [sub_a])

                    # Users isolated
                    cur.execute("SELECT id FROM users;")
                    users = [uuid.UUID(str(r[0])) for r in cur.fetchall()]
                    self.assertEqual(users, [user_a])

                    # Tenants isolated
                    cur.execute("SELECT id FROM tenants;")
                    tenants = [uuid.UUID(str(r[0])) for r in cur.fetchall()]
                    self.assertEqual(tenants, [tenant_a])

            app_conn.commit()

            # 2. Context Tenant B
            with tenant_transaction_scope(app_conn, tenant_b):
                with app_conn.cursor() as cur:
                    cur.execute("SELECT id FROM submissions;")
                    subs = [uuid.UUID(str(r[0])) for r in cur.fetchall()]
                    self.assertEqual(subs, [sub_b])

                    cur.execute("SELECT id FROM users;")
                    users = [uuid.UUID(str(r[0])) for r in cur.fetchall()]
                    self.assertEqual(users, [user_b])
            app_conn.commit()

    def test_rls_blocks_cross_tenant_crud(self):
        """
        Attempting cross-tenant INSERT, UPDATE, or DELETE is blocked by RLS policies:
        - INSERT foreign tenant -> SQLSTATE 42501
        - UPDATE foreign tenant -> SQLSTATE 42501 or 0 rows modified
        - DELETE foreign tenant -> 0 rows modified (invisible to tenant context)
        """
        self._check_env()
        tenant_a = uuid.uuid4()
        tenant_b = uuid.uuid4()
        sub_b = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            admin_conn.autocommit = True
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant A');", (str(tenant_a),))
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant B');", (str(tenant_b),))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV002', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_b), str(tenant_b)))

        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    # 1. Cross-tenant INSERT is blocked by WITH CHECK
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege) as ctx_ins:
                        cur.execute("""
                            INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                            VALUES (%s, %s, 'SV_HACK', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                        """, (str(uuid.uuid4()), str(tenant_b)))
                    self.assertEqual(ctx_ins.exception.pgcode, "42501")

            app_conn.rollback()

            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    # 2. Cross-tenant UPDATE cannot see or modify Tenant B's submission
                    cur.execute("UPDATE submissions SET status = 'FAILED' WHERE id = %s;", (str(sub_b),))
                    self.assertEqual(cur.rowcount, 0, "Cross-tenant UPDATE modified records across tenants!")

                    # 3. Cross-tenant DELETE cannot see or delete Tenant B's submission
                    cur.execute("DELETE FROM submissions WHERE id = %s;", (str(sub_b),))
                    self.assertEqual(cur.rowcount, 0, "Cross-tenant DELETE removed records across tenants!")

            app_conn.rollback()

    def test_connection_pool_reuse_no_context_leak(self):
        """
        Verify that tenant_transaction_scope automatically resets context on both commit and rollback.
        Reusing the same connection in subsequent transactions never leaks tenant context.
        """
        self._check_env()
        tenant_a = uuid.uuid4()
        sub_a = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            admin_conn.autocommit = True
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant A');", (str(tenant_a),))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV001', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_a), str(tenant_a)))

        app_conn = self._get_app_conn()
        try:
            # Transaction 1: Active request for Tenant A using helper
            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    cur.execute("SELECT count(*) FROM submissions;")
                    self.assertEqual(cur.fetchone()[0], 1)
            app_conn.commit()

            # Transaction 2: Reusing the same connection without setting context
            with app_conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM submissions;")
                count = cur.fetchone()[0]
                self.assertEqual(count, 0, "CRITICAL LEAK: Connection reuse leaked tenant context after commit!")
            app_conn.commit()

            # Transaction 3: With helper then rollback
            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    cur.execute("SELECT count(*) FROM submissions;")
                    self.assertEqual(cur.fetchone()[0], 1)
            app_conn.rollback()

            # Transaction 4: Reusing connection after rollback
            with app_conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM submissions;")
                count = cur.fetchone()[0]
                self.assertEqual(count, 0, "CRITICAL LEAK: Connection reuse leaked tenant context after rollback!")
            app_conn.commit()

        finally:
            app_conn.close()

    def test_audit_events_immutability_and_read_isolation(self):
        """
        Verify audit_events table:
        1. seap_app_user CAN INSERT with valid composite actor FK
        2. seap_app_user CANNOT UPDATE (SQLSTATE 42501)
        3. seap_app_user CANNOT DELETE (SQLSTATE 42501)
        4. Cross-tenant reads are isolated by RLS
        """
        self._check_env()
        tenant_a = uuid.uuid4()
        tenant_b = uuid.uuid4()
        user_a = uuid.uuid4()
        user_b = uuid.uuid4()
        sub_a = uuid.uuid4()
        sub_b = uuid.uuid4()
        event_a = uuid.uuid4()
        event_b = uuid.uuid4()

        with self._get_admin_conn() as admin_conn:
            admin_conn.autocommit = True
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant A'), (%s, 'Tenant B');", (str(tenant_a), str(tenant_b)))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role)
                    VALUES (%s, %s, 'actorA@a.edu', 'INSTRUCTOR'),
                           (%s, %s, 'actorB@b.edu', 'INSTRUCTOR');
                """, (str(user_a), str(tenant_a), str(user_b), str(tenant_b)))
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV001', 'https://auth.seap.edu', 'READY_FOR_REVIEW'),
                           (%s, %s, 'SV002', 'https://auth.seap.edu', 'READY_FOR_REVIEW');
                """, (str(sub_a), str(tenant_a), str(sub_b), str(tenant_b)))

        # Insert audit events in each tenant using app connection and helper
        with self._get_app_conn() as app_conn:
            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO audit_events (id, tenant_id, actor_id, resource_id, action, new_revision, trace_id)
                        VALUES (%s, %s, %s, %s, 'SUBMISSION_UPLOADED', 1, 'trace-001');
                    """, (str(event_a), str(tenant_a), str(user_a), str(sub_a)))
            app_conn.commit()

            with tenant_transaction_scope(app_conn, tenant_b):
                with app_conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO audit_events (id, tenant_id, actor_id, resource_id, action, new_revision, trace_id)
                        VALUES (%s, %s, %s, %s, 'SUBMISSION_UPLOADED', 1, 'trace-002');
                    """, (str(event_b), str(tenant_b), str(user_b), str(sub_b)))
            app_conn.commit()

            # Read isolation: Tenant A cannot see Tenant B's audit events
            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    cur.execute("SELECT id FROM audit_events;")
                    events = [uuid.UUID(str(r[0])) for r in cur.fetchall()]
                    self.assertEqual(events, [event_a])

                    # Immutability: UPDATE prohibited
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege) as ctx_upd:
                        cur.execute("UPDATE audit_events SET action = 'TAMPERED' WHERE id = %s;", (str(event_a),))
                    self.assertEqual(ctx_upd.exception.pgcode, "42501")

            app_conn.rollback()

            with tenant_transaction_scope(app_conn, tenant_a):
                with app_conn.cursor() as cur:
                    # Immutability: DELETE prohibited
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege) as ctx_del:
                        cur.execute("DELETE FROM audit_events WHERE id = %s;", (str(event_a),))
                    self.assertEqual(ctx_del.exception.pgcode, "42501")

            app_conn.rollback()

    def test_identity_mapping_and_submission_authorization_service(self):
        """
        Verify SubmissionAuthorizationService and IdentityResolver on real PostgreSQL:
        1. Instructor with mapped user_identities and reviewer_assignments -> access granted.
        2. Instructor missing user_identities mapping -> fail closed (PermissionDeniedError).
        3. Instructor with forged token uid claim -> resolver enforces DB user, forged uid ignored.
        4. Instructor unassigned to submission -> PermissionDeniedError (403).
        5. Cross-tenant submission access -> ResourceNotFoundError (404 Concealment).
        6. Request body tampering with foreign tenant_id -> PermissionDeniedError.
        """
        self._check_env()
        tenant_a = uuid.uuid4()
        tenant_b = uuid.uuid4()
        real_instructor_user_id = uuid.uuid4()
        forged_user_id = uuid.uuid4()
        sub_a = uuid.uuid4()
        sub_b = uuid.uuid4()

        issuer = "https://auth.seap.edu"
        instructor_sub = "prof_nguyen"

        # Seed data
        with self._get_admin_conn() as admin_conn:
            admin_conn.autocommit = True
            with admin_conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (id, name) VALUES (%s, 'Tenant A'), (%s, 'Tenant B');", (str(tenant_a), str(tenant_b)))
                cur.execute("""
                    INSERT INTO users (id, tenant_id, email, role, is_active)
                    VALUES (%s, %s, 'prof@a.edu', 'INSTRUCTOR', true);
                """, (str(real_instructor_user_id), str(tenant_a)))
                # Map external identity
                cur.execute("""
                    INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                    VALUES (%s, %s, %s, %s);
                """, (str(tenant_a), str(real_instructor_user_id), issuer, instructor_sub))
                # Seed submissions
                cur.execute("""
                    INSERT INTO submissions (id, tenant_id, student_id, student_identity_issuer, status)
                    VALUES (%s, %s, 'SV001', %s, 'READY_FOR_REVIEW'),
                           (%s, %s, 'SV002', %s, 'READY_FOR_REVIEW');
                """, (str(sub_a), str(tenant_a), issuer, str(sub_b), str(tenant_b), issuer))
                # Assign reviewer to sub_a
                cur.execute("""
                    INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                    VALUES (%s, %s, %s);
                """, (str(tenant_a), str(sub_a), str(real_instructor_user_id)))

        auth_service = SubmissionAuthorizationService()

        with self._get_app_conn() as app_conn:
            # 1. Valid assigned instructor: access granted
            valid_principal = AuthenticatedPrincipal(
                subject=instructor_sub,
                issuer=issuer,
                tenant_id=tenant_a,
                role=UserRole.INSTRUCTOR,
            )
            resolved = auth_service.authorize_submission_access(
                connection=app_conn,
                principal=valid_principal,
                submission_id=sub_a,
                action=ResourceAction.REVIEW,
            )
            # Verified internal_user_id resolved from DB
            self.assertEqual(resolved.internal_user_id, real_instructor_user_id)
            app_conn.commit()

            # 2. Forged uid in principal: resolver overrides with DB mapped user
            forged_principal = AuthenticatedPrincipal(
                subject=instructor_sub,
                issuer=issuer,
                tenant_id=tenant_a,
                role=UserRole.INSTRUCTOR,
                internal_user_id=forged_user_id,  # Attacker forged uid in token
            )
            resolved_forged = auth_service.authorize_submission_access(
                connection=app_conn,
                principal=forged_principal,
                submission_id=sub_a,
                action=ResourceAction.REVIEW,
            )
            self.assertEqual(resolved_forged.internal_user_id, real_instructor_user_id)
            app_conn.commit()

            # 3. Missing identity mapping: fail closed
            unmapped_principal = AuthenticatedPrincipal(
                subject="unknown_prof",
                issuer=issuer,
                tenant_id=tenant_a,
                role=UserRole.INSTRUCTOR,
            )
            with self.assertRaises(PermissionDeniedError):
                auth_service.authorize_submission_access(
                    connection=app_conn,
                    principal=unmapped_principal,
                    submission_id=sub_a,
                    action=ResourceAction.REVIEW,
                )
            app_conn.rollback()

            # 4. Cross-tenant submission: 404 concealment
            with self.assertRaises(ResourceNotFoundError):
                auth_service.authorize_submission_access(
                    connection=app_conn,
                    principal=valid_principal,
                    submission_id=sub_b,  # sub_b is in Tenant B!
                    action=ResourceAction.REVIEW,
                )
            app_conn.rollback()

            # 5. Untrusted body with foreign tenant_id: rejected
            with self.assertRaises(PermissionDeniedError):
                auth_service.authorize_submission_access(
                    connection=app_conn,
                    principal=valid_principal,
                    submission_id=sub_a,
                    action=ResourceAction.REVIEW,
                    untrusted_body={"tenant_id": str(tenant_b)},
                )
            app_conn.rollback()

            # 6. Unassigned instructor in same tenant: 403 PermissionDeniedError
            other_inst_id = uuid.uuid4()
            other_inst_sub = "prof_unassigned_pg"
            with self._get_admin_conn() as admin_conn:
                admin_conn.autocommit = True
                with admin_conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO users (id, tenant_id, email, role, is_active)
                        VALUES (%s, %s, 'unassigned@a.edu', 'INSTRUCTOR', true);
                    """, (str(other_inst_id), str(tenant_a)))
                    cur.execute("""
                        INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                        VALUES (%s, %s, %s, %s);
                    """, (str(tenant_a), str(other_inst_id), issuer, other_inst_sub))

            unassigned_principal = AuthenticatedPrincipal(
                subject=other_inst_sub,
                issuer=issuer,
                tenant_id=tenant_a,
                role=UserRole.INSTRUCTOR,
            )
            with self.assertRaises(PermissionDeniedError) as ctx_unassign:
                auth_service.authorize_submission_access(
                    connection=app_conn,
                    principal=unassigned_principal,
                    submission_id=sub_a,  # sub_a is only assigned to real_instructor_user_id!
                    action=ResourceAction.REVIEW,
                )
            self.assertEqual(ctx_unassign.exception.status_code, 403)
            app_conn.rollback()

            # 7. Inactive instructor account: 403 PermissionDeniedError
            inactive_inst_id = uuid.uuid4()
            inactive_inst_sub = "prof_inactive_pg"
            with self._get_admin_conn() as admin_conn:
                admin_conn.autocommit = True
                with admin_conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO users (id, tenant_id, email, role, is_active)
                        VALUES (%s, %s, 'inactive@a.edu', 'INSTRUCTOR', false);
                    """, (str(inactive_inst_id), str(tenant_a)))
                    cur.execute("""
                        INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                        VALUES (%s, %s, %s, %s);
                    """, (str(tenant_a), str(inactive_inst_id), issuer, inactive_inst_sub))
                    cur.execute("""
                        INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                        VALUES (%s, %s, %s);
                    """, (str(tenant_a), str(sub_a), str(inactive_inst_id)))

            inactive_principal = AuthenticatedPrincipal(
                subject=inactive_inst_sub,
                issuer=issuer,
                tenant_id=tenant_a,
                role=UserRole.INSTRUCTOR,
            )
            with self.assertRaises(PermissionDeniedError) as ctx_inactive:
                auth_service.authorize_submission_access(
                    connection=app_conn,
                    principal=inactive_principal,
                    submission_id=sub_a,
                    action=ResourceAction.REVIEW,
                )
            self.assertEqual(ctx_inactive.exception.status_code, 403)
            self.assertIn("deactivated", str(ctx_inactive.exception))
            app_conn.rollback()

            # 8. Role mismatch: token asserts INSTRUCTOR but DB has STUDENT -> 403 PermissionDeniedError
            mismatch_user_id = uuid.uuid4()
            mismatch_sub = "student_pretending_prof"
            with self._get_admin_conn() as admin_conn:
                admin_conn.autocommit = True
                with admin_conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO users (id, tenant_id, email, role, is_active)
                        VALUES (%s, %s, 'student@a.edu', 'STUDENT', true);
                    """, (str(mismatch_user_id), str(tenant_a)))
                    cur.execute("""
                        INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                        VALUES (%s, %s, %s, %s);
                    """, (str(tenant_a), str(mismatch_user_id), issuer, mismatch_sub))

            mismatch_principal = AuthenticatedPrincipal(
                subject=mismatch_sub,
                issuer=issuer,
                tenant_id=tenant_a,
                role=UserRole.INSTRUCTOR,
            )
            with self.assertRaises(PermissionDeniedError) as ctx_mismatch:
                auth_service.authorize_submission_access(
                    connection=app_conn,
                    principal=mismatch_principal,
                    submission_id=sub_a,
                    action=ResourceAction.REVIEW,
                )
            self.assertEqual(ctx_mismatch.exception.status_code, 403)
            self.assertIn("Role mismatch", str(ctx_mismatch.exception))
            app_conn.rollback()


if __name__ == "__main__":
    unittest.main()
