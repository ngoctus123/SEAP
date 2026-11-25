"""Immutable assessment report publication and retrieval."""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse, JSONResponse

from seap.adapters.http.dependencies import (
    get_container,
    get_current_principal,
    get_trace_id,
    require_idempotency_key,
)
from seap.adapters.http.report_renderer import render_assessment_report_html
from seap.adapters.http.schemas import PublishReportRequest, ReportResponse
from seap.adapters.persistence.repositories.inbox_repo import IdempotencyConflictError
from seap.adapters.persistence.db import OptimisticLockError
from seap.adapters.storage.local_s3_store import StorageIntegrityError, StorageNotFoundError
from seap.auth.exceptions import ResourceNotFoundError
from seap.auth.resource_authorizer import ResourceAction
from seap.domain.exceptions import InvariantViolationError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/submissions", tags=["reports"])


def _json_value(value):
    if isinstance(value, dict):
        return {k: _json_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_value(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (uuid.UUID, Decimal)):
        return str(value)
    return value


@router.post(
    "/{submission_id}/reports/publish",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
)
def publish_report(
    submission_id: str,
    req: PublishReportRequest,
    request: Request,
    idempotency_key: str = Depends(require_idempotency_key),
    c=Depends(get_container),
    p=Depends(get_current_principal),
):
    tid, sid = p.tenant_id, submission_id
    principal_scope = f"{p.issuer}:{p.subject}"
    trace_id = get_trace_id(request)
    key_uuid = c.inbox_repo.derive_idempotency_uuid(
        tid, principal_scope, "publish-report", idempotency_key
    )
    fingerprint = c.inbox_repo.compute_request_fingerprint(
        "POST",
        f"/submissions/{sid}/reports/publish",
        req.model_dump() if hasattr(req, "model_dump") else req.dict(),
    )

    with c.db.tenant_session(tid, commit=False) as conn:
        resolved = c.auth_service.authorize_submission_access(
            conn, p, sid, ResourceAction.REVIEW
        )
        if not getattr(resolved, "internal_user_id", None):
            raise InvariantViolationError(
                "REPORT_PUBLISHER_ID_REQUIRED",
                "A verified internal reviewer identity is required.",
            )
        replay = c.outbox_repo.get_event(conn, tid, key_uuid)
        if replay is not None:
            payload = replay.get("payload") or {}
            if payload.get("fingerprint") != fingerprint:
                raise IdempotencyConflictError("Idempotency key payload mismatch")
            return JSONResponse(
                status_code=int(payload.get("status_code", 201)),
                content=payload.get("body"),
            )

        run = c.pipeline_repo.get_run(conn, tid, req.run_id)
        if run is None:
            raise InvariantViolationError("PIPELINE_RUN_NOT_FOUND", "Pipeline run not found.")
        if str(run["submission_id"]) != str(sid) or str(run["rubric_revision_id"]) != str(req.rubric_revision_id):
            raise InvariantViolationError("REPORT_RUN_MISMATCH", "Run does not match submission and rubric revision.")
        if int(run["input_revision"]) != req.expected_revision:
            raise OptimisticLockError("Submission input revision has changed.")

        submission = c.submission_repo.get_submission(conn, tid, sid)
        criteria = c.rubric_repo.list_criteria(conn, tid, req.rubric_revision_id)
        proposals = c.evidence_repo.list_proposals_for_run(
            conn, tid, req.run_id, latest_only=True,
            current_input_revision=run["input_revision"],
        )
        decisions = c.review_repo.get_latest_decisions_by_criterion(
            conn, tid, sid, run_id=req.run_id
        )
        evidences = c.evidence_repo.list_evidence_for_run(conn, tid, req.run_id)
        existing_reports = c.report_repo.list_reports(conn, tid, sid)
        transcript = None
        transcript_uri = f"store://transcripts/{tid}/{sid}/{req.run_id}/v{int(run['input_revision'])}.json"
        try:
            transcript = json.loads(c.storage.get_bytes(transcript_uri).decode("utf-8"))
        except StorageNotFoundError:
            transcript = None

        proposal_by_criterion = {str(x["criterion_id"]): x for x in proposals}
        for criterion in criteria:
            criterion_id = str(criterion["id"])
            proposal = proposal_by_criterion.get(criterion_id)
            decision = decisions.get(criterion_id)
            if proposal is None or proposal.get("is_stale") or decision is None:
                raise InvariantViolationError(
                    "REPORT_REVIEW_GATE_FAILED",
                    "Every criterion requires a current proposal and final review decision.",
                )
            action = str(decision.get("action"))
            if action not in ("ACCEPT", "OVERRIDE"):
                raise InvariantViolationError(
                    "REPORT_REVIEW_GATE_FAILED",
                    "Every criterion must be accepted or overridden before publication.",
                )
            if str(proposal.get("status", "")).upper() == "ABSTAINED":
                if action != "OVERRIDE" or decision.get("final_value") is None:
                    raise InvariantViolationError(
                        "REPORT_ABSTAIN_OVERRIDE_REQUIRED",
                        "An abstained proposal requires an override with a final value.",
                    )

        next_version = max(
            (int(row["report_version"]) for row in existing_reports), default=0
        ) + 1
        provenance = {
            "tenant_id": str(tid),
            "submission_id": str(sid),
            "run_id": str(req.run_id),
            "rubric_revision_id": str(req.rubric_revision_id),
            "input_revision": int(run["input_revision"]),
            "trace_id": trace_id,
        }

    html_str = render_assessment_report_html(
        report_version=next_version,
        submission=submission,
        run=run,
        criteria=criteria,
        proposals=proposals,
        decisions=decisions,
        evidences=evidences,
        provenance=provenance,
        is_latest=True,
        transcript=transcript,
    )
    html_bytes = html_str.encode("utf-8")
    sha = hashlib.sha256(html_bytes).hexdigest()
    storage_ref = (
        f"store://reports/{tid}/{sid}/v{next_version}_{uuid.uuid4().hex[:8]}.html"
    )
    stored = c.storage.put_bytes(storage_ref, html_bytes)
    if stored.sha256 != sha:
        raise StorageIntegrityError("Stored report checksum mismatch")

    try:
        with c.db.tenant_session(tid, commit=True) as conn:
            state, record = c.inbox_repo.begin_http_idempotency(
                conn, tid, principal_scope, "publish-report", idempotency_key, fingerprint
            )
            if state == "REPLAY":
                c.storage.delete_unreferenced(storage_ref)
                return JSONResponse(
                    status_code=int(record.get("status_code", 201)),
                    content=record.get("body"),
                )
            row = c.report_repo.publish_report(
                conn, tid, sid, req.run_id, sha, storage_ref, provenance,
                published_by=resolved.internal_user_id,
            )
            current = c.submission_repo.get_submission(conn, tid, sid)
            current_status = str(current.get("status")) if current else ""
            if current_status == "READY_FOR_REVIEW":
                c.submission_repo.update_status(
                    conn, tid, sid, "IN_REVIEW", expected_current_status="READY_FOR_REVIEW"
                )
                c.submission_repo.update_status(
                    conn, tid, sid, "FINALIZED", expected_current_status="IN_REVIEW"
                )
            elif current_status == "IN_REVIEW":
                c.submission_repo.update_status(
                    conn, tid, sid, "FINALIZED", expected_current_status="IN_REVIEW"
                )
            c.outbox_repo.enqueue(
                conn, tid, "report.published", "AssessmentReport", row["id"],
                {"report_id": str(row["id"]), "submission_id": str(sid),
                 "run_id": str(req.run_id), "version": int(row["report_version"])},
            )
            version_num = int(row["report_version"])
            c.review_repo.insert_audit_event_if_user_exists(
                conn, tid, resolved.internal_user_id, sid, "REPORT_PUBLISHED",
                version_num - 1, version_num, trace_id,
            )
            response_data = {
                "report_id": str(row["id"]),
                "submission_id": str(sid),
                "run_id": str(req.run_id),
                "rubric_revision_id": str(req.rubric_revision_id),
                "version": version_num,
                "revision": int(req.expected_revision),
                "is_latest": True,
                "content_sha256": sha,
                "published_at": _json_value(row.get("published_at") or row.get("created_at") or datetime.now(timezone.utc)),
                "report_url": f"/api/v1/submissions/{sid}/reports/{version_num}",
            }
            c.inbox_repo.finish_http_idempotency(
                conn, tid, "publish-report", record["idempotency_uuid"], fingerprint, 201, response_data
            )
        return JSONResponse(status_code=201, content=response_data)
    except Exception:
        logger.warning("Report publication DB phase failed; orphan storage_ref=%s", storage_ref)
        raise


@router.get("/{submission_id}/reports", status_code=status.HTTP_200_OK)
def list_reports(
    submission_id: str,
    c=Depends(get_container),
    p=Depends(get_current_principal),
):
    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        c.auth_service.authorize_submission_access(
            conn, p, submission_id, ResourceAction.READ
        )
        rows = c.report_repo.list_reports(conn, p.tenant_id, submission_id)
    items = _json_value(rows)
    return {"items": items, "total": len(items)}


@router.get("/{submission_id}/reports/{version}", response_class=HTMLResponse)
def get_report(
    submission_id: str,
    version: int,
    c=Depends(get_container),
    p=Depends(get_current_principal),
):
    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        c.auth_service.authorize_submission_access(
            conn, p, submission_id, ResourceAction.READ
        )
        row = c.report_repo.get_report(conn, p.tenant_id, submission_id, version=version)
    if row is None:
        raise ResourceNotFoundError("Report not found")
    body = c.storage.get_bytes(
        row["storage_ref"], expected_sha256=row["content_sha256"]
    )
    return HTMLResponse(
        content=body.decode("utf-8"),
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Report-SHA256": row["content_sha256"],
        },
    )
