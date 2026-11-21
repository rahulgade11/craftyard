"""Measure core and transaction latency with `bazelisk run //packages/kvdb:latency_benchmark`."""

import math
import platform
import subprocess
from time import perf_counter_ns

from kvdb import Database

CAPACITY = 1024
WARMUP = 2000
SAMPLES = 10_000
VALUE = b"value"


def hardware() -> str:
    cpu = platform.processor() or platform.machine()
    if platform.system() == "Darwin":
        result = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.brand_string"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            cpu = result.stdout.strip()
    return f"{cpu}; {platform.machine()}; {platform.system()} {platform.release()}"


def measure(operation, *, miss=False):
    samples = []
    for index in range(WARMUP + SAMPLES):
        started = perf_counter_ns()
        try:
            operation(index)
        except KeyError:
            if not miss:
                raise
            elapsed = perf_counter_ns() - started
        else:
            elapsed = perf_counter_ns() - started
            if miss:
                raise AssertionError("miss workload unexpectedly hit")
        if index >= WARMUP:
            samples.append(elapsed)
    samples.sort()
    return tuple(samples[math.ceil(p * SAMPLES) - 1] / 1_000_000 for p in (.50, .95, .99))


def benchmark(*, transaction: bool) -> bool:
    """Measure one mode; exclude setup, begin, and commit from call latency."""
    mode = "Transaction" if transaction else "Core"
    print(f"\n{mode} mode: {WARMUP:,} warmups and {SAMPLES:,} measured calls per workload")
    print(f"{'Workload':<24} {'p50 (ms)':>10} {'p95 (ms)':>10} {'p99 (ms)':>10} {'Target (ms)':>12}")

    met_targets = True
    for name, target in (
        ("hot hit", 1),
        ("miss", 1),
        ("overwrite", 2),
        ("insert at capacity", 2),
    ):
        ns = Database().create_namespace("benchmark")
        for key in range(CAPACITY):
            ns.set(key, VALUE)
        if transaction:
            ns.begin()
        if name == "hot hit":
            p50, p95, p99 = measure(lambda i: ns.get(i % CAPACITY))
        elif name == "miss":
            p50, p95, p99 = measure(lambda i: ns.get(CAPACITY + i), miss=True)
        elif name == "overwrite":
            p50, p95, p99 = measure(lambda i: ns.set(i % CAPACITY, VALUE))
        else:
            p50, p95, p99 = measure(lambda i: ns.set(CAPACITY + i, VALUE))
            if transaction and ns.metrics().capacity_evictions != 0:
                raise AssertionError("insert workload published pending evictions")
        if transaction:
            ns.commit()
        if name == "insert at capacity":
            if ns.metrics().capacity_evictions != WARMUP + SAMPLES:
                raise AssertionError("insert workload did not stay at capacity")
        met_targets &= p95 <= target
        print(f"{name:<24} {p50:10.6f} {p95:10.6f} {p99:10.6f} {target:12.3f}")
    print(f"Provisional p95 targets: {'met' if met_targets else 'not met'}")
    return met_targets


def main() -> int:
    """Report platform and latency for both modes."""
    print(f"Hardware: {hardware()}")
    print(f"Python: {platform.python_implementation()} {platform.python_version()}")
    core = benchmark(transaction=False)
    transaction = benchmark(transaction=True)
    return 0 if core and transaction else 1


if __name__ == "__main__":
    raise SystemExit(main())
