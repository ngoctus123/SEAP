"""Stateless PostgreSQL repositories for review decisions and feedback."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import UUID

from psycopg2.extras import Json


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


def _str_uuid(value):
    return str(value) if isinstance(value, UUID) else value


def _execute(cursor, query, params=()):
    return cursor.execute(query, tuple(_str_uuid(value) for value in params))


class ReviewRepository:
    """Stateless review, feedback, audit, and development identity persistence."""

    def __init__(self):
        pass

    def list_decisions_for_submission(self, conn, tenant_id, submission_id) -> List[Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            _execute(cursor, """
                SELECT rd.*, pr.submission_id, sp.run_id, sp.criterion_id,
                       sp.rubric_revision_id, sp.proposal_revision,
                       pr.created_at AS run_created_at
                FROM review_decisions rd
                JOIN score_proposals sp
                  ON sp.tenant_id = rd.tenant_id AND sp.id = rd.proposal_id
                JOIN pipeline_runs pr
                  ON pr.tenant_id = sp.tenant_id AND pr.id = sp.run_id
                WHERE rd.tenant_id = %s AND pr.submission_id = %s
                ORDER BY pr.created_at DESC, sp.criterion_id, rd.decision_revision DESC,
                         rd.created_at DESC
            """, (tenant_id, submission_id))
            return _fetchall(cursor)
        finally:
            cursor.close()

    def get_latest_decisions_by_criterion(
        self, conn, tenant_id, submission_id, run_id=None
    ) -> Dict[str, Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            if run_id is None:
                _execute(cursor, """
                    SELECT id FROM pipeline_runs
                    WHERE tenant_id = %s AND submission_id = %s
                    ORDER BY input_revision DESC, created_at DESC, id DESC LIMIT 1
                """, (tenant_id, submission_id))
                latest_run = _fetchone(cursor)
                if latest_run is None:
                    return {}
                run_id = latest_run["id"]

            _execute(cursor, """
                SELECT DISTINCT ON (sp.criterion_id)
                       rd.*, pr.submission_id, sp.run_id, sp.criterion_id,
                       sp.rubric_revision_id, sp.proposal_revision
                FROM review_decisions rd
                JOIN score_proposals sp
                  ON sp.tenant_id = rd.tenant_id AND sp.id = rd.proposal_id
                JOIN pipeline_runs pr
                  ON pr.tenant_id = sp.tenant_id AND pr.id = sp.run_id
                WHERE rd.tenant_id = %s AND pr.submission_id = %s AND sp.run_id = %s
                ORDER BY sp.criterion_id, rd.decision_revision DESC,
                         rd.created_at DESC, rd.id DESC
            """, (tenant_id, submission_id, run_id))
            return {str(row["criterion_id"]): row for row in _fetchall(cursor)}
        finally:
            cursor.close()

    def list_feedback_events_for_submission(self, conn, tenant_id, submission_id) -> List[Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            _execute(cursor, """
                SELECT fe.*
                FROM feedback_events fe
                WHERE fe.tenant_id = %s AND fe.submission_id = %s
                ORDER BY fe.created_at DESC, fe.id DESC
            """, (tenant_id, submission_id))
            return _fetchall(cursor)
        finally:
            cursor.close()

    def list_feedback_annotations(self, conn, tenant_id, submission_id) -> List[Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            _execute(cursor, """
                SELECT fa.*, fe.submission_id, fe.run_id, fe.proposal_id,
                       fe.criterion_id, fe.review_decision_id
                FROM feedback_annotations fa
                JOIN feedback_events fe
                  ON fe.tenant_id = fa.tenant_id AND fe.id = fa.feedback_event_id
                WHERE fa.tenant_id = %s AND fe.submission_id = %s
                ORDER BY fa.created_at DESC, fa.id DESC
            """, (tenant_id, submission_id))
            return _fetchall(cursor)
        finally:
            cursor.close()

    def insert_audit_event_if_user_exists(
        self, conn, tenant_id, actor_id, resource_id, action,
        previous_revision, new_revision, trace_id, chain_hash=None
    ) -> Optional[Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            _execute(cursor, "SELECT 1 FROM users WHERE tenant_id = %s AND id = %s",
                     (tenant_id, actor_id))
            if cursor.fetchone() is None:
                return None
            _execute(cursor, """
                INSERT INTO audit_events
                    (tenant_id, actor_id, resource_id, action, previous_revision,
                     new_revision, trace_id, chain_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
            """, (tenant_id, actor_id, resource_id, action, previous_revision,
                  new_revision, trace_id, chain_hash))
            return _fetchone(cursor)
        finally:
            cursor.close()

    def list_audit_events(self, conn, tenant_id, resource_id=None, limit=100) -> List[Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            if resource_id is None:
                _execute(cursor, """
                    SELECT * FROM audit_events WHERE tenant_id = %s
                    ORDER BY created_at DESC, id DESC LIMIT %s
                """, (tenant_id, limit))
            else:
                _execute(cursor, """
                    SELECT * FROM audit_events
                    WHERE tenant_id = %s AND resource_id = %s
                    ORDER BY created_at DESC, id DESC LIMIT %s
                """, (tenant_id, resource_id, limit))
            return _fetchall(cursor)
        finally:
            cursor.close()

    def get_user_by_identity(self, conn, tenant_id, issuer, subject) -> Optional[Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            _execute(cursor, """
                SELECT u.* FROM users u
                JOIN user_identities ui
                  ON ui.tenant_id = u.tenant_id AND ui.user_id = u.id
                WHERE ui.tenant_id = %s AND ui.issuer = %s AND ui.subject = %s
                LIMIT 1
            """, (tenant_id, issuer, subject))
            return _fetchone(cursor)
        finally:
            cursor.close()

    def upsert_user_with_identity(
        self, conn, tenant_id, user_id, email, role, issuer, subject
    ) -> Dict[str, Any]:
        cursor = conn.cursor()
        try:
            _execute(cursor, """
                INSERT INTO users (tenant_id, id, email, role)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (tenant_id, id) DO UPDATE
                    SET email = EXCLUDED.email, role = EXCLUDED.role
                RETURNING *
            """, (tenant_id, user_id, email, role))
            user = _fetchone(cursor)
            _execute(cursor, """
                INSERT INTO user_identities (tenant_id, user_id, issuer, subject)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (tenant_id, issuer, subject) DO UPDATE
                    SET user_id = EXCLUDED.user_id
            """, (tenant_id, user_id, issuer, subject))
            return user
        finally:
            cursor.close()
