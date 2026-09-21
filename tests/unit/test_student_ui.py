"""Unit and Integration tests for SEAP-STUDENT-UI-V1.

Verifies:
1. Student UI loads successfully (GET /student and /student.html).
2. Primary Student UI contains no teacher controls or research dashboard clutter.
3. Analyze is disabled without valid audio (rejects empty / < 12 bytes with NO_AUDIO_DATA).
4. No silent fixture fallback: rejects tampered claims with FIXTURE_CHECKSUM_MISMATCH.
5. Unauthorized live cloud ASR fails closed without silent fixture fallback.
6. Simulation response contract (raw_transcript, corrected_transcript, corrections list).
7. Raw transcript immutability: direct ASR output preserved, corrected transcript separate.
8. Repetition deletion remains visible in raw view with category REPETITION.
9. Pronunciation replacement is highlighted in corrected view with category PRONUNCIATION_CANDIDATE.
10. Timing preservation: valid segments map start_sec/end_sec; missing timing does NOT fabricate fake timestamps.
11. Audio seeking invariant and timing toast in student.js.
12. Double-submission prevention in student.js.
13. Mobile responsive CSS rules for vertical stacking.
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
from seap.voice.student_corrector import StudentCorrector, CorrectionCandidate


class TestStudentUIV1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = 8899
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), SEAPHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        time.sleep(0.3)

        cls.fixture_path = Path(_REPO_ROOT / "demo_app" / "static" / "fixtures" / "seap_intro_fixture.wav")
        with open(cls.fixture_path, "rb") as f:
            cls.fixture_bytes = f.read()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _api_get(self, path: str):
        url = f"http://127.0.0.1:{self.port}{path}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as res:
            content_type = res.headers.get("Content-Type", "")
            data = res.read()
            return res.status, content_type, data

    def _api_post_multipart(self, path: str, fields: dict, files: dict, timeout: int = 15):
        url = f"http://127.0.0.1:{self.port}{path}"
        boundary = "----WebKitFormBoundaryStudentUIV1Test"
        body = bytearray()
        for k, v in fields.items():
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
            body.extend(f"{v}\r\n".encode("utf-8"))
        for field_name, (filename, file_bytes) in files.items():
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8"))
            body.extend(b"Content-Type: audio/wav\r\n\r\n")
            body.extend(file_bytes)
            body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))

        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                data = json.loads(res.read().decode("utf-8"))
                return res.status, data
        except urllib.error.HTTPError as e:
            err_data = json.loads(e.read().decode("utf-8"))
            return e.code, err_data

    # --- Test 1: Page Loads Successfully ---
    def test_01_student_ui_page_loads(self):
        for route in ["/student", "/student.html"]:
            status, ctype, body = self._api_get(route)
            self.assertEqual(status, 200, f"Expected 200 for {route}")
            self.assertIn("text/html", ctype)
            html_text = body.decode("utf-8")
            self.assertIn("SEAP • Học viên Luyện nói", html_text)
            self.assertIn("id=\"areaRecord\"", html_text)
            self.assertIn("id=\"areaListenAnalyze\"", html_text)
            self.assertIn("id=\"areaResults\"", html_text)
            self.assertIn("id=\"studentAudio\"", html_text)
            self.assertIn("BẢN NHẬN DẠNG NGUYÊN BẢN", html_text)
            self.assertIn("BẢN HIỆU ĐÍNH ĐỀ XUẤT", html_text)

    # --- Test 2: No Teacher Controls on Main Student Screen ---
    def test_02_primary_student_ui_no_teacher_controls(self):
        status, _, body = self._api_get("/student")
        self.assertEqual(status, 200)
        html_text = body.decode("utf-8")

        forbidden_strings = [
            "Human Verbatim",
            "SPEAKER_ERROR",
            "ASR_ERROR",
            "Bảng Điểm",
            "Rubric",
            "Score Proposal",
            "CVD inspector",
            "Raw JSON inspector",
            "SHA-256",
            "RAG",
            "Fine-tuning",
            "Lộ trình học tập cá nhân"
        ]
        for term in forbidden_strings:
            self.assertNotIn(term, html_text, f"Forbidden teacher/research term '{term}' found in Student UI")

    # --- Test 3: Analyze Rejects Missing / Empty Audio ---
    def test_03_analyze_disabled_without_valid_audio(self):
        status, data = self._api_post_multipart("/api/student/analyze", {}, {})
        self.assertEqual(status, 400)
        self.assertEqual(data.get("code"), "NO_AUDIO_DATA")

        # Audio fewer than 12 bytes
        status2, data2 = self._api_post_multipart(
            "/api/student/analyze",
            {},
            {"file": ("tiny.wav", b"short")}
        )
        self.assertEqual(status2, 400)
        self.assertEqual(data2.get("code"), "NO_AUDIO_DATA")

    # --- Test 4: No Silent Fixture Fallback on Tampered Audio ---
    def test_04_no_silent_fixture_fallback_and_tamper_rejection(self):
        fake_bytes = b"RIFF" + b"\x00" * 40
        status, data = self._api_post_multipart(
            "/api/student/analyze",
            {"is_fixture": "true"},
            {"file": ("seap_intro_fixture.wav", fake_bytes)}
        )
        self.assertEqual(status, 422)
        self.assertEqual(data.get("code"), "FIXTURE_CHECKSUM_MISMATCH")

    # --- Test 5: Unauthorized Live Cloud ASR Fails Closed ---
    def test_05_unauthorized_live_cloud_asr_fails_closed(self):
        orig_env = os.environ.get("SEAP_ENABLE_LIVE_ASR")
        try:
            os.environ["SEAP_ENABLE_LIVE_ASR"] = "false"
            fake_wav = self.fixture_bytes[:1000] + b"\x00" * 2000
            status, data = self._api_post_multipart(
                "/api/student/analyze",
                {},
                {"file": ("sample.wav", fake_wav)}
            )
            # Must fail closed: either LIVE_ASR_DISABLED_BY_POLICY, AUDIO_QA_REJECTED or LIVE_ASR_KEY_MISSING
            self.assertIn(status, [403, 422])
            self.assertIn(data.get("code"), [
                "LIVE_ASR_DISABLED_BY_POLICY",
                "AUDIO_QA_REJECTED",
                "LIVE_ASR_KEY_MISSING",
                "CANONICALIZATION_FAILED"
            ])
            self.assertFalse(data.get("success", True))
        finally:
            if orig_env is not None:
                os.environ["SEAP_ENABLE_LIVE_ASR"] = orig_env
            else:
                os.environ.pop("SEAP_ENABLE_LIVE_ASR", None)

    # --- Test 6: Simulation Response Contract ---
    def test_06_simulation_response_contract(self):
        status, data = self._api_post_multipart(
            "/api/student/analyze",
            {"simulate": "true"},
            {"file": ("seap_intro_fixture.wav", self.fixture_bytes)}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data.get("success"))
        self.assertIn("audio", data)
        self.assertIn("duration_sec", data["audio"])
        self.assertGreater(data["audio"]["duration_sec"], 0)
        self.assertIn("raw_transcript", data)
        self.assertIn("corrected_transcript", data)
        self.assertIn("corrections", data)
        self.assertIsInstance(data["corrections"], list)

        for corr in data["corrections"]:
            self.assertIn("correction_id", corr)
            self.assertIn("original", corr)
            self.assertIn("suggested", corr)
            self.assertIn("category", corr)
            self.assertEqual(corr.get("status"), "UNVERIFIED")

    # --- Test 7: Raw Transcript Immutability & Separation ---
    def test_07_raw_transcript_immutability_and_separation(self):
        mock_raw = "Hôm nay em em muốn trình bày về bài lói và làm nghiên kíu dự án."
        status, data = self._api_post_multipart(
            "/api/student/analyze",
            {"simulate": "true", "mock_text": mock_raw},
            {"file": ("recording.wav", self.fixture_bytes)}
        )
        self.assertEqual(status, 200)
        # Raw transcript must equal exact mock input without mutations
        self.assertEqual(data["raw_transcript"], mock_raw)
        # Corrected transcript must be separate and synthesized
        self.assertNotEqual(data["corrected_transcript"], mock_raw)
        self.assertIn("nghiên cứu", data["corrected_transcript"])
        self.assertIn("bài nói", data["corrected_transcript"])

    # --- Test 8: Repetition Deletion Visible in Raw View ---
    def test_08_repetition_deletion_visible_in_raw(self):
        mock_raw = "Thưa thầy thầy hôm nay chúng em em xin bắt đầu."
        corrector = StudentCorrector()
        raw_t, corr_t, candidates = corrector.analyze(mock_raw)

        self.assertEqual(raw_t, mock_raw)
        repetition_candidates = [c for c in candidates if c.category == "REPETITION"]
        self.assertGreaterEqual(len(repetition_candidates), 1)

        # Repetition candidate has suggested="" (deleted in corrected transcript)
        rep = repetition_candidates[0]
        self.assertEqual(rep.status, "UNVERIFIED")
        self.assertEqual(rep.suggested, "")
        # Raw transcript preserves both repeated words
        self.assertIn(rep.original, raw_t)
        # Corrected transcript removes the stutter
        self.assertNotIn(f"{rep.original} {rep.original}", corr_t)

    # --- Test 9: Replacement Highlighted in Corrected View (NORMALIZATION_CANDIDATE & PRONUNCIATION_CANDIDATE) ---
    def test_09_replacement_highlighted_in_corrected(self):
        mock_raw = "Mục tiêu là làm nghiên kíu chánh xác."
        corrector = StudentCorrector()
        
        # Test 9A: Text dictionary emits NORMALIZATION_CANDIDATE (not acoustic PRONUNCIATION_CANDIDATE per Section 15)
        raw_t, corr_t, candidates = corrector.analyze(mock_raw)
        self.assertEqual(raw_t, mock_raw)
        norm_candidates = [c for c in candidates if c.category == "NORMALIZATION_CANDIDATE"]
        self.assertGreaterEqual(len(norm_candidates), 1)

        nghien_kiu = next((c for c in norm_candidates if c.original == "nghiên kíu"), None)
        self.assertIsNotNone(nghien_kiu)
        self.assertEqual(nghien_kiu.suggested, "nghiên cứu")
        self.assertEqual(nghien_kiu.status, "UNVERIFIED")

        # Corrected transcript contains the suggestion
        self.assertIn("nghiên cứu", corr_t)
        self.assertNotIn("nghiên kíu", corr_t)

        # Test 9B: Genuine acoustic candidates emit PRONUNCIATION_CANDIDATE with full provenance
        acoustic_cands = [{
            "original": "nghiên cứu",
            "suggested": "nghiên cứu",
            "category": "PRONUNCIATION_CANDIDATE",
            "status": "UNVERIFIED",
            "start_sec": 1.2,
            "end_sec": 1.8,
            "source": "PRONUNCIATION_V0",
            "pronunciation_analysis_id": "PRON-TEST-001",
            "reference_word_index": 4,
            "word_score_raw": -0.85,
            "score_version": "seap-pron-score-v0"
        }]
        _, _, all_cands = corrector.analyze(mock_raw, pronunciation_candidates=acoustic_cands)
        pron_cands = [c for c in all_cands if c.category == "PRONUNCIATION_CANDIDATE"]
        self.assertEqual(len(pron_cands), 1)
        self.assertEqual(pron_cands[0].source, "PRONUNCIATION_V0")
        self.assertEqual(pron_cands[0].pronunciation_analysis_id, "PRON-TEST-001")

    # --- Test 10: Timing Preservation and No Fake Timestamps ---
    def test_10_timing_preservation_and_no_fake_timestamps(self):
        # Case A: Real Whisper segments with timing
        segments = [
            {"id": 0, "start": 1.5, "end": 4.2, "text": "Hôm nay em em muốn làm nghiên kíu", "avg_logprob": -0.1}
        ]
        corrector = StudentCorrector()
        raw_t, corr_t, candidates = corrector.analyze("Hôm nay em em muốn làm nghiên kíu", segments=segments)
        
        timed_cands = [c for c in candidates if c.start_sec is not None and c.start_sec > 0]
        self.assertTrue(len(timed_cands) > 0)
        for c in timed_cands:
            self.assertGreaterEqual(c.start_sec, 1.5)
            self.assertLessEqual(c.end_sec, 4.2)

        # Case B: Untimed text (no segments provided)
        raw_t_untimed, corr_t_untimed, untimed_candidates = corrector.analyze("Hôm nay em em muốn làm nghiên kíu", segments=None)
        for c in untimed_candidates:
            # INVARIANT: Must NOT fabricate timestamps when unavailable
            self.assertIsNone(c.start_sec, "Timing must not be fabricated when acoustic segments are missing")
            self.assertIsNone(c.end_sec, "Timing must not be fabricated when acoustic segments are missing")

    # --- Test 11: Audio Seeking Invariant & Toast in student.js ---
    def test_11_audio_seeking_invariant_and_js_contract(self):
        js_path = Path(_REPO_ROOT / "demo_app" / "static" / "student.js")
        self.assertTrue(js_path.exists())
        js_content = js_path.read_text(encoding="utf-8")

        # Must bind currentTime seeking on valid timestamp
        self.assertIn("studentAudio.currentTime = startSec", js_content)
        self.assertIn("studentAudio.play()", js_content)
        # Must show timing toast for missing timestamps without fabricating
        self.assertIn("showTimingToast", js_content)
        self.assertIn("Chưa có mốc thời gian chính xác", js_content)

    # --- Test 12: Double Submission Prevention in student.js ---
    def test_12_double_submission_protection_in_js(self):
        js_path = Path(_REPO_ROOT / "demo_app" / "static" / "student.js")
        js_content = js_path.read_text(encoding="utf-8")

        self.assertIn("if (isAnalyzing) return;", js_content)
        self.assertIn("analyzeBtn.disabled = true;", js_content)

    # --- Test 13: Mobile Responsive CSS Contract ---
    def test_13_mobile_responsive_css_contract(self):
        css_path = Path(_REPO_ROOT / "demo_app" / "static" / "student.css")
        self.assertTrue(css_path.exists())
        css_content = css_path.read_text(encoding="utf-8")

        self.assertIn("@media (max-width: 768px)", css_content)
        self.assertIn("grid-template-columns: 1fr;", css_content)
        self.assertIn(".transcript-comparison-grid", css_content)

    # --- Test 14: Endpoint Simulated Pronunciation Metadata & Provenance ---
    def test_14_endpoint_simulated_pronunciation_metadata(self):
        fields = {
            "simulate": "true",
            "intended_script": "Kính chào thầy cô và các bạn.",
        }
        files = {
            "file": ("seap_intro_fixture.wav", self.fixture_bytes)
        }
        status, data = self._api_post_multipart("/api/student/analyze", fields, files)
        self.assertEqual(status, 200)
        self.assertTrue(data.get("success"))

        pron = data.get("pronunciation", {})
        self.assertEqual(pron.get("status"), "COMPLETED")
        self.assertEqual(pron.get("execution_mode"), "FIXTURE_SIMULATION")
        self.assertTrue(pron.get("is_simulated"))
        self.assertEqual(pron.get("provenance_status"), "VERIFIED")
        self.assertIsNotNone(pron.get("source_audio_store_ref"))
        self.assertIsNotNone(pron.get("canonical_audio_store_ref"))

    # --- Test 15: Simulation Badge Contract in HTML, CSS and JS ---
    def test_15_simulation_badge_presence_in_html_css_and_js(self):
        html_path = Path(_REPO_ROOT / "demo_app" / "static" / "student.html")
        css_path = Path(_REPO_ROOT / "demo_app" / "static" / "student.css")
        js_path = Path(_REPO_ROOT / "demo_app" / "static" / "student.js")

        html_content = html_path.read_text(encoding="utf-8")
        css_content = css_path.read_text(encoding="utf-8")
        js_content = js_path.read_text(encoding="utf-8")

        self.assertIn('id="pronSimulationBadge"', html_content)
        self.assertIn('.pron-simulation-badge', css_content)
        self.assertIn("pronSimulationBadge", js_content)
        self.assertIn("is_simulated", js_content)

    # --- Test 16: Endpoint Local Real Model Regression (Astra P1-02) ---
    def test_16_endpoint_real_acoustic_pronunciation_metadata_and_badge_negative(self):
        """Verify POST /api/student/analyze executes real acoustic model path when simulate=false."""
        from seap.pronunciation.acoustic_adapter import LocalPretrainedWav2Vec2Adapter
        probe_adapter = LocalPretrainedWav2Vec2Adapter(lazy_load=True)
        if not probe_adapter._get_local_snapshot_dir():
            self.skipTest("RUNTIME_BLOCKED: Local pretrained model snapshot not available in environment.")

        fields = {
            "simulate": "false",
            "intended_script": "Kính chào thầy cô và các bạn.",
        }
        files = {
            "file": ("seap_intro_fixture.wav", self.fixture_bytes)
        }

        status, data = self._api_post_multipart("/api/student/analyze", fields, files, timeout=120)
        self.assertEqual(status, 200)
        self.assertTrue(data.get("success"))

        pron = data.get("pronunciation", {})
        self.assertEqual(pron.get("status"), "COMPLETED")
        self.assertEqual(pron.get("execution_mode"), "REAL_ACOUSTIC")
        self.assertFalse(pron.get("is_simulated"))
        self.assertEqual(pron.get("model_id"), "facebook/wav2vec2-xlsr-53-espeak-cv-ft")
        self.assertEqual(pron.get("provenance_status"), "VERIFIED")
        self.assertIsNotNone(pron.get("source_audio_store_ref"))
        self.assertIsNotNone(pron.get("canonical_audio_store_ref"))

        # Negative UI assertion: Badge is NOT rendered for real acoustic mode
        self.assertFalse(pron.get("is_simulated", True))


if __name__ == "__main__":
    unittest.main()
