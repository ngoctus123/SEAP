import os
import sys
import json
import unittest
import subprocess
import threading
import time
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "demo_app"))
from app import SEAPHandler

class TestG0Integrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = 8898
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), SEAPHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        time.sleep(0.3)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_g02_gitignore_protection_via_check_ignore(self):
        """Invariant: Verify gitignore protection via git check-ignore without modifying workspace files"""
        test_paths = [
            ".env",
            ".env.production",
            "secret.key",
            "audio_testbed/audios/sample.wav",
            "audio_testbed/audios/test.mp3",
            "audio_testbed/benchmark_results.json",
            "run.log"
        ]
        res = subprocess.run(
            ["git", "check-ignore", "-v", "--"] + test_paths,
            cwd=BASE_DIR,
            capture_output=True,
            text=True
        )
        self.assertEqual(res.returncode, 0, "All sensitive/audio paths must be ignored by .gitignore")
        output = res.stdout
        for p in test_paths:
            self.assertIn(p, output, f"Expected {p} to be ignored")
        # Check official fixture is not ignored
        fixture_res = subprocess.run(
            ["git", "check-ignore", "-q", "--", "demo_app/static/fixtures/seap_intro_fixture.wav"],
            cwd=BASE_DIR,
            capture_output=True
        )
        self.assertEqual(fixture_res.returncode, 1, "Official fixture audio should be trackable")

    def test_g03_backend_status_configured_vs_verified(self):
        """Invariant: /api/status distinguishes configured vs verified, dynamic hardware, zero secrets"""
        url = f"http://127.0.0.1:{self.port}/api/status"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertIn("groq_configured", data)
            self.assertIn("groq_verified", data)
            self.assertIn("groq_status", data)
            self.assertFalse(data["groq_verified"], "Groq key cannot be claimed verified without active probe")
            self.assertIn("hardware", data)
            # Dynamic hardware without hardcoded GPU string
            self.assertNotIn("Intel HD Graphics 520", json.dumps(data["hardware"]))
            self.assertIn("platform", data["hardware"])
            self.assertIn("runtime_device", data["hardware"])
            self.assertNotIn("gsk_", json.dumps(data))

    def test_g03_refuse_fake_bytes_even_with_fixture_flag(self):
        """Invariant: Server must reject fake/tampered bytes even if client sets is_fixture=true or fixture filename"""
        url = f"http://127.0.0.1:{self.port}/api/transcribe"
        boundary = "----WebKitFormBoundaryTamperTest"
        body = bytearray()
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(b'Content-Disposition: form-data; name="file"; filename="seap_intro_fixture.wav"\r\n')
        body.extend(b"Content-Type: audio/wav\r\n\r\n")
        body.extend(b"RIFF_FAKE_AUDIO_BYTES_" + b"\x00" * 300)
        body.extend(f"\r\n--{boundary}\r\n".encode("utf-8"))
        body.extend(b'Content-Disposition: form-data; name="is_fixture"\r\n\r\n')
        body.extend(b"true\r\n")
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))
        req = urllib.request.Request(
            url,
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST"
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 422)
        err_json = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertEqual(err_json["code"], "FIXTURE_CHECKSUM_MISMATCH")

    def test_g03_accept_genuine_fixture_bytes_by_checksum_without_fake_latency(self):
        """Invariant: Genuine fixture audio bytes accepted strictly by SHA-256; provider latency is null"""
        fixture_file = os.path.join(BASE_DIR, "demo_app", "static", "fixtures", "seap_intro_fixture.wav")
        self.assertTrue(os.path.exists(fixture_file), "Physical fixture WAV must exist on disk")
        with open(fixture_file, "rb") as fp:
            real_fixture_bytes = fp.read()
        url = f"http://127.0.0.1:{self.port}/api/transcribe"
        boundary = "----WebKitFormBoundaryGenuineFixture"
        body = bytearray()
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(b'Content-Disposition: form-data; name="file"; filename="arbitrary_name_renamed.wav"\r\n')
        body.extend(b"Content-Type: audio/wav\r\n\r\n")
        body.extend(real_fixture_bytes)
        body.extend(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        req = urllib.request.Request(
            url,
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["success"])
            self.assertTrue(data["is_simulation"])
            # Invariant: No fake provider latency for simulation
            self.assertIsNone(data["provider_round_trip_ms"], "Simulation must not return fake provider latency")
            self.assertIsNotNone(data.get("simulation_delay_ms"))
            self.assertIn("Server-side Checksum Verified", data["provider"])
            self.assertEqual(data["duration_sec"], 15.79)

    def test_g03_server_side_fixture_endpoint(self):
        """Invariant: Server-side fixture endpoint loads canonical fixture without client file trust"""
        url = f"http://127.0.0.1:{self.port}/api/fixture/load"
        req = urllib.request.Request(url, data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["success"])
            self.assertTrue(data["is_simulation"])
            self.assertIsNone(data["provider_round_trip_ms"])
            self.assertIn("Speech Evidence Assessment Platform", data["text"])

    def test_g03_no_fake_mock_on_arbitrary_upload(self):
        """Invariant: Arbitrary user upload WITHOUT backend key must NOT return fake mock transcript"""
        orig_key = os.environ.pop("GROQ_API_KEY", None)
        orig_policy = os.environ.get("SEAP_ENABLE_LIVE_ASR")
        os.environ["SEAP_ENABLE_LIVE_ASR"] = "true"
        try:
            import io, wave, math, struct
            # Synthesize 1.0s clean 440Hz tone with RMS ~ -10 dBFS to pass Audio QA Gate
            samples = [int(10000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(16000)]
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
            valid_audio = buf.getvalue()

            url = f"http://127.0.0.1:{self.port}/api/transcribe"
            boundary = "----WebKitFormBoundaryArbitraryTest"
            body = bytearray()
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(b'Content-Disposition: form-data; name="file"; filename="student_speaking.wav"\r\n')
            body.extend(b"Content-Type: audio/wav\r\n\r\n")
            body.extend(valid_audio)
            body.extend(f"\r\n--{boundary}--\r\n".encode("utf-8"))
            req = urllib.request.Request(
                url,
                data=bytes(body),
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                method="POST"
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 422)
            err_json = json.loads(ctx.exception.read().decode("utf-8"))
            self.assertEqual(err_json["code"], "LIVE_ASR_KEY_MISSING")
            self.assertIn("quality_report", err_json)
            self.assertEqual(err_json["adapter_calls"], 0)
        finally:
            if orig_key:
                os.environ["GROQ_API_KEY"] = orig_key
            if orig_policy is not None:
                os.environ["SEAP_ENABLE_LIVE_ASR"] = orig_policy
            else:
                os.environ.pop("SEAP_ENABLE_LIVE_ASR", None)

    def test_no_api_key_in_logs_source(self):
        """Invariant: Code must not print API key or key prefixes in stdout/logs"""
        app_py_path = os.path.join(BASE_DIR, "demo_app", "app.py")
        with open(app_py_path, "r", encoding="utf-8") as f:
            code = f.read()
        self.assertNotIn("api_key[:", code, "No API key slice/prefix should be printed")

    def test_g05_safe_rendering_in_frontend(self):
        """Invariant: Frontend renders segment text with textContent, not unescaped innerHTML"""
        app_js_path = os.path.join(BASE_DIR, "demo_app", "static", "app.js")
        with open(app_js_path, "r", encoding="utf-8") as f:
            js_content = f.read()
        self.assertIn("tdText.textContent = seg.text", js_content)
        self.assertNotIn("<td>${seg.text}</td>", js_content)

    def test_g07_browser_credentials_removed_and_migrated(self):
        """Invariant: API key input removed from HTML, seap_groq_api_key migrated without clearing storage"""
        html_path = os.path.join(BASE_DIR, "demo_app", "static", "index.html")
        with open(html_path, "r", encoding="utf-8") as f:
            html_content = f.read()
        app_js_path = os.path.join(BASE_DIR, "demo_app", "static", "app.js")
        with open(app_js_path, "r", encoding="utf-8") as f:
            js_content = f.read()
        self.assertNotIn("apiKeyInput", html_content)
        self.assertNotIn("91/2025/QH15", html_content)
        self.assertIn("localStorage.removeItem('seap_groq_api_key')", js_content)
        self.assertNotIn("localStorage.clear()", js_content)

    def test_g04_file_snapshot_logic(self):
        """Invariant: File must be snapshotted at submit time and passed to renderResults"""
        app_js_path = os.path.join(BASE_DIR, "demo_app", "static", "app.js")
        with open(app_js_path, "r", encoding="utf-8") as f:
            js_content = f.read()
        self.assertIn("const fileToSubmit = currentFile;", js_content)
        self.assertIn("renderResults(data, fileToSubmit);", js_content)

    def test_g06_media_recorder_mime_detection(self):
        """Invariant: MediaRecorder uses genuine supported MIME type instead of fake WAV encapsulation"""
        app_js_path = os.path.join(BASE_DIR, "demo_app", "static", "app.js")
        with open(app_js_path, "r", encoding="utf-8") as f:
            js_content = f.read()
        self.assertIn("MediaRecorder.isTypeSupported", js_content)
        self.assertNotIn("type: 'audio/wav'", js_content.split("mediaRecorder.onstop")[1])

    def test_benchmark_script_dynamic_path(self):
        """Invariant: Benchmark script uses dynamic path and excludes unavailable engine from metrics"""
        bench_path = os.path.join(BASE_DIR, "audio_testbed", "run_benchmark.py")
        with open(bench_path, "r", encoding="utf-8") as f:
            bench_content = f.read()
        self.assertNotIn('r"C:\\Users\\WINDOWS\\Documents\\NCKH_SEAP\\audio_testbed"', bench_content)
        self.assertIn("os.path.dirname(os.path.abspath(__file__))", bench_content)
        self.assertIn("Engine unavailable. Bỏ qua tính toán metric", bench_content)

    def test_g07_engine_status_ui_three_states_behavior(self):
        """Invariant: updateEngineStatusUI distinguishes 3 states using response fixtures.
        When groq_configured=true and groq_verified=false, UI MUST NOT report 'Sẵn sàng'.
        'Sẵn sàng' is ONLY rendered when groq_verified === true."""
        import subprocess

        # 1. Test Configured but Unverified: groq_configured=True, groq_verified=False
        unverified_fixture_path = os.path.join(BASE_DIR, "tests", "fixtures", "status_configured_unverified.json")
        self.assertTrue(os.path.exists(unverified_fixture_path), "Fixture file must exist")
        with open(unverified_fixture_path, "r", encoding="utf-8") as f:
            fx_unverified = json.load(f)
        self.assertTrue(fx_unverified["groq_configured"])
        self.assertFalse(fx_unverified["groq_verified"])

        node_script = """
        const fs = require('fs');
        const { updateEngineStatusUI } = require('./demo_app/static/app.js');
        const fixturePath = process.argv[1];
        const data = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
        const elements = {
          headerStatusIndicator: { className: '' },
          headerStatusText: { textContent: '' },
          engineModeBadge: { textContent: '', className: '' },
          engineNoticeTitle: { innerHTML: '' },
          engineNoticeDesc: { textContent: '' }
        };
        updateEngineStatusUI(data, elements);
        process.stdout.write(JSON.stringify(elements));
        """

        res_unverified = subprocess.run(
            ["node", "-e", node_script, unverified_fixture_path],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        el_unverified = json.loads(res_unverified.stdout)
        all_unverified_text = " ".join([
            el_unverified["headerStatusIndicator"]["className"],
            el_unverified["headerStatusText"]["textContent"],
            el_unverified["engineModeBadge"]["textContent"],
            el_unverified["engineNoticeTitle"]["innerHTML"],
            el_unverified["engineNoticeDesc"]["textContent"]
        ])
        # Invariant: Must NOT report ready
        self.assertNotIn("sẵn sàng", all_unverified_text.lower(),
                         "UI must NOT claim 'Sẵn sàng' when groq_verified is false")
        self.assertNotIn("live", el_unverified["headerStatusIndicator"]["className"],
                         "Status indicator must not be 'live' when unverified")
        self.assertIn("configured", el_unverified["headerStatusIndicator"]["className"])
        self.assertIn("Chưa xác minh", el_unverified["headerStatusText"]["textContent"])

        # 2. Test Verified: groq_configured=True, groq_verified=True
        verified_fixture_path = os.path.join(BASE_DIR, "tests", "fixtures", "status_verified.json")
        res_verified = subprocess.run(
            ["node", "-e", node_script, verified_fixture_path],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        el_verified = json.loads(res_verified.stdout)
        self.assertIn("Sẵn sàng", el_verified["headerStatusText"]["textContent"])
        self.assertIn("live", el_verified["headerStatusIndicator"]["className"])
        self.assertEqual("SẴN SÀNG", el_verified["engineModeBadge"]["textContent"])

        # 3. Test Unconfigured: groq_configured=False, groq_verified=False
        unconfigured_fixture_path = os.path.join(BASE_DIR, "tests", "fixtures", "status_unconfigured.json")
        res_unconfigured = subprocess.run(
            ["node", "-e", node_script, unconfigured_fixture_path],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        el_unconfigured = json.loads(res_unconfigured.stdout)
        all_unconfigured_text = " ".join([
            el_unconfigured["headerStatusIndicator"]["className"],
            el_unconfigured["headerStatusText"]["textContent"],
            el_unconfigured["engineModeBadge"]["textContent"],
            el_unconfigured["engineNoticeTitle"]["innerHTML"],
            el_unconfigured["engineNoticeDesc"]["textContent"]
        ])
        self.assertNotIn("sẵn sàng", all_unconfigured_text.lower())
        self.assertIn("simulation", el_unconfigured["headerStatusIndicator"]["className"])

    def test_g04_frontend_null_mime_safety(self):
        """P0-02: Verify frontend recording stop logic handles actualMime = null without crashing."""
        node_script = """
        const { resolveRecordingExtension } = require('./demo_app/static/app.js');
        const results = {
            nullExt: resolveRecordingExtension(null),
            undefinedExt: resolveRecordingExtension(undefined),
            emptyExt: resolveRecordingExtension(''),
            webmExt: resolveRecordingExtension('audio/webm;codecs=opus'),
            oggExt: resolveRecordingExtension('audio/ogg;codecs=opus'),
            mp4Ext: resolveRecordingExtension('audio/mp4')
        };
        process.stdout.write(JSON.stringify(results));
        """
        res = subprocess.run(
            ["node", "-e", node_script],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        data = json.loads(res.stdout)
        self.assertEqual(data["nullExt"], "bin", "actualMime=null must safely fallback to 'bin' without crashing")
        self.assertEqual(data["undefinedExt"], "bin")
        self.assertEqual(data["emptyExt"], "bin")
        self.assertEqual(data["webmExt"], "webm")
        self.assertEqual(data["oggExt"], "ogg")
        self.assertEqual(data["mp4Ext"], "mp4")

    def test_frontend_consent_false_serialization(self):
        """Run 04 test 1: frontend_consent_false_serialization via Node.js invocation of app.js"""
        node_script = """
        const { serializeTranscribeRequest } = require('./demo_app/static/app.js');
        const res = serializeTranscribeRequest({
            file: { name: 'speaking.wav', size: 12345, type: 'audio/wav' },
            isFixture: false,
            cloudAsrConsent: false
        });
        process.stdout.write(JSON.stringify(res));
        """
        proc = subprocess.run(
            ["node", "-e", node_script],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["cloud_asr_consent"], "false")
        self.assertNotIn("live_authorized", data, "Client-side form field must not be named live_authorized")

    def test_frontend_consent_true_serialization(self):
        """Run 04 test 2: frontend_consent_true_serialization via Node.js invocation of app.js"""
        node_script = """
        const { serializeTranscribeRequest } = require('./demo_app/static/app.js');
        const res = serializeTranscribeRequest({
            file: { name: 'speaking.wav', size: 12345, type: 'audio/wav' },
            isFixture: false,
            cloudAsrConsent: true
        });
        process.stdout.write(JSON.stringify(res));
        """
        proc = subprocess.run(
            ["node", "-e", node_script],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["cloud_asr_consent"], "true")
        self.assertNotIn("live_authorized", data, "Client-side form field must not be named live_authorized")

    def test_production_form_builder_consent_false(self):
        """Run 05 test 13: production_form_builder_consent_false:
        Verifies production appendTranscribeFields sets cloud_asr_consent='false' and populates expected fields."""
        node_script = """
        const { appendTranscribeFields } = require('./demo_app/static/app.js');
        const fields = {};
        const mockFormData = {
            append: (k, v, filename) => { fields[k] = v; }
        };
        appendTranscribeFields(mockFormData, {
            file: { name: 'speaking.wav', size: 1000 },
            isFixture: false,
            cloudAsrConsent: false,
            captureMetadata: { client_metadata_provided: true, sampleRate: 16000 }
        });
        process.stdout.write(JSON.stringify(fields));
        """
        proc = subprocess.run(
            ["node", "-e", node_script],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["cloud_asr_consent"], "false")
        self.assertIn("file", data)
        self.assertIn("audio_capture_metadata", data)
        self.assertNotIn("is_fixture", data)
        self.assertNotIn("live_authorized", data)

    def test_production_form_builder_consent_true(self):
        """Run 05 test 14: production_form_builder_consent_true:
        Verifies production appendTranscribeFields sets cloud_asr_consent='true' and populates expected fields."""
        node_script = """
        const { appendTranscribeFields } = require('./demo_app/static/app.js');
        const fields = {};
        const mockFormData = {
            append: (k, v, filename) => { fields[k] = v; }
        };
        appendTranscribeFields(mockFormData, {
            file: { name: 'speaking.wav', size: 1000 },
            isFixture: false,
            cloudAsrConsent: true,
            captureMetadata: { client_metadata_provided: true, sampleRate: 16000 }
        });
        process.stdout.write(JSON.stringify(fields));
        """
        proc = subprocess.run(
            ["node", "-e", node_script],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["cloud_asr_consent"], "true")
        self.assertIn("file", data)
        self.assertIn("audio_capture_metadata", data)
        self.assertNotIn("is_fixture", data)
        self.assertNotIn("live_authorized", data)

    def test_production_form_builder_has_no_live_authorized(self):
        """Run 05 test 15: production_form_builder_has_no_live_authorized:
        Verifies appendTranscribeFields never appends 'live_authorized' under any permutation."""
        node_script = """
        const { appendTranscribeFields } = require('./demo_app/static/app.js');
        const scenarios = [
            {},
            { file: { name: 'test.wav' }, isFixture: true, cloudAsrConsent: false },
            { file: { name: 'test.wav' }, isFixture: false, cloudAsrConsent: true },
            { file: { name: 'test.wav' }, isFixture: false, cloudAsrConsent: false },
            { file: { name: 'test.wav' }, cloudAsrConsent: 'true' },
            { file: { name: 'test.wav' }, cloudAsrConsent: 'false' }
        ];
        const hasLiveAuth = scenarios.some(opts => {
            const fields = {};
            appendTranscribeFields({ append: (k, v) => { fields[k] = v; } }, opts);
            return 'live_authorized' in fields;
        });
        process.stdout.write(JSON.stringify({ hasLiveAuth }));
        """
        proc = subprocess.run(
            ["node", "-e", node_script],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True
        )
        data = json.loads(proc.stdout)
        self.assertFalse(data["hasLiveAuth"], "Production form builder must never append live_authorized")

    def test_dependency_lock_or_build_contract_test(self):
        """Run 05 test 16: dependency_lock_or_build_contract_test:
        Verifies deploy/requirements.lock exists, contains imageio-ffmpeg==0.6.0,
        is referenced by Dockerfile.worker, and matches pyproject.toml dependencies."""
        lock_path = os.path.join(BASE_DIR, "deploy", "requirements.lock")
        self.assertTrue(os.path.exists(lock_path), "deploy/requirements.lock must exist")
        self.assertGreater(os.path.getsize(lock_path), 0, "deploy/requirements.lock must not be empty")

        with open(lock_path, "r", encoding="utf-8") as f:
            lock_content = f.read()
        self.assertIn("imageio-ffmpeg==0.6.0", lock_content, "Lockfile must specify imageio-ffmpeg==0.6.0")

        dockerfile_path = os.path.join(BASE_DIR, "deploy", "Dockerfile.worker")
        self.assertTrue(os.path.exists(dockerfile_path), "deploy/Dockerfile.worker must exist")
        with open(dockerfile_path, "r", encoding="utf-8") as f:
            dockerfile_content = f.read()
        self.assertIn("requirements.lock", dockerfile_content, "Dockerfile must reference requirements.lock")

        pyproject_path = os.path.join(BASE_DIR, "pyproject.toml")
        with open(pyproject_path, "r", encoding="utf-8") as f:
            pyproject_content = f.read()
        self.assertIn("imageio-ffmpeg", pyproject_content, "pyproject.toml must declare imageio-ffmpeg")


if __name__ == "__main__":
    unittest.main()
