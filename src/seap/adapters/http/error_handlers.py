"""Sanitized FastAPI exception handling and request trace correlation."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from seap.auth.exceptions import AuthenticationError, PermissionDeniedError, ResourceNotFoundError
from seap.domain.exceptions import (
    DomainError,
    InvalidEvidenceIntervalError,
    InvariantViolationError,
    RubricBoundsError,
    StaleFeedbackAnnotationRevisionError,
    StaleFencingTokenError,
    StaleReviewRevisionError,
    TenantIsolationError,
)
from seap.adapters.persistence.db import DatabaseUnavailableError, OptimisticLockError
from seap.adapters.persistence.repositories.inbox_repo import IdempotencyConflictError
from seap.adapters.storage.local_s3_store import (
    StorageConflictError,
    StorageIntegrityError,
    StorageNotFoundError,
    StorageSecurityError,
)
from seap.adapters.messaging.dlq import StaleRevisionError


def _trace_id(request: Request) -> str:
    value = getattr(request.state, "trace_id", None)
    if value:
        return str(value)
    value = str(uuid.uuid4())
    request.state.trace_id = value
    return value


def error_payload(code: str, message: str, trace_id: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "trace_id": trace_id}}


class TraceContextMiddleware(BaseHTTPMiddleware):
    """Accept a valid caller trace UUID or create one, and echo it in the response."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint):
        supplied = request.headers.get("X-Trace-Id", "").strip()
        try:
            trace_id = str(uuid.UUID(supplied)) if supplied else str(uuid.uuid4())
        except (ValueError, AttributeError):
            trace_id = str(uuid.uuid4())
        request.state.trace_id = trace_id
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response


def register_exception_handlers(app) -> None:
    def handler(status_code: int, code: str, safe_message: str):
        async def _handle(request: Request, exc: Exception):
            return JSONResponse(
                status_code=status_code,
                content=error_payload(code, safe_message, _trace_id(request)),
            )
        return _handle

    app.add_exception_handler(AuthenticationError, handler(401, "AUTHENTICATION_REQUIRED", "Authentication is required."))
    for exc_type in (PermissionDeniedError, TenantIsolationError, StorageSecurityError):
        app.add_exception_handler(exc_type, handler(403, "PERMISSION_DENIED", "Permission denied."))
    for exc_type in (ResourceNotFoundError, StorageNotFoundError):
        app.add_exception_handler(exc_type, handler(404, "RESOURCE_NOT_FOUND", "Resource not found."))
    app.add_exception_handler(StaleReviewRevisionError, handler(409, "STALE_REVIEW_REVISION", "The review revision is stale."))
    app.add_exception_handler(StaleFeedbackAnnotationRevisionError, handler(409, "STALE_FEEDBACK_REVISION", "The feedback revision is stale."))
    app.add_exception_handler(IdempotencyConflictError, handler(409, "IDEMPOTENCY_CONFLICT", "The idempotency key conflicts with an existing request."))
    for exc_type in (OptimisticLockError, StaleFencingTokenError, StaleRevisionError, StorageConflictError):
        app.add_exception_handler(exc_type, handler(409, "CONFLICT", "The requested operation conflicts with the current resource state."))
    app.add_exception_handler(RubricBoundsError, handler(422, "RUBRIC_VALUE_OUT_OF_BOUNDS", "The rubric value is outside the permitted bounds."))
    app.add_exception_handler(InvalidEvidenceIntervalError, handler(422, "INVALID_EVIDENCE_INTERVAL", "The evidence interval is invalid."))
    app.add_exception_handler(DomainError, handler(422, "INVARIANT_VIOLATION", "A domain invariant was violated."))

    async def validation_handler(request: Request, exc: RequestValidationError):
        details = exc.errors()
        serialized = str(details)
        if "REVIEW_REASON_REQUIRED" in serialized:
            code, message = "REVIEW_REASON_REQUIRED", "A non-blank reason is required for this review action."
        elif "OVERRIDE_VALUE_REQUIRED" in serialized:
            code, message = "OVERRIDE_VALUE_REQUIRED", "A final_value is required for an override."
        elif "INVALID_EVIDENCE_INTERVAL" in serialized:
            code, message = "INVALID_EVIDENCE_INTERVAL", "The evidence interval is invalid."
        else:
            code, message = "VALIDATION_ERROR", "The request payload is invalid."
        return JSONResponse(status_code=422, content=error_payload(code, message, _trace_id(request)))

    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        code_map = {
            401: "AUTHENTICATION_REQUIRED",
            403: "PERMISSION_DENIED",
            404: "RESOURCE_NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
            409: "CONFLICT",
            416: "RANGE_NOT_SATISFIABLE",
            503: "DEPENDENCY_UNAVAILABLE",
        }
        code = code_map.get(exc.status_code, "HTTP_ERROR")
        message = str(exc.detail) if isinstance(exc.detail, str) and exc.status_code < 500 else "Request failed."
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code, message, _trace_id(request)),
            headers=getattr(exc, "headers", None),
        )

    app.add_exception_handler(RequestValidationError, validation_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(DatabaseUnavailableError, handler(503, "DEPENDENCY_UNAVAILABLE", "A required dependency is unavailable."))
    app.add_exception_handler(StorageIntegrityError, handler(500, "INTERNAL_ERROR", "An internal error occurred."))
    app.add_exception_handler(Exception, handler(500, "INTERNAL_ERROR", "An internal error occurred."))
