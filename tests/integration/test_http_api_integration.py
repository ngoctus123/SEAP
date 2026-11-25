"""Live PostgreSQL 16 integration coverage for the HTTP API.

Configure SEAP_TEST_ADMIN_URL and SEAP_TEST_APP_URL to point at a disposable
PostgreSQL 16 database. These tests intentionally exercise the API as the
non-superuser application role and use real tenant RLS policies.
"""
import hashlib
import json
import math
import os
import tempfile
import unittest
import uuid
import wave
import io
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from seap.adapters.http.app import create_app
from seap.adapters.persistence.db import SyncConnectionProvider
from seap.bootstrap.container import ServiceContainer
from seap.bootstrap.settings import SeapSettings
from tests.integration.test_reliability_fault_injection import (
    APP_ROLE,
    APP_URL,
    ADMIN_URL,
    ROOT,
    InjectedASRProvider,
    make_speech_wav,
)
from tools.seed_rubric_v1 import seed_rubric_v1


SAFE_DATABASES = {"seap_test", "seap_test_db", "test_seap"}


def _database_name(url):
    return urlparse(url or "").path.lstrip("/").split("/", 1)[0].split("?")[0]


def _assert_safe_database(url):
    name = _database_name(url)
    if name not in SAFE_DATABASES:
        raise RuntimeError(
            f"Refusing HTTP integration tests against {name!r}; "
            f"allowed databases: {sorted(SAFE_DATABASES)}"
        )
    return name


def _body(response):
    try:
        return response.json()
    except ValueError:
        return {}


def _error(response):
    payload = _body(response)
    return payload.get("error", {}) if isinstance(payload, dict) else {}


class HttpApiIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "test_http_" + uuid.uuid4().hex[:12]
        cls.admin_connection = None
        cls.provider = None
        cls.client = None
        cls.tenant_a = str(uuid.uuid4())
        cls.tenant_b = str(uuid.uuid4())
        cls.instructor_id = str(uuid.uuid4())
        cls.student_id = str(uuid.uuid4())
        cls.other_student_id = str(uuid.uuid4())
        cls.unassigned_instructor_id = str(uuid.uuid4())
        cls.admin_id = str(uuid.uuid4())
        cls.tenant_b_instructor_id = str(uuid.uuid4())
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
                        f"HTTP integration tests require PostgreSQL 16; server_version_num={version_num}"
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
                    (cls.tenant_a, "HTTP integration A", cls.tenant_b, "HTTP integration B"),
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
                raise RuntimeError(
                    "APP_URL must use non-superuser seap_app_user in the isolated test schema"
                )

            with cls.provider.tenant_session(cls.tenant_a) as conn:
                cls.rubric_seed = seed_rubric_v1(conn, cls.tenant_a)

            cls.tmp_dir = tempfile.TemporaryDirectory(prefix="seap-http-test-")
            cls.settings = SeapSettings(
                env="development",
                database_url=APP_URL,
                pg_search_path=cls.schema,
                storage_root=Path(cls.tmp_dir.name),
                enable_dev_auth=True,
                enable_pronunciation_prototype=False,
            )
            cls.container = ServiceContainer(
                settings=cls.settings,
                mode="api",
                asr_provider=InjectedASRProvider(),
            )
            cls.client = TestClient(create_app(container=cls.container))
            cls._seed_identity_rows()
        except Exception as exc:
            cls._cleanup_schema()
            cls._restore_environment()
            raise RuntimeError(
                "PostgreSQL 16 HTTP integration setup failed; configure disposable "
                "SEAP_TEST_ADMIN_URL and SEAP_TEST_APP_URL. "
                f"Original error: {type(exc).__name__}: {exc}"
            ) from exc

    @classmethod
    def _seed_identity_rows(cls):
        """Create tenant-scoped users and issuer/subject identities."""
        from seap.adapters.persistence.repositories.review_repo import ReviewRepository

        repository = ReviewRepository()
        identities = (
            (cls.tenant_a, cls.instructor_id, "instructor-http@example.test", "INSTRUCTOR", "instructor-a"),
            (cls.tenant_a, cls.unassigned_instructor_id, "unassigned-http@example.test", "INSTRUCTOR", "unassigned-inst"),
            (cls.tenant_a, cls.admin_id, "admin-http@example.test", "ADMIN", "admin-a"),
            (cls.tenant_b, cls.tenant_b_instructor_id, "instructor-b@example.test", "INSTRUCTOR", "instructor-b"),
        )
        for tenant_id, user_id, email, role, subject in identities:
            with cls.provider.tenant_session(tenant_id) as conn:
                repository.upsert_user_with_identity(
                    conn, tenant_id, user_id, email, role, cls.settings.jwt_issuer, subject
                )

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
        tmp_dir = getattr(cls, "tmp_dir", None)
        if tmp_dir is not None:
            tmp_dir.cleanup()
        cls._restore_environment()

    @classmethod
    def tearDownClass(cls):
        try:
            if getattr(cls, "client", None) is not None:
                cls.client.close()
            cls._cleanup_schema()
        finally:
            super().tearDownClass()

    def _token(self, role="INSTRUCTOR", user_id=None, tenant_id=None, subject=None,
               enable_dev_auth=None, env=None):
        payload = {
            "subject": subject or (
                "instructor-b" if tenant_id == self.tenant_b and role == "INSTRUCTOR" else
                "student-b" if tenant_id == self.tenant_b and role == "STUDENT" else
                "instructor-a" if role == "INSTRUCTOR" else
                "admin-a" if role == "ADMIN" else
                "student-a" if user_id == self.student_id else
                "other-student" if user_id == self.other_student_id else
                f"{role.lower()}-http-subject"
            ),
            "role": role,
            "tenant_id": tenant_id or self.tenant_a,
            "user_id": user_id or self.instructor_id,
            "email": f"{role.lower()}@example.test",
        }
        if enable_dev_auth is not None or env is not None:
            settings = SeapSettings(
                env=env or "development",
                database_url=APP_URL,
                pg_search_path=self.schema,
                storage_root=Path(self.tmp_dir.name),
                enable_dev_auth=False if enable_dev_auth is None else enable_dev_auth,
                enable_pronunciation_prototype=False,
            )
            c = ServiceContainer(settings=settings, mode="api", asr_provider=InjectedASRProvider())
            response = TestClient(create_app(container=c)).post("/api/v1/auth/dev-token", json=payload)
        else:
            response = self.client.post("/api/v1/auth/dev-token", json=payload)
        return response

    def _auth(self, role="INSTRUCTOR", user_id=None, tenant_id=None, subject=None):
        subject_by_user = {
            self.instructor_id: "instructor-a",
            self.unassigned_instructor_id: "unassigned-inst",
            self.admin_id: "admin-a",
            self.student_id: "student-a",
            self.other_student_id: "other-student",
        }
        resolved_subject = subject or (
            "instructor-b" if tenant_id == self.tenant_b and role == "INSTRUCTOR" else
            "student-b" if tenant_id == self.tenant_b and role == "STUDENT" else
            subject_by_user.get(user_id or self.instructor_id)
        )
        response = self._token(role, user_id, tenant_id, subject=resolved_subject)
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {_body(response)['access_token']}"}

    def _create_submission(self, headers=None, title="HTTP integration speech"):
        response = self.client.post(
            "/api/v1/submissions",
            json={"title": title, "consent_version": "v1.0"},
            headers=headers or self._auth("STUDENT", self.student_id),
        )
        self.assertEqual(response.status_code, 201, response.text)
        return _body(response)

    def _upload_and_complete(self, submission_id, headers=None, idempotency_key=None):
        headers = headers or self._auth("STUDENT", self.student_id)
        audio = make_speech_wav(2.0)
        init = self.client.post(
            f"/api/v1/submissions/{submission_id}/upload",
            json={
                "filename": "speech.wav",
                "content_type": "audio/wav",
                "size_bytes": len(audio),
                "sha256": hashlib.sha256(audio).hexdigest(),
            },
            headers={**headers, "Idempotency-Key": f"init-{uuid.uuid4()}"},
        )
        self.assertEqual(init.status_code, 201, init.text)
        upload = _body(init)
        target = upload.get("upload_target") or upload.get("upload_url")
        if target and target.startswith("/"):
            put = self.client.put(target, content=audio, headers={**headers, "Content-Type": "audio/wav"})
        else:
            put = self.client.put(
                f"/api/v1/submissions/{submission_id}/upload/{upload['upload_session_id']}",
                content=audio,
                headers={**headers, "Content-Type": "audio/wav"},
            )
        self.assertIn(put.status_code, (200, 201, 204), put.text)
        payload = {"upload_session_id": upload["upload_session_id"], "consent_granted": True}
        complete_headers = dict(headers)
        if idempotency_key:
            complete_headers["Idempotency-Key"] = idempotency_key
        complete = self.client.post(
            f"/api/v1/submissions/{submission_id}/complete",
            json=payload,
            headers=complete_headers,
        )
        return complete, payload, complete_headers

    def test_01_health_readiness_and_database_outage(self):
        health = self.client.get("/healthz")
        self.assertEqual(health.status_code, 200, health.text)
        ready = self.client.get("/readyz")
        self.assertEqual(ready.status_code, 200, ready.text)
        original = self.container.db
        try:
            class UnavailableDB:
                def healthcheck(self):
                    return False

                def connection(self, *args, **kwargs):
                    raise OSError("postgresql://secret:password@db.internal/seap")

                def tenant_session(self, *args, **kwargs):
                    raise OSError("postgresql://secret:password@db.internal/seap")
            self.container.db = UnavailableDB()
            self.assertEqual(self.client.get("/healthz").status_code, 200)
            failed = self.client.get("/readyz")
            self.assertEqual(failed.status_code, 503, failed.text)
            self.assertEqual(_error(failed).get("code"), "DEPENDENCY_UNAVAILABLE")
            self.assertNotIn("postgresql://", failed.text)
            self.assertNotIn("password", failed.text.lower())
        finally:
            self.container.db = original

    def test_02_dev_auth_and_me(self):
        token = self._token()
        self.assertEqual(token.status_code, 200, token.text)
        auth = {"Authorization": f"Bearer {_body(token)['access_token']}"}
        me = self.client.get("/api/v1/auth/me", headers=auth)
        self.assertEqual(me.status_code, 200, me.text)
        self.assertTrue(_body(me).get("internal_user_id"))
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)
        self.assertEqual(
            self.client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid"}).status_code,
            401,
        )
        self.assertEqual(self._token(enable_dev_auth=False).status_code, 404)
        self.assertEqual(self._token(env="production").status_code, 404)

    def test_03_submission_upload_consent_and_idempotency(self):
        headers = self._auth("STUDENT", self.student_id)
        submission = self._create_submission(headers)
        sid = submission["submission_id"]
        audio = make_speech_wav(2.0)
        init = self.client.post(
            f"/api/v1/submissions/{sid}/upload",
            json={"filename": "speech.wav", "content_type": "audio/wav",
                  "size_bytes": len(audio), "sha256": hashlib.sha256(audio).hexdigest()},
            headers={**headers, "Idempotency-Key": f"init-{uuid.uuid4()}"},
        )
        self.assertEqual(init.status_code, 201, init.text)
        session = _body(init)
        put = self.client.put(
            f"/api/v1/submissions/{sid}/upload/{session['upload_session_id']}",
            content=audio,
            headers={**headers, "Content-Type": "audio/wav"},
        )
        self.assertIn(put.status_code, (200, 201, 204), put.text)
        payload = {"upload_session_id": session["upload_session_id"], "consent_granted": False}
        denied = self.client.post(
            f"/api/v1/submissions/{sid}/complete", json=payload,
            headers={**headers, "Idempotency-Key": f"consent-denied-{uuid.uuid4()}"}
        )
        self.assertEqual(denied.status_code, 422, denied.text)
        payload["consent_granted"] = True
        idem = {**headers, "Idempotency-Key": f"complete-{uuid.uuid4()}"}
        first = self.client.post(f"/api/v1/submissions/{sid}/complete", json=payload, headers=idem)
        self.assertEqual(first.status_code, 202, first.text)
        replay = self.client.post(f"/api/v1/submissions/{sid}/complete", json=payload, headers=idem)
        self.assertEqual(replay.status_code, 202, replay.text)
        mismatch = self.client.post(
            f"/api/v1/submissions/{sid}/complete",
            json={**payload, "consent_version": "different"},
            headers=idem,
        )
        self.assertEqual(mismatch.status_code, 409, mismatch.text)
        self.assertEqual(_error(mismatch).get("code"), "IDEMPOTENCY_CONFLICT")

    def test_04_tenant_student_and_instructor_authorization(self):
        submission = self._create_submission(self._auth("STUDENT", self.student_id))
        sid = submission["submission_id"]
        tenant_b = self._auth("INSTRUCTOR", self.instructor_id, self.tenant_b)
        concealed = self.client.get(f"/api/v1/submissions/{sid}", headers=tenant_b)
        self.assertEqual(concealed.status_code, 404, concealed.text)
        tenant_b_student = self._auth("STUDENT", self.student_id, self.tenant_b)
        concealed_student = self.client.get(
            f"/api/v1/submissions/{sid}", headers=tenant_b_student
        )
        self.assertEqual(concealed_student.status_code, 404, concealed_student.text)
        student_other = self._auth("STUDENT", self.other_student_id)
        denied = self.client.get(f"/api/v1/submissions/{sid}", headers=student_other)
        self.assertEqual(denied.status_code, 403, denied.text)
        unassigned = self._auth("INSTRUCTOR", self.unassigned_instructor_id)
        denied = self.client.get(f"/api/v1/submissions/{sid}", headers=unassigned)
        self.assertEqual(denied.status_code, 403, denied.text)
        listing = self.client.get("/api/v1/submissions", headers=unassigned)
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertEqual(_body(listing).get("items"), [])
        assigned = self._auth("INSTRUCTOR", self.instructor_id)
        # Assignment is made through the supported reviewer-assignment API.
        assign = self.client.post(
            f"/api/v1/submissions/{sid}/assign-reviewer",
            json={"reviewer_user_id": self.instructor_id},
            headers=self._auth("ADMIN", self.admin_id),
        )
        self.assertIn(assign.status_code, (200, 201), assign.text)
        allowed = self.client.get(f"/api/v1/submissions/{sid}", headers=assigned)
        self.assertEqual(allowed.status_code, 200, allowed.text)

    def _assign_and_run(self, sid, headers_student, run_pipeline=True):
        assigned = self.client.post(
            f"/api/v1/submissions/{sid}/assign-reviewer",
            json={"reviewer_user_id": self.instructor_id},
            headers=self._auth("ADMIN", self.admin_id),
        )
        self.assertIn(assigned.status_code, (200, 201), assigned.text)
        if run_pipeline:
            submission = self.client.get(f"/api/v1/submissions/{sid}", headers=headers_student)
            self.assertEqual(submission.status_code, 200, submission.text)
            run_id = _body(submission).get("run_id")
            if not run_id:
                ws = _body(self.client.get(
                    f"/api/v1/submissions/{sid}/workspace",
                    headers=self._auth("INSTRUCTOR", self.instructor_id),
                ))
                run_id = (ws.get("latest_run") or {}).get("id") or ws.get("run_id")
            self.assertTrue(run_id, "completed submission must expose its run_id")
            self.container.pipeline_executor.execute_run(
                self.tenant_a, run_id, worker_id="test-api-worker"
            )

    def test_05_pipeline_transcript_revision_and_stale_proposals(self):
        student = self._auth("STUDENT", self.student_id)
        submission = self._create_submission(student)
        sid = submission["submission_id"]
        complete, _, _ = self._upload_and_complete(sid, student, f"pipeline-{uuid.uuid4()}")
        self.assertEqual(complete.status_code, 202, complete.text)
        run_id = _body(complete).get("run_id")
        self.assertTrue(run_id, complete.text)
        self._assign_and_run(sid, student)
        headers = self._auth("INSTRUCTOR", self.instructor_id)
        run = self.client.get(f"/api/v1/runs/{run_id}", headers=headers)
        self.assertEqual(run.status_code, 200, run.text)
        transcript = self.client.get(f"/api/v1/runs/{run_id}/transcript", headers=headers)
        self.assertEqual(transcript.status_code, 200, transcript.text)
        original = _body(transcript)
        correction = self.client.post(
            f"/api/v1/runs/{run_id}/transcript/corrections",
            json={"expected_revision": 1, "corrected_text": "Xin chào, đây là bài trình bày đã sửa.", "edits": []},
            headers=headers,
        )
        self.assertEqual(correction.status_code, 201, correction.text)
        self.assertEqual(_body(correction).get("revision"), 2)
        self.assertEqual(_body(correction).get("status"), "CURRENT")
        self.assertEqual(_body(correction).get("raw_text"), original.get("raw_text"))
        stale = self.client.post(
            f"/api/v1/runs/{run_id}/transcript/corrections",
            json={"expected_revision": 1, "corrected_text": "stale", "edits": []},
            headers=headers,
        )
        self.assertEqual(stale.status_code, 409, stale.text)
        workspace = self.client.get(f"/api/v1/submissions/{sid}/workspace", headers=headers)
        self.assertEqual(workspace.status_code, 200, workspace.text)
        proposals = _body(workspace).get("proposals", [])
        self.assertTrue(proposals)
        self.assertTrue(all(
            item.get("prompt_revision") == "input_rev:1" and item.get("is_stale")
            for item in proposals
        ))

    def test_06_evidence_validation_and_pagination(self):
        student = self._auth("STUDENT", self.student_id)
        submission = self._create_submission(student)
        sid = submission["submission_id"]
        complete, _, _ = self._upload_and_complete(sid, student, f"evidence-{uuid.uuid4()}")
        self.assertEqual(complete.status_code, 202, complete.text)
        self._assign_and_run(sid, student, run_pipeline=False)
        run_id = _body(complete)["run_id"]
        headers = self._auth("INSTRUCTOR", self.instructor_id)
        run = _body(self.client.get(f"/api/v1/runs/{run_id}", headers=headers))
        rubric_revision_id = run.get("rubric_revision_id") or str(self.rubric_seed.get("rubric_revision_id"))
        criterion_id = str(next(iter(self.rubric_seed["criteria"].values())))
        direct = self.client.post(
            f"/api/v1/runs/{run_id}/evidence",
            json={"evidence_type": "SPAN_DIRECT", "criterion_id": criterion_id,
                  "start_ms": 100, "end_ms": 500, "source_revision": 1},
            headers=headers,
        )
        self.assertEqual(direct.status_code, 201, direct.text)
        invalid = self.client.post(
            f"/api/v1/runs/{run_id}/evidence",
            json={"evidence_type": "SPAN_DIRECT", "criterion_id": criterion_id,
                  "start_ms": 500, "end_ms": 100, "source_revision": 1},
            headers=headers,
        )
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertIn("INVALID_EVIDENCE_INTERVAL", invalid.text)
        no_scope = self.client.post(
            f"/api/v1/runs/{run_id}/evidence",
            json={"evidence_type": "ABSENCE_OBSERVED", "criterion_id": criterion_id,
                  "source_revision": 1},
            headers=headers,
        )
        self.assertEqual(no_scope.status_code, 422, no_scope.text)
        scoped = self.client.post(
            f"/api/v1/runs/{run_id}/evidence",
            json={"evidence_type": "ABSENCE_OBSERVED", "criterion_id": criterion_id,
                  "coverage_scope": "FULL_RECORDING", "source_revision": 1},
            headers=headers,
        )
        self.assertEqual(scoped.status_code, 201, scoped.text)
        page = self.client.get(f"/api/v1/runs/{run_id}/evidence?limit=1&offset=0", headers=headers)
        self.assertEqual(page.status_code, 200, page.text)
        self.assertLessEqual(len(_body(page).get("items", [])), 1)

    def test_07_audio_streaming_and_range_errors(self):
        student = self._auth("STUDENT", self.student_id)
        submission = self._create_submission(student)
        sid = submission["submission_id"]
        complete, _, _ = self._upload_and_complete(sid, student, f"audio-{uuid.uuid4()}")
        self.assertEqual(complete.status_code, 202, complete.text)
        self._assign_and_run(sid, student, run_pipeline=False)
        headers = self._auth("INSTRUCTOR", self.instructor_id)
        full = self.client.get(f"/api/v1/submissions/{sid}/audio", headers=headers)
        self.assertEqual(full.status_code, 200, full.text)
        ranged = self.client.get(
            f"/api/v1/submissions/{sid}/audio", headers={**headers, "Range": "bytes=0-99"}
        )
        self.assertEqual(ranged.status_code, 206, ranged.text)
        self.assertEqual(len(ranged.content), 100)
        self.assertEqual(ranged.headers.get("content-range"), f"bytes 0-99/{len(full.content)}")
        invalid = self.client.get(
            f"/api/v1/submissions/{sid}/audio", headers={**headers, "Range": "bytes=999999999-"}
        )
        self.assertEqual(invalid.status_code, 416, invalid.text)
        self.assertNotIn(str(Path(self.tmp_dir.name)), full.text)

    def test_08_hitl_review_validation_and_immutability(self):
        # A completed run is needed to create a rubric proposal. The endpoint
        # under test is deliberately exercised through the public review API.
        student = self._auth("STUDENT", self.student_id)
        submission = self._create_submission(student)
        complete, _, _ = self._upload_and_complete(
            submission["submission_id"], student, f"review-{uuid.uuid4()}"
        )
        self.assertEqual(complete.status_code, 202, complete.text)
        self._assign_and_run(submission["submission_id"], student)
        headers = self._auth("INSTRUCTOR", self.instructor_id)
        workspace = self.client.get(
            f"/api/v1/submissions/{submission['submission_id']}/workspace", headers=headers
        )
        self.assertEqual(workspace.status_code, 200, workspace.text)
        proposals = _body(workspace).get("proposals", [])
        self.assertTrue(proposals, "pipeline must produce rubric proposals for review")
        proposal_id = proposals[0].get("proposal_id") or proposals[0].get("id")
        before = json.dumps(proposals[0], sort_keys=True, default=str)
        blank = self.client.post(
            f"/api/v1/proposals/{proposal_id}/reviews",
            json={"expected_revision": 0, "action": "REJECT", "reason": "  "},
            headers=headers,
        )
        self.assertEqual(blank.status_code, 422, blank.text)
        missing_value = self.client.post(
            f"/api/v1/proposals/{proposal_id}/reviews",
            json={"expected_revision": 0, "action": "OVERRIDE", "reason": "override"},
            headers=headers,
        )
        self.assertEqual(missing_value.status_code, 422, missing_value.text)
        accepted = self.client.post(
            f"/api/v1/proposals/{proposal_id}/reviews",
            json={"expected_revision": 0, "action": "ACCEPT"},
            headers=headers,
        )
        self.assertEqual(accepted.status_code, 201, accepted.text)
        stale = self.client.post(
            f"/api/v1/proposals/{proposal_id}/reviews",
            json={"expected_revision": 0, "action": "ACCEPT"},
            headers=headers,
        )
        self.assertEqual(stale.status_code, 409, stale.text)
        after = self.client.get(
            f"/api/v1/submissions/{submission['submission_id']}/workspace", headers=headers
        )
        self.assertEqual(after.status_code, 200, after.text)
        current = next(
            item for item in _body(after).get("proposals", [])
            if (item.get("proposal_id") or item.get("id")) == proposal_id
        )
        self.assertEqual(json.dumps(current, sort_keys=True, default=str), before)

    def test_09_feedback_role_and_revision_gates(self):
        # Feedback event IDs are exposed by the submission feedback ledger
        # after pipeline execution.
        student = self._auth("STUDENT", self.student_id)
        submission = self._create_submission(student)
        complete, _, _ = self._upload_and_complete(
            submission["submission_id"], student, f"feedback-{uuid.uuid4()}"
        )
        self.assertEqual(complete.status_code, 202, complete.text)
        self._assign_and_run(submission["submission_id"], student)
        instructor = self._auth("INSTRUCTOR", self.instructor_id)
        initial_workspace = self.client.get(
            f"/api/v1/submissions/{submission['submission_id']}/workspace", headers=instructor
        )
        self.assertEqual(initial_workspace.status_code, 200, initial_workspace.text)
        initial_proposals = _body(initial_workspace).get("proposals", [])
        self.assertTrue(initial_proposals)
        initial_id = initial_proposals[0].get("proposal_id") or initial_proposals[0].get("id")
        initial_accept = self.client.post(
            f"/api/v1/proposals/{initial_id}/reviews",
            json={"expected_revision": 0, "action": "ACCEPT"}, headers=instructor,
        )
        self.assertEqual(initial_accept.status_code, 201, initial_accept.text)
        ledger = self.client.get(
            f"/api/v1/submissions/{submission['submission_id']}/feedback", headers=instructor
        )
        self.assertEqual(ledger.status_code, 200, ledger.text)
        events = _body(ledger).get("feedback_events", [])
        self.assertTrue(events, "pipeline should emit at least one feedback event")
        event_id = events[0].get("id") or events[0].get("feedback_event_id")
        raw = self.client.post(
            f"/api/v1/feedback-events/{event_id}/annotations",
            json={"expected_revision": 0, "verification_status": "RAW"},
            headers=instructor,
        )
        self.assertEqual(raw.status_code, 422, raw.text)
        student_attempt = self.client.post(
            f"/api/v1/feedback-events/{event_id}/annotations",
            json={"expected_revision": 0, "verification_status": "REVIEWED"},
            headers=student,
        )
        self.assertEqual(student_attempt.status_code, 403, student_attempt.text)
        reviewed = self.client.post(
            f"/api/v1/feedback-events/{event_id}/annotations",
            json={"expected_revision": 0, "verification_status": "REVIEWED"},
            headers=instructor,
        )
        self.assertEqual(reviewed.status_code, 201, reviewed.text)
        instructor_adjudicate = self.client.post(
            f"/api/v1/feedback-events/{event_id}/annotations",
            json={"expected_revision": 1, "verification_status": "ADJUDICATED"},
            headers=instructor,
        )
        self.assertEqual(instructor_adjudicate.status_code, 403, instructor_adjudicate.text)
        admin = self._auth("ADMIN", self.admin_id)
        adjudicated = self.client.post(
            f"/api/v1/feedback-events/{event_id}/annotations",
            json={"expected_revision": 1, "verification_status": "ADJUDICATED"},
            headers=admin,
        )
        self.assertEqual(adjudicated.status_code, 201, adjudicated.text)
        stale = self.client.post(
            f"/api/v1/feedback-events/{event_id}/annotations",
            json={"expected_revision": 1, "verification_status": "REVIEWED"},
            headers=admin,
        )
        self.assertEqual(stale.status_code, 409, stale.text)

    def test_10_immutable_report_versions_and_xss_escaping(self):
        student = self._auth(
            "STUDENT", self.student_id,
            subject="<script>alert('student')</script>",
        )
        submission = self._create_submission(student, title="<script>alert('submission')</script>")
        sid = submission["submission_id"]
        complete, _, _ = self._upload_and_complete(sid, student, f"report-{uuid.uuid4()}")
        self.assertEqual(complete.status_code, 202, complete.text)
        self._assign_and_run(sid, student)
        run_id = _body(complete)["run_id"]
        instructor = self._auth("INSTRUCTOR", self.instructor_id)
        workspace = self.client.get(f"/api/v1/submissions/{sid}/workspace", headers=instructor)
        self.assertEqual(workspace.status_code, 200, workspace.text)
        payload = _body(workspace)
        rubric_revision_id = (
            (payload.get("rubric_revision") or {}).get("id")
            or payload.get("rubric_revision_id")
            or str(self.rubric_seed.get("rubric_revision_id"))
        )
        publish_url = f"/api/v1/submissions/{sid}/reports/publish"
        publish_headers = {**instructor, "Idempotency-Key": f"report-{uuid.uuid4()}"}
        publish_body = {
            "expected_revision": 1, "run_id": run_id,
            "rubric_revision_id": rubric_revision_id,
        }
        blocked = self.client.post(publish_url, json=publish_body, headers=publish_headers)
        self.assertEqual(blocked.status_code, 422, blocked.text)
        proposals = payload.get("proposals", [])
        self.assertTrue(proposals, "report test requires generated criterion proposals")
        for proposal in proposals:
            proposal_id = proposal.get("proposal_id") or proposal.get("id")
            accepted = self.client.post(
                f"/api/v1/proposals/{proposal_id}/reviews",
                json={
                    "expected_revision": 0,
                    "action": "OVERRIDE",
                    "reason": "<script>alert('xss')</script>",
                    "final_value": 1.0,
                },
                headers=instructor,
            )
            self.assertEqual(accepted.status_code, 201, accepted.text)
        publish_headers["Idempotency-Key"] = f"report-v1-{uuid.uuid4()}"
        first = self.client.post(publish_url, json=publish_body, headers=publish_headers)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(_body(first).get("version"), 1)
        self.assertEqual(_body(first).get("status", "FINALIZED"), "FINALIZED")
        report_v1 = self.client.get(f"/api/v1/submissions/{sid}/reports/1", headers=instructor)
        self.assertEqual(report_v1.status_code, 200, report_v1.text)
        v1_bytes = report_v1.content
        self.assertNotIn(b"<script>", v1_bytes.lower())
        self.assertIn(b"&lt;script&gt;", v1_bytes.lower())
        self.assertEqual(report_v1.headers.get("x-report-sha256"), hashlib.sha256(v1_bytes).hexdigest())
        reopen = self.client.post(f"/api/v1/submissions/{sid}/reopen", headers=instructor)
        self.assertIn(reopen.status_code, (200, 201), reopen.text)
        proposals = _body(self.client.get(
            f"/api/v1/submissions/{sid}/workspace", headers=instructor
        )).get("proposals", [])
        for proposal in proposals:
            proposal_id = proposal.get("proposal_id") or proposal.get("id")
            override = self.client.post(
                f"/api/v1/proposals/{proposal_id}/reviews",
                json={"expected_revision": 1, "action": "OVERRIDE",
                      "reason": "Second review", "final_value": 1.0},
                headers=instructor,
            )
            self.assertEqual(override.status_code, 201, override.text)
        second = self.client.post(
            publish_url, json=publish_body,
            headers={**instructor, "Idempotency-Key": f"report-v2-{uuid.uuid4()}"},
        )
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(_body(second).get("version"), 2)
        latest = self.client.get(f"/api/v1/submissions/{sid}/reports/1", headers=instructor)
        self.assertEqual(latest.content, v1_bytes)
        self.assertEqual(latest.headers.get("x-report-sha256"), hashlib.sha256(v1_bytes).hexdigest())
        report_list = self.client.get(f"/api/v1/submissions/{sid}/reports", headers=instructor)
        self.assertEqual(report_list.status_code, 200, report_list.text)
        report_items = _body(report_list).get("items", _body(report_list).get("reports", []))
        self.assertTrue(any(item.get("version", item.get("report_version")) == 2 and item.get("is_latest") is True for item in report_items))
        self.assertTrue(any(item.get("version", item.get("report_version")) == 1 and item.get("is_latest") is False for item in report_items))

    def test_11_reviewer_workspace_contract(self):
        student = self._auth("STUDENT", self.student_id)
        submission = self._create_submission(student)
        complete, _, _ = self._upload_and_complete(
            submission["submission_id"], student, f"workspace-{uuid.uuid4()}"
        )
        self.assertEqual(complete.status_code, 202, complete.text)
        self._assign_and_run(submission["submission_id"], student)
        instructor = self._auth("INSTRUCTOR", self.instructor_id)
        response = self.client.get(
            f"/api/v1/submissions/{submission['submission_id']}/workspace",
            headers=instructor,
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = _body(response)
        for key in ("criteria", "levels", "observable_rules", "proposals", "decisions"):
            self.assertIn(key, payload)
        self.assertFalse(payload.get("pronunciation_enabled", True))

    def test_12_error_envelope_and_no_sensitive_leaks(self):
        response = self.client.get(
            "/api/v1/submissions/not-a-valid-id",
            headers={"Authorization": "Bearer invalid"},
        )
        self.assertIn(response.status_code, (401, 404, 422), response.text)
        payload = _body(response)
        self.assertEqual(set(payload), {"error"})
        error = payload["error"]
        for key in ("code", "message", "trace_id"):
            self.assertIn(key, error)
        trace_id = response.headers.get("x-trace-id")
        self.assertTrue(trace_id)
        self.assertEqual(trace_id, error["trace_id"])
        lowered = response.text.lower()
        for secret in ("postgresql://", "password", str(Path(self.tmp_dir.name)), "traceback"):
            self.assertNotIn(secret.lower(), lowered)
