# Namespaced in-memory key-value database

Status · Draft for review

## Problem

Application developers need an embeddable store for application data. Each user needs a namespace where they can read and modify their own entries. Entries need expiration and bounded capacity. Developers also need to group changes, read pending writes, and commit or roll back the group. This project exercises the Factory Droid workflow from spec through independent validation.

## Scope and decisions for review

The database is a single-process Python 3.11+ library using the standard library. Each instance starts empty with independent state and supports one active transaction at a time. Transactions are scoped to one namespace. Persistence and networking are out of scope.

| Proposed setting | Default |
| --- | --- |
| Namespace TTL | 300 seconds |
| Namespace capacity | 1,024 live entries |
| Eviction policy | Least recently used (LRU) |
| Namespace count limit | 64 per database |
| Total reserved capacity | 65,536 entries per database |

Namespace and database defaults are configurable when constructing the database. A new namespace can override its TTL and capacity. LRU is the only eviction policy in this release. Opening a namespace reserves its configured entry capacity against the database-wide budget. Creation fails if either the namespace count or the reservation budget would be exceeded, and failed creation consumes no capacity. An empty namespace still holds its reservation.

Entry counts provide a deterministic memory-admission budget. Python objects can vary widely in size, so this budget does not guarantee a process memory ceiling. The host application controls its process memory limit and handles allocation failures. A hard byte-based limit would require agreement on object sizing, shared references, and transaction overhead.

## Proposed public API

| API | Contract |
| --- | --- |
| `Database(*, default_ttl=300, default_capacity=1024, max_namespaces=64, max_reserved_entries=65536)` | Create an empty database with the given defaults and admission limits. |
| `db.create_namespace(name, *, default_ttl=None, capacity=None) -> Namespace` | Create a namespace and return its handle. Omitted overrides inherit database defaults. Raise `NamespaceExistsError` on a duplicate name or `CapacityError` when an admission limit would be exceeded. |
| `ns.set(key, value, *, ttl=None) -> None` | Insert or replace an entry and set a new expiration. Omitted TTL inherits the namespace default. |
| `ns.get(key) -> object` | Return the stored value or raise `KeyError` for an absent or expired key. |
| `ns.delete(key) -> bool` | Return `True` if a live entry was removed and `False` otherwise. |
| `ns.begin() -> None` | Begin a transaction in this namespace. Raise `TransactionError` if any transaction is active on the database. |
| `ns.commit() -> None` | Apply the namespace's pending changes and end the transaction. Raise `TransactionError` if this namespace does not own an active transaction. |
| `ns.rollback() -> None` | Discard the namespace's pending changes and end the transaction. Raise `TransactionError` if this namespace does not own an active transaction. |
| `db.metrics() -> MetricsSnapshot` | Return cumulative metrics for the database in an immutable snapshot. |
| `ns.metrics() -> MetricsSnapshot` | Return cumulative metrics for this namespace in the same format. |

The host application authorizes users and gives each user access to their assigned namespace handle. A handle can operate only on its namespace. Equal keys in separate namespaces are independent. Namespace names are nonempty strings. Namespace creation during an active transaction raises `TransactionError`.

Keys may be any hashable Python objects with stable hash and equality while stored. Python's usual hash and equality rules apply. Unhashable keys raise `TypeError` before any change. Values may be any Python objects, including `None` and mutable objects. The library stores and returns references. Transactions cover entry bindings and metadata. Callers who need to roll back changes to a mutable object must store a replacement through `set`, since direct mutations to the object are visible through its existing references.

TTL is a positive finite duration in seconds measured against a monotonic clock. A write starts the TTL at the time of `set` and replaces any previous deadline. Reads never extend TTL. An entry is expired at or after its deadline and is treated as missing. Namespace capacity and database count limits are positive integers. Invalid settings or durations raise `ValueError` and leave state unchanged.

**Lazy expiration.** Cleanup runs during library operations. The library uses no background timer or sweeper. An expired entry may remain in memory until an operation cleans it up. For an expired key, `get` raises `KeyError` and `delete` returns `False`, whether or not the call also removes the stored entry.

A successful read or write marks the entry most recently used. When inserting a key into a namespace whose stored entries already fill its capacity, first reclaim expired entries in that namespace. If the namespace still has no room, evict its least recently used live entry. Replacing a live key at capacity requires no eviction. Operation order breaks recency ties.

## Transaction behavior

Operations on the transaction's namespace see its pending writes, deletes, TTLs, and eviction decisions. Other namespace handles continue to operate independently and their changes survive a rollback. A second begin or a transaction command issued on the wrong handle leaves the active transaction intact.

Commit applies the transaction's current entries, expiration deadlines, and recency together. Rollback restores the original bindings and recency, subject to their original deadlines. Time continues to pass during a transaction. An original entry that naturally expires during the transaction remains expired after rollback, and commit never restarts a pending entry's TTL.

## Nonfunctional requirements

- **Availability.** Within a healthy host process, expiration, eviction, capacity rejection, and malformed requests must leave the library usable. A single in-memory process loses service and data on termination. Service-level high availability requires a future redundant architecture and an agreed availability target.
- **Latency.** Provisional targets are p95 of at most 1 ms for reads and 2 ms for writes on the review machine, including metrics overhead, at the default namespace capacity. Measure hot hits, misses, overwrites, and inserts at capacity in a warmed process. Use 10,000 measured calls per workload with integer keys and small byte values. Report hardware, Python version, and p50, p95, and p99 by workload. Report transaction-mode results separately.
- **Metrics.** Expose cumulative per-database eviction counts and read/write latency histograms through `metrics()`. Reads are `get` calls. Writes are `set` and `delete` calls. Record one duration per completed call, including misses, errors, and calls within transactions. Count capacity evictions when they take effect, immediately outside a transaction and on commit inside one. Expirations and rolled-back evictions do not increment the counter. Histogram buckets have bounded storage and use a monotonic clock.
- **Dashboard data.** Both snapshot APIs expose named counters for cache hits, cache misses, and capacity evictions, plus read/write latency histograms with fixed bucket boundaries in seconds and sample counts. A `get` that returns a value, including `None`, counts as a hit. An absent or expired entry counts as a miss. Invalid requests count toward latency only. Reads inside a transaction count immediately against the namespace they access. Consumers can poll snapshots and calculate hit rate for an interval as the increase in hits divided by the increase in hits plus misses. An interval without hits or misses has no hit-rate sample. Counters start at zero for each database instance. The host application handles exporting metrics and rendering dashboards.

## Acceptance criteria and verification

| ID | Observable pass condition | Verification |
| --- | --- | --- |
| KV-01 | Insert, overwrite, read and delete values through a namespace handle. Store `None` distinctly from a miss, round-trip heterogeneous keys and values, and reject unhashable keys without altering entries. | Public API unit tests |
| NS-01 | Two namespaces can store different values for the same key. Editing or deleting through one handle leaves the other namespace intact. Independent databases start empty. | Public API unit tests |
| NS-02 | Reject duplicate names and reject a new namespace at either configured limit. Rejection leaves existing namespaces accessible and consumes no reservation. | Small-limit public API unit tests, test each limit independently |
| TTL-01 | Default and explicit TTL expire exactly at their deadlines. At the deadline, `get` raises `KeyError` and `delete` returns `False`. Reads do not extend TTL, overwrites reset it, and invalid TTL leaves the prior entry intact. | Public API unit tests with a controllable monotonic clock. Review the implementation for operation-triggered cleanup and the absence of a background sweeper. |
| EV-01 | Fill a namespace, advance the clock past one entry's deadline, then insert without accessing the expired key first. The insert succeeds, every unexpired entry survives, and the eviction counter stays the same. In a separate full namespace, an access changes the victim and an overwrite causes no eviction. Entries in a second namespace survive. | Small-capacity public API unit tests |
| TX-01 | Pending updates, insertions, and deletions are visible through the transaction handle. Rollback restores original values and absence, and commit retains all three changes. An unrelated namespace keeps its independent writes. | Fresh-session scenario below |
| TX-02 | Nested begin, commit or rollback without an active transaction, and commands on the wrong namespace raise `TransactionError`. The original transaction remains usable after an ordering error. A new transaction can begin after commit or rollback. | Transaction API unit tests |
| TX-03 | Pending TTL and eviction affect transactional reads. Rollback restores prior eviction victims and their recency, subject to original expiration. Commit keeps any eviction and preserves each write's original deadline. | Small-capacity transaction API tests with a controllable clock |
| NF-01 | Reads and writes in existing namespaces still work after invalid input, namespace admission rejection, and transaction ordering errors. | Recovery assertions in public API tests |
| NF-02 | Measure the defined workloads and compare results with the proposed p95 targets. | Repeatable local benchmark, report each workload separately |
| NF-03 | Metrics report one read/write sample per matching call. A capacity eviction increments the counter once on effect. Expiry, misses, and rolled-back evictions add no evictions. | Public metrics API assertions with a controllable clock |
| NF-04 | Take two snapshots around a sequence of reads with a stored `None`, an absent key, an expired key, and an invalid key. Confirm one hit and two misses, a hit rate of 1/3, and four read latency samples. Verify namespace isolation, database totals, and snapshot immutability. Repeat with transactional reads and verify their counts survive rollback. | Public metrics API tests and a polling example in fresh-session validation |

The planned core ticket covers KV-01, NS-01–02, TTL-01, EV-01, and the core cases of NF-01–04. Proposed command: `python3 -m unittest discover -s tests -p 'test_core.py' -v`. The transaction ticket depends on the merged core API and covers TX-01–03 and the transaction cases of NF-01–04. Proposed command: `python3 -m unittest discover -s tests -v`. Proposed benchmark command: `python3 benchmarks/latency.py`.

### Independent integrated validation

After both PRs land, start a fresh Droid session. Create namespaces A and B. In A, seed `update=old`, `delete=original`, and `untouched=stable`. Verify that `insert` is missing. In B, seed `update=other`. Begin a transaction in A, update `update` to `new`, set `insert` to `added`, and delete `delete`. Update B's `update` key to `independent` during the transaction. Assert the following state through the public API.

| Stage | A/update | A/insert | A/delete | A/untouched | B/update |
| --- | --- | --- | --- | --- | --- |
| Inside the first transaction | new | added | missing | stable | independent |
| After rollback | old | missing | original | stable | independent |
| Inside the second transaction after repeating A's changes | new | added | missing | stable | independent |
| After commit | new | added | missing | stable | independent |

Exercise namespace admission, TTL boundaries, LRU, and metrics with the acceptance checks above. Run the full suite and benchmark. Capture any failing criterion and reproduction steps, create follow-up work, and rerun validation after the fix lands.

## Future requirements

- Authenticate clients to establish their identity.
- Authorize namespace and transaction operations based on the authenticated client's permissions.
- Support concurrent clients with defined transaction ownership, isolation, and conflict behavior.
- Support nested transactions with defined inner commit and rollback semantics.
- Define service-level availability and recovery targets for deployments that require service to continue through host or process failure.
