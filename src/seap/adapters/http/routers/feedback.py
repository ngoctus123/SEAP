"""Feedback ledger and annotation endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status

from seap.adapters.http.dependencies import get_container, get_current_principal
from seap.adapters.http.schemas import (
    CreateFeedbackAnnotationRequest,
    FeedbackAnnotationResponse,
)
from seap.application.use_cases.create_feedback_annotation import (
    CreateFeedbackAnnotationCommand,
)

router = APIRouter(prefix="/api/v1", tags=["feedback"])


@router.post(
    "/feedback-events/{event_id}/annotations",
    response_model=FeedbackAnnotationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_feedback_annotation(
    event_id: str,
    req: CreateFeedbackAnnotationRequest,
    request: Request,
    c=Depends(get_container),
    p=Depends(get_current_principal),
):
    with c.db.connection() as conn:
        annotation = c.feedback_use_case.execute(
            conn,
            CreateFeedbackAnnotationCommand(
                tenant_id=p.tenant_id,
                feedback_event_id=event_id,
                principal=p,
                expected_revision=req.expected_revision,
                verification_status=req.verification_status,
                stage=req.stage,
                error_type=req.error_type,
                reason_code=req.reason_code,
                reviewer_comment=req.reviewer_comment,
            ),
        )
    return FeedbackAnnotationResponse(
        feedback_event_id=str(annotation.feedback_event_id),
        revision=annotation.annotation_revision,
        verification_status=annotation.verification_status,
        stage=annotation.stage,
        error_type=annotation.error_type,
        reason_code=annotation.reason_code,
        reviewer_comment=annotation.reviewer_comment,
        created_at=annotation.created_at,
    )


@router.get("/submissions/{submission_id}/feedback", status_code=status.HTTP_200_OK)
def list_submission_feedback(
    submission_id: str,
    c=Depends(get_container),
    p=Depends(get_current_principal),
):
    from datetime import datetime
    from decimal import Decimal
    from uuid import UUID
    from seap.auth.exceptions import PermissionDeniedError
    from seap.auth.principal import UserRole
    from seap.auth.resource_authorizer import ResourceAction

    def _ser(val):
        if isinstance(val, dict):
            return {k: _ser(v) for k, v in val.items()}
        if isinstance(val, list):
            return [_ser(v) for v in val]
        if isinstance(val, datetime):
            return val.isoformat()
        if isinstance(val, (UUID, Decimal)):
            return str(val)
        return val

    if p.role == UserRole.STUDENT:
        raise PermissionDeniedError("Students cannot view feedback ledger")

    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        c.auth_service.authorize_submission_access(
            conn, p, submission_id, ResourceAction.READ
        )
        events = c.review_repo.list_feedback_events_for_submission(
            conn, p.tenant_id, submission_id
        )
        annotations = c.review_repo.list_feedback_annotations(
            conn, p.tenant_id, submission_id
        )
    return {
        "feedback_events": _ser(events),
        "feedback_annotations": _ser(annotations),
    }
