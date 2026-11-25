"""Development-only seed data and deterministic pipeline fixture helpers."""

from __future__ import annotations

import hashlib
import re
import sys
import wave
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4


SAFE_DEV_DATABASES = {"seap_test", "seap_test_db", "test_seap", "seap_dev", "seap"}
_SEARCH_PATH_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEV_TENANT_ID = "11111111-1111-4111-8111-111111111111"
DEV_INSTRUCTOR_ID = "22222222-2222-4222-8222-222222222222"
DEV_STUDENT_ID = "33333333-3333-4333-8333-333333333333"
DEV_ADMIN_ID = "44444444-4444-4444-8444-444444444444"


def build_vietnamese_presentation_wav(duration_sec: float = 45.0) -> bytes:
    """Build deterministic 16 kHz mono 16-bit PCM WAV with a 3-second pause at 20-23s."""
    import io
    import math
    import struct

    if not math.isfinite(duration_sec) or duration_sec < 23.0:
        raise ValueError("duration_sec must be finite and >= 23.0 seconds")
    sample_rate = 16000
    total = int(sample_rate * duration_sec)
    frames = bytearray()
    for index in range(total):
        t = index / sample_rate
        if 20.0 <= t < 23.0 or (t % 2.8) >= 2.35:
            sample = int(80 * math.sin(2 * math.pi * 90 * t))
        else:
            env = 0.25 + 0.12 * math.sin(2 * math.pi * 3.1 * t)
            sample = int(9000 * env * (math.sin(2 * math.pi * 165 * t) + 0.35 * math.sin(2 * math.pi * 330 * t)))
        frames.extend(struct.pack("<h", max(-32767, min(32767, sample))))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(bytes(frames))
    return buffer.getvalue()


class DevFixtureASRProvider:
    """Predictable Vietnamese fixture transcript; no network or external ASR."""

    asr_mode = "dev-fixture"

    def transcribe(self, audio_bytes, filename="audio.wav", language="vi"):
        words = [
            ("Xin", 0.2, 0.48), ("chào", 0.48, 0.78), ("thầy", 0.78, 1.05),
            ("cô", 1.05, 1.30), ("hôm", 1.30, 1.52), ("nay", 1.52, 1.75),
            ("em", 1.75, 1.92), ("xin", 1.92, 2.12), ("trình", 2.12, 2.38),
            ("bày", 2.38, 2.68), ("về", 2.68, 2.88), ("kiến", 2.88, 3.12),
            ("trúc", 3.12, 3.38), ("microservices", 3.38, 4.15),
            ("ừm", 4.5, 4.8), ("thứ", 5.0, 5.22), ("nhất", 5.22, 5.52),
            ("hệ", 5.65, 5.85), ("thống", 5.85, 6.18), ("chia", 6.18, 6.48),
            ("ứng", 6.48, 6.68), ("dụng", 6.68, 6.98), ("thành", 6.98, 7.28),
            ("các", 7.28, 7.48), ("dịch", 7.48, 7.72), ("vụ", 7.72, 7.98),
            ("độc", 7.98, 8.22), ("lập", 8.22, 8.48), ("và", 8.48, 8.65),
            ("giao", 8.65, 8.9), ("tiếp", 8.9, 9.18), ("qua", 9.18, 9.4),
            ("API", 9.4, 9.85), ("tiếp", 10.1, 10.32), ("theo", 10.32, 10.62),
            ("PostgreSQL", 10.8, 11.5), ("lưu", 11.5, 11.72), ("trữ", 11.72, 11.98),
            ("dữ", 11.98, 12.18), ("liệu", 12.18, 12.48), ("quan", 12.48, 12.7),
            ("hệ", 12.7, 12.9), ("Docker", 13.1, 13.65), ("giúp", 13.65, 13.9),
            ("đóng", 13.9, 14.18), ("gói", 14.18, 14.4), ("và", 14.4, 14.55),
            ("triển", 14.55, 14.82), ("khai", 14.82, 15.12), ("ngoài", 15.4, 15.7),
            ("ra", 15.7, 15.9), ("chúng", 16.0, 16.22), ("em", 16.22, 16.4),
            ("áp", 16.4, 16.58), ("dụng", 16.58, 16.85), ("RLS", 16.9, 17.35),
            ("để", 17.35, 17.5), ("cô", 17.5, 17.7), ("lập", 17.7, 17.95),
            ("dữ", 17.95, 18.12), ("liệu", 18.12, 18.4), ("theo", 18.4, 18.65),
            ("tenant", 18.65, 19.15), ("và", 23.2, 23.38), ("dùng", 23.38, 23.68),
            ("outbox", 23.68, 24.2), ("để", 24.2, 24.38), ("đảm", 24.38, 24.62),
            ("bảo", 24.62, 24.88), ("sự", 24.88, 25.05), ("kiện", 25.05, 25.32),
            ("được", 25.32, 25.58), ("xử", 25.58, 25.78), ("lý", 25.78, 25.98),
            ("tin", 25.98, 26.18), ("cậy", 26.18, 26.48), ("tóm", 27.0, 27.25),
            ("lại", 27.25, 27.52), ("kiến", 27.6, 27.85), ("trúc", 27.85, 28.1),
            ("này", 28.1, 28.32), ("tăng", 28.32, 28.58), ("khả", 28.58, 28.78),
            ("năng", 28.78, 29.05), ("mở", 29.05, 29.28), ("rộng", 29.28, 29.62),
            ("và", 29.62, 29.78), ("bảo", 29.78, 30.02), ("trì", 30.02, 30.3),
            ("cảm", 30.5, 30.75), ("ơn", 30.75, 30.98), ("thầy", 30.98, 31.25),
            ("cô", 31.25, 31.55),
        ]
        segments = []
        for idx, (start, end) in enumerate(((0.0, 4.5), (4.5, 20.0), (23.0, 32.0))):
            subset = [(w, s, e) for w, s, e in words if s >= start and e <= end]
            if subset:
                segments.append({
                    "id": idx,
                    "start": subset[0][1],
                    "end": subset[-1][2],
                    "text": " ".join(w for w, _, _ in subset),
                })
        return {
            "text": " ".join(w for w, _, _ in words),
            "language": language or "vi",
            "segments": segments,
            "words": [{"word": w, "start": s, "end": e} for w, s, e in words],
        }


def _database_name(dsn: str) -> str:
    parsed = urlparse(dsn)
    if parsed.path and parsed.path != "/":
        return parsed.path.lstrip("/").split("/", 1)[0]
    match = re.search(r"(?:^|\s)dbname=([^\s]+)", dsn)
    return match.group(1) if match else ""


def _set_search_path(conn, search_path):
    if search_path:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{search_path}", public')


def seed_dev_environment(
    *, admin_dsn: str, app_dsn: str, search_path: str | None = None,
    storage_root: Path | None = None, jwt_issuer: str = "seap-dev-auth",
    seed_sample_submission: bool = False,
) -> dict:
    """Seed only allow-listed development databases; never run against production."""
    if _database_name(admin_dsn) not in SAFE_DEV_DATABASES or _database_name(app_dsn) not in SAFE_DEV_DATABASES:
        raise RuntimeError("Refusing to seed: both database names must be in SAFE_DEV_DATABASES")
    if search_path is not None and not _SEARCH_PATH_RE.fullmatch(search_path):
        raise ValueError("Unsafe PostgreSQL search_path")

    import psycopg2
    from seap.adapters.persistence.db import SyncConnectionProvider
    from seap.adapters.persistence.repositories.review_repo import ReviewRepository
    from seap.adapters.persistence.repositories.submission_repo import SubmissionRepository
    from seap.adapters.persistence.repositories.pipeline_repo import PipelineRepository
    from seap.adapters.storage.local_s3_store import LocalS3Store
    from seap.bootstrap.container import ServiceContainer
    from seap.bootstrap.settings import SeapSettings
    tools_dir = Path(__file__).resolve().parents[3] / "tools"
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    from seed_rubric_v1 import seed_rubric_v1

    with psycopg2.connect(admin_dsn) as admin_conn:
        _set_search_path(admin_conn, search_path)
        with admin_conn.cursor() as cur:
            cur.execute(
                """INSERT INTO tenants (id, name) VALUES (%s, %s)
                   ON CONFLICT DO NOTHING""",
                (DEV_TENANT_ID, "SEAP Development"),
            )
        admin_conn.commit()

    summary = {"tenant_id": DEV_TENANT_ID, "users": [], "rubric": None, "sample_submission": None}
    provider = SyncConnectionProvider(dsn=app_dsn, search_path=search_path)
    store_root = storage_root or Path("data/seap_store")
    with provider.tenant_session(DEV_TENANT_ID) as conn:
        rubric = seed_rubric_v1(conn, DEV_TENANT_ID)
        summary["rubric"] = rubric
        user_repo = ReviewRepository()
        users = [
            (DEV_INSTRUCTOR_ID, "instructor-demo", "instructor@seap.local", "INSTRUCTOR"),
            (DEV_STUDENT_ID, "S01", "s01@seap.local", "STUDENT"),
            (DEV_ADMIN_ID, "admin-demo", "admin@seap.local", "ADMIN"),
        ]
        for user_id, subject, email, role in users:
            user_repo.upsert_user_with_identity(
                conn, tenant_id=DEV_TENANT_ID, user_id=user_id,
                issuer=jwt_issuer, subject=subject, email=email, role=role,
            )
            summary["users"].append({"id": user_id, "subject": subject, "role": role})

    if seed_sample_submission:
        with provider.tenant_session(DEV_TENANT_ID) as conn:
            sub_repo = SubmissionRepository()
            pipe_repo = PipelineRepository()
            existing_rows = sub_repo.list_submissions(
                conn, DEV_TENANT_ID, student_id="S01",
                student_identity_issuer=jwt_issuer,
            )
            if existing_rows:
                existing_sub = existing_rows[0]
                latest_run = pipe_repo.get_latest_run_for_submission(
                    conn, DEV_TENANT_ID, str(existing_sub["id"]),
                )
                summary["sample_submission"] = {
                    "submission_id": str(existing_sub["id"]),
                    "run_id": str(latest_run["id"]) if latest_run else None,
                    "created": False,
                }
            else:
                sub = sub_repo.create_submission(
                    conn, DEV_TENANT_ID, "S01",
                    student_identity_issuer=jwt_issuer,
                )
                sid = str(sub["id"])
                wav_bytes = build_vietnamese_presentation_wav()
                store = LocalS3Store(store_root)
                stored = store.put_bytes(
                    f"store://audio/{DEV_TENANT_ID}/{sid}/sample_v1.wav",
                    wav_bytes,
                )
                sub_repo.insert_audio_asset(
                    conn, DEV_TENANT_ID, sid, stored.uri, "v1",
                    stored.sha256, stored.byte_size, 45000,
                )
                for status in ("VERIFYING", "VERIFIED", "PROCESSING"):
                    sub_repo.update_status(conn, DEV_TENANT_ID, sid, status)
                config_hash = hashlib.sha256(
                    str(rubric["rubric_revision_id"]).encode()
                ).hexdigest()
                run = pipe_repo.create_run(
                    conn, DEV_TENANT_ID, sid, rubric["rubric_revision_id"],
                    config_hash,
                )
                run_id = str(run["id"])
                sub_repo.assign_reviewer(
                    conn, DEV_TENANT_ID, sid, DEV_INSTRUCTOR_ID,
                )
                summary["sample_submission"] = {
                    "submission_id": sid, "run_id": run_id, "created": True,
                }

    if seed_sample_submission and summary["sample_submission"]["created"]:
        worker = ServiceContainer(
            settings=SeapSettings(
                database_url=app_dsn,
                pg_search_path=search_path,
                storage_root=store_root,
                enable_pronunciation_prototype=False,
            ),
            mode="worker",
            asr_provider=DevFixtureASRProvider(),
        )
        worker.pipeline_executor.execute_run(
            DEV_TENANT_ID, run_id, worker_id="dev-seed",
        )
    return summary
