"""
JWT Verifier for SEAP Platform.
Enforces strict cryptographic token validation using PyJWT and cryptography:
- Server-side fixed algorithm allowlist (never trust header 'alg' dynamically)
- Strict rejection of 'alg: none', non-string algorithms, and key/algorithm mismatches
- Strict type validation of header and claims before operations (rejects list/dict iss, alg, sub, etc.)
- Signature, issuer, audience, expiry (exp), and not-before (nbf) verification
- Mandatory claims validation: sub, iss, aud, exp, role, tenant_id (or tid)
- Conflict detection between tenant_id and tid
- Strict validation of optional uid/user_id format (must be valid UUID if present)
- Configurable clock leeway and deterministic current_time injection for testing
- Zero secret leakage in exceptions and logs
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Union, Any
import uuid
try:
    import jwt
except ImportError:
    jwt = None

from seap.auth.exceptions import (
    AuthenticationError,
    InvalidTokenError,
    ExpiredTokenError,
    FutureTokenError,
    AlgorithmMismatchError,
    MissingClaimError,
)
from seap.auth.principal import AuthenticatedPrincipal, UserRole


MANDATORY_CLAIMS = ("sub", "iss", "aud", "exp", "role")


@dataclass(frozen=True)
class IssuerConfig:
    """
    Configuration for a trusted token issuer.
    """
    issuer: str
    public_key_or_secret: Union[str, bytes]
    allowed_algorithms: List[str]
    expected_audience: str
    clock_leeway_seconds: int = 0

    def __post_init__(self):
        if not self.issuer or not isinstance(self.issuer, str) or not self.issuer.strip():
            raise ValueError("IssuerConfig.issuer must be a non-empty string")
        if not self.allowed_algorithms:
            raise ValueError("IssuerConfig.allowed_algorithms must contain at least one algorithm")
        for alg in self.allowed_algorithms:
            if not isinstance(alg, str) or alg.lower() == "none":
                raise ValueError("Security violation: algorithm 'none' cannot be allowed in IssuerConfig")


class JWTVerifier:
    """
    Production-grade JWT verifier enforcing defense-in-depth token validation.
    """
    def __init__(self, issuers: Dict[str, IssuerConfig]):
        if jwt is None:
            raise ImportError("PyJWT must be installed to use JWTVerifier")
        if not issuers:
            raise ValueError("JWTVerifier must be initialized with at least one trusted IssuerConfig")
        self._issuers: Dict[str, IssuerConfig] = dict(issuers)

    @staticmethod
    def _validate_and_parse_numeric_date(claim_name: str, val: Any) -> float:
        """
        Validate RFC 7519 NumericDate claim (exp, nbf, iat).
        Must be a finite numeric timestamp (int or float).
        Rejects boolean (bool is subclass of int in Python), NaN, Infinity, strings, and non-numbers.
        """
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise AuthenticationError(
                f"Claim '{claim_name}' must be a numeric timestamp, got {type(val).__name__}",
                error_code=f"MALFORMED_{claim_name.upper()}"
            )
        import math
        if math.isnan(val) or math.isinf(val):
            raise AuthenticationError(
                f"Claim '{claim_name}' cannot be NaN or Infinity",
                error_code=f"MALFORMED_{claim_name.upper()}"
            )
        return float(val)

    def verify_token(self, token: str, current_time: Optional[datetime] = None) -> AuthenticatedPrincipal:
        """
        Verify an incoming JWT and return an AuthenticatedPrincipal.
        Raises specific subclasses of AuthenticationError on any validation failure.
        """
        if not token or not isinstance(token, str):
            raise InvalidTokenError("Token must be a non-empty string")

        token = token.strip()
        if token.startswith("Bearer "):
            token = token[7:].strip()

        # 1. Inspect unverified headers to reject invalid / malformed 'alg' before any parsing
        try:
            unverified_header = jwt.get_unverified_header(token)
        except Exception as e:
            raise InvalidTokenError(f"Malformed token header: {type(e).__name__}") from None

        if not isinstance(unverified_header, dict):
            raise InvalidTokenError("Token header must be a JSON object")

        header_alg = unverified_header.get("alg")
        if header_alg is None:
            raise AlgorithmMismatchError("Missing 'alg' header in token")
        if not isinstance(header_alg, str) or not header_alg.strip():
            raise AlgorithmMismatchError("Token 'alg' header must be a non-empty string")

        if header_alg.lower() == "none":
            raise AlgorithmMismatchError("Algorithm 'none' is strictly prohibited")

        # 2. Inspect unverified claims to locate and validate the issuer
        try:
            unverified_claims = jwt.decode(
                token,
                options={
                    "verify_signature": False,
                    "verify_exp": False,
                    "verify_nbf": False,
                    "verify_iat": False,
                    "verify_aud": False,
                    "verify_iss": False,
                }
            )
        except Exception as e:
            raise InvalidTokenError(f"Malformed token payload: {type(e).__name__}") from None

        if not isinstance(unverified_claims, dict):
            raise InvalidTokenError("Token payload must be a JSON object")

        iss = unverified_claims.get("iss")
        if iss is None:
            raise MissingClaimError("iss")
        if not isinstance(iss, str) or not iss.strip():
            raise AuthenticationError("Claim 'iss' must be a non-empty string", error_code="INVALID_ISSUER")

        if iss not in self._issuers:
            raise AuthenticationError(f"Untrusted token issuer: '{iss}'", error_code="UNTRUSTED_ISSUER")

        issuer_config = self._issuers[iss]

        # 3. Enforce strict algorithm allowlist matching
        if header_alg not in issuer_config.allowed_algorithms:
            raise AlgorithmMismatchError(
                f"Algorithm '{header_alg}' is not in allowed algorithms for issuer '{iss}'"
            )

        # 4. Perform cryptographic signature & claims verification
        # exp, nbf, and iat validation are handled uniformly below across both default and custom clock paths
        # to ensure strict RFC 7519 NumericDate parsing (rejecting boolean, NaN, Inf, non-numeric) and exact boundary parity.
        leeway = issuer_config.clock_leeway_seconds

        decode_kwargs = {
            "key": issuer_config.public_key_or_secret,
            "algorithms": issuer_config.allowed_algorithms,
            "audience": issuer_config.expected_audience,
            "issuer": issuer_config.issuer,
            "leeway": 0,
            "options": {
                "verify_signature": True,
                "verify_exp": False,
                "verify_nbf": False,
                "verify_iat": False,
                "verify_aud": True,
                "verify_iss": True,
                "require": list(MANDATORY_CLAIMS),
            }
        }

        try:
            payload = jwt.decode(token, **decode_kwargs)
        except jwt.ExpiredSignatureError:
            raise ExpiredTokenError("Token has expired") from None
        except jwt.ImmatureSignatureError:
            raise FutureTokenError("Token is not yet valid (nbf in future)") from None
        except jwt.InvalidAlgorithmError:
            raise AlgorithmMismatchError("Algorithm mismatch or invalid key type") from None
        except jwt.InvalidSignatureError:
            raise InvalidTokenError("Token signature verification failed") from None
        except jwt.MissingRequiredClaimError as e:
            claim_name = getattr(e, "claim", None) or (e.args[0] if e.args else "unknown")
            raise MissingClaimError(claim_name) from None
        except jwt.exceptions.InvalidSubjectError:
            raise AuthenticationError("Claim 'sub' must be a valid string subject", error_code="INVALID_SUBJECT") from None
        except jwt.InvalidAudienceError:
            raise AuthenticationError("Token audience mismatch", error_code="AUDIENCE_MISMATCH") from None
        except jwt.InvalidIssuerError:
            raise AuthenticationError("Token issuer mismatch", error_code="ISSUER_MISMATCH") from None
        except jwt.PyJWTError as e:
            raise InvalidTokenError(f"Token validation failed: {type(e).__name__}") from None

        # 4.1 Validate NumericDate claims (RFC 7519: exp, nbf, iat)
        # Uniform across both default clock and custom clock paths:
        # Rejects bool, NaN, Infinity, strings, and non-numeric types.
        exp_ts = None
        if "exp" in payload:
            exp_ts = self._validate_and_parse_numeric_date("exp", payload["exp"])

        nbf_ts = None
        if "nbf" in payload:
            nbf_ts = self._validate_and_parse_numeric_date("nbf", payload["nbf"])

        iat_ts = None
        if "iat" in payload:
            iat_ts = self._validate_and_parse_numeric_date("iat", payload["iat"])

        # 5. Timestamp and leeway verification (uniform across default and injected clock)
        if current_time is not None:
            if current_time.tzinfo is None:
                current_time = current_time.replace(tzinfo=timezone.utc)
            now_ts = current_time.astimezone(timezone.utc).timestamp()
        else:
            now_ts = datetime.now(timezone.utc).timestamp()

        if exp_ts is not None:
            # PyJWT boundary parity: exp <= now - leeway (i.e. now >= exp + leeway)
            # At exact deadline exp + leeway, token is expired.
            if exp_ts <= now_ts - leeway:
                raise ExpiredTokenError("Token has expired")

        if nbf_ts is not None:
            # PyJWT boundary parity: nbf > now + leeway (i.e. now < nbf - leeway)
            if nbf_ts > now_ts + leeway:
                raise FutureTokenError("Token is not yet valid (nbf in future)")

        if iat_ts is not None:
            # PyJWT boundary parity: iat > now + leeway (i.e. now < iat - leeway)
            if iat_ts > now_ts + leeway:
                raise InvalidTokenError("Token issued in the future")

        # 6. Validate subject claim ('sub')
        sub = payload.get("sub")
        if sub is None:
            raise MissingClaimError("sub")
        if not isinstance(sub, str) or not sub.strip():
            raise AuthenticationError("Claim 'sub' must be a non-empty string", error_code="INVALID_SUBJECT")

        # 7. Validate tenant identifier with conflict detection
        tenant_id_claim = payload.get("tenant_id")
        tid_claim = payload.get("tid")

        if tenant_id_claim is None and tid_claim is None:
            raise MissingClaimError("tenant_id")

        if tenant_id_claim is not None and not isinstance(tenant_id_claim, (str, uuid.UUID)):
            raise AuthenticationError("Claim 'tenant_id' must be a string UUID", error_code="MALFORMED_TENANT_ID")
        if tid_claim is not None and not isinstance(tid_claim, (str, uuid.UUID)):
            raise AuthenticationError("Claim 'tid' must be a string UUID", error_code="MALFORMED_TENANT_ID")

        if tenant_id_claim is not None and tid_claim is not None:
            if str(tenant_id_claim).strip().lower() != str(tid_claim).strip().lower():
                raise AuthenticationError("Conflicting tenant_id and tid claims in token", error_code="TENANT_ID_CONFLICT")

        raw_tenant = tenant_id_claim if tenant_id_claim is not None else tid_claim
        try:
            tenant_uuid = uuid.UUID(str(raw_tenant))
        except Exception:
            raise AuthenticationError("Malformed tenant_id claim: must be a valid UUID", error_code="MALFORMED_TENANT_ID")

        # 8. Validate role claim
        raw_role = payload.get("role")
        if raw_role is None:
            raise MissingClaimError("role")
        if not isinstance(raw_role, str):
            raise AuthenticationError(f"Invalid role claim '{raw_role}': must be a string", error_code="INVALID_ROLE")

        try:
            role = UserRole(str(raw_role).upper())
        except Exception:
            raise AuthenticationError(f"Invalid role claim '{raw_role}' in token", error_code="INVALID_ROLE")

        # 9. Parse and strictly validate optional internal user id ('user_id' or 'uid')
        raw_internal_user_id = payload.get("user_id")
        if raw_internal_user_id is None:
            raw_internal_user_id = payload.get("uid")

        internal_user_id = None
        if raw_internal_user_id is not None:
            if not isinstance(raw_internal_user_id, (str, uuid.UUID)) or not str(raw_internal_user_id).strip():
                raise AuthenticationError("Malformed user_id/uid claim: must be a valid UUID string", error_code="MALFORMED_USER_ID")
            try:
                internal_user_id = uuid.UUID(str(raw_internal_user_id))
            except Exception:
                raise AuthenticationError("Malformed user_id/uid claim: must be a valid UUID", error_code="MALFORMED_USER_ID")

        # 10. Parse and strictly validate scopes
        raw_scopes = payload.get("scopes")
        if raw_scopes is None:
            raw_scopes = payload.get("scope")

        if raw_scopes is not None:
            if isinstance(raw_scopes, str):
                scopes = frozenset(s.strip() for s in raw_scopes.split() if s.strip())
            elif isinstance(raw_scopes, (list, set, tuple)):
                for item in raw_scopes:
                    if not isinstance(item, str):
                        raise AuthenticationError("Malformed scopes claim: elements must be strings", error_code="MALFORMED_SCOPES")
                scopes = frozenset(s.strip() for s in raw_scopes if s.strip())
            else:
                raise AuthenticationError("Malformed scopes claim: must be a list or space-delimited string", error_code="MALFORMED_SCOPES")
        else:
            scopes = frozenset()

        return AuthenticatedPrincipal(
            subject=str(sub),
            issuer=str(iss),
            tenant_id=tenant_uuid,
            role=role,
            email=payload.get("email") if isinstance(payload.get("email"), str) else None,
            internal_user_id=internal_user_id,
            scopes=scopes,
        )
