"""Path-safe, write-once local implementation of the SEAP store:// interface."""
from __future__ import annotations

import hashlib
import os
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence
from urllib.parse import unquote

from seap.audio.store_resolver import (
    SafeStoreResolver,
    has_parent_traversal,
    is_path_contained,
)


class StorageError(Exception):
    """Base class for local object-storage failures."""


class StorageConflictError(StorageError):
    """Raised when a write-once key already contains different bytes."""


class StorageNotFoundError(StorageError):
    """Raised when an object does not exist."""


class StorageSecurityError(StorageError):
    """Raised when a URI or resolved path violates storage boundaries."""


class StorageIntegrityError(StorageError):
    """Raised when stored bytes do not match their expected digest."""


@dataclass(frozen=True)
class StoredObject:
    uri: str
    sha256: str
    byte_size: int
    path: Path


class LocalS3Store:
    """Filesystem-backed, write-once object store with strict URI boundaries."""

    ALLOWED_PREFIXES = ("audio/", "reports/", "transcripts/", "temp/")
    _write_lock = threading.RLock()

    def __init__(
        self,
        store_root: Path,
        fixture_roots: Optional[Sequence[Path]] = None,
    ):
        self.store_root = Path(store_root).expanduser().resolve()
        self.fixture_roots = tuple(
            Path(root).expanduser().resolve() for root in (fixture_roots or ())
        )
        self.store_root.mkdir(parents=True, exist_ok=True)
        self._resolver = SafeStoreResolver(
            repo_root=self.store_root.parent,
            fixture_roots=self.fixture_roots,
            store_roots=[self.store_root],
            allow_absolute=False,
        )

    @staticmethod
    def _digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def resolve_safe_path(self, uri: str) -> Path:
        """Resolve a canonical store URI without requiring the object to exist."""
        if not isinstance(uri, str) or not uri or "\x00" in uri:
            raise StorageSecurityError("Invalid storage URI")
        if not uri.startswith("store://"):
            raise StorageSecurityError("Only store:// URIs are accepted")

        raw_payload = uri[len("store://"):]
        if not raw_payload or raw_payload.startswith(("/", "\\")):
            raise StorageSecurityError("Storage URI must contain a relative key")

        # Decode before validation so encoded traversal/separators cannot bypass it.
        payload = unquote(raw_payload)
        if (
            not payload
            or "\x00" in payload
            or "\\" in payload
            or has_parent_traversal(payload)
            or has_parent_traversal(raw_payload.replace("%2e", ".",).replace("%2E", "."))
        ):
            raise StorageSecurityError("Unsafe storage URI path")
        if payload.startswith("/") or ":" in payload.split("/", 1)[0]:
            raise StorageSecurityError("Absolute paths and drive prefixes are forbidden")
        if not any(payload.startswith(prefix) for prefix in self.ALLOWED_PREFIXES):
            raise StorageSecurityError("Storage URI prefix is not allowlisted")

        parts = payload.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise StorageSecurityError("Storage URI contains an invalid path component")

        candidate = self.store_root.joinpath(*parts)
        if not is_path_contained(candidate, self.store_root):
            raise StorageSecurityError("Storage path escapes the configured root")
        # The resolver is the shared authority for existing store objects.
        if candidate.exists() or candidate.is_symlink():
            resolved = self._resolver.resolve(uri)
            if resolved is None or not is_path_contained(resolved, self.store_root):
                raise StorageSecurityError("Existing storage path failed safe resolution")
            candidate = resolved
        return candidate

    def put_bytes(self, uri: str, data: bytes) -> StoredObject:
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        target = self.resolve_safe_path(uri)
        digest = self._digest(data)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not is_path_contained(target.parent, self.store_root):
            raise StorageSecurityError("Storage parent escapes the configured root")

        with self._write_lock:
            if target.exists():
                existing = self.get_bytes(uri)
                existing_digest = self._digest(existing)
                if existing_digest == digest:
                    return StoredObject(uri, digest, len(existing), target)
                raise StorageConflictError(f"Object already exists with different content: {uri}")

            fd, temp_name = tempfile.mkstemp(prefix=".seap-", suffix=".tmp", dir=str(target.parent))
            temp_path = Path(temp_name)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                if not is_path_contained(temp_path, self.store_root):
                    raise StorageSecurityError("Temporary file escaped the storage root")
                # Recheck immediately before replacement to preserve write-once behavior.
                if target.exists():
                    existing = self.get_bytes(uri)
                    if self._digest(existing) == digest:
                        return StoredObject(uri, digest, len(existing), target)
                    raise StorageConflictError(
                        f"Object already exists with different content: {uri}"
                    )
                os.replace(temp_path, target)
                try:
                    directory_fd = os.open(str(target.parent), os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    # Some platforms/filesystems do not support directory fsync.
                    pass
            finally:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

        verified = self.get_bytes(uri, expected_sha256=digest)
        return StoredObject(uri, self._digest(verified), len(verified), target)

    def get_bytes(self, uri: str, expected_sha256: Optional[str] = None) -> bytes:
        path = self.resolve_safe_path(uri)
        if not path.is_file():
            raise StorageNotFoundError(f"Storage object not found: {uri}")
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise StorageNotFoundError(f"Storage object not found: {uri}") from exc
        if expected_sha256 is not None and self._digest(data) != expected_sha256:
            raise StorageIntegrityError(f"SHA-256 mismatch for storage object: {uri}")
        return data

    def read_range(
        self, uri: str, start: int = 0, end: Optional[int] = None
    ) -> tuple[bytes, int, int, int]:
        data = self.get_bytes(uri)
        total = len(data)
        if start < 0 or (end is not None and end < 0):
            raise ValueError("Range bounds must be non-negative")
        actual_start = min(start, total)
        actual_end = total if end is None else min(max(end, actual_start), total)
        return data[actual_start:actual_end], actual_start, actual_end, total

    def exists(self, uri: str) -> bool:
        path = self.resolve_safe_path(uri)
        return path.is_file()

    def stat_sha256(self, uri: str) -> tuple[str, int]:
        data = self.get_bytes(uri)
        return self._digest(data), len(data)

    def delete_unreferenced(self, uri: str) -> bool:
        path = self.resolve_safe_path(uri)
        if not path.exists():
            return False
        if not path.is_file():
            raise StorageSecurityError("Only regular object files can be deleted")
        path.unlink()
        return True

    def list_uris(self, prefix: str = "store://") -> list[str]:
        if not isinstance(prefix, str) or not prefix.startswith("store://"):
            raise StorageSecurityError("Listing prefix must use store://")
        relative_prefix = prefix[len("store://"):]
        if relative_prefix:
            # Validate both the prefix and its namespace before traversing.
            if not any(
                (relative_prefix + ("" if relative_prefix.endswith("/") else "/")).startswith(p)
                for p in self.ALLOWED_PREFIXES
            ):
                raise StorageSecurityError("Listing prefix is not allowlisted")
            if (
                "\\" in relative_prefix
                or "\x00" in relative_prefix
                or has_parent_traversal(unquote(relative_prefix))
                or "%2e" in relative_prefix.lower()
            ):
                raise StorageSecurityError("Unsafe listing prefix")
        results: list[str] = []
        for path in self.store_root.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            if not is_path_contained(path, self.store_root):
                continue
            key = path.relative_to(self.store_root).as_posix()
            if not any(key.startswith(allowed) for allowed in self.ALLOWED_PREFIXES):
                continue
            if relative_prefix and not key.startswith(relative_prefix):
                continue
            results.append("store://" + key)
        return sorted(results)
