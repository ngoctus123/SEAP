"""Submission lifecycle and upload HTTP endpoints."""
from __future__ import annotations

import hashlib
import io
import json
import wave
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from seap.adapters.http.dependencies import get_container, get_current_principal, require_idempotency_key, get_trace_id
from seap.adapters.http.schemas import CreateSubmissionRequest, UploadInitRequest, CompleteSubmissionRequest, AssignReviewerRequest
from seap.adapters.storage.local_s3_store import StorageNotFoundError
from seap.auth.resource_authorizer import ResourceAction
from seap.domain.exceptions import InvariantViolationError

router = APIRouter(prefix="/api/v1/submissions", tags=["submissions"])
_ALLOWED_AUDIO = {"audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp4", "audio/ogg", "audio/webm", "application/octet-stream"}


def _role(p):
    value = getattr(p, "role", "")
    return str(getattr(value, "value", value)).upper()


def _repo(c, *names):
    for name in names:
        value = getattr(c, name, None)
        if value is not None:
            return value
    raise RuntimeError(f"Repository not configured: {names}")


def _value(row, key, default=None):
    return row.get(key, default) if isinstance(row, dict) else getattr(row, key, default)


def _authorize(c, conn, p, sid, action):
    return c.auth_service.authorize_submission_access(conn, p, sid, action)


def _json(value):
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    return value


def measure_audio_duration_ms(raw_bytes: bytes) -> Optional[int]:
    """Measure verified audio duration in milliseconds; return None when undecodable."""
    if not raw_bytes:
        return None
    try:
        with wave.open(io.BytesIO(raw_bytes), "rb") as wav:
            nframes = wav.getnframes()
            sr = wav.getframerate()
            if nframes > 0 and sr > 0:
                duration_ms = int(round(nframes * 1000 / sr))
                if duration_ms > 0:
                    return duration_ms
    except (wave.Error, EOFError, ZeroDivisionError, ValueError):
        pass

    try:
        import soundfile

        info = soundfile.info(io.BytesIO(raw_bytes))
        if getattr(info, "frames", 0) > 0 and getattr(info, "samplerate", 0) > 0:
            duration_ms = int(round(info.frames * 1000 / info.samplerate))
            if duration_ms > 0:
                return duration_ms
    except Exception:
        pass

    try:
        from seap.audio.canonicalize import canonicalize_audio

        canon = canonicalize_audio(raw_bytes)
        if canon.success and canon.duration_sec > 0:
            duration_ms = int(round(canon.duration_sec * 1000))
            if duration_ms > 0:
                return duration_ms
    except Exception:
        pass

    return None


@router.post("", status_code=201)
def create_submission(req: CreateSubmissionRequest, c=Depends(get_container), p=Depends(get_current_principal)):
    if _role(p) not in {"STUDENT", "ADMIN"}:
        from fastapi import HTTPException
        raise HTTPException(403, "Only students and administrators may create submissions")
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        repo = _repo(c, "submission_repo", "submissions")
        row = repo.create_submission(conn, p.tenant_id, p.subject, getattr(p, "issuer", "local_sis"))
        out = _json(row)
        out["submission_id"] = str(_value(row, "id"))
        return out


@router.get("")
def list_submissions(status: str | None = None, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                     c=Depends(get_container), p=Depends(get_current_principal)):
    role = _role(p)
    kwargs = {}
    if role == "STUDENT":
        kwargs.update(student_id=p.subject, student_identity_issuer=p.issuer)
    elif role not in {"INSTRUCTOR", "ADMIN"}:
        from fastapi import HTTPException
        raise HTTPException(403, "Forbidden")
    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        if role == "INSTRUCTOR":
            resolved = c.identity_resolver.resolve(conn, p)
            kwargs["reviewer_user_id"] = resolved.internal_user_id
        rows = _repo(c, "submission_repo", "submissions").list_submissions(conn, p.tenant_id, status=status, limit=limit, offset=offset, **kwargs)
        return {"items": [_json(x) for x in rows], "limit": limit, "offset": offset}


@router.get("/{submission_id}")
def get_submission(submission_id: str, c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        _authorize(c, conn, p, submission_id, ResourceAction.READ)
        row = _repo(c, "submission_repo", "submissions").get_submission(conn, p.tenant_id, submission_id)
        if row is None:
            from fastapi import HTTPException
            raise HTTPException(404, "Submission not found")
        out = _json(row)
        out["submission_id"] = str(_value(row, "id"))
        return out


@router.get("/{submission_id}/workspace")
def get_workspace(submission_id: str, c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        _authorize(c, conn, p, submission_id, ResourceAction.READ)
        sr = _repo(c, "submission_repo", "submissions")
        submission = sr.get_submission(conn, p.tenant_id, submission_id)
        if submission is None:
            from fastapi import HTTPException
            raise HTTPException(404, "Submission not found")
        run = c.pipeline_repo.get_latest_run_for_submission(conn, p.tenant_id, submission_id)
        stages = c.pipeline_repo.list_stages_for_run(conn, p.tenant_id, run["id"]) if run else []
        audio = sr.get_audio_asset(conn, p.tenant_id, submission_id)
        transcript = None
        if run:
            transcript_uri = f"store://transcripts/{p.tenant_id}/{submission_id}/{run['id']}/v{run['input_revision']}.json"
            try:
                transcript = json.loads(c.storage.get_bytes(transcript_uri).decode("utf-8"))
            except StorageNotFoundError:
                transcript = None
        rubric_rev_id = run["rubric_revision_id"] if run else None
        rubric_revision = c.rubric_repo.get_revision_by_id(conn, p.tenant_id, rubric_rev_id) if rubric_rev_id else None
        if rubric_rev_id is None:
            rubric_revision = c.rubric_repo.get_active_revision(conn, p.tenant_id, c.settings.default_rubric_key, c.settings.default_rubric_revision)
            rubric_rev_id = _value(rubric_revision, "id") if rubric_revision else None
        criteria = c.rubric_repo.list_criteria(conn, p.tenant_id, rubric_rev_id) if rubric_rev_id else []
        levels = c.rubric_repo.list_levels(conn, p.tenant_id, rubric_rev_id) if rubric_rev_id else []
        observable_rules = c.rubric_repo.list_observable_rules(conn, p.tenant_id, rubric_rev_id) if rubric_rev_id else []
        evidences = c.evidence_repo.list_evidence_for_run(conn, p.tenant_id, run["id"]) if run else []
        proposals = c.evidence_repo.list_proposals_for_run(conn, p.tenant_id, run["id"], latest_only=True) if run else []
        decisions = c.review_repo.list_decisions_for_submission(conn, p.tenant_id, submission_id)
        feedback_events = c.review_repo.list_feedback_events_for_submission(conn, p.tenant_id, submission_id)
        feedback_annotations = c.review_repo.list_feedback_annotations(conn, p.tenant_id, submission_id)
        reports = c.report_repo.list_reports(conn, p.tenant_id, submission_id)
        return {"submission": _json(submission), "audio_asset": _json(audio), "latest_run": _json(run),
                "stages": [_json(x) for x in stages], "transcript": _json(transcript),
                "rubric_revision": _json(rubric_revision), "criteria": _json(criteria),
                "levels": _json(levels), "observable_rules": _json(observable_rules),
                "evidences": _json(evidences), "proposals": _json(proposals),
                "decisions": _json(decisions), "feedback_events": _json(feedback_events),
                "feedback_annotations": _json(feedback_annotations), "reports": _json(reports),
                "pronunciation_enabled": bool(c.settings.enable_pronunciation_prototype),
                "asr_mode": (transcript.get("asr_mode") if isinstance(transcript, dict) and transcript.get("asr_mode") else c.asr_mode)}


@router.post("/{submission_id}/upload", status_code=201)
def initiate_upload(submission_id: str, req: UploadInitRequest, idempotency_key: str = Depends(require_idempotency_key),
                    c=Depends(get_container), p=Depends(get_current_principal)):
    if req.content_type.lower() not in _ALLOWED_AUDIO or req.size_bytes > c.settings.max_upload_bytes:
        raise InvariantViolationError("INVALID_UPLOAD", "Unsupported audio MIME type or upload exceeds size limit")
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        _authorize(c, conn, p, submission_id, ResourceAction.UPLOAD)
        inbox = _repo(c, "inbox_repo", "inbox")
        fp = inbox.compute_request_fingerprint("POST", f"/submissions/{submission_id}/upload", req.model_dump() if hasattr(req, "model_dump") else req.dict())
        state, record = inbox.begin_http_idempotency(conn, p.tenant_id, f"{p.issuer}:{p.subject}", "upload-init", idempotency_key, fp)
        if state == "REPLAY":
            return JSONResponse(record["body"], status_code=record["status_code"])
        session_id = str(__import__("uuid").uuid4())
        object_key = f"store://audio/{p.tenant_id}/{submission_id}/{session_id}.wav"
        expires = datetime.now(timezone.utc) + timedelta(hours=1)
        row = _repo(c, "submission_repo", "submissions").create_upload_session(conn, p.tenant_id, submission_id, object_key, req.size_bytes, expires, session_id=session_id)
        body = {"upload_session_id": str(_value(row, "id", session_id)), "submission_id": submission_id,
                "upload_target": f"/api/v1/submissions/{submission_id}/upload/{session_id}",
                "object_key": object_key, "expires_at": expires.isoformat(), "status": "INITIATED"}
        inbox.finish_http_idempotency(conn, p.tenant_id, "upload-init", record["idempotency_uuid"], fp, 201, body)
        return body


@router.put("/{submission_id}/upload/{upload_session_id}")
async def upload_bytes(submission_id: str, upload_session_id: str, request: Request,
                       c=Depends(get_container), p=Depends(get_current_principal)):
    raw = await request.body()
    def store():
        with c.db.tenant_session(p.tenant_id, commit=True) as conn:
            _authorize(c, conn, p, submission_id, ResourceAction.UPLOAD)
            repo = _repo(c, "submission_repo", "submissions")
            session = repo.get_upload_session(conn, p.tenant_id, upload_session_id)
            if not session or str(_value(session, "submission_id")) != str(submission_id) or _value(session, "status") != "INITIATED":
                from fastapi import HTTPException
                raise HTTPException(404, "Upload session not found or not writable")
            if not raw or len(raw) > c.settings.max_upload_bytes:
                raise InvariantViolationError("INVALID_UPLOAD_SIZE", "Upload body is empty or exceeds configured limit")
            stored = c.storage.put_bytes(_value(session, "object_key"), raw)
            return {"submission_id": submission_id, "upload_session_id": upload_session_id, "sha256": stored.sha256, "size_bytes": stored.byte_size}
    return await run_in_threadpool(store)


@router.post("/{submission_id}/complete", status_code=202)
def complete_submission(submission_id: str, req: CompleteSubmissionRequest,
                        background_tasks: BackgroundTasks,
                        idempotency_key: str = Depends(require_idempotency_key),
                        c=Depends(get_container), p=Depends(get_current_principal)):
    if not req.consent_granted:
        raise InvariantViolationError("CONSENT_REQUIRED", "Explicit consent is required before processing")
    run_id_str = None
    body = None
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        _authorize(c, conn, p, submission_id, ResourceAction.UPLOAD)
        inbox = _repo(c, "inbox_repo", "inbox")
        payload = req.model_dump() if hasattr(req, "model_dump") else req.dict()
        fp = inbox.compute_request_fingerprint("POST", f"/submissions/{submission_id}/complete", payload)
        state, record = inbox.begin_http_idempotency(conn, p.tenant_id, f"{p.issuer}:{p.subject}", "submission-complete", idempotency_key, fp)
        if state == "REPLAY":
            return JSONResponse(record["body"], status_code=record["status_code"])
        sr = _repo(c, "submission_repo", "submissions")
        session = sr.get_upload_session(conn, p.tenant_id, req.upload_session_id)
        if not session or str(_value(session, "submission_id")) != str(submission_id) or _value(session, "status") != "INITIATED":
            from fastapi import HTTPException
            raise HTTPException(404, "Upload session not found")
        uri = _value(session, "object_key")
        if not c.storage.exists(uri):
            raise InvariantViolationError("UPLOAD_MISSING", "Uploaded audio not found")
        digest, size = c.storage.stat_sha256(uri)
        if size != _value(session, "expected_bytes") or (req.sha256 and digest.lower() != req.sha256.lower()):
            raise InvariantViolationError("UPLOAD_INTEGRITY_FAILED", "Uploaded object size or SHA-256 does not match")
        measured_ms = measure_audio_duration_ms(c.storage.get_bytes(uri))
        duration = measured_ms if (measured_ms is not None and measured_ms > 0) else 0
        sr.mark_upload_session_status(conn, p.tenant_id, req.upload_session_id, "COMPLETED")
        asset = sr.insert_audio_asset(conn, p.tenant_id, submission_id, uri, "v1", digest, size, duration)
        sr.update_status(conn, p.tenant_id, submission_id, "VERIFYING", expected_current_status="UPLOADING")
        sr.update_status(conn, p.tenant_id, submission_id, "VERIFIED", expected_current_status="VERIFYING")
        sr.update_status(conn, p.tenant_id, submission_id, "PROCESSING", expected_current_status="VERIFIED")
        rubric = c.rubric_repo.get_active_revision(conn, p.tenant_id, c.settings.default_rubric_key, c.settings.default_rubric_revision)
        if rubric is None:
            raise InvariantViolationError("RUBRIC_NOT_FOUND", "No active rubric revision")
        config_hash = _value(rubric, "content_hash") or hashlib.sha256(str(_value(rubric, "id")).encode("utf-8")).hexdigest()
        run = c.pipeline_repo.create_run(conn, p.tenant_id, submission_id, _value(rubric, "id"), config_hash)
        run_id = _value(run, "id")
        run_id_str = str(run_id)
        outbox_row = _repo(c, "outbox_repo", "outbox").enqueue(conn, p.tenant_id, "submission.completed", "Submission", submission_id,
            {"submission_id": submission_id, "run_id": run_id_str, "audio_asset_id": str(_value(asset, "id")),
             "consent_granted": True, "consent_version": req.consent_version or "v1.0", "actor": p.subject})
        body = {"submission_id": submission_id, "job_id": str(_value(outbox_row, "id")), "run_id": run_id_str, "status": "PROCESSING", "completed_at": datetime.now(timezone.utc).isoformat()}
        inbox.finish_http_idempotency(conn, p.tenant_id, "submission-complete", record["idempotency_uuid"], fp, 202, body)
    if c.settings.inline_pipeline_execution and run_id_str:
        background_tasks.add_task(
            c.pipeline_executor.execute_run,
            p.tenant_id,
            run_id_str,
            worker_id="api-inline",
        )
    return body


@router.post("/{submission_id}/reopen")
def reopen_submission(submission_id: str, request: Request, c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        resolved = _authorize(c, conn, p, submission_id, ResourceAction.REVIEW)
        row = _repo(c, "submission_repo", "submissions").reopen_submission(conn, p.tenant_id, submission_id)
        c.review_repo.insert_audit_event_if_user_exists(conn, p.tenant_id, resolved.internal_user_id, submission_id, "SUBMISSION_REOPENED", 0, 1, get_trace_id(request))
        return _json(row)


@router.post("/{submission_id}/assign-reviewer", status_code=201)
def assign_reviewer(submission_id: str, req: AssignReviewerRequest, c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        _authorize(c, conn, p, submission_id, ResourceAction.MANAGE)
        reviewer_id = req.reviewer_user_id
        return _json(_repo(c, "submission_repo", "submissions").assign_reviewer(conn, p.tenant_id, submission_id, reviewer_id))
