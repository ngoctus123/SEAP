"""
Unit Tests for SEAP JWT Verifier (Gate 1.4).
Validates strict cryptographic token verification, fixed algorithm allowlisting,
mandatory claims enforcement, clock leeway, deterministic clock injection,
and defense-in-depth against attacks:
- alg none
- algorithm mismatch (HS256 vs RS256 key confusion)
- non-string / list header alg (Astra probe)
- non-string / list issuer (Astra probe)
- invalid / list / dict / number / blank subject
- conflicting tenant_id and tid claims
- malformed scopes (integer, list of non-strings)
- malformed user_id / uid
- deterministic current_time clock injection & leeway boundary testing
"""

import os
import sys
import unittest
import uuid
from datetime import datetime, timezone, timedelta

# Ensure src is in python path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))

try:
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization
    JWT_AVAILABLE = True
except ImportError:
    JWT_AVAILABLE = False

from seap.auth.principal import AuthenticatedPrincipal, UserRole
from seap.auth.jwt_verifier import IssuerConfig, JWTVerifier
from seap.auth.exceptions import (
    AuthenticationError,
    InvalidTokenError,
    ExpiredTokenError,
    FutureTokenError,
    AlgorithmMismatchError,
    MissingClaimError,
)


@unittest.skipUnless(JWT_AVAILABLE, "PyJWT and cryptography must be installed")
class TestJWTVerifier(unittest.TestCase):
    """
    Comprehensive unit tests for JWTVerifier.
    """

    @classmethod
    def setUpClass(cls):
        cls.rsa_private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048
        )
        cls.rsa_public_pem = cls.rsa_private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode("utf-8")
        cls.rsa_private_pem = cls.rsa_private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        ).decode("utf-8")

        cls.hmac_secret = "test_synthetic_secret_key_1234567890_abcdef"

        cls.issuer_rs = "https://auth.seap.edu"
        cls.issuer_hs = "https://local-dev.seap.edu"
        cls.audience = "https://api.seap.edu"

        cls.config_rs = IssuerConfig(
            issuer=cls.issuer_rs,
            public_key_or_secret=cls.rsa_public_pem,
            allowed_algorithms=["RS256"],
            expected_audience=cls.audience,
            clock_leeway_seconds=0
        )
        cls.config_hs = IssuerConfig(
            issuer=cls.issuer_hs,
            public_key_or_secret=cls.hmac_secret,
            allowed_algorithms=["HS256"],
            expected_audience=cls.audience,
            clock_leeway_seconds=0
        )

        cls.verifier = JWTVerifier(
            issuers={
                cls.issuer_rs: cls.config_rs,
                cls.issuer_hs: cls.config_hs,
            }
        )

    def _generate_valid_claims(self, issuer=None, role="STUDENT"):
        now = datetime.now(timezone.utc)
        return {
            "sub": "SV1971020481",
            "iss": issuer or self.issuer_rs,
            "aud": self.audience,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
            "tenant_id": str(uuid.uuid4()),
            "role": role,
            "email": "student@seap.edu",
            "scopes": ["submission:read", "submission:upload"]
        }

    def test_valid_rs256_token_decodes_principal(self):
        claims = self._generate_valid_claims(issuer=self.issuer_rs, role="STUDENT")
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        principal = self.verifier.verify_token(token)
        self.assertIsInstance(principal, AuthenticatedPrincipal)
        self.assertEqual(principal.subject, claims["sub"])
        self.assertEqual(principal.issuer, self.issuer_rs)
        self.assertEqual(str(principal.tenant_id), claims["tenant_id"])
        self.assertEqual(principal.role, UserRole.STUDENT)
        self.assertEqual(principal.email, "student@seap.edu")
        self.assertIn("submission:read", principal.scopes)
        self.assertIn("submission:upload", principal.scopes)

    def test_valid_hs256_token_decodes_principal(self):
        claims = self._generate_valid_claims(issuer=self.issuer_hs, role="INSTRUCTOR")
        user_uuid = str(uuid.uuid4())
        claims["user_id"] = user_uuid
        token = jwt.encode(claims, self.hmac_secret, algorithm="HS256")

        principal = self.verifier.verify_token(token)
        self.assertEqual(principal.issuer, self.issuer_hs)
        self.assertEqual(principal.role, UserRole.INSTRUCTOR)
        self.assertEqual(str(principal.internal_user_id), user_uuid)

    def test_bearer_prefix_stripped_cleanly(self):
        claims = self._generate_valid_claims()
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")
        bearer_token = f"Bearer {token}"

        principal = self.verifier.verify_token(bearer_token)
        self.assertEqual(principal.subject, claims["sub"])

    def test_invalid_signature_rejected(self):
        claims = self._generate_valid_claims()
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")
        parts = token.split(".")
        tampered_sig = parts[2][:-4] + "AAAA"
        tampered_token = f"{parts[0]}.{parts[1]}.{tampered_sig}"

        with self.assertRaises(InvalidTokenError):
            self.verifier.verify_token(tampered_token)

    def test_expired_token_rejected(self):
        claims = self._generate_valid_claims()
        now = datetime.now(timezone.utc)
        claims["iat"] = int((now - timedelta(hours=2)).timestamp())
        claims["exp"] = int((now - timedelta(hours=1)).timestamp())
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        with self.assertRaises(ExpiredTokenError):
            self.verifier.verify_token(token)

    def test_future_nbf_rejected(self):
        claims = self._generate_valid_claims()
        now = datetime.now(timezone.utc)
        claims["nbf"] = int((now + timedelta(minutes=10)).timestamp())
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        with self.assertRaises(FutureTokenError):
            self.verifier.verify_token(token)

    def test_missing_mandatory_claims(self):
        for claim in ["sub", "iss", "aud", "exp", "role", "tenant_id"]:
            claims = self._generate_valid_claims()
            claims.pop(claim)
            token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")
            with self.assertRaises(MissingClaimError) as ctx:
                self.verifier.verify_token(token)
            self.assertEqual(ctx.exception.missing_claim, claim)

    def test_algorithm_none_strictly_rejected(self):
        claims = self._generate_valid_claims()
        token = jwt.encode(claims, key="", algorithm="none")

        with self.assertRaises(AlgorithmMismatchError) as ctx:
            self.verifier.verify_token(token)
        self.assertIn("strictly prohibited", str(ctx.exception))

    def test_algorithm_mismatch_rejected(self):
        claims = self._generate_valid_claims(issuer=self.issuer_rs)
        forged_token = jwt.encode(claims, "symmetric_attacker_secret", algorithm="HS256")

        with self.assertRaises(AlgorithmMismatchError) as ctx:
            self.verifier.verify_token(forged_token)
        self.assertIn("is not in allowed algorithms", str(ctx.exception))

    def test_untrusted_issuer_rejected(self):
        claims = self._generate_valid_claims(issuer="https://evil-idp.attacker.com")
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        with self.assertRaises(AuthenticationError) as ctx:
            self.verifier.verify_token(token)
        self.assertEqual(ctx.exception.error_code, "UNTRUSTED_ISSUER")

    def test_audience_mismatch_rejected(self):
        claims = self._generate_valid_claims()
        claims["aud"] = "https://wrong-api.example.com"
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        with self.assertRaises(AuthenticationError) as ctx:
            self.verifier.verify_token(token)
        self.assertEqual(ctx.exception.error_code, "AUDIENCE_MISMATCH")

    def test_malformed_tenant_uuid_rejected(self):
        claims = self._generate_valid_claims()
        claims["tenant_id"] = "not-a-valid-uuid"
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        with self.assertRaises(AuthenticationError) as ctx:
            self.verifier.verify_token(token)
        self.assertEqual(ctx.exception.error_code, "MALFORMED_TENANT_ID")

    def test_invalid_role_rejected(self):
        claims = self._generate_valid_claims()
        claims["role"] = "SUPER_USER_BYPASS"
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        with self.assertRaises(AuthenticationError) as ctx:
            self.verifier.verify_token(token)
        self.assertEqual(ctx.exception.error_code, "INVALID_ROLE")

    # --- ASTRA PROBE CASES & P2 FINDING FIXES ---

    def test_astra_probe_alg_header_as_list_raises_authentication_error(self):
        """
        Probe Astra: alg header provided as a list e.g. ["RS256"].
        Must raise AlgorithmMismatchError (subclass of AuthenticationError), NOT AttributeError!
        """
        import base64
        import json
        header = {"alg": ["RS256"], "typ": "JWT"}
        payload = self._generate_valid_claims()
        
        h_b64 = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
        p_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        sig_b64 = base64.urlsafe_b64encode(b"synthetic_sig_bytes").decode().rstrip("=")
        token = f"{h_b64}.{p_b64}.{sig_b64}"

        with self.assertRaises(AuthenticationError) as ctx:
            self.verifier.verify_token(token)
        self.assertIsInstance(ctx.exception, AlgorithmMismatchError)

    def test_astra_probe_iss_claim_as_list_raises_authentication_error(self):
        """
        Probe Astra: iss claim provided as a list e.g. ["https://auth.seap.edu"].
        Must raise AuthenticationError (INVALID_ISSUER), NOT TypeError!
        """
        import base64
        import json
        header = {"alg": "RS256", "typ": "JWT"}
        payload = self._generate_valid_claims()
        payload["iss"] = ["https://auth.seap.edu"]

        h_b64 = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
        p_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        sig_b64 = base64.urlsafe_b64encode(b"synthetic_sig_bytes").decode().rstrip("=")
        token = f"{h_b64}.{p_b64}.{sig_b64}"

        with self.assertRaises(AuthenticationError) as ctx:
            self.verifier.verify_token(token)
        self.assertEqual(ctx.exception.error_code, "INVALID_ISSUER")

    def test_invalid_sub_claim_types_rejected(self):
        """Reject non-string, list, dict, number, and blank sub claims."""
        for bad_sub in [["student_id"], {"id": "123"}, 12345, "", "   "]:
            claims = self._generate_valid_claims()
            claims["sub"] = bad_sub
            token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")
            with self.assertRaises(AuthenticationError) as ctx:
                self.verifier.verify_token(token)
            self.assertIn(ctx.exception.error_code, ("INVALID_SUBJECT", "MISSING_CLAIM"))

    def test_conflicting_tenant_id_and_tid_rejected(self):
        """When both tenant_id and tid are provided but conflict, must reject."""
        claims = self._generate_valid_claims()
        claims["tenant_id"] = str(uuid.uuid4())
        claims["tid"] = str(uuid.uuid4())  # Different UUID!

        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")
        with self.assertRaises(AuthenticationError) as ctx:
            self.verifier.verify_token(token)
        self.assertEqual(ctx.exception.error_code, "TENANT_ID_CONFLICT")

    def test_matching_tenant_id_and_tid_accepted(self):
        """When both tenant_id and tid are provided and match, accept cleanly."""
        claims = self._generate_valid_claims()
        same_id = str(uuid.uuid4())
        claims["tenant_id"] = same_id
        claims["tid"] = same_id

        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")
        principal = self.verifier.verify_token(token)
        self.assertEqual(str(principal.tenant_id), same_id)

    def test_malformed_scopes_rejected(self):
        """Reject non-string, integer, or invalid lists in scopes."""
        for bad_scopes in [12345, ["valid", 999], {"read": True}]:
            claims = self._generate_valid_claims()
            claims["scopes"] = bad_scopes
            token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")
            with self.assertRaises(AuthenticationError) as ctx:
                self.verifier.verify_token(token)
            self.assertEqual(ctx.exception.error_code, "MALFORMED_SCOPES")

    def test_malformed_user_id_claim_rejected(self):
        """If user_id / uid is present, it must be a valid UUID string (cannot be silently ignored)."""
        for bad_uid in ["not-a-uuid", 12345, "   "]:
            claims = self._generate_valid_claims(role="INSTRUCTOR")
            claims["uid"] = bad_uid
            token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")
            with self.assertRaises(AuthenticationError) as ctx:
                self.verifier.verify_token(token)
            self.assertEqual(ctx.exception.error_code, "MALFORMED_USER_ID")

    def test_deterministic_current_time_clock_injection_and_boundary(self):
        """
        Verify that passing current_time enforces deterministic clock verification
        across exp, nbf, and iat without relying on system time.
        Boundary parity with PyJWT:
        - PyJWT verifies exp via `exp <= now - leeway`.
        - At now == exp (with leeway 0), exp <= now is True, so token is EXPIRED.
        - At now == exp - 1s, token is VALID.
        """
        base_time = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)
        claims = self._generate_valid_claims()
        claims["iat"] = int(base_time.timestamp())
        claims["nbf"] = int((base_time + timedelta(seconds=10)).timestamp())
        claims["exp"] = int((base_time + timedelta(seconds=100)).timestamp())

        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        # 1. Before nbf (at base_time): FutureTokenError
        with self.assertRaises(FutureTokenError):
            self.verifier.verify_token(token, current_time=base_time)

        # 2. At nbf (base_time + 10s): Valid
        p = self.verifier.verify_token(token, current_time=base_time + timedelta(seconds=10))
        self.assertEqual(p.subject, claims["sub"])

        # 3. Inside active window (base_time + 50s): Valid
        p2 = self.verifier.verify_token(token, current_time=base_time + timedelta(seconds=50))
        self.assertEqual(p2.subject, claims["sub"])

        # 4. 1 second before exp (base_time + 99s): Valid
        p3 = self.verifier.verify_token(token, current_time=base_time + timedelta(seconds=99))
        self.assertEqual(p3.subject, claims["sub"])

        # 5. At exp exact boundary (base_time + 100s): ExpiredTokenError (PyJWT parity: exp <= now - leeway)
        with self.assertRaises(ExpiredTokenError):
            self.verifier.verify_token(token, current_time=base_time + timedelta(seconds=100))

        # 6. 1 second past exp (base_time + 101s): ExpiredTokenError
        with self.assertRaises(ExpiredTokenError):
            self.verifier.verify_token(token, current_time=base_time + timedelta(seconds=101))

    def test_deterministic_current_time_with_clock_leeway(self):
        """
        Verify clock leeway deterministic boundary with injected clock.
        Boundary parity with PyJWT:
        - At now == exp + leeway, exp <= (exp + leeway) - leeway is True -> ExpiredTokenError.
        - At now == exp + leeway - 1s, token is VALID.
        """
        leeway_config = IssuerConfig(
            issuer="https://leeway-det.seap.edu",
            public_key_or_secret=self.hmac_secret,
            allowed_algorithms=["HS256"],
            expected_audience=self.audience,
            clock_leeway_seconds=15
        )
        det_verifier = JWTVerifier({"https://leeway-det.seap.edu": leeway_config})

        base_time = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)
        claims = self._generate_valid_claims(issuer="https://leeway-det.seap.edu")
        claims["iat"] = int(base_time.timestamp())
        claims["exp"] = int((base_time + timedelta(seconds=100)).timestamp())

        token = jwt.encode(claims, self.hmac_secret, algorithm="HS256")

        # Expired by 10s (base_time + 110s) -> within 15s leeway -> Valid
        p = det_verifier.verify_token(token, current_time=base_time + timedelta(seconds=110))
        self.assertEqual(p.subject, claims["sub"])

        # 1 second before leeway boundary (base_time + 114s) -> Valid
        p_boundary_valid = det_verifier.verify_token(token, current_time=base_time + timedelta(seconds=114))
        self.assertEqual(p_boundary_valid.subject, claims["sub"])

        # Exactly at leeway boundary (base_time + 115s) -> ExpiredTokenError (PyJWT parity)
        with self.assertRaises(ExpiredTokenError):
            det_verifier.verify_token(token, current_time=base_time + timedelta(seconds=115))

        # Beyond leeway (base_time + 116s) -> ExpiredTokenError
        with self.assertRaises(ExpiredTokenError):
            det_verifier.verify_token(token, current_time=base_time + timedelta(seconds=116))

    def test_numeric_date_boolean_rejected(self):
        """
        RFC 7519 NumericDate: Python bool (subclass of int) must be strictly rejected
        on both default and custom clock paths.
        """
        base_time = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)
        for claim_name in ("exp", "nbf", "iat"):
            claims = self._generate_valid_claims()
            claims[claim_name] = True  # bool
            token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

            # Default clock path
            with self.assertRaises(AuthenticationError) as ctx:
                self.verifier.verify_token(token)
            self.assertEqual(ctx.exception.error_code, f"MALFORMED_{claim_name.upper()}")

            # Custom clock path
            with self.assertRaises(AuthenticationError) as ctx2:
                self.verifier.verify_token(token, current_time=base_time)
            self.assertEqual(ctx2.exception.error_code, f"MALFORMED_{claim_name.upper()}")

    def test_numeric_date_nan_and_inf_rejected(self):
        """
        RFC 7519 NumericDate: NaN and Infinity floats must be strictly rejected
        on both default and custom clock paths.
        """
        base_time = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)
        for bad_val in (float("nan"), float("inf"), float("-inf")):
            claims = self._generate_valid_claims()
            claims["exp"] = bad_val
            token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

            # Default clock path
            with self.assertRaises(AuthenticationError) as ctx:
                self.verifier.verify_token(token)
            self.assertEqual(ctx.exception.error_code, "MALFORMED_EXP")

            # Custom clock path
            with self.assertRaises(AuthenticationError) as ctx2:
                self.verifier.verify_token(token, current_time=base_time)
            self.assertEqual(ctx2.exception.error_code, "MALFORMED_EXP")

    def test_numeric_date_string_rejected(self):
        """
        RFC 7519 NumericDate: String representations of timestamps must be rejected.
        """
        claims = self._generate_valid_claims()
        claims["exp"] = "1750000000"
        token = jwt.encode(claims, self.rsa_private_pem, algorithm="RS256")

        with self.assertRaises(AuthenticationError) as ctx:
            self.verifier.verify_token(token)
        self.assertEqual(ctx.exception.error_code, "MALFORMED_EXP")


if __name__ == "__main__":
    unittest.main()
