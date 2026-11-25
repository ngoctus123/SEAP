"""Unit tests for settings, local storage, DB connectivity and lazy bootstrap."""

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from seap.bootstrap.settings import SeapSettings
from seap.bootstrap.container import ServiceContainer, build_api_container, build_worker_container
from seap.adapters.persistence.db import (
    SyncConnectionProvider,
    DatabaseUnavailableError,
)
from seap.adapters.storage.local_s3_store import (
    LocalS3Store,
    StorageConflictError,
    StorageIntegrityError,
    StorageSecurityError,
)


class SeapSettingsTests(unittest.TestCase):
    def setUp(self):
        self._saved = {
            key: os.environ.get(key)
            for key in (
                "APP_ENV", "DATABASE_URL", "SEAP_ENV", "SEAP_DATABASE_URL",
                "SEAP_JWT_SECRET", "SEAP_JWT_ISSUER", "SEAP_JWT_AUDIENCE",
            )
        }
        for key in self._saved:
            os.environ.pop(key, None)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_defaults(self):
        settings = SeapSettings(_env_file=None)
        self.assertEqual(settings.env, "development")
        self.assertTrue(settings.enable_dev_auth)
        self.assertTrue(settings.psycopg2_dsn.startswith("postgresql://"))
        self.assertTrue(settings.is_dev_auth_allowed)

    def test_legacy_environment_fallbacks(self):
        with patch.dict(os.environ, {"APP_ENV": "test", "DATABASE_URL": "postgresql://legacy/db"}):
            settings = SeapSettings(_env_file=None)
        self.assertEqual(settings.env, "test")
        self.assertEqual(settings.database_url, "postgresql://legacy/db")

    def test_explicit_prefixed_values_win_over_legacy(self):
        with patch.dict(os.environ, {
            "APP_ENV": "production", "DATABASE_URL": "postgresql://legacy/db",
            "SEAP_ENV": "development", "SEAP_DATABASE_URL": "postgresql://preferred/db",
        }):
            settings = SeapSettings(_env_file=None)
        self.assertEqual(settings.env, "development")
        self.assertEqual(settings.database_url, "postgresql://preferred/db")

    def test_psycopg2_dsn_normalizes_driver_schemes(self):
        for scheme in ("postgresql+psycopg2://", "postgresql+asyncpg://"):
            with self.subTest(scheme=scheme):
                settings = SeapSettings(database_url=scheme + "user:pass@localhost/db", _env_file=None)
                self.assertEqual(settings.psycopg2_dsn, "postgresql://user:pass@localhost/db")

    def test_dev_auth_is_disabled_in_production(self):
        settings = SeapSettings(env="production", enable_dev_auth=True, _env_file=None)
        self.assertFalse(settings.is_dev_auth_allowed)

    def test_build_issuer_config(self):
        settings = SeapSettings(
            jwt_secret="unit-test-secret", jwt_issuer="issuer.test",
            jwt_audience="audience.test", jwt_algorithm="HS512", _env_file=None,
        )
        config = settings.build_issuer_config()
        self.assertEqual(config.issuer, "issuer.test")
        self.assertEqual(config.public_key_or_secret, "unit-test-secret")
        self.assertEqual(config.allowed_algorithms, ["HS512"])
        self.assertEqual(config.expected_audience, "audience.test")


class LocalS3StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = LocalS3Store(self.root)
        self.uri = "store://audio/submission-1.wav"

    def tearDown(self):
        self.tmp.cleanup()

    def test_put_is_write_once_and_same_content_is_idempotent(self):
        payload = b"SEAP audio bytes"
        first = self.store.put_bytes(self.uri, payload)
        second = self.store.put_bytes(self.uri, payload)
        self.assertEqual(first, second)
        self.assertEqual(self.store.get_bytes(self.uri), payload)
        self.assertEqual(hashlib.sha256(payload).hexdigest(), hashlib.sha256(self.store.get_bytes(self.uri)).hexdigest())

    def test_put_rejects_different_content_for_existing_uri(self):
        self.store.put_bytes(self.uri, b"first")
        with self.assertRaises(StorageConflictError):
            self.store.put_bytes(self.uri, b"second")

    def test_get_detects_tampered_content(self):
        stored = self.store.put_bytes(self.uri, b"original")
        candidates = [p for p in self.root.rglob("*") if p.is_file()]
        self.assertEqual(len(candidates), 1)
        candidates[0].write_bytes(b"tampered")
        with self.assertRaises(StorageIntegrityError):
            self.store.get_bytes(self.uri, expected_sha256=stored.sha256)

    def test_read_range(self):
        self.store.put_bytes(self.uri, b"0123456789")
        self.assertEqual(self.store.read_range(self.uri, 2, 5), (b"234", 2, 5, 10))

    def test_delete_unreferenced_and_list_uris(self):
        self.store.put_bytes("store://audio/keep.wav", b"keep")
        self.store.put_bytes("store://audio/delete.wav", b"delete")
        self.assertTrue(self.store.delete_unreferenced("store://audio/delete.wav"))
        self.assertEqual(self.store.list_uris(), ["store://audio/keep.wav"])

    def test_unsafe_uris_fail_closed(self):
        invalid = (
            "../escape", "%2e%2e/escape", "audio/\x00bad", r"audio\bad",
            "fixture://audio/file.wav", "/abs/path", "private/file.wav",
        )
        for uri in invalid:
            with self.subTest(uri=repr(uri)):
                with self.assertRaises(StorageSecurityError):
                    self.store.put_bytes(uri, b"x")


class SyncConnectionProviderTests(unittest.TestCase):
    def test_provider_initialization_is_lazy(self):
        with patch("psycopg2.connect") as mock_connect:
            provider = SyncConnectionProvider(
                dsn="postgresql://nobody:secret@127.0.0.1:1/seap_test",
                search_path="public",
            )
            self.assertIsNone(getattr(provider, "_connection", None))
            mock_connect.assert_not_called()

    def test_invalid_search_path_is_rejected(self):
        with self.assertRaises(ValueError):
            SyncConnectionProvider(
                dsn="postgresql://user:password@localhost/db",
                search_path="public; DROP SCHEMA public",
            )

    def test_unreachable_database_error_does_not_leak_credentials(self):
        dsn = "postgresql://private_user:very-secret@127.0.0.1:1/seap_test"
        provider = SyncConnectionProvider(dsn=dsn, search_path="public")
        try:
            provider.open_connection()
        except DatabaseUnavailableError as exc:
            message = str(exc)
            self.assertNotIn("very-secret", message)
            self.assertNotIn("private_user", message)
        else:
            self.fail("Expected DatabaseUnavailableError for unreachable port")


class ServiceContainerTests(unittest.TestCase):
    def _assert_container_is_lazy(self, container):
        self.assertIsNotNone(container.jwt_verifier)
        self.assertIsNotNone(container.review_use_case)
        self.assertIsNotNone(container.feedback_use_case)
        self.assertIsNotNone(container.rubric_mapper)
        for name in (
            "submission_repo", "pipeline_repo", "rubric_repo", "evidence_repo",
            "review_repo", "report_repo", "outbox_repo", "inbox_repo",
        ):
            self.assertIsNotNone(getattr(container, name), name)
        # Resolving services and repositories must not open a PostgreSQL connection.
        self.assertIsNone(getattr(container.db, "_connection", None))

    def test_api_container_resolves_dependencies_without_connecting(self):
        with patch("psycopg2.connect") as mock_connect:
            container = build_api_container()
            self._assert_container_is_lazy(container)
            mock_connect.assert_not_called()

    def test_worker_container_resolves_dependencies_without_connecting(self):
        with patch("psycopg2.connect") as mock_connect:
            container = build_worker_container()
            self._assert_container_is_lazy(container)
            mock_connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
