"""Authoritative Audio Store Reference & Safe Provenance Resolver for SEAP.

Enforces strict provenance boundary invariants (ASTRA R3):
- A3-R3-F01: Fail-closed parent directory traversal rejection (both '/' and '\\')
  prior to any candidate path evaluation; zero basename alias fallback.
- A3-R3-F02: Scheme namespace isolation:
  * 'fixture://' resolves strictly within authorized fixture roots.
  * 'store://' resolves strictly within authorized evidence store roots.
  * Cross-scheme namespace escape is strictly forbidden.
- A3-R3-F03: Unified trust model across SEAP services (PronunciationService and AudioVerifyStore).
- Symlink containment: Resolved real paths must remain strictly within authorized roots.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional, Sequence, Union


def has_parent_traversal(ref_payload: str) -> bool:
    """Return True if ref_payload contains any parent traversal '..' components.
    
    Checks across both forward-slash ('/') and backslash ('\\\\') separators.
    """
    if not ref_payload or not isinstance(ref_payload, str):
        return False
    # Normalize backslashes to forward slashes
    normalized = ref_payload.replace("\\", "/")
    # Split into path components
    parts = normalized.split("/")
    return any(p == ".." for p in parts)


def is_path_contained(target_path: Path, root: Path) -> bool:
    """Check if target_path, when fully resolved, strictly resides inside root.
    
    Prevents path traversal, symlink escapes, and cross-root escapes.
    """
    try:
        real_target = target_path.resolve()
        real_root = root.resolve()
        try:
            return real_target == real_root or real_target.is_relative_to(real_root)
        except AttributeError:
            return os.path.commonpath([str(real_root), str(real_target)]) == str(real_root)
    except (ValueError, Exception):
        return False


class SafeStoreResolver:
    """Unified, fail-closed resolver for audio store references."""

    def __init__(
        self,
        repo_root: Path,
        fixture_roots: Optional[Sequence[Path]] = None,
        store_roots: Optional[Sequence[Path]] = None,
        allow_absolute: bool = True,
    ):
        self.repo_root = Path(repo_root).resolve()
        self.fixture_roots = [Path(r).resolve() for r in (fixture_roots or [])]
        self.store_roots = [Path(r).resolve() for r in (store_roots or [])]
        self.allow_absolute = allow_absolute

    @property
    def all_trusted_roots(self) -> List[Path]:
        """Aggregate list of all explicitly authorized root directories."""
        seen = set()
        roots = []
        for r in self.fixture_roots + self.store_roots:
            if r not in seen:
                seen.add(r)
                roots.append(r)
        return roots

    def is_trusted_path(self, path: Union[str, Path]) -> bool:
        """Verify if a path resides within any authorized root (fixture or store)."""
        p = Path(path)
        for root in self.all_trusted_roots:
            if is_path_contained(p, root):
                return True
        return False

    def resolve(self, ref: str) -> Optional[Path]:
        """Resolve ref to a verified, existing Path strictly within authorized boundaries.
        
        Returns:
            Path: Verified authoritative file path.
            None: If ref is empty, invalid, contains traversal, escapes namespace, or does not exist.
        """
        if not ref or not isinstance(ref, str):
            return None
        r = ref.strip()
        if not r:
            return None

        # Fail-closed check: reject any parent traversal syntax immediately
        if has_parent_traversal(r):
            return None

        # 1. Scheme: fixture://
        if r.startswith("fixture://"):
            payload = r[len("fixture://"):].lstrip("/\\")
            if not payload or has_parent_traversal(payload):
                return None
            for f_root in self.fixture_roots:
                cand = f_root / payload
                if is_path_contained(cand, f_root) and cand.is_file():
                    return cand.resolve()
            return None

        # 2. Scheme: store://
        if r.startswith("store://"):
            payload = r[len("store://"):].lstrip("/\\")
            if not payload or has_parent_traversal(payload):
                return None
            for s_root in self.store_roots:
                cand = s_root / payload
                if is_path_contained(cand, s_root) and cand.is_file():
                    # Invariant A3-R4-F01: store:// cannot resolve files in fixture roots
                    if any(is_path_contained(cand, f_root) for f_root in self.fixture_roots):
                        continue
                    return cand.resolve()
            # Also allow store payload that is relative to repo_root IF the candidate resides in store_roots
            cand_repo = self.repo_root / payload
            for s_root in self.store_roots:
                if is_path_contained(cand_repo, s_root) and cand_repo.is_file():
                    if any(is_path_contained(cand_repo, f_root) for f_root in self.fixture_roots):
                        continue
                    return cand_repo.resolve()
            return None

        # 3. Absolute path
        p = Path(r)
        if p.is_absolute():
            if not self.allow_absolute:
                return None
            resolved_p = p.resolve()
            for root in self.all_trusted_roots:
                if is_path_contained(resolved_p, root) and resolved_p.is_file():
                    return resolved_p
            return None

        # 4. Relative path without scheme
        # Test candidate against each store root
        for s_root in self.store_roots:
            cand = s_root / p
            if is_path_contained(cand, s_root) and cand.is_file():
                return cand.resolve()

        # Test candidate relative to repo_root IF it strictly lands in store_roots or fixture_roots
        cand_repo = self.repo_root / p
        for root in self.all_trusted_roots:
            if is_path_contained(cand_repo, root) and cand_repo.is_file():
                return cand_repo.resolve()

        # Test candidate against each fixture root
        for f_root in self.fixture_roots:
            cand = f_root / p
            if is_path_contained(cand, f_root) and cand.is_file():
                return cand.resolve()

        return None
