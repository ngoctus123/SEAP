"""Unit tests for Phase 5 API hardening and audio measurement."""
from __future__ import annotations

import io
import json
import math
import os
import struct
import subprocess
import tempfile
import unittest
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import soundfile as sf
from fastapi.testclient import TestClient
from pydantic import ValidationError

from seap.adapters.http import app as app_module
from seap.adapters.http.app import create_app
from seap.adapters.http.routers.evidence import create_evidence
from seap.adapters.http.routers.submissions import measure_audio_duration_ms
from seap.adapters.http.schemas import CreateEvidenceRequest
from seap.adapters.storage.local_s3_store import LocalS3Store
from seap.audio.canonicalize import get_ffmpeg_executable
from seap.bootstrap.container import ServiceContainer
from seap.bootstrap.dev_seed import DevFixtureASRProvider
from seap.bootstrap.settings import SeapSettings
from seap.domain.exceptions import InvariantViolationError
from seap.voice.groq_adapter import GroqAdapter


def _make_pcm_wav(duration_sec: float, sample_rate: int = 16000, freq_hz: float = 440.0) -> bytes:
    """Create valid 16-bit mono PCM WAV bytes of the requested duration."""
    nframes = int(round(sample_rate * duration_sec))
    samples = [
        int(12000 * math.sin(2 * math.pi * freq_hz * idx / sample_rate))
        for idx in range(nframes)
    ]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


def _make_soundfile_audio(duration_sec: float, fmt: str, subtype: str | None = None) -> bytes:
    """Encode audio bytes using soundfile for formats such as OGG or MP3."""
    wav_bytes = _make_pcm_wav(duration_sec)
    data, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32")
    out = io.BytesIO()
    if subtype is not None:
        sf.write(out, data, sr, format=fmt, subtype=subtype)
    else:
        sf.write(out, data, sr, format=fmt)
    return out.getvalue()


def _make_ffmpeg_audio(duration_sec: float, ext: str, codec_args: list[str]) -> bytes:
    """Encode container audio bytes via bundled imageio_ffmpeg."""
    ffmpeg = get_ffmpeg_executable()
    if not ffmpeg:
        raise RuntimeError("FFmpeg executable is unavailable")
    wav_bytes = _make_pcm_wav(duration_sec)
    with tempfile.TemporaryDirectory(prefix="seap-p5-audio-") as tmpdir:
        in_path = os.path.join(tmpdir, "input.wav")
        out_path = os.path.join(tmpdir, f"output.{ext}")
        with open(in_path, "wb") as f:
            f.write(wav_bytes)
        proc = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", in_path, *codec_args, out_path],
            capture_output=True,
            timeout=15,
        )
        if proc.returncode != 0 or not os.path.exists(out_path):
            raise RuntimeError(
                f"FFmpeg encode failed for .{ext}: {proc.stderr.decode('utf-8', errors='replace')}"
            )
        with open(out_path, "rb") as f:
            return f.read()


class _FakeDb:
    @contextmanager
    def tenant_session(self, tenant_id, commit=False):
        yield object()


class _AllowAllAuthService:
    def authorize_submission_access(self, conn, principal, submission_id, action):
        return SimpleNamespace(internal_user_id=str(uuid.uuid4()))


class _StubInboxRepo:
    def compute_request_fingerprint(self, method, path, body):
        return f"{method}:{path}"

    def begin_http_idempotency(self, conn, tenant_id, actor, op, key, fp):
        return "NEW", {"idempotency_uuid": str(uuid.uuid4())}

    def finish_http_idempotency(self, conn, tenant_id, op, idem_id, fp, status, body):
        return None


class _StubRubricRepo:
    def __init__(self, rubric_revision_id: str) -> None:
        self.rubric_revision_id = rubric_revision_id

    def get_revision_by_id(self, conn, tenant_id, rev_id):
        return {"id": self.rubric_revision_id, "rubric_key": "seap_vi_it_presentation_exp_v1"}

    def get_active_revision(self, conn, tenant_id, key, version):
        return {"id": self.rubric_revision_id, "content_hash": "a" * 64}

    def list_criteria(self, conn, tenant_id, rev_id):
        return []

    def list_levels(self, conn, tenant_id, rev_id):
        return []

    def list_observable_rules(self, conn, tenant_id, rev_id):
        return []


class _StubReviewRepo:
    def list_decisions_for_submission(self, conn, tenant_id, submission_id):
        return []

    def list_feedback_events_for_submission(self, conn, tenant_id, submission_id):
        return []

    def list_feedback_annotations(self, conn, tenant_id, submission_id):
        return []


class _StubReportRepo:
    def list_reports(self, conn, tenant_id, submission_id):
        return []


class _StubOutboxRepo:
    def enqueue(self, conn, tenant_id, event_type, aggregate_type, aggregate_id, payload):
        return {"id": str(uuid.uuid4())}


class _StubPipelineRepo:
    def __init__(self, run_id: str, submission_id: str, rubric_revision_id: str) -> None:
        self.run_id = run_id
        self.submission_id = submission_id
        self.rubric_revision_id = rubric_revision_id

    def get_run(self, conn, tenant_id, run_id):
        if str(run_id) != self.run_id:
            return None
        return {
            "id": self.run_id,
            "submission_id": self.submission_id,
            "rubric_revision_id": self.rubric_revision_id,
            "input_revision": 1,
        }

    def get_latest_run_for_submission(self, conn, tenant_id, submission_id):
        return {
            "id": self.run_id,
            "submission_id": submission_id,
            "rubric_revision_id": self.rubric_revision_id,
            "input_revision": 1,
        }

    def list_stages_for_run(self, conn, tenant_id, run_id):
        return []

    def create_run(self, conn, tenant_id, submission_id, rubric_revision_id, config_hash):
        return {"id": self.run_id}


class _StubSubmissionRepo:
    def __init__(
        self,
        submission_id: str,
        asset_duration_ms: int | None = 5000,
        upload_session: dict | None = None,
    ) -> None:
        self.submission_id = submission_id
        self.asset_duration_ms = asset_duration_ms
        self.upload_session = upload_session
        self.inserted_assets: list[dict] = []

    def get_submission(self, conn, tenant_id, submission_id):
        return {"id": submission_id, "status": "READY_FOR_REVIEW"}

    def get_audio_asset(self, conn, tenant_id, submission_id, object_version=None):
        if self.asset_duration_ms is None:
            return {"id": str(uuid.uuid4()), "duration_ms": None}
        return {"id": str(uuid.uuid4()), "duration_ms": self.asset_duration_ms}

    def get_upload_session(self, conn, tenant_id, upload_session_id):
        return self.upload_session

    def mark_upload_session_status(self, conn, tenant_id, upload_session_id, status):
        return {"id": upload_session_id, "status": status}

    def insert_audio_asset(
        self, conn, tenant_id, submission_id, uri, version, digest, size, duration
    ):
        row = {
            "id": str(uuid.uuid4()),
            "submission_id": submission_id,
            "object_key": uri,
            "byte_size": size,
            "duration_ms": duration,
        }
        self.inserted_assets.append(row)
        return row

    def update_status(self, conn, tenant_id, submission_id, status, expected_current_status=None):
        return {"id": submission_id, "status": status}


class _StubEvidenceRepo:
    def __init__(self) -> None:
        self.inserted: list[dict] = []

    def list_evidence_for_run(self, conn, tenant_id, run_id, criterion_id=None):
        return []

    def list_proposals_for_run(self, conn, tenant_id, run_id, latest_only=True):
        return []

    def insert_evidence(
        self,
        conn,
        tenant_id,
        run_id,
        criterion_id,
        rubric_revision_id,
        *,
        source_revision=1,
        word_ids=(),
        audio_start_ms=None,
        audio_end_ms=None,
        method_revision="v1",
        status="VALID",
        evidence_type="SPAN_DIRECT",
        coverage_scope=None,
        evidence_id=None,
    ):
        row = {
            "id": evidence_id or str(uuid.uuid4()),
            "run_id": str(run_id),
            "criterion_id": str(criterion_id),
            "rubric_revision_id": str(rubric_revision_id),
            "source_revision": source_revision,
            "word_ids": list(word_ids),
            "audio_start_ms": audio_start_ms,
            "audio_end_ms": audio_end_ms,
            "method_revision": method_revision,
            "status": status,
            "evidence_type": evidence_type,
            "coverage_scope": coverage_scope,
        }
        self.inserted.append(row)
        return row


def _build_stub_container(
    tmp_dir: Path,
    *,
    groq_api_key: str | None = None,
    asr_provider=None,
    asset_duration_ms: int | None = 5000,
    upload_session: dict | None = None,
):
    tenant_id = str(uuid.uuid4())
    submission_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    rubric_revision_id = str(uuid.uuid4())
    settings = SeapSettings(
        env="development",
        storage_root=tmp_dir,
        enable_dev_auth=True,
        groq_api_key=groq_api_key,
        inline_pipeline_execution=False,
        _env_file=None,
    )
    container = ServiceContainer(settings=settings, mode="api", asr_provider=asr_provider)
    container.db = _FakeDb()
    container.auth_service = _AllowAllAuthService()
    container.inbox_repo = _StubInboxRepo()
    container.rubric_repo = _StubRubricRepo(rubric_revision_id)
    container.review_repo = _StubReviewRepo()
    container.report_repo = _StubReportRepo()
    container.outbox_repo = _StubOutboxRepo()
    container.pipeline_repo = _StubPipelineRepo(run_id, submission_id, rubric_revision_id)
    container.submission_repo = _StubSubmissionRepo(
        submission_id, asset_duration_ms=asset_duration_ms, upload_session=upload_session
    )
    container.evidence_repo = _StubEvidenceRepo()
    container.storage = LocalS3Store(tmp_dir)
    return container, tenant_id, submission_id, run_id, rubric_revision_id


def _issue_bearer(client: TestClient, tenant_id: str, role: str = "INSTRUCTOR") -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/dev-token",
        json={"subject": f"{role.lower()}-1", "role": role, "tenant_id": tenant_id},
    )
    if resp.status_code != 200:
        raise AssertionError(f"Failed to issue dev token: {resp.status_code} {resp.text}")
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


class AsrModeHardeningTests(unittest.TestCase):
    def setUp(self):
        self._saved_groq = os.environ.pop("SEAP_GROQ_API_KEY", None)

    def tearDown(self):
        if self._saved_groq is None:
            os.environ.pop("SEAP_GROQ_API_KEY", None)
        else:
            os.environ["SEAP_GROQ_API_KEY"] = self._saved_groq

    def test_asr_mode_across_providers_and_secret_safety(self):
        secret = "gsk_super_secret_test_value_987654321"

        unconfigured = ServiceContainer(
            settings=SeapSettings(groq_api_key=None, _env_file=None),
            mode="api",
            asr_provider=None,
        )
        self.assertEqual(unconfigured.asr_mode, "unconfigured")

        blank_key = ServiceContainer(
            settings=SeapSettings(groq_api_key="   ", _env_file=None),
            mode="api",
            asr_provider=None,
        )
        self.assertEqual(blank_key.asr_mode, "unconfigured")

        configured = ServiceContainer(
            settings=SeapSettings(groq_api_key=secret, _env_file=None),
            mode="api",
            asr_provider=None,
        )
        self.assertEqual(configured.asr_mode, "live")
        self.assertNotIn(secret, configured.asr_mode)

        fixture = ServiceContainer(
            settings=SeapSettings(groq_api_key=secret, _env_file=None),
            mode="api",
            asr_provider=DevFixtureASRProvider(),
        )
        self.assertEqual(DevFixtureASRProvider.asr_mode, "dev-fixture")
        self.assertEqual(fixture.asr_mode, "dev-fixture")

        class CustomSimProvider:
            is_simulation = True

            def transcribe(self, audio_bytes, filename="audio.wav", language="vi"):
                return {}

        class CustomLiveProvider:
            is_simulation = False

            def transcribe(self, audio_bytes, filename="audio.wav", language="vi"):
                return {}

        self.assertEqual(
            ServiceContainer(
                settings=SeapSettings(_env_file=None),
                mode="api",
                asr_provider=CustomSimProvider(),
            ).asr_mode,
            "dev-fixture",
        )
        self.assertEqual(
            ServiceContainer(
                settings=SeapSettings(_env_file=None),
                mode="api",
                asr_provider=CustomLiveProvider(),
            ).asr_mode,
            "live",
        )
        self.assertEqual(
            ServiceContainer(
                settings=SeapSettings(_env_file=None),
                mode="api",
                asr_provider=GroqAdapter(api_key="", offline_mode=True, fixture_responses={}),
            ).asr_mode,
            "dev-fixture",
        )
        self.assertEqual(
            ServiceContainer(
                settings=SeapSettings(_env_file=None),
                mode="api",
                asr_provider=GroqAdapter(api_key=secret, offline_mode=False),
            ).asr_mode,
            "live",
        )

    def test_asr_mode_handles_lazy_callables_safely_without_raising(self):
        secret = "gsk_callable_secret_never_leak"

        def failing_factory():
            raise RuntimeError(f"boom {secret}")

        c_fail = ServiceContainer(
            settings=SeapSettings(groq_api_key=None, _env_file=None),
            mode="api",
            asr_provider=failing_factory,
        )
        self.assertEqual(c_fail.asr_mode, "unconfigured")

        c_sim_lazy = ServiceContainer(
            settings=SeapSettings(_env_file=None),
            mode="api",
            asr_provider=lambda: DevFixtureASRProvider(),
        )
        self.assertEqual(c_sim_lazy.asr_mode, "dev-fixture")

        c_none_lazy = ServiceContainer(
            settings=SeapSettings(groq_api_key=None, _env_file=None),
            mode="api",
            asr_provider=lambda: None,
        )
        self.assertEqual(c_none_lazy.asr_mode, "unconfigured")

    def test_workspace_endpoint_emits_asr_mode_and_never_leaks_secret(self):
        secret = "gsk_workspace_secret_must_never_leak"
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            for label, groq_key, provider, transcript_obj, expected_mode in (
                ("dev-fixture", None, DevFixtureASRProvider(), None, "dev-fixture"),
                ("configured-live", secret, None, None, "live"),
                ("unconfigured", None, None, None, "unconfigured"),
                ("transcript-override", secret, None, {"text": "hi", "asr_mode": "dev-fixture"}, "dev-fixture"),
            ):
                with self.subTest(case=label):
                    container, tenant_id, sid, run_id, _ = _build_stub_container(
                        tmp, groq_api_key=groq_key, asr_provider=provider
                    )
                    if transcript_obj is not None:
                        uri = f"store://transcripts/{tenant_id}/{sid}/{run_id}/v1.json"
                        container.storage.put_bytes(uri, json.dumps(transcript_obj).encode("utf-8"))
                    with TestClient(create_app(container=container)) as client:
                        headers = _issue_bearer(client, tenant_id, "INSTRUCTOR")
                        resp = client.get(f"/api/v1/submissions/{sid}/workspace", headers=headers)
                        self.assertEqual(resp.status_code, 200, resp.text)
                        self.assertEqual(resp.json().get("asr_mode"), expected_mode)
                        self.assertNotIn(secret, resp.text)


class EvidenceValidationHardeningTests(unittest.TestCase):
    def test_schema_rejects_missing_null_empty_and_invalid_criterion_id(self):
        bad_payloads = [
            {"evidence_type": "SPAN_DIRECT", "start_ms": 0, "end_ms": 500},
            {"evidence_type": "SPAN_DIRECT", "criterion_id": None, "start_ms": 0, "end_ms": 500},
            {"evidence_type": "SPAN_DIRECT", "criterion_id": "", "start_ms": 0, "end_ms": 500},
            {"evidence_type": "SPAN_DIRECT", "criterion_id": "None", "start_ms": 0, "end_ms": 500},
            {"evidence_type": "SPAN_DIRECT", "criterion_id": "bad", "start_ms": 0, "end_ms": 500},
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    CreateEvidenceRequest(**payload)

        valid_id = str(uuid.uuid4())
        req = CreateEvidenceRequest(
            evidence_type="SPAN_DIRECT",
            criterion_id=valid_id,
            start_ms=0,
            end_ms=500,
        )
        self.assertEqual(str(req.criterion_id), valid_id)

    def test_post_evidence_rejects_invalid_criterion_id_422_and_accepts_valid_uuid(self):
        with tempfile.TemporaryDirectory() as td:
            container, tenant_id, _, run_id, _ = _build_stub_container(
                Path(td), asset_duration_ms=5000
            )
            with TestClient(create_app(container=container)) as client:
                headers = _issue_bearer(client, tenant_id, "INSTRUCTOR")
                for bad_body in (
                    {"evidence_type": "SPAN_DIRECT", "start_ms": 0, "end_ms": 500},
                    {"evidence_type": "SPAN_DIRECT", "criterion_id": None, "start_ms": 0, "end_ms": 500},
                    {"evidence_type": "SPAN_DIRECT", "criterion_id": "", "start_ms": 0, "end_ms": 500},
                    {"evidence_type": "SPAN_DIRECT", "criterion_id": "None", "start_ms": 0, "end_ms": 500},
                    {"evidence_type": "SPAN_DIRECT", "criterion_id": "bad", "start_ms": 0, "end_ms": 500},
                ):
                    with self.subTest(body=bad_body):
                        resp = client.post(
                            f"/api/v1/runs/{run_id}/evidence",
                            json=bad_body,
                            headers=headers,
                        )
                        self.assertEqual(resp.status_code, 422, resp.text)

                valid_criterion_id = str(uuid.uuid4())
                ok = client.post(
                    f"/api/v1/runs/{run_id}/evidence",
                    json={
                        "evidence_type": "SPAN_DIRECT",
                        "criterion_id": valid_criterion_id,
                        "start_ms": 100,
                        "end_ms": 800,
                        "source_revision": 1,
                    },
                    headers=headers,
                )
                self.assertEqual(ok.status_code, 201, ok.text)
                self.assertEqual(ok.json()["criterion_id"], valid_criterion_id)

    def test_create_evidence_direct_none_criterion_id_raises_invariant_error(self):
        with tempfile.TemporaryDirectory() as td:
            container, tenant_id, _, run_id, _ = _build_stub_container(Path(td))
            principal = SimpleNamespace(tenant_id=tenant_id, role="INSTRUCTOR")
            req = SimpleNamespace(
                evidence_type="SPAN_DIRECT",
                criterion_id=None,
                source_revision=1,
                word_ids=[],
                start_ms=0,
                end_ms=500,
                coverage_scope=None,
            )
            with self.assertRaises(InvariantViolationError) as ctx:
                create_evidence(run_id=run_id, req=req, c=container, p=principal)
            self.assertEqual(ctx.exception.invariant_name, "INVALID_CRITERION_ID")

    def test_evidence_unknown_or_zero_duration_ms_bounds_guard(self):
        for bad_duration in (0, None, -10):
            with self.subTest(duration_ms=bad_duration):
                with tempfile.TemporaryDirectory() as td:
                    container, tenant_id, _, run_id, _ = _build_stub_container(
                        Path(td), asset_duration_ms=bad_duration
                    )
                    principal = SimpleNamespace(tenant_id=tenant_id, role="INSTRUCTOR")
                    req = CreateEvidenceRequest(
                        evidence_type="SPAN_DIRECT",
                        criterion_id=uuid.uuid4(),
                        start_ms=0,
                        end_ms=500,
                        source_revision=1,
                    )
                    with self.assertRaises(InvariantViolationError) as ctx:
                        create_evidence(run_id=run_id, req=req, c=container, p=principal)
                    self.assertEqual(ctx.exception.invariant_name, "AUDIO_DURATION_UNKNOWN")

                    with TestClient(create_app(container=container)) as client:
                        headers = _issue_bearer(client, tenant_id, "INSTRUCTOR")
                        resp = client.post(
                            f"/api/v1/runs/{run_id}/evidence",
                            json={
                                "evidence_type": "SPAN_DIRECT",
                                "criterion_id": str(uuid.uuid4()),
                                "start_ms": 0,
                                "end_ms": 500,
                                "source_revision": 1,
                            },
                            headers=headers,
                        )
                        self.assertEqual(resp.status_code, 422, resp.text)


class AudioDurationMeasurementTests(unittest.TestCase):
    def test_measure_audio_duration_ms_wav_ogg_mp3_m4a_webm_and_corrupt(self):
        wav_2500 = _make_pcm_wav(2.5)
        self.assertEqual(measure_audio_duration_ms(wav_2500), 2500)

        ogg_bytes = _make_soundfile_audio(2.0, "OGG", "VORBIS")
        ogg_ms = measure_audio_duration_ms(ogg_bytes)
        self.assertIsNotNone(ogg_ms)
        self.assertGreaterEqual(ogg_ms, 1950)
        self.assertLessEqual(ogg_ms, 2050)
        self.assertNotEqual(ogg_ms, 1000)

        mp3_bytes = _make_soundfile_audio(2.0, "MP3")
        mp3_ms = measure_audio_duration_ms(mp3_bytes)
        self.assertIsNotNone(mp3_ms)
        self.assertGreaterEqual(mp3_ms, 1900)
        self.assertLessEqual(mp3_ms, 2100)
        self.assertNotEqual(mp3_ms, 1000)

        m4a_bytes = _make_ffmpeg_audio(2.0, "m4a", ["-c:a", "aac"])
        m4a_ms = measure_audio_duration_ms(m4a_bytes)
        self.assertIsNotNone(m4a_ms)
        self.assertGreaterEqual(m4a_ms, 1900)
        self.assertLessEqual(m4a_ms, 2150)
        self.assertNotEqual(m4a_ms, 1000)

        webm_bytes = _make_ffmpeg_audio(2.0, "webm", ["-c:a", "libopus"])
        webm_ms = measure_audio_duration_ms(webm_bytes)
        self.assertIsNotNone(webm_ms)
        self.assertGreaterEqual(webm_ms, 1900)
        self.assertLessEqual(webm_ms, 2100)
        self.assertNotEqual(webm_ms, 1000)

        for corrupt in (b"not-a-wave-file", b"", b"RIFF\x00\x00\x00\x00WAVEbroken"):
            with self.subTest(corrupt=corrupt):
                self.assertIsNone(measure_audio_duration_ms(corrupt))

    def test_complete_submission_persists_measured_duration_or_zero_never_1000(self):
        for label, audio_bytes, expected_min, expected_max in (
            ("corrupt", b"not-a-wave-file", 0, 0),
            ("ogg-2s", _make_soundfile_audio(2.0, "OGG", "VORBIS"), 1950, 2050),
        ):
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as td:
                    tmp = Path(td)
                    sid = str(uuid.uuid4())
                    session_id = str(uuid.uuid4())
                    tenant_id = str(uuid.uuid4())
                    uri = f"store://audio/{tenant_id}/{sid}/{session_id}.wav"
                    store = LocalS3Store(tmp)
                    store.put_bytes(uri, audio_bytes)

                    container, _, _, _, _ = _build_stub_container(
                        tmp,
                        upload_session={
                            "id": session_id,
                            "submission_id": sid,
                            "status": "INITIATED",
                            "object_key": uri,
                            "expected_bytes": len(audio_bytes),
                        },
                    )
                    container.submission_repo.submission_id = sid
                    container.pipeline_repo.submission_id = sid

                    with TestClient(create_app(container=container)) as client:
                        headers = _issue_bearer(client, tenant_id, "STUDENT")
                        resp = client.post(
                            f"/api/v1/submissions/{sid}/complete",
                            json={"upload_session_id": session_id, "consent_granted": True},
                            headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
                        )
                        self.assertEqual(resp.status_code, 202, resp.text)
                        assets = container.submission_repo.inserted_assets
                        self.assertEqual(len(assets), 1)
                        duration_ms = assets[0]["duration_ms"]
                        self.assertGreaterEqual(duration_ms, expected_min)
                        self.assertLessEqual(duration_ms, expected_max)
                        self.assertNotEqual(duration_ms, 1000)


class FaviconRouteTests(unittest.TestCase):
    def test_favicon_returns_200_or_204_never_404(self):
        with TestClient(create_app()) as client:
            resp = client.get("/favicon.ico", follow_redirects=False)
            self.assertIn(resp.status_code, (200, 204))
            self.assertNotEqual(resp.status_code, 404)

        with tempfile.TemporaryDirectory() as td:
            empty_static = Path(td)
            with patch.object(app_module, "STATIC_DIR", empty_static):
                with TestClient(create_app()) as client:
                    missing_resp = client.get("/favicon.ico", follow_redirects=False)
                    self.assertEqual(missing_resp.status_code, 204)

            icon_file = empty_static / "favicon.svg"
            icon_file.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
            with patch.object(app_module, "STATIC_DIR", empty_static):
                with TestClient(create_app()) as client:
                    svg_resp = client.get("/favicon.ico", follow_redirects=False)
                    self.assertEqual(svg_resp.status_code, 200)
                    self.assertIn("image/svg+xml", svg_resp.headers.get("content-type", ""))


if __name__ == "__main__":
    unittest.main()
