"""PostgreSQL integration tests for migration 007 using an isolated schema."""

import os
import re
import unittest
import uuid
from decimal import Decimal
from pathlib import Path

import psycopg2
from psycopg2 import errors
from alembic import command
from alembic.config import Config


ROOT = Path(__file__).resolve().parents[2]
BASE_REVISION = "006_flr_run02c_provenance_hardening"
REVISION = "007_rubric_levels_rules_and_reports"
APP_ROLE = os.getenv("SEAP_TEST_APP_ROLE", "seap_app_role")
ADMIN_URL = (
    os.getenv("SEAP_TEST_ADMIN_URL")
    or os.getenv("TEST_DATABASE_URL")
    or "postgresql://seap_admin:seap_secure_dev_password_only@127.0.0.1:5432/seap_test"
)
APP_URL = (
    os.getenv("SEAP_TEST_APP_URL")
    or os.getenv("TEST_APP_DATABASE_URL")
    or "postgresql://seap_app_user:seap_app_dev_password_only@127.0.0.1:5432/seap_test"
)
SAFE_DATABASES = {"seap_test", "seap_test_db", "test_seap"}


def _database_name(url):
    match = re.search(r"/([^/?]+)(?:\?|$)", url or "")
    return match.group(1) if match else ""


def assert_test_database_safe(url):
    name = _database_name(url)
    if name not in SAFE_DATABASES:
        raise RuntimeError(f"Refusing to run against database {name!r}; allowed: {sorted(SAFE_DATABASES)}")
    return name


class Migration007IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._setup_error = None
        cls.schema = "test_m007_" + uuid.uuid4().hex[:12]
        cls.admin_connection = None
        try:
            admin_db = assert_test_database_safe(ADMIN_URL)
            app_db = assert_test_database_safe(APP_URL)
            if admin_db != app_db:
                raise RuntimeError("Admin and application URLs must target the same test database")
            options = f"-c search_path={cls.schema},public"
            cls.admin_connection = psycopg2.connect(ADMIN_URL, options=options)
            cls.admin_connection.autocommit = True
            with cls.admin_connection.cursor() as cur:
                cur.execute(f'CREATE SCHEMA "{cls.schema}"')
                cur.execute(f'GRANT USAGE ON SCHEMA "{cls.schema}" TO "{APP_ROLE}"')
            cls._run_alembic("upgrade", "head")
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
            cls._setup_error = f"PostgreSQL unavailable: {exc}"
            if cls.admin_connection is not None:
                cls.admin_connection.close()
                cls.admin_connection = None
        except Exception:
            if cls.admin_connection is not None:
                try:
                    with cls.admin_connection.cursor() as cur:
                        cur.execute(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE')
                finally:
                    cls.admin_connection.close()
                    cls.admin_connection = None
            raise

    @classmethod
    def _run_alembic(cls, action, target):
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", ADMIN_URL.replace("%", "%%"))
        os.environ["DATABASE_URL"] = ADMIN_URL
        os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = cls.schema
        os.environ["SEAP_TEST_SCHEMA"] = cls.schema
        if action == "upgrade":
            command.upgrade(cfg, target)
        else:
            command.downgrade(cfg, target)

    @classmethod
    def tearDownClass(cls):
        if cls.admin_connection is not None:
            try:
                with cls.admin_connection.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE')
            finally:
                cls.admin_connection.close()

    def setUp(self):
        if self.__class__._setup_error:
            self.skipTest(self.__class__._setup_error)

    def admin(self):
        return self.__class__.admin_connection

    def app(self, tenant_id=None):
        options = f"-c search_path={self.schema},public"
        conn = psycopg2.connect(APP_URL, options=options)
        if tenant_id is not None:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT set_config('seap.current_tenant_id', %s, false)",
                    (str(tenant_id),),
                )
            conn.commit()
        return conn

    def _ensure_tenant_and_user(self, cur, tenant_id, role="ADMIN"):
        user_id = uuid.uuid5(uuid.NAMESPACE_URL, f"migration-007-user:{tenant_id}")
        cur.execute(
            "INSERT INTO tenants(id, name) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
            (str(tenant_id), f"Migration 007 test tenant {tenant_id}"),
        )
        cur.execute(
            "INSERT INTO users(id, tenant_id, email, role) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (tenant_id, id) DO NOTHING",
            (str(user_id), str(tenant_id), f"{user_id}@example.test", role),
        )
        return str(user_id)

    def _seed(self, tenant_id):
        from tools.seed_rubric_v1 import seed_rubric_v1
        return seed_rubric_v1(self.admin(), str(tenant_id))

    def _base_rows(self, cur, tenant_id, criterion_id, rubric_revision_id):
        submission_id = str(uuid.uuid4())
        run_id = str(uuid.uuid4())
        student_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO submissions(id, tenant_id, student_id, status) "
            "VALUES (%s, %s, %s, 'SUBMITTED')",
            (submission_id, str(tenant_id), student_id),
        )
        cur.execute(
            "INSERT INTO pipeline_runs(id, tenant_id, submission_id, input_revision, "
            "config_hash, rubric_revision, rubric_revision_id, status) "
            "VALUES (%s, %s, %s, 1, %s, 1, %s, 'COMPLETED')",
            (run_id, str(tenant_id), submission_id, "a" * 64, str(rubric_revision_id)),
        )
        proposal_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO score_proposals "
            "(id, tenant_id, run_id, criterion_id, rubric_revision_id, evidence_ids, "
            "proposed_value, rationale, confidence, model_revision, prompt_revision, "
            "proposal_revision, status) "
            "VALUES (%s, %s, %s, %s, %s, '[]'::jsonb, 8.50, 'test rationale', "
            "0.90, 'test-model', 'test-prompt', 1, 'PROPOSED')",
            (
                proposal_id, str(tenant_id), run_id, str(criterion_id),
                str(rubric_revision_id),
            ),
        )
        return submission_id, run_id, proposal_id

    def test_01_upgrade_and_downgrade_round_trip(self):
        self._run_alembic("downgrade", BASE_REVISION)
        with self.admin().cursor() as cur:
            names = (
                "rubric_levels", "observable_rules", "assessment_reports",
                "v_submission_latest_review", "v_override_rate_by_criterion",
                "v_evidence_provenance_chain",
            )
            cur.execute(
                "SELECT " + ", ".join("to_regclass(%s)" for _ in names),
                tuple(f"{self.schema}.{name}" for name in names),
            )
            self.assertEqual(cur.fetchone(), (None,) * len(names))
        self._run_alembic("upgrade", "head")
        with self.admin().cursor() as cur:
            cur.execute(
                "SELECT version_num FROM alembic_version ORDER BY version_num DESC LIMIT 1"
            )
            self.assertEqual(cur.fetchone()[0], REVISION)
            names = (
                "rubric_levels", "observable_rules", "assessment_reports",
                "v_submission_latest_review", "v_override_rate_by_criterion",
                "v_evidence_provenance_chain",
            )
            cur.execute(
                "SELECT " + ", ".join("to_regclass(%s)" for _ in names),
                tuple(f"{self.schema}.{name}" for name in names),
            )
            self.assertTrue(all(value is not None for value in cur.fetchone()))

    def test_02_seed_is_idempotent(self):
        tenant_id = str(uuid.uuid4())
        with self.admin().cursor() as cur:
            self._ensure_tenant_and_user(cur, tenant_id)
        self.admin().commit()
        first = self._seed(tenant_id)
        self.admin().commit()
        second = self._seed(tenant_id)
        self.admin().commit()
        self.assertEqual(first["rubric_revision_id"], second["rubric_revision_id"])
        with self.admin().cursor() as cur:
            cur.execute("SELECT count(*) FROM rubric_levels WHERE tenant_id = %s", (tenant_id,))
            self.assertEqual(cur.fetchone()[0], 8)
            cur.execute("SELECT count(*) FROM observable_rules WHERE tenant_id = %s", (tenant_id,))
            self.assertEqual(cur.fetchone()[0], 8)

    def test_03_rls_fails_closed_and_isolates_tenants(self):
        tenant_a, tenant_b = str(uuid.uuid4()), str(uuid.uuid4())
        with self.admin().cursor() as cur:
            self._ensure_tenant_and_user(cur, tenant_a)
            self._ensure_tenant_and_user(cur, tenant_b)
        self.admin().commit()
        self._seed(tenant_a)
        self._seed(tenant_b)
        self.admin().commit()

        conn = self.app(None)
        try:
            with conn.cursor() as cur:
                for relation in (
                    "rubric_levels", "observable_rules", "assessment_reports",
                    "v_submission_latest_review", "v_override_rate_by_criterion",
                    "v_evidence_provenance_chain",
                ):
                    cur.execute(f"SELECT count(*) FROM {relation}")
                    self.assertEqual(cur.fetchone()[0], 0, relation)
        finally:
            conn.close()

        conn = self.app(tenant_b)
        try:
            with conn.cursor() as cur:
                for table in ("rubric_levels", "observable_rules", "assessment_reports"):
                    cur.execute(f"SELECT count(*) FROM {table} WHERE tenant_id = %s", (tenant_a,))
                    self.assertEqual(cur.fetchone()[0], 0, table)
                for view in (
                    "v_submission_latest_review", "v_override_rate_by_criterion",
                    "v_evidence_provenance_chain",
                ):
                    cur.execute(f"SELECT count(*) FROM {view}")
                    self.assertEqual(cur.fetchone()[0], 0, view)
        finally:
            conn.close()

        conn = self.app(tenant_a)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM rubric_levels")
                self.assertEqual(cur.fetchone()[0], 8)
        finally:
            conn.close()

    def test_04_least_privilege_grants(self):
        tenant_id = str(uuid.uuid4())
        with self.admin().cursor() as cur:
            self._ensure_tenant_and_user(cur, tenant_id)
        self.admin().commit()
        seeded = self._seed(tenant_id)
        self.admin().commit()
        criterion_id = str(seeded["criteria"]["fluency_delivery"])
        rubric_revision_id = str(seeded["rubric_revision_id"])
        with self.admin().cursor() as cur:
            self._base_rows(cur, tenant_id, criterion_id, rubric_revision_id)
        self.admin().commit()

        with self.admin().cursor() as cur:
            cur.execute(
                "SELECT has_table_privilege(%s, 'rubric_levels', 'UPDATE'), "
                "has_table_privilege(%s, 'observable_rules', 'DELETE'), "
                "has_table_privilege(%s, 'assessment_reports', 'DELETE')",
                (APP_ROLE, APP_ROLE, APP_ROLE),
            )
            self.assertEqual(cur.fetchone(), (False, False, False))
            cur.execute(
                "SELECT has_column_privilege(%s, 'assessment_reports', 'is_latest', 'UPDATE')",
                (APP_ROLE,),
            )
            self.assertTrue(cur.fetchone()[0])
            cur.execute(
                "SELECT has_column_privilege(%s, 'assessment_reports', 'content_sha256', 'UPDATE')",
                (APP_ROLE,),
            )
            self.assertFalse(cur.fetchone()[0])

        conn = self.app(tenant_id)
        try:
            with conn.cursor() as cur:
                with self.assertRaises(errors.InsufficientPrivilege):
                    cur.execute("UPDATE rubric_levels SET level_name = level_name")
                conn.rollback()
                with self.assertRaises(errors.InsufficientPrivilege):
                    cur.execute("DELETE FROM observable_rules")
                conn.rollback()
        finally:
            conn.close()

    def test_05_report_hash_latest_and_promotion_constraints(self):
        tenant_id = str(uuid.uuid4())
        with self.admin().cursor() as cur:
            publisher_id = self._ensure_tenant_and_user(cur, tenant_id)
        self.admin().commit()
        seeded = self._seed(tenant_id)
        self.admin().commit()
        criterion_id = str(seeded["criteria"]["fluency_delivery"])
        rubric_revision_id = str(seeded["rubric_revision_id"])
        with self.admin().cursor() as cur:
            submission_id, run_id, _ = self._base_rows(
                cur, tenant_id, criterion_id, rubric_revision_id
            )
        self.admin().commit()

        with self.admin().cursor() as cur:
            with self.assertRaises(errors.CheckViolation):
                cur.execute(
                    "INSERT INTO assessment_reports(tenant_id, submission_id, run_id, report_version, "
                    "is_latest, content_sha256, storage_ref, provenance_json, published_by) "
                    "VALUES (%s, %s, %s, 1, true, %s, %s, '{}'::jsonb, %s)",
                    (tenant_id, submission_id, run_id, "not-a-sha256", "test://report/invalid", publisher_id),
                )
        self.admin().rollback()

        with self.admin().cursor() as cur:
            cur.execute(
                "INSERT INTO assessment_reports(tenant_id, submission_id, run_id, report_version, "
                "is_latest, content_sha256, storage_ref, provenance_json, published_by) "
                "VALUES (%s, %s, %s, 1, true, %s, %s, '{}'::jsonb, %s)",
                (tenant_id, submission_id, run_id, "a" * 64, "test://report/v1", publisher_id),
            )
        self.admin().commit()

        with self.admin().cursor() as cur:
            with self.assertRaises(errors.UniqueViolation):
                cur.execute(
                    "INSERT INTO assessment_reports(tenant_id, submission_id, run_id, report_version, "
                    "is_latest, content_sha256, storage_ref, provenance_json, published_by) "
                    "VALUES (%s, %s, %s, 2, true, %s, %s, '{}'::jsonb, %s)",
                    (tenant_id, submission_id, run_id, "b" * 64, "test://report/v2", publisher_id),
                )
        self.admin().rollback()

        with self.admin().cursor() as cur:
            cur.execute(
                "INSERT INTO assessment_reports(tenant_id, submission_id, run_id, report_version, "
                "is_latest, content_sha256, storage_ref, provenance_json, published_by) "
                "VALUES (%s, %s, %s, 2, false, %s, %s, '{}'::jsonb, %s)",
                (tenant_id, submission_id, run_id, "b" * 64, "test://report/v2", publisher_id),
            )
            cur.execute(
                "UPDATE assessment_reports SET is_latest = false "
                "WHERE tenant_id = %s AND submission_id = %s AND report_version = 1",
                (tenant_id, submission_id),
            )
            cur.execute(
                "UPDATE assessment_reports SET is_latest = true "
                "WHERE tenant_id = %s AND submission_id = %s AND report_version = 2",
                (tenant_id, submission_id),
            )
        self.admin().commit()
        with self.admin().cursor() as cur:
            cur.execute(
                "SELECT report_version FROM assessment_reports "
                "WHERE tenant_id = %s AND submission_id = %s AND is_latest",
                (tenant_id, submission_id),
            )
            self.assertEqual(cur.fetchone()[0], 2)

    def test_06_reporting_views_compute_and_enforce_tenant_scope(self):
        tenant_a, tenant_b = str(uuid.uuid4()), str(uuid.uuid4())
        with self.admin().cursor() as cur:
            publisher_id = self._ensure_tenant_and_user(cur, tenant_a)
            self._ensure_tenant_and_user(cur, tenant_b)
        self.admin().commit()
        seeded = self._seed(tenant_a)
        self._seed(tenant_b)
        self.admin().commit()
        criterion_id = str(seeded["criteria"]["fluency_delivery"])
        rubric_revision_id = str(seeded["rubric_revision_id"])

        with self.admin().cursor() as cur:
            submission_id, run_id, proposal_id = self._base_rows(
                cur, tenant_a, criterion_id, rubric_revision_id
            )
            evidence_id = str(uuid.uuid4())
            cur.execute(
                "INSERT INTO evidence "
                "(id, tenant_id, run_id, criterion_id, rubric_revision_id, source_revision, "
                "word_ids, audio_start_ms, audio_end_ms, method_revision, status, evidence_type) "
                "VALUES (%s, %s, %s, %s, %s, 1, '[]'::jsonb, 1000, 2500, 'v1', 'VALID', 'SPAN_DIRECT')",
                (evidence_id, tenant_a, run_id, criterion_id, rubric_revision_id),
            )
            cur.execute(
                "INSERT INTO score_proposal_evidence "
                "(tenant_id, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (tenant_a, proposal_id, evidence_id, run_id, criterion_id, rubric_revision_id),
            )
            cur.execute(
                "INSERT INTO review_decisions "
                "(tenant_id, proposal_id, reviewer_id, expected_revision, decision_revision, "
                "action, reason, final_value) "
                "VALUES (%s, %s, %s, 0, 1, 'OVERRIDE', 'integration override', 9.00)",
                (tenant_a, proposal_id, publisher_id),
            )
            cur.execute(
                "INSERT INTO assessment_reports(tenant_id, submission_id, run_id, report_version, "
                "is_latest, content_sha256, storage_ref, provenance_json, published_by) "
                "VALUES (%s, %s, %s, 1, true, %s, %s, '{}'::jsonb, %s)",
                (tenant_a, submission_id, run_id, "c" * 64, "test://report/latest", publisher_id),
            )
        self.admin().commit()

        with self.admin().cursor() as cur:
            cur.execute(
                "SELECT override_count, report_version FROM v_submission_latest_review "
                "WHERE tenant_id = %s AND submission_id = %s",
                (tenant_a, submission_id),
            )
            row = cur.fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], 1)
            self.assertEqual(row[1], 1)

            cur.execute(
                "SELECT override_rate FROM v_override_rate_by_criterion "
                "WHERE tenant_id = %s AND criterion_id = %s",
                (tenant_a, criterion_id),
            )
            rate = cur.fetchone()
            self.assertIsNotNone(rate)
            self.assertEqual(Decimal(str(rate[0])), Decimal("1"))

            cur.execute(
                "SELECT count(*) FROM v_evidence_provenance_chain "
                "WHERE tenant_id = %s AND evidence_id = %s",
                (tenant_a, evidence_id),
            )
            self.assertEqual(cur.fetchone()[0], 1)

        conn = self.app(tenant_b)
        try:
            with conn.cursor() as cur:
                for view in (
                    "v_submission_latest_review", "v_override_rate_by_criterion",
                    "v_evidence_provenance_chain",
                ):
                    cur.execute(f"SELECT count(*) FROM {view}")
                    self.assertEqual(cur.fetchone()[0], 0, view)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
