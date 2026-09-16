import os
import sys
import json
import time
import re
import hashlib
import platform
import threading
import urllib.request
import mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PORT = 8000
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
FIXTURE_PATH = os.path.join(STATIC_DIR, "fixtures", "seap_intro_fixture.wav")

SRC_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from seap.audio.canonicalize import canonicalize_audio, probe_audio_decoder_capabilities
from seap.voice.quality import analyze_audio_bytes, analyze_audio_file
from seap.voice.contracts import LiveASRAuthorization
from seap.voice.groq_adapter import GroqAdapter, GroqASRError
from seap.voice.provider_budget import ProviderCallBudget


def validate_demo_bind_host(host: str) -> str:
    """Validate host binding for Mode A local-only demo.
    
    Allowed: 127.0.0.1, localhost, ::1.
    Rejects: 0.0.0.0, ::, LAN IPs, public IPs with ValueError.
    
    Portability note: 127.0.0.1 and localhost are verified runtime bind paths.
    IPv6 ::1 is permitted by validator; runtime dual-stack socket binding is not empirically verified.
    """
    if not host or not isinstance(host, str):
        raise ValueError(f"Invalid host value: {host}")
    norm_host = host.strip().lower()
    allowed = {"127.0.0.1", "localhost", "::1"}
    if norm_host not in allowed:
        raise ValueError(
            f"SECURITY VIOLATION: Mode A requires strict loopback binding ({', '.join(sorted(allowed))}). "
            f"Refusing to bind to non-loopback address: '{host}'"
        )
    return norm_host


# Server-side live ASR budget tracking (P0 / Run 05 Atomic Attempt Budget)
DEFAULT_SERVER_BUDGET_CALLS = int(os.environ.get("SEAP_DEMO_BUDGET_CALLS", "10"))
_server_budget = ProviderCallBudget(DEFAULT_SERVER_BUDGET_CALLS)

def get_server_budget() -> int:
    return _server_budget.get_remaining()

def set_server_budget(count: int) -> None:
    _server_budget.set_budget(count)

def reserve_server_budget() -> bool:
    return _server_budget.reserve_call()

def get_fixture_sha256():
    """Calculate canonical SHA-256 hash of server-side fixture audio file"""
    if os.path.exists(FIXTURE_PATH):
        with open(FIXTURE_PATH, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    return None

def make_groq_request(audio_bytes, filename, api_key, live_authorized=False, authorization=None):
    """Compatibility wrapper delegating directly to GroqAdapter.
    
    Defaults to fail-closed (live_authorized=False). Requires explicit authorization.
    """
    adapter = GroqAdapter(api_key=api_key, live_authorized=live_authorized, authorization=authorization)
    start_t = time.time()
    res_json = adapter.transcribe(audio_bytes, filename=filename)
    latency_ms = int((time.time() - start_t) * 1000)
    return res_json, latency_ms

def generate_demo_mock(filename="seap_intro_fixture.wav"):
    """Benchmark fixture for SEAP Intro sample. Timestamps are approximate test intervals; not verified against gold-standard acoustic alignment."""
    time.sleep(0.3)
    sample_text = (
        "Kính chào thầy cô và các bạn. Hôm nay nhóm em xin trình bày về dự án "
        "Speech Evidence Assessment Platform ứng dụng mô hình Whisper Large-v3-Turbo. "
        "Mục tiêu của nghiên cứu là trích xuất dữ liệu mốc thời gian chính xác để hỗ trợ đánh giá bài nói."
    )
    segments = [
        {"id": 0, "seek": 0, "start": 0.0, "end": 2.6, "text": "Kính chào thầy cô và các bạn.", "tokens": [101, 202, 303], "temperature": 0.0, "avg_logprob": -0.15, "compression_ratio": 1.2, "no_speech_prob": 0.002},
        {"id": 1, "seek": 260, "start": 2.6, "end": 9.6, "text": "Hôm nay nhóm em xin trình bày về dự án Speech Evidence Assessment Platform ứng dụng mô hình Whisper Large-v3-Turbo.", "tokens": [404, 505, 606], "temperature": 0.0, "avg_logprob": -0.12, "compression_ratio": 1.1, "no_speech_prob": 0.001},
        {"id": 2, "seek": 960, "start": 9.6, "end": 15.79, "text": "Mục tiêu của nghiên cứu là trích xuất dữ liệu mốc thời gian chính xác để hỗ trợ đánh giá bài nói.", "tokens": [707, 808, 909], "temperature": 0.0, "avg_logprob": -0.18, "compression_ratio": 1.3, "no_speech_prob": 0.004}
    ]
    return {
        "text": sample_text,
        "language": "vi",
        "duration": 15.79,
        "segments": segments
    }, 300

ALLOWED_ORIGINS = {
    "http://127.0.0.1:8000",
    "http://localhost:8000",
}

class SEAPHandler(BaseHTTPRequestHandler):
    def is_origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            # Invariant: Requests without Origin (e.g. same-origin navigation or local CLI)
            # are allowed strictly because the listener is bound loopback-only via validate_demo_bind_host().
            return True
        normalized = origin.strip().rstrip("/")
        return normalized in ALLOWED_ORIGINS

    def end_headers(self):
        origin = self.headers.get("Origin")
        if origin and self.is_origin_allowed():
            normalized = origin.strip().rstrip("/")
            if normalized in ALLOWED_ORIGINS:
                self.send_header("Access-Control-Allow-Origin", normalized)
                self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        super().end_headers()

    def do_OPTIONS(self):
        if not self.is_origin_allowed():
            self.send_json({"error": "Forbidden foreign origin", "code": "FOREIGN_ORIGIN_FORBIDDEN"}, 403)
            return
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        if not self.is_origin_allowed():
            self.send_json({"error": "Forbidden foreign origin", "code": "FOREIGN_ORIGIN_FORBIDDEN"}, 403)
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/" or path == "/index.html":
            file_path = os.path.join(STATIC_DIR, "index.html")
            self.serve_file(file_path, "text/html; charset=utf-8")
        elif path == "/api/status":
            self.handle_status()
        elif path.startswith("/static/"):
            rel_path = path.replace("/static/", "")
            file_path = os.path.join(STATIC_DIR, rel_path)
            content_type = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
            self.serve_file(file_path, content_type)
        else:
            self.send_error(404, "Not Found")

    def handle_status(self):
        groq_key = os.environ.get("GROQ_API_KEY", "").strip()
        groq_configured = bool(groq_key and groq_key.startswith("gsk_"))
        groq_verified = False  # Distinguish configured from verified
        has_fixture = os.path.exists(FIXTURE_PATH)
        fixture_hash = get_fixture_sha256()
        data = {
            "status": "ready",
            "engine_mode": "live_groq_verified" if (groq_configured and groq_verified) else ("configured_unverified" if groq_configured else "simulation_fixture_only"),
            "groq_configured": groq_configured,
            "groq_verified": groq_verified,
            "groq_status": "verified" if (groq_configured and groq_verified) else ("configured_unverified" if groq_configured else "unconfigured"),
            "has_fixture_audio": has_fixture,
            "fixture_sha256": fixture_hash,
            "provider_label": "Groq Cloud LPU (Whisper Large-v3-Turbo)" if (groq_configured and groq_verified) else ("Groq Cloud LPU (Chưa xác minh)" if groq_configured else "SEAP Benchmark Fixture (Server-side Verified)"),
            "hardware": {
                "platform": platform.platform(),
                "processor": platform.processor(),
                "runtime_device": "cpu",
                "gpu_acceleration": "unverified"
            },
            "audio_decoder_capabilities": probe_audio_decoder_capabilities(),
            "compliance_notice": "Chế độ thử nghiệm NCKH nội bộ — Không áp dụng cam kết tuân thủ chính thức khi chưa kiểm chứng bảo mật G5"
        }
        self.send_json(data, 200)

    def do_POST(self):
        if not self.is_origin_allowed():
            self.send_json({"error": "Forbidden foreign origin", "code": "FOREIGN_ORIGIN_FORBIDDEN"}, 403)
            return
        parsed = urlparse(self.path)
        if parsed.path == "/api/transcribe":
            self.handle_transcribe()
        elif parsed.path == "/api/fixture/load":
            self.handle_fixture_load()
        else:
            self.send_error(404, "Endpoint not found")

    def handle_fixture_load(self):
        if not os.path.exists(FIXTURE_PATH):
            self.send_json({"error": "Server fixture audio file not found on disk"}, 404)
            return

        with open(FIXTURE_PATH, "rb") as f:
            fixture_bytes = f.read()

        canon_res = canonicalize_audio(fixture_bytes, filename="seap_intro_fixture.wav")
        qa_report = analyze_audio_bytes(canon_res.canonical_bytes, filename="seap_intro_fixture.wav")

        res_json, sim_delay_ms = generate_demo_mock("seap_intro_fixture.wav")
        duration = res_json.get("duration", 15.79)
        segments = res_json.get("segments", [])
        text = res_json.get("text", "")
        words = text.split()
        word_count = len(words)
        wpm = int((word_count / (duration / 60))) if duration > 0 else 0
        response_payload = {
            "success": True,
            "model": "openai/whisper-large-v3-turbo (fixture)",
            "provider": "SEAP Benchmark Fixture (Server-side Loaded)",
            "is_simulation": True,
            "adapter_calls": 0,
            "provider_round_trip_ms": None,  # No fake provider latency for simulation
            "simulation_delay_ms": sim_delay_ms,
            "duration_sec": round(duration, 2),
            "word_count": word_count,
            "wpm": wpm,
            "text": text,
            "segments": segments,
            "raw_json": res_json,
            "quality_report": qa_report.to_dict(),
            "provenance": canon_res.provenance.to_dict(),
            "audio_capture_metadata": {"client_metadata_provided": False, "source": "server_fixture"}
        }
        self.send_json(response_payload, 200)

    def handle_transcribe(self):
        content_type = self.headers.get("Content-Type", "")
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length == 0:
            self.send_json({"error": "Empty body"}, 400)
            return
        body = self.rfile.read(content_length)
        if "multipart/form-data" in content_type:
            boundary_match = re.search(r"boundary=([^;]+)", content_type)
            if not boundary_match:
                self.send_json({"error": "Invalid multipart boundary"}, 400)
                return
            boundary = boundary_match.group(1).strip()
            parts = body.split(f"--{boundary}".encode("utf-8"))
            audio_bytes = None
            filename = "audio_sample.wav"
            client_claims_fixture = False
            client_cloud_consent = False
            client_metadata = {"client_metadata_provided": False}
            api_key = os.environ.get("GROQ_API_KEY", "").strip()

            for p in parts:
                if b'name="file"' in p:
                    fn_match = re.search(r'filename="([^"]+)"', p.decode("utf-8", errors="ignore"))
                    if fn_match:
                        filename = fn_match.group(1)
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        content = p[header_end + 4:]
                        if content.endswith(b"\r\n"):
                            content = content[:-2]
                        audio_bytes = content
                elif b'name="is_fixture"' in p:
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        val = p[header_end + 4:].decode("utf-8", errors="ignore").strip().lower()
                        if val in ("true", "1", "yes"):
                            client_claims_fixture = True
                elif b'name="cloud_asr_consent"' in p:
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        val = p[header_end + 4:].decode("utf-8", errors="ignore").strip().lower()
                        if val in ("true", "1", "yes"):
                            client_cloud_consent = True
                elif b'name="live_authorized"' in p:
                    # In Run 05, direct legacy form field "live_authorized" is strictly ignored and rejected as consent.
                    pass
                elif b'name="audio_capture_metadata"' in p:
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        raw_meta = p[header_end + 4:].decode("utf-8", errors="ignore").strip()
                        try:
                            parsed_meta = json.loads(raw_meta)
                            if isinstance(parsed_meta, dict):
                                client_metadata = parsed_meta
                                if "client_metadata_provided" not in client_metadata:
                                    client_metadata["client_metadata_provided"] = True
                        except Exception:
                            client_metadata = {"client_metadata_provided": False, "raw_text": raw_meta}

            if not audio_bytes or len(audio_bytes) < 12:
                self.send_json({"error": "No valid audio data received (fewer than 12 bytes)"}, 400)
                return

            # Evidence store: persist immutable original request bytes to disk
            evidence_dir = os.path.join(BASE_DIR, "evidence_store")
            os.makedirs(evidence_dir, exist_ok=True)
            incoming_raw_hash = hashlib.sha256(audio_bytes).hexdigest()
            evidence_path = os.path.join(evidence_dir, f"{incoming_raw_hash}.raw")
            if not os.path.exists(evidence_path):
                with open(evidence_path, "wb") as ef:
                    ef.write(audio_bytes)
            client_metadata["evidence_store_ref"] = f"evidence_store/{incoming_raw_hash}.raw"

            try:
                incoming_sha256 = hashlib.sha256(audio_bytes).hexdigest()
                canonical_fixture_sha256 = get_fixture_sha256()
                is_genuine_fixture = bool(canonical_fixture_sha256 and incoming_sha256 == canonical_fixture_sha256)

                # Security & Integrity Guard: Refuse tampered audio claiming to be fixture
                if (client_claims_fixture or "seap_intro_fixture" in filename) and not is_genuine_fixture:
                    print(f"[!] Checksum mismatch for claimed fixture: {incoming_sha256} != {canonical_fixture_sha256}")
                    self.send_json({
                        "success": False,
                        "error": "Nội dung âm thanh tải lên không khớp với mã băm SHA-256 của Mẫu Đối Chứng server-side. Hệ thống từ chối cờ fixture từ client cho audio bytes không được kiểm chứng.",
                        "code": "FIXTURE_CHECKSUM_MISMATCH",
                        "adapter_calls": 0,
                        "is_simulation": False,
                        "audio_capture_metadata": client_metadata
                    }, 422)
                    return

                # STEP 1: Canonicalize input audio (immutable original audio preserved)
                canon_res = canonicalize_audio(audio_bytes, filename=filename)
                if not canon_res.success:
                    self.send_json({
                        "success": False,
                        "error": f"Không thể chuẩn hoá âm thanh (Canonicalization Failed): {canon_res.error_message}",
                        "code": "CANONICALIZATION_FAILED",
                        "adapter_calls": 0,
                        "is_simulation": False,
                        "provenance": canon_res.provenance.to_dict(),
                        "audio_capture_metadata": client_metadata
                    }, 422)
                    return

                # STEP 2: Audio QA Gatekeeper (Runs BEFORE any ASR model/adapter or provider key checks)
                qa_report = analyze_audio_bytes(canon_res.canonical_bytes, filename=filename)
                if qa_report.quality_status == "REJECT":
                    print(f"[!] Audio QA REJECTED: {qa_report.issues}")
                    self.send_json({
                        "success": False,
                        "error": f"Chất lượng âm thanh không đạt chuẩn và bị từ chối: {'; '.join(qa_report.issues)}",
                        "code": "AUDIO_QA_REJECTED",
                        "quality_status": "REJECT",
                        "adapter_calls": 0,
                        "is_simulation": False,
                        "quality_report": qa_report.to_dict(),
                        "provenance": canon_res.provenance.to_dict(),
                        "audio_capture_metadata": client_metadata
                    }, 422)
                    return

                # STEP 3: Process Genuine Fixture Audio
                if is_genuine_fixture:
                    print("[*] Serving SEAP Intro Benchmark Fixture (SHA-256 checksum verified)")
                    res_json, sim_delay_ms = generate_demo_mock(filename)
                    provider_used = "SEAP Benchmark Fixture (Server-side Checksum Verified)"
                    is_simulation = True
                    adapter_calls = 0
                    provider_round_trip_ms = None  # Invariant: No fake provider latency for simulation
                    simulation_delay_ms = sim_delay_ms
                else:
                    # STEP 4: Server Policy & Provider Availability Check
                    server_live_asr_enabled = os.environ.get("SEAP_ENABLE_LIVE_ASR", "false").lower() in ("true", "1", "yes")
                    if not server_live_asr_enabled:
                        print("[!] Live ASR rejected: server policy disables live cloud ASR transport.")
                        self.send_json({
                            "success": False,
                            "error": "Chính sách máy chủ đang tắt tính năng gọi ASR đám mây trực tiếp (SEAP_ENABLE_LIVE_ASR=false).",
                            "code": "LIVE_ASR_DISABLED_BY_POLICY",
                            "adapter_calls": 0,
                            "is_simulation": False,
                            "quality_report": qa_report.to_dict(),
                            "provenance": canon_res.provenance.to_dict(),
                            "audio_capture_metadata": client_metadata
                        }, 403)
                        return

                    has_valid_key = bool(api_key and api_key.startswith("gsk_"))
                    if not has_valid_key:
                        print("[!] Live ASR key missing: returning QA report without provider transport.")
                        self.send_json({
                            "success": False,
                            "error": "Backend chưa cấu hình GROQ_API_KEY và âm thanh tải lên không phải Mẫu Đối Chứng server-side. Hệ thống từ chối tạo transcript giả (mock) cho audio chưa kiểm chứng, nhưng báo cáo kiểm định chất lượng âm thanh Audio QA đã được thực hiện.",
                            "code": "LIVE_ASR_KEY_MISSING",
                            "adapter_calls": 0,
                            "is_simulation": False,
                            "quality_report": qa_report.to_dict(),
                            "provenance": canon_res.provenance.to_dict(),
                            "audio_capture_metadata": client_metadata
                        }, 422)
                        return

                    # STEP 5: Explicit User Consent Check
                    # Security Invariant: Client metadata CANNOT self-authorize.
                    if not client_cloud_consent:
                        print("[!] Live ASR unauthorized: explicit cloud_asr_consent required.")
                        self.send_json({
                            "success": False,
                            "error": "Truyền tải âm thanh trực tiếp lên đám mây Groq yêu cầu sự đồng thuận rõ ràng từ người dùng (cloud_asr_consent=true).",
                            "code": "LIVE_ASR_UNAUTHORIZED",
                            "adapter_calls": 0,
                            "is_simulation": False,
                            "quality_report": qa_report.to_dict(),
                            "provenance": canon_res.provenance.to_dict(),
                            "audio_capture_metadata": client_metadata
                        }, 403)
                        return

                    # STEP 6: Server Authorization & Atomic Attempt Budget Reservation
                    # Invariant (P0 / Run 05): Atomic reservation happens BEFORE transport.
                    reserved = reserve_server_budget()
                    if not reserved:
                        print("[!] Live ASR budget exhausted (0 remaining).")
                        self.send_json({
                            "success": False,
                            "error": "Ngân sách số lượt gọi ASR đám mây của máy chủ đã hết (budget_remaining=0).",
                            "code": "BUDGET_EXHAUSTED",
                            "adapter_calls": 0,
                            "is_simulation": False,
                            "quality_report": qa_report.to_dict(),
                            "provenance": canon_res.provenance.to_dict(),
                            "audio_capture_metadata": client_metadata
                        }, 429)
                        return

                    server_auth = LiveASRAuthorization(
                        consent_granted=True,
                        provider_allowed=True,
                        budget_reserved=True,
                        budget_remaining=get_server_budget(),
                        reason="Server authorized with valid key, policy enabled, consent, and atomically reserved budget"
                    )

                    # STEP 7: Live Cloud ASR Call
                    print(f"[*] Calling GroqAdapter Whisper Large-v3-Turbo (budget_remaining={get_server_budget()})... (Audio: {len(canon_res.canonical_bytes)} bytes)")
                    adapter = GroqAdapter(api_key=api_key, authorization=server_auth)
                    start_t = time.time()
                    try:
                        res_json = adapter.transcribe(canon_res.canonical_bytes, filename="canonical_audio.wav")
                        latency_ms = int((time.time() - start_t) * 1000)
                    except GroqASRError as e:
                        print(f"[!] GroqASRError: {e}")
                        # Invariant (P0 / Run 05): 1 budget unit = 1 transport attempt. Transport failure after reservation still consumes budget.
                        self.send_json({
                            "success": False,
                            "error": str(e),
                            "code": "GROQ_ASR_ERROR",
                            "adapter_calls": 1,
                            "is_simulation": False,
                            "quality_report": qa_report.to_dict(),
                            "provenance": canon_res.provenance.to_dict(),
                            "audio_capture_metadata": client_metadata
                        }, e.status_code or 500)
                        return

                    provider_used = "Groq Cloud LPU (Live Whisper Large-v3-Turbo)"
                    is_simulation = False
                    adapter_calls = 1
                    provider_round_trip_ms = latency_ms
                    simulation_delay_ms = None

                text = res_json.get("text", "")
                segments = res_json.get("segments", [])
                duration = res_json.get("duration", 0.0)
                if not duration and segments:
                    duration = segments[-1].get("end", 0.0)
                words = text.split()
                word_count = len(words)
                wpm = int((word_count / (duration / 60))) if duration > 0 else 0
                response_payload = {
                    "success": True,
                    "model": "openai/whisper-large-v3-turbo",
                    "provider": provider_used,
                    "is_simulation": is_simulation,
                    "adapter_calls": adapter_calls,
                    "provider_round_trip_ms": provider_round_trip_ms,
                    "simulation_delay_ms": simulation_delay_ms,
                    "duration_sec": round(duration, 2),
                    "word_count": word_count,
                    "wpm": wpm,
                    "text": text,
                    "segments": segments,
                    "raw_json": res_json,
                    "quality_report": qa_report.to_dict(),
                    "provenance": canon_res.provenance.to_dict(),
                    "audio_capture_metadata": client_metadata
                }
                self.send_json(response_payload, 200)
            except Exception as e:
                print(f"[!] Error in transcription: {e}")
                self.send_json({"error": str(e)}, 500)
        else:
            self.send_json({"error": "Expected multipart/form-data"}, 400)


    def serve_file(self, path, content_type):
        if not os.path.exists(path):
            self.send_error(404, "File not found")
            return
        try:
            with open(path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            self.send_error(500, f"Error reading file: {e}")

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

def run():
    raw_host = os.environ.get("SEAP_HOST", "127.0.0.1")
    host = validate_demo_bind_host(raw_host)
    server = ThreadingHTTPServer((host, PORT), SEAPHandler)
    print("=" * 70)
    print("SEAP Model Inspector Demo App is running!")
    print(f"Local URL: http://{host}:{PORT}")
    print("=" * 70)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[!] Server stopped.")

if __name__ == "__main__":
    run()
