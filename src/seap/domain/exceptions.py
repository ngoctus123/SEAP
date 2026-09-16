"""
Domain Exceptions for SEAP Platform.
Defines explicit domain error types.
"""

from typing import Any, Optional


class DomainError(Exception):
    """Base exception for all SEAP domain invariant and business rule violations."""
    pass


class InvalidStateTransitionError(DomainError):
    """Raised when an illegal state transition is attempted."""
    def __init__(
        self,
        entity_name: str,
        current_state: str,
        attempted_state: str,
        reason: Optional[str] = None
    ):
        self.entity_name = entity_name
        self.current_state = current_state
        self.attempted_state = attempted_state
        self.reason = reason
        msg = f"Cannot transition {entity_name} from '{current_state}' to '{attempted_state}'"
        if reason:
            msg += f": {reason}"
        super().__init__(msg)


class InvariantViolationError(DomainError):
    """Raised when an entity or value object invariant is violated."""
    def __init__(self, invariant_name: str, details: str):
        self.invariant_name = invariant_name
        self.details = details
        super().__init__(f"Invariant '{invariant_name}' violated: {details}")


class StaleFencingTokenError(DomainError):
    """Raised when worker attempts stage completion with a stale fencing token or expired lease."""
    def __init__(self, current_token: int, attempted_token: int, details: Optional[str] = None):
        self.current_token = current_token
        self.attempted_token = attempted_token
        msg = f"Stale fencing token: expected {current_token}, got {attempted_token}"
        if details:
            msg += f" ({details})"
        super().__init__(msg)


class TenantIsolationError(DomainError):
    """Raised when a cross-tenant reference or resource access is detected."""
    def __init__(self, expected_tenant_id: Any, actual_tenant_id: Any):
        self.expected_tenant_id = expected_tenant_id
        self.actual_tenant_id = actual_tenant_id
        super().__init__(
            f"Tenant isolation breach: resource belongs to tenant '{actual_tenant_id}', "
            f"cannot access from tenant '{expected_tenant_id}'"
        )
