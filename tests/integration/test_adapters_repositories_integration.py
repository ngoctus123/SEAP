"""Live PostgreSQL 16 integration tests for persistence adapters and tenant RLS.

These tests require a disposable PostgreSQL database configured with
SEAP_TEST_ADMIN_URL and SEAP_TEST_APP_URL. They intentionally run as
seap_app_user for all tenant-owned reads and writes.
"""
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import psycopg2
from alembic import command
from alembic.config import Config

from seap.adapters.persistence.db import (
    OptimisticLockError,
    SyncConnectionProvider,
)
from seap.auth.authorization_service import SubmissionAuthorizationService
from seap.auth.identity_resolver import IdentityResolver
from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.application.use_cases.review_proposal import ReviewProposalUseCase, SubmitReviewCommand
from seap.domain.enums import ReviewAction
from seap.domain.exceptions import InvalidStateTransitionError, StaleFencingTokenError
from tools.seed_rubric_v1 import seed_rubric_v1


ROOT = Path(__file__).resolve().parents[2]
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
RLS_TABLES = ("submissions", "pipeline_runs", "evidence", "assessment_reports")


def _database_name(url):
    """Return only the URL path database, never the hostname or credentials."""
    return urlparse(url or "").path.lstrip("/").split("/", 1)[0].split("?", 1)[0]


def _assert_safe_database(url):
    name = _database_name(url)
    if name not in SAFE_DATABASES:
        raise RuntimeError(
            f"Refusing to run repository integration tests against {name!r}; "
            f"allowed databases: {sorted(SAFE_DATABASES)}"
        )
    return name


class AdapterRepositoriesIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "test_repos_" + uuid.uuid4().hex[:12]
        cls.admin_connection = None
        cls.provider = None
        cls.tenant_a = str(uuid.uuid4())
        cls.tenant_b = str(uuid.uuid4())
        cls._saved_env = {
            key: os.environ.get(key)
            for key in ("DATABASE_URL", "ALEMBIC_VERSION_TABLE_SCHEMA", "SEAP_TEST_SCHEMA")
        }
        try:
            if _assert_safe_database(ADMIN_URL) != _assert_safe_database(APP_URL):
                raise RuntimeError("ADMIN_URL and APP_URL must target the same disposable test database")
            cls.admin_connection = psycopg2.connect(ADMIN_URL)
            cls.admin_connection.autocommit = True
            with cls.admin_connection.cursor() as cur:
                cur.execute("SHOW server_version_num")
                version_num = int(cur.fetchone()[0])
                if not 160000 <= version_num < 170000:
                    raise RuntimeError(
                        f"Repository integration tests require PostgreSQL 16; server_version_num={version_num}"
                    )
                cur.execute(f'CREATE SCHEMA "{cls.schema}"')
                cur.execute(f'GRANT USAGE ON SCHEMA "{cls.schema}" TO "{APP_ROLE}"')

            cfg = Config(str(ROOT / "alembic.ini"))
            cfg.set_main_option("sqlalchemy.url", ADMIN_URL.replace("%", "%%"))
            os.environ["DATABASE_URL"] = ADMIN_URL
            os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = cls.schema
            os.environ["SEAP_TEST_SCHEMA"] = cls.schema
            command.upgrade(cfg, "head")
            cls.provider = SyncConnectionProvider(APP_URL, search_path=cls.schema)

            # Tenant records are global metadata. Pin the admin connection to the
            # isolated schema before inserting them, then commit explicitly.
            cls.admin_connection.autocommit = False
            with cls.admin_connection.cursor() as cur:
                cur.execute(f'SET search_path TO "{cls.schema}", public')
                cur.execute(
                    "INSERT INTO tenants (id, name) VALUES (%s, %s), (%s, %s)",
                    (cls.tenant_a, "Repository integration A",
                     cls.tenant_b, "Repository integration B"),
                )
            cls.admin_connection.commit()
            with cls.provider.open_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT current_user, r.rolsuper, current_schema() "
                        "FROM pg_roles r WHERE r.rolname = current_user"
                    )
                    user, is_superuser, schema = cur.fetchone()
            if user != "seap_app_user" or is_superuser:
                raise RuntimeError("APP_URL must authenticate as non-superuser seap_app_user")
            if schema != cls.schema:
                raise RuntimeError("SyncConnectionProvider did not apply the isolated test schema")

            cls.rubric_seed = None
            with cls.provider.tenant_session(cls.tenant_a) as conn:
                cls.rubric_seed = seed_rubric_v1(conn, cls.tenant_a)
        except Exception as exc:
            cls._cleanup_schema()
            cls._restore_environment()
            raise RuntimeError(
                "PostgreSQL 16 repository integration setup failed; configure "
                "SEAP_TEST_ADMIN_URL and SEAP_TEST_APP_URL for a disposable SEAP test DB. "
                f"Original error: {type(exc).__name__}: {exc}"
            ) from exc

    @classmethod
    def _restore_environment(cls):
        for key, value in getattr(cls, "_saved_env", {}).items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    @classmethod
    def _cleanup_schema(cls):
        connection = getattr(cls, "admin_connection", None)
        if connection is not None:
            try:
                connection.rollback()
                connection.autocommit = True
                with connection.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE')
            finally:
                connection.close()
                cls.admin_connection = None

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_schema()
        cls._restore_environment()

    def _submission(self, conn, student_id=None, status="UPLOADING"):
        from seap.adapters.persistence.repositories.submission_repo import SubmissionRepository
        return SubmissionRepository().create_submission(
            conn, self.tenant_a, student_id or f"student-{uuid.uuid4().hex[:8]}",
            submission_id=str(uuid.uuid4()), status=status,
        )

    def _run(self, conn, submission, run_id=None):
        from seap.adapters.persistence.repositories.pipeline_repo import PipelineRepository
        return PipelineRepository().create_run(
            conn, self.tenant_a, submission["id"], self.rubric_seed["rubric_revision_id"],
            "a" * 64, run_id=run_id or str(uuid.uuid4()),
        )

    def test_application_role_schema_and_rubric_seed_are_isolated_and_idempotent(self):
        with self.provider.open_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT current_user, r.rolsuper, current_schema() "
                    "FROM pg_roles r WHERE r.rolname = current_user"
                )
                user, is_superuser, schema = cur.fetchone()
        self.assertEqual(user, "seap_app_user")
        self.assertFalse(is_superuser)
        self.assertEqual(schema, self.schema)
        self.assertTrue(self.rubric_seed["criteria"])
        with self.provider.tenant_session(self.tenant_a) as conn:
            first = seed_rubric_v1(conn, self.tenant_a)
            second = seed_rubric_v1(conn, self.tenant_a)
        self.assertEqual(first["rubric_revision_id"], second["rubric_revision_id"])

    def test_rls_is_enabled_on_tenant_owned_core_tables(self):
        with self.provider.open_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT c.relname, c.relrowsecurity
                    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = %s AND c.relname = ANY(%s)
                    """, (self.schema, list(RLS_TABLES)),
                )
                rows = {name: enabled for name, enabled in cur.fetchall()}
        for table in RLS_TABLES:
            with self.subTest(table=table):
                self.assertIn(table, rows)
                self.assertTrue(rows[table])

    def test_submission_lifecycle_upload_audio_and_reviewer_filter(self):
        from seap.adapters.persistence.repositories.submission_repo import SubmissionRepository
        from seap.adapters.persistence.repositories.review_repo import ReviewRepository
        repo = SubmissionRepository()
        reviewer = str(uuid.uuid4())
        with self.provider.tenant_session(self.tenant_a) as conn:
            submission = self._submission(conn)
            sid = submission["id"]
            self.assertEqual(repo.update_status(conn, self.tenant_a, sid, "VERIFYING")["status"], "VERIFYING")
            self.assertEqual(repo.update_status(conn, self.tenant_a, sid, "VERIFIED")["status"], "VERIFIED")
            self.assertEqual(repo.update_status(conn, self.tenant_a, sid, "PROCESSING")["status"], "PROCESSING")
            self.assertEqual(repo.update_status(conn, self.tenant_a, sid, "READY_FOR_REVIEW")["status"], "READY_FOR_REVIEW")
            self.assertEqual(repo.update_status(conn, self.tenant_a, sid, "IN_REVIEW")["status"], "IN_REVIEW")
            self.assertEqual(repo.update_status(conn, self.tenant_a, sid, "FINALIZED")["status"], "FINALIZED")
            with self.assertRaises(InvalidStateTransitionError):
                repo.update_status(conn, self.tenant_a, sid, "FINALIZED")
            reopened = repo.reopen_submission(conn, self.tenant_a, sid)
            self.assertEqual(reopened["status"], "IN_REVIEW")

            upload = repo.create_upload_session(
                conn, self.tenant_a, sid, f"uploads/{sid}.wav", 4096,
                datetime.now(timezone.utc) + timedelta(hours=1),
            )
            self.assertEqual(repo.get_upload_session(conn, self.tenant_a, upload["id"])["id"], upload["id"])
            self.assertEqual(
                repo.mark_upload_session_status(conn, self.tenant_a, upload["id"], "COMPLETED")["status"],
                "COMPLETED",
            )
            asset = repo.insert_audio_asset(
                conn, self.tenant_a, sid, f"uploads/{sid}.wav", "v1",
                "a" * 64, 4096, 12000,
            )
            self.assertEqual(repo.get_audio_asset(conn, self.tenant_a, sid)["id"], asset["id"])
            ReviewRepository().upsert_user_with_identity(
                conn, self.tenant_a, reviewer,
                f"reviewer-{uuid.uuid4().hex[:8]}@example.test", "INSTRUCTOR",
                "https://integration.seap.test", f"reviewer-{uuid.uuid4()}",
            )
            repo.assign_reviewer(conn, self.tenant_a, sid, reviewer)
            filtered = repo.list_submissions(conn, self.tenant_a, reviewer_user_id=reviewer)
            self.assertIn(sid, {row["id"] for row in filtered})

    def test_pipeline_lease_fencing_retry_dead_letter_and_input_revision(self):
        from seap.adapters.persistence.repositories.pipeline_repo import PipelineRepository
        repo = PipelineRepository()
        with self.provider.tenant_session(self.tenant_a) as conn:
            submission = self._submission(conn, status="PROCESSING")
            run = self._run(conn, submission)
            run_id = run["id"]
            lease = repo.claim_stage_lease(conn, self.tenant_a, run_id, "ASR", 1, "worker-a")
            self.assertIsNotNone(lease)
            self.assertIsNone(repo.claim_stage_lease(conn, self.tenant_a, run_id, "ASR", 1, "worker-b"))
            with self.assertRaises(StaleFencingTokenError):
                repo.complete_stage(conn, self.tenant_a, run_id, "ASR", 1, "worker-a", lease["fencing_token"] + 1)
            retried = repo.fail_stage(conn, self.tenant_a, run_id, "ASR", 1, "worker-a", lease["fencing_token"])
            self.assertEqual(retried["status"], "RETRY_WAIT")

            lease2 = repo.claim_stage_lease(conn, self.tenant_a, run_id, "ASR", 1, "worker-a")
            dead = repo.fail_stage(
                conn, self.tenant_a, run_id, "ASR", 1, "worker-a",
                lease2["fencing_token"], retryable=False,
            )
            self.assertEqual(dead["status"], "DEAD_LETTERED")
            replayed = repo.replay_dead_letter_stage(conn, self.tenant_a, run_id, "ASR", 1)
            self.assertEqual(replayed["status"], "PENDING")
            bumped = repo.bump_input_revision(conn, self.tenant_a, run_id, 1)
            self.assertEqual(bumped["input_revision"], 2)
            with self.assertRaises(OptimisticLockError):
                repo.bump_input_revision(conn, self.tenant_a, run_id, 1)

    def test_rubric_evidence_and_proposal_staleness(self):
        from seap.adapters.persistence.repositories.rubric_repo import RubricRepository
        from seap.adapters.persistence.repositories.evidence_repo import EvidenceRepository
        from seap.adapters.persistence.repositories.pipeline_repo import PipelineRepository
        rubric_repo = RubricRepository()
        evidence_repo = EvidenceRepository()
        pipeline_repo = PipelineRepository()
        with self.provider.tenant_session(self.tenant_a) as conn:
            revision_id = self.rubric_seed["rubric_revision_id"]
            criteria = rubric_repo.list_criteria(conn, self.tenant_a, revision_id)
            levels = rubric_repo.list_levels(conn, self.tenant_a, revision_id)
            rules = rubric_repo.list_observable_rules(conn, self.tenant_a, revision_id)
            self.assertTrue(criteria)
            self.assertTrue(levels)
            self.assertTrue(rules)
            submission = self._submission(conn, status="PROCESSING")
            run = self._run(conn, submission)
            criterion_id = criteria[0]["id"]
            direct = evidence_repo.insert_evidence(
                conn, self.tenant_a, run["id"], criterion_id, revision_id,
                evidence_type="SPAN_DIRECT", word_ids=[1, 2], audio_start_ms=100,
                audio_end_ms=800, coverage_scope="DIRECT",
            )
            absence = evidence_repo.insert_evidence(
                conn, self.tenant_a, run["id"], criterion_id, revision_id,
                evidence_type="ABSENCE_OBSERVED", word_ids=[],
                audio_start_ms=None, audio_end_ms=None, coverage_scope="FULL_RECORDING",
            )
            self.assertIsNotNone(direct)
            self.assertIsNotNone(absence)
            proposal = evidence_repo.insert_proposal_with_evidence(
                conn, self.tenant_a, run["id"], criterion_id, revision_id,
                evidence_ids=[direct["id"]], proposed_value=3,
                rationale="Grounded integration proposal",
                confidence=Decimal("0.876"), model_revision="integration-model",
                input_revision=1,
            )
            self.assertEqual(Decimal(str(proposal["confidence"])), Decimal("0.88"))
            self.assertEqual(len(evidence_repo.list_evidence_for_run(conn, self.tenant_a, run["id"])), 2)
            self.assertEqual(len(evidence_repo.list_proposals_for_run(conn, self.tenant_a, run["id"])), 1)
            pipeline_repo.bump_input_revision(conn, self.tenant_a, run["id"], 1)
            current = evidence_repo.get_proposal(conn, self.tenant_a, proposal["id"])
            self.assertTrue(current["is_stale"])

    def test_review_override_audit_fk_and_report_latest_version(self):
        from seap.adapters.persistence.repositories.evidence_repo import EvidenceRepository
        from seap.adapters.persistence.repositories.review_repo import ReviewRepository
        from seap.adapters.persistence.repositories.report_repo import ReportRepository
        from seap.adapters.persistence.repositories.submission_repo import SubmissionRepository

        review_repo = ReviewRepository()
        report_repo = ReportRepository()
        submission_repo = SubmissionRepository()
        evidence_repo = EvidenceRepository()
        identity_resolver = IdentityResolver()
        c = SimpleNamespace(
            identity_resolver=identity_resolver,
            auth_service=SubmissionAuthorizationService(identity_resolver=identity_resolver),
        )
        instructor_id = str(uuid.uuid4())
        issuer = "https://integration.seap.test"
        subject = f"instructor-{uuid.uuid4()}"
        with self.provider.tenant_session(self.tenant_a) as conn:
            submission = self._submission(conn, status="IN_REVIEW")
            run = self._run(conn, submission)
            review_repo.upsert_user_with_identity(
                conn, self.tenant_a, instructor_id, "instructor@example.test",
                "INSTRUCTOR", issuer, subject,
            )
            submission_repo.assign_reviewer(conn, self.tenant_a, submission["id"], instructor_id)
            criterion_id = next(iter(self.rubric_seed["criteria"].values()))
            evidence = evidence_repo.insert_evidence(
                conn, self.tenant_a, run["id"], criterion_id,
                self.rubric_seed["rubric_revision_id"],
                evidence_type="SPAN_DIRECT", word_ids=[1, 2],
                audio_start_ms=100, audio_end_ms=800, coverage_scope="DIRECT",
            )
            proposal = evidence_repo.insert_proposal_with_evidence(
                conn, self.tenant_a, run["id"], criterion_id,
                self.rubric_seed["rubric_revision_id"], [evidence["id"]],
                3, "Grounded integration proposal", Decimal("0.876"),
                "integration-model", input_revision=1,
            )
            proposal_id = proposal["id"]
            conn.commit()

            principal = AuthenticatedPrincipal(
                subject=subject, issuer=issuer, tenant_id=uuid.UUID(self.tenant_a),
                role=UserRole.INSTRUCTOR, email="instructor@example.test",
            )
            command = SubmitReviewCommand(
                tenant_id=uuid.UUID(self.tenant_a), proposal_id=uuid.UUID(proposal_id),
                principal=principal, expected_revision=0, action=ReviewAction.OVERRIDE,
                reason="Human correction", final_value=2,
            )
            with self.provider.connection() as clean_conn:
                decision = ReviewProposalUseCase(
                    auth_service=c.auth_service,
                    identity_resolver=c.identity_resolver,
                ).execute(clean_conn, command)
            self.assertEqual(decision.action, ReviewAction.OVERRIDE)

        with self.provider.tenant_session(self.tenant_a) as verify_conn:
            decisions = review_repo.list_decisions_for_submission(
                verify_conn, self.tenant_a, submission["id"],
            )
            self.assertEqual(len(decisions), 1)
            latest = review_repo.get_latest_decisions_by_criterion(
                verify_conn, self.tenant_a, submission["id"], run_id=run["id"],
            )
            self.assertIn(str(criterion_id), latest)
            self.assertIsNone(review_repo.insert_audit_event_if_user_exists(
                verify_conn, self.tenant_a, str(uuid.uuid4()), proposal_id,
                "INTEGRATION_UNMAPPED", 0, 1, str(uuid.uuid4()),
            ))
            audit = review_repo.insert_audit_event_if_user_exists(
                verify_conn, self.tenant_a, instructor_id, proposal_id,
                "INTEGRATION_MAPPED", 0, 1, str(uuid.uuid4()),
            )
            self.assertIsNotNone(audit)
            report_v1 = report_repo.publish_report(
                verify_conn, self.tenant_a, submission["id"], run["id"],
                "b" * 64, f"reports/{submission['id']}/v1.json",
                {"version": 1}, published_by=instructor_id,
            )
            report_v2 = report_repo.publish_report(
                verify_conn, self.tenant_a, submission["id"], run["id"],
                "c" * 64, f"reports/{submission['id']}/v2.json",
                {"version": 2}, published_by=instructor_id,
            )
            self.assertEqual(report_v1["report_version"], 1)
            self.assertTrue(report_v2["is_latest"])
            self.assertFalse(report_repo.get_report(
                verify_conn, self.tenant_a, submission["id"], version=1,
            )["is_latest"])
            self.assertEqual(len(report_repo.list_reports(
                verify_conn, self.tenant_a, submission["id"],
            )), 2)

    def test_outbox_inbox_delivery_dedup_and_http_idempotency(self):
        from seap.adapters.persistence.repositories.outbox_repo import OutboxRepository
        from seap.adapters.persistence.repositories.inbox_repo import (
            InboxRepository, IdempotencyConflictError,
        )
        outbox = OutboxRepository()
        inbox = InboxRepository()
        with self.provider.tenant_session(self.tenant_a) as conn:
            event = outbox.enqueue(
                conn, self.tenant_a, "integration.event", "Submission",
                str(uuid.uuid4()), {"source": "integration"}, "1.0.0",
            )
            fetched = outbox.fetch_unpublished(conn, tenant_id=self.tenant_a, limit=10)
            self.assertIn(event["id"], {item["id"] for item in fetched})
            outbox.mark_published(conn, self.tenant_a, event["id"])
            self.assertTrue(outbox.mark_published(conn, self.tenant_a, event["id"]))
            event_id = str(uuid.uuid4())
            first_claim = inbox.claim_event(conn, self.tenant_a, "provider-a", event_id)
            duplicate_claim = inbox.claim_event(conn, self.tenant_a, "provider-a", event_id)
            self.assertTrue(first_claim)
            self.assertFalse(duplicate_claim)

            status, claim = inbox.begin_http_idempotency(
                conn, self.tenant_a, "instructor", "POST /integration",
                "key-1", "request-hash-a",
            )
            self.assertEqual(status, "CLAIMED")
            inbox.finish_http_idempotency(
                conn, self.tenant_a, "POST /integration", claim["idempotency_uuid"],
                "request-hash-a", 201, {"ok": True},
            )
            replay_status, replay = inbox.begin_http_idempotency(
                conn, self.tenant_a, "instructor", "POST /integration",
                "key-1", "request-hash-a",
            )
            self.assertEqual(replay_status, "REPLAY")
            self.assertEqual(replay["status_code"], 201)
            with self.assertRaises(IdempotencyConflictError):
                inbox.begin_http_idempotency(
                    conn, self.tenant_a, "instructor", "POST /integration",
                    "key-1", "different-hash",
                )

    def test_cross_tenant_rls_hides_real_tenant_a_rows(self):
        from seap.adapters.persistence.repositories.submission_repo import SubmissionRepository
        from seap.adapters.persistence.repositories.pipeline_repo import PipelineRepository
        from seap.adapters.persistence.repositories.evidence_repo import EvidenceRepository
        from seap.adapters.persistence.repositories.report_repo import ReportRepository
        from seap.adapters.persistence.repositories.review_repo import ReviewRepository
        submission_repo = SubmissionRepository()
        pipeline_repo = PipelineRepository()
        evidence_repo = EvidenceRepository()
        report_repo = ReportRepository()
        review_repo = ReviewRepository()
        with self.provider.tenant_session(self.tenant_a) as conn:
            submission = self._submission(conn)
            run = self._run(conn, submission)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM rubric_criteria WHERE tenant_id=%s AND rubric_revision_id=%s "
                    "ORDER BY ordinal_position LIMIT 1",
                    (self.tenant_a, self.rubric_seed["rubric_revision_id"]),
                )
                criterion_id = cur.fetchone()[0]
            evidence = evidence_repo.insert_evidence(
                conn, self.tenant_a, run["id"], criterion_id,
                self.rubric_seed["rubric_revision_id"], evidence_type="SPAN_DIRECT",
                word_ids=[1], audio_start_ms=10, audio_end_ms=20, coverage_scope="DIRECT",
            )
            publisher_id = str(uuid.uuid4())
            review_repo.upsert_user_with_identity(
                conn, self.tenant_a, publisher_id, "publisher@example.test",
                "INSTRUCTOR", "https://integration.seap.test", f"publisher-{uuid.uuid4()}",
            )
            report_repo.publish_report(
                conn, self.tenant_a, submission["id"], run["id"],
                "b" * 64, f"reports/{submission['id']}/v1.json",
                {"version": 1}, published_by=publisher_id,
            )
            submission_id, run_id, evidence_id = submission["id"], run["id"], evidence["id"]
        with self.provider.tenant_session(self.tenant_b) as conn:
            self.assertIsNone(submission_repo.get_submission(conn, self.tenant_b, submission_id))
            self.assertIsNone(pipeline_repo.get_run(conn, self.tenant_b, run_id))
            self.assertEqual(evidence_repo.list_evidence_for_run(conn, self.tenant_b, run_id), [])
            self.assertIsNone(report_repo.get_report(conn, self.tenant_b, submission_id))


if __name__ == "__main__":
    unittest.main()
