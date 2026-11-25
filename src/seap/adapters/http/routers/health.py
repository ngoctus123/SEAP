"""Health and readiness endpoints."""
from fastapi import APIRouter, Depends

from seap.adapters.http.dependencies import get_container
from seap.adapters.persistence.db import DatabaseUnavailableError

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness check; deliberately does not touch the database."""
    return {"status": "ok"}


@router.get("/readyz")
def readyz(container=Depends(get_container)) -> dict[str, str]:
    """Readiness check backed by the database connection provider."""
    if not container.db.healthcheck():
        raise DatabaseUnavailableError("Database readiness check failed")
    return {"status": "ready"}
