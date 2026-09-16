"""
Integration Tests for PostgreSQL and RabbitMQ Infrastructure (Gate 1 - G1.3, G1.6)
CRITICAL REALITY-CHECKING RULE:
This test connects ONLY to real PostgreSQL and RabbitMQ instances.
It DOES NOT use SQLite, in-memory mocks, or fake brokers to claim PASS.
If the real services or drivers are not running, it is marked as SKIPPED / NOT RUN with factual reason.
"""

import unittest
import os
import socket
import re
import uuid
from urllib.parse import urlparse, unquote

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Target strictly test database - NEVER application production database
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://seap_admin:seap_secure_dev_password_only@localhost:5432/seap_test"
)

# Test broker URL
TEST_CELERY_BROKER_URL = os.getenv(
    "TEST_CELERY_BROKER_URL",
    "amqp://seap_broker:seap_broker_dev_pass_only@localhost:5672/seap_test"
)

VALID_TEST_DB_PATTERN = re.compile(r"^(seap_test(_[a-z0-9_]+)?|[a-z0-9_]+_test)$", re.IGNORECASE)


def assert_test_database_safe(db_url: str) -> None:
    """
    Safety guard: prevent running destructive integration tests on non-test databases.
    Enforces strict test DB naming rule.
    NEVER logs credentials or unmasked DSN in error messages or tracebacks.
    """
    parsed = urlparse(db_url)
    db_name = parsed.path.lstrip("/")
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 5432

    # Disallow empty db_name or production/dev/system database names
    if not db_name or db_name.lower() in ("seap", "postgres", "template1", "template0"):
        raise ValueError(
            f"CRITICAL SAFETY VIOLATION: Disallowed database name '{db_name}' on host '{host}:{port}'. "
            f"Integration tests cannot run against operational or system databases."
        )

    if not VALID_TEST_DB_PATTERN.match(db_name):
        raise ValueError(
            f"CRITICAL SAFETY VIOLATION: Target database must strictly match test database naming convention "
            f"(e.g., 'seap_test' or '<name>_test'), but got: '{db_name}' on host '{host}:{port}'. "
            f"Operation aborted to protect operational databases."
        )


def parse_host_port(url_str: str, default_host: str = "127.0.0.1", default_port: int = 5432) -> tuple[str, int]:
    """Dynamically parse host and port from URL string."""
    try:
        parsed = urlparse(url_str)
        host = parsed.hostname or default_host
        port = parsed.port or default_port
        return host, port
    except Exception:
        return default_host, default_port


def parse_amqp_connection_params(broker_url: str) -> dict:
    """
    Parse AMQP broker URL into discrete connection parameters for py-amqp 5.2.0.
    py-amqp Connection expects host='hostname:port', userid, password, virtual_host.
    """
    parsed = urlparse(broker_url)
    host = f"{parsed.hostname or '127.0.0.1'}:{parsed.port or 5672}"
    userid = unquote(parsed.username) if parsed.username else "guest"
    password = unquote(parsed.password) if parsed.password else "guest"
    raw_path = parsed.path
    if raw_path.startswith("//"):
        virtual_host = raw_path[1:]
    elif raw_path.startswith("/") and len(raw_path) > 1:
        virtual_host = raw_path[1:]
    else:
        virtual_host = "/"
    return {
        "host": host,
        "userid": userid,
        "password": password,
        "virtual_host": virtual_host,
    }


def is_service_port_open(host: str, port: int, timeout_sec: float = 1.0) -> bool:
    """Check if target host/port accepts TCP connections."""
    try:
        with socket.create_connection((host, port), timeout=timeout_sec):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False


def format_safe_error_summary(exc: BaseException) -> str:
    """
    Extract safe, non-credential diagnostic information from an exception.
    Enforces strict allowlist formatting: exception type name and SQLSTATE pgcode (if present).
    NEVER includes raw exception messages, connection strings, or DSNs to guarantee zero credential leak
    across all traceback and logging layers.
    """
    exc_type = type(exc).__name__
    pgcode = getattr(exc, "pgcode", None)
    if pgcode:
        return f"{exc_type} [SQLSTATE {pgcode}]"
    return exc_type


# Dynamic host/port probe
PG_HOST, PG_PORT = parse_host_port(TEST_DATABASE_URL, "127.0.0.1", 5432)
POSTGRES_PORT_OPEN = is_service_port_open(PG_HOST, PG_PORT)

RABBIT_HOST, RABBIT_PORT = parse_host_port(TEST_CELERY_BROKER_URL, "127.0.0.1", 5672)
RABBITMQ_PORT_OPEN = is_service_port_open(RABBIT_HOST, RABBIT_PORT)

# Driver and migration tool checks
PSYCOPG2_AVAILABLE = False
try:
    import psycopg2
    import psycopg2.extras
    PSYCOPG2_AVAILABLE = True
except ImportError:
    psycopg2 = None

ALEMBIC_AVAILABLE = False
try:
    import alembic
    from alembic.config import Config
    from alembic import command
    import sqlalchemy
    ALEMBIC_AVAILABLE = True
except ImportError:
    alembic = None
    Config = None
    command = None
    sqlalchemy = None

AMQP_AVAILABLE = False
try:
    import amqp
    AMQP_AVAILABLE = True
except ImportError:
    pass

POSTGRES_AVAILABLE = POSTGRES_PORT_OPEN and PSYCOPG2_AVAILABLE and ALEMBIC_AVAILABLE
RABBITMQ_AVAILABLE = RABBITMQ_PORT_OPEN and AMQP_AVAILABLE


class TestPostgresIntegration(unittest.TestCase):
    """
    Live PostgreSQL integration tests against isolated test database (seap_test).
    Executes real schema tests via Alembic upgrade head, cross-tenant isolation,
    unique constraints, and audit immutability.
    CRITICAL: Never mocked. Skipped with NOT RUN when runtime is unavailable.
    """

    @classmethod
    def setUpClass(cls):
        if not POSTGRES_AVAILABLE:
            return

        assert_test_database_safe(TEST_DATABASE_URL)
        psycopg2.extras.register_uuid()
        cls.admin_db_url = TEST_DATABASE_URL

        # Derive app user connection URL for permission tests
        parsed = urlparse(TEST_DATABASE_URL)
        cls.app_db_url = (
            f"postgresql://seap_app_user:seap_app_dev_password_only"
            f"@{parsed.hostname or 'localhost'}:{parsed.port or 5432}{parsed.path}"
        )

        # 1. Create a dedicated run-scoped schema to isolate this test execution completely.
        # CRITICAL SAFETY: NEVER touch or DROP public schema, which may contain other test data.
        cls.test_schema = f"seap_test_run_{uuid.uuid4().hex[:12]}"
        cls._schema_created = False

        conn = psycopg2.connect(cls.admin_db_url)
        conn.autocommit = True
        setup_phase = "init"
        try:
            with conn.cursor() as cur:
                # Ensure pgcrypto extension is available in the database
                setup_phase = "create_extension_pgcrypto"
                cur.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto";')
                # Create isolated schema for this test session
                setup_phase = "create_schema"
                cur.execute(f'CREATE SCHEMA "{cls.test_schema}";')
                # Register schema creation immediately so any failure hereafter triggers cleanup
                cls._schema_created = True
                # Grant administrative access on this test schema to current admin user
                setup_phase = "grant_admin_schema"
                cur.execute(f'GRANT ALL ON SCHEMA "{cls.test_schema}" TO CURRENT_USER;')

            # 2. Execute real Alembic migration upgrade head targeting the isolated test schema
            setup_phase = "alembic_upgrade"
            alembic_ini_path = os.path.join(BASE_DIR, "alembic.ini")
            alembic_cfg = Config(alembic_ini_path)

            target_sqlalchemy_url = cls.admin_db_url
            if target_sqlalchemy_url.startswith("postgresql://"):
                target_sqlalchemy_url = target_sqlalchemy_url.replace("postgresql://", "postgresql+psycopg2://", 1)
            
            # Escape % as %% to guarantee ConfigParser interpolation safety without raising ValueError
            escaped_url = target_sqlalchemy_url.replace("%", "%%")
            alembic_cfg.set_main_option("sqlalchemy.url", escaped_url)

            old_db_url = os.environ.get("DATABASE_URL")
            old_schema = os.environ.get("ALEMBIC_VERSION_TABLE_SCHEMA")
            try:
                os.environ["DATABASE_URL"] = target_sqlalchemy_url
                os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = cls.test_schema
                # Pin baseline test suite explicitly to target revision 001_g1_core_schema
                command.upgrade(alembic_cfg, "001_g1_core_schema")
            finally:
                if old_db_url is not None:
                    os.environ["DATABASE_URL"] = old_db_url
                else:
                    os.environ.pop("DATABASE_URL", None)
                if old_schema is not None:
                    os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = old_schema
                else:
                    os.environ.pop("ALEMBIC_VERSION_TABLE_SCHEMA", None)

            # 3. Open a brand-new independent connection to verify that migration was committed
            # (guaranteeing transaction was committed and not rolled back upon connection close).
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
                    if not row or row[0] != "001_g1_core_schema":
                        raise RuntimeError(
                            f"Alembic migration failed to commit: expected revision '001_g1_core_schema', got '{row}'"
                        )
                    # Grant least-privilege USAGE on the isolated test schema to seap_app_role.
                    # CRITICAL LEAST PRIVILEGE: NEVER grant ALL to public.
                    # Note: autocommit=True ensures this GRANT is committed immediately and not rolled back on close.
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
                        f"and subsequent schema cleanup also failed ({safe_cleanup_info}) for schema '{cls.test_schema}'"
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
            if not conn.closed:
                conn.close()

    @classmethod
    def _cleanup_test_schema(cls):
        """Clean up strictly the isolated schema created by this test run.
        Enforces UUID pattern match to ensure only run-scoped schemas can ever be dropped.
        """
        if not hasattr(cls, "test_schema") or not cls.test_schema:
            return
        if not re.match(r"^seap_test_run_[a-f0-9]{12}$", cls.test_schema):
            raise ValueError(
                f"Refusing to drop schema '{cls.test_schema}': does not match expected run-scoped pattern 'seap_test_run_<hex12>'"
            )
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
            safe_err_info = format_safe_error_summary(e)
            raise RuntimeError(
                f"Failed to clean up isolated test schema '{cls.test_schema}': {safe_err_info}"
            ) from None

    @classmethod
    def tearDownClass(cls):
        """Clean up strictly the isolated schema created by this test run."""
        if not POSTGRES_AVAILABLE or not getattr(cls, "_schema_created", False):
            return
        # Must propagate any cleanup failure, never swallow silently with pass
        cls._cleanup_test_schema()

    def _get_admin_connection(self):
        return psycopg2.connect(
            self.admin_db_url,
            options=f"-c search_path={self.test_schema},public"
        )

    def _get_app_connection(self):
        return psycopg2.connect(
            self.app_db_url,
            options=f"-c search_path={self.test_schema},public"
        )

    @unittest.skipUnless(
        POSTGRES_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real PostgreSQL service is not reachable on {PG_HOST}:{PG_PORT} "
        f"or required drivers/tools (psycopg2, alembic, sqlalchemy) are not installed."
    )
    def test_schema_migrations_and_table_existence(self):
        """Verify Alembic migration reaches head (001_g1_core_schema) and creates all core tables in isolated schema."""
        conn = self._get_admin_connection()
        try:
            with conn.cursor() as cur:
                # 1. Verify alembic_version table is populated with 001_g1_core_schema in test schema
                cur.execute("SELECT version_num FROM alembic_version;")
                row = cur.fetchone()
                self.assertIsNotNone(row, "alembic_version table is empty; migration was not recorded")
                self.assertEqual(row[0], "001_g1_core_schema", f"Expected revision '001_g1_core_schema', got '{row[0]}'")

                # 2. Verify all 10 core tables exist in the isolated test schema
                cur.execute("""
                    SELECT table_name FROM information_schema.tables 
                    WHERE table_schema = %s;
                """, (self.test_schema,))
                tables = {r[0] for r in cur.fetchall()}
                required = {
                    "tenants", "users", "submissions", "upload_sessions",
                    "audio_assets", "pipeline_runs", "stage_executions",
                    "outbox_events", "inbox_events", "audit_events", "alembic_version"
                }
                self.assertTrue(required.issubset(tables), f"Missing tables in schema {self.test_schema}: {required - tables}")
        finally:
            conn.close()

    @unittest.skipUnless(
        POSTGRES_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real PostgreSQL service is not reachable on {PG_HOST}:{PG_PORT}."
    )
    def test_cross_tenant_foreign_key_rejection(self):
        """Verify cross-tenant linkage is rejected with SQLSTATE 23503 (foreign_key_violation)."""
        conn = self._get_admin_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (name) VALUES ('Tenant A') RETURNING id;")
                tenant_a = cur.fetchone()[0]
                cur.execute("INSERT INTO tenants (name) VALUES ('Tenant B') RETURNING id;")
                tenant_b = cur.fetchone()[0]

                cur.execute(
                    "INSERT INTO submissions (tenant_id, student_id) VALUES (%s, 'S100') RETURNING id;",
                    (tenant_a,)
                )
                submission_a = cur.fetchone()[0]

                # Attempt cross-tenant link: Tenant B audio asset referencing Tenant A submission
                try:
                    cur.execute(
                        """
                        INSERT INTO audio_assets (
                            tenant_id, submission_id, object_key, object_version,
                            sha256, byte_size, duration_ms
                        ) VALUES (%s, %s, 'obj-key', 'v1', %s, 1024, 15000);
                        """,
                        (tenant_b, submission_a, 'a' * 64)
                    )
                    self.fail("Cross-tenant foreign key did not reject insert")
                except psycopg2.IntegrityError as e:
                    self.assertEqual(e.pgcode, "23503")
                    if e.diag.constraint_name:
                        self.assertEqual(e.diag.constraint_name, "fk_audio_assets_tenant_submission")
            conn.rollback()
        finally:
            conn.close()

    @unittest.skipUnless(
        POSTGRES_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real PostgreSQL service is not reachable on {PG_HOST}:{PG_PORT}."
    )
    def test_audio_asset_source_fk_same_tenant_and_cross_tenant_rejection(self):
        """Verify source_asset_id allows same-tenant derivation but rejects cross-tenant references."""
        conn = self._get_admin_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (name) VALUES ('Tenant Source A') RETURNING id;")
                tenant_a = cur.fetchone()[0]
                cur.execute("INSERT INTO tenants (name) VALUES ('Tenant Source B') RETURNING id;")
                tenant_b = cur.fetchone()[0]

                cur.execute(
                    "INSERT INTO submissions (tenant_id, student_id) VALUES (%s, 'S_A') RETURNING id;",
                    (tenant_a,)
                )
                sub_a = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO submissions (tenant_id, student_id) VALUES (%s, 'S_B') RETURNING id;",
                    (tenant_b,)
                )
                sub_b = cur.fetchone()[0]

                # Create source audio asset in Tenant A
                cur.execute(
                    """
                    INSERT INTO audio_assets (
                        tenant_id, submission_id, object_key, object_version,
                        sha256, byte_size, duration_ms
                    ) VALUES (%s, %s, 'raw-audio', 'v1', %s, 1024, 15000) RETURNING id;
                    """,
                    (tenant_a, sub_a, '1' * 64)
                )
                source_asset_a = cur.fetchone()[0]

                # 1. Same-tenant derived asset must succeed
                cur.execute(
                    """
                    INSERT INTO audio_assets (
                        tenant_id, submission_id, object_key, object_version,
                        sha256, byte_size, duration_ms, source_asset_id
                    ) VALUES (%s, %s, 'denoised-audio', 'v1', %s, 1024, 15000, %s) RETURNING id;
                    """,
                    (tenant_a, sub_a, '2' * 64, source_asset_a)
                )
                derived_id = cur.fetchone()[0]
                self.assertIsNotNone(derived_id)

                # 2. Cross-tenant derived asset must fail with 23503
                try:
                    cur.execute(
                        """
                        INSERT INTO audio_assets (
                            tenant_id, submission_id, object_key, object_version,
                            sha256, byte_size, duration_ms, source_asset_id
                        ) VALUES (%s, %s, 'cross-audio', 'v1', %s, 1024, 15000, %s);
                        """,
                        (tenant_b, sub_b, '3' * 64, source_asset_a)
                    )
                    self.fail("Cross-tenant source asset reference was not rejected")
                except psycopg2.IntegrityError as e:
                    self.assertEqual(e.pgcode, "23503")
                    if e.diag.constraint_name:
                        self.assertEqual(e.diag.constraint_name, "fk_audio_assets_tenant_source")
            conn.rollback()
        finally:
            conn.close()

    @unittest.skipUnless(
        POSTGRES_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real PostgreSQL service is not reachable on {PG_HOST}:{PG_PORT}."
    )
    def test_audio_asset_source_fk_delete_restrict(self):
        """Verify deleting a source asset referenced by a derived asset is blocked by ON DELETE RESTRICT (23503)."""
        conn = self._get_admin_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (name) VALUES ('Tenant Restrict') RETURNING id;")
                tenant_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO submissions (tenant_id, student_id) VALUES (%s, 'S_R') RETURNING id;",
                    (tenant_id,)
                )
                sub_id = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO audio_assets (
                        tenant_id, submission_id, object_key, object_version,
                        sha256, byte_size, duration_ms
                    ) VALUES (%s, %s, 'source-key', 'v1', %s, 2048, 10000) RETURNING id;
                    """,
                    (tenant_id, sub_id, '4' * 64)
                )
                source_id = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO audio_assets (
                        tenant_id, submission_id, object_key, object_version,
                        sha256, byte_size, duration_ms, source_asset_id
                    ) VALUES (%s, %s, 'derived-key', 'v1', %s, 2048, 10000, %s) RETURNING id;
                    """,
                    (tenant_id, sub_id, '5' * 64, source_id)
                )

                # Deleting source_id must be restricted
                try:
                    cur.execute("DELETE FROM audio_assets WHERE id = %s;", (source_id,))
                    self.fail("ON DELETE RESTRICT did not prevent source asset deletion")
                except psycopg2.IntegrityError as e:
                    self.assertEqual(e.pgcode, "23503")
                    if e.diag.constraint_name:
                        self.assertEqual(e.diag.constraint_name, "fk_audio_assets_tenant_source")
            conn.rollback()
        finally:
            conn.close()

    @unittest.skipUnless(
        POSTGRES_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real PostgreSQL service is not reachable on {PG_HOST}:{PG_PORT}."
    )
    def test_stage_execution_duplicate_revision_rejection(self):
        """Verify UNIQUE (tenant_id, run_id, stage_name, input_revision) is enforced with SQLSTATE 23505."""
        conn = self._get_admin_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (name) VALUES ('Tenant Stage') RETURNING id;")
                tenant_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO submissions (tenant_id, student_id) VALUES (%s, 'S200') RETURNING id;",
                    (tenant_id,)
                )
                sub_id = cur.fetchone()[0]
                cur.execute(
                    """
                    INSERT INTO pipeline_runs (tenant_id, submission_id, config_hash)
                    VALUES (%s, %s, %s) RETURNING id;
                    """,
                    (tenant_id, sub_id, 'b' * 64)
                )
                run_id = cur.fetchone()[0]

                # First execution record
                cur.execute(
                    """
                    INSERT INTO stage_executions (tenant_id, run_id, stage_name, input_revision)
                    VALUES (%s, %s, 'ASR', 1);
                    """,
                    (tenant_id, run_id)
                )

                # Duplicate attempt must fail with 23505
                try:
                    cur.execute(
                        """
                        INSERT INTO stage_executions (tenant_id, run_id, stage_name, input_revision)
                        VALUES (%s, %s, 'ASR', 1);
                        """,
                        (tenant_id, run_id)
                    )
                    self.fail("Duplicate stage execution did not raise unique constraint violation")
                except psycopg2.IntegrityError as e:
                    self.assertEqual(e.pgcode, "23505")
                    if e.diag.constraint_name:
                        self.assertEqual(e.diag.constraint_name, "uq_stage_tenant_run_stage_revision")
            conn.rollback()
        finally:
            conn.close()

    @unittest.skipUnless(
        POSTGRES_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real PostgreSQL service is not reachable on {PG_HOST}:{PG_PORT}."
    )
    def test_inbox_deduplication_constraint(self):
        """Verify UNIQUE (tenant_id, consumer_name, event_id) prevents double processing with SQLSTATE 23505."""
        import uuid
        conn = self._get_admin_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (name) VALUES ('Tenant Inbox') RETURNING id;")
                tenant_id = cur.fetchone()[0]
                event_id = uuid.uuid4()

                cur.execute(
                    """
                    INSERT INTO inbox_events (tenant_id, consumer_name, event_id)
                    VALUES (%s, 'asr_worker', %s);
                    """,
                    (tenant_id, event_id)
                )

                try:
                    cur.execute(
                        """
                        INSERT INTO inbox_events (tenant_id, consumer_name, event_id)
                        VALUES (%s, 'asr_worker', %s);
                        """,
                        (tenant_id, event_id)
                    )
                    self.fail("Duplicate inbox event was not rejected")
                except psycopg2.IntegrityError as e:
                    self.assertEqual(e.pgcode, "23505")
                    if e.diag.constraint_name:
                        self.assertEqual(e.diag.constraint_name, "uq_inbox_tenant_consumer_event")
            conn.rollback()
        finally:
            conn.close()

    @unittest.skipUnless(
        POSTGRES_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real PostgreSQL service is not reachable on {PG_HOST}:{PG_PORT}."
    )
    def test_audit_event_delete_restrict_on_tenant(self):
        """Verify audit_events ON DELETE RESTRICT prevents silent cascading deletion (SQLSTATE 23503)."""
        import uuid
        conn = self._get_admin_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO tenants (name) VALUES ('Audit Tenant') RETURNING id;")
                tenant_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO users (tenant_id, email, role) VALUES (%s, 'admin@seap.edu', 'ADMIN') RETURNING id;",
                    (tenant_id,)
                )
                user_id = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO audit_events (
                        tenant_id, actor_id, resource_id, action, new_revision, trace_id
                    ) VALUES (%s, %s, %s, 'SUBMISSION_VERIFIED', 1, 'tr-001');
                    """,
                    (tenant_id, user_id, uuid.uuid4())
                )

                try:
                    cur.execute("DELETE FROM tenants WHERE id = %s;", (tenant_id,))
                    self.fail("Deleting tenant with audit events was not blocked by ON DELETE RESTRICT")
                except psycopg2.IntegrityError as e:
                    self.assertEqual(e.pgcode, "23503")
                    if e.diag.constraint_name:
                        self.assertEqual(e.diag.constraint_name, "fk_audit_events_tenant")
            conn.rollback()
        finally:
            conn.close()

    @unittest.skipUnless(
        POSTGRES_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real PostgreSQL service is not reachable on {PG_HOST}:{PG_PORT}."
    )
    def test_least_privilege_seap_app_user_permissions(self):
        """
        Verify seap_app_user permissions:
        - Operational DML works on business tables (tenants, submissions).
        - Audit INSERT and SELECT succeed.
        - Audit UPDATE, DELETE, and TRUNCATE are strictly denied with SQLSTATE 42501.
        """
        import uuid
        conn = self._get_app_connection()
        try:
            with conn.cursor() as cur:
                # 1. Operational DML works
                cur.execute("INSERT INTO tenants (name) VALUES ('App Perm Tenant') RETURNING id;")
                tenant_id = cur.fetchone()[0]

                cur.execute(
                    "INSERT INTO submissions (tenant_id, student_id) VALUES (%s, 'ST_007') RETURNING id;",
                    (tenant_id,)
                )
                sub_id = cur.fetchone()[0]
                self.assertIsNotNone(sub_id)

                cur.execute("SELECT id FROM submissions WHERE id = %s;", (sub_id,))
                self.assertEqual(cur.fetchone()[0], sub_id)

                # Create user for audit actor
                cur.execute(
                    "INSERT INTO users (tenant_id, email, role) VALUES (%s, 'app@seap.edu', 'INSTRUCTOR') RETURNING id;",
                    (tenant_id,)
                )
                actor_id = cur.fetchone()[0]

                # 2. Audit INSERT works
                cur.execute(
                    """
                    INSERT INTO audit_events (
                        tenant_id, actor_id, resource_id, action, new_revision, trace_id
                    ) VALUES (%s, %s, %s, 'EVAL_CREATED', 1, 'tr-app-01') RETURNING id;
                    """,
                    (tenant_id, actor_id, sub_id)
                )
                audit_id = cur.fetchone()[0]
                self.assertIsNotNone(audit_id)

                # 3. Audit SELECT works
                cur.execute("SELECT action FROM audit_events WHERE id = %s;", (audit_id,))
                self.assertEqual(cur.fetchone()[0], "EVAL_CREATED")

                # 4. Audit UPDATE must fail with 42501 (insufficient_privilege)
                try:
                    cur.execute("UPDATE audit_events SET action = 'TAMPERED' WHERE id = %s;", (audit_id,))
                    self.fail("App user was able to UPDATE audit_events")
                except psycopg2.Error as e:
                    self.assertEqual(e.pgcode, "42501")
                conn.rollback()

                # 5. Audit DELETE must fail with 42501
                try:
                    cur.execute("DELETE FROM audit_events WHERE id = %s;", (audit_id,))
                    self.fail("App user was able to DELETE from audit_events")
                except psycopg2.Error as e:
                    self.assertEqual(e.pgcode, "42501")
                conn.rollback()

                # 6. Audit TRUNCATE must fail with 42501
                try:
                    cur.execute("TRUNCATE TABLE audit_events;")
                    self.fail("App user was able to TRUNCATE audit_events")
                except psycopg2.Error as e:
                    self.assertEqual(e.pgcode, "42501")
                conn.rollback()
        finally:
            conn.close()


class TestRabbitMQIntegration(unittest.TestCase):
    """
    Live RabbitMQ integration tests against isolated test vhost.
    Verifies live AMQP broker connection and transient exclusive queue declaration
    using py-amqp 5.2.0 discrete parameter specification (host, userid, password, virtual_host).
    CRITICAL: Does NOT test Celery outbox dispatching (scheduled for G1.6).
    Never mocked. Skipped with NOT RUN when runtime is unavailable.
    """

    @unittest.skipUnless(
        RABBITMQ_AVAILABLE,
        f"NOT RUN (BLOCKED BY RUNTIME): Real RabbitMQ service is not reachable on {RABBIT_HOST}:{RABBIT_PORT} "
        f"or amqp library is not installed."
    )
    def test_live_rabbitmq_broker_connection_and_transient_queue(self):
        """Verify real AMQP broker connection and transient test queue declaration with py-amqp 5.2.0."""
        import amqp
        params = parse_amqp_connection_params(TEST_CELERY_BROKER_URL)
        conn = amqp.Connection(
            host=params["host"],
            userid=params["userid"],
            password=params["password"],
            virtual_host=params["virtual_host"],
            connect_timeout=5.0
        )
        try:
            conn.connect()
            self.assertTrue(conn.connected)
            channel = conn.channel()
            # Declare transient test queue
            queue_name, _, _ = channel.queue_declare("test_integration_ping", exclusive=True, auto_delete=True)
            self.assertEqual(queue_name, "test_integration_ping")
            channel.close()
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
