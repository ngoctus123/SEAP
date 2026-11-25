"""Synchronous PostgreSQL connection provider.

Connections are created only when requested. Database-facing exceptions exposed
by this module intentionally omit connection strings and driver messages.
"""
from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from typing import Iterator, Optional
from uuid import UUID

import psycopg2
from psycopg2 import InterfaceError, OperationalError

from seap.auth.tenant_context import tenant_transaction_scope

logger = logging.getLogger(__name__)

_SEARCH_PATH_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class DatabaseError(RuntimeError):
    """Base class for sanitized database errors."""


class DatabaseUnavailableError(DatabaseError):
    """The database could not be reached or the connection was lost."""


class OptimisticLockError(DatabaseError):
    """A concurrent update made the requested revision stale."""


class DatabaseIntegrityError(DatabaseError):
    """A database integrity constraint was violated."""


class SyncConnectionProvider:
    """Create short-lived synchronous psycopg2 connections on demand."""

    def __init__(
        self,
        dsn: str,
        search_path: Optional[str] = None,
        application_name: str = "seap",
        connect_timeout: int = 5,
    ) -> None:
        if search_path is not None and not _SEARCH_PATH_RE.fullmatch(search_path):
            raise ValueError("search_path must be a single valid PostgreSQL identifier")
        if not isinstance(connect_timeout, int) or connect_timeout <= 0:
            raise ValueError("connect_timeout must be a positive integer")
        self.dsn = dsn
        self.search_path = search_path
        self.application_name = application_name
        self.connect_timeout = connect_timeout

    def open_connection(self):
        """Open a connection, translating connectivity failures safely."""
        try:
            conn = psycopg2.connect(
                self.dsn,
                connect_timeout=self.connect_timeout,
                application_name=self.application_name,
                options=(
                    f"-c search_path={self.search_path},public"
                    if self.search_path
                    else None
                ),
            )
            conn.autocommit = False
            return conn
        except (OperationalError, InterfaceError):
            logger.warning("PostgreSQL connection unavailable")
            raise DatabaseUnavailableError(
                "Database is unavailable; verify service availability and configuration."
            ) from None

    @contextmanager
    def connection(self) -> Iterator[object]:
        """Yield a connection and always roll back any uncommitted transaction."""
        conn = self.open_connection()
        try:
            yield conn
        except BaseException:
            try:
                conn.rollback()
            except Exception:
                logger.warning("Database rollback failed during connection cleanup")
            raise
        finally:
            try:
                # Use cases may commit internally; rollback is harmless when idle.
                conn.rollback()
            except Exception:
                logger.warning("Database rollback failed during connection cleanup")
            try:
                conn.close()
            except Exception:
                logger.warning("Database connection close failed")

    @contextmanager
    def tenant_session(self, tenant_id: UUID, commit: bool = True) -> Iterator[object]:
        """Yield a tenant-scoped connection and optionally commit on success."""
        with self.connection() as conn:
            with tenant_transaction_scope(conn, tenant_id):
                yield conn
                if commit:
                    conn.commit()

    def healthcheck(self) -> bool:
        """Return whether a trivial query succeeds, without exposing driver details."""
        try:
            with self.connection() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT 1")
                    return cursor.fetchone() == (1,)
        except Exception:
            logger.warning("PostgreSQL healthcheck failed")
            return False
