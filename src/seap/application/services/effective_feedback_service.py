"""
Effective Feedback Service (FLR-RUN02 Workstream F).
Queries effective feedback representation combining:
- Latest ReviewDecision per proposal
- Raw FeedbackEvent
- Latest FeedbackAnnotation revision
- Effective verification status (RAW if unannotated, else latest annotation status)
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid

from seap.auth.tenant_context import tenant_transaction_scope
from seap.domain.enums import ReviewAction
from seap.domain.feedback import (
    FeedbackStage,
    FeedbackErrorType,
    FeedbackVerificationStatus,
)


@dataclass(frozen=True)
class EffectiveFeedbackRecord:
    proposal_id: uuid.UUID
    review_decision_id: uuid.UUID
    decision_revision: int
    review_action: ReviewAction
    ai_value: Optional[float]
    human_value: Optional[float]
    ai_confidence: Optional[float]
    feedback_event_id: uuid.UUID
    latest_annotation_id: Optional[uuid.UUID]
    annotation_revision: int
    effective_status: FeedbackVerificationStatus
    stage: Optional[FeedbackStage]
    error_type: Optional[FeedbackErrorType]
    reviewer_comment: Optional[str]
    model_revision: str
    prompt_revision: Optional[str]
    config_hash: str
    created_at: datetime


class EffectiveFeedbackService:
    """
    Retrieves the effective latest feedback state per proposal under tenant scope.
    """

    def get_effective_feedback(
        self,
        connection: Any,
        tenant_id: uuid.UUID,
        proposal_id: Optional[uuid.UUID] = None
    ) -> List[EffectiveFeedbackRecord]:
        tenant_str = str(tenant_id)
        with tenant_transaction_scope(connection, tenant_id):
            query = """
                WITH latest_decisions AS (
                    SELECT id, proposal_id, decision_revision, action, final_value,
                           ROW_NUMBER() OVER (
                               PARTITION BY tenant_id, proposal_id
                               ORDER BY decision_revision DESC
                           ) as rnk
                    FROM review_decisions
                    WHERE tenant_id = %(tenant_id)s
                ),
                effective_events AS (
                    SELECT fe.*
                    FROM feedback_events fe
                    JOIN latest_decisions ld
                      ON fe.tenant_id = %(tenant_id)s
                     AND fe.review_decision_id = ld.id
                    WHERE ld.rnk = 1
                ),
                latest_annotations AS (
                    SELECT fa.*,
                           ROW_NUMBER() OVER (
                               PARTITION BY tenant_id, feedback_event_id
                               ORDER BY annotation_revision DESC
                           ) as rnk
                    FROM feedback_annotations fa
                    WHERE tenant_id = %(tenant_id)s
                )
                SELECT
                    ee.proposal_id,
                    ee.review_decision_id,
                    ee.decision_revision,
                    ee.review_action,
                    ee.ai_value,
                    ee.human_value,
                    ee.ai_confidence,
                    ee.id as feedback_event_id,
                    la.id as annotation_id,
                    COALESCE(la.annotation_revision, 0) as annotation_revision,
                    COALESCE(la.verification_status, 'RAW') as effective_status,
                    la.stage,
                    la.error_type,
                    la.reviewer_comment,
                    ee.model_revision,
                    ee.prompt_revision,
                    ee.config_hash,
                    ee.created_at
                FROM effective_events ee
                LEFT JOIN latest_annotations la
                       ON ee.tenant_id = la.tenant_id
                      AND ee.id = la.feedback_event_id
                      AND la.rnk = 1
            """
            params: Dict[str, Any] = {"tenant_id": tenant_str}
            if proposal_id is not None:
                query += " WHERE ee.proposal_id = %(proposal_id)s"
                params["proposal_id"] = str(proposal_id)

            query += " ORDER BY ee.created_at DESC;"

            records: List[EffectiveFeedbackRecord] = []
            with connection.cursor() as cur:
                cur.execute(query, params)
                for row in cur.fetchall():
                    records.append(EffectiveFeedbackRecord(
                        proposal_id=uuid.UUID(str(row[0])),
                        review_decision_id=uuid.UUID(str(row[1])),
                        decision_revision=row[2],
                        review_action=ReviewAction(row[3]),
                        ai_value=float(row[4]) if row[4] is not None else None,
                        human_value=float(row[5]) if row[5] is not None else None,
                        ai_confidence=float(row[6]) if row[6] is not None else None,
                        feedback_event_id=uuid.UUID(str(row[7])),
                        latest_annotation_id=uuid.UUID(str(row[8])) if row[8] is not None else None,
                        annotation_revision=row[9],
                        effective_status=FeedbackVerificationStatus(row[10]),
                        stage=FeedbackStage(row[11]) if row[11] is not None else None,
                        error_type=FeedbackErrorType(row[12]) if row[12] is not None else None,
                        reviewer_comment=row[13],
                        model_revision=str(row[14]),
                        prompt_revision=str(row[15]) if row[15] is not None else None,
                        config_hash=str(row[16]),
                        created_at=row[17],
                    ))
            return records
