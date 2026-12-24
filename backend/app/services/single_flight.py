"""Thread-safe in-process single-flight cache for concurrent request coalescing.

Prevents duplicate concurrent computation when multiple HTTP clients (e.g.
Explore map grid-scores, ward detail drawer, Adaptation Priority Index, and
Interventions screening) request the same cold scenario or static dataset
simultaneously.

Properties:
- Pure Python stdlib (`threading.Lock`, `threading.Event`, `OrderedDict`).
  No Redis or external infrastructure required.
- Safe exception propagation: if the leader computation fails, waiting callers
  receive the same exception and the failed key is NOT cached, so retries work.
- Safe under client disconnect: because FastAPI sync endpoints execute inside
  the threadpool, one client aborting its HTTP connection does not cancel the
  shared worker computation needed by other concurrent clients.
- Bounded LRU eviction (`maxsize`) prevents unbounded memory growth.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import threading
from typing import Callable, Generic, Hashable, TypeVar

K = TypeVar("K", bound=Hashable)
V = TypeVar("V")


@dataclass
class _InFlight(Generic[V]):
    event: threading.Event
    result: V | None = None
    error: BaseException | None = None


class SingleFlightCache(Generic[K, V]):
    """Bounded LRU cache with per-key single-flight request coalescing."""

    def __init__(self, maxsize: int = 32) -> None:
        if maxsize < 1:
            raise ValueError("maxsize must be >= 1")
        self._maxsize = maxsize
        self._lock = threading.Lock()
        self._cache: OrderedDict[K, V] = OrderedDict()
        self._in_flight: dict[K, _InFlight[V]] = {}
        self._hits = 0
        self._misses = 0
        self._coalesced = 0

    def get_or_compute(self, key: K, compute_fn: Callable[[], V]) -> V:
        """Return cached value for `key`, coalescing concurrent misses."""
        while True:
            with self._lock:
                if key in self._cache:
                    self._cache.move_to_end(key)
                    self._hits += 1
                    return self._cache[key]

                flight = self._in_flight.get(key)
                if flight is None:
                    flight = _InFlight(event=threading.Event())
                    self._in_flight[key] = flight
                    self._misses += 1
                    is_leader = True
                else:
                    self._coalesced += 1
                    is_leader = False

            if is_leader:
                try:
                    value = compute_fn()
                except BaseException as exc:
                    with self._lock:
                        flight.error = exc
                        self._in_flight.pop(key, None)
                        flight.event.set()
                    raise
                else:
                    with self._lock:
                        flight.result = value
                        self._cache[key] = value
                        self._cache.move_to_end(key)
                        while len(self._cache) > self._maxsize:
                            self._cache.popitem(last=False)
                        self._in_flight.pop(key, None)
                        flight.event.set()
                    return value

            # Follower waits outside the global lock for the leader to finish
            flight.event.wait()
            if flight.error is not None:
                raise flight.error
            return flight.result  # type: ignore[return-value]

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._hits = 0
            self._misses = 0
            self._coalesced = 0

    def cache_info(self) -> dict[str, int]:
        with self._lock:
            return {
                "hits": self._hits,
                "misses": self._misses,
                "coalesced": self._coalesced,
                "currsize": len(self._cache),
                "maxsize": self._maxsize,
            }
