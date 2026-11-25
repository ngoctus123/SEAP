"""Stateless PostgreSQL repository for submissions and their upload/audio records."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import UUID

from seap.adapters.persistence.db import OptimisticLockError
from seap.domain.enums import SubmissionStatus
from seap.domain.exceptions import InvalidStateTransitionError
from seap.domain.state_machine import can_transition_submission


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


class SubmissionRepository:
    """Persistence operations; transaction boundaries remain with the caller."""

    def create_submission(
        self, conn, tenant_id, student_id, student_identity_issuer="local_sis",
        submission_id=None, status="UPLOADING",
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                INSERT INTO submissions
                    (id, tenant_id, student_id, student_identity_issuer, status)
                VALUES (COALESCE(%s, gen_random_uuid()), %s, %s, %s, %s)
                RETURNING *
                """,
                (submission_id, tenant_id, student_id, student_identity_issuer, _status(status)),
            )
            return _fetchone(cur)

    def get_submission(self, conn, tenant_id, submission_id) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, 
                "SELECT * FROM submissions WHERE tenant_id = %s AND id = %s",
                (tenant_id, submission_id),
            )
            return _fetchone(cur)

    def list_submissions(
        self, conn, tenant_id, status=None, student_id=None,
        student_identity_issuer=None, reviewer_user_id=None, limit=50, offset=0,
    ) -> List[Dict[str, Any]]:
        clauses = ["s.tenant_id = %s"]
        params = [tenant_id]
        if status is not None:
            clauses.append("s.status = %s")
            params.append(_status(status))
        if student_id is not None:
            clauses.append("s.student_id = %s")
            params.append(student_id)
        if student_identity_issuer is not None:
            clauses.append("s.student_identity_issuer = %s")
            params.append(student_identity_issuer)
        join = ""
        if reviewer_user_id is not None:
            join = """
                INNER JOIN reviewer_assignments ra
                    ON ra.tenant_id = s.tenant_id AND ra.submission_id = s.id
            """
            clauses.append("ra.reviewer_user_id = %s")
            params.append(reviewer_user_id)
        params.extend([limit, offset])
        with conn.cursor() as cur:
            _execute(cur, 
                f"""
                SELECT DISTINCT s.*
                FROM submissions s
                {join}
                WHERE {' AND '.join(clauses)}
                ORDER BY s.created_at DESC, s.id
                LIMIT %s OFFSET %s
                """,
                tuple(params),
            )
            return _fetchall(cur)

    def update_status(
        self, conn, tenant_id, submission_id, new_status,
        expected_current_status=None,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                "SELECT status FROM submissions WHERE tenant_id = %s AND id = %s FOR UPDATE",
                (tenant_id, submission_id),
            )
            row = _fetchone(cur)
            if row is None:
                raise OptimisticLockError(
                    f"Submission {submission_id} does not exist for tenant {tenant_id}"
                )
            current = _status(row["status"])
            target = _status(new_status)
            if expected_current_status is not None and current != _status(expected_current_status):
                raise OptimisticLockError(
                    f"Submission {submission_id} status changed: expected "
                    f"{_status(expected_current_status)}, found {current}"
                )
            try:
                valid = can_transition_submission(SubmissionStatus(current), SubmissionStatus(target))
            except ValueError:
                valid = False
            if not valid:
                raise InvalidStateTransitionError("submission", current, target)
            _execute(cur, 
                """
                UPDATE submissions SET status = %s, updated_at = CURRENT_TIMESTAMP
                WHERE tenant_id = %s AND id = %s AND status = %s
                RETURNING *
                """,
                (target, tenant_id, submission_id, current),
            )
            updated = _fetchone(cur)
            if updated is None:
                raise OptimisticLockError(f"Concurrent status update for submission {submission_id}")
            return updated

    def reopen_submission(self, conn, tenant_id, submission_id) -> Dict[str, Any]:
        return self.update_status(
            conn, tenant_id, submission_id, "IN_REVIEW",
            expected_current_status="FINALIZED",
        )

    def create_upload_session(
        self, conn, tenant_id, submission_id, object_key, expected_bytes,
        expires_at, status="INITIATED", session_id=None,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                INSERT INTO upload_sessions
                    (id, tenant_id, submission_id, object_key, expected_bytes, expires_at, status)
                VALUES (COALESCE(%s, gen_random_uuid()), %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (session_id, tenant_id, submission_id, object_key, expected_bytes, expires_at, _status(status)),
            )
            return _fetchone(cur)

    def get_upload_session(self, conn, tenant_id, upload_session_id) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, 
                "SELECT * FROM upload_sessions WHERE tenant_id = %s AND id = %s",
                (tenant_id, upload_session_id),
            )
            return _fetchone(cur)

    def mark_upload_session_status(
        self, conn, tenant_id, upload_session_id, status,
    ) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                UPDATE upload_sessions SET status = %s
                WHERE tenant_id = %s AND id = %s
                RETURNING *
                """,
                (_status(status), tenant_id, upload_session_id),
            )
            return _fetchone(cur)

    def insert_audio_asset(
        self, conn, tenant_id, submission_id, object_key, object_version,
        sha256, byte_size, duration_ms, transform_revision=1,
        source_asset_id=None, asset_id=None,
    ) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                INSERT INTO audio_assets
                    (id, tenant_id, submission_id, object_key, object_version,
                     sha256, byte_size, duration_ms, transform_revision, source_asset_id)
                VALUES (COALESCE(%s, gen_random_uuid()), %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    asset_id, tenant_id, submission_id, object_key, object_version,
                    sha256, byte_size, duration_ms, transform_revision, source_asset_id,
                ),
            )
            return _fetchone(cur)

    def get_audio_asset(
        self, conn, tenant_id, submission_id, object_version=None,
    ) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            if object_version is None:
                _execute(cur, 
                    """
                    SELECT * FROM audio_assets
                    WHERE tenant_id = %s AND submission_id = %s
                    ORDER BY created_at DESC, id DESC LIMIT 1
                    """,
                    (tenant_id, submission_id),
                )
            else:
                _execute(cur, 
                    """
                    SELECT * FROM audio_assets
                    WHERE tenant_id = %s AND submission_id = %s AND object_version = %s
                    ORDER BY created_at DESC, id DESC LIMIT 1
                    """,
                    (tenant_id, submission_id, object_version),
                )
            return _fetchone(cur)

    def assign_reviewer(self, conn, tenant_id, submission_id, reviewer_user_id) -> Dict[str, Any]:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                INSERT INTO reviewer_assignments (tenant_id, submission_id, reviewer_user_id)
                VALUES (%s, %s, %s)
                ON CONFLICT (tenant_id, submission_id, reviewer_user_id) DO UPDATE
                    SET reviewer_user_id = EXCLUDED.reviewer_user_id
                RETURNING *
                """,
                (tenant_id, submission_id, reviewer_user_id),
            )
            return _fetchone(cur)

    def is_assigned_reviewer(self, conn, tenant_id, submission_id, reviewer_user_id) -> bool:
        with conn.cursor() as cur:
            _execute(cur, 
                """
                SELECT 1 FROM reviewer_assignments
                WHERE tenant_id = %s AND submission_id = %s AND reviewer_user_id = %s
                LIMIT 1
                """,
                (tenant_id, submission_id, reviewer_user_id),
            )
            return cur.fetchone() is not None
