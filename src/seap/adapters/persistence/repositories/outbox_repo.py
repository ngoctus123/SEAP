"""Stateless PostgreSQL repository for the transactional outbox."""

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


class OutboxRepository:
    """Stateless persistence for events awaiting publication."""

    def __init__(self):
        pass

    def enqueue(
        self,
        conn,
        tenant_id,
        event_type,
        aggregate_type,
        aggregate_id,
        payload,
        schema_version="1.0.0",
        event_id=None,
        published_at=None,
    ) -> Dict[str, Any]:
        with conn.cursor() as cursor:
            _execute(
                cursor,
                """
                INSERT INTO outbox_events (
                    id, tenant_id, event_type, aggregate_type, aggregate_id,
                    payload, schema_version, published_at
                )
                VALUES (
                    COALESCE(%s, gen_random_uuid()), %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING *
                """,
                (
                    event_id,
                    tenant_id,
                    event_type,
                    aggregate_type,
                    aggregate_id,
                    Json(payload),
                    schema_version,
                    published_at,
                ),
            )
            return _fetchone(cursor)

    def fetch_unpublished(self, conn, tenant_id=None, limit=50) -> List[Dict[str, Any]]:
        query = "SELECT * FROM outbox_events WHERE published_at IS NULL"
        params = []
        if tenant_id is not None:
            query += " AND tenant_id = %s"
            params.append(tenant_id)
        query += " ORDER BY created_at, id LIMIT %s FOR UPDATE SKIP LOCKED"
        params.append(limit)
        with conn.cursor() as cursor:
            _execute(cursor, query, params)
            return _fetchall(cursor)

    def mark_published(self, conn, tenant_id, event_id) -> bool:
        with conn.cursor() as cursor:
            _execute(
                cursor,
                """
                UPDATE outbox_events
                SET published_at = CURRENT_TIMESTAMP
                WHERE tenant_id = %s AND id = %s
                """,
                (tenant_id, event_id),
            )
            return cursor.rowcount > 0

    def get_event(self, conn, tenant_id, event_id) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cursor:
            _execute(
                cursor,
                "SELECT * FROM outbox_events WHERE tenant_id = %s AND id = %s",
                (tenant_id, event_id),
            )
            return _fetchone(cursor)

    def list_events_by_type(
        self, conn, tenant_id, event_type, limit=50
    ) -> List[Dict[str, Any]]:
        with conn.cursor() as cursor:
            _execute(
                cursor,
                """
                SELECT * FROM outbox_events
                WHERE tenant_id = %s AND event_type = %s
                ORDER BY created_at, id
                LIMIT %s
                """,
                (tenant_id, event_type, limit),
            )
            return _fetchall(cursor)
