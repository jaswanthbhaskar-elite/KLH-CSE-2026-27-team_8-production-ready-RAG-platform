"""
Two guards that keep the API responsive while the local model is slow.

GenerationGate     a bounded semaphore. At most N answers are generated at once.
                   A query that finds every slot taken does NOT wait: it is
                   refused straight away (HTTP 503), so no request thread is
                   parked behind a slow model.
QueryRateLimiter   a sliding window per account, with a hard cap on how many
                   accounts it remembers, so its memory cannot grow without bound.

Both are in memory and per process (the same limitation as auth/ratelimit.py).
"""

import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager


class GenerationBusy(Exception):
    """Every generation slot is in use."""

    def __init__(self, limit: int):
        super().__init__(f"all {limit} generation slot(s) are in use")
        self.limit = limit


class GenerationGate:
    def __init__(self, limit: int):
        self.limit = max(1, int(limit))
        # BoundedSemaphore raises if a slot is ever released twice, which would
        # otherwise silently let more than `limit` generations run.
        self._semaphore = threading.BoundedSemaphore(self.limit)
        self._lock = threading.Lock()
        self._in_use = 0

    @property
    def in_use(self) -> int:
        with self._lock:
            return self._in_use

    @contextmanager
    def slot(self):
        """
        Hold one generation slot for the body of the `with` block.

        Raises GenerationBusy immediately (never waits) when none is free. The slot
        is given back in `finally`, so an exception, a timeout or a cancelled
        request cannot leak it.
        """
        if not self._semaphore.acquire(blocking=False):
            raise GenerationBusy(self.limit)
        with self._lock:
            self._in_use += 1
        try:
            yield
        finally:
            with self._lock:
                self._in_use -= 1
            self._semaphore.release()


class QueryRateLimiter:
    """
    Allow at most `limit` requests per `window` seconds for each key (an account ID).

    Memory is bounded two ways: a key holds at most `limit` timestamps (a refused
    request is not recorded), and at most `max_keys` keys are kept. When that cap
    is reached, keys with no recent activity are dropped first, then the least
    recently used one.
    """

    def __init__(self, max_keys: int = 10_000):
        self._max_keys = max(1, max_keys)
        self._events: OrderedDict[str, deque] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._events)

    def check(self, key: str, limit: int, window: float) -> int:
        """Record this request and return 0, or return the seconds to wait (> 0) without recording."""
        now = time.monotonic()
        with self._lock:
            events = self._events.get(key)
            if events is None:
                if len(self._events) >= self._max_keys:
                    self._make_room(now, window)
                events = self._events[key] = deque()
            else:
                self._events.move_to_end(key)
            while events and now - events[0] >= window:
                events.popleft()
            if len(events) >= limit:
                return max(1, int(window - (now - events[0])) + 1)
            events.append(now)
            return 0

    def _make_room(self, now: float, window: float) -> None:
        for stale in [k for k, v in self._events.items() if not v or now - v[-1] >= window]:
            del self._events[stale]
        while len(self._events) >= self._max_keys:
            self._events.popitem(last=False)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
