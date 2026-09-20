"""
Create Feedback Annotation Use Case (FLR-RUN02).
Coordinates versioned error classification, role-based authorization,
optimistic concurrency control, and atomic persistence.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional
import uuid

from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.auth.resource_authorizer import ResourceAction
from seap.auth.authorization_service import SubmissionAuthorizationService
from seap.auth.tenant_context import tenant_transaction_scope
from seap.domain.exceptions import (
    TenantIsolationError,
    StaleFeedbackAnnotationRevisionError,
    InvalidFeedbackAnnotationError,
)
from seap.domain.feedback import (
    FeedbackStage,
    FeedbackErrorType,
    FeedbackVerificationStatus,
    FeedbackAnnotation,
)


@dataclass(frozen=True)
class CreateFeedbackAnnotationCommand:
    """
    Command payload for annotating a feedback event with error classification.
    """
    tenant_id: uuid.UUID
    feedback_event_id: uuid.UUID
    principal: AuthenticatedPrincipal
    expected_revision: int
    verification_status: FeedbackVerificationStatus
    stage: Optional[FeedbackStage] = None
    error_type: Optional[FeedbackErrorType] = None
    reason_code: Optional[str] = None
    reviewer_comment: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.tenant_id, uuid.UUID):
            object.__setattr__(self, "tenant_id", uuid.UUID(str(self.tenant_id)))
        if not isinstance(self.feedback_event_id, uuid.UUID):
            object.__setattr__(self, "feedback_event_id", uuid.UUID(str(self.feedback_event_id)))
        if self.tenant_id != self.principal.tenant_id:
            raise TenantIsolationError(
                expected_tenant_id=self.principal.tenant_id,
                actual_tenant_id=self.tenant_id
            )
        if not isinstance(self.verification_status, FeedbackVerificationStatus):
            object.__setattr__(
                self, "verification_status", FeedbackVerificationStatus(str(self.verification_status))
            )
        if self.verification_status == FeedbackVerificationStatus.RAW:
            raise InvalidFeedbackAnnotationError(
                "RAW status cannot be persisted as an annotation revision; RAW is defined as the absence of annotations"
            )
        if self.stage is not None and not isinstance(self.stage, FeedbackStage):
            object.__setattr__(self, "stage", FeedbackStage(str(self.stage)))
        if self.error_type is not None and not isinstance(self.error_type, FeedbackErrorType):
            object.__setattr__(self, "error_type", FeedbackErrorType(str(self.error_type)))


class CreateFeedbackAnnotationUseCase:
    """
    Executes versioned feedback annotation under tenant scope.
    Guarantees:
      - Student callers are unconditionally denied.
      - Assigned instructors can record REVIEWED annotations on submissions they are assigned to.
      - Only tenant ADMINs can record ADJUDICATED or EXCLUDED annotations.
      - Optimistic concurrency: expected_revision must match current latest annotation revision.
      - Append-only immutability.
    """

    def __init__(
        self,
        auth_service: Optional[SubmissionAuthorizationService] = None,
        identity_resolver: Optional[Any] = None
    ):
        self._auth_service = auth_service or SubmissionAuthorizationService()
        self._identity_resolver = identity_resolver or getattr(self._auth_service, "_identity_resolver", None)

    def execute(self, connection: Any, command: CreateFeedbackAnnotationCommand) -> FeedbackAnnotation:
        principal = command.principal
        tenant_str = str(command.tenant_id)
        event_str = str(command.feedback_event_id)

        # 0. Reject RAW verification status immediately
        if command.verification_status == FeedbackVerificationStatus.RAW:
            raise InvalidFeedbackAnnotationError(
                "RAW status cannot be persisted as an annotation revision; RAW is defined as the absence of annotations"
            )

        with tenant_transaction_scope(connection, command.tenant_id):
            # 1. Resolve principal identity
            resolver = self._identity_resolver or getattr(self._auth_service, "_identity_resolver", None)
            resolved_principal = resolver.resolve(connection, principal)
            if not resolved_principal.internal_user_id:
                raise PermissionDeniedError(
                    f"User '{principal.subject}' has no mapped internal user account",
                    action="feedback:annotate"
                )

            # 2. Strict Role Gating: Students unconditionally denied
            if resolved_principal.role == UserRole.STUDENT:
                raise PermissionDeniedError(
                    f"Students are not permitted to annotate feedback events",
                    action="feedback:annotate"
                )

            # 3. Retrieve FeedbackEvent to verify existence and find submission_id
            query_event_sql = """
                SELECT id, submission_id
                FROM feedback_events
                WHERE tenant_id = %s AND id = %s;
            """
            event_row = None
            with connection.cursor() as cur:
                cur.execute(query_event_sql, (tenant_str, event_str))
                event_row = cur.fetchone()

            if not event_row:
                raise ResourceNotFoundError(
                    f"Feedback event '{command.feedback_event_id}' not found",
                    resource_id=event_str
                )

            submission_id = uuid.UUID(str(event_row[1]))

            # 4. Role Authorization for specific verification status
            if command.verification_status in (FeedbackVerificationStatus.ADJUDICATED, FeedbackVerificationStatus.EXCLUDED):
                if resolved_principal.role != UserRole.ADMIN:
                    raise PermissionDeniedError(
                        f"Only tenant administrators may adjudicate or exclude feedback events (caller role: {resolved_principal.role})",
                        action="feedback:adjudicate"
                    )
            elif command.verification_status == FeedbackVerificationStatus.REVIEWED:
                if resolved_principal.role == UserRole.INSTRUCTOR:
                    # Verify instructor is assigned to review this submission
                    self._auth_service.authorize_submission_access(
                        connection=connection,
                        principal=resolved_principal,
                        submission_id=submission_id,
                        action=ResourceAction.REVIEW
                    )
                elif resolved_principal.role != UserRole.ADMIN:
                    raise PermissionDeniedError(
                        f"Role '{resolved_principal.role}' is not permitted to record annotations",
                        action="feedback:annotate"
                    )
            else:
                raise InvalidFeedbackAnnotationError(
                    f"Unsupported annotation verification status: {command.verification_status}"
                )

            # 5. Optimistic Concurrency Check: Check latest revision
            with connection.cursor() as cur:
                cur.execute("""
                    SELECT COALESCE(MAX(annotation_revision), 0)
                    FROM feedback_annotations
                    WHERE tenant_id = %s AND feedback_event_id = %s;
                """, (tenant_str, event_str))
                current_latest_rev = cur.fetchone()[0]

            if current_latest_rev != command.expected_revision:
                raise StaleFeedbackAnnotationRevisionError(
                    feedback_event_id=command.feedback_event_id,
                    expected_revision=command.expected_revision,
                    current_revision=current_latest_rev
                )

            target_revision = command.expected_revision + 1

            # 6. Construct domain annotation entity
            annotation = FeedbackAnnotation(
                id=uuid.uuid4(),
                tenant_id=command.tenant_id,
                feedback_event_id=command.feedback_event_id,
                expected_revision=command.expected_revision,
                annotation_revision=target_revision,
                stage=command.stage,
                error_type=command.error_type,
                reason_code=command.reason_code,
                reviewer_comment=command.reviewer_comment,
                verification_status=command.verification_status,
                actor_id=resolved_principal.internal_user_id,
                created_at=datetime.now(timezone.utc)
            )

            # 7. Insert annotation row
            try:
                with connection.cursor() as cur:
                    insert_sql = """
                        INSERT INTO feedback_annotations (
                            id, tenant_id, feedback_event_id, expected_revision,
                            annotation_revision, stage, error_type, reason_code,
                            reviewer_comment, verification_status, actor_id, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """
                    cur.execute(insert_sql, (
                        str(annotation.id),
                        str(annotation.tenant_id),
                        str(annotation.feedback_event_id),
                        annotation.expected_revision,
                        annotation.annotation_revision,
                        annotation.stage.value if annotation.stage else None,
                        annotation.error_type.value if annotation.error_type else None,
                        annotation.reason_code,
                        annotation.reviewer_comment,
                        annotation.verification_status.value,
                        str(annotation.actor_id),
                        annotation.created_at,
                    ))
                if hasattr(connection, "commit"):
                    connection.commit()
            except Exception as exc:
                if hasattr(connection, "rollback"):
                    try:
                        connection.rollback()
                    except Exception:
                        pass
                pgcode = getattr(exc, "pgcode", None)
                if pgcode == "23505" or "uq_feedback_annotations_tenant_event_rev" in str(exc):
                    raise StaleFeedbackAnnotationRevisionError(
                        feedback_event_id=command.feedback_event_id,
                        expected_revision=command.expected_revision,
                        current_revision=command.expected_revision + 1
                    ) from exc
                raise

            return annotation
