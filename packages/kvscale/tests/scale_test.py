"""Check the scale runner, exported reports, and offline dashboard."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from kvdb import Database, LatencyHistogram, MetricsSnapshot
from kvscale.dashboard import render
from kvscale.run import main
from kvscale.workload import Config, latency_delta, metrics_delta, run


class ScaleTest(unittest.TestCase):
    """Exercise public client entry points and metrics math."""

    def test_metrics_and_missing_samples(self):
        """Check rate, percentile, overflow, and empty-interval calculations."""
        empty = LatencyHistogram((0.001, 0.002), (0, 0, 0))
        before = MetricsSnapshot(0, 0, 0, empty, empty)
        reads = LatencyHistogram(empty.bucket_boundaries, (19, 1, 0))
        writes = LatencyHistogram(empty.bucket_boundaries, (0, 0, 2))
        after = MetricsSnapshot(15, 5, 2, reads, writes)
        self.assertEqual(latency_delta(empty, reads), {
            "p95_upper_ms": 1, "samples": 20, "overflow_samples": 0,
        })
        self.assertIsNone(latency_delta(empty, writes)["p95_upper_ms"])
        delta = metrics_delta(before, after, 2)
        self.assertEqual((delta["operations"], delta["ops_per_second"], delta["hit_rate"]), (22, 11, 0.75))
        self.assertEqual(delta["evictions"], 2)
        self.assertIsNone(metrics_delta(after, after, 1)["hit_rate"])
        self.assertIsNone(metrics_delta(after, after, 0)["ops_per_second"])

    def test_capacity_pressure_and_final_snapshots(self):
        """Match known eviction counts, namespace totals, and interval deltas."""
        config = Config(
            workload="capacity-pressure", namespaces=2, capacity=2, keys=4,
            operations=10, sample_every=4,
        )
        report = run(config, "known", clock=iter((4, 5, 7, 8)).__next__)
        self.assertEqual(report["status"], "complete")
        self.assertEqual([row["database"]["operations"] for row in report["intervals"]], [4, 4, 2])
        self.assertEqual([row["database"]["evictions"] for row in report["intervals"]], [0, 4, 2])
        self.assertTrue(all(row["database"]["hit_rate"] is None for row in report["intervals"]))
        self.assertEqual(report["totals"]["ops_per_second"], 2.5)
        self.assertEqual(report["final_metrics"]["database"]["capacity_evictions"], 6)
        for snapshot in report["final_metrics"]["namespaces"].values():
            self.assertEqual(snapshot["capacity_evictions"], 3)
            self.assertEqual(sum(snapshot["write_latency"]["bucket_counts"]), 5)

    def test_seed_repeats_workload_results(self):
        """Check deterministic operation mixes without depending on elapsed time."""
        for workload in ("read-heavy", "write-heavy"):
            config = Config(workload=workload)
            with self.subTest(workload=workload):
                a, b = run(config, "a"), run(config, "b")
                for metric in ("hits", "misses", "evictions", "operations"):
                    self.assertEqual(a["totals"][metric], b["totals"][metric])
                self.assertEqual(a["totals"]["operations"], config.operations)
                self.assertEqual(a["errors"], [])

    def test_poll_cost_counts_in_its_own_interval(self):
        """Include the final snapshot in both interval and total elapsed time."""
        now = 0
        original = Database.metrics

        def poll(db):
            """Model a ten-second database snapshot."""
            nonlocal now
            now += 10
            return original(db)

        def clock():
            """Return the current simulated time."""
            return now

        with patch.object(Database, "metrics", poll):
            report = run(Config(operations=2, sample_every=1), "polls", clock=clock)
        self.assertEqual([row["duration_seconds"] for row in report["intervals"]], [10, 10])
        self.assertEqual(report["elapsed_seconds"], 20)
        self.assertEqual(report["totals"]["ops_per_second"], 0.1)

    def test_unrepresentable_payload_leaves_no_artifacts(self):
        """Reject a payload larger than the platform can represent."""
        with tempfile.TemporaryDirectory() as temp, redirect_stderr(io.StringIO()):
            for size in (sys.maxsize, sys.maxsize + 2):
                with self.subTest(size=size):
                    output = Path(temp) / str(size)
                    flags = ["run", "--payload-size", str(size), "--output-dir", str(output)]
                    self.assertEqual(main(flags), 2)
                    self.assertFalse(output.exists())

    def test_partial_report_and_escaped_labels(self):
        """Mark a failed run, preserve sampled data, and escape report strings."""
        with patch("kvscale.workload._observe", side_effect=AssertionError("<test error>")):
            partial = run(Config(), "<test run>")
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["completed_operations"], 1)
        self.assertEqual(partial["intervals"][0]["errors"], 1)
        html = render([partial])
        for expected in ("partial", "&lt;test run&gt;", "&lt;test error&gt;", "No samples"):
            self.assertIn(expected, html)
        self.assertNotIn("<test error>", html)

    def test_cli_reports_and_compares_without_overwrite(self):
        """Generate two reports, overlay them, and reject invalid input."""
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            root = Path(temp)
            for name in ("first", "second"):
                self.assertEqual(main(["run", "--operations", "10", "--output-dir", str(root / name)]), 0)
            first, second = [root / name / "report.json" for name in ("first", "second")]
            output = root / "comparison.html"
            command = ["compare", str(first), str(second), "--output", str(output)]
            self.assertEqual(main(command), 0)
            html = output.read_text(encoding="utf-8")
            for path in (first, second):
                report = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn(report["run_id"], html)
                self.assertEqual(report["totals"]["operations"], 10)
            self.assertEqual(main(command), 2)
            self.assertEqual(main(["run", "--namespaces", "0", "--output-dir", str(root / "bad")]), 2)
            self.assertFalse((root / "bad").exists())

    def test_compare_rejects_incomplete_report(self):
        """Reject a recognized schema version with missing run data."""
        with tempfile.TemporaryDirectory() as temp, redirect_stderr(io.StringIO()):
            root = Path(temp)
            good = root / "good.json"
            report = run(Config(), "good")
            good.write_text(json.dumps(report), encoding="utf-8")
            corrupt = root / "corrupt.json"
            row = report["intervals"][0]
            variants = {
                "missing summary": {"schema_version": 1, "intervals": [], "totals": None},
                "missing samples": {**report, "intervals": [{"database": {}}]},
                "invalid hit rate": {**report, "intervals": [
                    {**row, "database": {**row["database"], "hit_rate": 2}},
                ]},
                "invalid time": {**report, "intervals": [{**row, "elapsed_seconds": -1}]},
            }
            for name, invalid in variants.items():
                with self.subTest(name=name):
                    output = root / f"{name}.html"
                    corrupt.write_text(json.dumps(invalid), encoding="utf-8")
                    self.assertEqual(main(["compare", str(good), str(corrupt), "--output", str(output)]), 2)
                    self.assertFalse(output.exists())

    def test_failed_compare_leaves_output_path_reusable(self):
        """Reject unencodable report content without reserving the output path."""
        with tempfile.TemporaryDirectory() as temp, redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            root = Path(temp)
            first, second, output = (root / name for name in ("one.json", "two.json", "compare.html"))
            report = run(Config(), "valid")
            first.write_text(json.dumps(report), encoding="utf-8")
            second.write_text(json.dumps({**report, "run_id": "\ud800"}), encoding="utf-8")
            flags = ["compare", str(first), str(second), "--output", str(output)]
            self.assertEqual(main(flags), 2)
            self.assertFalse(output.exists())
            second.write_text(json.dumps({**report, "run_id": "corrected"}), encoding="utf-8")
            self.assertEqual(main(flags), 0)


if __name__ == "__main__":
    unittest.main()
