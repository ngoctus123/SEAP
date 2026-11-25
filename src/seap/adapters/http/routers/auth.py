"""Authentication endpoints for development tokens and principal introspection."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException

from seap.adapters.http.dependencies import get_container, get_current_principal
from seap.adapters.http.schemas import DevTokenRequest, DevTokenResponse
from seap.auth.exceptions import PermissionDeniedError
from seap.auth.principal import UserRole
from seap.domain.exceptions import InvariantViolationError

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/dev-token", response_model=DevTokenResponse)
def create_dev_token(req: DevTokenRequest, container=Depends(get_container)) -> DevTokenResponse:
    settings = container.settings
    if not settings.is_dev_auth_allowed:
        raise HTTPException(status_code=404, detail="Not found")

    try:
        role = UserRole(req.role.upper())
        tenant_uuid = uuid.UUID(req.tenant_id)
        user_uuid = uuid.UUID(req.user_id) if req.user_id is not None else None
        if not req.subject or not req.subject.strip():
            raise ValueError("subject must not be blank")
    except (ValueError, AttributeError, TypeError) as exc:
        raise InvariantViolationError("INVALID_DEV_TOKEN_INPUT", str(exc)) from exc

    now = int(datetime.now(timezone.utc).timestamp())
    payload = {
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "sub": req.subject,
        "role": role.value,
        "tenant_id": str(tenant_uuid),
        "iat": now,
        "exp": now + req.expires_in,
    }
    if req.email is not None:
        payload["email"] = req.email
    if user_uuid is not None:
        payload["user_id"] = str(user_uuid)

    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return DevTokenResponse(access_token=token, expires_in=req.expires_in)


@router.get("/me")
def get_me(
    principal=Depends(get_current_principal),
    container=Depends(get_container),
) -> dict:
    internal_user_id = None
    try:
        with container.db.tenant_session(principal.tenant_id, commit=False) as conn:
            resolved = container.identity_resolver.resolve(conn, principal)
            internal_user_id = getattr(resolved, "internal_user_id", resolved)
    except PermissionDeniedError:
        # An authenticated external identity may not yet have an internal mapping.
        internal_user_id = None

    if internal_user_id is not None:
        internal_user_id = str(internal_user_id)
    return {
        "subject": principal.subject,
        "issuer": principal.issuer,
        "tenant_id": str(principal.tenant_id),
        "role": principal.role.value,
        "email": principal.email,
        "internal_user_id": internal_user_id,
    }
