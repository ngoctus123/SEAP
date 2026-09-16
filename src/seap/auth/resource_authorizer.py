"""
Resource Authorization Engine for SEAP Platform.
Enforces multi-tenant authorization contracts, ownership policies, reviewer scopes,
and consistent 401/403/404 security boundaries to prevent cross-tenant enumeration.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Set
import uuid

from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.auth.principal import AuthenticatedPrincipal, UserRole


class ResourceAction(str, Enum):
    """
    Actions that can be performed on platform resources.
    """
    READ = "READ"
    UPLOAD = "UPLOAD"
    REVIEW = "REVIEW"        # Rubric evaluation: accept, reject, override
    DELETE = "DELETE"
    MANAGE = "MANAGE"        # Administrative operations


# Explicit action allowlists per role
STUDENT_ALLOWED_ACTIONS = frozenset({ResourceAction.READ, ResourceAction.UPLOAD})
INSTRUCTOR_ALLOWED_ACTIONS = frozenset({ResourceAction.READ, ResourceAction.REVIEW})
ADMIN_ALLOWED_ACTIONS = frozenset({ResourceAction.READ, ResourceAction.REVIEW, ResourceAction.MANAGE})


@dataclass(frozen=True)
class SubmissionResourceContext:
    """
    Trusted resource attributes fetched from persistence layer for authorization.
    CRITICAL: Never populate this from untrusted request headers or request bodies.
    """
    id: uuid.UUID
    tenant_id: uuid.UUID
    student_id: str
    student_identity_issuer: str
    status: str

    def __post_init__(self):
        if not isinstance(self.id, uuid.UUID):
            object.__setattr__(self, "id", uuid.UUID(str(self.id)))
        if not isinstance(self.tenant_id, uuid.UUID):
            object.__setattr__(self, "tenant_id", uuid.UUID(str(self.tenant_id)))


class ResourceAuthorizer:
    """
    Enforces tenant boundaries, ownership isolation, and explicit role-action allowlists.
    """

    @staticmethod
    def authorize_submission_access(
        principal: AuthenticatedPrincipal,
        submission: SubmissionResourceContext,
        action: ResourceAction,
        assigned_reviewer_user_ids: Optional[Set[uuid.UUID]] = None,
    ) -> bool:
        """
        Authorize access to a submission resource.

        Security Contract:
        1. Cross-tenant request -> Raises ResourceNotFoundError (HTTP 404).
           Prevents cross-tenant existence enumeration.
        2. Action validation -> Validates action against ResourceAction enum.
        3. Student / Owner:
           - Allowed READ / UPLOAD if and only if (student_identity_issuer, student_id) matches (issuer, subject).
           - Other students in same tenant -> Raises PermissionDeniedError (HTTP 403).
           - REVIEW / DELETE / MANAGE -> Raises PermissionDeniedError (HTTP 403).
        4. Instructor / Reviewer:
           - Allowed READ / REVIEW if assigned (internal_user_id in assigned_reviewer_user_ids)
             OR if principal possesses explicitly granted scope 'tenant:reviewer:all'.
           - Unassigned instructor in same tenant -> Raises PermissionDeniedError (HTTP 403).
           - UPLOAD / DELETE / MANAGE -> Raises PermissionDeniedError (HTTP 403).
        5. Tenant Admin:
           - Explicit allowlist: READ / REVIEW / MANAGE within their own tenant.
           - UPLOAD / DELETE -> Raises PermissionDeniedError (HTTP 403).
           - Strictly blocked from accessing other tenants (HTTP 404).
        """
        # 1. Action enum validation
        if not isinstance(action, ResourceAction):
            try:
                action = ResourceAction(str(action))
            except Exception:
                raise PermissionDeniedError(f"Invalid or unrecognized resource action: '{action}'", action=str(action))

        # 2. Strict Tenant Isolation (Cross-tenant must return 404 NOT FOUND)
        if submission.tenant_id != principal.tenant_id:
            raise ResourceNotFoundError(
                f"Submission '{submission.id}' not found",
                resource_id=str(submission.id)
            )

        # 3. Student Role
        if principal.role == UserRole.STUDENT:
            is_owner = (
                submission.student_identity_issuer == principal.issuer and
                submission.student_id == principal.subject
            )
            if not is_owner:
                # Same tenant, but different student -> 403 Forbidden
                raise PermissionDeniedError(
                    f"Student '{principal.subject}' is not the owner of submission '{submission.id}'",
                    action=action.value
                )

            if action in STUDENT_ALLOWED_ACTIONS:
                return True

            raise PermissionDeniedError(
                f"Students are not permitted to perform action '{action.value}'",
                action=action.value
            )

        # 4. Instructor Role
        if principal.role == UserRole.INSTRUCTOR:
            if action not in INSTRUCTOR_ALLOWED_ACTIONS:
                raise PermissionDeniedError(
                    f"Instructors are not permitted to perform action '{action.value}'",
                    action=action.value
                )

            has_all_scope = "tenant:reviewer:all" in principal.scopes
            is_assigned = (
                assigned_reviewer_user_ids is not None and
                principal.internal_user_id is not None and
                principal.internal_user_id in assigned_reviewer_user_ids
            )

            if not (has_all_scope or is_assigned):
                raise PermissionDeniedError(
                    f"Instructor '{principal.subject}' is not assigned to review submission '{submission.id}'",
                    action=action.value
                )

            return True

        # 5. Tenant Admin Role (Explicit Allowlist: READ, REVIEW, MANAGE)
        if principal.role == UserRole.ADMIN:
            if action in ADMIN_ALLOWED_ACTIONS:
                return True

            raise PermissionDeniedError(
                f"Admins are not permitted to perform action '{action.value}' on submissions",
                action=action.value
            )

        raise PermissionDeniedError(f"Unauthorized role '{principal.role}'", action=action.value)
