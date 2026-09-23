import os
import sys
import json
import time
import datetime
import re
import hashlib
import platform
import threading
import urllib.request
import mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse
from dataclasses import dataclass
from typing import Optional, Dict, Any, List

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PORT = 8000
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
STATIC_ROOT = os.path.realpath(STATIC_DIR)
MAX_JSON_BODY_BYTES = 10 * 1024 * 1024  # 10 MB limit for JSON bodies
MAX_AUDIO_BODY_BYTES = 30 * 1024 * 1024  # 30 MB limit for audio/multipart bodies
FIXTURE_PATH = os.path.join(STATIC_DIR, "fixtures", "seap_intro_fixture.wav")

SRC_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from seap.audio.canonicalize import canonicalize_audio, probe_audio_decoder_capabilities
from seap.voice.quality import analyze_audio_bytes, analyze_audio_file
from seap.voice.contracts import LiveASRAuthorization, AudioQualityReport
from seap.voice.groq_adapter import GroqAdapter, GroqASRError
from seap.voice.provider_budget import ProviderCallBudget
from seap.voice.audio_verify_store import AudioVerifyStore, DEFAULT_VERIFY00_DIR, VALID_CLASSIFICATIONS
from seap.voice.student_corrector import StudentCorrector
from seap.pronunciation import (
    PronunciationService,
    OperatingMode,
    FixtureAcousticAdapter,
    PronunciationModelUnavailableError,
    InvalidProvenanceError,
    CanonicalizationProvenance,
)

_verify_store = AudioVerifyStore()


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


@dataclass
class ASROrchestrationResult:
    """Unified result carrier for server-side ASR pipeline execution."""
    success: bool
    status_code: int
    payload: Dict[str, Any]
    canonical_audio_bytes: Optional[bytes] = None
    canonical_res: Optional[Any] = None
    qa_report: Optional[AudioQualityReport] = None
    raw_provider_resp: Optional[Dict[str, Any]] = None
    provider_round_trip_ms: Optional[int] = None
    is_simulated: bool = False
    adapter_calls: int = 0
    model: str = ""
    provider: str = ""
    filename: str = ""
    evidence_store_ref: Optional[str] = None
    source_audio_store_ref: Optional[str] = None
    canonical_audio_store_ref: Optional[str] = None
    canonicalization_run_id: Optional[str] = None


def orchestrate_asr_pipeline(
    audio_bytes: Optional[bytes],
    filename: str = "audio_sample.wav",
    client_cloud_consent: bool = False,
    client_claims_fixture: bool = False,
    simulate: bool = False,
    mock_text: Optional[str] = None,
    client_metadata: Optional[Dict[str, Any]] = None,
    api_key: Optional[str] = None
) -> ASROrchestrationResult:
    """Shared authoritative ASR orchestration pipeline.
    
    Guarantees (UI-P0-01, UI-P1-02, UI-P1-03):
    - Single source of truth for Audio QA, canonicalization, policy, consent, budget, and transport.
    - Zero adapter calls in simulation mode (adapter_calls = 0, is_simulated = True).
    - Exactly 1 adapter call upon live transport attempt.
    - Strict fail-closed error handling and truthful metadata propagation.
    """
    if client_metadata is None:
        client_metadata = {"client_metadata_provided": False}

    if not audio_bytes or len(audio_bytes) < 12:
        return ASROrchestrationResult(
            success=False,
            status_code=400,
            payload={"error": "No valid audio data received (fewer than 12 bytes)", "code": "NO_AUDIO_DATA"},
            adapter_calls=0,
            is_simulated=False
        )

    # Evidence store: persist immutable original request bytes to disk (Strategy A)
    evidence_dir = os.path.join(BASE_DIR, "evidence_store")
    os.makedirs(evidence_dir, exist_ok=True)
    incoming_raw_hash = hashlib.sha256(audio_bytes).hexdigest()
    evidence_path = os.path.join(evidence_dir, f"{incoming_raw_hash}.raw")
    if not os.path.exists(evidence_path):
        with open(evidence_path, "wb") as ef:
            ef.write(audio_bytes)
    source_store_ref = f"demo_app/evidence_store/{incoming_raw_hash}.raw"
    client_metadata["source_audio_store_ref"] = source_store_ref

    incoming_sha256 = hashlib.sha256(audio_bytes).hexdigest()
    canonical_fixture_sha256 = get_fixture_sha256()
    is_genuine_fixture = bool(canonical_fixture_sha256 and incoming_sha256 == canonical_fixture_sha256)

    # Security & Integrity Guard: Refuse tampered audio claiming to be fixture
    if (client_claims_fixture or "seap_intro_fixture" in filename) and not is_genuine_fixture:
        print(f"[!] Checksum mismatch for claimed fixture: {incoming_sha256} != {canonical_fixture_sha256}")
        return ASROrchestrationResult(
            success=False,
            status_code=422,
            payload={
                "success": False,
                "error": "Nội dung âm thanh tải lên không khớp với mã băm SHA-256 của Mẫu Đối Chứng server-side. Hệ thống từ chối cờ fixture từ client cho audio bytes không được kiểm chứng.",
                "code": "FIXTURE_CHECKSUM_MISMATCH",
                "adapter_calls": 0,
                "is_simulation": False,
                "audio_capture_metadata": client_metadata
            },
            adapter_calls=0,
            is_simulated=False
        )

    # STEP 1: Canonicalize input audio (immutable original audio preserved)
    canon_res = canonicalize_audio(audio_bytes, filename=filename)
    if not canon_res.success:
        return ASROrchestrationResult(
            success=False,
            status_code=422,
            payload={
                "success": False,
                "error": f"Không thể chuẩn hoá âm thanh (Canonicalization Failed): {canon_res.error_message}",
                "code": "CANONICALIZATION_FAILED",
                "adapter_calls": 0,
                "is_simulation": False,
                "provenance": canon_res.provenance.to_dict() if canon_res.provenance else None,
                "audio_capture_metadata": client_metadata
            },
            adapter_calls=0,
            is_simulated=False
        )

    # Persist authentic canonical bytes to evidence store (Strategy A: C-01)
    canonical_bytes = canon_res.canonical_bytes
    canon_raw_hash = hashlib.sha256(canonical_bytes).hexdigest()
    canon_evidence_path = os.path.join(evidence_dir, f"{canon_raw_hash}.raw")
    if not os.path.exists(canon_evidence_path):
        with open(canon_evidence_path, "wb") as cf:
            cf.write(canonical_bytes)
    canon_store_ref = f"demo_app/evidence_store/{canon_raw_hash}.raw"
    client_metadata["canonical_audio_store_ref"] = canon_store_ref
    client_metadata["evidence_store_ref"] = canon_store_ref

    # Write authoritative canonicalization run record (RUN-003B P1)
    canon_run_id = f"ASR-CANON-{incoming_raw_hash[:8]}-{canon_raw_hash[:8]}"
    canon_record_path = os.path.join(evidence_dir, f"{canon_run_id}.json")
    canon_record_data = {
        "run_id": canon_run_id,
        "source_sha256": incoming_raw_hash,
        "canonical_sha256": canon_raw_hash,
        "source_store_ref": source_store_ref,
        "canonical_store_ref": canon_store_ref,
        "conversion_applied": (incoming_raw_hash != canon_raw_hash),
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "processor_revision": "1.0.0",
    }
    with open(canon_record_path, "w", encoding="utf-8") as rf:
        json.dump(canon_record_data, rf, indent=2, ensure_ascii=False)

    # STEP 2: Audio QA Gatekeeper (Runs BEFORE any ASR model/adapter or provider key checks)
    qa_report = analyze_audio_bytes(canon_res.canonical_bytes, filename=filename)
    if qa_report.quality_status == "REJECT":
        print(f"[!] Audio QA REJECTED: {qa_report.issues}")
        return ASROrchestrationResult(
            success=False,
            status_code=422,
            payload={
                "success": False,
                "error": f"Chất lượng âm thanh không đạt chuẩn và bị từ chối: {'; '.join(qa_report.issues)}",
                "code": "AUDIO_QA_REJECTED",
                "quality_status": "REJECT",
                "adapter_calls": 0,
                "is_simulation": False,
                "quality_report": qa_report.to_dict(),
                "provenance": canon_res.provenance.to_dict() if canon_res.provenance else None,
                "audio_capture_metadata": client_metadata
            },
            canonical_audio_bytes=canon_res.canonical_bytes,
            canonical_res=canon_res,
            qa_report=qa_report,
            adapter_calls=0,
            is_simulated=False
        )

    # STEP 3: Process Genuine Fixture Audio or Simulation Mode
    if is_genuine_fixture and not mock_text:
        print("[*] Serving SEAP Intro Benchmark Fixture (SHA-256 checksum verified)")
        res_json, sim_delay_ms = generate_demo_mock(filename)
        provider_used = "SEAP Benchmark Fixture (Server-side Checksum Verified)"
        model_used = "openai/whisper-large-v3-turbo (fixture)"
        is_sim = True
        ad_calls = 0
        provider_round_trip_ms = None  # Invariant: No fake provider latency for simulation
        simulation_delay_ms = sim_delay_ms
        source_store_ref = "fixture://seap_intro_fixture.wav"
        canon_store_ref = "fixture://seap_intro_fixture.wav"
        canonical_bytes = audio_bytes
        canon_raw_hash = incoming_raw_hash
        canon_run_id = f"ASR-CANON-FIXTURE-{canon_raw_hash[:12]}"
        canon_record_path = os.path.join(evidence_dir, f"{canon_run_id}.json")
        canon_record_data = {
            "run_id": canon_run_id,
            "source_sha256": incoming_raw_hash,
            "canonical_sha256": canon_raw_hash,
            "source_store_ref": source_store_ref,
            "canonical_store_ref": canon_store_ref,
            "conversion_applied": False,
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "processor_revision": "1.0.0",
        }
        with open(canon_record_path, "w", encoding="utf-8") as rf:
            json.dump(canon_record_data, rf, indent=2, ensure_ascii=False)
    elif simulate:
        print("[*] Executing Simulation Fixture ASR Pipeline")
        res_json, sim_delay_ms = generate_demo_mock(filename)
        if mock_text:
            res_json["text"] = mock_text.strip()
            res_json["segments"] = [{"id": 0, "start": 0.0, "end": res_json.get("duration", 5.0), "text": mock_text.strip()}]
        provider_used = "SEAP Simulation Fixture"
        model_used = "openai/whisper-large-v3-turbo (simulation)"
        is_sim = True
        ad_calls = 0
        provider_round_trip_ms = None
        simulation_delay_ms = sim_delay_ms
    else:
        # STEP 4: Server Policy & Provider Availability Check
        server_live_asr_enabled = os.environ.get("SEAP_ENABLE_LIVE_ASR", "false").lower() in ("true", "1", "yes")
        if not server_live_asr_enabled:
            print("[!] Live ASR rejected: server policy disables live cloud ASR transport.")
            return ASROrchestrationResult(
                success=False,
                status_code=403,
                payload={
                    "success": False,
                    "error": "Chính sách máy chủ đang tắt tính năng gọi ASR đám mây trực tiếp (SEAP_ENABLE_LIVE_ASR=false).",
                    "code": "LIVE_ASR_DISABLED_BY_POLICY",
                    "adapter_calls": 0,
                    "is_simulation": False,
                    "quality_report": qa_report.to_dict(),
                    "provenance": canon_res.provenance.to_dict() if canon_res.provenance else None,
                    "audio_capture_metadata": client_metadata
                },
                canonical_audio_bytes=canon_res.canonical_bytes,
                canonical_res=canon_res,
                qa_report=qa_report,
                adapter_calls=0,
                is_simulated=False
            )

        resolved_api_key = (api_key or os.environ.get("GROQ_API_KEY", "")).strip()
        has_valid_key = bool(resolved_api_key and resolved_api_key.startswith("gsk_"))
        if not has_valid_key:
            print("[!] Live ASR key missing: returning QA report without provider transport.")
            return ASROrchestrationResult(
                success=False,
                status_code=422,
                payload={
                    "success": False,
                    "error": "Backend chưa cấu hình GROQ_API_KEY và âm thanh tải lên không phải Mẫu Đối Chứng server-side. Hệ thống từ chối tạo transcript giả (mock) cho audio chưa kiểm chứng, nhưng báo cáo kiểm định chất lượng âm thanh Audio QA đã được thực hiện.",
                    "code": "LIVE_ASR_KEY_MISSING",
                    "adapter_calls": 0,
                    "is_simulation": False,
                    "quality_report": qa_report.to_dict(),
                    "provenance": canon_res.provenance.to_dict() if canon_res.provenance else None,
                    "audio_capture_metadata": client_metadata
                },
                canonical_audio_bytes=canon_res.canonical_bytes,
                canonical_res=canon_res,
                qa_report=qa_report,
                adapter_calls=0,
                is_simulated=False
            )

        # STEP 5: Explicit User Consent Check
        # Security Invariant: Client metadata CANNOT self-authorize.
        if not client_cloud_consent:
            print("[!] Live ASR unauthorized: explicit cloud_asr_consent required.")
            return ASROrchestrationResult(
                success=False,
                status_code=403,
                payload={
                    "success": False,
                    "error": "Truyền tải âm thanh trực tiếp lên đám mây Groq yêu cầu sự đồng thuận rõ ràng từ người dùng (cloud_asr_consent=true).",
                    "code": "LIVE_ASR_UNAUTHORIZED",
                    "adapter_calls": 0,
                    "is_simulation": False,
                    "quality_report": qa_report.to_dict(),
                    "provenance": canon_res.provenance.to_dict() if canon_res.provenance else None,
                    "audio_capture_metadata": client_metadata
                },
                canonical_audio_bytes=canon_res.canonical_bytes,
                canonical_res=canon_res,
                qa_report=qa_report,
                adapter_calls=0,
                is_simulated=False
            )

        # STEP 6: Server Authorization & Atomic Attempt Budget Reservation
        # Invariant (P0 / Run 05): Atomic reservation happens BEFORE transport.
        reserved = reserve_server_budget()
        if not reserved:
            print("[!] Live ASR budget exhausted (0 remaining).")
            return ASROrchestrationResult(
                success=False,
                status_code=429,
                payload={
                    "success": False,
                    "error": "Ngân sách số lượt gọi ASR đám mây của máy chủ đã hết (budget_remaining=0).",
                    "code": "BUDGET_EXHAUSTED",
                    "adapter_calls": 0,
                    "is_simulation": False,
                    "quality_report": qa_report.to_dict(),
                    "provenance": canon_res.provenance.to_dict() if canon_res.provenance else None,
                    "audio_capture_metadata": client_metadata
                },
                canonical_audio_bytes=canon_res.canonical_bytes,
                canonical_res=canon_res,
                qa_report=qa_report,
                adapter_calls=0,
                is_simulated=False
            )

        server_auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=get_server_budget(),
            reason="Server authorized with valid key, policy enabled, consent, and atomically reserved budget"
        )

        # STEP 7: Live Cloud ASR Call
        print(f"[*] Calling GroqAdapter Whisper Large-v3-Turbo (budget_remaining={get_server_budget()})... (Audio: {len(canon_res.canonical_bytes)} bytes)")
        try:
            res_json, latency_ms = make_groq_request(
                canon_res.canonical_bytes,
                filename="canonical_audio.wav",
                api_key=resolved_api_key,
                live_authorized=True,
                authorization=server_auth
            )
        except GroqASRError as e:
            print(f"[!] GroqASRError: {e}")
            return ASROrchestrationResult(
                success=False,
                status_code=e.status_code or 500,
                payload={
                    "success": False,
                    "error": str(e),
                    "code": "GROQ_ASR_ERROR",
                    "adapter_calls": 1,
                    "is_simulation": False,
                    "quality_report": qa_report.to_dict(),
                    "provenance": canon_res.provenance.to_dict() if canon_res.provenance else None,
                    "audio_capture_metadata": client_metadata
                },
                canonical_audio_bytes=canon_res.canonical_bytes,
                canonical_res=canon_res,
                qa_report=qa_report,
                adapter_calls=1,
                is_simulated=False
            )

        provider_used = "Groq Cloud LPU (Live Whisper Large-v3-Turbo)"
        model_used = "openai/whisper-large-v3-turbo"
        is_sim = False
        ad_calls = 1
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
        "model": model_used,
        "provider": provider_used,
        "is_simulation": is_sim,
        "adapter_calls": ad_calls,
        "provider_round_trip_ms": provider_round_trip_ms,
        "simulation_delay_ms": simulation_delay_ms,
        "duration_sec": round(duration, 2),
        "word_count": word_count,
        "wpm": wpm,
        "text": text,
        "segments": segments,
        "raw_json": res_json,
        "quality_report": qa_report.to_dict(),
        "provenance": canon_res.provenance.to_dict() if canon_res.provenance else None,
        "audio_capture_metadata": client_metadata
    }

    return ASROrchestrationResult(
        success=True,
        status_code=200,
        payload=response_payload,
        canonical_audio_bytes=canonical_bytes,
        canonical_res=canon_res,
        qa_report=qa_report,
        raw_provider_resp=res_json,
        provider_round_trip_ms=provider_round_trip_ms,
        is_simulated=is_sim,
        adapter_calls=ad_calls,
        model=model_used,
        provider=provider_used,
        filename=filename,
        evidence_store_ref=canon_store_ref,
        source_audio_store_ref=source_store_ref,
        canonical_audio_store_ref=canon_store_ref,
        canonicalization_run_id=canon_run_id
    )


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
        elif path == "/student" or path == "/student.html":
            file_path = os.path.join(STATIC_DIR, "student.html")
            self.serve_file(file_path, "text/html; charset=utf-8")
        elif path == "/api/status":
            self.handle_status()
        elif path == "/api/verify00/cases":
            self.handle_verify00_list_cases()
        elif re.match(r"^/api/verify00/cases/([^/]+)/phases/([^/]+)/audio$", path):
            m = re.match(r"^/api/verify00/cases/([^/]+)/phases/([^/]+)/audio$", path)
            self.handle_verify00_serve_audio(m.group(1), m.group(2))
        elif path.startswith("/api/verify00/cases/"):
            case_id = path.replace("/api/verify00/cases/", "").strip().strip("/")
            self.handle_verify00_get_case(case_id)
        elif path.startswith("/static/"):
            rel_path = path[len("/static/"):]
            unquoted_rel = urllib.parse.unquote(rel_path).lstrip("/\\")
            target_path = os.path.realpath(os.path.join(STATIC_ROOT, unquoted_rel))
            try:
                common = os.path.commonpath([STATIC_ROOT, target_path])
                is_safe = (common == STATIC_ROOT)
            except Exception:
                is_safe = False

            if not is_safe or not os.path.isfile(target_path):
                self.send_error(404, "Not Found")
                return

            content_type = mimetypes.guess_type(target_path)[0] or "application/octet-stream"
            self.serve_file(target_path, content_type)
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
        elif parsed.path == "/api/student/analyze":
            self.handle_student_analyze()
        elif parsed.path == "/api/fixture/load":
            self.handle_fixture_load()
        elif parsed.path == "/api/verify00/cases":
            self.handle_verify00_create_case()
        elif re.match(r"^/api/verify00/cases/([^/]+)/phases/([^/]+)$", parsed.path):
            m = re.match(r"^/api/verify00/cases/([^/]+)/phases/([^/]+)$", parsed.path)
            self.handle_verify00_phase(m.group(1), m.group(2))
        elif re.match(r"^/api/verify00/cases/([^/]+)/human-verbatim$", parsed.path):
            m = re.match(r"^/api/verify00/cases/([^/]+)/human-verbatim$", parsed.path)
            self.handle_verify00_human_verbatim(m.group(1))
        elif re.match(r"^/api/verify00/cases/([^/]+)/feedback$", parsed.path):
            m = re.match(r"^/api/verify00/cases/([^/]+)/feedback$", parsed.path)
            self.handle_verify00_feedback(m.group(1))
        elif re.match(r"^/api/verify00/cases/([^/]+)/comparison$", parsed.path):
            m = re.match(r"^/api/verify00/cases/([^/]+)/comparison$", parsed.path)
            self.handle_verify00_comparison(m.group(1))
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

    def _get_safe_content_length(self, max_bytes: int = MAX_AUDIO_BODY_BYTES) -> Optional[int]:
        """Safely parses Content-Length header, enforcing positive int and upper byte cap.
        
        Returns integer length if valid, or None if an error response has already been sent.
        """
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            return 0
        raw_str = str(raw_len).strip()
        if not raw_str:
            return 0
        try:
            length = int(raw_str)
        except (ValueError, TypeError):
            self.send_json({"error": "Malformed Content-Length header", "code": "INVALID_CONTENT_LENGTH"}, 400)
            return None

        if length < 0:
            self.send_json({"error": "Negative Content-Length header", "code": "NEGATIVE_CONTENT_LENGTH"}, 400)
            return None

        if length > max_bytes:
            self.send_json(
                {
                    "error": f"Payload exceeds maximum allowed size of {max_bytes} bytes",
                    "code": "PAYLOAD_TOO_LARGE",
                    "max_allowed_bytes": max_bytes,
                    "provided_bytes": length,
                },
                413,
            )
            return None

        return length

    def _read_body_bounded(self, max_bytes: int = MAX_AUDIO_BODY_BYTES) -> Optional[bytes]:
        """Reads request body bounded by Content-Length and max_bytes.
        
        Returns bytes if successfully read, or None if error response was sent.
        """
        content_length = self._get_safe_content_length(max_bytes)
        if content_length is None:
            return None
        if content_length == 0:
            return b""
        body = self.rfile.read(content_length)
        if len(body) != content_length:
            self.send_json({"error": "Incomplete request body", "code": "INCOMPLETE_BODY"}, 400)
            return None
        return body

    def handle_transcribe(self):
        content_type = self.headers.get("Content-Type", "")
        body = self._read_body_bounded(MAX_AUDIO_BODY_BYTES)
        if body is None:
            return
        if len(body) == 0:
            self.send_json({"error": "Empty body", "code": "EMPTY_BODY"}, 400)
            return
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

            res = orchestrate_asr_pipeline(
                audio_bytes=audio_bytes,
                filename=filename,
                client_cloud_consent=client_cloud_consent,
                client_claims_fixture=client_claims_fixture,
                simulate=False,
                client_metadata=client_metadata,
                api_key=api_key
            )
            self.send_json(res.payload, res.status_code)
        else:
            self.send_json({"error": "Expected multipart/form-data"}, 400)

    def handle_student_analyze(self):
        body = self._read_body_bounded(MAX_AUDIO_BODY_BYTES)
        if body is None:
            return
        if len(body) == 0:
            self.send_json({"error": "No valid audio data received", "code": "NO_AUDIO_DATA"}, 400)
            return

        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            self.send_json({"error": "Expected multipart/form-data", "code": "INVALID_CONTENT_TYPE"}, 400)
            return

        boundary_match = re.search(r"boundary=([^;]+)", content_type)
        if not boundary_match:
            self.send_json({"error": "Invalid multipart boundary", "code": "INVALID_BOUNDARY"}, 400)
            return

        boundary = boundary_match.group(1).strip()
        parts = body.split(f"--{boundary}".encode("utf-8"))
        audio_bytes = None
        filename = "student_recording.wav"
        client_claims_fixture = False
        client_cloud_consent = False
        simulate = False
        mock_text = None
        intended_script = None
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
            elif b'name="simulate"' in p:
                header_end = p.find(b"\r\n\r\n")
                if header_end != -1:
                    val = p[header_end + 4:].decode("utf-8", errors="ignore").strip().lower()
                    if val in ("true", "1", "yes"):
                        simulate = True
            elif b'name="mock_text"' in p:
                header_end = p.find(b"\r\n\r\n")
                if header_end != -1:
                    mock_text = p[header_end + 4:].decode("utf-8", errors="ignore").strip()
            elif b'name="intended_script"' in p:
                header_end = p.find(b"\r\n\r\n")
                if header_end != -1:
                    intended_script = p[header_end + 4:].decode("utf-8", errors="ignore").strip()

        if not audio_bytes or len(audio_bytes) < 12:
            self.send_json({"error": "No valid audio data received (fewer than 12 bytes)", "code": "NO_AUDIO_DATA"}, 400)
            return

        res = orchestrate_asr_pipeline(
            audio_bytes=audio_bytes,
            filename=filename,
            client_cloud_consent=client_cloud_consent,
            client_claims_fixture=client_claims_fixture,
            simulate=simulate,
            mock_text=mock_text,
            api_key=api_key
        )

        if not res.success:
            self.send_json(res.payload, res.status_code)
            return

        raw_transcript = res.payload.get("text", "")
        duration = res.payload.get("duration_sec", 0.0) or res.payload.get("duration", 0.0)
        if not duration and "audio_metadata" in res.payload:
            duration = res.payload["audio_metadata"].get("duration_seconds", 0.0)
        segments = res.payload.get("segments", [])
        canon_bytes = getattr(res, "canonical_audio_bytes", None) or audio_bytes
        source_sha256 = hashlib.sha256(audio_bytes).hexdigest()
        canonical_sha256 = hashlib.sha256(canon_bytes).hexdigest()
        source_store_ref = getattr(res, "source_audio_store_ref", None) or f"demo_app/evidence_store/{source_sha256}.raw"
        canonical_store_ref = getattr(res, "canonical_audio_store_ref", None) or f"demo_app/evidence_store/{canonical_sha256}.raw"
        conversion_applied = bool(source_sha256 != canonical_sha256)
        canon_run_id = getattr(res, "canonicalization_run_id", None) or f"ASR-CANON-{canonical_sha256[:12]}"
        upstream_provenance = CanonicalizationProvenance(
            source_sha256=source_sha256,
            canonical_sha256=canonical_sha256,
            source_store_ref=source_store_ref,
            canonical_store_ref=canonical_store_ref,
            conversion_applied=conversion_applied,
            canonicalization_run_id=canon_run_id,
            provenance_state="UNVERIFIED",
        )

        pron_candidates = []
        pron_analysis_id = None
        pron_summary = None
        pron_status = "NOT_APPLICABLE"
        pron_reason = None
        pron_exec_mode = "NOT_RUN"
        pron_is_sim = False
        pron_model_id = None
        pron_provenance_status = "UNVERIFIED"

        if intended_script and intended_script.strip() and canon_bytes:
            try:
                # In simulation mode, use FixtureAcousticAdapter to avoid downloading model weights
                if simulate:
                    pron_adapter = FixtureAcousticAdapter()
                else:
                    pron_adapter = None
                pron_service = PronunciationService(acoustic_adapter=pron_adapter)
                pron_res = pron_service.analyze(
                    canonical_audio_bytes=canon_bytes,
                    reference_text=intended_script.strip(),
                    mode=OperatingMode.READ_ALOUD.value,
                    provenance=upstream_provenance,
                    persist_evidence=True,
                )
                pron_candidates = pron_service.to_correction_candidates(pron_res)
                pron_analysis_id = pron_res.pronunciation_analysis_id
                pron_summary = pron_res.summary
                pron_status = "COMPLETED"
                pron_exec_mode = pron_res.execution_mode
                pron_is_sim = pron_res.is_simulated
                pron_model_id = pron_res.acoustic_model.get("model_id")
                pron_provenance_status = pron_res.provenance_status
            except InvalidProvenanceError as p_prov:
                pron_status = "FAILED"
                pron_reason = f"PROVENANCE_ERROR: {p_prov}"
                print(f"[!] Pronunciation provenance violation: {p_prov}")
            except PronunciationModelUnavailableError as p_unavail:
                pron_status = "UNAVAILABLE"
                pron_reason = getattr(p_unavail, "code", "PRONUNCIATION_MODEL_UNAVAILABLE")
                print(f"[!] Pronunciation model unavailable: {p_unavail}")
            except Exception as pron_err:
                pron_status = "FAILED"
                pron_reason = str(pron_err)
                print(f"[!] Pronunciation analysis notice: {pron_err}")

        corrector = StudentCorrector()
        raw_t, corr_t, candidates = corrector.analyze(
            raw_transcript=raw_transcript,
            segments=segments,
            intended_script=intended_script,
            pronunciation_candidates=pron_candidates
        )

        response_payload = {
            "success": True,
            "audio": {
                "duration_sec": round(float(duration), 2) if duration else 0.0
            },
            "raw_transcript": raw_t,
            "corrected_transcript": corr_t,
            "corrections": [c.to_dict() for c in candidates],
            "pronunciation": {
                "status": pron_status,
                "analysis_id": pron_analysis_id,
                "reason_code": pron_reason,
                "execution_mode": pron_exec_mode,
                "is_simulated": pron_is_sim,
                "model_id": pron_model_id,
                "provenance_status": pron_provenance_status,
                "source_audio_store_ref": source_store_ref,
                "canonical_audio_store_ref": canonical_store_ref,
            }
        }
        if pron_analysis_id:
            response_payload["pronunciation_analysis_id"] = pron_analysis_id
        if pron_summary:
            response_payload["pronunciation_summary"] = pron_summary

        self.send_json(response_payload, 200)


    def _read_json_body(self) -> Optional[dict]:
        body = self._read_body_bounded(MAX_JSON_BODY_BYTES)
        if body is None or len(body) == 0:
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except Exception:
            return None

    def handle_verify00_serve_audio(self, case_id: str, phase: str):
        try:
            norm_case = os.path.basename(case_id.strip())
            norm_phase = os.path.basename(phase.strip().lower())
            if not norm_case or not norm_phase or norm_case != case_id.strip() or norm_phase != phase.strip().lower():
                self.send_error(404, "Invalid case or phase identifier")
                return

            case_dir = _verify_store.get_case_dir(norm_case)
            store_root = os.path.realpath(_verify_store.root_dir)
            real_case_dir = os.path.realpath(case_dir)
            try:
                if os.path.commonpath([store_root, real_case_dir]) != store_root:
                    self.send_error(404, "Case directory outside verify store root")
                    return
            except Exception:
                self.send_error(404, "Invalid store path")
                return

            phase_dir = case_dir / norm_phase
            real_phase_dir = os.path.realpath(phase_dir)
            try:
                if os.path.commonpath([real_case_dir, real_phase_dir]) != real_case_dir:
                    self.send_error(404, "Phase directory outside case directory")
                    return
            except Exception:
                self.send_error(404, "Invalid phase path")
                return

            canon_audio_path = phase_dir / "canonical_audio.wav"
            audio_path = canon_audio_path if canon_audio_path.exists() else (phase_dir / "audio.wav")
            if not audio_path.exists():
                self.send_error(404, "Audio file not found for this phase")
                return
            self.serve_file(str(audio_path), "audio/wav", allowed_root=real_phase_dir)
        except Exception as e:
            self.send_error(500, f"Error serving audio: {e}")

    def handle_verify00_list_cases(self):
        cases = _verify_store.list_cases()
        self.send_json({"success": True, "cases": cases}, 200)

    def handle_verify00_get_case(self, case_id: str):
        try:
            data = _verify_store.get_case_data(case_id)
            self.send_json({"success": True, "case": data}, 200)
        except FileNotFoundError:
            self.send_json({"error": f"Case '{case_id}' not found", "code": "CASE_NOT_FOUND"}, 404)
        except Exception as e:
            self.send_json({"error": str(e), "code": "INTERNAL_ERROR"}, 500)

    def handle_verify00_create_case(self):
        body = self._read_json_body()
        if not body:
            self.send_json({"error": "Invalid or empty JSON body", "code": "INVALID_BODY"}, 400)
            return
        case_id = body.get("case_id", "").strip()
        intended_script = body.get("intended_script", "").strip()
        if not case_id or not intended_script:
            self.send_json({"error": "case_id and intended_script are required", "code": "MISSING_FIELDS"}, 400)
            return
        target_spans = body.get("target_spans", [])
        speaker_group_id = body.get("speaker_group_id", "PILOT-A")
        notes = body.get("notes", "")
        try:
            _verify_store.init_case(
                case_id=case_id,
                intended_script=intended_script,
                target_spans=target_spans,
                speaker_group_id=speaker_group_id,
                notes=notes
            )
            case_data = _verify_store.get_case_data(case_id)
            self.send_json({"success": True, "status": "created", "case_id": case_id, "case": case_data}, 201)
        except FileExistsError as fee:
            self.send_json({"error": str(fee), "code": "CASE_ALREADY_EXISTS"}, 409)
        except Exception as e:
            self.send_json({"error": str(e), "code": "CREATE_FAILED"}, 500)

    def handle_verify00_phase(self, case_id: str, phase: str):
        content_type = self.headers.get("Content-Type", "")
        content_length = self._get_safe_content_length(MAX_AUDIO_BODY_BYTES)
        if content_length is None:
            return

        audio_bytes = None
        filename = "audio.wav"
        simulate = False
        use_fixture = False
        mock_text = ""
        client_cloud_consent = False

        if "multipart/form-data" in content_type and content_length > 0:
            boundary_match = re.search(r"boundary=([^;]+)", content_type)
            if not boundary_match:
                self.send_json({"error": "Invalid multipart boundary"}, 400)
                return
            boundary = boundary_match.group(1).strip()
            body = self.rfile.read(content_length)
            if len(body) != content_length:
                self.send_json({"error": "Incomplete request body", "code": "INCOMPLETE_BODY"}, 400)
                return
            parts = body.split(f"--{boundary}".encode("utf-8"))

            for p in parts:
                if b'name="file"' in p or b'name="audio"' in p or b'name="audio_file"' in p:
                    fn_match = re.search(r'filename="([^"]+)"', p.decode("utf-8", errors="ignore"))
                    if fn_match:
                        filename = fn_match.group(1)
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        c = p[header_end + 4:]
                        if c.endswith(b"\r\n"):
                            c = c[:-2]
                        audio_bytes = c
                elif b'name="simulate"' in p:
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        val = p[header_end + 4:].decode("utf-8", errors="ignore").strip().lower()
                        simulate = val in ("true", "1", "yes")
                elif b'name="use_fixture"' in p or b'name="is_fixture"' in p:
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        val = p[header_end + 4:].decode("utf-8", errors="ignore").strip().lower()
                        use_fixture = val in ("true", "1", "yes")
                elif b'name="cloud_asr_consent"' in p or b'name="consent_live_cloud"' in p:
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        val = p[header_end + 4:].decode("utf-8", errors="ignore").strip().lower()
                        client_cloud_consent = val in ("true", "1", "yes")
                elif b'name="mock_text"' in p:
                    header_end = p.find(b"\r\n\r\n")
                    if header_end != -1:
                        mock_text = p[header_end + 4:].decode("utf-8", errors="ignore").strip()
        elif "application/json" in content_type and content_length > 0:
            body = self._read_json_body()
            if body:
                use_fixture = bool(body.get("use_fixture", False) or body.get("is_fixture", False))
                client_cloud_consent = bool(body.get("cloud_asr_consent", False) or body.get("consent_live_cloud", False))
                simulate = bool(body.get("simulate", False)) or (use_fixture and not client_cloud_consent)
                mock_text = body.get("mock_text", "")
                if "audio_base64" in body:
                    import base64
                    try:
                        audio_bytes = base64.b64decode(body["audio_base64"])
                    except Exception:
                        pass

        if use_fixture and not client_cloud_consent:
            simulate = True

        if use_fixture or (not audio_bytes and simulate):
            if os.path.exists(FIXTURE_PATH):
                with open(FIXTURE_PATH, "rb") as f:
                    audio_bytes = f.read()
                filename = "seap_intro_fixture.wav"
            else:
                import io, wave, math, struct
                samples = [int(10000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(16000)]
                buf = io.BytesIO()
                with wave.open(buf, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(16000)
                    wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
                audio_bytes = buf.getvalue()
                filename = "seap_intro_fixture.wav"

        # UI-P0-01: Shared server-side ASR pipeline orchestration
        asr_res = orchestrate_asr_pipeline(
            audio_bytes=audio_bytes,
            filename=filename,
            client_cloud_consent=client_cloud_consent,
            client_claims_fixture=use_fixture,
            simulate=simulate,
            mock_text=mock_text
        )

        if not asr_res.success:
            self.send_json(asr_res.payload, asr_res.status_code)
            return

        try:
            exec_mode = "SIMULATION_FIXTURE" if asr_res.is_simulated else "LIVE_PROVIDER"
            run_data = _verify_store.store_phase_run(
                case_id=case_id,
                phase=phase,
                audio_bytes=audio_bytes,
                raw_provider_resp=asr_res.raw_provider_resp,
                qa_report=asr_res.qa_report,
                provenance=asr_res.canonical_res.provenance if asr_res.canonical_res else None,
                provider_round_trip_ms=asr_res.provider_round_trip_ms,
                model=asr_res.model,
                provider=asr_res.provider,
                filename=filename,
                canonical_audio_bytes=asr_res.canonical_audio_bytes,
                source_audio_store_ref=asr_res.source_audio_store_ref,
                canonical_audio_store_ref=asr_res.canonical_audio_store_ref,
                evidence_store_ref=asr_res.canonical_audio_store_ref,
                adapter_calls=asr_res.adapter_calls,
                is_simulated=asr_res.is_simulated,
                execution_mode=exec_mode
            )
            case_data = _verify_store.get_case_data(case_id)
            self.send_json({
                "success": True,
                "is_simulated": asr_res.is_simulated,
                "run": run_data,
                "case": case_data
            }, 200)
        except FileExistsError as fee:
            self.send_json({"error": str(fee), "code": "PHASE_ALREADY_EXISTS"}, 409)
        except FileNotFoundError as fnf:
            self.send_json({"error": str(fnf), "code": "CASE_NOT_FOUND"}, 404)
        except Exception as e:
            self.send_json({"error": str(e), "code": "STORE_ERROR"}, 500)

    def handle_verify00_human_verbatim(self, case_id: str):
        body = self._read_json_body()
        if not body:
            self.send_json({"error": "Invalid or empty JSON body", "code": "INVALID_BODY"}, 400)
            return
        phase = body.get("phase", "BEFORE")
        transcript = (body.get("transcript") or body.get("verbatim_text") or "").strip()
        reviewer_alias = body.get("reviewer_alias", "").strip() or "Reviewer 1"
        uncertain_spans = body.get("uncertain_spans", [])
        unresolved_notes = list(body.get("unresolved_notes", []))
        revision = body.get("revision") if body.get("revision") is not None else body.get("expected_revision")
        notes = body.get("notes", "")

        if not transcript:
            self.send_json({"error": "transcript is required", "code": "MISSING_TRANSCRIPT"}, 400)
            return

        normalized_spans = []
        for s in uncertain_spans:
            if isinstance(s, dict):
                norm_s = dict(s)
                if "status" not in norm_s:
                    norm_s["status"] = "UNCERTAIN"
                if "human_note" not in norm_s:
                    norm_s["human_note"] = norm_s.get("reason") or norm_s.get("span_text") or "UNCERTAIN"
                start = norm_s.get("start_sec")
                end = norm_s.get("end_sec")
                if start is not None and end is not None:
                    try:
                        norm_s["start_sec"] = float(start)
                        norm_s["end_sec"] = float(end)
                        normalized_spans.append(norm_s)
                    except (ValueError, TypeError):
                        unresolved_notes.append({"note": f"{norm_s.get('span_text', '')} ({norm_s['human_note']})", "source": "HUMAN_OBSERVATION"})
                else:
                    unresolved_notes.append({"note": f"{norm_s.get('span_text', '')} ({norm_s['human_note']})", "source": "HUMAN_OBSERVATION"})

        try:
            verbatim_data = _verify_store.store_human_verbatim(
                case_id=case_id,
                phase=phase,
                transcript=transcript,
                reviewer_alias=reviewer_alias,
                uncertain_spans=normalized_spans,
                unresolved_notes=unresolved_notes,
                revision=revision,
                notes=notes
            )
            case_data = _verify_store.get_case_data(case_id)
            self.send_json({
                "success": True,
                "revision": verbatim_data.get("revision", 1),
                "human_verbatim": verbatim_data,
                "case": case_data
            }, 200)
        except FileExistsError as fee:
            self.send_json({
                "error": str(fee),
                "detail": f"Revision conflict: {fee}",
                "code": "REVISION_ALREADY_EXISTS"
            }, 409)
        except (ValueError, TypeError) as ve:
            self.send_json({"error": str(ve), "code": "VALIDATION_ERROR"}, 400)
        except FileNotFoundError as fnf:
            self.send_json({"error": str(fnf), "code": "CASE_NOT_FOUND"}, 404)
        except Exception as e:
            self.send_json({"error": str(e), "code": "INTERNAL_ERROR"}, 500)

    def handle_verify00_feedback(self, case_id: str):
        body = self._read_json_body()
        if not body:
            self.send_json({"error": "Invalid or empty JSON body", "code": "INVALID_BODY"}, 400)
            return
        reviewer_alias = body.get("reviewer_alias", "").strip() or "Reviewer 1"
        classification = body.get("classification", "").strip().upper()
        feedback_to_speaker = body.get("feedback_to_speaker", "").strip()
        disputed_spans = body.get("disputed_spans", [])
        revision = body.get("revision") if body.get("revision") is not None else body.get("expected_revision")
        notes = body.get("notes", "")

        if not classification:
            self.send_json({"error": "classification is required", "code": "MISSING_CLASSIFICATION"}, 400)
            return
        if classification not in VALID_CLASSIFICATIONS:
            self.send_json({"error": f"Invalid classification '{classification}'. Must be one of {sorted(VALID_CLASSIFICATIONS)}", "code": "INVALID_CLASSIFICATION"}, 400)
            return

        try:
            fb_data = _verify_store.store_reviewer_feedback(
                case_id=case_id,
                reviewer_alias=reviewer_alias,
                classification=classification,
                feedback_to_speaker=feedback_to_speaker,
                disputed_spans=disputed_spans,
                revision=revision,
                notes=notes
            )
            case_data = _verify_store.get_case_data(case_id)
            self.send_json({
                "success": True,
                "revision": fb_data.get("revision", 1),
                "feedback": fb_data,
                "case": case_data
            }, 200)
        except FileExistsError as fee:
            self.send_json({
                "error": str(fee),
                "detail": f"Revision conflict: {fee}",
                "code": "REVISION_ALREADY_EXISTS"
            }, 409)
        except FileNotFoundError as fnf:
            self.send_json({"error": str(fnf), "code": "CASE_NOT_FOUND"}, 404)
        except Exception as e:
            self.send_json({"error": str(e), "code": "INTERNAL_ERROR"}, 500)

    def handle_verify00_comparison(self, case_id: str):
        body = self._read_json_body() or {}
        notes = body.get("notes", "")
        before_rev = body.get("before_human_revision")
        after_rev = body.get("after_human_revision")
        fb_rev = body.get("feedback_revision")
        try:
            comp_data = _verify_store.build_comparison(
                case_id=case_id,
                notes=notes,
                before_human_revision=before_rev,
                after_human_revision=after_rev,
                feedback_revision=fb_rev
            )
            case_data = _verify_store.get_case_data(case_id)
            self.send_json({
                "success": True,
                "revision": comp_data.get("revision", 1),
                "comparison_file": comp_data.get("comparison_file", "before_after_comparison.json"),
                "before_run_id": comp_data.get("before_run_id"),
                "after_run_id": comp_data.get("after_run_id"),
                "before_human_revision": comp_data.get("before_human_revision"),
                "after_human_revision": comp_data.get("after_human_revision"),
                "feedback_revision": comp_data.get("feedback_revision"),
                "paired_status": comp_data.get("paired_status", "COMPLETED"),
                "target_spans_table": comp_data.get("target_span_outcomes", []),
                "comparison": comp_data,
                "case": case_data
            }, 200)
        except FileNotFoundError as fnf:
            self.send_json({"error": str(fnf), "code": "COMPARISON_PREREQUISITES_MISSING"}, 400)
        except Exception as e:
            self.send_json({"error": str(e), "code": "INTERNAL_ERROR"}, 500)

    def serve_file(self, path, content_type, allowed_root=None):
        real_path = os.path.realpath(path)
        if not os.path.isfile(real_path):
            self.send_error(404, "File not found")
            return
        effective_root = os.path.realpath(allowed_root or STATIC_ROOT)
        try:
            common = os.path.commonpath([effective_root, real_path])
            if common != effective_root:
                self.send_error(404, "File not found")
                return
        except Exception:
            self.send_error(404, "File not found")
            return
        try:
            with open(real_path, "rb") as f:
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
