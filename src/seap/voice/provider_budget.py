"""SEAP Provider Call Budget Management.

Thread-safe and process-safe provider call attempt budget tracker enforcing atomic
pre-transport reservation. Ensures that at most N provider network transport attempts
can occur for a configured session, demo instance, or concurrent CLI workers.
"""

import contextlib
import datetime
import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

# Platform-appropriate file locking primitives
if sys.platform.startswith("win"):
    import msvcrt

    def _lock_fd(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock_fd(fd: int) -> None:
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
else:
    import fcntl

    def _lock_fd(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_fd(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


@contextlib.contextmanager
def _interprocess_lock_context(lock_path: Path, timeout_sec: float = 10.0, poll_interval: float = 0.005):
    """Acquire an exclusive OS-level inter-process lock with timeout and retry."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o666)
    start_time = time.monotonic()
    acquired = False
    try:
        while True:
            try:
                _lock_fd(fd)
                acquired = True
                break
            except (OSError, IOError, BlockingIOError):
                if time.monotonic() - start_time >= timeout_sec:
                    raise TimeoutError(f"Timeout acquiring inter-process lock on {lock_path} after {timeout_sec}s")
                time.sleep(poll_interval)
        yield
    finally:
        if acquired:
            try:
                _unlock_fd(fd)
            except Exception:
                pass
        try:
            os.close(fd)
        except Exception:
            pass


class ProviderCallBudget:
    """Thread-safe provider call attempt budget tracker enforcing atomic reservation."""

    def __init__(self, initial_budget: int = 10):
        self._lock = threading.Lock()
        self._remaining = max(0, int(initial_budget))

    def reserve_call(self) -> bool:
        """Atomically reserve 1 budget attempt. Returns True if reserved, False if exhausted."""
        with self._lock:
            if self._remaining <= 0:
                return False
            self._remaining -= 1
            return True

    def get_remaining(self) -> int:
        """Get the current number of remaining unreserved attempts."""
        with self._lock:
            return self._remaining

    def set_budget(self, count: int) -> None:
        """Set or reset the remaining attempt budget."""
        with self._lock:
            self._remaining = max(0, int(count))

    @property
    def remaining(self) -> int:
        """Read-only property for remaining budget count."""
        with self._lock:
            return self._remaining


class PersistentProviderBudget(ProviderCallBudget):
    """File-backed process-safe and thread-safe provider attempt budget.

    Persists quota on disk to ensure reservations are authoritative across process
    invocations. Serializes the entire reservation critical section across processes
    using OS-level byte-range/advisory file locking.

    Does NOT fabricate positive budget out of thin air: if the state file
    is missing, malformed, or has remaining_calls <= 0, or if lock acquisition fails,
    reservations strictly fail closed (reserve_call() -> False).
    """

    def __init__(self, state_path):
        self._path = Path(state_path)
        self._lock_path = self._path.with_name(self._path.name + ".lock")
        self._lock = threading.Lock()
        super().__init__(initial_budget=self._read_current_remaining())

    def _read_current_remaining(self) -> int:
        if not self._path.exists():
            return 0
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return max(0, int(data.get("remaining_calls", 0)))
        except Exception:
            return 0

    def reserve_call(self) -> bool:
        """Atomically reserve 1 budget attempt across concurrent processes and threads.

        Fails closed (returns False) on quota exhaustion, missing/corrupt state file,
        lock timeout, or any I/O exception.
        """
        with self._lock:
            try:
                with _interprocess_lock_context(self._lock_path):
                    if not self._path.exists():
                        self._remaining = 0
                        return False

                    try:
                        data = json.loads(self._path.read_text(encoding="utf-8"))
                    except Exception:
                        self._remaining = 0
                        return False

                    remaining = max(0, int(data.get("remaining_calls", 0)))
                    if remaining <= 0:
                        self._remaining = 0
                        return False

                    new_remaining = remaining - 1
                    data["remaining_calls"] = new_remaining
                    data["consumed_calls"] = int(data.get("consumed_calls", 0)) + 1
                    data["last_reserved_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()

                    # Atomic write via unique PID+UUID temporary file
                    tmp_path = self._path.with_name(f"{self._path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
                    try:
                        tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
                        tmp_path.replace(self._path)
                    finally:
                        if tmp_path.exists():
                            try:
                                tmp_path.unlink()
                            except Exception:
                                pass

                    self._remaining = new_remaining
                    return True
            except Exception:
                return False

    def get_remaining(self) -> int:
        """Get the current number of remaining unreserved attempts under inter-process lock."""
        with self._lock:
            try:
                with _interprocess_lock_context(self._lock_path):
                    rem = self._read_current_remaining()
                    self._remaining = rem
                    return rem
            except Exception:
                return self._read_current_remaining()

    @property
    def remaining(self) -> int:
        return self.get_remaining()

    def set_budget(self, count: int) -> None:
        """Set or reset the remaining attempt budget in persistent state file."""
        with self._lock:
            try:
                with _interprocess_lock_context(self._lock_path):
                    data = {}
                    if self._path.exists():
                        try:
                            data = json.loads(self._path.read_text(encoding="utf-8"))
                        except Exception:
                            pass
                    new_remaining = max(0, int(count))
                    data["remaining_calls"] = new_remaining
                    data["last_reset_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()

                    tmp_path = self._path.with_name(f"{self._path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
                    try:
                        tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
                        tmp_path.replace(self._path)
                    finally:
                        if tmp_path.exists():
                            try:
                                tmp_path.unlink()
                            except Exception:
                                pass
                    self._remaining = new_remaining
            except Exception:
                pass

    @classmethod
    def create_budget_file(cls, state_path, total_calls: int = 10) -> "PersistentProviderBudget":
        """Explicitly initialize a budget state file with authoritative quota."""
        p = Path(state_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        lock_path = p.with_name(p.name + ".lock")

        data = {
            "total_calls_allocated": int(total_calls),
            "remaining_calls": max(0, int(total_calls)),
            "consumed_calls": 0,
            "created_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat()
        }

        with _interprocess_lock_context(lock_path):
            tmp_path = p.with_name(f"{p.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
            try:
                tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
                tmp_path.replace(p)
            finally:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except Exception:
                        pass
        return cls(p)
