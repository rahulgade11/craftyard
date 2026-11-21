"""Drive seeded public-API workloads and collect interval snapshots."""

from dataclasses import asdict, dataclass
import platform
from random import Random
from sys import maxsize
from time import perf_counter

from kvdb import Database, LatencyHistogram, MetricsSnapshot

WORKLOADS = ("read-heavy", "write-heavy", "capacity-pressure")
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Config:
    """Describe one repeatable workload and its sampling frequency."""

    workload: str = "read-heavy"
    namespaces: int = 2
    capacity: int = 8
    keys: int = 16
    payload_size: int = 32
    operations: int = 200
    seed: int = 42
    sample_every: int = 40

    def validate(self) -> None:
        """Reject invalid dimensions and workloads that cannot create pressure."""
        if self.workload not in WORKLOADS:
            raise ValueError(f"unknown workload: {self.workload}")
        for name in ("namespaces", "capacity", "keys", "payload_size", "operations", "sample_every"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name.replace('_', '-')} must be a positive integer")
        if self.payload_size > maxsize:
            raise ValueError("payload-size exceeds the platform limit")
        if type(self.seed) is not int:
            raise ValueError("seed must be an integer")
        if self.workload == "capacity-pressure" and self.keys <= self.capacity:
            raise ValueError("capacity-pressure requires more keys than capacity")


def latency_delta(before: LatencyHistogram, after: LatencyHistogram) -> dict:
    """Summarize disjoint bucket deltas; p95 is an upper bound, not a sample."""
    counts = [end - start for start, end in zip(before.bucket_counts, after.bucket_counts, strict=True)]
    samples = sum(counts)
    rank = (samples * 95 + 99) // 100
    upper = None
    if rank:
        for bound, count in zip(after.bucket_boundaries, counts):
            rank -= count
            if rank <= 0:
                upper = bound * 1000
                break
    return {"samples": samples, "p95_upper_ms": upper, "overflow_samples": counts[-1]}


def metrics_delta(before: MetricsSnapshot, after: MetricsSnapshot, seconds: float) -> dict:
    """Calculate interval metrics without interpreting an empty hit rate as zero."""
    hits = after.cache_hits - before.cache_hits
    misses = after.cache_misses - before.cache_misses
    read = latency_delta(before.read_latency, after.read_latency)
    write = latency_delta(before.write_latency, after.write_latency)
    operations = read["samples"] + write["samples"]
    return {
        "operations": operations,
        "ops_per_second": operations / seconds if seconds > 0 else None,
        "hits": hits,
        "misses": misses,
        "evictions": after.capacity_evictions - before.capacity_evictions,
        "hit_rate": hits / (hits + misses) if hits + misses else None,
        "read_latency": read,
        "write_latency": write,
    }


def _operation(rng: Random, config: Config, step: int) -> tuple[int, int, bool]:
    """Choose namespace, key, and write intent from the seeded workload."""
    if config.workload == "capacity-pressure":
        return step % config.namespaces, step // config.namespaces % config.keys, True
    read_share = 80 if config.workload == "read-heavy" else 20
    return rng.randrange(config.namespaces), rng.randrange(config.keys), rng.randrange(100) >= read_share


def _observe(namespace, expected: dict, key: int, payload: bytes | None, capacity: int) -> int:
    """Check reads against a shadow map and return the expected write evictions."""
    if payload is not None:
        namespace.set(key, payload)
        expected.pop(key, None)
        expected[key] = payload
        if len(expected) > capacity:
            del expected[next(iter(expected))]
            return 1
        return 0
    try:
        actual = namespace.get(key)
    except KeyError:
        if key in expected:
            raise AssertionError("unexpected cache miss") from None
    else:
        if key not in expected or actual != expected[key]:
            raise AssertionError("read did not match expected key and payload")
        expected[key] = expected.pop(key)
    return 0


def run(config: Config, run_id: str, *, clock=perf_counter) -> dict:
    """Run one workload and return a complete or explicitly partial report."""
    config.validate()
    names = [f"ns-{index + 1}" for index in range(config.namespaces)]
    db = Database(
        default_capacity=config.capacity,
        default_ttl=86400,
        max_namespaces=config.namespaces,
        max_reserved_entries=config.namespaces * config.capacity,
    )
    handles = [db.create_namespace(name) for name in names]
    shadow = [{} for _ in names]
    expected_evictions = [0 for _ in names]
    rng = Random(config.seed)
    try:
        padding = bytes(config.payload_size - 1)
    except (OverflowError, MemoryError) as error:
        raise ValueError("payload-size cannot be allocated") from error
    initial = previous = [db.metrics(), *(handle.metrics() for handle in handles)]
    intervals = []
    errors = []
    started = last_poll = clock()
    completed = 0
    for step in range(config.operations):
        index, key, write = _operation(rng, config, step)
        payload = bytes((step % 251,)) + padding if write else None
        try:
            expected_evictions[index] += _observe(handles[index], shadow[index], key, payload, config.capacity)
        except Exception as error:
            errors.append(f"operation {step + 1}: {type(error).__name__}: {error}")
        completed = step + 1
        if completed % config.sample_every == 0 or completed == config.operations or errors:
            current = [db.metrics(), *(handle.metrics() for handle in handles)]
            for name, snapshot, expected in zip(names, current[1:], expected_evictions, strict=True):
                if snapshot.capacity_evictions != expected and not errors:
                    errors.append(f"{name}: expected {expected} capacity evictions, got {snapshot.capacity_evictions}")
            now = clock()
            deltas = [
                metrics_delta(before, after, now - last_poll)
                for before, after in zip(previous, current, strict=True)
            ]
            intervals.append({
                "elapsed_seconds": now - started,
                "completed_operations": completed,
                "duration_seconds": now - last_poll,
                "errors": len(errors),
                "database": deltas[0],
                "namespaces": dict(zip(names, deltas[1:], strict=True)),
            })
            previous, last_poll = current, now
        if errors:
            break
    elapsed = last_poll - started
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "status": "partial" if errors else "complete",
        "config": asdict(config),
        "host": {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version()},
        "elapsed_seconds": elapsed,
        "completed_operations": completed,
        "errors": errors,
        "totals": metrics_delta(initial[0], previous[0], elapsed),
        "intervals": intervals,
        "final_metrics": {
            "database": asdict(previous[0]),
            "namespaces": {name: asdict(snapshot) for name, snapshot in zip(names, previous[1:], strict=True)},
        },
    }
