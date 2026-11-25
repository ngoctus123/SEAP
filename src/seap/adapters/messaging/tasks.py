"""Celery tasks for idempotent SEAP pipeline execution."""

from __future__ import annotations

from typing import Any, Callable

from seap.adapters.messaging.celery_app import celery_app
from seap.adapters.messaging.dlq import (
    PermanentError,
    TransientError,
    compute_backoff_seconds,
)
from seap.bootstrap.container import build_worker_container


def consume_event_idempotently(
    container: Any,
    tenant_id: Any,
    consumer_name: str,
    event_id: Any,
    handler: Callable[[], Any],
) -> Any:
    """Claim and commit an inbox event before invoking its independent handler."""
    with container.db.tenant_session(str(tenant_id)) as conn:
        claimed = container.inbox_repo.claim_event(
            conn, tenant_id, consumer_name, event_id
        )
        if not claimed:
            return {"status": "DUPLICATE", "event_id": str(event_id)}
        conn.commit()
    return handler()


def _retry(task, exc: Exception, max_attempts: int):
    attempt = int(getattr(task.request, "retries", 0)) + 1
    if attempt >= int(max_attempts):
        raise exc
    raise task.retry(
        exc=exc,
        countdown=compute_backoff_seconds(attempt),
        max_retries=max(0, int(max_attempts) - 1),
    )


def _worker_id(task, worker_id):
    return worker_id or getattr(task.request, "id", None) or "seap-worker"


def _execute_with_idempotency(
    container: Any,
    tenant_id: Any,
    event_id: Any,
    consumer_name: str,
    handler: Callable[[], Any],
):
    if event_id is None:
        return handler()
    return consume_event_idempotently(
        container, tenant_id, consumer_name, event_id, handler
    )


@celery_app.task(bind=True, name="seap.run_pipeline", queue="seap_pipeline")
def run_pipeline_task(
    self,
    tenant_id,
    run_id,
    worker_id=None,
    input_revision=None,
    event_id=None,
    max_attempts=3,
):
    """Execute all pipeline stages for a run."""
    container = build_worker_container()

    def execute():
        try:
            result = container.pipeline_executor.execute_run(
                tenant_id,
                run_id,
                worker_id=_worker_id(self, worker_id),
                input_revision=input_revision,
                max_attempts=max_attempts,
            )
        except TransientError as exc:
            _retry(self, exc, max_attempts)
        except PermanentError as exc:
            return {
                "status": "DEAD_LETTERED",
                "error": str(exc),
                "error_code": getattr(exc, "error_code", None),
            }

        if isinstance(result, dict) and result.get("status") == "RETRY_WAIT":
            _retry(
                self,
                TransientError(
                    result.get("error", "Pipeline execution is waiting for retry"),
                    result.get("error_code") or "PIPELINE_RETRY_WAIT",
                ),
                max_attempts,
            )
        return result

    return _execute_with_idempotency(
        container, tenant_id, event_id, "seap.run_pipeline", execute
    )


@celery_app.task(bind=True, name="seap.run_stage", queue="seap_pipeline")
def run_stage_task(
    self,
    tenant_id,
    run_id,
    stage_name,
    worker_id=None,
    input_revision=None,
    event_id=None,
    max_attempts=3,
):
    """Execute one pipeline stage."""
    container = build_worker_container()

    def execute():
        try:
            result = container.pipeline_executor.execute_stage(
                tenant_id,
                run_id,
                stage_name,
                worker_id=_worker_id(self, worker_id),
                input_revision=input_revision,
                max_attempts=max_attempts,
            )
        except TransientError as exc:
            _retry(self, exc, max_attempts)
        except PermanentError as exc:
            return {
                "status": "DEAD_LETTERED",
                "error": str(exc),
                "error_code": getattr(exc, "error_code", None),
            }

        if isinstance(result, dict) and result.get("status") == "RETRY_WAIT":
            _retry(
                self,
                TransientError(
                    result.get("error", "Stage execution is waiting for retry"),
                    result.get("error_code") or "PIPELINE_STAGE_RETRY_WAIT",
                ),
                max_attempts,
            )
        return result

    return _execute_with_idempotency(
        container, tenant_id, event_id, "seap.run_stage", execute
    )


@celery_app.task(bind=True, name="seap.dispatch_outbox", queue="seap_pipeline")
def dispatch_outbox_task(self, tenant_id=None, limit=50):
    """Publish pending outbox events to their registered Celery task names."""
    container = build_worker_container()

    def publish(event):
        event_type = (
            event.get("event_type")
            if isinstance(event, dict)
            else getattr(event, "event_type", None)
        )
        payload = (
            event.get("payload", {})
            if isinstance(event, dict)
            else getattr(event, "payload", {})
        )
        if not event_type:
            raise ValueError("Outbox event is missing event_type")
        return celery_app.send_task(str(event_type), kwargs=dict(payload or {}))

    return container.outbox_dispatcher.dispatch_batch(
        tenant_id=tenant_id,
        limit=limit,
        publisher=publish,
    )
