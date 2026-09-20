"""SEAP Provider Call Budget Management.

Thread-safe provider call attempt budget tracker enforcing atomic pre-transport reservation.
Ensures that at most N provider network transport attempts can occur for a configured session
or demo instance.
"""

import threading
from typing import Optional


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
    """File-backed thread-safe provider attempt budget.

    Persists quota on disk to ensure reservations are authoritative across process
    invocations. Does NOT fabricate positive budget out of thin air: if the state file
    is missing, malformed, or has remaining_calls <= 0, reservations fail closed.
    """

    def __init__(self, state_path):
        import datetime
        import json
        from pathlib import Path

        self._path = Path(state_path)
        self._lock = threading.Lock()
        super().__init__(initial_budget=self._read_current_remaining())

    def _read_current_remaining(self) -> int:
        import json
        if not self._path.exists():
            return 0
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return max(0, int(data.get("remaining_calls", 0)))
        except Exception:
            return 0

    def reserve_call(self) -> bool:
        """Atomically reserve 1 budget attempt from persistent state file."""
        import datetime
        import json

        with self._lock:
            remaining = self._read_current_remaining()
            if remaining <= 0:
                self._remaining = 0
                return False

            new_remaining = remaining - 1
            try:
                data = {}
                if self._path.exists():
                    try:
                        data = json.loads(self._path.read_text(encoding="utf-8"))
                    except Exception:
                        pass
                data["remaining_calls"] = new_remaining
                data["consumed_calls"] = int(data.get("consumed_calls", 0)) + 1
                data["last_reserved_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()

                # Atomic write via temporary file
                tmp_path = self._path.with_suffix(".tmp")
                tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
                tmp_path.replace(self._path)

                self._remaining = new_remaining
                return True
            except Exception:
                return False

    def get_remaining(self) -> int:
        with self._lock:
            return self._read_current_remaining()

    @classmethod
    def create_budget_file(cls, state_path, total_calls: int = 10) -> "PersistentProviderBudget":
        """Explicitly initialize a budget state file with authoritative quota."""
        import datetime
        import json
        from pathlib import Path

        p = Path(state_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "total_calls_allocated": int(total_calls),
            "remaining_calls": max(0, int(total_calls)),
            "consumed_calls": 0,
            "created_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat()
        }
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(p)
        return cls(p)
