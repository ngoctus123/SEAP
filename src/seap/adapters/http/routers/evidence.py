"""Evidence authoring and protected audio streaming endpoints."""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from seap.adapters.http.dependencies import get_container, get_current_principal
from seap.adapters.http.schemas import CreateEvidenceRequest
from seap.auth.resource_authorizer import ResourceAction
from seap.domain.evidence import Evidence, EvidenceType
from seap.domain.exceptions import InvariantViolationError

router = APIRouter(prefix="/api/v1", tags=["evidence"])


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
    if isinstance(value, (uuid.UUID, Decimal)):
        return str(value)
    return value


@router.post("/runs/{run_id}/evidence", status_code=201)
def create_evidence(run_id: str, req: CreateEvidenceRequest, c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=True) as conn:
        run = _repo(c, "pipeline_repo", "pipeline").get_run(conn, p.tenant_id, run_id)
        if not run:
            raise HTTPException(404, "Pipeline run not found")
        sid = _v(run, "submission_id")
        _authorize(c, conn, p, sid, ResourceAction.REVIEW)
        asset = _repo(c, "submission_repo", "submissions").get_audio_asset(conn, p.tenant_id, sid)
        rubric_revision_id = _v(run, "rubric_revision_id")
        try:
            etype = EvidenceType(req.evidence_type)
        except ValueError as exc:
            raise InvariantViolationError("INVALID_EVIDENCE_TYPE", f"Unsupported evidence_type: {req.evidence_type}") from exc
        if req.criterion_id is None:
            raise InvariantViolationError("INVALID_CRITERION_ID", "criterion_id is required and must be a valid UUID")
        evidence = Evidence(
            id=str(uuid.uuid4()), tenant_id=str(p.tenant_id), run_id=str(run_id),
            criterion_id=str(req.criterion_id), rubric_revision_id=str(rubric_revision_id),
            source_revision=req.source_revision, word_ids=tuple(req.word_ids),
            audio_start_ms=req.start_ms, audio_end_ms=req.end_ms,
            evidence_type=etype, coverage_scope=req.coverage_scope,
        )
        if evidence.audio_end_ms is not None and asset is not None:
            asset_duration_ms = int(_v(asset, "duration_ms") or 0)
            if asset_duration_ms <= 0:
                raise InvariantViolationError(
                    "AUDIO_DURATION_UNKNOWN",
                    "Cannot validate audio span against an audio asset without verified duration",
                )
            evidence.validate_bounds(asset_duration_ms)
        row = _repo(c, "evidence_repo", "evidence").insert_evidence(
            conn, p.tenant_id, run_id, evidence.criterion_id, evidence.rubric_revision_id,
            source_revision=evidence.source_revision, word_ids=evidence.word_ids,
            audio_start_ms=evidence.audio_start_ms, audio_end_ms=evidence.audio_end_ms,
            method_revision=evidence.method_revision, status=evidence.status.value,
            evidence_type=evidence.evidence_type.value, coverage_scope=evidence.coverage_scope,
            evidence_id=evidence.id,
        )
        return _json(row)


@router.get("/runs/{run_id}/evidence")
def list_evidence(run_id: str, criterion_id: str | None = None,
                  limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                  c=Depends(get_container), p=Depends(get_current_principal)):
    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        run = _repo(c, "pipeline_repo", "pipeline").get_run(conn, p.tenant_id, run_id)
        if not run:
            raise HTTPException(404, "Pipeline run not found")
        _authorize(c, conn, p, _v(run, "submission_id"), ResourceAction.READ)
        rows = _repo(c, "evidence_repo", "evidence").list_evidence_for_run(
            conn, p.tenant_id, run_id, criterion_id=criterion_id
        )
        sliced = rows[offset:offset + limit]
        return {"items": [_json(item) for item in sliced], "total": len(rows), "limit": limit, "offset": offset}


@router.get("/submissions/{submission_id}/audio")
async def stream_audio(submission_id: str, request: Request, asset_version: str | None = None,
                       range_header: str | None = Header(default=None, alias="Range"),
                       c=Depends(get_container), p=Depends(get_current_principal)):
    def read():
        with c.db.tenant_session(p.tenant_id, commit=False) as conn:
            # Authorization deliberately precedes any storage access.
            _authorize(c, conn, p, submission_id, ResourceAction.READ)
            asset = _repo(c, "submission_repo", "submissions").get_audio_asset(
                conn, p.tenant_id, submission_id, object_version=asset_version)
            if not asset:
                raise HTTPException(404, "Audio asset not found")
            uri = _v(asset, "object_key")
            total = int(_v(asset, "byte_size"))
            if not range_header:
                data, start, end, actual_total = c.storage.read_range(uri, 0, None)
                return data, 200, {"Accept-Ranges": "bytes", "Content-Length": str(len(data)),
                                   "Content-Type": "application/octet-stream"}
            if not range_header.startswith("bytes=") or "," in range_header:
                raise HTTPException(416, "Invalid byte range", headers={"Content-Range": f"bytes */{total}"})
            spec = range_header[6:].strip()
            try:
                left, right = spec.split("-", 1)
                if left:
                    start = int(left)
                    end_inclusive = int(right) if right else total - 1
                else:
                    suffix = int(right)
                    if suffix <= 0:
                        raise ValueError()
                    start = max(0, total - suffix)
                    end_inclusive = total - 1
                if start < 0 or total <= 0 or start >= total or end_inclusive < start:
                    raise ValueError()
                end_inclusive = min(end_inclusive, total - 1)
            except (ValueError, TypeError):
                raise HTTPException(416, "Range not satisfiable", headers={"Content-Range": f"bytes */{total}"})
            # read_range uses a half-open end; HTTP's inclusive end must be incremented.
            data, actual_start, actual_end, actual_total = c.storage.read_range(uri, start, end_inclusive + 1)
            return data, 206, {"Accept-Ranges": "bytes", "Content-Length": str(len(data)),
                               "Content-Range": f"bytes {actual_start}-{actual_end - 1}/{actual_total}",
                               "Content-Type": "application/octet-stream"}
    data, status, headers = await run_in_threadpool(read)
    return Response(content=data, status_code=status, headers=headers)
