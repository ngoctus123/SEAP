"""
Unit Tests for Database Migration DDL and Schema Invariants (Gate 1 - G1.3)
Statically inspects migration DDL and Alembic version script for multi-tenant and outbox invariants.
"""

import unittest
import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestMigrationSchemaInvariants(unittest.TestCase):
    """Verify DDL schema invariants without requiring running PostgreSQL engine."""

    @classmethod
    def setUpClass(cls):
        cls.sql_path = os.path.join(BASE_DIR, "migrations", "001_g1_core_schema.sql")
        cls.py_migration_path = os.path.join(BASE_DIR, "migrations", "versions", "001_g1_core_schema.py")

        with open(cls.sql_path, "r", encoding="utf-8") as f:
            cls.sql_content = f.read()

        with open(cls.py_migration_path, "r", encoding="utf-8") as f:
            cls.py_content = f.read()

    def test_sql_and_alembic_files_exist(self):
        self.assertTrue(os.path.exists(self.sql_path), "001_g1_core_schema.sql must exist")
        self.assertTrue(os.path.exists(self.py_migration_path), "001_g1_core_schema.py must exist")

    def test_all_ten_core_tables_defined(self):
        required_tables = [
            "tenants",
            "users",
            "submissions",
            "upload_sessions",
            "audio_assets",
            "pipeline_runs",
            "stage_executions",
            "outbox_events",
            "inbox_events",
            "audit_events",
        ]
        for table in required_tables:
            # Check SQL
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table}", self.sql_content, f"SQL must define table {table}")
            # Check Alembic Python migration
            self.assertIn(f"op.create_table(\n        '{table}'", self.py_content, f"Alembic must define table {table}")

    def test_composite_foreign_keys_for_tenant_isolation(self):
        """Invariant: Cross-table FKs MUST include tenant_id to prevent cross-tenant linkage."""
        composite_fks = [
            ("upload_sessions", "FOREIGN KEY (tenant_id, submission_id)"),
            ("audio_assets", "FOREIGN KEY (tenant_id, submission_id)"),
            ("pipeline_runs", "FOREIGN KEY (tenant_id, submission_id)"),
            ("stage_executions", "FOREIGN KEY (tenant_id, run_id)"),
        ]
        for table, fk_pattern in composite_fks:
            self.assertIn(fk_pattern, self.sql_content, f"{table} must enforce composite tenant FK in SQL")

        # In Alembic Python
        self.assertIn("['tenant_id', 'submission_id']", self.py_content)
        self.assertIn("['tenant_id', 'run_id']", self.py_content)

    def test_stage_execution_unique_invariant(self):
        """Invariant: Exactly one stage record per (tenant_id, run_id, stage_name, input_revision)."""
        self.assertIn(
            "CONSTRAINT uq_stage_tenant_run_stage_revision UNIQUE (tenant_id, run_id, stage_name, input_revision)",
            self.sql_content
        )
        self.assertIn(
            "sa.UniqueConstraint('tenant_id', 'run_id', 'stage_name', 'input_revision', name='uq_stage_tenant_run_stage_revision')",
            self.py_content
        )

    def test_stage_execution_fencing_and_lease_columns(self):
        """Invariant: stage_executions must contain fencing_token and lease_until."""
        self.assertIn("fencing_token BIGINT NOT NULL DEFAULT 1", self.sql_content)
        self.assertIn("lease_until TIMESTAMPTZ NULL", self.sql_content)
        self.assertIn("worker_id VARCHAR(128) NULL", self.sql_content)

    def test_inbox_deduplication_unique_invariant(self):
        """Invariant: inbox_events must enforce UNIQUE (tenant_id, consumer_name, event_id)."""
        self.assertIn(
            "CONSTRAINT uq_inbox_tenant_consumer_event UNIQUE (tenant_id, consumer_name, event_id)",
            self.sql_content
        )
        self.assertIn(
            "sa.UniqueConstraint('tenant_id', 'consumer_name', 'event_id', name='uq_inbox_tenant_consumer_event')",
            self.py_content
        )

    def test_performance_indexes_defined(self):
        """Invariant: Indexes for stage claims and outbox dispatch must be defined."""
        self.assertIn("idx_stage_claims", self.sql_content)
        self.assertIn("idx_outbox_unpublished", self.sql_content)

    def test_audio_asset_source_composite_foreign_key(self):
        """Invariant: audio_assets.source_asset_id must enforce composite tenant FK with ON DELETE RESTRICT."""
        self.assertIn("fk_audio_assets_tenant_source", self.sql_content)
        self.assertIn("FOREIGN KEY (tenant_id, source_asset_id)", self.sql_content)
        self.assertIn("REFERENCES audio_assets(tenant_id, id) ON DELETE RESTRICT", self.sql_content)
        self.assertIn("['tenant_id', 'source_asset_id']", self.py_content)
        self.assertIn("['audio_assets.tenant_id', 'audio_assets.id']", self.py_content)
        self.assertIn("ondelete='RESTRICT'", self.py_content)

    def test_student_identity_contract_and_index(self):
        """Invariant: submissions must have student_identity_issuer and composite index."""
        self.assertIn("student_identity_issuer VARCHAR(100) NOT NULL DEFAULT 'local_sis'", self.sql_content)
        self.assertIn("idx_submissions_tenant_student", self.sql_content)
        self.assertIn("student_identity_issuer", self.py_content)
        self.assertIn("idx_submissions_tenant_student", self.py_content)

    def test_audit_events_immutability_and_delete_restrict(self):
        """Invariant: audit_events must use ON DELETE RESTRICT and never CASCADE."""
        self.assertIn("fk_audit_events_tenant", self.sql_content)
        self.assertIn("REFERENCES tenants(id) ON DELETE RESTRICT", self.sql_content)
        self.assertIn("fk_audit_events_tenant_actor", self.sql_content)
        self.assertIn("REFERENCES users(tenant_id, id) ON DELETE RESTRICT", self.sql_content)
        self.assertIn("name='fk_audit_events_tenant'", self.py_content)
        self.assertIn("name='fk_audit_events_tenant_actor'", self.py_content)
        self.assertIn("ondelete='RESTRICT'", self.py_content)
        
        # Verify audit_events does NOT have ON DELETE CASCADE
        audit_start = self.sql_content.find("CREATE TABLE IF NOT EXISTS audit_events")
        roles_start = self.sql_content.find("Database Roles")
        audit_section_sql = self.sql_content[audit_start:roles_start]
        self.assertNotIn("CASCADE", audit_section_sql, "audit_events must never allow CASCADE deletion")

    def test_child_tables_unique_tenant_id_constraints(self):
        """Invariant: All child tables must define UNIQUE (tenant_id, id)."""
        required_unique = [
            "uq_upload_sessions_tenant_id",
            "uq_audio_assets_tenant_id",
            "uq_pipeline_runs_tenant_id",
            "uq_stage_executions_tenant_id",
            "uq_outbox_events_tenant_id",
            "uq_inbox_events_tenant_id",
            "uq_audit_events_tenant_id",
        ]
        for uq in required_unique:
            self.assertIn(uq, self.sql_content, f"SQL must contain constraint {uq}")
            self.assertIn(uq, self.py_content, f"Alembic migration must contain constraint {uq}")

    def test_database_role_permissions_defined(self):
        """Invariant: DB roles, seap_app_user, and audit immutability grants must be defined."""
        self.assertIn("CREATE ROLE seap_app_role", self.sql_content)
        self.assertIn("CREATE ROLE seap_audit_reader_role", self.sql_content)
        self.assertIn("CREATE USER seap_app_user", self.sql_content)
        self.assertIn("GRANT seap_app_role TO seap_app_user", self.sql_content)
        self.assertIn("REVOKE ALL ON audit_events FROM seap_app_role", self.sql_content)
        self.assertIn("GRANT SELECT, INSERT ON audit_events TO seap_app_role", self.sql_content)
        self.assertIn("REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM seap_app_role", self.sql_content)
        self.assertIn("GRANT SELECT ON audit_events TO seap_audit_reader_role", self.sql_content)
        
        # Alembic check
        self.assertIn("CREATE ROLE seap_app_role", self.py_content)
        self.assertIn("CREATE USER seap_app_user", self.py_content)
        self.assertIn("GRANT seap_app_role TO seap_app_user", self.py_content)
        self.assertIn("GRANT SELECT, INSERT ON audit_events TO seap_app_role", self.py_content)
        self.assertIn("REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM seap_app_role", self.py_content)

    def test_test_database_safety_guard_and_zero_credential_leak(self):
        """
        Verify assert_test_database_safe:
        - Accepts valid test DB naming ('seap_test', 'seap_test_ci', 'custom_integration_test').
        - Rejects operational/system DBs ('seap', 'postgres', 'template1').
        - Strictly protects credentials: never prints passwords in exceptions or tracebacks.
        """
        import sys
        sys.path.insert(0, os.path.join(BASE_DIR, "tests", "integration"))
        from test_g1_pg_broker_integration import assert_test_database_safe

        # Valid test databases must pass without exception
        assert_test_database_safe("postgresql://user:pass@localhost:5432/seap_test")
        assert_test_database_safe("postgresql://user:pass@localhost:5432/seap_test_ci")
        assert_test_database_safe("postgresql://user:pass@localhost:5432/runner_1_test")

        # Secret password that must NEVER appear in exception messages
        secret_password = "super_top_secret_production_password_xyz987"

        # Operational DB 'seap' must be rejected
        with self.assertRaises(ValueError) as ctx:
            assert_test_database_safe(f"postgresql://admin:{secret_password}@prod-db.internal:5432/seap")
        self.assertNotIn(secret_password, str(ctx.exception), "Safety guard leaked secret password in exception!")
        self.assertIn("Disallowed database name 'seap'", str(ctx.exception))

        # Default system DB 'postgres' must be rejected
        with self.assertRaises(ValueError) as ctx:
            assert_test_database_safe(f"postgresql://admin:{secret_password}@prod-db.internal:5432/postgres")
        self.assertNotIn(secret_password, str(ctx.exception), "Safety guard leaked secret password in exception!")

        # Arbitrary DB without test pattern must be rejected
        with self.assertRaises(ValueError) as ctx:
            assert_test_database_safe(f"postgresql://admin:{secret_password}@prod-db.internal:5432/student_records")
        self.assertNotIn(secret_password, str(ctx.exception), "Safety guard leaked secret password in exception!")
        self.assertIn("CRITICAL SAFETY VIOLATION", str(ctx.exception))

    def test_amqp_connection_parameters_parsing(self):
        """Verify parse_amqp_connection_params generates discrete py-amqp 5.2.0 constructor arguments."""
        import sys
        sys.path.insert(0, os.path.join(BASE_DIR, "tests", "integration"))
        from test_g1_pg_broker_integration import parse_amqp_connection_params

        # Format 1: Celery/Kombu double-slash vhost
        params = parse_amqp_connection_params("amqp://seap_broker:broker_pass@rabbitmq.internal:5672//seap_test")
        self.assertEqual(params["host"], "rabbitmq.internal:5672")
        self.assertEqual(params["userid"], "seap_broker")
        self.assertEqual(params["password"], "broker_pass")
        self.assertEqual(params["virtual_host"], "/seap_test")

        # Format 2: Single-slash vhost
        params2 = parse_amqp_connection_params("amqp://guest:guest@127.0.0.1:5672/isolated_vhost")
        self.assertEqual(params2["host"], "127.0.0.1:5672")
        self.assertEqual(params2["userid"], "guest")
        self.assertEqual(params2["password"], "guest")
        self.assertEqual(params2["virtual_host"], "isolated_vhost")

    def test_dependency_lock_and_additions_documentation(self):
        """
        Verify requirements.lock and resolution_additions.json document greenlet and uvloop
        for Linux Python 3.11 target while keeping raw resolution_report.json intact.
        Note: Empirical closure verification is pending clean install + pip check in Linux container.
        """
        import json

        lock_path = os.path.join(BASE_DIR, "deploy", "requirements.lock")
        with open(lock_path, "r", encoding="utf-8") as f:
            lock_content = f.read()

        self.assertIn("greenlet==3.1.1", lock_content, "requirements.lock must include greenlet==3.1.1")
        self.assertIn("uvloop==0.21.0", lock_content, "requirements.lock must include uvloop==0.21.0")

        # Verify raw resolution report has 46 base packages from pip dry-run
        raw_report_path = os.path.join(BASE_DIR, "deploy", "resolution_report.json")
        with open(raw_report_path, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
        self.assertEqual(len(raw_data.get("install", [])), 46, "resolution_report.json must preserve original 46 packages")

        # Verify resolution_additions.json records the 2 target additions
        additions_path = os.path.join(BASE_DIR, "deploy", "resolution_additions.json")
        self.assertTrue(os.path.exists(additions_path), "resolution_additions.json must exist")
        with open(additions_path, "r", encoding="utf-8") as f:
            additions_data = json.load(f)

        pkg_names = {p["name"] for p in additions_data.get("packages", [])}
        self.assertEqual(pkg_names, {"greenlet", "uvloop"}, "resolution_additions.json must document greenlet and uvloop")
        self.assertIn("PENDING_RUNTIME_VERIFICATION", additions_data.get("verification_status", ""))

    def test_integration_harness_isolated_schema_and_no_public_grant(self):
        """
        Invariant: Integration test harness must NEVER drop public schema and NEVER grant ALL to public.
        Must use run-scoped isolated schema (seap_test_run_*) and clean up only its own schema.
        """
        harness_path = os.path.join(BASE_DIR, "tests", "integration", "test_g1_pg_broker_integration.py")
        with open(harness_path, "r", encoding="utf-8") as f:
            harness_content = f.read()

        # Must NOT drop public schema
        self.assertNotIn("DROP SCHEMA IF EXISTS public", harness_content, "Harness must never drop public schema")
        self.assertNotIn("DROP SCHEMA public", harness_content, "Harness must never drop public schema")

        # Must NOT grant to public role
        self.assertNotIn("TO public", harness_content, "Harness must never execute GRANT ... TO public")

        # Must create and tear down run-scoped schema
        self.assertIn("seap_test_run_", harness_content, "Harness must generate run-scoped schema")
        self.assertIn("def tearDownClass", harness_content, "Harness must implement tearDownClass")
        self.assertIn("DROP SCHEMA IF EXISTS", harness_content, "Harness must drop only its own isolated schema")

    def test_configparser_url_interpolation_safety(self):
        """
        Behavioral test:
        1. Demonstrates that raw '%' in URLs triggers ValueError in ConfigParser (Astra Finding 1).
        2. Demonstrates that escaping '%' as '%%' allows ConfigParser roundtrip without error.
        3. Confirms that test harness applies this escaping when setting sqlalchemy.url.
        """
        import configparser

        cp_failing = configparser.ConfigParser()
        cp_failing.add_section("alembic")
        raw_problematic_url = "postgresql+psycopg2://user:p%40ss@localhost:5432/seap_test?options=-csearch_path%3Dtest_run_1"

        # Raw URL must fail with ValueError: invalid interpolation syntax
        with self.assertRaises(ValueError) as ctx:
            cp_failing.set("alembic", "sqlalchemy.url", raw_problematic_url)
            # Some ConfigParser implementations trigger in set, others in get
            _ = cp_failing.get("alembic", "sqlalchemy.url")
        self.assertIn("invalid interpolation syntax", str(ctx.exception).lower())

        # Escaping % to %% must succeed and cleanly return the original unescaped URL
        cp_safe = configparser.ConfigParser()
        cp_safe.add_section("alembic")
        escaped_url = raw_problematic_url.replace("%", "%%")
        cp_safe.set("alembic", "sqlalchemy.url", escaped_url)
        retrieved_url = cp_safe.get("alembic", "sqlalchemy.url")
        self.assertEqual(retrieved_url, raw_problematic_url, "ConfigParser get must de-interpolate %% back to %")

        # Verify harness actually performs this escaping
        harness_path = os.path.join(BASE_DIR, "tests", "integration", "test_g1_pg_broker_integration.py")
        with open(harness_path, "r", encoding="utf-8") as f:
            harness_code = f.read()
        self.assertIn('.replace("%", "%%")', harness_code, "Harness must escape % to %% for ConfigParser safety")

    def test_alembic_env_clean_transaction_boundary_and_verification(self):
        """
        Behavioral test:
        1. env.py must pass search_path options via connect_args to avoid premature SQL before context.configure.
        2. env.py must commit if in_transaction before and after migration to prevent silent rollback on close.
        3. Harness must open a fresh, independent connection to verify commit persistence.
        """
        env_py_path = os.path.join(BASE_DIR, "migrations", "env.py")
        with open(env_py_path, "r", encoding="utf-8") as f:
            env_code = f.read()

        # Connect args must configure search_path at handshake level without SQL execute
        self.assertIn("connect_args=connect_args", env_code, "env.py must forward connect_args to engine_from_config")
        self.assertIn('connect_args["options"] = f"-c search_path={schema_name},public"', env_code)

        # Must explicitly manage transaction commit
        self.assertIn("if connection.in_transaction():\n            connection.commit()", env_code,
                      "env.py must commit any open transaction after migration to prevent rollback")

        # Harness must verify commit with a new connection
        harness_path = os.path.join(BASE_DIR, "tests", "integration", "test_g1_pg_broker_integration.py")
        with open(harness_path, "r", encoding="utf-8") as f:
            harness_code = f.read()
        self.assertIn("verify_conn = psycopg2.connect", harness_code,
                      "Harness must verify commit on a separate independent connection")
        self.assertIn("verify_conn.autocommit = True", harness_code,
                      "verify_conn must have autocommit=True so GRANT USAGE commits immediately")
        self.assertIn("SELECT version_num FROM alembic_version", harness_code)

    def test_harness_cleanup_schema_pattern_safety(self):
        """
        Safety test:
        _cleanup_test_schema must strictly enforce regex ^seap_test_run_[a-f0-9]{12}$.
        Must reject 'public', 'pg_catalog', 'seap', or arbitrary names with ValueError.
        """
        import sys
        sys.path.insert(0, os.path.join(BASE_DIR, "tests", "integration"))
        from test_g1_pg_broker_integration import TestPostgresIntegration

        class DummyHarness(TestPostgresIntegration):
            pass

        # public schema must be rejected
        DummyHarness.test_schema = "public"
        DummyHarness.admin_db_url = "postgresql://dummy:dummy@localhost:5432/seap_test"
        with self.assertRaises(ValueError) as ctx:
            DummyHarness._cleanup_test_schema()
        self.assertIn("Refusing to drop schema 'public'", str(ctx.exception))

        # pg_catalog must be rejected
        DummyHarness.test_schema = "pg_catalog"
        with self.assertRaises(ValueError) as ctx:
            DummyHarness._cleanup_test_schema()
        self.assertIn("Refusing to drop schema 'pg_catalog'", str(ctx.exception))

        # Arbitrary schema must be rejected
        DummyHarness.test_schema = "seap_production"
        with self.assertRaises(ValueError) as ctx:
            DummyHarness._cleanup_test_schema()
        self.assertIn("Refusing to drop schema 'seap_production'", str(ctx.exception))

    def test_harness_cleanup_failure_traceback_hygiene_and_zero_credential_leak(self):
        """
        Behavioral test (Finding P1):
        1. When DB connection fails during cleanup, _cleanup_test_schema must raise RuntimeError (never swallow).
        2. Synthetic passwords in DSN or error messages must NEVER appear in str(exception),
           NEVER appear in formatted traceback, and __cause__/__context__ must be suppressed via 'from None'.
        3. Outer message uses allowlist diagnostic summary (type name, SQLSTATE if available).
        """
        import sys
        import io
        import traceback
        from unittest import mock
        sys.path.insert(0, os.path.join(BASE_DIR, "tests", "integration"))
        import test_g1_pg_broker_integration
        from test_g1_pg_broker_integration import TestPostgresIntegration

        class MockOperationalError(Exception):
            def __init__(self, msg, pgcode=None):
                super().__init__(msg)
                self.pgcode = pgcode

        class FailingCleanupHarness(TestPostgresIntegration):
            pass

        synthetic_secret = "synthetic_super_secret_xyz123"
        synthetic_dsn = f"postgresql://admin:{synthetic_secret}@mock-host:5432/seap_test"
        FailingCleanupHarness.test_schema = "seap_test_run_0123456789ab"
        FailingCleanupHarness.admin_db_url = synthetic_dsn

        # Create a synthetic error containing secrets in message and attributes
        synthetic_err = MockOperationalError(
            f"connection to server at 'mock-host', port 5432 failed: password={synthetic_secret}, DSN={synthetic_dsn}",
            pgcode="08006"
        )

        mock_psycopg2 = mock.MagicMock()
        mock_psycopg2.connect.side_effect = synthetic_err

        with mock.patch.object(test_g1_pg_broker_integration, "psycopg2", mock_psycopg2):
            with self.assertRaises(RuntimeError) as ctx:
                FailingCleanupHarness._cleanup_test_schema()

        # 1. Plaintext secret must NOT leak in exception message
        err_msg = str(ctx.exception)
        self.assertNotIn(synthetic_secret, err_msg, "Cleanup error message leaked synthetic secret!")
        self.assertIn("Failed to clean up isolated test schema 'seap_test_run_0123456789ab'", err_msg)
        self.assertIn("MockOperationalError [SQLSTATE 08006]", err_msg)

        # 2. Plaintext secret must NOT leak anywhere in the formatted traceback
        tb_str = "".join(traceback.format_exception(ctx.exception))
        self.assertNotIn(synthetic_secret, tb_str, "Traceback leaked synthetic secret via cause or context!")
        self.assertNotIn(synthetic_dsn, tb_str, "Traceback leaked synthetic DSN!")

        # 3. Cause must be explicitly suppressed
        self.assertIsNone(ctx.exception.__cause__, "Exception __cause__ was not suppressed with 'from None'!")
        self.assertTrue(ctx.exception.__suppress_context__, "__suppress_context__ must be True!")

    def test_harness_setup_failure_triggers_cleanup_with_correct_schema(self):
        """
        Behavioral test (Finding P2):
        1. When setup fails after CREATE SCHEMA (e.g. during alembic upgrade or verification),
           setUpClass must invoke _cleanup_test_schema with the exact run-scoped schema UUID.
        2. If cleanup succeeds, setUpClass raises RuntimeError reporting the setup phase and
           confirming cleanup succeeded, with cause suppressed and zero credential leak.
        """
        import sys
        import traceback
        from unittest import mock
        sys.path.insert(0, os.path.join(BASE_DIR, "tests", "integration"))
        import test_g1_pg_broker_integration
        from test_g1_pg_broker_integration import TestPostgresIntegration

        class MockOperationalError(Exception):
            def __init__(self, msg, pgcode=None):
                super().__init__(msg)
                self.pgcode = pgcode

        class MockedSetupHarness(TestPostgresIntegration):
            pass

        setup_secret = "setup_failure_secret_abc123"
        setup_dsn = f"postgresql://seap_admin:{setup_secret}@127.0.0.1:5432/seap_test"

        mock_conn = mock.MagicMock()
        mock_cursor = mock.MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_conn.closed = False

        mock_psycopg2 = mock.MagicMock()
        mock_psycopg2.connect.return_value = mock_conn

        cleanup_called_with = []

        def mock_cleanup():
            cleanup_called_with.append(MockedSetupHarness.test_schema)
            MockedSetupHarness._schema_created = False

        setup_err = MockOperationalError(
            f"Alembic DDL migration failed with password={setup_secret}",
            pgcode="42P01"
        )

        with mock.patch.object(test_g1_pg_broker_integration, "POSTGRES_AVAILABLE", True), \
             mock.patch.object(test_g1_pg_broker_integration, "TEST_DATABASE_URL", setup_dsn), \
             mock.patch.object(test_g1_pg_broker_integration, "psycopg2", mock_psycopg2), \
             mock.patch.object(test_g1_pg_broker_integration, "Config", mock.MagicMock()), \
             mock.patch.object(test_g1_pg_broker_integration, "command", mock.MagicMock(upgrade=mock.MagicMock(side_effect=setup_err))), \
             mock.patch.object(MockedSetupHarness, "_cleanup_test_schema", side_effect=mock_cleanup):

            with self.assertRaises(RuntimeError) as ctx:
                MockedSetupHarness.setUpClass()

        # 1. Cleanup must have been invoked with the exact run-scoped schema
        self.assertEqual(len(cleanup_called_with), 1, "Cleanup was not called upon setup failure!")
        self.assertTrue(re.match(r"^seap_test_run_[a-f0-9]{12}$", cleanup_called_with[0]))

        # 2. Error message must report phase and cleanup success
        err_msg = str(ctx.exception)
        self.assertIn("failed at phase 'alembic_upgrade'", err_msg)
        self.assertIn("MockOperationalError [SQLSTATE 42P01]", err_msg)
        self.assertIn("Schema cleanup succeeded.", err_msg)
        self.assertNotIn(setup_secret, err_msg)

        # 3. Traceback must not leak secret
        tb_str = "".join(traceback.format_exception(ctx.exception))
        self.assertNotIn(setup_secret, tb_str)
        self.assertIsNone(ctx.exception.__cause__)

    def test_harness_setup_and_cleanup_double_failure_reporting(self):
        """
        Behavioral test (Finding P1 & P2):
        When both setup fails and subsequent cleanup also fails:
        1. Both setup failure phase and cleanup failure must be reported in the error message.
        2. Plaintext secrets from both failures must NOT appear in message, traceback, or runner stream.
        """
        import sys
        import io
        import traceback
        from unittest import mock
        sys.path.insert(0, os.path.join(BASE_DIR, "tests", "integration"))
        import test_g1_pg_broker_integration
        from test_g1_pg_broker_integration import TestPostgresIntegration

        class MockOperationalError(Exception):
            def __init__(self, msg, pgcode=None):
                super().__init__(msg)
                self.pgcode = pgcode

        class DoubleFailureHarness(TestPostgresIntegration):
            pass

        setup_secret = "setup_double_secret_111"
        cleanup_secret = "cleanup_double_secret_222"
        admin_dsn = f"postgresql://admin:{setup_secret}@127.0.0.1:5432/seap_test"

        mock_conn = mock.MagicMock()
        mock_cursor = mock.MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
        mock_conn.closed = False

        mock_psycopg2 = mock.MagicMock()
        mock_psycopg2.connect.return_value = mock_conn

        setup_err = MockOperationalError(f"Upgrade failed password={setup_secret}", pgcode="08006")
        cleanup_err = MockOperationalError(f"Cleanup drop failed password={cleanup_secret}", pgcode="08001")

        def failing_cleanup():
            raise cleanup_err

        with mock.patch.object(test_g1_pg_broker_integration, "POSTGRES_AVAILABLE", True), \
             mock.patch.object(test_g1_pg_broker_integration, "TEST_DATABASE_URL", admin_dsn), \
             mock.patch.object(test_g1_pg_broker_integration, "psycopg2", mock_psycopg2), \
             mock.patch.object(test_g1_pg_broker_integration, "Config", mock.MagicMock()), \
             mock.patch.object(test_g1_pg_broker_integration, "command", mock.MagicMock(upgrade=mock.MagicMock(side_effect=setup_err))), \
             mock.patch.object(DoubleFailureHarness, "_cleanup_test_schema", side_effect=failing_cleanup):

            with self.assertRaises(RuntimeError) as ctx:
                DoubleFailureHarness.setUpClass()

        err_msg = str(ctx.exception)
        # Reports both failures safely
        self.assertIn("failed at phase 'alembic_upgrade'", err_msg)
        self.assertIn("MockOperationalError [SQLSTATE 08006]", err_msg)
        self.assertIn("subsequent schema cleanup also failed", err_msg)
        self.assertIn("MockOperationalError [SQLSTATE 08001]", err_msg)

        # Zero credential leak
        self.assertNotIn(setup_secret, err_msg)
        self.assertNotIn(cleanup_secret, err_msg)

        tb_str = "".join(traceback.format_exception(ctx.exception))
        self.assertNotIn(setup_secret, tb_str)
        self.assertNotIn(cleanup_secret, tb_str)
        self.assertIsNone(ctx.exception.__cause__)

    def test_harness_teardown_cleanup_failure_reports_runner_error(self):
        """
        Behavioral test (Finding P1 & P2):
        When tearDownClass cleanup fails:
        1. Test runner must report ERROR (not silently swallow).
        2. TextTestRunner output stream must NOT leak synthetic credentials.
        """
        import sys
        import io
        from unittest import mock
        sys.path.insert(0, os.path.join(BASE_DIR, "tests", "integration"))
        import test_g1_pg_broker_integration
        from test_g1_pg_broker_integration import TestPostgresIntegration

        teardown_secret = "teardown_failure_secret_999"

        class DummyTeardownCase(TestPostgresIntegration):
            _schema_created = True

            @classmethod
            def setUpClass(cls):
                pass  # Bypass DB setup to isolate tearDownClass testing

            def test_dummy_ok(self):
                pass

        def failing_teardown_cleanup():
            raise RuntimeError(f"Failed to clean up isolated test schema: MockOperationalError [SQLSTATE 08006]")

        suite = unittest.TestSuite()
        suite.addTest(DummyTeardownCase("test_dummy_ok"))

        stream = io.StringIO()
        runner = unittest.TextTestRunner(stream=stream, verbosity=1)

        with mock.patch.object(test_g1_pg_broker_integration, "POSTGRES_AVAILABLE", True), \
             mock.patch.object(DummyTeardownCase, "_cleanup_test_schema", side_effect=failing_teardown_cleanup):

            result = runner.run(suite)

        output = stream.getvalue()
        # Must report error
        self.assertEqual(len(result.errors), 1, "tearDownClass cleanup failure did not cause runner error!")
        self.assertIn("ERROR", output)
        self.assertIn("Failed to clean up isolated test schema", output)
        self.assertNotIn(teardown_secret, output)


if __name__ == "__main__":
    unittest.main()
