"""
Authenticated Principal and Role Definitions for SEAP Platform.
Defines canonical user roles, principal value objects, and identity contracts.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, FrozenSet, Union
import uuid


class UserRole(str, Enum):
    """
    Canonical user roles within a SEAP tenant.
    """
    STUDENT = "STUDENT"          # Submission owner: upload and view own submissions
    INSTRUCTOR = "INSTRUCTOR"    # Reviewer: review assigned submissions in tenant
    ADMIN = "ADMIN"              # Tenant administrator: manage tenant settings and users


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """
    Immutable representation of an authenticated identity verified by JWTVerifier.
    Contract:
      - subject: External user ID (claim 'sub')
      - issuer: External IdP authority (claim 'iss')
      - tenant_id: Tenant UUID (claim 'tenant_id' or 'tid')
      - role: UserRole enum (claim 'role')
      - email: Optional email address
      - internal_user_id: Mapped UUID in 'users' table (for INSTRUCTOR / ADMIN)
      - scopes: Set of explicitly granted permission scopes
    """
    subject: str
    issuer: str
    tenant_id: uuid.UUID
    role: UserRole
    email: Optional[str] = None
    internal_user_id: Optional[uuid.UUID] = None
    scopes: FrozenSet[str] = field(default_factory=frozenset)

    def __post_init__(self):
        if not self.subject or not str(self.subject).strip():
            raise ValueError("AuthenticatedPrincipal.subject cannot be empty")
        if not self.issuer or not str(self.issuer).strip():
            raise ValueError("AuthenticatedPrincipal.issuer cannot be empty")
        if not isinstance(self.tenant_id, uuid.UUID):
            try:
                object.__setattr__(self, "tenant_id", uuid.UUID(str(self.tenant_id)))
            except Exception as exc:
                raise ValueError(f"AuthenticatedPrincipal.tenant_id must be a valid UUID, got '{self.tenant_id}'") from exc
        if not isinstance(self.role, UserRole):
            try:
                object.__setattr__(self, "role", UserRole(str(self.role).upper()))
            except Exception as exc:
                raise ValueError(f"AuthenticatedPrincipal.role must be a valid UserRole, got '{self.role}'") from exc
        if self.internal_user_id is not None and not isinstance(self.internal_user_id, uuid.UUID):
            try:
                object.__setattr__(self, "internal_user_id", uuid.UUID(str(self.internal_user_id)))
            except Exception as exc:
                raise ValueError(f"AuthenticatedPrincipal.internal_user_id must be a valid UUID, got '{self.internal_user_id}'") from exc
        if not isinstance(self.scopes, (frozenset, set)):
            object.__setattr__(self, "scopes", frozenset(self.scopes))
        elif isinstance(self.scopes, set):
            object.__setattr__(self, "scopes", frozenset(self.scopes))

    @property
    def identity_tuple(self) -> tuple[str, str]:
        """External identity composite key: (issuer, subject)."""
        return (self.issuer, self.subject)
