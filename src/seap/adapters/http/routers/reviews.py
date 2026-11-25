"""Human review endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status

from seap.adapters.http.dependencies import get_container, get_current_principal, get_trace_id
from seap.adapters.http.schemas import ReviewDecisionResponse, SubmitReviewRequest
from seap.application.use_cases.review_proposal import SubmitReviewCommand

router = APIRouter(prefix="/api/v1", tags=["reviews"])


@router.post(
    "/proposals/{proposal_id}/reviews",
    response_model=ReviewDecisionResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_review(
    proposal_id: str,
    req: SubmitReviewRequest,
    request: Request,
    c=Depends(get_container),
    p=Depends(get_current_principal),
):
    with c.db.connection() as conn:
        d = c.review_use_case.execute(
            conn,
            SubmitReviewCommand(
                tenant_id=p.tenant_id,
                proposal_id=proposal_id,
                principal=p,
                expected_revision=req.expected_revision,
                action=req.action,
                reason=req.reason,
                final_value=req.final_value,
                trace_id=get_trace_id(request),
            ),
        )
    return ReviewDecisionResponse(
        decision_id=str(d.id),
        review_id=str(d.id),
        proposal_id=str(d.proposal_id),
        action=d.action,
        revision=d.decision_revision,
        reason=d.reason,
        final_value=d.final_value,
        reviewer_user_id=str(d.reviewer_id),
        created_at=d.created_at,
    )


@router.get("/submissions/{submission_id}/reviews", status_code=status.HTTP_200_OK)
def list_submission_reviews(
    submission_id: str,
    c=Depends(get_container),
    p=Depends(get_current_principal),
):
    from datetime import datetime
    from decimal import Decimal
    from uuid import UUID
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

    with c.db.tenant_session(p.tenant_id, commit=False) as conn:
        c.auth_service.authorize_submission_access(
            conn, p, submission_id, ResourceAction.READ
        )
        decisions = c.review_repo.list_decisions_for_submission(
            conn, p.tenant_id, submission_id
        )
    items = [_ser(item) for item in decisions]
    return {"items": items, "total": len(items)}
