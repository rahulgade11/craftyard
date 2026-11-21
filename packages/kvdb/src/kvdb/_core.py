"""Namespace admission, entry expiration, eviction, and transactions."""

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


class TransactionError(RuntimeError):
    """The requested operation conflicts with transaction ownership."""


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
    # Retain the stored key as well as the value when a lookup removes an entry.
    key: Hashable
    value: object
    deadline: float


@dataclass(slots=True)
class _Transaction:
    """Retain the owning namespace's original map and a shallow working copy."""

    original: OrderedDict[Hashable, _Entry]
    entries: OrderedDict[Hashable, _Entry]
    capacity_evictions: int = 0


@dataclass(slots=True)
class _TransactionSlot:
    """Coordinate one transaction per database."""

    active: _Transaction | None = None
    starting: bool = False
    admitting: bool = False
    entry_operations: int = 0

    @property
    def busy(self) -> bool:
        """Report whether a transaction owns or is acquiring the slot."""
        return self.starting or self.active is not None

    def check_transition(self) -> None:
        """Reject lifecycle changes while an entry or name operation is in flight."""
        if self.entry_operations or self.admitting:
            raise TransactionError("cannot change transactions during a database operation")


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
        """Validate defaults and initialize independent database state."""
        self._default_ttl = _positive_ttl(default_ttl, "default_ttl")
        self._default_capacity = _positive_int(default_capacity, "default_capacity")
        self._max_namespaces = _positive_int(max_namespaces, "max_namespaces")
        self._max_reserved_entries = _positive_int(
            max_reserved_entries, "max_reserved_entries"
        )
        self._reserved_entries = 0
        self._namespaces: dict[str, Namespace] = {}
        self._metrics = _Metrics()
        self._transactions = _TransactionSlot()

    def create_namespace(
        self,
        name: str,
        *,
        default_ttl: float | None = None,
        capacity: int | None = None,
    ) -> "Namespace":
        """Reserve capacity and return a new namespace handle."""
        if self._transactions.busy:
            raise TransactionError("cannot create a namespace during a transaction")
        if self._transactions.admitting:
            raise TransactionError("cannot create a namespace during namespace admission")
        self._transactions.admitting = True
        try:
            return self._admit_namespace(name, default_ttl=default_ttl, capacity=capacity)
        finally:
            self._transactions.admitting = False

    def _admit_namespace(
        self, name: str, *, default_ttl: float | None, capacity: int | None
    ) -> "Namespace":
        """Validate and reserve a namespace while holding the admission guard."""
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

        namespace = Namespace(ttl, limit, self._metrics, self._transactions)
        self._namespaces[name] = namespace
        self._reserved_entries = reserved
        return namespace

    def metrics(self) -> MetricsSnapshot:
        """Return cumulative metrics across all namespaces."""
        return self._metrics.snapshot()


class Namespace:
    """An isolated store handle obtained from ``Database.create_namespace``."""

    def __init__(
        self,
        ttl: float,
        capacity: int,
        database_metrics: _Metrics,
        transactions: _TransactionSlot,
    ) -> None:
        """Initialize an empty namespace with shared transaction and metrics state."""
        self._default_ttl = ttl
        self._capacity = capacity
        self._entries: OrderedDict[Hashable, _Entry] = OrderedDict()
        self._metrics = _Metrics()
        self._database_metrics = database_metrics
        self._transactions = transactions
        self._entries_busy = False

    def begin(self) -> None:
        """Begin a transaction outside in-flight operations."""
        if self._transactions.busy:
            raise TransactionError("a transaction is already active")
        self._transactions.check_transition()
        # Copying may hash user keys. Keep callbacks from modifying this map.
        self._transactions.starting = True
        self._entries_busy = True
        try:
            self._transactions.active = _Transaction(self._entries, self._entries.copy())
        finally:
            self._entries_busy = False
            self._transactions.starting = False

    def commit(self) -> None:
        """Keep the pending bindings, deadlines, recency, and evictions."""
        self._finish_transaction(commit=True)

    def rollback(self) -> None:
        """Discard pending changes without changing the original deadlines."""
        self._finish_transaction(commit=False)

    def _owned_transaction(self) -> _Transaction | None:
        """Return the active transaction only if it belongs to this namespace."""
        transaction = self._transactions.active
        if transaction is not None and transaction.original is self._entries:
            return transaction
        return None

    def _finish_transaction(self, *, commit: bool) -> None:
        """Finalize the owning transaction before releasing either entry map."""
        self._transactions.check_transition()
        transaction = self._owned_transaction()
        if transaction is None:
            raise TransactionError("this namespace does not own an active transaction")
        if commit:
            self._entries = transaction.entries
            self._metrics.capacity_evictions += transaction.capacity_evictions
            self._database_metrics.capacity_evictions += transaction.capacity_evictions
        # Keep both maps alive until reentrant finalizers can see coherent state.
        self._transactions.active = None
        del transaction

    def _start_entry_operation(self, *, read: bool) -> float:
        """Guard the entry map and block transaction transitions on its database."""
        started = monotonic()
        if self._entries_busy:
            self._record_latency(started, read=read)
            raise TransactionError("cannot reenter an entry operation on this namespace")
        self._entries_busy = True
        self._transactions.entry_operations += 1
        return started

    def _end_entry_operation(self, started: float, *, read: bool) -> None:
        """Record latency and release guards before the caller drops retired entries."""
        try:
            self._record_latency(started, read=read)
        finally:
            self._transactions.entry_operations -= 1
            self._entries_busy = False

    def _record_latency(self, started: float, *, read: bool) -> None:
        seconds = monotonic() - started
        self._metrics.record_latency(read=read, seconds=seconds)
        self._database_metrics.record_latency(read=read, seconds=seconds)

    def set(self, key: Hashable, value: object, *, ttl: float | None = None) -> None:
        """Write a value by reference and start a new expiration deadline."""
        # Keep removed entries alive until the mutation and its metrics are complete.
        # Key and value finalizers can otherwise reenter during cleanup.
        retired = []
        started = self._start_entry_operation(read=False)
        try:
            transaction = self._owned_transaction()
            entries = self._entries if transaction is None else transaction.entries
            prior = entries.get(key)
            seconds = self._default_ttl if ttl is None else _positive_ttl(ttl, "ttl")
            if len(entries) == self._capacity and (
                prior is None or prior.deadline <= started
            ):
                # Check every deadline: LRU order is independent of expiry order.
                expired = [
                    stored_key
                    for stored_key, entry in entries.items()
                    if entry.deadline <= started
                ]
                for stored_key in expired:
                    retired.append(entries.pop(stored_key))
                if prior is not None and prior.deadline <= started:
                    prior = None

            deadline = started + seconds
            if deadline == started:
                deadline = nextafter(started, inf)
            stored_key = key if prior is None else prior.key
            if prior is not None:
                entries.move_to_end(key)
            entries[key] = _Entry(stored_key, value, deadline)
            if len(entries) > self._capacity:
                retired.append(entries.popitem(last=False))
                if transaction is None:
                    self._metrics.capacity_evictions += 1
                    self._database_metrics.capacity_evictions += 1
                else:
                    transaction.capacity_evictions += 1
        finally:
            self._end_entry_operation(started, read=False)

    def get(self, key: Hashable) -> object:
        """Return a live value or raise ``KeyError``."""
        started = self._start_entry_operation(read=True)
        try:
            transaction = self._owned_transaction()
            entries = self._entries if transaction is None else transaction.entries
            entry = entries.get(key)
            if entry is None or entry.deadline <= started:
                if entry is not None:
                    del entries[key]
                self._metrics.cache_misses += 1
                self._database_metrics.cache_misses += 1
                raise KeyError(key)

            entries.move_to_end(key)
            self._metrics.cache_hits += 1
            self._database_metrics.cache_hits += 1
            return entry.value
        finally:
            self._end_entry_operation(started, read=True)

    def delete(self, key: Hashable) -> bool:
        """Remove a binding, reporting whether the removed entry was live."""
        started = self._start_entry_operation(read=False)
        try:
            transaction = self._owned_transaction()
            entries = self._entries if transaction is None else transaction.entries
            entry = entries.pop(key, None)
            return entry is not None and entry.deadline > started
        finally:
            self._end_entry_operation(started, read=False)

    def metrics(self) -> MetricsSnapshot:
        """Return cumulative metrics for this namespace."""
        return self._metrics.snapshot()
