"""Stateless PostgreSQL repository for pipeline runs and fenced stage leases."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import UUID

from seap.adapters.persistence.db import OptimisticLockError
from seap.domain.enums import StageStatus
from seap.domain.exceptions import InvalidStateTransitionError, StaleFencingTokenError
from seap.domain.state_machine import can_transition_stage


def _row_dict(cursor, row):
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    return {column[0]: value for column, value in zip(cursor.description, row)}


def _fetchone(cursor):
    return _row_dict(cursor, cursor.fetchone())


def _fetchall(cursor):
    return [_row_dict(cursor, row) for row in cursor.fetchall()]


def _status(value):
    return value.value if hasattr(value, "value") else str(value)


def _uuid(value):
    return UUID(str(value)) if value is not None and not isinstance(value, UUID) else value


def _str_uuid(value):
    return str(value) if isinstance(value, UUID) else value


def _execute(cursor, query, params=()):
    return cursor.execute(query, tuple(_str_uuid(value) for value in params))


class PipelineRepository:
    """Persistence operations; callers own transactions and connection lifecycle."""

    def create_run(
        self, conn, tenant_id, submission_id, rubric_revision_id, config_hash,
        input_revision=1, rubric_revision=1, status="PROCESSING", run_id=None,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                INSERT INTO pipeline_runs
                    (id, tenant_id, submission_id, rubric_revision_id, config_hash,
                     input_revision, rubric_revision, status)
                VALUES (COALESCE(%s, gen_random_uuid()), %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    run_id, tenant_id, submission_id, rubric_revision_id, config_hash,
                    input_revision, rubric_revision, _status(status),
                ),
            )
            return _fetchone(cur)

    def get_run(self, conn, tenant_id, run_id) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, 
                "SELECT * FROM pipeline_runs WHERE tenant_id = %s AND id = %s",
                (tenant_id, run_id),
            )
            return _fetchone(cur)

    def get_latest_run_for_submission(
        self, conn, tenant_id, submission_id,
    ) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                SELECT * FROM pipeline_runs
                WHERE tenant_id = %s AND submission_id = %s
                ORDER BY input_revision DESC, created_at DESC, id DESC LIMIT 1
                """,
                (tenant_id, submission_id),
            )
            return _fetchone(cur)

    def update_run_status(self, conn, tenant_id, run_id, status) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                UPDATE pipeline_runs SET status = %s
                WHERE tenant_id = %s AND id = %s
                RETURNING *
                """,
                (_status(status), tenant_id, run_id),
            )
            return _fetchone(cur)

    def bump_input_revision(
        self, conn, tenant_id, run_id, expected_revision,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                UPDATE pipeline_runs
                SET input_revision = input_revision + 1
                WHERE tenant_id = %s AND id = %s AND input_revision = %s
                RETURNING *
                """,
                (tenant_id, run_id, expected_revision),
            )
            row = _fetchone(cur)
            if row is None:
                raise OptimisticLockError(
                    f"Pipeline run {run_id} input_revision did not match {expected_revision}"
                )
            return row

    def ensure_stage_execution(
        self, conn, tenant_id, run_id, stage_name, input_revision,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                INSERT INTO stage_executions
                    (tenant_id, run_id, stage_name, input_revision)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (tenant_id, run_id, stage_name, input_revision) DO NOTHING
                """,
                (tenant_id, run_id, stage_name, input_revision),
            )
            _execute(cur, 
                """
                SELECT * FROM stage_executions
                WHERE tenant_id = %s AND run_id = %s
                  AND stage_name = %s AND input_revision = %s
                """,
                (tenant_id, run_id, stage_name, input_revision),
            )
            row = _fetchone(cur)
            if row is None:
                raise OptimisticLockError(
                    f"Could not ensure stage {stage_name} for pipeline run {run_id}"
                )
            return row

    def claim_stage_lease(
        self, conn, tenant_id, run_id, stage_name, input_revision,
        worker_id, lease_ttl_seconds=120,
    ) -> Optional[Dict[str, Any]]:
        self.ensure_stage_execution(conn, tenant_id, run_id, stage_name, input_revision)
        with conn.cursor() as cur:
            _execute(cur, 
                """
                UPDATE stage_executions
                SET status = 'RUNNING',
                    worker_id = %s,
                    lease_until = CURRENT_TIMESTAMP + (%s * INTERVAL '1 second'),
                    fencing_token = fencing_token + 1,
                    attempts = attempts + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE tenant_id = %s AND run_id = %s AND stage_name = %s
                  AND input_revision = %s
                  AND (
                    status IN ('PENDING', 'RETRY_WAIT')
                    OR (status = 'RUNNING' AND (lease_until IS NULL OR lease_until < CURRENT_TIMESTAMP))
                  )
                RETURNING *
                """,
                (
                    worker_id, lease_ttl_seconds, tenant_id, run_id,
                    stage_name, input_revision,
                ),
            )
            return _fetchone(cur)

    def renew_stage_lease(
        self, conn, tenant_id, run_id, stage_name, input_revision,
        worker_id, fencing_token, lease_ttl_seconds=120,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                UPDATE stage_executions
                SET lease_until = CURRENT_TIMESTAMP + (%s * INTERVAL '1 second'),
                    updated_at = CURRENT_TIMESTAMP
                WHERE tenant_id = %s AND run_id = %s AND stage_name = %s
                  AND input_revision = %s AND status = 'RUNNING'
                  AND worker_id = %s AND fencing_token = %s
                  AND lease_until >= CURRENT_TIMESTAMP
                RETURNING *
                """,
                (
                    lease_ttl_seconds, tenant_id, run_id, stage_name,
                    input_revision, worker_id, fencing_token,
                ),
            )
            row = _fetchone(cur)
            if row is None:
                raise StaleFencingTokenError(
                    -1, fencing_token, "lease renewal rejected (owner/token mismatch or lease expired)"
                )
            return row

    def complete_stage(
        self, conn, tenant_id, run_id, stage_name, input_revision,
        worker_id, fencing_token, output_artifact_id=None,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                UPDATE stage_executions
                SET status = 'SUCCEEDED', output_artifact_id = %s,
                    worker_id = NULL, lease_until = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE tenant_id = %s AND run_id = %s AND stage_name = %s
                  AND input_revision = %s AND status = 'RUNNING'
                  AND worker_id = %s AND fencing_token = %s
                  AND lease_until >= CURRENT_TIMESTAMP
                RETURNING *
                """,
                (
                    output_artifact_id, tenant_id, run_id, stage_name,
                    input_revision, worker_id, fencing_token,
                ),
            )
            row = _fetchone(cur)
            if row is None:
                raise StaleFencingTokenError(
                    -1, fencing_token, "stage completion rejected (owner/token mismatch or lease expired)"
                )
            return row

    def fail_stage(
        self, conn, tenant_id, run_id, stage_name, input_revision,
        worker_id, fencing_token, retryable=True,
        output_artifact_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        target = "RETRY_WAIT" if retryable else "DEAD_LETTERED"
        with conn.cursor() as cur:
            _execute(cur, 
                """
                UPDATE stage_executions
                SET status = %s, output_artifact_id = COALESCE(%s, output_artifact_id),
                    worker_id = NULL, lease_until = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE tenant_id = %s AND run_id = %s AND stage_name = %s
                  AND input_revision = %s AND status = 'RUNNING'
                  AND worker_id = %s AND fencing_token = %s
                  AND lease_until >= CURRENT_TIMESTAMP
                RETURNING *
                """,
                (
                    target, output_artifact_id, tenant_id, run_id, stage_name, input_revision,
                    worker_id, fencing_token,
                ),
            )
            row = _fetchone(cur)
            if row is None:
                raise StaleFencingTokenError(
                    -1, fencing_token, "stage failure update rejected (owner/token mismatch or lease expired)"
                )
            return row

    def get_stage_execution(
        self, conn, tenant_id, run_id, stage_name, input_revision,
    ) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                SELECT * FROM stage_executions
                WHERE tenant_id = %s AND run_id = %s
                  AND stage_name = %s AND input_revision = %s
                """,
                (tenant_id, run_id, stage_name, input_revision),
            )
            return _fetchone(cur)

    def get_latest_stage_for_run(
        self, conn, tenant_id, run_id, stage_name=None,
    ) -> Optional[Dict[str, Any]]:
        clauses = ["tenant_id = %s", "run_id = %s"]
        params = [tenant_id, run_id]
        if stage_name is not None:
            clauses.append("stage_name = %s")
            params.append(stage_name)
        with conn.cursor() as cur:
            _execute(cur, 
                f"""
                SELECT * FROM stage_executions
                WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC, updated_at DESC, id DESC LIMIT 1
                """,
                tuple(params),
            )
            return _fetchone(cur)

    def list_stages_for_run(self, conn, tenant_id, run_id) -> List[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                SELECT * FROM stage_executions
                WHERE tenant_id = %s AND run_id = %s
                ORDER BY created_at, stage_name, input_revision
                """,
                (tenant_id, run_id),
            )
            return _fetchall(cur)

    def replay_dead_letter_stage(
        self, conn, tenant_id, run_id, stage_name, input_revision,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                SELECT status FROM stage_executions
                WHERE tenant_id = %s AND run_id = %s
                  AND stage_name = %s AND input_revision = %s
                FOR UPDATE
                """,
                (tenant_id, run_id, stage_name, input_revision),
            )
            current_row = _fetchone(cur)
            if current_row is None:
                raise OptimisticLockError(
                    f"Stage {stage_name} does not exist for pipeline run {run_id}"
                )
            current = _status(current_row["status"])
            target = StageStatus.PENDING.value
            try:
                valid = can_transition_stage(StageStatus(current), StageStatus(target))
            except ValueError:
                valid = False
            if not valid:
                raise InvalidStateTransitionError("stage_execution", current, target)
            _execute(cur, 
                """
                UPDATE stage_executions
                SET status = 'PENDING', worker_id = NULL, lease_until = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE tenant_id = %s AND run_id = %s AND stage_name = %s
                  AND input_revision = %s AND status = 'DEAD_LETTERED'
                RETURNING *
                """,
                (tenant_id, run_id, stage_name, input_revision),
            )
            row = _fetchone(cur)
            if row is None:
                raise OptimisticLockError(
                    f"Stage {stage_name} changed before dead-letter replay"
                )
            return row
