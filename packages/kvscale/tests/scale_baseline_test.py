"""Protect the documented scale workloads and compare command end to end."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

# Golden workload counts, not timings. Intentional workload changes must review these.
RUNS = (
    ("smoke", ("--preset", "smoke"), (200, 58, 95, 15, 5)),
    ("medium", (
        "--workload", "write-heavy", "--namespaces", "8", "--capacity", "256",
        "--keys", "512", "--payload-size", "128", "--operations", "20000",
        "--sample-every", "1000", "--seed", "42",
    ), (20_000, 1822, 2211, 6560, 20)),
    ("large", (
        "--workload", "capacity-pressure", "--namespaces", "16", "--capacity", "512",
        "--keys", "2048", "--payload-size", "256", "--operations", "100000",
        "--sample-every", "5000", "--seed", "42",
    ), (100_000, 0, 0, 91_808, 20)),
)
COUNTERS = (("hits", "cache_hits"), ("misses", "cache_misses"), ("evictions", "capacity_evictions"))
CHARTS = (
    "Throughput (ops/s)", "Cache hit rate (%)", "Cache hits", "Cache misses",
    "Capacity evictions", "Read p95 upper bound (ms)", "Write p95 upper bound (ms)", "Errors",
)


class ScaleBaselineTest(unittest.TestCase):
    """Verify real CLI artifacts without using wall-clock pass thresholds."""

    executable: Path

    def _cli(self, directory: Path, *args: str) -> subprocess.CompletedProcess:
        """Run the declared Bazel binary from an empty writable directory."""
        result = subprocess.run(
            [str(self.executable), *args], cwd=directory,
            capture_output=True, text=True, timeout=20, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def _check_report(self, report: dict, expected: tuple[int, ...]) -> None:
        """Check golden counts and reconcile interval and snapshot totals."""
        operations, hits, misses, evictions, interval_count = expected
        totals = report["totals"]
        rows = report["intervals"]
        final = report["final_metrics"]
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["completed_operations"], operations)
        self.assertEqual(len(rows), interval_count)
        self.assertEqual(sum(row["database"]["operations"] for row in rows), operations)
        self.assertEqual(
            tuple(totals[key] for key in ("operations", "hits", "misses", "evictions")),
            (operations, hits, misses, evictions),
        )
        self.assertEqual(totals["read_latency"]["samples"], hits + misses)
        self.assertEqual(totals["write_latency"]["samples"], operations - hits - misses)
        for metric, snapshot in COUNTERS:
            self.assertEqual(totals[metric], sum(row["database"][metric] for row in rows))
            self.assertEqual(totals[metric], final["database"][snapshot])
            self.assertEqual(totals[metric], sum(ns[snapshot] for ns in final["namespaces"].values()))
        for row in (*[item["database"] for item in rows], totals):
            reads = row["hits"] + row["misses"]
            self.assertEqual(row["hit_rate"], row["hits"] / reads if reads else None)

    def test_documented_workloads_and_dashboard(self):
        """Run all three documented sizes and verify the offline comparison."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reports = {}
            for name, flags, counts in RUNS:
                with self.subTest(workload=name):
                    self._cli(root, "run", *flags, "--output-dir", str(root / name))
                    path = root / name / "report.json"
                    report = json.loads(path.read_text(encoding="utf-8"))
                    self._check_report(report, counts)
                    html = path.with_name("dashboard.html").read_text(encoding="utf-8")
                    self.assertIn(report["run_id"], html)
                    reports[name] = report
            self.assertEqual(len(reports), 3)
            comparison = root / "comparison.html"
            self._cli(
                root, "compare", str(root / "medium" / "report.json"),
                str(root / "large" / "report.json"), "--output", str(comparison),
            )
            html = comparison.read_text(encoding="utf-8")
            for name in ("medium", "large"):
                self.assertIn(reports[name]["run_id"], html)
            for title in CHARTS:
                self.assertIn(f'aria-label="{title}"', html)
            self.assertIn("No data", html)  # write-only run has no hit-rate sample
            self.assertNotRegex(html, r"(?i)<(?:script|link)\b|(?:src|href)\s*=\s*['\"]https?://")


if __name__ == "__main__":
    ScaleBaselineTest.executable = Path(sys.argv.pop(1)).resolve()
    unittest.main()
