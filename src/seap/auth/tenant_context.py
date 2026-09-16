"""
PostgreSQL Tenant Context Manager for Row-Level Security (RLS).
Sets transaction-scoped session variable 'seap.current_tenant_id'.
Guarantees fail-closed isolation, nested scope guards, driver contracts,
and zero tenant leakage across connection pool reuses.

Connection Ownership & Scope Contract:
- Single-Threaded: A connection must be owned and used by a single thread/request within
  a transaction scope (standard PEP 249 and SQLAlchemy execution models).
- Scope Bounds: 'tenant_transaction_scope' binds 'SET LOCAL seap.current_tenant_id'
  to the active database transaction.
- Lifecycle Safety: If transaction boundaries change (e.g. commit or new transaction),
  nested scopes replay the tenant context to ensure synchronization between the database
  session state and the tenant registry. If a cleanup error occurs, the connection is
  actively invalidated to prevent corrupted session state from leaking back into a connection pool.
"""

from __future__ import annotations

from contextlib import contextmanager
import re
import threading
from typing import Any, Dict, Optional
import uuid

try:
    import psycopg2
    import psycopg2.extensions
except ImportError:
    psycopg2 = None

try:
    from sqlalchemy import text
    from sqlalchemy.engine import Connection as SaConnection
except ImportError:
    SaConnection = None
    text = None


# Thread-safe in-memory mapping of active tenant contexts keyed by id(connection).
# Avoids calling setattr on underlying C-level driver connection objects (e.g. psycopg2.extensions.connection).
_ACTIVE_TENANT_CONTEXTS: dict[int, str] = {}
_CONTEXT_LOCK = threading.Lock()


_SQLSTATE_PATTERN = re.compile(r"^[0-9A-Z]{5}$")


def _safe_error_summary(exc: BaseException) -> str:
    """
    Extract safe, sanitized error classification without raw message interpolation.
    Guarantees zero secret/token leakage into exception strings or chained traces.
    Strictly validates SQLSTATE format (5 uppercase alphanumeric characters) to reject
    synthetic injection markers.
    """
    err_type = type(exc).__name__
    pgcode = getattr(exc, "pgcode", None)
    if isinstance(pgcode, str) and _SQLSTATE_PATTERN.match(pgcode):
        return f"{err_type} [SQLSTATE {pgcode}]"
    return err_type


def _validate_tenant_id(tenant_id: Any) -> uuid.UUID:
    if isinstance(tenant_id, uuid.UUID):
        return tenant_id
    try:
        return uuid.UUID(str(tenant_id))
    except Exception as exc:
        raise ValueError(f"tenant_id must be a valid UUID, got '{tenant_id}'") from exc


def _is_dbapi_connection(conn: Any) -> bool:
    return hasattr(conn, "cursor") and not (SaConnection is not None and isinstance(conn, SaConnection))


def _is_sqlalchemy_connection(conn: Any) -> bool:
    if SaConnection is not None and isinstance(conn, SaConnection):
        return True
    return hasattr(conn, "execute") and hasattr(conn, "in_transaction")


def _is_transaction_aborted(conn: Any) -> bool:
    """Check if PostgreSQL connection is currently in an aborted transaction error state (25P02)."""
    # 1. DBAPI connection (e.g. psycopg2)
    if _is_dbapi_connection(conn):
        info = getattr(conn, "info", None)
        if info is not None and hasattr(info, "transaction_status"):
            # TRANSACTION_STATUS_ERROR == 3, TRANSACTION_STATUS_UNKNOWN == 4
            if info.transaction_status in (3, 4):
                return True
        if getattr(conn, "closed", False):
            return True

    # 2. SQLAlchemy 2.0 connection
    elif _is_sqlalchemy_connection(conn):
        if getattr(conn, "invalidated", False) or getattr(conn, "closed", False):
            return True
        # Check underlying DBAPI connection if exposed
        raw_dbapi = getattr(conn, "connection", None) or getattr(conn, "dbapi_connection", None)
        if raw_dbapi is not None:
            raw_info = getattr(raw_dbapi, "info", None)
            if raw_info is not None and hasattr(raw_info, "transaction_status"):
                if raw_info.transaction_status in (3, 4):
                    return True
        # Check SQLAlchemy transaction state
        if hasattr(conn, "get_transaction"):
            try:
                trans = conn.get_transaction()
                if trans is not None and hasattr(trans, "is_active") and not trans.is_active:
                    return True
            except Exception:
                pass

    return False


def _invalidate_connection(connection: Any) -> None:
    """
    Actively invalidate or close a connection when tenant context cleanup fails.
    Guarantees that a connection with potentially dirty/uncleared database session state
    cannot be returned to a connection pool or reused by subsequent requests.
    """
    if _is_sqlalchemy_connection(connection):
        try:
            if hasattr(connection, "invalidate"):
                connection.invalidate()
        except Exception:
            pass
    elif _is_dbapi_connection(connection):
        try:
            if hasattr(connection, "rollback"):
                connection.rollback()
        except Exception:
            pass
        try:
            if hasattr(connection, "close"):
                connection.close()
        except Exception:
            pass


def set_transaction_tenant_context(connection: Any, tenant_id: uuid.UUID) -> None:
    """
    Set the tenant context for the current transaction in PostgreSQL.
    Executes 'SET LOCAL seap.current_tenant_id = <uuid>;'.
    SET LOCAL is strictly scoped to the active transaction and automatically
    reverts upon transaction commit or rollback, preventing connection pool leaks.
    """
    t_uuid = _validate_tenant_id(tenant_id)
    t_str = str(t_uuid)
    conn_id = id(connection)

    if _is_dbapi_connection(connection):
        if getattr(connection, "autocommit", False):
            raise ValueError("tenant_transaction_scope cannot be used on an autocommit connection. A transaction must be active.")
        with connection.cursor() as cur:
            cur.execute("SET LOCAL seap.current_tenant_id = %s;", (t_str,))
        with _CONTEXT_LOCK:
            _ACTIVE_TENANT_CONTEXTS[conn_id] = t_str

    elif _is_sqlalchemy_connection(connection):
        if not connection.in_transaction():
            raise ValueError("tenant_transaction_scope requires an active transaction. Start a transaction using connection.begin().")
        connection.execute(text("SET LOCAL seap.current_tenant_id = :tid"), {"tid": t_str})
        with _CONTEXT_LOCK:
            _ACTIVE_TENANT_CONTEXTS[conn_id] = t_str

    else:
        raise TypeError(f"Unsupported connection type: '{type(connection).__name__}'. Expected PEP 249 DBAPI connection or SQLAlchemy 2.0 Connection.")


def get_current_tenant_id(connection: Any) -> Optional[str]:
    """
    Return the active tenant ID string for the given connection, or None if unset.
    """
    with _CONTEXT_LOCK:
        return _ACTIVE_TENANT_CONTEXTS.get(id(connection))


def clear_transaction_tenant_context(connection: Any, suppress_sql_errors: bool = False) -> None:
    """
    Explicitly clear the tenant context for the current transaction.
    - Always clears internal tracking state under thread lock.
    - If transaction is aborted (25P02), avoids issuing SET LOCAL.
    - If SET LOCAL fails:
      1. Actively invalidates/closes the connection to prevent dirty pool reuse.
      2. If suppress_sql_errors is False, raises RuntimeError with sanitized error summary
         and 'from None' to prevent secret leakage in chained tracebacks.
    """
    conn_id = id(connection)
    with _CONTEXT_LOCK:
        _ACTIVE_TENANT_CONTEXTS.pop(conn_id, None)

    if _is_transaction_aborted(connection):
        return

    try:
        if _is_dbapi_connection(connection):
            with connection.cursor() as cur:
                cur.execute("SET LOCAL seap.current_tenant_id = '';")
        elif _is_sqlalchemy_connection(connection):
            if connection.in_transaction():
                connection.execute(text("SET LOCAL seap.current_tenant_id = ''"))
    except Exception as exc:
        _invalidate_connection(connection)
        if not suppress_sql_errors:
            safe_summary = _safe_error_summary(exc)
            cleanup_err = RuntimeError(
                f"Failed to clear tenant context on connection: {safe_summary}. Connection invalidated."
            )
            cleanup_err.__cause__ = None
            cleanup_err.__context__ = None
            cleanup_err.__suppress_context__ = True
            raise cleanup_err


@contextmanager
def tenant_transaction_scope(connection: Any, tenant_id: uuid.UUID):
    """
    Context manager to scope a block of queries to a specific tenant ID.
    Enforces:
    - Active transaction requirement (autocommit guarded)
    - Nested scope protection (rejects cross-tenant nesting; allows re-entrant same-tenant)
    - Aborted transaction resilience (never masks root SQL exceptions)
    - Active connection invalidation on cleanup failure
    - Sanitized zero-leak error reporting
    """
    t_uuid = _validate_tenant_id(tenant_id)
    t_str = str(t_uuid)
    conn_id = id(connection)

    with _CONTEXT_LOCK:
        existing_tenant = _ACTIVE_TENANT_CONTEXTS.get(conn_id)

    if existing_tenant is not None:
        if existing_tenant != t_str:
            raise ValueError(
                f"Cannot nest tenant scope '{t_str}' inside existing active scope '{existing_tenant}'. "
                "Cross-tenant nested scopes are strictly prohibited."
            )
        # Same tenant: re-entrant scope is allowed.
        # If transaction state was altered (e.g. committed, new transaction started, or idle),
        # re-issue SET LOCAL for the active transaction across both DBAPI and SQLAlchemy.
        if not _is_transaction_aborted(connection):
            if _is_dbapi_connection(connection):
                if getattr(connection, "autocommit", False):
                    raise ValueError("tenant_transaction_scope cannot be used on an autocommit connection. A transaction must be active.")
                with connection.cursor() as cur:
                    cur.execute("SET LOCAL seap.current_tenant_id = %s;", (t_str,))
            elif _is_sqlalchemy_connection(connection):
                if hasattr(connection, "in_transaction") and not connection.in_transaction():
                    connection.begin()
                connection.execute(text("SET LOCAL seap.current_tenant_id = :tid"), {"tid": t_str})
        yield
        return

    set_transaction_tenant_context(connection, t_uuid)
    body_exc = None
    try:
        yield
    except BaseException as exc:
        body_exc = exc
        raise
    finally:
        try:
            clear_transaction_tenant_context(connection, suppress_sql_errors=(body_exc is not None))
        except Exception as cleanup_exc:
            if body_exc is not None:
                # Body raised an exception; actively invalidate connection to avoid state leakage,
                # while preserving caller's root body exception
                _invalidate_connection(connection)
            else:
                # Body succeeded, but cleanup failed; report sanitized error to caller with clean object graph
                cleanup_exc.__cause__ = None
                cleanup_exc.__context__ = None
                cleanup_exc.__suppress_context__ = True
                raise cleanup_exc
