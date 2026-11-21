"""Verify benchmark configuration, reporting, and timing deterministically."""

import contextlib
import io
import subprocess
import unittest
from unittest.mock import Mock, patch

from benchmarks import latency, latency_report
from benchmarks.latency import BenchmarkConfig, main, measure, parse_config


class LatencyBenchmarkTest(unittest.TestCase):
    """Test benchmark behavior without relying on wall-clock latency."""

    def test_default_and_custom_config(self):
        """Keep the baseline settings and accept explicit overrides."""
        self.assertEqual(parse_config([]), BenchmarkConfig(1024, 2000, 10000, 1, 2))
        config = parse_config([
            "--capacity", "3", "--warmups", "0", "--samples", "4",
            "--read-target-ms", "0.125", "--write-target-ms", "5",
        ])
        self.assertEqual(config, BenchmarkConfig(3, 0, 4, 0.125, 5))

    def test_invalid_options_do_not_start_a_benchmark(self):
        """Reject invalid configuration before timing or writing a report."""
        options = (
            ("--capacity", "0"), ("--capacity", "1.5"), ("--warmups", "-1"),
            ("--samples", "0"), ("--read-target-ms", "nan"),
            ("--write-target-ms", "inf"), ("--write-target-ms", "-1"),
        )
        with (
            patch.object(latency, "benchmark") as benchmark,
            patch.object(latency_report, "report_metadata") as report,
        ):
            for flag, value in options:
                with self.subTest(flag=flag, value=value), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        main([flag, value])
                    self.assertEqual(error.exception.code, 2)
            benchmark.assert_not_called()
            report.assert_not_called()

    def test_measure_excludes_warmups(self):
        """Use measured calls only and select nearest-rank percentiles."""
        operation = Mock()
        ticks = [0, 50_000_000, 0, 3_000_000, 0, 1_000_000, 0, 2_000_000]
        with patch.object(latency, "perf_counter_ns", side_effect=ticks):
            self.assertEqual(measure(operation, BenchmarkConfig(warmups=1, samples=3)), (2, 3, 3))
        self.assertEqual([call.args[0] for call in operation.call_args_list], [0, 1, 2, 3])

    def test_probe_is_best_effort(self):
        """Fall back for missing, failed, blank, or timed-out CPU probes."""
        with (
            patch.object(latency_report.platform, "processor", return_value=""),
            patch.object(latency_report.platform, "machine", return_value="arm64"),
            patch.object(latency_report.platform, "system", return_value="Darwin"),
            patch.object(latency_report.platform, "release", return_value="test"),
            patch.object(latency_report.subprocess, "run") as probe,
        ):
            for failure in (FileNotFoundError(), subprocess.TimeoutExpired("sysctl", 1)):
                probe.side_effect = failure
                self.assertEqual(latency_report.hardware(), "arm64; arm64; Darwin test")
            probe.side_effect = None
            for code, output in ((1, "ignored"), (0, " \n"), (0, "Test CPU\n")):
                with self.subTest(code=code, output=output):
                    probe.return_value = subprocess.CompletedProcess([], code, stdout=output)
                    cpu = "Test CPU" if output == "Test CPU\n" else "arm64"
                    self.assertEqual(latency_report.hardware(), f"{cpu}; arm64; Darwin test")

    def test_reporting_and_exit_status(self):
        """Report both modes and return 1 only when a target is missed."""
        args = ["--capacity", "3", "--warmups", "0", "--samples", "2"]
        for p95, expected in ((1.0, 0), (1.5, 1)):
            with (
                self.subTest(p95=p95),
                patch.object(latency, "measure") as measure_workload,
                patch.object(latency.logging, "basicConfig"),
                patch.object(latency_report, "hardware", return_value="test host"),
                self.assertLogs(latency_report.logger, level="INFO") as log,
            ):
                def sample(operation, config, *, miss=False):
                    """Drive the real workload so its eviction checks still run."""
                    for index in range(config.warmups + config.samples):
                        if miss:
                            with self.assertRaises(KeyError):
                                operation(index)
                        else:
                            operation(index)
                    return 0.25, p95, 2.0

                measure_workload.side_effect = sample
                self.assertEqual(main(args), expected)
                self.assertEqual(measure_workload.call_count, 8)
            output = "\n".join(log.output)
            for label in ("test host", "Python:", "custom (not baseline); capacity 3",
                          "Core mode:", "Transaction mode:", "p50 (ms)", "p95 (ms)", "p99 (ms)"):
                self.assertIn(label, output)
            for label in ("hot hit", "miss", "overwrite", "insert at capacity"):
                self.assertEqual(sum(label in row for row in log.output), 2)
            self.assertEqual(output.count("Provisional p95 targets: not met"), 2 * expected)


if __name__ == "__main__":
    unittest.main()
