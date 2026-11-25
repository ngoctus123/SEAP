"""Dead-letter recording and controlled replay for pipeline stages."""
from __future__ import annotations

import random
import uuid
from typing import Any, Optional

from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.auth.principal import UserRole


class TransientError(Exception):
    """An error that may succeed when retried."""

    def __init__(
        self,
        message: str,
        error_code: str,
        retry_after_seconds: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.retry_after_seconds = retry_after_seconds


class PermanentError(Exception):
    """An error that should not be retried automatically."""

    def __init__(self, message: str, error_code: str) -> None:
        super().__init__(message)
        self.error_code = error_code


class DLQReplayError(Exception):
    """Base exception for dead-letter replay failures."""


class StaleRevisionError(DLQReplayError):
    """The pipeline run has changed since the dead letter was recorded."""


def compute_backoff_seconds(
    attempt: int,
    base_seconds: float = 1.0,
    max_seconds: float = 60.0,
    jitter_ratio: float = 0.25,
    rng: Any = None,
) -> float:
    """Return capped exponential backoff with symmetric proportional jitter."""
    if attempt < 1:
        raise ValueError("attempt must be at least 1")
    if base_seconds < 0 or max_seconds < 0:
        raise ValueError("backoff bounds must be non-negative")
    if not 0 <= jitter_ratio <= 1:
        raise ValueError("jitter_ratio must be between 0 and 1")

    random_source = rng if rng is not None else random
    nominal = min(float(max_seconds), float(base_seconds) * (2 ** (attempt - 1)))
    jitter = nominal * jitter_ratio
    return max(0.0, min(float(max_seconds), nominal + random_source.uniform(-jitter, jitter)))


class DLQReplayService:
    """Persist dead letters and authorize revision-safe manual stage replay."""

    def __init__(
        self,
        db,
        auth_service,
        identity_resolver,
        pipeline_repo,
        outbox_repo,
        review_repo,
    ) -> None:
        self.db = db
        self.auth_service = auth_service
        self.identity_resolver = identity_resolver
        self.pipeline_repo = pipeline_repo
        self.outbox_repo = outbox_repo
        self.review_repo = review_repo

    def record_dead_letter(
        self,
        conn,
        tenant_id,
        run_id,
        stage_name,
        input_revision,
        error_code,
        error_message,
        worker_id=None,
        stage_execution_id=None,
    ):
        """Enqueue a durable event describing a stage moved to the dead-letter queue."""
        return self.outbox_repo.enqueue(
            conn=conn,
            tenant_id=tenant_id,
            event_type="DLQ_DEAD_LETTER",
            aggregate_type="StageExecution",
            aggregate_id=stage_execution_id or run_id,
            payload={
                "run_id": str(run_id),
                "stage_name": stage_name,
                "input_revision": int(input_revision),
                "error_code": error_code,
                "error_message": error_message,
                "worker_id": worker_id,
                "stage_execution_id": (
                    str(stage_execution_id) if stage_execution_id is not None else None
                ),
            },
        )

    def replay_stage(
        self,
        principal,
        tenant_id,
        run_id,
        stage_name,
        expected_input_revision,
        reason,
        trace_id=None,
    ):
        """Replay a dead-lettered stage after tenant, role, and revision checks."""
        effective_trace_id = trace_id or str(uuid.uuid4())
        with self.db.tenant_session(str(tenant_id)) as conn:
            if str(principal.tenant_id) != str(tenant_id):
                raise ResourceNotFoundError(
                    "Pipeline run not found",
                    resource_id=str(run_id),
                )
            if principal.role != UserRole.ADMIN:
                raise PermissionDeniedError(
                    "Only tenant administrators may replay dead-lettered stages",
                    action="REPLAY_DEAD_LETTER",
                )

            resolved_principal = self.identity_resolver.resolve(conn, principal)
            run = self.pipeline_repo.get_run(conn, tenant_id, run_id)
            if run is None:
                raise ResourceNotFoundError(
                    "Pipeline run not found",
                    resource_id=str(run_id),
                )

            current_revision = int(run["input_revision"])
            if current_revision != int(expected_input_revision):
                raise StaleRevisionError(
                    f"Pipeline run revision is {current_revision}; "
                    f"expected {int(expected_input_revision)}"
                )

            stage = self.pipeline_repo.replay_dead_letter_stage(
                conn,
                tenant_id,
                run_id,
                stage_name,
                expected_input_revision,
            )
            self.outbox_repo.enqueue(
                conn=conn,
                tenant_id=tenant_id,
                event_type="pipeline.stage.replay_requested",
                aggregate_type="StageExecution",
                aggregate_id=stage.get("id") or run_id,
                payload={
                    "run_id": str(run_id),
                    "stage_name": stage_name,
                    "input_revision": int(expected_input_revision),
                    "reason": reason,
                    "trace_id": effective_trace_id,
                },
            )
            self.review_repo.insert_audit_event_if_user_exists(
                conn=conn,
                tenant_id=tenant_id,
                actor_id=resolved_principal.internal_user_id,
                resource_id=stage.get("id") or run_id,
                action="PIPELINE_STAGE_DLQ_REPLAY",
                previous_revision=current_revision,
                new_revision=current_revision,
                trace_id=effective_trace_id,
            )
            return stage
