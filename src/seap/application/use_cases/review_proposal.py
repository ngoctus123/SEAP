"""
Review Proposal Application Use Case (FLR-RUN01).
Coordinates optimistic review submission, role-based authorization,
atomic audit event logging, and outbox notification.
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional
from datetime import datetime, timezone
import json
import uuid

from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.auth.principal import AuthenticatedPrincipal
from seap.auth.resource_authorizer import ResourceAction
from seap.auth.authorization_service import SubmissionAuthorizationService
from seap.auth.tenant_context import tenant_transaction_scope
from seap.domain.enums import ReviewAction
from seap.domain.exceptions import (
    InvariantViolationError,
    RubricBoundsError,
    StaleReviewRevisionError,
    TenantIsolationError,
    CorruptProposalLineageError,
    InvalidSubmissionStateError,
    UngroundedProposalError,
)
from seap.domain.rubric import RubricCriterion
from seap.domain.proposal import ScoreProposal, ProposalStatus
from seap.domain.review import ReviewDecision
from seap.domain.feedback import FeedbackEvent


@dataclass(frozen=True)
class SubmitReviewCommand:
    """
    Command payload for submitting a human review decision.
    Invariant: Caller identity is supplied via authenticated principal, NOT the body.
    """
    tenant_id: uuid.UUID
    proposal_id: uuid.UUID
    principal: AuthenticatedPrincipal
    expected_revision: int
    action: ReviewAction
    reason: Optional[str] = None
    final_value: Optional[float] = None
    trace_id: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.tenant_id, uuid.UUID):
            object.__setattr__(self, "tenant_id", uuid.UUID(str(self.tenant_id)))
        if not isinstance(self.proposal_id, uuid.UUID):
            object.__setattr__(self, "proposal_id", uuid.UUID(str(self.proposal_id)))
        if self.tenant_id != self.principal.tenant_id:
            raise TenantIsolationError(
                expected_tenant_id=self.principal.tenant_id,
                actual_tenant_id=self.tenant_id
            )
        if not isinstance(self.action, ReviewAction):
            object.__setattr__(self, "action", ReviewAction(str(self.action)))


class ReviewProposalUseCase:
    """
    Executes a Human-in-the-Loop review decision submission.
    Guarantees:
      - Principal is verified and authorized for REVIEW on the submission.
      - Proposal and Criterion are retrieved under tenant scope.
      - Optimistic concurrency: expected_revision must match current latest revision.
      - Atomic write: ReviewDecision + audit_events + outbox_events in a single commit.
      - Stale/conflicting writes roll back with ZERO partial state.
      - Original AI ScoreProposal is NEVER mutated.
    """

    def __init__(
        self,
        auth_service: Optional[SubmissionAuthorizationService] = None,
        identity_resolver: Optional[Any] = None
    ):
        self._auth_service = auth_service or SubmissionAuthorizationService()
        self._identity_resolver = identity_resolver or getattr(self._auth_service, "_identity_resolver", None)


    def execute(self, connection: Any, command: SubmitReviewCommand) -> ReviewDecision:
        """
        Execute review submission within a tenant-scoped transaction.
        """
        principal = command.principal
        tenant_str = str(command.tenant_id)
        proposal_str = str(command.proposal_id)

        with tenant_transaction_scope(connection, command.tenant_id):
            # 1. Resolve principal to get trusted internal_user_id
            resolver = self._identity_resolver or getattr(self._auth_service, "_identity_resolver", None)
            resolved_principal = resolver.resolve(connection, principal)
            if not resolved_principal.internal_user_id:
                raise PermissionDeniedError(
                    f"User '{principal.subject}' has no mapped internal user account",
                    action=ResourceAction.REVIEW.value
                )

            # 2. Fetch ScoreProposal joined with pipeline_runs and submissions (P0-01, P1-04)
            proposal_sql = """
                SELECT p.id, p.tenant_id, p.run_id, p.criterion_id, p.rubric_revision_id,
                       p.proposed_value, p.rationale, p.confidence, p.model_revision,
                       p.prompt_revision, p.proposal_revision, p.status, p.evidence_ids,
                       r.submission_id, r.rubric_revision_id, s.status, r.config_hash,
                       r.input_revision
                FROM score_proposals p
                JOIN pipeline_runs r ON p.tenant_id = r.tenant_id AND p.run_id = r.id
                JOIN submissions s ON r.tenant_id = s.tenant_id AND r.submission_id = s.id
                WHERE p.tenant_id = %s AND p.id = %s;
            """
            proposal_row = None
            with connection.cursor() as cur:
                cur.execute(proposal_sql, (tenant_str, proposal_str))
                proposal_row = cur.fetchone()

            if not proposal_row:
                raise ResourceNotFoundError(
                    f"Score proposal '{command.proposal_id}' not found",
                    resource_id=proposal_str
                )

            submission_id = uuid.UUID(str(proposal_row[13]))
            run_rubric_revision_id = str(proposal_row[14]) if proposal_row[14] is not None else None
            submission_status_str = str(proposal_row[15])
            proposal_rubric_id = str(proposal_row[4])
            run_config_hash = str(proposal_row[16])

            # 3. AUTHORIZATION GATE FIRST (Workstream D, P1-01 / RUN02D Ordering Hardening)
            # Authorize caller for REVIEW on submission BEFORE revealing lifecycle or lineage details
            self._auth_service.authorize_submission_access(
                connection=connection,
                principal=resolved_principal,
                submission_id=submission_id,
                action=ResourceAction.REVIEW
            )

            # 4. Authoritative pipeline input revision validation (RUN02C / RUN02D - executed AFTER authorization)
            raw_input_revision = proposal_row[17] if len(proposal_row) > 17 else None
            if (
                raw_input_revision is None
                or isinstance(raw_input_revision, bool)
                or not isinstance(raw_input_revision, int)
                or raw_input_revision < 1
            ):
                raise CorruptProposalLineageError(
                    proposal_id=str(proposal_row[0]),
                    details=(
                        f"Authoritative pipeline_runs.input_revision is missing, non-integer, "
                        f"or non-positive: {raw_input_revision!r}"
                    )
                )
            run_input_revision = raw_input_revision

            # 5. Submission lifecycle validation (P1-04 - executed AFTER authorization)
            allowed_review_states = {"READY_FOR_REVIEW", "IN_REVIEW"}
            if submission_status_str not in allowed_review_states:
                raise InvalidSubmissionStateError(
                    submission_id=submission_id,
                    current_state=submission_status_str,
                    allowed_states=sorted(list(allowed_review_states))
                )

            # 6. Pipeline run to proposal rubric revision alignment (P0-01, P0-02)
            if not run_rubric_revision_id or run_rubric_revision_id != proposal_rubric_id:
                raise CorruptProposalLineageError(
                    proposal_id=str(proposal_row[0]),
                    details=(
                        f"Pipeline run rubric_revision_id ('{run_rubric_revision_id}') "
                        f"does not match score proposal rubric_revision_id ('{proposal_rubric_id}')"
                    )
                )

            # 7. Authoritative Relational Evidence Query (Workstream A, P0-01)
            # Score proposal evidence is loaded exclusively from score_proposal_evidence JOIN evidence.
            # The score_proposals.evidence_ids JSON column is treated as derived serialization metadata
            # and is ignored in all correctness decisions.
            auth_evidence_sql = """
                SELECT e.id, e.status, e.evidence_type, e.word_ids,
                       e.audio_start_ms, e.audio_end_ms, e.coverage_scope
                FROM score_proposal_evidence spe
                JOIN evidence e
                  ON e.tenant_id = spe.tenant_id
                 AND e.id = spe.evidence_id
                 AND e.run_id = spe.run_id
                 AND e.criterion_id = spe.criterion_id
                 AND e.rubric_revision_id = spe.rubric_revision_id
                WHERE spe.tenant_id = %s
                  AND spe.proposal_id = %s;
            """
            auth_evidence_rows = []
            with connection.cursor() as cur:
                cur.execute(auth_evidence_sql, (tenant_str, proposal_str))
                auth_evidence_rows = cur.fetchall() or []

            authoritative_evidence_ids = tuple(str(row[0]) for row in auth_evidence_rows)

            # 7. Grounding Invariant: No evidence -> Abstain (Workstream B, P0-02)
            proposed_val = float(proposal_row[5]) if proposal_row[5] is not None else None
            if proposed_val is not None:
                if len(auth_evidence_rows) == 0:
                    raise UngroundedProposalError(
                        proposal_id=str(proposal_row[0]),
                        details=(
                            f"Proposal has scored value {proposed_val} but 0 authoritative "
                            f"evidence dependencies in score_proposal_evidence"
                        )
                    )
            # Abstained proposal: proposed_val is None -> 0 evidence dependencies permitted

            # 8. Evidence Status Gate: VALID required (Workstream C, P0-03)
            for ev_row in auth_evidence_rows:
                ev_id = str(ev_row[0])
                ev_status = str(ev_row[1])
                if ev_status != "VALID":
                    raise CorruptProposalLineageError(
                        proposal_id=str(proposal_row[0]),
                        details=(
                            f"Evidence '{ev_id}' has non-usable status '{ev_status}'; "
                            f"only VALID evidence is permitted for review"
                        )
                    )

            # 9. Reconstruct domain ScoreProposal entity with authoritative evidence IDs
            domain_proposal = ScoreProposal(
                id=str(proposal_row[0]),
                tenant_id=str(proposal_row[1]),
                run_id=str(proposal_row[2]),
                criterion_id=str(proposal_row[3]),
                rubric_revision_id=proposal_rubric_id,
                proposed_value=proposed_val,
                rationale=str(proposal_row[6]),
                confidence=float(proposal_row[7]) if proposal_row[7] is not None else None,
                model_revision=str(proposal_row[8]),
                prompt_revision=str(proposal_row[9]) if proposal_row[9] is not None else None,
                proposal_revision=int(proposal_row[10]),
                status=ProposalStatus(str(proposal_row[11])),
                evidence_ids=authoritative_evidence_ids
            )

            # 10. Fetch Criterion snapshot for bounds checking
            criterion_sql = """
                SELECT id, tenant_id, rubric_revision_id, criterion_key, title, description,
                       min_value, max_value, weight, ordinal_position
                FROM rubric_criteria
                WHERE tenant_id = %s AND id = %s;
            """
            criterion_row = None
            with connection.cursor() as cur:
                cur.execute(criterion_sql, (tenant_str, str(domain_proposal.criterion_id)))
                criterion_row = cur.fetchone()

            if not criterion_row:
                raise ResourceNotFoundError(
                    f"Criterion '{domain_proposal.criterion_id}' not found",
                    resource_id=str(domain_proposal.criterion_id)
                )

            domain_criterion = RubricCriterion(
                id=str(criterion_row[0]),
                tenant_id=str(criterion_row[1]),
                rubric_revision_id=str(criterion_row[2]),
                criterion_key=str(criterion_row[3]),
                title=str(criterion_row[4]),
                description=str(criterion_row[5]),
                min_value=float(criterion_row[6]),
                max_value=float(criterion_row[7]),
                weight=float(criterion_row[8]),
                ordinal_position=int(criterion_row[9])
            )

            # Rubric Lineage Check: Criterion rubric == Proposal rubric (P0-02)
            if str(domain_criterion.rubric_revision_id) != str(domain_proposal.rubric_revision_id):
                raise CorruptProposalLineageError(
                    proposal_id=domain_proposal.id,
                    details=(
                        f"Criterion rubric_revision_id ('{domain_criterion.rubric_revision_id}') "
                        f"does not match score proposal rubric_revision_id ('{domain_proposal.rubric_revision_id}')"
                    )
                )

            # Validate proposal against criterion: checks criterion ID match and score bounds (P0-02)
            domain_proposal.validate_against_criterion(domain_criterion)

            # 11. Check optimistic concurrency: fetch latest decision_revision
            concurrency_sql = """
                SELECT COALESCE(MAX(decision_revision), 0)
                FROM review_decisions
                WHERE tenant_id = %s AND proposal_id = %s;
            """
            current_latest_revision = 0
            with connection.cursor() as cur:
                cur.execute(concurrency_sql, (tenant_str, proposal_str))
                c_row = cur.fetchone()
                if c_row:
                    current_latest_revision = int(c_row[0])

            if current_latest_revision != command.expected_revision:
                raise StaleReviewRevisionError(
                    proposal_id=command.proposal_id,
                    expected_revision=command.expected_revision,
                    current_revision=current_latest_revision
                )

            # 6. Construct domain ReviewDecision entity
            decision_id = str(uuid.uuid4())
            target_decision_revision = command.expected_revision + 1
            final_val = command.final_value
            if command.action == ReviewAction.ACCEPT and final_val is None:
                final_val = domain_proposal.proposed_value

            review_decision = ReviewDecision(
                id=decision_id,
                tenant_id=tenant_str,
                proposal_id=proposal_str,
                reviewer_id=str(resolved_principal.internal_user_id),
                expected_revision=command.expected_revision,
                decision_revision=target_decision_revision,
                action=command.action,
                reason=command.reason,
                final_value=float(final_val) if final_val is not None else None,
                created_at=datetime.now(timezone.utc)
            )

            # Validate decision against domain proposal & criterion
            review_decision.validate_against_context(domain_proposal, domain_criterion)

            # 8. Atomic Write: Insert review_decision, audit_event, outbox_event
            try:
                with connection.cursor() as cur:
                    # Insert ReviewDecision
                    insert_decision_sql = """
                        INSERT INTO review_decisions (
                            id, tenant_id, proposal_id, reviewer_id,
                            expected_revision, decision_revision, action,
                            reason, final_value, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """
                    cur.execute(insert_decision_sql, (
                        review_decision.id,
                        review_decision.tenant_id,
                        review_decision.proposal_id,
                        review_decision.reviewer_id,
                        review_decision.expected_revision,
                        review_decision.decision_revision,
                        review_decision.action.value,
                        review_decision.reason,
                        review_decision.final_value,
                        review_decision.created_at,
                    ))

                    # Insert Audit Event (Append-Only)
                    trace_id = command.trace_id or f"trace-review-{uuid.uuid4()}"
                    audit_sql = """
                        INSERT INTO audit_events (
                            id, tenant_id, actor_id, resource_id, action,
                            previous_revision, new_revision, trace_id, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """
                    cur.execute(audit_sql, (
                        str(uuid.uuid4()),
                        review_decision.tenant_id,
                        review_decision.reviewer_id,
                        review_decision.proposal_id,
                        f"REVIEW_DECISION_{review_decision.action.value}",
                        review_decision.expected_revision,
                        review_decision.decision_revision,
                        trace_id,
                        review_decision.created_at,
                    ))

                    # Insert Outbox Event
                    outbox_sql = """
                        INSERT INTO outbox_events (
                            id, tenant_id, event_type, aggregate_type, aggregate_id,
                            payload, schema_version, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
                    """
                    outbox_payload = {
                        "decision_id": review_decision.id,
                        "proposal_id": review_decision.proposal_id,
                        "reviewer_id": review_decision.reviewer_id,
                        "action": review_decision.action.value,
                        "decision_revision": review_decision.decision_revision,
                        "final_value": review_decision.final_value,
                        "reason": review_decision.reason,
                    }
                    cur.execute(outbox_sql, (
                        str(uuid.uuid4()),
                        review_decision.tenant_id,
                        "review.decision.created",
                        "ReviewDecision",
                        review_decision.id,
                        json.dumps(outbox_payload),
                        "1.0.0",
                        review_decision.created_at,
                    ))

                    # Insert Feedback Event (Workstream A & B, FLR-RUN02)
                    ai_val = domain_proposal.proposed_value
                    if review_decision.action == ReviewAction.ACCEPT:
                        human_val = ai_val
                    elif review_decision.action == ReviewAction.OVERRIDE:
                        human_val = review_decision.final_value
                    else:  # REJECT
                        human_val = None

                    feedback_event = FeedbackEvent(
                        id=uuid.uuid4(),
                        tenant_id=review_decision.tenant_id,
                        submission_id=submission_id,
                        run_id=domain_proposal.run_id,
                        proposal_id=domain_proposal.id,
                        review_decision_id=review_decision.id,
                        criterion_id=domain_proposal.criterion_id,
                        rubric_revision_id=domain_proposal.rubric_revision_id,
                        review_action=review_decision.action,
                        ai_value=ai_val,
                        human_value=human_val,
                        ai_confidence=domain_proposal.confidence,
                        model_revision=domain_proposal.model_revision,
                        prompt_revision=domain_proposal.prompt_revision,
                        input_revision=run_input_revision,
                        proposal_revision=domain_proposal.proposal_revision,
                        decision_revision=review_decision.decision_revision,
                        config_hash=run_config_hash,
                        trace_id=trace_id,
                        created_at=review_decision.created_at,
                    )

                    insert_feedback_sql = """
                        INSERT INTO feedback_events (
                            id, tenant_id, submission_id, run_id, proposal_id,
                            review_decision_id, criterion_id, rubric_revision_id,
                            review_action, ai_value, human_value, ai_confidence,
                            model_revision, prompt_revision, input_revision,
                            proposal_revision, decision_revision, config_hash,
                            trace_id, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """
                    cur.execute(insert_feedback_sql, (
                        str(feedback_event.id),
                        str(feedback_event.tenant_id),
                        str(feedback_event.submission_id),
                        str(feedback_event.run_id),
                        str(feedback_event.proposal_id),
                        str(feedback_event.review_decision_id),
                        str(feedback_event.criterion_id),
                        str(feedback_event.rubric_revision_id),
                        feedback_event.review_action.value,
                        feedback_event.ai_value,
                        feedback_event.human_value,
                        feedback_event.ai_confidence,
                        feedback_event.model_revision,
                        feedback_event.prompt_revision,
                        feedback_event.input_revision,
                        feedback_event.proposal_revision,
                        feedback_event.decision_revision,
                        feedback_event.config_hash,
                        feedback_event.trace_id,
                        feedback_event.created_at,
                    ))

                if hasattr(connection, "commit"):
                    connection.commit()

            except Exception as db_exc:
                if hasattr(connection, "rollback"):
                    try:
                        connection.rollback()
                    except Exception:
                        pass
                # Detect PostgreSQL unique violation (concurrency conflict on revision)
                pgcode = getattr(db_exc, "pgcode", None)
                if pgcode == "23505" or "uq_review_decisions_tenant_proposal_revision" in str(db_exc):
                    raise StaleReviewRevisionError(
                        proposal_id=command.proposal_id,
                        expected_revision=command.expected_revision,
                        current_revision=command.expected_revision + 1
                    ) from db_exc
                raise

            return review_decision

