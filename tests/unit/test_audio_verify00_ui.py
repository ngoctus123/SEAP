"""Unit & Integration tests for SEAP-AUDIO-VERIFY00-UI REST API and Dashboard Invariants.

Verifies:
1. Case creation and listing endpoints (GET/POST /api/verify00/cases).
2. Case data retrieval and bundle composition (GET /api/verify00/cases/<case_id>).
3. Phase run execution in simulation/fixture mode (POST /api/verify00/cases/<case_id>/phases/<phase>).
4. Audio streaming endpoint (GET /api/verify00/cases/<case_id>/phases/<phase>/audio).
5. Human Verbatim submission, revision increments, and append-only immutability.
6. Reviewer Feedback submission with 5 scientific classifications and revision rejection on conflict.
7. Paired comparison generation and workflow status progression to COMPLETED.
8. CVD Shadow mode invariant (advisory only, no automated transcript tampering).
9. Safe rendering invariant (textContent enforcement, zero unsafe innerHTML on user inputs).
"""

import os
import sys
import json
import time
import shutil
import tempfile
import threading
import urllib.request
import urllib.error
import unittest
from pathlib import Path

# Bootstrap sys.path
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_REPO_ROOT / "demo_app") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "demo_app"))

from http.server import ThreadingHTTPServer
import demo_app.app as app_mod
from demo_app.app import SEAPHandler
from seap.voice.audio_verify_store import AudioVerifyStore


class TestAudioVerify00UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.mkdtemp(prefix="seap_verify00_ui_test_")
        cls.store = AudioVerifyStore(root_dir=Path(cls.temp_dir))
        cls.orig_store = app_mod._verify_store
        app_mod._verify_store = cls.store

        cls.port = 8895
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), SEAPHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        time.sleep(0.3)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        app_mod._verify_store = cls.orig_store
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def _api_get(self, path: str):
        url = f"http://127.0.0.1:{self.port}{path}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as res:
            data = json.loads(res.read().decode("utf-8"))
            return res.status, data

    def _api_post_json(self, path: str, payload: dict):
        url = f"http://127.0.0.1:{self.port}{path}"
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                data = json.loads(res.read().decode("utf-8"))
                return res.status, data
        except urllib.error.HTTPError as e:
            err_data = json.loads(e.read().decode("utf-8"))
            return e.code, err_data

    def test_01_create_case_and_list_cases(self):
        """Verify POST /api/verify00/cases creates case and GET lists it."""
        status, res = self._api_post_json("/api/verify00/cases", {
            "case_id": "CASE-UI-001",
            "intended_script": "Kính chào quý hội đồng khoa học, tôi xin trình bày Speech Evidence Assessment Platform.",
            "target_spans": ["Speech Evidence", "hội đồng khoa học"],
            "speaker_group": "PILOT-A",
            "notes": "Ca kiểm chứng UI kiểm thử tự động"
        })
        self.assertEqual(status, 201)
        self.assertEqual(res["status"], "created")
        self.assertEqual(res["case_id"], "CASE-UI-001")

        # List cases
        status, list_res = self._api_get("/api/verify00/cases")
        self.assertEqual(status, 200)
        self.assertIn("cases", list_res)
        case_ids = [c["case_id"] for c in list_res["cases"]]
        self.assertIn("CASE-UI-001", case_ids)

    def test_02_get_case_data_bundle(self):
        """Verify GET /api/verify00/cases/<case_id> returns complete case data."""
        status, data = self._api_get("/api/verify00/cases/CASE-UI-001")
        self.assertEqual(status, 200)
        case_info = data.get("case", data)
        self.assertIn("manifest", case_info)
        self.assertEqual(case_info["manifest"]["case_id"], "CASE-UI-001")
        self.assertIn(case_info["workflow_status"], ["NOT STARTED", "NOT_STARTED"])
        self.assertIn("Speech Evidence", case_info["manifest"]["target_spans"])

    def test_03_run_phase_simulated_before_and_after(self):
        """Verify phase run execution in simulated/fixture mode."""
        # 1. Run BEFORE
        status, before_res = self._api_post_json("/api/verify00/cases/CASE-UI-001/phases/BEFORE", {
            "is_fixture": True,
            "cloud_asr_consent": False
        })
        self.assertEqual(status, 200)
        run_data = before_res.get("run", before_res)
        self.assertTrue(run_data["is_simulated"])
        self.assertIn("run_id", run_data)
        self.assertEqual(run_data["audio_qa_status"], "PASS")

        # Verify audio serving route
        audio_url = f"http://127.0.0.1:{self.port}/api/verify00/cases/CASE-UI-001/phases/BEFORE/audio"
        with urllib.request.urlopen(audio_url, timeout=5) as a_res:
            self.assertEqual(a_res.status, 200)
            self.assertEqual(a_res.headers.get("Content-Type"), "audio/wav")
            audio_bytes = a_res.read()
            self.assertTrue(len(audio_bytes) > 0)

        # 2. Run AFTER
        status, after_res = self._api_post_json("/api/verify00/cases/CASE-UI-001/phases/AFTER", {
            "is_fixture": True,
            "cloud_asr_consent": False
        })
        self.assertEqual(status, 200)
        after_run = after_res.get("run", after_res)
        self.assertTrue(after_run["is_simulated"])
        self.assertIn("run_id", after_run)

    def test_04_human_verbatim_revisions_and_immutability(self):
        """Verify human verbatim revisions, rejection of mismatch, and zero overwrite."""
        # Save R1
        status, res1 = self._api_post_json("/api/verify00/cases/CASE-UI-001/human-verbatim", {
            "phase": "BEFORE",
            "verbatim_text": "Kính chào quý hội đồng, tôi xin trình bày Speech Evidence...",
            "reviewer_alias": "Thẩm định viên A",
            "uncertain_spans": [{"span_text": "Evidence", "start_sec": 4.1, "end_sec": 4.8, "reason": "Phát âm lướt"}],
            "unresolved_notes": ["Âm nền hơi rè ở đoạn 00:05"],
            "expected_revision": 1
        })
        self.assertEqual(status, 200)
        self.assertEqual(res1["revision"], 1)

        # Conflict: Attempting to save with expected_revision=1 again must fail
        status_err, res_err = self._api_post_json("/api/verify00/cases/CASE-UI-001/human-verbatim", {
            "phase": "BEFORE",
            "verbatim_text": "Cố tình ghi đè R1 trái phép",
            "expected_revision": 1
        })
        self.assertEqual(status_err, 409)
        self.assertIn("Revision conflict", res_err.get("detail", ""))

        # Valid revision increment: R2
        status, res2 = self._api_post_json("/api/verify00/cases/CASE-UI-001/human-verbatim", {
            "phase": "BEFORE",
            "verbatim_text": "Kính chào quý hội đồng khoa học, tôi xin trình bày Speech Evidence Assessment Platform.",
            "reviewer_alias": "Thẩm định viên A",
            "uncertain_spans": [],
            "unresolved_notes": [],
            "expected_revision": 2
        })
        self.assertEqual(status, 200)
        self.assertEqual(res2["revision"], 2)

        # Verify disk immutability: both R1 and R2 files must exist
        case_dir = self.store.get_case_dir("CASE-UI-001")
        r1_file = case_dir / "before" / "human_verbatim.json"
        r2_file = case_dir / "before" / "human_verbatim-r2.json"
        self.assertTrue(r1_file.exists(), "human_verbatim.json must be preserved")
        self.assertTrue(r2_file.exists(), "human_verbatim-r2.json must exist")

        # Also save AFTER Human Verbatim R1
        status_after, _ = self._api_post_json("/api/verify00/cases/CASE-UI-001/human-verbatim", {
            "phase": "AFTER",
            "verbatim_text": "Kính chào quý hội đồng khoa học, tôi xin trình bày Speech Evidence Assessment Platform rất rõ ràng.",
            "reviewer_alias": "Thẩm định viên A",
            "expected_revision": 1
        })
        self.assertEqual(status_after, 200)

    def test_05_reviewer_feedback_revisions_and_classifications(self):
        """Verify Reviewer Feedback validates classification and increments revisions immutably."""
        # Invalid classification rejected
        status_bad, _ = self._api_post_json("/api/verify00/cases/CASE-UI-001/feedback", {
            "classification": "INVALID_ERROR_TYPE",
            "feedback_to_speaker": "Test",
            "expected_revision": 1
        })
        self.assertEqual(status_bad, 400)

        # Valid R1: SPEAKER_ERROR
        status, res1 = self._api_post_json("/api/verify00/cases/CASE-UI-001/feedback", {
            "classification": "SPEAKER_ERROR",
            "feedback_to_speaker": "Người nói cần phát âm rõ hơn từ khóa Speech Evidence ở giây thứ 4.",
            "reviewer_alias": "Chuyên gia Thẩm định 1",
            "expected_revision": 1
        })
        self.assertEqual(status, 200)
        self.assertEqual(res1["revision"], 1)

        # Valid R2: BOTH_POSSIBLE
        status, res2 = self._api_post_json("/api/verify00/cases/CASE-UI-001/feedback", {
            "classification": "BOTH_POSSIBLE",
            "feedback_to_speaker": "Đã nghe lại tai nghe chuẩn: người nói lướt âm, đồng thời ASR nhận diện thiếu.",
            "reviewer_alias": "Chuyên gia Thẩm định 1",
            "expected_revision": 2
        })
        self.assertEqual(status, 200)
        self.assertEqual(res2["revision"], 2)

        # Verify disk immutability
        case_dir = self.store.get_case_dir("CASE-UI-001")
        fb_r1 = case_dir / "feedback" / "reviewer_assessment.json"
        fb_r2 = case_dir / "feedback" / "reviewer_assessment-r2.json"
        self.assertTrue(fb_r1.exists(), "reviewer_assessment.json must be preserved")
        self.assertTrue(fb_r2.exists(), "reviewer_assessment-r2.json must exist")

    def test_06_generate_paired_comparison_and_completed_status(self):
        """Verify comparison generation and progression to COMPLETED workflow status."""
        status, comp = self._api_post_json("/api/verify00/cases/CASE-UI-001/comparison", {})
        self.assertEqual(status, 200)
        self.assertIn("before_run_id", comp)
        self.assertIn("after_run_id", comp)
        self.assertEqual(comp["paired_status"], "COMPLETED")
        self.assertIn("target_spans_table", comp)

        # Fetch case data again and verify COMPLETED / COMPARISON READY status
        status, case_res = self._api_get("/api/verify00/cases/CASE-UI-001")
        self.assertEqual(status, 200)
        case_data = case_res.get("case", case_res)
        self.assertEqual(case_data["workflow_status"], "COMPARISON READY")

    def test_07_safe_rendering_and_cvd_shadow_mode_invariants(self):
        """Verify frontend code adheres to safe text rendering and CVD shadow mode invariants."""
        app_js_path = _REPO_ROOT / "demo_app" / "static" / "app.js"
        index_html_path = _REPO_ROOT / "demo_app" / "static" / "index.html"

        with open(app_js_path, "r", encoding="utf-8") as f:
            js = f.read()

        with open(index_html_path, "r", encoding="utf-8") as f:
            html = f.read()

        # Invariant 1: CVD is explicitly labeled SHADOW MODE
        self.assertIn("SHADOW MODE", html)
        self.assertIn("KHÔNG TỰ SỬA TRANSCRIPT", html)
        self.assertIn("ADVISORY ONLY", js)

        # Invariant 2: Dynamic text safely rendered via textContent
        self.assertIn("setTextSafe(intendedScriptDisplay", js)
        self.assertIn("setTextSafe(asrTextEl", js)
        self.assertIn("tdText.textContent = seg.text", js)
        self.assertNotIn("<td>${seg.text}</td>", js)

        # Invariant 3: 5 scientific classifications present in HTML
        for cls_name in ["SPEAKER_ERROR", "ASR_ERROR", "BOTH_POSSIBLE", "UNCERTAIN", "NO_ERROR"]:
            self.assertIn(f'value="{cls_name}"', html)

    def test_08_phase_retake_immutability(self):
        """Verify retakes create new phase identities without overwriting previous runs."""
        # 1. BEFORE Retake: BEFORE-R2
        status_b2, res_b2 = self._api_post_json("/api/verify00/cases/CASE-UI-001/phases/BEFORE-R2", {
            "is_fixture": True,
            "cloud_asr_consent": False
        })
        self.assertEqual(status_b2, 200)
        run_b2 = res_b2.get("run", res_b2)
        self.assertEqual(run_b2["phase"], "BEFORE-R2")

        # 2. AFTER Retake: AFTER-R2
        status_a2, res_a2 = self._api_post_json("/api/verify00/cases/CASE-UI-001/phases/AFTER-R2", {
            "is_fixture": True,
            "cloud_asr_consent": False
        })
        self.assertEqual(status_a2, 200)
        run_a2 = res_a2.get("run", res_a2)
        self.assertEqual(run_a2["phase"], "AFTER-R2")

        # Verify disk immutability: both original and retake directories and runs exist
        case_dir = self.store.get_case_dir("CASE-UI-001")
        self.assertTrue((case_dir / "before" / "run.json").exists())
        self.assertTrue((case_dir / "before-r2" / "run.json").exists())
        self.assertTrue((case_dir / "after" / "run.json").exists())
        self.assertTrue((case_dir / "after-r2" / "run.json").exists())

    def test_09_unauthorized_live_transport_zero_calls(self):
        """Verify live cloud transport without explicit user consent fails closed with zero adapter calls."""
        # Attempt live ASR without consent
        dummy_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
        import base64
        status, res = self._api_post_json("/api/verify00/cases/CASE-UI-001/phases/BEFORE-R3", {
            "audio_base64": base64.b64encode(dummy_wav).decode("ascii"),
            "cloud_asr_consent": False,
            "simulate": False,
            "use_fixture": False
        })
        self.assertEqual(status, 403)
        self.assertEqual(res.get("adapter_calls"), 0)
        self.assertIn(res.get("code"), ["EXPLICIT_CONSENT_REQUIRED", "SERVER_POLICY_DISABLED", "LIVE_ASR_UNAUTHORIZED", "LIVE_ASR_DISABLED_BY_POLICY"])


if __name__ == "__main__":
    unittest.main()
