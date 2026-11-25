"""Stateless PostgreSQL repository for immutable rubric revisions."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import UUID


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


class RubricRepository:
    """Read-only access to published rubric definitions; callers own transactions."""

    def __init__(self):
        pass

    def get_active_revision(
        self, conn, tenant_id, rubric_key="seap_vi_it_presentation_exp_v1",
        revision=None,
    ) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            if revision is None:
                _execute(cur, """
                    SELECT *
                    FROM rubric_revisions
                    WHERE tenant_id = %s AND rubric_key = %s AND status = 'PUBLISHED'
                    ORDER BY revision DESC
                    LIMIT 1
                """, (tenant_id, rubric_key))
            else:
                _execute(cur, """
                    SELECT *
                    FROM rubric_revisions
                    WHERE tenant_id = %s AND rubric_key = %s AND revision = %s
                    LIMIT 1
                """, (tenant_id, rubric_key, revision))
            return _fetchone(cur)

    def get_revision_by_id(self, conn, tenant_id, rubric_revision_id):
        with conn.cursor() as cur:
            _execute(cur, """
                SELECT *
                FROM rubric_revisions
                WHERE tenant_id = %s AND id = %s
                LIMIT 1
            """, (tenant_id, rubric_revision_id))
            return _fetchone(cur)

    def list_criteria(self, conn, tenant_id, rubric_revision_id) -> List[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, """
                SELECT *
                FROM rubric_criteria
                WHERE tenant_id = %s AND rubric_revision_id = %s
                ORDER BY ordinal_position, criterion_key
            """, (tenant_id, rubric_revision_id))
            return _fetchall(cur)

    def list_levels(self, conn, tenant_id, rubric_revision_id, criterion_id=None):
        query = """
            SELECT rl.*
            FROM rubric_levels AS rl
            JOIN rubric_criteria AS rc
              ON rc.tenant_id = rl.tenant_id
             AND rc.id = rl.criterion_id
             AND rc.rubric_revision_id = rl.rubric_revision_id
            WHERE rl.tenant_id = %s AND rl.rubric_revision_id = %s
        """
        params = [tenant_id, rubric_revision_id]
        if criterion_id is not None:
            query += " AND rl.criterion_id = %s"
            params.append(criterion_id)
        query += " ORDER BY rl.ordinal_position"
        with conn.cursor() as cur:
            _execute(cur, query, params)
            return _fetchall(cur)

    def list_observable_rules(
        self, conn, tenant_id, rubric_revision_id, criterion_id=None
    ):
        query = """
            SELECT obr.*
            FROM observable_rules AS obr
            JOIN rubric_criteria AS rc
              ON rc.tenant_id = obr.tenant_id
             AND rc.id = obr.criterion_id
             AND rc.rubric_revision_id = obr.rubric_revision_id
            WHERE obr.tenant_id = %s AND obr.rubric_revision_id = %s
        """
        params = [tenant_id, rubric_revision_id]
        if criterion_id is not None:
            query += " AND obr.criterion_id = %s"
            params.append(criterion_id)
        query += " ORDER BY obr.rule_code"
        with conn.cursor() as cur:
            _execute(cur, query, params)
            return _fetchall(cur)
