from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
import uuid
import wave
from pathlib import Path

import psycopg2
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from seap.adapters.persistence.db import SyncConnectionProvider
from seap.adapters.http.app import create_app
from seap.bootstrap.dev_seed import (
    DEV_ADMIN_ID, DEV_INSTRUCTOR_ID, DEV_STUDENT_ID, DEV_TENANT_ID,
    DevFixtureASRProvider, build_vietnamese_presentation_wav, seed_dev_environment,
)
from seap.bootstrap.settings import SeapSettings
from seap.bootstrap.container import ServiceContainer
from tests.integration.test_reliability_fault_injection import ADMIN_URL, APP_URL

ROOT = Path(__file__).resolve().parents[2]
APP_ROLE = "seap_app_user"


def make_silence_wav(duration_seconds: float = 1.0) -> bytes:
    import io
    frames = int(16000 * duration_seconds)
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * frames)
    return output.getvalue()


class _InjectedFixtureProvider:
    def transcribe(self, audio_bytes, filename="audio.wav", language="vi"):
        return DevFixtureASRProvider().transcribe(audio_bytes, filename, language)


class _ErrorProvider:
    def __init__(self, status_code: int):
        self.status_code = status_code

    def transcribe(self, audio_bytes, filename="audio.wav", language="vi"):
        from seap.voice.groq_adapter import GroqASRError
        raise GroqASRError(
            str(self.status_code), status_code=self.status_code,
            is_degraded=self.status_code == 503,
        )


class QT091EndToEndIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not ADMIN_URL or not APP_URL:
            raise RuntimeError("Live PG16 E2E tests require ADMIN_URL and APP_URL")
        cls.schema = "test_e2e_" + uuid.uuid4().hex[:12]
        cls.admin_connection = None
        cls.client = None
        cls.tmp_dir = tempfile.TemporaryDirectory(prefix="seap-qt091-e2e-")
        cls._saved_env = {k: os.environ.get(k) for k in
                          ("DATABASE_URL", "ALEMBIC_VERSION_TABLE_SCHEMA", "SEAP_TEST_SCHEMA")}
        try:
            cls.admin_connection = psycopg2.connect(ADMIN_URL)
            cls.admin_connection.autocommit = True
            with cls.admin_connection.cursor() as cur:
                cur.execute("SHOW server_version_num")
                version = int(cur.fetchone()[0])
                if not 160000 <= version < 170000:
                    raise RuntimeError(f"PostgreSQL 16 required, got {version}")
                cur.execute(f'CREATE SCHEMA "{cls.schema}"')
                cur.execute(f'GRANT USAGE ON SCHEMA "{cls.schema}" TO "{APP_ROLE}"')
            cfg = Config(str(ROOT / "alembic.ini"))
            cfg.set_main_option("sqlalchemy.url", ADMIN_URL.replace("%", "%%"))
            os.environ["DATABASE_URL"] = ADMIN_URL
            os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = cls.schema
            os.environ["SEAP_TEST_SCHEMA"] = cls.schema
            command.upgrade(cfg, "head")
            cls.provider = SyncConnectionProvider(APP_URL, search_path=cls.schema)
            with cls.provider.open_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT current_user, r.rolsuper, current_schema() FROM pg_roles r WHERE r.rolname=current_user")
                    role, superuser, schema = cur.fetchone()
            if role != APP_ROLE or superuser or schema != cls.schema:
                raise RuntimeError("APP_URL must connect as non-superuser seap_app_user in isolated schema")
            cls.seed = seed_dev_environment(
                admin_dsn=ADMIN_URL, app_dsn=APP_URL, search_path=cls.schema,
                storage_root=Path(cls.tmp_dir.name), seed_sample_submission=False,
            )
            cls.settings = SeapSettings(
                env="development", database_url=APP_URL, pg_search_path=cls.schema,
                storage_root=Path(cls.tmp_dir.name), inline_pipeline_execution=True,
                enable_dev_auth=True, enable_pronunciation_prototype=False,
            )
            cls.container = ServiceContainer(
                settings=cls.settings, mode="api", asr_provider=_InjectedFixtureProvider()
            )
            cls.client = TestClient(create_app(container=cls.container))
        except Exception:
            cls._cleanup_schema()
            raise

    @classmethod
    def _cleanup_schema(cls):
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
    def tearDownClass(cls):
        try:
            if cls.client is not None:
                cls.client.close()
        finally:
            cls._cleanup_schema()
            super().tearDownClass()

    def _token(self, role="STUDENT", subject="S01", tenant=DEV_TENANT_ID, client=None):
        client = client or self.client
        response = client.post("/api/v1/auth/dev-token",
                               json={"role": role, "subject": subject, "tenant_id": tenant})
        self.assertEqual(response.status_code, 200, response.text)
        token = response.json().get("access_token") or response.json().get("token")
        self.assertTrue(token, response.json())
        return {"Authorization": f"Bearer {token}"}

    def _admin(self, client=None):
        return self._token("ADMIN", "admin-demo", client=client)

    def _instructor(self, client=None):
        return self._token("INSTRUCTOR", "instructor-demo", client=client)

    def _student(self, client=None):
        return self._token(client=client)

    def _new_submission(self, client=None):
        client = client or self.client
        headers = self._student(client=client)
        response = client.post("/api/v1/submissions", headers=headers, json={})
        self.assertIn(response.status_code, (200, 201), response.text)
        body = response.json()
        sid = body.get("submission_id") or body.get("id") or body.get("submission", {}).get("id")
        self.assertTrue(sid, body)
        return headers, str(sid)

    def _upload_and_complete(self, audio=None, *, consent=True, key=None, client=None):
        client = client or self.client
        headers, sid = self._new_submission(client)
        payload = audio if audio is not None else build_vietnamese_presentation_wav(45.0)
        response = client.post(
            f"/api/v1/submissions/{sid}/upload",
            headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())},
            json={"filename": "speech.wav", "content_type": "audio/wav", "size_bytes": len(payload)},
        )
        self.assertEqual(response.status_code, 201, response.text)
        session_id = response.json()["upload_session_id"]
        put = client.put(
            f"/api/v1/submissions/{sid}/upload/{session_id}",
            headers={**headers, "Content-Type": "application/octet-stream"}, content=payload,
        )
        self.assertIn(put.status_code, (200, 201, 204), put.text)
        complete = client.post(
            f"/api/v1/submissions/{sid}/complete",
            headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
            json={"upload_session_id": session_id, "consent_granted": consent, "consent_version": "v1.0"},
        )
        return headers, sid, complete

    def _publish(self, headers, sid, run_id, rubric_revision_id, revision, key=None):
        return self.client.post(
            f"/api/v1/submissions/{sid}/reports/publish",
            headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())},
            json={"run_id": run_id, "rubric_revision_id": rubric_revision_id,
                  "expected_revision": revision},
        )

    def test_01_full_e2e_45s_wav_submit_pipeline_review_report_v1_reopen_br11_v2(self):
        admin, instructor = self._admin(), self._instructor()
        headers, sid, complete = self._upload_and_complete(key="qt091-full-e2e-upload")
        self.assertEqual(complete.status_code, 202, complete.text)
        run_id = str(complete.json()["run_id"])
        run_response = self.client.get(f"/api/v1/runs/{run_id}", headers=headers)
        self.assertEqual(run_response.status_code, 200, run_response.text)
        run = run_response.json()
        self.assertEqual(run.get("status"), "READY_FOR_REVIEW", run)
        stages = run.get("stage_executions", run.get("stages", []))
        self.assertEqual(len(stages), 5, stages)
        self.assertTrue(all(str(s.get("status", "")).upper() == "SUCCEEDED" for s in stages), stages)

        assigned = self.client.post(
            f"/api/v1/submissions/{sid}/assign-reviewer", headers=admin,
            json={"reviewer_user_id": DEV_INSTRUCTOR_ID},
        )
        self.assertEqual(assigned.status_code, 201, assigned.text)
        workspace_resp = self.client.get(f"/api/v1/submissions/{sid}/workspace", headers=instructor)
        self.assertEqual(workspace_resp.status_code, 200, workspace_resp.text)
        ws = workspace_resp.json()
        self.assertFalse(ws.get("pronunciation_enabled", True))
        self.assertEqual(len(ws["criteria"]), 2, ws)
        self.assertEqual(len(ws["levels"]), 8, ws)
        self.assertEqual(len(ws["observable_rules"]), 8, ws)
        rubric_id = ws["rubric_revision"]["id"]
        proposals = ws.get("proposals", [])
        self.assertTrue(proposals, ws)
        self.assertEqual(len([p for p in proposals if not p.get("is_stale")]), 2, ws)

        audio = self.client.get(f"/api/v1/submissions/{sid}/audio",
                                headers={**instructor, "Range": "bytes=0-1023"})
        self.assertEqual(audio.status_code, 206, audio.text)

        criteria = ws["criteria"]
        rules = ws["observable_rules"]
        crit1_id, crit2_id = criteria[0]["id"], criteria[1]["id"]
        rule_obs03_id = next(r["id"] for r in rules if r.get("rule_code") == "OBS-RULE-03")
        rule_obs07_id = next(r["id"] for r in rules if r.get("rule_code") == "OBS-RULE-07")
        for evidence_payload in (
            {"evidence_type": "SPAN_DIRECT", "criterion_id": crit1_id, "rule_id": rule_obs03_id,
             "start_ms": 200, "end_ms": 1300, "text_span": "Xin chào thầy cô", "source_revision": 1},
            {"evidence_type": "ABSENCE_OBSERVED", "criterion_id": crit2_id, "rule_id": rule_obs07_id,
             "coverage_scope": "closing_70_to_100pct", "source_revision": 1},
        ):
            evidence = self.client.post(f"/api/v1/runs/{run_id}/evidence",
                                        headers=instructor, json=evidence_payload)
            self.assertIn(evidence.status_code, (200, 201), evidence.text)

        for code, action, score, reason in (
            (criteria[0].get("criterion_code"), "ACCEPT", None, ""),
            (criteria[1].get("criterion_code"), "OVERRIDE", 8.75, "Điều chỉnh theo bằng chứng"),
        ):
            proposal = next(p for p in proposals if p.get("criterion_id") == (crit1_id if action == "ACCEPT" else crit2_id))
            payload = {"expected_revision": 0, "action": action}
            if score is not None:
                payload.update(final_value=score, reason=reason)
            result = self.client.post(f"/api/v1/proposals/{proposal['id']}/reviews",
                                      headers=instructor, json=payload)
            self.assertIn(result.status_code, (200, 201), result.text)

        v1 = self._publish(instructor, sid, run_id, rubric_id, 1, "qt091-report-v1")
        self.assertEqual(v1.status_code, 201, v1.text)
        report1 = v1.json()
        report_id, version1 = report1["report_id"], report1["version"]
        digest1 = report1["content_sha256"]
        self.assertTrue(digest1, report1)
        html1 = self.client.get(f"/api/v1/submissions/{sid}/reports/{version1}", headers=instructor)
        self.assertEqual(html1.status_code, 200, html1.text[:500])
        self.assertEqual(html1.headers["X-Report-SHA256"], digest1)
        self.assertEqual(hashlib.sha256(html1.content).hexdigest(), digest1)
        self.assertIn("BR-15", html1.text)
        self.assertNotIn("<script", html1.text.lower())

        reopened = self.client.post(f"/api/v1/submissions/{sid}/reopen", headers=instructor)
        self.assertIn(reopened.status_code, (200, 202), reopened.text)
        correction = self.client.post(
            f"/api/v1/runs/{run_id}/transcript/corrections", headers=instructor,
            json={"expected_revision": 1, "corrected_text": "Bản chép lời đã hiệu chỉnh", "edits": []},
        )
        self.assertEqual(correction.status_code, 201, correction.text)
        stale_resp = self.client.get(f"/api/v1/submissions/{sid}/workspace", headers=instructor)
        self.assertEqual(stale_resp.status_code, 200, stale_resp.text)
        stale_proposals = stale_resp.json().get("proposals", [])
        self.assertTrue(stale_proposals, stale_resp.json())
        self.assertTrue(all(p.get("is_stale") for p in stale_proposals), stale_proposals)
        blocked = self._publish(instructor, sid, run_id, rubric_id, 2)
        self.assertEqual(blocked.status_code, 422, blocked.text)

        reprocessed = self.client.post(f"/api/v1/runs/{run_id}/reprocess",
                                       headers={**instructor, "Idempotency-Key": "qt091-reprocess"}, json={})
        self.assertEqual(reprocessed.status_code, 202, reprocessed.text)
        refreshed = self.client.get(f"/api/v1/submissions/{sid}/workspace", headers=instructor)
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        proposals2 = refreshed.json().get("proposals", [])
        current = [p for p in proposals2 if not p.get("is_stale")]
        self.assertEqual(len(current), 2, refreshed.text)
        self.assertTrue(all(int(p.get("proposal_revision", 0)) == 2 for p in current), current)
        for proposal in current:
            payload = {"expected_revision": 0, "action": "OVERRIDE",
                       "final_value": 9.00, "reason": "Hiệu chỉnh sau khi xử lý lại"}
            result = self.client.post(f"/api/v1/proposals/{proposal['id']}/reviews",
                                      headers=instructor, json=payload)
            self.assertIn(result.status_code, (200, 201), result.text)
        v2 = self._publish(instructor, sid, run_id, rubric_id, 2, "qt091-report-v2")
        self.assertEqual(v2.status_code, 201, v2.text)
        report2 = v2.json()
        self.assertTrue(report2["is_latest"], report2)
        self.assertNotEqual(report2["content_sha256"], digest1)
        listing = self.client.get(f"/api/v1/submissions/{sid}/reports", headers=instructor)
        self.assertEqual(listing.status_code, 200, listing.text)
        rows = listing.json().get("items", [])
        self.assertTrue(rows, listing.json())
        v1row = next(r for r in rows if int(r.get("report_version", 0)) == 1)
        self.assertFalse(v1row["is_latest"], v1row)
        html1_again = self.client.get(f"/api/v1/submissions/{sid}/reports/1", headers=instructor)
        self.assertEqual(html1_again.status_code, 200, html1_again.text[:500])
        self.assertEqual(html1_again.content, html1.content)
        self.assertEqual(hashlib.sha256(html1_again.content).hexdigest(), digest1)

    def test_02_corrupt_and_silent_audio_fails_closed_at_verify_stage(self):
        cases = (b"not-a-wave-file", make_silence_wav(1.0))
        for payload in cases:
            headers, sid, complete = self._upload_and_complete(audio=payload)
            self.assertEqual(complete.status_code, 202, complete.text)
            run_id = str(complete.json()["run_id"])
            run_resp = self.client.get(f"/api/v1/runs/{run_id}", headers=headers)
            self.assertEqual(run_resp.status_code, 200, run_resp.text)
            body = run_resp.json()
            stages = body.get("stage_executions", body.get("stages", []))
            verify = next((s for s in stages if str(s.get("stage_name", "")).upper() == "VERIFY"), None)
            self.assertIsNotNone(verify, body)
            self.assertEqual(str(verify.get("status", "")).upper(), "DEAD_LETTERED", body)
            submission_resp = self.client.get(f"/api/v1/submissions/{sid}", headers=headers)
            self.assertEqual(submission_resp.status_code, 200, submission_resp.text)
            self.assertEqual(str(submission_resp.json().get("status", "")).upper(), "FAILED")
            self.assertEqual([str(s.get("stage_name", "")).upper() for s in stages], ["VERIFY"], stages)
            if payload == make_silence_wav(1.0):
                with self.provider.tenant_session(DEV_TENANT_ID) as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT count(*) FROM outbox_events WHERE event_type='DLQ_DEAD_LETTER' AND payload->>'run_id'=%s",
                                    (run_id,))
                        self.assertGreater(cur.fetchone()[0], 0)

    def test_03_groq_network_error_fails_closed_no_silent_mock_fallback(self):
        for status, expected in ((503, "RETRY_WAIT"), (401, "DEAD_LETTERED")):
            container = ServiceContainer(settings=self.settings, mode="api", asr_provider=_ErrorProvider(status))
            with TestClient(create_app(container=container)) as client:
                student = self._token("STUDENT", "S01", client=client)
                created = client.post("/api/v1/submissions", headers=student, json={})
                self.assertIn(created.status_code, (200, 201), created.text)
                sid = str(created.json().get("submission_id") or created.json().get("id"))
                audio = build_vietnamese_presentation_wav(45.0)
                up = client.post(f"/api/v1/submissions/{sid}/upload",
                                 headers={**student, "Idempotency-Key": str(uuid.uuid4())},
                                 json={"filename": "speech.wav", "content_type": "audio/wav",
                                       "size_bytes": len(audio)})
                self.assertEqual(up.status_code, 201, up.text)
                session = up.json()["upload_session_id"]
                put = client.put(f"/api/v1/submissions/{sid}/upload/{session}",
                                 headers={**student, "Content-Type": "application/octet-stream"}, content=audio)
                self.assertIn(put.status_code, (200, 201, 204), put.text)
                done = client.post(f"/api/v1/submissions/{sid}/complete",
                                   headers={**student, "Idempotency-Key": str(uuid.uuid4())},
                                   json={"upload_session_id": session, "consent_granted": True,
                                         "consent_version": "v1.0"})
                self.assertEqual(done.status_code, 202, done.text)
                run_id = str(done.json()["run_id"])
                run_resp = client.get(f"/api/v1/runs/{run_id}", headers=student)
                self.assertEqual(run_resp.status_code, 200, run_resp.text)
                run = run_resp.json()
                stages = run.get("stage_executions", run.get("stages", []))
                asr = next((s for s in stages if str(s.get("stage_name", "")).upper() == "ASR"), None)
                self.assertIsNotNone(asr, run)
                self.assertEqual(str(asr.get("status", "")).upper(), expected, run)
                submission_resp = client.get(f"/api/v1/submissions/{sid}", headers=student)
                self.assertEqual(submission_resp.status_code, 200, submission_resp.text)
                if status == 401:
                    self.assertEqual(str(submission_resp.json().get("status", "")).upper(), "FAILED")
                with self.provider.tenant_session(DEV_TENANT_ID) as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT count(*) FROM score_proposals WHERE run_id=%s", (run_id,))
                        self.assertEqual(cur.fetchone()[0], 0)
                        cur.execute("SELECT status FROM stage_executions WHERE run_id=%s AND stage_name='ASR'", (run_id,))
                        row = cur.fetchone()
                        self.assertIsNotNone(row)
                        self.assertEqual(str(row[0]).upper(), expected)
                transcript_uri = f"store://transcripts/{DEV_TENANT_ID}/{sid}/{run_id}/v1.json"
                self.assertFalse(container.storage.exists(transcript_uri))

    def test_04_unconsented_submission_blocked_fail_closed(self):
        headers, sid, complete = self._upload_and_complete(consent=False)
        self.assertEqual(complete.status_code, 422, complete.text)
        with self.provider.tenant_session(DEV_TENANT_ID) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM pipeline_runs WHERE submission_id=%s", (sid,))
                self.assertEqual(cur.fetchone()[0], 0)
                cur.execute("SELECT count(*) FROM audio_assets WHERE submission_id=%s", (sid,))
                self.assertEqual(cur.fetchone()[0], 0)

    def test_05_dev_seed_idempotency_and_sample_submission(self):
        schema = "test_e2e_" + uuid.uuid4().hex[:12]
        admin = psycopg2.connect(ADMIN_URL)
        admin.autocommit = True
        storage = Path(tempfile.mkdtemp(prefix="seap-qt091-seed-"))
        try:
            with admin.cursor() as cur:
                cur.execute(f'CREATE SCHEMA "{schema}"')
                cur.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO "{APP_ROLE}"')
            cfg = Config(str(ROOT / "alembic.ini"))
            cfg.set_main_option("sqlalchemy.url", ADMIN_URL.replace("%", "%%"))
            old_ver_schema = os.environ.get("ALEMBIC_VERSION_TABLE_SCHEMA")
            old_test_schema = os.environ.get("SEAP_TEST_SCHEMA")
            os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = schema
            os.environ["SEAP_TEST_SCHEMA"] = schema
            try:
                command.upgrade(cfg, "head")
            finally:
                if old_ver_schema is None:
                    os.environ.pop("ALEMBIC_VERSION_TABLE_SCHEMA", None)
                else:
                    os.environ["ALEMBIC_VERSION_TABLE_SCHEMA"] = old_ver_schema
                if old_test_schema is None:
                    os.environ.pop("SEAP_TEST_SCHEMA", None)
                else:
                    os.environ["SEAP_TEST_SCHEMA"] = old_test_schema
            first = seed_dev_environment(admin_dsn=ADMIN_URL, app_dsn=APP_URL, search_path=schema,
                                         storage_root=storage, seed_sample_submission=True)
            second = seed_dev_environment(admin_dsn=ADMIN_URL, app_dsn=APP_URL, search_path=schema,
                                          storage_root=storage, seed_sample_submission=True)
            self.assertEqual(first["tenant_id"], second["tenant_id"])
            self.assertTrue(first["sample_submission"]["created"], first)
            self.assertFalse(second["sample_submission"]["created"], second)
            self.assertEqual(first["sample_submission"]["submission_id"],
                             second["sample_submission"]["submission_id"])
            settings = SeapSettings(env="development", database_url=APP_URL, pg_search_path=schema,
                                    storage_root=storage, inline_pipeline_execution=True,
                                    enable_dev_auth=True, enable_pronunciation_prototype=False)
            container = ServiceContainer(settings=settings, mode="api", asr_provider=_InjectedFixtureProvider())
            with TestClient(create_app(container=container)) as client:
                instructor = self._token("INSTRUCTOR", "instructor-demo", client=client)
                sid = first["sample_submission"]["submission_id"]
                workspace = client.get(f"/api/v1/submissions/{sid}/workspace", headers=instructor)
                self.assertEqual(workspace.status_code, 200, workspace.text)
                ws = workspace.json()
                self.assertEqual(str(ws["submission"]["status"]).upper(), "READY_FOR_REVIEW", ws)
        finally:
            try:
                admin.rollback()
                admin.autocommit = True
                with admin.cursor() as cur:
                    cur.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            finally:
                admin.close()
                import shutil
                shutil.rmtree(storage, ignore_errors=True)

    def test_06_ui_pages_and_security_boundaries_on_integrated_app(self):
        for path in ("/login", "/student", "/reviewer", "/report"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, f"{path}: {response.text[:500]}")
        student = self._student()
        headers, sid, complete = self._upload_and_complete()
        self.assertEqual(complete.status_code, 202, complete.text)
        run_id = str(complete.json()["run_id"])
        forbidden = self.client.post(f"/api/v1/runs/{run_id}/reprocess",
                                     headers={**student, "Idempotency-Key": str(uuid.uuid4())}, json={})
        self.assertEqual(forbidden.status_code, 403, forbidden.text)
        foreign = self._token("INSTRUCTOR", "instructor-demo", tenant=str(uuid.uuid4()))
        cross_tenant = self.client.get(f"/api/v1/runs/{run_id}", headers=foreign)
        self.assertEqual(cross_tenant.status_code, 404, cross_tenant.text)


if __name__ == "__main__":
    unittest.main()
