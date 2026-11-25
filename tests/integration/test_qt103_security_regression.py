"""QT-10.3 Official Security & Privacy Regression Suite (FastAPI + PG16 FORCE RLS)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile
import unittest
import uuid

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import psycopg2

from seap.adapters.http.app import create_app
from seap.adapters.persistence.db import SyncConnectionProvider
from seap.adapters.persistence.repositories.review_repo import ReviewRepository
from seap.adapters.storage.local_s3_store import StorageSecurityError
from seap.bootstrap.container import ServiceContainer
from seap.bootstrap.dev_seed import (
    DEV_ADMIN_ID,
    DEV_INSTRUCTOR_ID,
    DEV_STUDENT_ID,
    DEV_TENANT_ID,
    DevFixtureASRProvider,
    build_vietnamese_presentation_wav,
    seed_dev_environment,
)
from seap.bootstrap.settings import SeapSettings
from tests.integration.test_reliability_fault_injection import ADMIN_URL, APP_ROLE, APP_URL, ROOT


class _XssPayloadASRProvider:
    def transcribe(self, audio_bytes, filename="audio.wav", language="vi"):
        base = DevFixtureASRProvider().transcribe(audio_bytes, filename, language)
        xss_word = "<img src=x onerror=alert(1)><script>evil()</script>"
        base["text"] = f"{xss_word} {base['text']}"
        if base["words"]:
            base["words"][0]["word"] = xss_word
        if base["segments"]:
            base["segments"][0]["text"] = f"{xss_word} {base['segments'][0]['text']}"
        return base


class QT103SecurityRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not ADMIN_URL or not APP_URL:
            raise RuntimeError("QT-10.3 security regression requires ADMIN_URL and APP_URL")
        cls.schema = "test_http_" + uuid.uuid4().hex[:12]
        cls.admin_connection = None
        cls.client = None
        cls.tmp_dir = tempfile.TemporaryDirectory(prefix="seap-qt103-sec-")
        cls._saved_env = {
            key: os.environ.get(key)
            for key in ("DATABASE_URL", "ALEMBIC_VERSION_TABLE_SCHEMA", "SEAP_TEST_SCHEMA")
        }
        cls.tenant_b = "99999999-9999-4999-8999-999999999999"
        cls.other_student_id = "33333333-3333-4333-8333-333333333399"
        cls.unassigned_instructor_id = "22222222-2222-4222-8222-222222222299"
        cls.tenant_b_admin_id = "44444444-4444-4444-8444-444444444499"
        try:
            cls.admin_connection = psycopg2.connect(ADMIN_URL)
            cls.admin_connection.autocommit = True
            with cls.admin_connection.cursor() as cur:
                cur.execute(f'CREATE SCHEMA "{cls.schema}"')
                cur.execute(f'GRANT USAGE ON SCHEMA "{cls.schema}" TO "{APP_ROLE}"')
            cfg = Config(str(ROOT / "alembic.ini"))
            cfg.set_main_option("sqlalchemy.url", ADMIN_URL.replace("%", "%%"))
            os.environ["DATABASE_URL"] = ADMIN_URL
            os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = cls.schema
            os.environ["SEAP_TEST_SCHEMA"] = cls.schema
            command.upgrade(cfg, "head")

            seed_dev_environment(
                admin_dsn=ADMIN_URL,
                app_dsn=APP_URL,
                search_path=cls.schema,
                storage_root=Path(cls.tmp_dir.name),
                seed_sample_submission=False,
            )
            with psycopg2.connect(ADMIN_URL) as conn:
                with conn.cursor() as cur:
                    cur.execute(f'SET search_path TO "{cls.schema}", public')
                    cur.execute(
                        "INSERT INTO tenants (id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        (cls.tenant_b, "Foreign Tenant B"),
                    )
                conn.commit()

            cls.provider = SyncConnectionProvider(dsn=APP_URL, search_path=cls.schema)
            repo = ReviewRepository()
            with cls.provider.tenant_session(DEV_TENANT_ID) as conn:
                repo.upsert_user_with_identity(
                    conn,
                    tenant_id=DEV_TENANT_ID,
                    user_id=cls.other_student_id,
                    issuer="seap-dev-auth",
                    subject="S02",
                    email="s02@seap.local",
                    role="STUDENT",
                )
                repo.upsert_user_with_identity(
                    conn,
                    tenant_id=DEV_TENANT_ID,
                    user_id=cls.unassigned_instructor_id,
                    issuer="seap-dev-auth",
                    subject="instructor-unassigned",
                    email="inst2@seap.local",
                    role="INSTRUCTOR",
                )
            with cls.provider.tenant_session(cls.tenant_b) as conn:
                repo.upsert_user_with_identity(
                    conn,
                    tenant_id=cls.tenant_b,
                    user_id=cls.tenant_b_admin_id,
                    issuer="seap-dev-auth",
                    subject="admin-b",
                    email="adminb@seap.local",
                    role="ADMIN",
                )

            cls.settings = SeapSettings(
                env="development",
                database_url=APP_URL,
                pg_search_path=cls.schema,
                storage_root=Path(cls.tmp_dir.name),
                inline_pipeline_execution=True,
                enable_dev_auth=True,
                enable_pronunciation_prototype=False,
                max_upload_bytes=2 * 1024 * 1024,
            )
            cls.container = ServiceContainer(
                settings=cls.settings,
                mode="api",
                asr_provider=_XssPayloadASRProvider(),
            )
            cls.client = TestClient(create_app(container=cls.container))
        except Exception:
            cls._cleanup_schema()
            raise

    @classmethod
    def _cleanup_schema(cls) -> None:
        conn = getattr(cls, "admin_connection", None)
        if conn is not None:
            try:
                conn.rollback()
                conn.autocommit = True
                with conn.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE')
            finally:
                conn.close()
                cls.admin_connection = None
        tmp = getattr(cls, "tmp_dir", None)
        if tmp is not None:
            tmp.cleanup()
        for key, value in getattr(cls, "_saved_env", {}).items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            if cls.client is not None:
                cls.client.close()
        finally:
            cls._cleanup_schema()
            super().tearDownClass()

    def _headers(self, role: str, subject: str, tenant_id: str = DEV_TENANT_ID) -> dict[str, str]:
        resp = self.client.post(
            "/api/v1/auth/dev-token",
            json={"role": role, "subject": subject, "tenant_id": tenant_id},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    def _create_completed_submission(self) -> tuple[str, str, dict]:
        student = self._headers("STUDENT", "S01")
        admin = self._headers("ADMIN", "admin-demo")
        sub_resp = self.client.post("/api/v1/submissions", headers=student, json={})
        self.assertEqual(sub_resp.status_code, 201, sub_resp.text)
        sid = sub_resp.json()["submission_id"]
        wav = build_vietnamese_presentation_wav(45.0)
        up = self.client.post(
            f"/api/v1/submissions/{sid}/upload",
            headers={**student, "Idempotency-Key": str(uuid.uuid4())},
            json={"filename": "speech.wav", "content_type": "audio/wav", "size_bytes": len(wav)},
        )
        self.assertEqual(up.status_code, 201, up.text)
        session_id = up.json()["upload_session_id"]
        put = self.client.put(
            f"/api/v1/submissions/{sid}/upload/{session_id}",
            headers={**student, "Content-Type": "application/octet-stream"},
            content=wav,
        )
        self.assertEqual(put.status_code, 200, put.text)
        comp = self.client.post(
            f"/api/v1/submissions/{sid}/complete",
            headers={**student, "Idempotency-Key": str(uuid.uuid4())},
            json={"upload_session_id": session_id, "consent_granted": True, "consent_version": "v1.0"},
        )
        self.assertEqual(comp.status_code, 202, comp.text)
        run_id = comp.json()["run_id"]
        assign = self.client.post(
            f"/api/v1/submissions/{sid}/assign-reviewer",
            headers=admin,
            json={"reviewer_user_id": DEV_INSTRUCTOR_ID},
        )
        self.assertEqual(assign.status_code, 201, assign.text)
        instructor = self._headers("INSTRUCTOR", "instructor-demo")
        ws = self.client.get(f"/api/v1/submissions/{sid}/workspace", headers=instructor)
        self.assertEqual(ws.status_code, 200, ws.text)
        return sid, run_id, ws.json()

    def test_01_cross_tenant_rls_and_privilege_boundaries_fail_closed(self) -> None:
        sid, run_id, ws = self._create_completed_submission()
        proposal_id = ws["proposals"][0]["id"]
        crit_id = ws["criteria"][0]["id"]

        foreign_admin = self._headers("ADMIN", "admin-b", tenant_id=self.tenant_b)
        self.assertEqual(self.client.get("/api/v1/submissions", headers=foreign_admin).json()["items"], [])
        for path in (
            f"/api/v1/submissions/{sid}",
            f"/api/v1/submissions/{sid}/workspace",
            f"/api/v1/submissions/{sid}/audio",
            f"/api/v1/submissions/{sid}/reviews",
            f"/api/v1/submissions/{sid}/feedback",
            f"/api/v1/submissions/{sid}/reports",
            f"/api/v1/runs/{run_id}",
            f"/api/v1/runs/{run_id}/transcript",
            f"/api/v1/runs/{run_id}/evidence",
        ):
            r = self.client.get(path, headers=foreign_admin)
            self.assertEqual(r.status_code, 404, f"{path} leaked across tenants: {r.status_code} {r.text}")

        # Horizontal escalation: S02 and unassigned instructor cannot access S01
        other_student = self._headers("STUDENT", "S02")
        unassigned_inst = self._headers("INSTRUCTOR", "instructor-unassigned")
        for actor in (other_student, unassigned_inst):
            self.assertIn(
                self.client.get(f"/api/v1/submissions/{sid}/workspace", headers=actor).status_code,
                (403, 404),
            )
            self.assertIn(
                self.client.get(f"/api/v1/submissions/{sid}/audio", headers=actor).status_code,
                (403, 404),
            )

        # Vertical escalation: Student S01 cannot execute reviewer/admin endpoints
        student = self._headers("STUDENT", "S01")
        self.assertEqual(
            self.client.post(
                f"/api/v1/runs/{run_id}/evidence",
                headers=student,
                json={"evidence_type": "SPAN_DIRECT", "criterion_id": crit_id, "start_ms": 100, "end_ms": 500},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/proposals/{proposal_id}/reviews",
                headers=student,
                json={"expected_revision": 0, "action": "ACCEPT"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/submissions/{sid}/assign-reviewer",
                headers=student,
                json={"reviewer_user_id": DEV_INSTRUCTOR_ID},
            ).status_code,
            403,
        )

    def test_02_authorization_precedes_storage_io(self) -> None:
        sid, run_id, ws = self._create_completed_submission()
        instructor = self._headers("INSTRUCTOR", "instructor-demo")
        for p in ws["proposals"]:
            self.client.post(
                f"/api/v1/proposals/{p['id']}/reviews",
                headers=instructor,
                json={"expected_revision": 0, "action": "OVERRIDE", "final_value": 8.0, "reason": "OK"},
            )
        pub = self.client.post(
            f"/api/v1/submissions/{sid}/reports/publish",
            headers={**instructor, "Idempotency-Key": str(uuid.uuid4())},
            json={"expected_revision": 1, "run_id": run_id, "rubric_revision_id": ws["rubric_revision"]["id"]},
        )
        self.assertEqual(pub.status_code, 201, pub.text)

        calls = []
        orig_read_range = self.container.storage.read_range
        orig_get_bytes = self.container.storage.get_bytes

        def spy_read_range(*args, **kwargs):
            calls.append(("read_range", args[0]))
            return orig_read_range(*args, **kwargs)

        def spy_get_bytes(*args, **kwargs):
            calls.append(("get_bytes", args[0]))
            return orig_get_bytes(*args, **kwargs)

        self.container.storage.read_range = spy_read_range
        self.container.storage.get_bytes = spy_get_bytes
        try:
            foreign_admin = self._headers("ADMIN", "admin-b", tenant_id=self.tenant_b)
            other_student = self._headers("STUDENT", "S02")
            for actor in (foreign_admin, other_student):
                self.assertIn(self.client.get(f"/api/v1/submissions/{sid}/audio", headers=actor).status_code, (403, 404))
                self.assertIn(self.client.get(f"/api/v1/submissions/{sid}/reports/1", headers=actor).status_code, (403, 404))
            self.assertEqual(calls, [], f"Unauthorized request triggered storage I/O: {calls}")
        finally:
            self.container.storage.read_range = orig_read_range
            self.container.storage.get_bytes = orig_get_bytes

    def test_03_xss_escaping_and_sha256_provenance_in_published_report(self) -> None:
        sid, run_id, ws = self._create_completed_submission()
        instructor = self._headers("INSTRUCTOR", "instructor-demo")
        xss_reason = '<img src=x onerror=alert(1)><script>evil()</script>'
        for p in ws["proposals"]:
            r = self.client.post(
                f"/api/v1/proposals/{p['id']}/reviews",
                headers=instructor,
                json={"expected_revision": 0, "action": "OVERRIDE", "final_value": 8.5, "reason": xss_reason},
            )
            self.assertEqual(r.status_code, 201, r.text)

        # Concurrent stale revision review must return 409 Conflict
        stale_rev = self.client.post(
            f"/api/v1/proposals/{ws['proposals'][0]['id']}/reviews",
            headers=instructor,
            json={"expected_revision": 0, "action": "ACCEPT"},
        )
        self.assertEqual(stale_rev.status_code, 409, stale_rev.text)

        pub = self.client.post(
            f"/api/v1/submissions/{sid}/reports/publish",
            headers={**instructor, "Idempotency-Key": str(uuid.uuid4())},
            json={"expected_revision": 1, "run_id": run_id, "rubric_revision_id": ws["rubric_revision"]["id"]},
        )
        self.assertEqual(pub.status_code, 201, pub.text)
        html_resp = self.client.get(f"/api/v1/submissions/{sid}/reports/1", headers=instructor)
        self.assertEqual(html_resp.status_code, 200)
        low = html_resp.text.lower()
        self.assertNotIn("<script>evil", low)
        self.assertNotIn("<img src=x", low)
        self.assertIn("&lt;script&gt;evil()&lt;/script&gt;", low)
        self.assertEqual(
            html_resp.headers.get("x-report-sha256"),
            hashlib.sha256(html_resp.content).hexdigest(),
        )

    def test_04_path_traversal_range_bounds_and_upload_limits(self) -> None:
        for bad_uri in (
            "store://audio/../../etc/passwd",
            "store://audio/%2e%2e/secret.wav",
            "store://features/x.json",
            "store://qa/x.json",
            "file:///etc/passwd",
        ):
            with self.assertRaises(StorageSecurityError):
                self.container.storage.resolve_safe_path(bad_uri)

        sid, _, _ = self._create_completed_submission()
        student = self._headers("STUDENT", "S01")
        for bad_range in ("bytes=99999999-", "bytes=0-1,2-3", "items=0-10"):
            r = self.client.get(
                f"/api/v1/submissions/{sid}/audio",
                headers={**student, "Range": bad_range},
            )
            self.assertEqual(r.status_code, 416, f"Range {bad_range} expected 416, got {r.status_code}")

        # Exceed max_upload_bytes (2 MB configured for this suite)
        sub = self.client.post("/api/v1/submissions", headers=student, json={}).json()
        oversize = self.client.post(
            f"/api/v1/submissions/{sub['submission_id']}/upload",
            headers={**student, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "filename": "huge.wav",
                "content_type": "audio/wav",
                "size_bytes": self.settings.max_upload_bytes + 1,
            },
        )
        self.assertEqual(oversize.status_code, 422, oversize.text)


if __name__ == "__main__":
    unittest.main()
