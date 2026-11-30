"""
A small in-memory limiter for failed logins and registrations.

It resets when the server restarts and is per process. That is enough to slow
down password guessing in this prototype; a real deployment should use a shared
store or a reverse proxy.
"""

import threading
import time
from collections import defaultdict, deque


class FailureLimiter:
    def __init__(self):
        self._events: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, key: str, window: float, now: float) -> deque:
        events = self._events[key]
        while events and now - events[0] > window:
            events.popleft()
        return events

    def retry_after(self, key: str, max_events: int, window: float) -> int:
        """Seconds to wait if `key` is locked out, else 0."""
        now = time.monotonic()
        with self._lock:
            events = self._trim(key, window, now)
            if len(events) >= max_events:
                return max(1, int(window - (now - events[0])) + 1)
        return 0

    def record(self, key: str, window: float) -> None:
        now = time.monotonic()
        with self._lock:
            self._trim(key, window, now).append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


limiter = FailureLimiter()
