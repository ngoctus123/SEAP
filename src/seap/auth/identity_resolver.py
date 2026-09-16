"""
Identity Resolver for SEAP Platform.
Resolves external authenticated principals (issuer, subject) against the
internal database (user_identities JOIN users) to establish trusted internal user mapping.
Guarantees fail-closed behavior on missing mapping, role mismatch, or inactive status.
"""

from typing import Any, Optional
import uuid

from seap.auth.exceptions import PermissionDeniedError
from seap.auth.principal import AuthenticatedPrincipal, UserRole


class IdentityResolver:
    """
    Resolves external identity (issuer, subject) to trusted internal tenant user account.
    """

    def resolve(self, connection: Any, principal: AuthenticatedPrincipal) -> AuthenticatedPrincipal:
        """
        Resolve an AuthenticatedPrincipal into an internal user mapping.
        - STUDENT: Identity is (issuer, subject); no internal users row required.
        - INSTRUCTOR / ADMIN: Must match an active user in user_identities JOIN users.
          Token 'uid' claim is NOT trusted; internal_user_id is resolved strictly from DB.
        """
        # 1. Students do not have internal admin/instructor user records
        if principal.role == UserRole.STUDENT:
            return principal

        # 2. Instructors and Admins must be mapped to an internal tenant user account
        t_str = str(principal.tenant_id)
        iss_str = str(principal.issuer)
        sub_str = str(principal.subject)

        sql = """
            SELECT u.id, u.tenant_id, u.role, u.is_active
            FROM user_identities ui
            JOIN users u ON ui.tenant_id = u.tenant_id AND ui.user_id = u.id
            WHERE ui.tenant_id = %s AND ui.issuer = %s AND ui.subject = %s;
        """

        row = None
        if hasattr(connection, "cursor"):
            with connection.cursor() as cur:
                cur.execute(sql, (t_str, iss_str, sub_str))
                row = cur.fetchone()
        elif hasattr(connection, "execute"):
            from sqlalchemy import text
            sa_sql = text("""
                SELECT u.id, u.tenant_id, u.role, u.is_active
                FROM user_identities ui
                JOIN users u ON ui.tenant_id = u.tenant_id AND ui.user_id = u.id
                WHERE ui.tenant_id = :tid AND ui.issuer = :iss AND ui.subject = :sub;
            """)
            result = connection.execute(sa_sql, {"tid": t_str, "iss": iss_str, "sub": sub_str})
            row = result.fetchone()
        else:
            raise TypeError(f"Unsupported connection type for IdentityResolver: '{type(connection).__name__}'")

        if row is None:
            raise PermissionDeniedError(
                f"No internal user identity mapping found for issuer '{iss_str}' subject '{sub_str}' "
                f"in tenant '{t_str}'",
                action="RESOLVE_IDENTITY"
            )

        internal_id_raw, mapped_tenant_id_raw, internal_role_raw, is_active = row[0], row[1], row[2], row[3]

        if not is_active:
            raise PermissionDeniedError(
                f"Internal user account for subject '{sub_str}' is deactivated",
                action="RESOLVE_IDENTITY"
            )

        # Ensure role matches canonical enum
        internal_role_str = str(internal_role_raw).upper()
        if internal_role_str != principal.role.value:
            raise PermissionDeniedError(
                f"Role mismatch for subject '{sub_str}': token asserts '{principal.role.value}' "
                f"but internal account has role '{internal_role_str}'",
                action="RESOLVE_IDENTITY"
            )

        resolved_user_id = uuid.UUID(str(internal_id_raw))

        # Return updated AuthenticatedPrincipal with verified internal_user_id from persistence
        return AuthenticatedPrincipal(
            subject=principal.subject,
            issuer=principal.issuer,
            tenant_id=principal.tenant_id,
            role=principal.role,
            email=principal.email,
            internal_user_id=resolved_user_id,
            scopes=principal.scopes,
        )
