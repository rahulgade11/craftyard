"""Verify build dashboard statistics and Actions ingestion without network access."""

import csv
from datetime import date
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from build_duration_dashboard import (
    STEP, TIMED_STEP, Observation, api_pages, boundaries, chart_cell, collect,
    invocation_time, require_private, summarize, utc, write_artifacts,
)


def observation(day, seconds, outcome="success", invocation=None):
    """Build one fixture row with a UTC completion timestamp."""
    return Observation(utc(f"{day}T12:00:00Z"), 13, 2, "abc", "ubuntu", outcome, seconds, invocation)


class DashboardStatisticsTest(unittest.TestCase):
    """Test completed calendar windows, sparse data and comparison math."""

    def test_calendar_boundaries_and_leap_day(self):
        """Exclude in-progress periods across leap day and the ISO week-year."""
        self.assertEqual(boundaries(date(2024, 3, 1), "Day", 3),
                         [date(2024, 3, 1), date(2024, 2, 29), date(2024, 2, 28)])
        self.assertEqual(boundaries(date(2021, 1, 3), "ISO week", 3),
                         [date(2020, 12, 28), date(2020, 12, 21), date(2020, 12, 14)])
        self.assertEqual(boundaries(date(2024, 1, 4), "Month", 3),
                         [date(2024, 1, 1), date(2023, 12, 1), date(2023, 11, 1)])

    def test_percentiles_are_calculated_per_observation(self):
        """Check distinct percentile ranks and exclude failures and later periods."""
        rows = [observation("2024-02-29", i, invocation=i / 2) for i in range(1, 101)]
        rows += [observation("2024-02-29", 1000, "failure"), observation("2024-03-01", 999)]
        starts, ends = date(2024, 2, 1), date(2024, 3, 1)
        self.assertEqual(summarize(rows, starts, ends), (100, 1, (90, 95, 99)))
        self.assertEqual(summarize(rows, starts, ends, exact=True), (100, 1, (45, 47.5, 49.5)))
        self.assertEqual(summarize(rows[:4] + rows[-2:], starts, ends), (4, 1, ()))
        self.assertEqual(summarize(rows[-2:], starts, ends), (0, 1, ()))
        self.assertEqual(summarize([], starts, ends), (0, 0, ()))

    def test_deltas_and_undefined_percentages(self):
        """Keep seconds deltas at zero baseline and omit undefined percent changes."""
        self.assertIn("+2.00 s, +25.0%", chart_cell(10, 8))
        self.assertIn("-2.00 s, -25.0%", chart_cell(6, 8))
        self.assertIn("+2.00 s", chart_cell(2, 0))
        self.assertNotIn("%", chart_cell(2, 0))
        self.assertIn("No prior percentile", chart_cell(2, None))

    def test_render_and_csv_use_same_source(self):
        """Generate both private artifacts with distinct timing series and escaped text."""
        when = utc("2024-03-03T10:00:00Z")
        rows = [observation("2024-03-02", 10, invocation=8)] * 5
        rows += [observation("2024-03-01", 8, invocation=0)] * 5
        rows.append(observation("2024-02-29", 11))
        rows.append(Observation(when, 99, 1, "<text>", "ubuntu & linux", "failure", 9))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_artifacts(root, rows, when, "owner/repo")
            html = (root / "index.html").read_text(encoding="utf-8")
            self.assertIn("+2.00 s, +25.0%", html)
            self.assertIn("+8.00 s</small>", html)
            self.assertIn("No measured builds", html)
            self.assertIn("Insufficient data (1/5)", html)
            self.assertIn("&lt;text&gt;", html)
            self.assertIn("ubuntu &amp; linux", html)
            self.assertIn("/actions/runs/99/attempts/1", html)
            self.assertIn("Workflow head SHA", html)
            with (root / "observations.csv").open(encoding="utf-8") as input_file:
                exported = list(csv.DictReader(input_file))
            self.assertEqual((exported[-1]["outcome"], exported[-1]["seconds"]), ("failure", "9"))
            self.assertEqual(exported[-1]["invocation_seconds"], "")
            self.assertEqual(exported[-1]["head_sha"], "<text>")


class GithubIngestionTest(unittest.TestCase):
    """Exercise reruns, skipped steps, and private access with API fixtures."""

    def test_reruns_deduplicate_and_use_step_outcome(self):
        """Keep earlier attempts even when the latest attempt did not build."""
        when = "2024-03-03T10:00:00Z"
        run = {"id": 5, "run_attempt": 3, "head_sha": "abc", "updated_at": when}
        unrelated = {"name": "Build anything else"}

        def job(step_name, outcome):
            """Return one job with a completed build and unrelated step."""
            return {"id": 94, "name": "bazel", "status": "completed", "labels": ["ubuntu-24.04"],
                    "conclusion": "failure", "steps": [unrelated, {
                        "name": step_name, "status": "completed", "conclusion": outcome,
                        "started_at": "2024-03-03T09:59:51Z", "completed_at": when,
                    }]}

        calls = []

        def pages(endpoint, key):
            """Return the run list and attempted jobs from independent fixtures."""
            if key == "workflow_runs":
                return [{**run, "run_attempt": 2}, run, run]
            calls.append(endpoint)
            attempt = int(endpoint.split("/")[-2])
            return [[job(STEP, "success")], [job(TIMED_STEP, "failure")], [job(TIMED_STEP, "skipped")]][attempt - 1]

        def read_time(endpoint):
            """Confirm only completed timed build jobs need the log lookup."""
            self.assertTrue(endpoint.endswith("/jobs/94/logs"))
            return 7.25

        rows = collect("owner/repo", utc("2024-01-01T00:00:00Z"), pages, read_time)
        self.assertEqual(len(calls), 3)
        self.assertEqual([(a.attempt, a.outcome, a.seconds, a.invocation_seconds) for a in rows],
                         [(1, "success", 9, None), (2, "failure", 9, 7.25)])

    @patch("build_duration_dashboard.gh_read")
    def test_pages_and_timing_log(self, read):
        """Flatten all pages and use a unique exact timing marker when available."""
        read.return_value = subprocess.CompletedProcess([], 0, '[{"items":[1]},{"items":[2]}]', "")
        self.assertEqual(api_pages("example", "items"), [1, 2])
        read.assert_called_once_with("--paginate", "--slurp", "example?per_page=100")
        marker = "2024-03-03T10:00:00Z craftyard-offline-build-seconds: 7.250000\n"
        read.return_value = subprocess.CompletedProcess([], 0, "\x1b[32mBazel\x1b[0m\n" + marker, "")
        self.assertEqual(invocation_time("logs"), 7.25)
        read.assert_called_with("--allow-escape-sequences", "logs")
        read.return_value = subprocess.CompletedProcess([], 0, marker * 2, "")
        self.assertIsNone(invocation_time("logs"))
        read.return_value = subprocess.CompletedProcess([], 1, "", "gh: Not Found (HTTP 404)")
        self.assertIsNone(invocation_time("logs"))

    @patch("build_duration_dashboard.gh_read")
    def test_timing_with_older_github_cli(self, read):
        """Retry without the escape option on a CLI that does not recognize it."""
        read.side_effect = [
            subprocess.CompletedProcess([], 1, "", "unknown flag: --allow-escape-sequences"),
            subprocess.CompletedProcess([], 0, "craftyard-offline-build-seconds: 4.000000\n", ""),
        ]
        self.assertEqual(invocation_time("logs"), 4.0)
        read.assert_called_with("logs")

    @patch("build_duration_dashboard.gh_read")
    def test_private_scope_fails_closed(self, read):
        """Refuse to publish if the repo is public or its visibility cannot be confirmed."""
        for status, visibility in ((0, "public"), (1, "private")):
            read.return_value = subprocess.CompletedProcess([], status, visibility, "")
            with self.assertRaises(ValueError):
                require_private("owner/repo")
        read.return_value = subprocess.CompletedProcess([], 0, "private\n", "")
        require_private("owner/repo")
