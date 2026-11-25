"""Stateless PostgreSQL repository for immutable assessment report versions."""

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


class ReportRepository:
    """Stateless persistence for versioned assessment reports."""

    def __init__(self):
        pass

    def publish_report(
        self, conn, tenant_id, submission_id, run_id, content_sha256,
        storage_ref, provenance_json, published_by, report_id=None
    ) -> Dict[str, Any]:
        cursor = conn.cursor()
        try:
            _execute(cursor, """
                SELECT COALESCE(MAX(report_version), 0) + 1 AS next_version
                FROM assessment_reports
                WHERE tenant_id = %s AND submission_id = %s
            """, (tenant_id, submission_id))
            report_version = _fetchone(cursor)["next_version"]

            # The application role is intentionally allowed to update this column only.
            _execute(cursor, """
                UPDATE assessment_reports SET is_latest = FALSE
                WHERE tenant_id = %s AND submission_id = %s AND is_latest = TRUE
            """, (tenant_id, submission_id))

            if report_id is None:
                _execute(cursor, """
                    INSERT INTO assessment_reports
                        (tenant_id, submission_id, run_id, report_version, is_latest,
                         content_sha256, storage_ref, provenance_json, published_by)
                    VALUES (%s, %s, %s, %s, TRUE, %s, %s, %s, %s)
                    RETURNING *
                """, (tenant_id, submission_id, run_id, report_version,
                      content_sha256, storage_ref, Json(provenance_json or {}), published_by))
            else:
                _execute(cursor, """
                    INSERT INTO assessment_reports
                        (id, tenant_id, submission_id, run_id, report_version, is_latest,
                         content_sha256, storage_ref, provenance_json, published_by)
                    VALUES (%s, %s, %s, %s, %s, TRUE, %s, %s, %s, %s)
                    RETURNING *
                """, (report_id, tenant_id, submission_id, run_id, report_version,
                      content_sha256, storage_ref, Json(provenance_json or {}), published_by))
            return _fetchone(cursor)
        finally:
            cursor.close()

    def get_report(self, conn, tenant_id, submission_id, version=None) -> Optional[Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            if version is None:
                _execute(cursor, """
                    SELECT * FROM assessment_reports
                    WHERE tenant_id = %s AND submission_id = %s AND is_latest = TRUE
                    LIMIT 1
                """, (tenant_id, submission_id))
            else:
                _execute(cursor, """
                    SELECT * FROM assessment_reports
                    WHERE tenant_id = %s AND submission_id = %s AND report_version = %s
                    LIMIT 1
                """, (tenant_id, submission_id, version))
            return _fetchone(cursor)
        finally:
            cursor.close()

    def list_reports(self, conn, tenant_id, submission_id) -> List[Dict[str, Any]]:
        cursor = conn.cursor()
        try:
            _execute(cursor, """
                SELECT * FROM assessment_reports
                WHERE tenant_id = %s AND submission_id = %s
                ORDER BY report_version DESC
            """, (tenant_id, submission_id))
            return _fetchall(cursor)
        finally:
            cursor.close()
