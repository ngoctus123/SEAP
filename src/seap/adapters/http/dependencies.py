"""FastAPI dependencies for composition root, trace context, and authentication."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import Depends, Header, Request

from seap.bootstrap.container import ServiceContainer
from seap.auth.exceptions import AuthenticationError
from seap.domain.exceptions import InvariantViolationError


def get_container(request: Request) -> ServiceContainer:
    container = getattr(request.app.state, "container", None)
    if container is None:
        raise RuntimeError("Application service container is not configured")
    return container


def get_trace_id(request: Request) -> str:
    trace_id = getattr(request.state, "trace_id", None)
    if not trace_id:
        raise RuntimeError("Trace context middleware is not installed")
    return str(trace_id)


def get_current_principal(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    container: ServiceContainer = Depends(get_container),
) -> Any:
    if not authorization:
        raise AuthenticationError("Authorization header is required")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("A valid Bearer token is required")
    try:
        return container.jwt_verifier.verify_token(token.strip())
    except AuthenticationError:
        raise
    except Exception as exc:
        raise AuthenticationError("Invalid authentication token") from exc


def require_idempotency_key(
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
) -> str:
    if idempotency_key is None or not idempotency_key.strip():
        raise InvariantViolationError(
            "IDEMPOTENCY_KEY_REQUIRED",
            "The Idempotency-Key header must be provided and non-blank.",
        )
    return idempotency_key.strip()
