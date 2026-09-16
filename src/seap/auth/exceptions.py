"""
Authentication and Authorization Exceptions for SEAP Platform.
Defines explicit exception hierarchy mapping to HTTP 401, 403, and 404 semantics
to enforce security boundaries and prevent cross-tenant resource enumeration.
"""

from typing import Optional


class AuthException(Exception):
    """Base exception for all authentication and authorization failures."""
    pass


# ------------------------------------------------------------------------------
# HTTP 401 Semantics: Authentication Failures
# ------------------------------------------------------------------------------

class AuthenticationError(AuthException):
    """Base exception for authentication failures (HTTP 401 equivalent)."""
    def __init__(self, message: str, error_code: str = "AUTHENTICATION_FAILED"):
        super().__init__(message)
        self.error_code = error_code


class InvalidTokenError(AuthenticationError):
    """Token is malformed, has invalid signature, or could not be decoded."""
    def __init__(self, message: str = "Invalid or malformed token"):
        super().__init__(message, error_code="INVALID_TOKEN")


class ExpiredTokenError(AuthenticationError):
    """Token has expired according to its 'exp' claim."""
    def __init__(self, message: str = "Token has expired"):
        super().__init__(message, error_code="TOKEN_EXPIRED")


class FutureTokenError(AuthenticationError):
    """Token is not yet valid according to its 'nbf' claim."""
    def __init__(self, message: str = "Token not yet valid (nbf in future)"):
        super().__init__(message, error_code="TOKEN_NOT_YET_VALID")


class AlgorithmMismatchError(AuthenticationError):
    """Token specifies an algorithm not allowed or mismatched against issuer config."""
    def __init__(self, message: str = "Token algorithm rejected or mismatched"):
        super().__init__(message, error_code="ALGORITHM_MISMATCH")


class MissingClaimError(AuthenticationError):
    """Token is missing one or more mandatory claims."""
    def __init__(self, missing_claim: str):
        super().__init__(
            f"Token missing mandatory claim: '{missing_claim}'",
            error_code="MISSING_MANDATORY_CLAIM"
        )
        self.missing_claim = missing_claim


# ------------------------------------------------------------------------------
# HTTP 403 & 404 Semantics: Authorization Failures
# ------------------------------------------------------------------------------

class AuthorizationError(AuthException):
    """Base exception for authorization and resource access denials."""
    pass


class PermissionDeniedError(AuthorizationError):
    """
    HTTP 403 Equivalent:
    Principal is authenticated and resource is verified to exist within the principal's tenant,
    but the principal lacks required permission or scope to perform the requested action.
    """
    def __init__(self, message: str = "Permission denied for requested action", action: Optional[str] = None):
        super().__init__(message)
        self.action = action
        self.status_code = 403


class ResourceNotFoundError(AuthorizationError):
    """
    HTTP 404 Equivalent (Information Concealment):
    The requested resource either does not exist OR belongs to a different tenant.
    CRITICAL SECURITY CONTRACT: Returning 404 instead of 403 for cross-tenant resources
    strictly prevents attackers from enumerating the existence of resources across tenants.
    """
    def __init__(self, message: str = "Resource not found", resource_id: Optional[str] = None):
        super().__init__(message)
        self.resource_id = resource_id
        self.status_code = 404
