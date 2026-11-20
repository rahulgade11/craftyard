"""Fixed-size metrics for the in-memory store."""

from bisect import bisect_left
from dataclasses import dataclass

_BOUNDARIES = (0.000001, 0.00001, 0.0001, 0.001, 0.002, 0.01, 0.1, 1.0)


@dataclass(frozen=True, slots=True)
class LatencyHistogram:
    """Disjoint bucket counts in seconds, including a final overflow bucket.

    Each boundary is inclusive for its bucket. The final bucket has no upper
    bound, so ``len(bucket_counts) == len(bucket_boundaries) + 1``.
    """

    bucket_boundaries: tuple[float, ...]
    bucket_counts: tuple[int, ...]

    @property
    def sample_count(self) -> int:
        return sum(self.bucket_counts)


@dataclass(frozen=True, slots=True)
class MetricsSnapshot:
    """Immutable cumulative counters and latency samples."""

    cache_hits: int
    cache_misses: int
    capacity_evictions: int
    read_latency: LatencyHistogram
    write_latency: LatencyHistogram


class _Metrics:
    def __init__(self) -> None:
        self.cache_hits = 0
        self.cache_misses = 0
        self.capacity_evictions = 0
        self.read_buckets = [0] * (len(_BOUNDARIES) + 1)
        self.write_buckets = [0] * (len(_BOUNDARIES) + 1)

    def record_latency(self, *, read: bool, seconds: float) -> None:
        buckets = self.read_buckets if read else self.write_buckets
        buckets[bisect_left(_BOUNDARIES, seconds)] += 1

    def snapshot(self) -> MetricsSnapshot:
        return MetricsSnapshot(
            self.cache_hits,
            self.cache_misses,
            self.capacity_evictions,
            LatencyHistogram(_BOUNDARIES, tuple(self.read_buckets)),
            LatencyHistogram(_BOUNDARIES, tuple(self.write_buckets)),
        )
