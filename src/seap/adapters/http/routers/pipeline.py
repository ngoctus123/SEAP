"""Pipeline run and transcript revision endpoints."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from seap.adapters.http.dependencies import get_container, get_current_principal, require_idempotency_key, get_trace_id
from seap.adapters.http.schemas import StartRunRequest, TranscriptCorrectionRequest
from seap.auth.resource_authorizer import ResourceAction
from seap.domain.exceptions import InvariantViolationError

router = APIRouter(prefix="/api/v1", tags=["pipeline"])


def _role(p):
    value = getattr(p, "role", "")
    return str(getattr(value, "value", value)).upper()


def _repo(c, *names):
    for name in names:
        if getattr(c, name, None) is not None:
            return getattr(c, name)
    raise RuntimeError(f"Repository not configured: {names}")


def _v(row, key, default=None):
    return row.get(key, default) if isinstance(row, dict) else getattr(row, key, default)


def _authorize(c, conn, p, sid, action):
    return c.auth_service.authorize_submission_access(conn, p, sid, action)


def _json(value):
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    return value


@router.post("/submissions/{submission_id}/runs", status_code=202)
def start_run(submission_id: str, req: StartRunRequest, background_tasks: BackgroundTasks,
              key: str = Depends(require_idempotency_key),
              c=Depends(get_container), p=Depends(get_current_principal)):
    run_id_str = None
    result = None
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        _authorize(c, conn, p, submission_id, ResourceAction.UPLOAD if _role(p) == "STUDENT" else ResourceAction.REVIEW)
        inbox = _repo(c, "inbox_repo", "inbox")
        body_in = req.model_dump() if hasattr(req, "model_dump") else req.dict()
        fp = inbox.compute_request_fingerprint("POST", f"/submissions/{submission_id}/runs", body_in)
        state, record = inbox.begin_http_idempotency(conn, p.tenant_id, f"{p.issuer}:{p.subject}", "pipeline-run", key, fp)
        if state == "REPLAY":
            return JSONResponse(record["body"], status_code=record["status_code"])
        rubrics = _repo(c, "rubric_repo", "rubrics")
        rubric = (
            rubrics.get_revision_by_id(conn, p.tenant_id, req.rubric_revision_id)
            if req.rubric_revision_id
            else rubrics.get_active_revision(conn, p.tenant_id, c.settings.default_rubric_key, c.settings.default_rubric_revision)
        )
        if rubric is None:
            raise InvariantViolationError("RUBRIC_NOT_FOUND", "Rubric revision not found")
        revision_id = _v(rubric, "id")
        config_hash = _v(rubric, "content_hash") or hashlib.sha256((req.pipeline_version or str(revision_id)).encode("utf-8")).hexdigest()
        run = _repo(c, "pipeline_repo", "pipeline").create_run(
            conn, p.tenant_id, submission_id, revision_id, config_hash,
        )
        run_id = _v(run, "id")
        run_id_str = str(run_id)
        _repo(c, "outbox_repo", "outbox").enqueue(conn, p.tenant_id, "pipeline.run.requested", "PipelineRun", run_id,
            {"run_id": run_id_str, "submission_id": submission_id})
        result = {"run_id": run_id_str, "submission_id": submission_id, "status": _v(run, "status", "PROCESSING")}
        inbox.finish_http_idempotency(conn, p.tenant_id, "pipeline-run", record["idempotency_uuid"], fp, 202, result)
    if c.settings.inline_pipeline_execution and run_id_str:
        background_tasks.add_task(
            c.pipeline_executor.execute_run,
            p.tenant_id,
            run_id_str,
            worker_id="api-inline",
        )
    return result


@router.get("/runs/{run_id}")
def get_run(run_id: str, c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        repo = _repo(c, "pipeline_repo", "pipeline")
        run = repo.get_run(conn, p.tenant_id, run_id)
        if not run:
            raise HTTPException(404, "Pipeline run not found")
        _authorize(c, conn, p, _v(run, "submission_id"), ResourceAction.READ)
        return {
            "run": _json(run),
            "run_id": str(_v(run, "id")),
            "submission_id": str(_v(run, "submission_id")),
            "status": _v(run, "status"),
            "input_revision": int(_v(run, "input_revision", 1)),
            "rubric_revision_id": str(_v(run, "rubric_revision_id")),
            "stages": _json(repo.list_stages_for_run(conn, p.tenant_id, run_id)),
        }


@router.get("/runs/{run_id}/transcript")
def get_transcript(run_id: str, revision: int | None = Query(default=None, ge=1),
                   c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        run = _repo(c, "pipeline_repo", "pipeline").get_run(conn, p.tenant_id, run_id)
        if not run:
            raise HTTPException(404, "Pipeline run not found")
        _authorize(c, conn, p, _v(run, "submission_id"), ResourceAction.READ)
        tid, sid = str(p.tenant_id), str(_v(run, "submission_id"))
        rev = revision or int(_v(run, "input_revision", 1))
        uri = f"store://transcripts/{tid}/{sid}/{run_id}/v{rev}.json"
        try:
            data = c.storage.get_bytes(uri)
        except Exception as exc:
            from seap.adapters.storage.local_s3_store import StorageNotFoundError
            if isinstance(exc, StorageNotFoundError) or exc.__class__.__name__ == "StorageNotFoundError":
                raise HTTPException(404, "Transcript revision not found") from exc
            raise
        return json.loads(data.decode("utf-8"))


@router.post("/runs/{run_id}/transcript/corrections", status_code=201)
def correct_transcript(run_id: str, req: TranscriptCorrectionRequest, request: Request, c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        run = _repo(c, "pipeline_repo", "pipeline").get_run(conn, p.tenant_id, run_id)
        if not run:
            raise HTTPException(404, "Pipeline run not found")
        sid = _v(run, "submission_id")
        resolved = _authorize(c, conn, p, sid, ResourceAction.REVIEW)
        old_rev = int(_v(run, "input_revision", 1))
        if old_rev != req.expected_revision:
            raise HTTPException(409, "Transcript revision conflict")
        tid = str(p.tenant_id)
        old_uri = f"store://transcripts/{tid}/{sid}/{run_id}/v{old_rev}.json"
        try:
            original = json.loads(c.storage.get_bytes(old_uri).decode("utf-8"))
        except Exception as exc:
            raise HTTPException(404, "Current transcript not found") from exc
        bumped = _repo(c, "pipeline_repo", "pipeline").bump_input_revision(conn, p.tenant_id, run_id, req.expected_revision)
        new_rev = int(_v(bumped, "input_revision"))
        original["corrected_text"] = req.corrected_text
        original["raw_text"] = original.get("raw_text")
        original["revision"] = new_rev
        original["edits"] = req.edits
        new_uri = f"store://transcripts/{tid}/{sid}/{run_id}/v{new_rev}.json"
        c.storage.put_bytes(new_uri, json.dumps(original, ensure_ascii=False).encode("utf-8"))
        _repo(c, "outbox_repo", "outbox").enqueue(conn, p.tenant_id, "transcript.corrected", "PipelineRun", run_id,
            {"run_id": str(run_id), "submission_id": str(sid), "revision": new_rev, "transcript_uri": new_uri})
        if resolved.internal_user_id:
            c.review_repo.insert_audit_event_if_user_exists(
                conn, p.tenant_id, resolved.internal_user_id, run_id,
                "TRANSCRIPT_CORRECTED", old_rev, new_rev, get_trace_id(request),
            )
        return {
            "run_id": str(run_id),
            "revision": new_rev,
            "status": "CURRENT",
            "invalidated_revision": old_rev,
            "raw_text": original.get("raw_text"),
            "corrected_text": req.corrected_text,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }


@router.post("/runs/{run_id}/reprocess", status_code=202)
def reprocess_run(
    run_id: str,
    background_tasks: BackgroundTasks,
    req: Optional[StartRunRequest] = Body(default=None),
    key: str = Depends(require_idempotency_key),
    c=Depends(get_container),
    p=Depends(get_current_principal),
):
    sid_str = None
    current_rev = None
    result = None
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        pipe_repo = _repo(c, "pipeline_repo", "pipeline")
        run = pipe_repo.get_run(conn, p.tenant_id, run_id)
        if not run:
            raise HTTPException(404, "Pipeline run not found")
        sid = _v(run, "submission_id")
        sid_str = str(sid)
        _authorize(c, conn, p, sid, ResourceAction.REVIEW)
        inbox = _repo(c, "inbox_repo", "inbox")
        body_in = (req.model_dump() if hasattr(req, "model_dump") else req.dict()) if req is not None else {}
        fp = inbox.compute_request_fingerprint("POST", f"/runs/{run_id}/reprocess", body_in)
        state, record = inbox.begin_http_idempotency(
            conn, p.tenant_id, f"{p.issuer}:{p.subject}", "pipeline-reprocess", key, fp
        )
        if state == "REPLAY":
            return JSONResponse(record["body"], status_code=record["status_code"])
        current_rev = int(_v(run, "input_revision", 1))
        pipe_repo.update_run_status(conn, p.tenant_id, run_id, "PROCESSING")
        _repo(c, "outbox_repo", "outbox").enqueue(
            conn, p.tenant_id, "pipeline.run.reprocess_requested", "PipelineRun", run_id,
            {"run_id": str(run_id), "submission_id": sid_str, "input_revision": current_rev},
        )
        result = {
            "run_id": str(run_id),
            "submission_id": sid_str,
            "input_revision": current_rev,
            "status": "PROCESSING",
        }
        inbox.finish_http_idempotency(conn, p.tenant_id, "pipeline-reprocess", record["idempotency_uuid"], fp, 202, result)
    if c.settings.inline_pipeline_execution and current_rev is not None:
        background_tasks.add_task(
            c.pipeline_executor.execute_run,
            p.tenant_id,
            str(run_id),
            worker_id="api-inline",
            input_revision=current_rev,
        )
    return result
