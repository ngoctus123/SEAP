"""
Feedback Metrics Service (FLR-RUN02 Workstream E).
Computes tenant-scoped metrics from the versioned feedback ledger.
Guarantees:
- Proposal deduplication: Product metrics compute over the latest effective ReviewDecision per proposal.
- Parametric confidence threshold evaluation.
- Distinction between raw reviewer correction rate vs adjudicated error rate.
"""

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Optional
import uuid

from seap.auth.tenant_context import tenant_transaction_scope


@dataclass(frozen=True)
class FeedbackMetricsReport:
    tenant_id: uuid.UUID
    total_proposals: int
    accept_count: int
    reject_count: int
    override_count: int
    accept_rate: float
    reject_rate: float
    override_rate: float
    abstention_count: int
    abstention_rate: float
    mean_signed_delta: Optional[float]
    mean_absolute_delta: Optional[float]
    error_count_by_stage: Dict[str, int]
    error_count_by_type: Dict[str, int]
    by_model_revision: Dict[str, int]
    by_prompt_revision: Dict[str, int]
    by_rubric_revision: Dict[str, int]
    high_confidence_correction_rate: float
    adjudicated_high_confidence_error_rate: float
    confidence_threshold: float
    excluded_count: int = 0


class FeedbackMetricsService:
    """
    Computes tenant-scoped empirical feedback and calibration metrics.
    """

    def compute_metrics(
        self,
        connection: Any,
        tenant_id: uuid.UUID,
        confidence_threshold: float = 0.8
    ) -> FeedbackMetricsReport:
        # Validate confidence_threshold parameter (P2-02)
        if not isinstance(confidence_threshold, (int, float)) or isinstance(confidence_threshold, bool):
            raise ValueError(
                f"confidence_threshold must be a finite numeric float between 0.0 and 1.0, got {type(confidence_threshold).__name__}"
            )
        if math.isnan(confidence_threshold) or math.isinf(confidence_threshold):
            raise ValueError("confidence_threshold must be finite numeric (not NaN or Inf)")
        if confidence_threshold < 0.0 or confidence_threshold > 1.0:
            raise ValueError(
                f"confidence_threshold must be within [0.0, 1.0], got {confidence_threshold}"
            )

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
                    ee.review_action,
                    ee.ai_value,
                    ee.human_value,
                    ee.ai_confidence,
                    ee.model_revision,
                    ee.prompt_revision,
                    ee.rubric_revision_id,
                    la.stage,
                    la.error_type,
                    la.verification_status
                FROM effective_events ee
                LEFT JOIN latest_annotations la
                       ON ee.tenant_id = la.tenant_id
                      AND ee.id = la.feedback_event_id
                      AND la.rnk = 1;
            """

            with connection.cursor() as cur:
                cur.execute(query, {"tenant_id": tenant_str})
                rows = cur.fetchall()

            total_proposals = 0
            excluded_count = 0
            accept_count = 0
            reject_count = 0
            override_count = 0
            abstention_count = 0

            signed_deltas = []
            abs_deltas = []

            error_by_stage: Dict[str, int] = {}
            error_by_type: Dict[str, int] = {}
            by_model: Dict[str, int] = {}
            by_prompt: Dict[str, int] = {}
            by_rubric: Dict[str, int] = {}

            hc_total = 0
            hc_corrected = 0

            adj_hc_total = 0
            adj_hc_errors = 0

            for row in rows:
                v_status = row[10]

                # Filter EXCLUDED feedback records from default metrics (P1-01)
                if v_status == "EXCLUDED":
                    excluded_count += 1
                    continue

                total_proposals += 1
                action = row[1]
                ai_val = float(row[2]) if row[2] is not None else None
                human_val = float(row[3]) if row[3] is not None else None
                conf = float(row[4]) if row[4] is not None else None
                model_rev = str(row[5])
                prompt_rev = str(row[6]) if row[6] is not None else "NONE"
                rubric_rev = str(row[7])
                stage = row[8]
                error_type = row[9]

                # Actions
                if action == "ACCEPT":
                    accept_count += 1
                elif action == "REJECT":
                    reject_count += 1
                elif action == "OVERRIDE":
                    override_count += 1
                    if ai_val is not None and human_val is not None:
                        s_delta = human_val - ai_val
                        signed_deltas.append(s_delta)
                        abs_deltas.append(abs(s_delta))

                # Abstention
                if ai_val is None:
                    abstention_count += 1

                # Groupings
                by_model[model_rev] = by_model.get(model_rev, 0) + 1
                by_prompt[prompt_rev] = by_prompt.get(prompt_rev, 0) + 1
                by_rubric[rubric_rev] = by_rubric.get(rubric_rev, 0) + 1

                # Taxonomy counts
                if stage:
                    error_by_stage[stage] = error_by_stage.get(stage, 0) + 1
                if error_type:
                    error_by_type[error_type] = error_by_type.get(error_type, 0) + 1

                # High confidence correction metric
                if conf is not None and conf >= confidence_threshold:
                    hc_total += 1
                    if action in ("REJECT", "OVERRIDE"):
                        hc_corrected += 1

                # Adjudicated high confidence error metric
                if conf is not None and conf >= confidence_threshold and v_status == "ADJUDICATED":
                    adj_hc_total += 1
                    if error_type is not None:
                        adj_hc_errors += 1

            accept_rate = (accept_count / total_proposals) if total_proposals > 0 else 0.0
            reject_rate = (reject_count / total_proposals) if total_proposals > 0 else 0.0
            override_rate = (override_count / total_proposals) if total_proposals > 0 else 0.0
            abstention_rate = (abstention_count / total_proposals) if total_proposals > 0 else 0.0

            mean_signed = (sum(signed_deltas) / len(signed_deltas)) if signed_deltas else None
            mean_abs = (sum(abs_deltas) / len(abs_deltas)) if abs_deltas else None

            hc_correction_rate = (hc_corrected / hc_total) if hc_total > 0 else 0.0
            adj_hc_error_rate = (adj_hc_errors / adj_hc_total) if adj_hc_total > 0 else 0.0

            return FeedbackMetricsReport(
                tenant_id=tenant_id,
                total_proposals=total_proposals,
                accept_count=accept_count,
                reject_count=reject_count,
                override_count=override_count,
                accept_rate=round(accept_rate, 4),
                reject_rate=round(reject_rate, 4),
                override_rate=round(override_rate, 4),
                abstention_count=abstention_count,
                abstention_rate=round(abstention_rate, 4),
                mean_signed_delta=round(mean_signed, 4) if mean_signed is not None else None,
                mean_absolute_delta=round(mean_abs, 4) if mean_abs is not None else None,
                error_count_by_stage=error_by_stage,
                error_count_by_type=error_by_type,
                by_model_revision=by_model,
                by_prompt_revision=by_prompt,
                by_rubric_revision=by_rubric,
                high_confidence_correction_rate=round(hc_correction_rate, 4),
                adjudicated_high_confidence_error_rate=round(adj_hc_error_rate, 4),
                confidence_threshold=confidence_threshold,
                excluded_count=excluded_count,
            )

    def compute_historical_event_counts(
        self,
        connection: Any,
        tenant_id: uuid.UUID,
    ) -> Dict[str, int]:
        """
        Calculates raw historical event counts across all revisions without proposal deduplication.
        NOTE: This is intentionally raw event telemetry and does NOT apply proposal deduplication
        or EXCLUDED filtering. It must NOT be used as calibrated product/evaluation metrics.
        """
        tenant_str = str(tenant_id)
        with tenant_transaction_scope(connection, tenant_id):
            with connection.cursor() as cur:
                cur.execute(
                    """
                    SELECT review_action, COUNT(*)
                    FROM feedback_events
                    WHERE tenant_id = %s
                    GROUP BY review_action;
                    """,
                    (tenant_str,)
                )
                counts = {row[0]: row[1] for row in cur.fetchall()}
                total = sum(counts.values())
                return {
                    "total_events": total,
                    "accept_count": counts.get("ACCEPT", 0),
                    "override_count": counts.get("OVERRIDE", 0),
                    "reject_count": counts.get("REJECT", 0),
                }

