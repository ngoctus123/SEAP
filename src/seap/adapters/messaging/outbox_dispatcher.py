"""Transactional dispatcher for the durable outbox."""

from __future__ import annotations

from typing import Any, Dict, Optional


class OutboxDispatcher:
    """Publish outbox events and mark only successfully published events."""

    def __init__(self, db, outbox_repo, publisher=None) -> None:
        self.db = db
        self.outbox_repo = outbox_repo
        self.publisher = publisher

    def dispatch_batch(
        self,
        tenant_id=None,
        limit: int = 50,
        publisher=None,
    ) -> Dict[str, Any]:
        if isinstance(limit, bool) or int(limit) < 1:
            raise ValueError("limit must be a positive integer")

        active_publisher = publisher if publisher is not None else self.publisher
        if active_publisher is None:
            raise ValueError("A publisher must be supplied to dispatch outbox events")

        session = (
            self.db.tenant_session(str(tenant_id))
            if tenant_id is not None
            else self.db.connection()
        )
        fetched = published = failed = 0
        errors = []

        with session as conn:
            events = self.outbox_repo.fetch_unpublished(
                conn=conn, tenant_id=tenant_id, limit=int(limit)
            )
            events = list(events or ())
            fetched = len(events)

        for event in events:
            try:
                result = active_publisher(event)
                if not result:
                    failed += 1
                    errors.append({
                        "event_id": event.get("id") if isinstance(event, dict) else None,
                        "error": "publisher returned a false value",
                    })
                    continue

                event_tenant_id = event["tenant_id"]
                event_id = event["id"]
                with self.db.tenant_session(str(event_tenant_id)) as conn:
                    self.outbox_repo.mark_published(
                        conn, event_tenant_id, event_id
                    )
                published += 1
            except Exception as exc:
                failed += 1
                errors.append({
                    "event_id": event.get("id") if isinstance(event, dict) else getattr(event, "id", None),
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                })

        return {
            "fetched": fetched,
            "published": published,
            "failed": failed,
            "errors": errors,
        }
