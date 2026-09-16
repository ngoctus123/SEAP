"""
Submission Authorization Service for SEAP Platform.
Glues together:
- Verified Identity (AuthenticatedPrincipal)
- Internal Identity Resolver (user_identities JOIN users)
- Tenant-scoped Resource & Reviewer Assignments Persistence
- ResourceAuthorizer Least-Privilege Policy Engine
- Untrusted Request Body Defense (cannot tamper tenant/owner/role)
"""

from typing import Any, Dict, Optional, Set
import uuid

from seap.auth.exceptions import PermissionDeniedError, ResourceNotFoundError
from seap.auth.identity_resolver import IdentityResolver
from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.auth.resource_authorizer import (
    ResourceAction,
    ResourceAuthorizer,
    SubmissionResourceContext,
)
from seap.auth.tenant_context import tenant_transaction_scope


class SubmissionAuthorizationService:
    """
    Application service that resolves user mapping and authorizes access to submissions.
    """

    def __init__(self, identity_resolver: Optional[IdentityResolver] = None):
        self._identity_resolver = identity_resolver or IdentityResolver()

    def authorize_submission_access(
        self,
        connection: Any,
        principal: AuthenticatedPrincipal,
        submission_id: uuid.UUID,
        action: ResourceAction,
        untrusted_body: Optional[Dict[str, Any]] = None,
    ) -> AuthenticatedPrincipal:
        """
        Authorize access to a submission resource from a database connection.

        Pipeline:
        1. Resolve verified identity -> internal user mapping via IdentityResolver.
           (Fail-closed on missing mapping, role mismatch, or inactive user).
        2. Scope query to principal.tenant_id using tenant_transaction_scope.
        3. Fetch submission resource from database under tenant scope.
           (Fail-closed: non-existent or cross-tenant returns 404 ResourceNotFoundError).
        4. If INSTRUCTOR, fetch reviewer assignments for (tenant_id, submission_id).
        5. Invoke ResourceAuthorizer.authorize_submission_access.
        6. Untrusted body verification: ensure request body parameters do not override authorized scope.
        """
        # Validate submission_id
        if not isinstance(submission_id, uuid.UUID):
            try:
                submission_id = uuid.UUID(str(submission_id))
            except Exception as exc:
                raise ResourceNotFoundError(f"Invalid submission id '{submission_id}'", resource_id=str(submission_id)) from exc

        t_str = str(principal.tenant_id)
        sub_str = str(submission_id)

        sub_row = None
        assigned_reviewers: Set[uuid.UUID] = set()

        # Enforce tenant transaction scope BEFORE identity resolution and persistence queries.
        # This ensures RLS policies on user_identities and users have seap.current_tenant_id set.
        with tenant_transaction_scope(connection, principal.tenant_id):
            # 1. Resolve internal user mapping under verified tenant scope
            # (Fail-closed for INSTRUCTOR/ADMIN; pass-through for STUDENT)
            resolved_principal = self._identity_resolver.resolve(connection, principal)

            # 2. Query submission context under verified tenant scope
            sub_sql = """
                SELECT id, tenant_id, student_id, student_identity_issuer, status
                FROM submissions
                WHERE tenant_id = %s AND id = %s;
            """
            if hasattr(connection, "cursor"):
                with connection.cursor() as cur:
                    cur.execute(sub_sql, (t_str, sub_str))
                    sub_row = cur.fetchone()

                    # 3. If instructor, fetch reviewer assignments under tenant scope
                    if sub_row is not None and resolved_principal.role == UserRole.INSTRUCTOR:
                        assign_sql = """
                            SELECT reviewer_user_id
                            FROM reviewer_assignments
                            WHERE tenant_id = %s AND submission_id = %s;
                        """
                        cur.execute(assign_sql, (t_str, sub_str))
                        for r in cur.fetchall():
                            assigned_reviewers.add(uuid.UUID(str(r[0])))

            elif hasattr(connection, "execute"):
                from sqlalchemy import text
                sa_sub_sql = text("""
                    SELECT id, tenant_id, student_id, student_identity_issuer, status
                    FROM submissions
                    WHERE tenant_id = :tid AND id = :sid;
                """)
                res = connection.execute(sa_sub_sql, {"tid": t_str, "sid": sub_str})
                sub_row = res.fetchone()

                if sub_row is not None and resolved_principal.role == UserRole.INSTRUCTOR:
                    sa_assign_sql = text("""
                        SELECT reviewer_user_id
                        FROM reviewer_assignments
                        WHERE tenant_id = :tid AND submission_id = :sid;
                    """)
                    assign_res = connection.execute(sa_assign_sql, {"tid": t_str, "sid": sub_str})
                    for r in assign_res.fetchall():
                        assigned_reviewers.add(uuid.UUID(str(r[0])))
            else:
                raise TypeError(f"Unsupported connection type: '{type(connection).__name__}'")

        # 4. Enforce 404 Concealment if submission not found in this tenant
        if sub_row is None:
            raise ResourceNotFoundError(
                f"Submission '{sub_str}' not found",
                resource_id=sub_str
            )

        submission_context = SubmissionResourceContext(
            id=uuid.UUID(str(sub_row[0])),
            tenant_id=uuid.UUID(str(sub_row[1])),
            student_id=str(sub_row[2]),
            student_identity_issuer=str(sub_row[3]),
            status=str(sub_row[4]),
        )

        # 5. Authorize using ResourceAuthorizer
        ResourceAuthorizer.authorize_submission_access(
            principal=resolved_principal,
            submission=submission_context,
            action=action,
            assigned_reviewer_user_ids=assigned_reviewers,
        )

        # 6. Untrusted body tamper protection:
        # If client passes body parameters (e.g. attempting to change tenant_id or student_id or owner),
        # verify that caller cannot elevate privileges.
        if untrusted_body:
            body_tenant = untrusted_body.get("tenant_id") or untrusted_body.get("tid")
            if body_tenant and str(body_tenant).strip().lower() != str(resolved_principal.tenant_id).strip().lower():
                raise PermissionDeniedError(
                    "Request body contains foreign tenant_id; privilege escalation rejected",
                    action=action.value if hasattr(action, "value") else str(action)
                )

        return resolved_principal
