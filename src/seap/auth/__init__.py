"""
SEAP Security & Authorization Subsystem.
Exports canonical authentication entities, JWT verifier, identity resolver,
resource authorizer, and submission authorization service.
"""

from seap.auth.exceptions import (
    AuthException,
    AuthenticationError,
    InvalidTokenError,
    ExpiredTokenError,
    FutureTokenError,
    AlgorithmMismatchError,
    MissingClaimError,
    AuthorizationError,
    PermissionDeniedError,
    ResourceNotFoundError,
)
from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.auth.jwt_verifier import IssuerConfig, JWTVerifier
from seap.auth.identity_resolver import IdentityResolver
from seap.auth.resource_authorizer import (
    ResourceAction,
    ResourceAuthorizer,
    SubmissionResourceContext,
)
from seap.auth.authorization_service import SubmissionAuthorizationService
from seap.auth.tenant_context import (
    set_transaction_tenant_context,
    clear_transaction_tenant_context,
    tenant_transaction_scope,
    get_current_tenant_id,
)

__all__ = [
    "AuthException",
    "AuthenticationError",
    "InvalidTokenError",
    "ExpiredTokenError",
    "FutureTokenError",
    "AlgorithmMismatchError",
    "MissingClaimError",
    "AuthorizationError",
    "PermissionDeniedError",
    "ResourceNotFoundError",
    "AuthenticatedPrincipal",
    "UserRole",
    "IssuerConfig",
    "JWTVerifier",
    "IdentityResolver",
    "ResourceAction",
    "ResourceAuthorizer",
    "SubmissionResourceContext",
    "SubmissionAuthorizationService",
    "set_transaction_tenant_context",
    "clear_transaction_tenant_context",
    "tenant_transaction_scope",
    "get_current_tenant_id",
]
