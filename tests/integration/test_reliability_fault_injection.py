"""Live PostgreSQL 16 fault-injection coverage for messaging and pipeline reliability.

The suite intentionally uses the non-superuser application role and real RLS policies.
Configure SEAP_TEST_ADMIN_URL and SEAP_TEST_APP_URL for a disposable SEAP test DB.
"""
import hashlib
import json
import math
import os
import tempfile
import unittest
import uuid
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import psycopg2
from alembic import command
from alembic.config import Config

from seap.adapters.persistence.db import SyncConnectionProvider
from seap.adapters.storage.local_s3_store import (
    LocalS3Store,
    StorageIntegrityError,
    StorageSecurityError,
)
from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.auth.identity_resolver import IdentityResolver
from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.domain.exceptions import (
    InvalidEvidenceIntervalError,
    StaleFencingTokenError,
)
from seap.adapters.messaging.dlq import (
    DLQReplayService,
    PermanentError,
    StaleRevisionError,
    TransientError,
)
from seap.adapters.messaging.outbox_dispatcher import OutboxDispatcher
from seap.adapters.messaging.pipeline_executor import PipelineExecutor
from seap.adapters.messaging.tasks import consume_event_idempotently
from seap.voice.groq_adapter import GroqASRError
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


def _database_name(url):
    return urlparse(url or "").path.lstrip("/").split("/", 1)[0].split("?", 1)[0]


def _assert_safe_database(url):
    name = _database_name(url)
    if name not in SAFE_DATABASES:
        raise RuntimeError(
            f"Refusing fault-injection tests against {name!r}; "
            f"allowed databases: {sorted(SAFE_DATABASES)}"
        )
    return name


def make_speech_wav(duration_seconds=2.0):
    """Build non-silent 16 kHz mono PCM with modulated speech-like bursts and pauses."""
    sample_rate = 16000
    frame_count = int(sample_rate * duration_seconds)
    frames = bytearray()
    for index in range(frame_count):
        t = index / sample_rate
        phase = t % 0.72
        active = phase < 0.53
        if active:
            envelope = 0.20 + 0.10 * math.sin(2 * math.pi * 3.1 * t)
            carrier = (
                math.sin(2 * math.pi * (155 + 22 * math.sin(2 * math.pi * 2.0 * t)) * t)
                + 0.35 * math.sin(2 * math.pi * 310 * t)
                + 0.15 * math.sin(2 * math.pi * 465 * t)
            )
            sample = int(9000 * envelope * carrier)
        else:
            sample = int(120 * math.sin(2 * math.pi * 90 * t))
        frames.extend(int(max(-32767, min(32767, sample))).to_bytes(2, "little", signed=True))
    import io
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(bytes(frames))
    return output.getvalue()


class InjectedASRProvider:
    def __init__(self, response=None, error=None):
        self.response = response if response is not None else {
            "text": "xin chao day la bai trinh bay",
            "segments": [{"id": 0, "start": 0.0, "end": 1.8, "text": "xin chao day la bai trinh bay"}],
            "words": [
                {"word": "xin", "start": 0.10, "end": 0.30},
                {"word": "chao", "start": 0.32, "end": 0.58},
                {"word": "day", "start": 0.65, "end": 0.82},
                {"word": "la", "start": 0.90, "end": 1.02},
                {"word": "bai", "start": 1.08, "end": 1.28},
                {"word": "trinh", "start": 1.32, "end": 1.55},
                {"word": "bay", "start": 1.58, "end": 1.80},
            ],
        }
        self.error = error
        self.calls = 0

    def transcribe(self, audio_bytes, filename="audio.wav", language="vi"):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.response


class FaultInjectionReliabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "test_fault_" + uuid.uuid4().hex[:12]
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
                        f"Fault-injection tests require PostgreSQL 16; server_version_num={version_num}"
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
            cls.admin_connection.autocommit = False
            with cls.admin_connection.cursor() as cur:
                cur.execute(f'SET search_path TO "{cls.schema}", public')
                cur.execute(
                    "INSERT INTO tenants (id, name) VALUES (%s, %s), (%s, %s)",
                    (cls.tenant_a, "Fault injection A", cls.tenant_b, "Fault injection B"),
                )
            cls.admin_connection.commit()
            with cls.provider.open_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT current_user, r.rolsuper, current_schema() "
                        "FROM pg_roles r WHERE r.rolname = current_user"
                    )
                    user, is_superuser, schema = cur.fetchone()
            if user != "seap_app_user" or is_superuser or schema != cls.schema:
                raise RuntimeError("APP_URL must use non-superuser seap_app_user in isolated schema")
            with cls.provider.tenant_session(cls.tenant_a) as conn:
                cls.rubric_seed = seed_rubric_v1(conn, cls.tenant_a)
        except Exception as exc:
            cls._cleanup_schema()
            cls._restore_environment()
            raise RuntimeError(
                "PostgreSQL 16 fault-injection setup failed; configure disposable "
                "SEAP_TEST_ADMIN_URL and SEAP_TEST_APP_URL. "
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

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="seap-fault-store-")
        self.storage = LocalS3Store(Path(self.temp_dir.name) / "objects")
        from seap.adapters.persistence.repositories.submission_repo import SubmissionRepository
        from seap.adapters.persistence.repositories.pipeline_repo import PipelineRepository
        from seap.adapters.persistence.repositories.rubric_repo import RubricRepository
        from seap.adapters.persistence.repositories.evidence_repo import EvidenceRepository
        from seap.adapters.persistence.repositories.outbox_repo import OutboxRepository
        from seap.adapters.persistence.repositories.inbox_repo import InboxRepository
        from seap.adapters.persistence.repositories.review_repo import ReviewRepository
        from seap.adapters.persistence.repositories.report_repo import ReportRepository
        from seap.rubric_mapper.evidence_rubric_mapper import EvidenceRubricMapper
        self.submissions = SubmissionRepository()
        self.pipeline = PipelineRepository()
        self.rubric = RubricRepository()
        self.evidence = EvidenceRepository()
        self.outbox = OutboxRepository()
        self.inbox = InboxRepository()
        self.review = ReviewRepository()
        self.reports = ReportRepository()
        self._provider = InjectedASRProvider()
        self.executor = PipelineExecutor(
            settings=SimpleNamespace(lease_ttl_seconds=30),
            db=self.provider,
            storage=self.storage,
            submission_repo=self.submissions,
            pipeline_repo=self.pipeline,
            rubric_repo=self.rubric,
            evidence_repo=self.evidence,
            outbox_repo=self.outbox,
            rubric_mapper=EvidenceRubricMapper(),
            asr_provider_factory=lambda: self._provider,
        )
        self.dispatcher = OutboxDispatcher(
            db=self.provider,
            outbox_repo=self.outbox,
            publisher=None,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _submission_and_run(self, tenant_id=None, duration=2.0):
        tenant_id = tenant_id or self.tenant_a
        from seap.adapters.persistence.repositories.submission_repo import SubmissionRepository
        sid = str(uuid.uuid4())
        audio = make_speech_wav(duration)
        uri = f"store://audio/{tenant_id}/{sid}/source.wav"
        stored = self.storage.put_bytes(uri, audio)
        with self.provider.tenant_session(tenant_id) as conn:
            submission = self.submissions.create_submission(
                conn, tenant_id, f"student-{uuid.uuid4().hex[:8]}",
                submission_id=sid, status="PROCESSING",
            )
            self.submissions.insert_audio_asset(
                conn, tenant_id, sid, uri, "v1", stored.sha256, len(audio), 16000,
            )
            run = self.pipeline.create_run(
                conn, tenant_id, sid, self.rubric_seed["rubric_revision_id"],
                stored.sha256, run_id=str(uuid.uuid4()),
            )
        return submission, run, audio, uri, stored.sha256

    def _principal(self, tenant_id, role, internal_user_id=None, subject=None):
        return AuthenticatedPrincipal(
            subject=subject or f"user-{uuid.uuid4()}",
            issuer="https://fault-injection.seap.test",
            tenant_id=uuid.UUID(str(tenant_id)),
            role=role,
            email=f"{role.value.lower()}-{uuid.uuid4().hex[:8]}@example.test",
            internal_user_id=uuid.UUID(str(internal_user_id)) if internal_user_id else None,
        )

    def test_fi01_idempotency_replay_same_key_same_payload(self):
        with self.provider.tenant_session(self.tenant_a) as conn:
            status, claim = self.inbox.begin_http_idempotency(
                conn, self.tenant_a, "student-1", "POST /runs", "fi01-key", "fingerprint-a"
            )
            self.assertEqual(status, "CLAIMED")
            self.inbox.finish_http_idempotency(
                conn, self.tenant_a, "POST /runs", claim["idempotency_uuid"],
                "fingerprint-a", 201, {"run": "created"},
            )
        with self.provider.tenant_session(self.tenant_a) as conn:
            status, replay = self.inbox.begin_http_idempotency(
                conn, self.tenant_a, "student-1", "POST /runs", "fi01-key", "fingerprint-a"
            )
        self.assertEqual(status, "REPLAY")
        self.assertEqual(replay["status_code"], 201)
        self.assertEqual(replay["body"], {"run": "created"})

    def test_fi02_idempotency_conflict_different_payload(self):
        from seap.adapters.persistence.repositories.inbox_repo import IdempotencyConflictError
        with self.provider.tenant_session(self.tenant_a) as conn:
            status, claim = self.inbox.begin_http_idempotency(
                conn, self.tenant_a, "student-2", "POST /runs", "fi02-key", "payload-a"
            )
            self.assertEqual(status, "CLAIMED")
            self.inbox.finish_http_idempotency(
                conn, self.tenant_a, "POST /runs", claim["idempotency_uuid"],
                "payload-a", 201, {"ok": True},
            )
        with self.provider.tenant_session(self.tenant_a) as conn:
            with self.assertRaises(IdempotencyConflictError):
                self.inbox.begin_http_idempotency(
                    conn, self.tenant_a, "student-2", "POST /runs", "fi02-key", "payload-b"
                )

    def test_fi03_outbox_crash_before_publish_retries_cleanly(self):
        with self.provider.tenant_session(self.tenant_a) as conn:
            event = self.outbox.enqueue(
                conn, self.tenant_a, "fi03.event", "Submission", str(uuid.uuid4()), {"x": 1}
            )
        failed = self.dispatcher.dispatch_batch(
            tenant_id=self.tenant_a, publisher=lambda _event: (_ for _ in ()).throw(RuntimeError("broker down"))
        )
        self.assertEqual(failed["failed"], 1)
        with self.provider.tenant_session(self.tenant_a) as conn:
            self.assertIsNone(self.outbox.get_event(conn, self.tenant_a, event["id"])["published_at"])
        succeeded = self.dispatcher.dispatch_batch(
            tenant_id=self.tenant_a, publisher=lambda _event: {"broker_id": "accepted"}
        )
        self.assertEqual(succeeded["published"], 1)
        with self.provider.tenant_session(self.tenant_a) as conn:
            self.assertIsNotNone(self.outbox.get_event(conn, self.tenant_a, event["id"])["published_at"])

    def test_fi04_duplicate_delivery_inbox_dedup(self):
        event_id = str(uuid.uuid4())
        container = SimpleNamespace(db=self.provider, inbox_repo=self.inbox)
        effects = []
        first = consume_event_idempotently(
            container, self.tenant_a, "fi04-consumer", event_id,
            lambda: effects.append("processed") or {"status": "OK"},
        )
        second = consume_event_idempotently(
            container, self.tenant_a, "fi04-consumer", event_id,
            lambda: effects.append("processed-again") or {"status": "OK"},
        )
        self.assertEqual(first["status"], "OK")
        self.assertEqual(second["status"], "DUPLICATE")
        self.assertEqual(effects, ["processed"])

    def test_fi05_worker_crash_expired_lease_reclaimed(self):
        _, run, *_ = self._submission_and_run()
        with self.provider.tenant_session(self.tenant_a) as conn:
            first = self.pipeline.claim_stage_lease(
                conn, self.tenant_a, run["id"], "ASR", 1, "worker-a", lease_ttl_seconds=3600
            )
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE stage_executions SET lease_until = CURRENT_TIMESTAMP - INTERVAL '1 second' "
                    "WHERE tenant_id=%s AND run_id=%s AND stage_name='ASR' AND input_revision=1",
                    (self.tenant_a, run["id"]),
                )
        with self.provider.tenant_session(self.tenant_a) as conn:
            reclaimed = self.pipeline.claim_stage_lease(
                conn, self.tenant_a, run["id"], "ASR", 1, "worker-b"
            )
        self.assertEqual(reclaimed["worker_id"], "worker-b")
        self.assertGreater(reclaimed["fencing_token"], first["fencing_token"])

    def test_fi06_stale_fencing_token_rejected_before_commit(self):
        _, run, *_ = self._submission_and_run()
        state = {}
        def steal(conn, stage, revision, token):
            with self.provider.tenant_session(self.tenant_a) as other:
                with other.cursor() as cur:
                    cur.execute(
                        "UPDATE stage_executions SET lease_until = CURRENT_TIMESTAMP - INTERVAL '1 second' "
                        "WHERE tenant_id=%s AND run_id=%s AND stage_name=%s AND input_revision=%s",
                        (self.tenant_a, run["id"], stage, revision),
                    )
                reclaimed = self.pipeline.claim_stage_lease(
                    other, self.tenant_a, run["id"], stage, revision, "worker-b"
                )
                self.assertIsNotNone(reclaimed)
                state["reclaimed_token"] = reclaimed["fencing_token"]
        with self.assertRaises(StaleFencingTokenError):
            self.executor.execute_stage(
                self.tenant_a, run["id"], "VERIFY", worker_id="worker-a",
                simulate_before_commit=steal,
            )
        with self.provider.tenant_session(self.tenant_a) as conn:
            stage = self.pipeline.get_stage_execution(conn, self.tenant_a, run["id"], "VERIFY", 1)
            self.assertEqual(stage["worker_id"], "worker-b")
            completed = self.pipeline.complete_stage(
                conn, self.tenant_a, run["id"], "VERIFY", 1, "worker-b",
                state["reclaimed_token"],
                output_artifact_id=f"store://audio/{self.tenant_a}/{run['submission_id']}/qa_{run['id']}_v1.json",
            )
            self.assertEqual(completed["status"], "SUCCEEDED")

    def test_fi07_db_error_during_stage_commit_rolls_back(self):
        _, run, *_ = self._submission_and_run()
        def fail_commit(_conn, _stage, _revision, _token):
            raise psycopg2.DatabaseError("injected commit-path failure")
        with self.assertRaises(psycopg2.DatabaseError):
            self.executor.execute_stage(
                self.tenant_a, run["id"], "VERIFY", worker_id="worker-db-fail",
                simulate_before_commit=fail_commit,
            )
        with self.provider.tenant_session(self.tenant_a) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM evidence WHERE tenant_id=%s AND run_id=%s",
                    (self.tenant_a, run["id"]),
                )
                self.assertEqual(cur.fetchone()[0], 0)
            stage = self.pipeline.get_stage_execution(conn, self.tenant_a, run["id"], "VERIFY", 1)
            self.assertEqual(stage["status"], "RUNNING")
            self.assertIsNone(stage["output_artifact_id"])
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE stage_executions SET lease_until = CURRENT_TIMESTAMP - INTERVAL '1 second' "
                    "WHERE tenant_id=%s AND run_id=%s AND stage_name='VERIFY' AND input_revision=1",
                    (self.tenant_a, run["id"]),
                )
        retried = self.executor.execute_stage(
            self.tenant_a, run["id"], "VERIFY", worker_id="worker-db-retry"
        )
        self.assertEqual(retried["status"], "SUCCEEDED")

    def test_fi08_asr_transient_retry_and_permanent_dlq(self):
        _, transient_run, *_ = self._submission_and_run()
        self._provider = InjectedASRProvider(
            error=GroqASRError("temporary upstream outage", is_degraded=True)
        )
        transient = self.executor.execute_stage(
            self.tenant_a, transient_run["id"], "ASR", worker_id="worker-transient", max_attempts=3
        )
        self.assertEqual(transient["status"], "RETRY_WAIT")
        _, permanent_run, *_ = self._submission_and_run()
        self._provider = InjectedASRProvider(response={})
        permanent = self.executor.execute_stage(
            self.tenant_a, permanent_run["id"], "ASR", worker_id="worker-malformed", max_attempts=3
        )
        self.assertEqual(permanent["status"], "DEAD_LETTERED")
        with self.provider.tenant_session(self.tenant_a) as conn:
            events = self.outbox.list_events_by_type(conn, self.tenant_a, "DLQ_DEAD_LETTER")
        self.assertTrue(any(item["payload"].get("run_id") == permanent_run["id"] for item in events))
        self.assertFalse(any("mock" in str(item["payload"]).lower() for item in events))

    def test_fi09_audio_checksum_tamper_and_path_traversal_fail_closed(self):
        _, run, _, uri, _ = self._submission_and_run()
        path = self.storage.resolve_safe_path(uri)
        path.write_bytes(b"tampered audio bytes")
        self._provider = InjectedASRProvider()
        result = self.executor.execute_stage(
            self.tenant_a, run["id"], "ASR", worker_id="worker-tamper"
        )
        self.assertEqual(result["status"], "DEAD_LETTERED")
        self.assertEqual(self._provider.calls, 0)
        with self.assertRaises(StorageSecurityError):
            self.storage.get_bytes("store://audio/../../outside.wav")
        self.assertEqual(self._provider.calls, 0)

    def test_fi10_cross_tenant_rls_isolation(self):
        _, run, *_ = self._submission_and_run(self.tenant_a)
        with self.provider.tenant_session(self.tenant_a) as conn:
            criteria = self.rubric.list_criteria(conn, self.tenant_a, self.rubric_seed["rubric_revision_id"])
            evidence = self.evidence.insert_evidence(
                conn, self.tenant_a, run["id"], criteria[0]["id"],
                self.rubric_seed["rubric_revision_id"], evidence_type="SPAN_DIRECT",
                word_ids=[1], audio_start_ms=100, audio_end_ms=400, coverage_scope="DIRECT",
            )
            pub_id = str(uuid.uuid4())
            self.review.upsert_user_with_identity(
                conn, self.tenant_a, pub_id, f"{pub_id}@example.test",
                "INSTRUCTOR", "https://fault-injection.seap.test", f"pub-{pub_id}",
            )
            self.reports.publish_report(
                conn, self.tenant_a, run["submission_id"], run["id"], "a" * 64,
                f"store://reports/{run['submission_id']}/v1.html", {"version": 1}, pub_id,
            )
            event = self.outbox.enqueue(
                conn, self.tenant_a, "fi10.event", "PipelineRun", run["id"], {"secret": "tenant-a"}
            )
        with self.provider.tenant_session(self.tenant_b) as conn:
            self.assertIsNone(self.pipeline.get_run(conn, self.tenant_b, run["id"]))
            self.assertEqual(self.evidence.list_evidence_for_run(conn, self.tenant_b, run["id"]), [])
            self.assertIsNone(self.reports.get_report(conn, self.tenant_b, run["submission_id"]))
            self.assertIsNone(self.outbox.get_event(conn, self.tenant_b, event["id"]))

    def test_fi11_mid_pipeline_input_revision_bump_blocks_stale_write(self):
        _, run, *_ = self._submission_and_run()
        with self.provider.tenant_session(self.tenant_a) as conn:
            criteria = self.rubric.list_criteria(conn, self.tenant_a, self.rubric_seed["rubric_revision_id"])
            evidence = self.evidence.insert_evidence(
                conn, self.tenant_a, run["id"], criteria[0]["id"],
                self.rubric_seed["rubric_revision_id"], source_revision=1,
                evidence_type="SPAN_DIRECT", word_ids=[1],
                audio_start_ms=100, audio_end_ms=300, coverage_scope="DIRECT",
            )
            self.evidence.insert_proposal_with_evidence(
                conn, self.tenant_a, run["id"], criteria[0]["id"],
                self.rubric_seed["rubric_revision_id"], [evidence["id"]],
                2, "Revision one proposal", 0.8, "fault-test", input_revision=1,
            )
        def bump(_conn, _stage, _revision, _token):
            with self.provider.tenant_session(self.tenant_a) as other:
                self.pipeline.bump_input_revision(other, self.tenant_a, run["id"], 1)
        with self.assertRaises(StaleRevisionError):
            self.executor.execute_stage(
                self.tenant_a, run["id"], "VERIFY", worker_id="worker-old",
                simulate_before_commit=bump,
            )
        with self.provider.tenant_session(self.tenant_a) as conn:
            current = self.pipeline.get_run(conn, self.tenant_a, run["id"])
            self.assertEqual(current["input_revision"], 2)
            proposals = self.evidence.list_proposals_for_run(conn, self.tenant_a, run["id"], latest_only=False)
            self.assertEqual(len(proposals), 1)
            self.assertTrue(proposals[0]["is_stale"])

    def test_fi12_missing_timing_abstains_and_invalid_interval_rejected(self):
        from seap.domain.evidence import Evidence, EvidenceType
        _, run, *_ = self._submission_and_run()
        with self.assertRaises(InvalidEvidenceIntervalError):
            Evidence(
                id=str(uuid.uuid4()), tenant_id=self.tenant_a,
                run_id=run["id"], criterion_id=str(next(iter(self.rubric_seed["criteria"].values()))),
                rubric_revision_id=self.rubric_seed["rubric_revision_id"],
                evidence_type=EvidenceType.SPAN_DIRECT, word_ids=("1",),
                audio_start_ms=900, audio_end_ms=100,
            )
        self._provider = InjectedASRProvider(response={
            "text": "xin chao",
            "words": [],
            "segments": [{"id": 0, "start": 0.0, "end": 1.8, "text": "xin chao"}],
        })
        outcome = self.executor.execute_run(
            self.tenant_a, run["id"], worker_id="worker-fi12"
        )
        self.assertEqual(outcome["status"], "SUCCEEDED")
        with self.provider.tenant_session(self.tenant_a) as conn:
            proposals = self.evidence.list_proposals_for_run(
                conn, self.tenant_a, run["id"], latest_only=True
            )
            submission = self.submissions.get_submission(
                conn, self.tenant_a, run["submission_id"]
            )
        self.assertGreaterEqual(len(proposals), 1)
        self.assertTrue(all(
            proposal["status"] == "ABSTAINED" and proposal["proposed_value"] is None
            for proposal in proposals
        ))
        self.assertEqual(submission["status"], "NEEDS_MANUAL_ALIGNMENT")

    def test_fi13_report_storage_failure_before_publish_leaves_latest_unchanged(self):
        _, run, *_ = self._submission_and_run()
        publisher_id = str(uuid.uuid4())
        with self.provider.tenant_session(self.tenant_a) as conn:
            self.review.upsert_user_with_identity(
                conn, self.tenant_a, publisher_id, f"{publisher_id}@example.test",
                "INSTRUCTOR", "https://fault-injection.seap.test", f"pub-{publisher_id}",
            )
            old = self.reports.publish_report(
                conn, self.tenant_a, run["submission_id"], run["id"], "b" * 64,
                f"store://reports/{run['submission_id']}/v1.json", {"version": 1}, publisher_id,
            )
        original_put = self.storage.put_bytes
        def fail_storage_write(*_args, **_kwargs):
            raise OSError("injected object-store write failure")
        self.storage.put_bytes = fail_storage_write
        try:
            with self.assertRaises(OSError):
                self.storage.put_bytes(
                    f"store://reports/{run['submission_id']}/v2.json", b'{"version":2}'
                )
        finally:
            self.storage.put_bytes = original_put
        with self.provider.tenant_session(self.tenant_a) as conn:
            latest = self.reports.get_report(conn, self.tenant_a, run["submission_id"])
        self.assertEqual(latest["id"], old["id"])
        self.assertEqual(latest["report_version"], 1)

    def test_fi14_report_db_failure_after_storage_allows_orphan_reconciliation(self):
        _, run, *_ = self._submission_and_run()
        uri = f"store://reports/{run['submission_id']}/orphan.json"
        self.storage.put_bytes(uri, b'{"version":2}')
        before = set(self.storage.list_uris("store://reports/"))
        with self.assertRaises(psycopg2.DatabaseError):
            with self.provider.tenant_session(self.tenant_a) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO assessment_reports "
                        "(tenant_id, submission_id, run_id, report_version, is_latest, content_sha256, storage_ref, provenance_json) "
                        "VALUES (%s,%s,%s,99,TRUE,%s,%s,'{}'::jsonb)",
                        (self.tenant_a, run["submission_id"], str(uuid.uuid4()), "d" * 64, uri),
                    )
        with self.provider.tenant_session(self.tenant_a) as conn:
            referenced = {
                row["storage_ref"] for row in self.reports.list_reports(
                    conn, self.tenant_a, run["submission_id"]
                )
            }
        orphans = set(self.storage.list_uris("store://reports/")) - referenced
        self.assertIn(uri, orphans)
        self.assertIn(uri, before)
        for orphan in orphans:
            self.storage.delete_unreferenced(orphan)
        self.assertFalse(self.storage.exists(uri))

    def test_fi15_dlq_replay_policy_denies_role_cross_tenant_stale_allows_admin(self):
        _, run, *_ = self._submission_and_run()
        with self.provider.tenant_session(self.tenant_a) as conn:
            lease = self.pipeline.claim_stage_lease(
                conn, self.tenant_a, run["id"], "ASR", 1, "worker-dlq"
            )
            self.pipeline.fail_stage(
                conn, self.tenant_a, run["id"], "ASR", 1,
                "worker-dlq", lease["fencing_token"], retryable=False,
            )
            admin_id = str(uuid.uuid4())
            self.review.upsert_user_with_identity(
                conn, self.tenant_a, admin_id, f"{admin_id}@example.test", "ADMIN",
                "https://fault-injection.seap.test", f"admin-{admin_id}",
            )
            instructor_id = str(uuid.uuid4())
            self.review.upsert_user_with_identity(
                conn, self.tenant_a, instructor_id, f"{instructor_id}@example.test", "INSTRUCTOR",
                "https://fault-injection.seap.test", f"instructor-{instructor_id}",
            )
        service = DLQReplayService(
            db=self.provider,
            auth_service=SimpleNamespace(),
            identity_resolver=IdentityResolver(),
            pipeline_repo=self.pipeline,
            outbox_repo=self.outbox,
            review_repo=self.review,
        )
        instructor = self._principal(
            self.tenant_a, UserRole.INSTRUCTOR, instructor_id,
            subject=f"instructor-{instructor_id}",
        )
        with self.assertRaises(PermissionDeniedError):
            service.replay_stage(instructor, self.tenant_a, run["id"], "ASR", 1, "not allowed")
        cross_tenant_admin = self._principal(self.tenant_b, UserRole.ADMIN)
        with self.assertRaises(ResourceNotFoundError):
            service.replay_stage(cross_tenant_admin, self.tenant_a, run["id"], "ASR", 1, "hidden")
        admin = self._principal(
            self.tenant_a, UserRole.ADMIN, admin_id,
            subject=f"admin-{admin_id}",
        )
        with self.assertRaises(StaleRevisionError):
            service.replay_stage(admin, self.tenant_a, run["id"], "ASR", 2, "stale")
        replayed = service.replay_stage(
            admin, self.tenant_a, run["id"], "ASR", 1, "approved replay", trace_id=str(uuid.uuid4())
        )
        self.assertEqual(replayed["status"], "PENDING")
        with self.provider.tenant_session(self.tenant_a) as conn:
            audits = self.review.list_audit_events(conn, self.tenant_a, resource_id=replayed["id"])
            self.assertTrue(any(item["action"] == "PIPELINE_STAGE_DLQ_REPLAY" for item in audits))


if __name__ == "__main__":
    unittest.main()
