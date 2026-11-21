"""Measure core and transaction latency with `bazelisk run //packages/kvdb:latency_benchmark`."""

import argparse
import logging
import math
import sys
from dataclasses import dataclass
from time import perf_counter_ns

from kvdb import Database
if __package__:
    from . import latency_report
else:
    import latency_report

VALUE = b"value"


@dataclass(frozen=True)
class BenchmarkConfig:
    """Hold the workload settings and provisional p95 thresholds."""

    capacity: int = 1024
    warmups: int = 2000
    samples: int = 10_000
    read_target_ms: float = 1.0
    write_target_ms: float = 2.0


def parse_config(argv: list[str] | None = None) -> BenchmarkConfig:
    """Parse benchmark options and reject invalid values before timing."""
    defaults = BenchmarkConfig()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capacity", type=int, default=defaults.capacity)
    parser.add_argument("--warmups", type=int, default=defaults.warmups)
    parser.add_argument("--samples", type=int, default=defaults.samples)
    parser.add_argument("--read-target-ms", type=float, default=defaults.read_target_ms)
    parser.add_argument("--write-target-ms", type=float, default=defaults.write_target_ms)
    config = BenchmarkConfig(**vars(parser.parse_args(argv)))
    if config.capacity <= 0 or config.samples <= 0:
        parser.error("--capacity and --samples must be positive")
    if config.warmups < 0:
        parser.error("--warmups must be non-negative")
    targets = (config.read_target_ms, config.write_target_ms)
    if not all(math.isfinite(target) and target > 0 for target in targets):
        parser.error("latency targets must be positive finite numbers")
    return config


def measure(operation, config: BenchmarkConfig, *, miss=False):
    """Measure warmed calls and return nearest-rank percentiles in milliseconds."""
    samples = []
    for index in range(config.warmups + config.samples):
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
        if index >= config.warmups:
            samples.append(elapsed)
    samples.sort()
    return tuple(
        samples[math.ceil(p * config.samples) - 1] / 1_000_000
        for p in (0.50, 0.95, 0.99)
    )


def benchmark(config: BenchmarkConfig, *, transaction: bool) -> bool:
    """Measure one mode; exclude setup, begin, and commit from call latency."""
    mode = "Transaction" if transaction else "Core"
    capacity = config.capacity
    latency_report.report_mode(mode, config.warmups, config.samples)

    met_targets = True
    for name, target in (
        ("hot hit", config.read_target_ms),
        ("miss", config.read_target_ms),
        ("overwrite", config.write_target_ms),
        ("insert at capacity", config.write_target_ms),
    ):
        ns = Database(
            default_capacity=capacity, max_reserved_entries=capacity
        ).create_namespace("benchmark")
        for key in range(capacity):
            ns.set(key, VALUE)
        if transaction:
            ns.begin()
        if name == "hot hit":
            percentiles = measure(lambda i: ns.get(i % capacity), config)
        elif name == "miss":
            percentiles = measure(lambda i: ns.get(capacity + i), config, miss=True)
        elif name == "overwrite":
            percentiles = measure(lambda i: ns.set(i % capacity, VALUE), config)
        else:
            percentiles = measure(lambda i: ns.set(capacity + i, VALUE), config)
            if transaction and ns.metrics().capacity_evictions != 0:
                raise AssertionError("insert workload published pending evictions")
        if transaction:
            ns.commit()
        if name == "insert at capacity":
            if ns.metrics().capacity_evictions != config.warmups + config.samples:
                raise AssertionError("insert workload did not stay at capacity")
        met_targets &= percentiles[1] <= target
        latency_report.report_result(name, *percentiles, target)
    latency_report.report_targets(met_targets)
    return met_targets


def main(argv: list[str] | None = None) -> int:
    """Run both modes and return a failure status if either misses its target."""
    config = parse_config(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    latency_report.report_metadata(config.capacity, baseline=config == BenchmarkConfig())
    core = benchmark(config, transaction=False)
    transaction = benchmark(config, transaction=True)
    return 0 if core and transaction else 1


if __name__ == "__main__":
    raise SystemExit(main())
