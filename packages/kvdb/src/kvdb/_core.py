"""Namespace admission, entry expiration, and eviction."""

from collections import OrderedDict
from collections.abc import Hashable
from dataclasses import dataclass
from math import inf, isfinite, nextafter
from numbers import Number
from time import monotonic

from ._metrics import _Metrics, MetricsSnapshot


class NamespaceExistsError(ValueError):
    """The database already has a namespace with this name."""


class CapacityError(ValueError):
    """Creating a namespace would exceed a database admission limit."""


def _positive_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _positive_ttl(value: float, name: str) -> float:
    if not isinstance(value, Number) or isinstance(value, bool):
        raise ValueError(f"{name} must be positive finite seconds")
    try:
        seconds = float(value)
    except (OverflowError, TypeError, ValueError) as error:
        raise ValueError(f"{name} must be positive finite seconds") from error
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{name} must be positive finite seconds")
    return seconds


@dataclass(frozen=True, slots=True)
class _Entry:
    value: object
    deadline: float


class Database:
    """An independent, in-memory collection of namespaces."""

    def __init__(
        self,
        *,
        default_ttl: float = 300,
        default_capacity: int = 1024,
        max_namespaces: int = 64,
        max_reserved_entries: int = 65536,
    ) -> None:
        self._default_ttl = _positive_ttl(default_ttl, "default_ttl")
        self._default_capacity = _positive_int(default_capacity, "default_capacity")
        self._max_namespaces = _positive_int(max_namespaces, "max_namespaces")
        self._max_reserved_entries = _positive_int(
            max_reserved_entries, "max_reserved_entries"
        )
        self._reserved_entries = 0
        self._namespaces: dict[str, Namespace] = {}
        self._metrics = _Metrics()

    def create_namespace(
        self,
        name: str,
        *,
        default_ttl: float | None = None,
        capacity: int | None = None,
    ) -> "Namespace":
        """Reserve capacity and return a new namespace handle."""
        if not isinstance(name, str) or not name:
            raise ValueError("namespace name must be a nonempty string")
        if name in self._namespaces:
            raise NamespaceExistsError(name)
        ttl = (
            self._default_ttl
            if default_ttl is None
            else _positive_ttl(default_ttl, "default_ttl")
        )
        limit = (
            self._default_capacity
            if capacity is None
            else _positive_int(capacity, "capacity")
        )
        if len(self._namespaces) >= self._max_namespaces:
            raise CapacityError("namespace count limit exceeded")
        reserved = self._reserved_entries + limit
        if reserved > self._max_reserved_entries:
            raise CapacityError("reserved entry limit exceeded")

        namespace = Namespace(ttl, limit, self._metrics)
        self._namespaces[name] = namespace
        self._reserved_entries = reserved
        return namespace

    def metrics(self) -> MetricsSnapshot:
        """Return cumulative metrics across all namespaces."""
        return self._metrics.snapshot()


class Namespace:
    """An isolated store handle obtained from ``Database.create_namespace``."""

    def __init__(self, ttl: float, capacity: int, database_metrics: _Metrics) -> None:
        self._default_ttl = ttl
        self._capacity = capacity
        self._entries: OrderedDict[Hashable, _Entry] = OrderedDict()
        self._metrics = _Metrics()
        self._database_metrics = database_metrics

    def _record_latency(self, started: float, *, read: bool) -> None:
        seconds = monotonic() - started
        self._metrics.record_latency(read=read, seconds=seconds)
        self._database_metrics.record_latency(read=read, seconds=seconds)

    def set(self, key: Hashable, value: object, *, ttl: float | None = None) -> None:
        """Write a value by reference and start a new expiration deadline."""
        started = monotonic()
        # Keep removed entries alive until the mutation and its metrics are complete.
        # A value's finalizer can otherwise reenter the namespace during cleanup.
        retired = []
        try:
            prior = self._entries.get(key)
            seconds = self._default_ttl if ttl is None else _positive_ttl(ttl, "ttl")
            if len(self._entries) == self._capacity and (
                prior is None or prior.deadline <= started
            ):
                # Check every deadline: LRU order is independent of expiry order.
                expired = [
                    stored_key
                    for stored_key, entry in self._entries.items()
                    if entry.deadline <= started
                ]
                for stored_key in expired:
                    retired.append(self._entries.pop(stored_key))

            deadline = started + seconds
            if deadline == started:
                deadline = nextafter(started, inf)
            self._entries[key] = _Entry(value, deadline)
            self._entries.move_to_end(key)
            if len(self._entries) > self._capacity:
                retired.append(self._entries.popitem(last=False))
                self._metrics.capacity_evictions += 1
                self._database_metrics.capacity_evictions += 1
        finally:
            self._record_latency(started, read=False)

    def get(self, key: Hashable) -> object:
        """Return a live value or raise ``KeyError``."""
        started = monotonic()
        try:
            entry = self._entries.get(key)
            if entry is None or entry.deadline <= started:
                if entry is not None:
                    del self._entries[key]
                self._metrics.cache_misses += 1
                self._database_metrics.cache_misses += 1
                raise KeyError(key)

            self._entries.move_to_end(key)
            self._metrics.cache_hits += 1
            self._database_metrics.cache_hits += 1
            return entry.value
        finally:
            self._record_latency(started, read=True)

    def delete(self, key: Hashable) -> bool:
        """Remove a binding, reporting whether the removed entry was live."""
        started = monotonic()
        try:
            entry = self._entries.pop(key, None)
            return entry is not None and entry.deadline > started
        finally:
            self._record_latency(started, read=False)

    def metrics(self) -> MetricsSnapshot:
        """Return cumulative metrics for this namespace."""
        return self._metrics.snapshot()
