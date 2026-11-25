"""Stateless PostgreSQL repository for inbox deduplication and HTTP idempotency."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Optional, Tuple
from uuid import NAMESPACE_URL, UUID, uuid5

from psycopg2.extras import Json

from seap.adapters.persistence.db import OptimisticLockError


class IdempotencyConflictError(OptimisticLockError):
    """An idempotency key is in flight or was reused for a different request."""


def _row_dict(cursor, row):
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    return {column[0]: value for column, value in zip(cursor.description, row)}


def _fetchone(cursor):
    return _row_dict(cursor, cursor.fetchone())


def _str_uuid(value):
    return str(value) if isinstance(value, UUID) else value


def _execute(cursor, query, params=()):
    return cursor.execute(query, tuple(_str_uuid(value) for value in params))


class InboxRepository:
    """Stateless persistence for consumer deduplication and HTTP idempotency."""

    def __init__(self):
        pass

    def claim_event(self, conn, tenant_id, consumer_name, event_id) -> bool:
        with conn.cursor() as cursor:
            _execute(
                cursor,
                """
                INSERT INTO inbox_events (tenant_id, consumer_name, event_id)
                VALUES (%s, %s, %s)
                ON CONFLICT (tenant_id, consumer_name, event_id) DO NOTHING
                RETURNING event_id
                """,
                (tenant_id, consumer_name, event_id),
            )
            return cursor.fetchone() is not None

    def derive_idempotency_uuid(
        self, tenant_id, principal_scope, operation, key
    ) -> str:
        value = (
            f"seap:idempotency:{tenant_id}:{principal_scope}:{operation}:{key}"
        )
        return str(uuid5(NAMESPACE_URL, value))

    def compute_request_fingerprint(self, method, path, body) -> str:
        canonical = json.dumps(
            {"method": method, "path": path, "body": body},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def begin_http_idempotency(
        self, conn, tenant_id, principal_scope, operation, key, fingerprint
    ) -> Tuple[str, Optional[Dict[str, Any]]]:
        key_uuid = self.derive_idempotency_uuid(
            tenant_id, principal_scope, operation, key
        )
        claimed = self.claim_event(
            conn, tenant_id, f"http_idempotency:{operation}", key_uuid
        )
        if claimed:
            return "CLAIMED", {"idempotency_uuid": key_uuid}

        with conn.cursor() as cursor:
            _execute(
                cursor,
                "SELECT payload FROM outbox_events WHERE tenant_id = %s AND id = %s",
                (tenant_id, key_uuid),
            )
            record = _fetchone(cursor)

        if record is None:
            raise IdempotencyConflictError("in-flight")

        payload = record["payload"]
        if payload.get("fingerprint") != fingerprint:
            raise IdempotencyConflictError("mismatch")
        return "REPLAY", payload

    def finish_http_idempotency(
        self,
        conn,
        tenant_id,
        operation,
        idempotency_uuid,
        fingerprint,
        status_code,
        body,
    ) -> Dict[str, Any]:
        payload = {
            "operation": operation,
            "fingerprint": fingerprint,
            "status_code": int(status_code),
            "body": body,
        }
        with conn.cursor() as cursor:
            _execute(
                cursor,
                """
                INSERT INTO outbox_events (
                    id, tenant_id, event_type, aggregate_type, aggregate_id,
                    payload, published_at
                )
                VALUES (
                    %s, %s, 'HTTP_IDEMPOTENCY_RECORD', 'HttpIdempotency',
                    %s, %s, CURRENT_TIMESTAMP
                )
                RETURNING *
                """,
                (
                    idempotency_uuid,
                    tenant_id,
                    idempotency_uuid,
                    Json(payload),
                ),
            )
            return _fetchone(cursor)
