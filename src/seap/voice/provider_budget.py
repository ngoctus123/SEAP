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
