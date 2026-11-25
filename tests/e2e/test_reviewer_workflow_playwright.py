"""QT-10.3 Automated Playwright Browser E2E Suite for Academic Reading Room UI."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
import urllib.request
import uuid

from alembic import command
from alembic.config import Config
from playwright.sync_api import sync_playwright
import psycopg2
import uvicorn

from seap.adapters.http.app import create_app
from seap.bootstrap.container import ServiceContainer
from seap.bootstrap.dev_seed import (
    DEV_INSTRUCTOR_ID,
    DEV_TENANT_ID,
    DevFixtureASRProvider,
    build_vietnamese_presentation_wav,
    seed_dev_environment,
)
from seap.bootstrap.settings import SeapSettings
from tests.integration.test_reliability_fault_injection import ADMIN_URL, APP_ROLE, APP_URL, ROOT

EVIDENCE_DIR = ROOT / "tests" / "evidence" / "qt10_3_playwright"


class _InjectedFixtureProvider:
    asr_mode = "dev-fixture"

    def transcribe(self, audio_bytes, filename="audio.wav", language="vi"):
        return DevFixtureASRProvider().transcribe(audio_bytes, filename, language)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _launch_chromium(pw):
    for channel in ("chrome", "msedge", None):
        try:
            kwargs = {"headless": True}
            if channel:
                kwargs["channel"] = channel
            return pw.chromium.launch(**kwargs)
        except Exception:
            continue
    raise RuntimeError("No Chromium/Chrome/Edge browser executable available for Playwright")


class ReviewerWorkflowPlaywrightE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not ADMIN_URL or not APP_URL:
            raise RuntimeError("Playwright E2E tests require ADMIN_URL and APP_URL")
        cls.schema = "test_e2e_" + uuid.uuid4().hex[:12]
        cls.admin_connection = None
        cls.tmp_dir = tempfile.TemporaryDirectory(prefix="seap-qt103-pw-")
        cls.server = None
        cls.server_thread = None
        cls._saved_env = {
            key: os.environ.get(key)
            for key in ("DATABASE_URL", "ALEMBIC_VERSION_TABLE_SCHEMA", "SEAP_TEST_SCHEMA")
        }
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
            settings = SeapSettings(
                env="development",
                database_url=APP_URL,
                pg_search_path=cls.schema,
                storage_root=Path(cls.tmp_dir.name),
                inline_pipeline_execution=True,
                enable_dev_auth=True,
                enable_pronunciation_prototype=False,
            )
            container = ServiceContainer(
                settings=settings,
                mode="api",
                asr_provider=_InjectedFixtureProvider(),
            )
            cls.port = _find_free_port()
            cls.base_url = f"http://127.0.0.1:{cls.port}"
            uv_cfg = uvicorn.Config(
                create_app(container=container),
                host="127.0.0.1",
                port=cls.port,
                log_level="warning",
            )
            cls.server = uvicorn.Server(uv_cfg)
            cls.server_thread = threading.Thread(target=cls.server.run, daemon=True)
            cls.server_thread.start()

            deadline = time.time() + 15.0
            while time.time() < deadline:
                try:
                    with urllib.request.urlopen(f"{cls.base_url}/healthz", timeout=1.0) as resp:
                        if resp.status == 200:
                            break
                except Exception:
                    time.sleep(0.15)
            else:
                raise RuntimeError("Live Uvicorn server failed to start within 15s")

            EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            cls._cleanup_all()
            raise

    @classmethod
    def _cleanup_all(cls) -> None:
        if getattr(cls, "server", None) is not None:
            cls.server.should_exit = True
            cls.server.force_exit = True
        if getattr(cls, "server_thread", None) is not None:
            cls.server_thread.join(timeout=5.0)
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
        cls._cleanup_all()
        super().tearDownClass()

    def test_full_student_to_reviewer_br11_report_v1_v2_and_responsive(self) -> None:
        wav_path = Path(self.tmp_dir.name) / "student_speech_45s.wav"
        wav_path.write_bytes(build_vietnamese_presentation_wav(45.0))

        console_errors: list[str] = []
        page_errors: list[str] = []
        local_http_failures: list[str] = []

        with sync_playwright() as pw:
            browser = _launch_chromium(pw)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error" and "fonts.g" not in msg.text
                else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "response",
                lambda resp: local_http_failures.append(f"{resp.status} {resp.url}")
                if resp.url.startswith(self.base_url) and resp.status >= 400
                else None,
            )

            try:
                # 1. Student Login & Upload Flow (BR-01 + BR-14)
                page.goto(f"{self.base_url}/login", wait_until="domcontentloaded")
                page.click("#fillStudentBtn")
                page.click("#loginSubmitBtn")
                page.wait_for_url("**/student**")

                consent = page.locator("#consentCheckbox")
                self.assertFalse(consent.is_checked(), "Consent checkbox must default unchecked (BR-01)")
                self.assertTrue(page.locator("#submitAudioBtn").is_disabled())

                page.set_input_files("#audioFileInput", str(wav_path))
                self.assertTrue(
                    page.locator("#submitAudioBtn").is_disabled(),
                    "Submit must stay disabled until consent is checked",
                )
                consent.check()
                self.assertFalse(page.locator("#submitAudioBtn").is_disabled())
                page.click("#submitAudioBtn")

                # Wait for pipeline completion and detail rendering
                page.wait_for_selector("#submissionDetail:not([hidden])", timeout=20_000)
                page.wait_for_function(
                    "() => (document.getElementById('studentAudio')?.getAttribute('src') || '').startsWith('blob:')",
                    timeout=15_000,
                )
                student_text = page.locator("body").inner_text()
                for forbidden in ("Rubric", "Score Proposal", "OVERRIDE", "Bảng Điểm"):
                    self.assertNotIn(forbidden, student_text)

                submission_id = page.evaluate(
                    """() => {
                        const sel = document.querySelector('#studentSubmissionsList [data-submission-id][aria-current="true"]')
                            || document.querySelector('#studentSubmissionsList [data-submission-id]');
                        return sel ? sel.dataset.submissionId : null;
                    }"""
                )
                self.assertTrue(submission_id, "Selected submission ID missing on /student")
                page.screenshot(path=str(EVIDENCE_DIR / "01_student_submitted.png"))

                # Assign reviewer via ADMIN API so instructor-demo is authorized (BR-14)
                assign_ok = page.evaluate(
                    """async ([baseUrl, tid, sid, instId]) => {
                        const tok = await fetch(`${baseUrl}/api/v1/auth/dev-token`, {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json'},
                            body: JSON.stringify({role: 'ADMIN', subject: 'admin-demo', tenant_id: tid})
                        }).then(r => r.json());
                        const res = await fetch(`${baseUrl}/api/v1/submissions/${sid}/assign-reviewer`, {
                            method: 'POST',
                            headers: {
                                'Content-Type': 'application/json',
                                'Authorization': `Bearer ${tok.access_token}`
                            },
                            body: JSON.stringify({reviewer_user_id: instId})
                        });
                        return res.status;
                    }""",
                    [self.base_url, DEV_TENANT_ID, submission_id, DEV_INSTRUCTOR_ID],
                )
                self.assertEqual(assign_ok, 201)

                # 2. Instructor Login & Reviewer Workspace (Academic Reading Room Layout A1)
                page.click("#logoutBtn")
                page.wait_for_url("**/login**")
                page.click("#fillInstructorBtn")
                page.click("#loginSubmitBtn")
                page.wait_for_url("**/reviewer**")

                page.wait_for_selector(f'#queueList [data-submission-id="{submission_id}"]', timeout=15_000)
                page.click(f'#queueList [data-submission-id="{submission_id}"]')
                page.wait_for_selector("#rubricCardsContainer .rubric-row", timeout=15_000)
                page.wait_for_selector("#transcriptContainer .transcript-token", timeout=15_000)
                self.assertTrue(page.locator("#pronSimulationBadge").is_visible())
                self.assertFalse(page.locator("#asrModeBadge").is_hidden())

                # Verify collapsible queue rail 264px <-> 56px
                page.click("#toggleQueueRailBtn")
                self.assertEqual(
                    page.locator("#workspaceGrid").get_attribute("data-rail-collapsed"),
                    "true",
                )
                page.click("#toggleQueueRailBtn")
                self.assertEqual(
                    page.locator("#workspaceGrid").get_attribute("data-rail-collapsed"),
                    "false",
                )

                # Create manual SPAN_DIRECT evidence via composer
                page.click("#toggleEvidenceFormBtn")
                page.wait_for_selector("#evidenceForm:not([hidden])")
                first_crit_val = page.eval_on_selector(
                    "#evidenceCriterionSelect option:nth-child(2)",
                    "el => el.value",
                )
                page.select_option("#evidenceCriterionSelect", first_crit_val)
                page.fill("#evidenceStartMs", "1000")
                page.fill("#evidenceEndMs", "3000")
                page.click("#saveEvidenceBtn")
                page.wait_for_selector("#evidenceForm[hidden]", state="attached", timeout=10_000)

                # Decide Criterion 1 (ACCEPT) and Criterion 2 (OVERRIDE with required reason)
                rows = page.locator("#rubricCardsContainer .rubric-row")
                self.assertEqual(rows.count(), 2)
                rows.nth(0).click()
                page.select_option("#decisionAction", "ACCEPT")
                page.click("#saveDecisionBtn")
                page.wait_for_timeout(400)

                rows.nth(1).click()
                page.select_option("#decisionAction", "OVERRIDE")
                page.fill("#finalValueInput", "8.75")
                page.fill("#decisionReason", "")
                self.assertTrue(
                    page.locator("#saveDecisionBtn").is_disabled(),
                    "OVERRIDE without reason must keep saveDecisionBtn disabled",
                )
                page.fill("#decisionReason", "Cấu trúc 3 phần rõ ràng, dùng đúng thuật ngữ")
                self.assertFalse(page.locator("#saveDecisionBtn").is_disabled())
                page.click("#saveDecisionBtn")
                page.wait_for_timeout(500)

                # Reload page to prove PostgreSQL persistence
                page.reload(wait_until="domcontentloaded")
                page.wait_for_selector("#rubricCardsContainer .rubric-row", timeout=15_000)
                self.assertFalse(page.locator("#finalizeBtn").is_disabled())
                page.screenshot(path=str(EVIDENCE_DIR / "02_reviewer_desktop_1440.png"))

                # 3. Publish Report v1 & Verify /report
                page.click("#finalizeBtn")
                page.wait_for_selector("#finalizeConfirmPanel:not([hidden])")
                page.click("#confirmPublishBtn")
                page.wait_for_url("**/report**", timeout=15_000)
                page.wait_for_selector("#provenanceDetails dd", timeout=15_000)

                self.assertIn("IS_LATEST", page.locator("#latestStatusBadge").inner_text())
                self.assertIn("Hash verified", page.locator("#hashVerifiedBadge").inner_text())
                prov_text = page.locator("#provenanceDetails").inner_text()
                for audit_label in (
                    "content_sha256",
                    "run_id",
                    "rubric_revision_id",
                    "input_revision",
                    "storage_ref",
                    "published_by",
                    "published_at",
                ):
                    self.assertIn(audit_label, prov_text)
                sha_v1 = page.locator("#provenanceDetails dd").first.inner_text().strip()
                self.assertEqual(len(sha_v1), 64)
                page.screenshot(path=str(EVIDENCE_DIR / "03_report_v1.png"))

                # 4. Return to /reviewer -> Reopen -> BR-11 Transcript Edit -> Reprocess -> Report v2
                page.click("#backWorkspaceLink")
                page.wait_for_url("**/reviewer**", timeout=15_000)
                page.wait_for_selector("#reopenSubmissionBtn:not([hidden])", timeout=15_000)
                page.click("#reopenSubmissionBtn")
                page.wait_for_selector("#reopenConfirmPanel:not([hidden])")
                page.click("#confirmReopenBtn")
                page.wait_for_selector("#reopenConfirmPanel[hidden]", state="attached", timeout=15_000)

                page.click("#toggleEditTranscriptBtn")
                page.wait_for_selector("#transcriptEditPanel:not([hidden])")
                current_txt = page.locator("#correctedTextInput").input_value()
                page.fill("#correctedTextInput", current_txt + " Cảm ơn thầy cô đã lắng nghe.")
                page.click("#saveTranscriptCorrectionBtn")

                page.wait_for_selector("#staleWarning:not([hidden])", timeout=15_000)
                page.wait_for_selector("#reprocessRunBtn:not([hidden])", timeout=15_000)
                self.assertTrue(page.locator("#finalizeBtn").is_disabled())
                page.screenshot(path=str(EVIDENCE_DIR / "04_reviewer_br11_stale.png"))

                page.click("#reprocessRunBtn")
                page.wait_for_selector("#staleWarning[hidden]", state="attached", timeout=30_000)

                rows = page.locator("#rubricCardsContainer .rubric-row")
                rows.nth(0).click()
                page.select_option("#decisionAction", "OVERRIDE")
                page.fill("#finalValueInput", "9.00")
                page.fill("#decisionReason", "Cập nhật sau hiệu chỉnh bản chép lời")
                page.click("#saveDecisionBtn")
                page.wait_for_timeout(400)

                rows.nth(1).click()
                page.select_option("#decisionAction", "OVERRIDE")
                page.fill("#finalValueInput", "9.25")
                page.fill("#decisionReason", "Đủ 3 phần và từ khóa sau xử lý lại")
                page.click("#saveDecisionBtn")
                page.wait_for_timeout(400)

                page.click("#finalizeBtn")
                page.wait_for_selector("#finalizeConfirmPanel:not([hidden])")
                page.click("#confirmPublishBtn")
                page.wait_for_url("**/report**", timeout=15_000)
                page.wait_for_selector("#versionSwitcher button", timeout=15_000)

                sha_v2 = page.locator("#provenanceDetails dd").first.inner_text().strip()
                self.assertEqual(len(sha_v2), 64)
                self.assertNotEqual(sha_v2, sha_v1)
                self.assertIn("IS_LATEST", page.locator("#latestStatusBadge").inner_text())

                # Switch back to v1 -> ARCHIVED (Not Latest)
                page.locator("#versionSwitcher button", has_text="v1").click()
                page.wait_for_function(
                    "() => document.getElementById('latestStatusBadge')?.textContent?.includes('ARCHIVED')",
                    timeout=10_000,
                )
                self.assertFalse(page.locator("#archiveNoticeBanner").is_hidden())
                page.screenshot(path=str(EVIDENCE_DIR / "05_report_v1_archived.png"))

                # 5. Responsive Zero-Overflow Check (1024x768 & 390x844)
                page.goto(f"{self.base_url}/reviewer?submission_id={submission_id}", wait_until="domcontentloaded")
                page.wait_for_selector("#rubricCardsContainer .rubric-row", timeout=15_000)
                for width, height in ((1024, 768), (390, 844)):
                    page.set_viewport_size({"width": width, "height": height})
                    page.wait_for_timeout(200)
                    overflow = page.evaluate(
                        "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
                    )
                    self.assertFalse(overflow, f"Horizontal overflow detected at {width}x{height}")
                page.screenshot(path=str(EVIDENCE_DIR / "06_reviewer_mobile_390.png"))

                self.assertEqual(console_errors, [], f"Browser console errors: {console_errors}")
                self.assertEqual(page_errors, [], f"Uncaught page errors: {page_errors}")
                self.assertEqual(local_http_failures, [], f"HTTP >= 400 responses: {local_http_failures}")
            finally:
                context.close()
                browser.close()


if __name__ == "__main__":
    unittest.main()
