"""Build a private dashboard from existing Craftyard Actions build timings."""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote


STEP = "Build the repo without network access"
TIMED_STEP = f"{STEP} (timed)"
MARKER = re.compile(r"(?:^| )craftyard-offline-build-seconds: ([0-9]{1,10}\.[0-9]{6})\s*$")
MIN_SAMPLES = 5
PERCENTILES = (90, 95, 99)
PERIODS = (("Day", 14), ("ISO week", 8), ("Month", 3))


@dataclass(frozen=True)
class Observation:
    """One completed offline build step from a unique run attempt."""

    completed_at: datetime
    run_id: int
    attempt: int
    head_sha: str
    runner: str
    outcome: str
    seconds: float
    invocation_seconds: float | None = None


def utc(value: str) -> datetime:
    """Parse an Actions timestamp and normalize it to UTC."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp has no UTC offset")
    return parsed.astimezone(timezone.utc)


def gh_read(*args: str) -> subprocess.CompletedProcess[str]:
    """Run authenticated read-only GitHub requests without printing raw responses."""
    return subprocess.run(
        ["gh", "api", *args], capture_output=True, text=True, errors="replace",
        check=False, timeout=60,
    )


def api_pages(endpoint: str, key: str) -> list[dict]:
    """Read all pages from an authenticated, read-only GitHub API request."""
    result = gh_read("--paginate", "--slurp", f"{endpoint}?per_page=100")
    if result.returncode:
        raise ValueError(f"could not read {endpoint}: {result.stderr.strip()}")
    return [item for page in json.loads(result.stdout) for item in page[key]]


def invocation_time(endpoint: str) -> float | None:
    """Read the timing marker without storing job logs in the dashboard."""
    # Actions logs may contain ANSI sequences. Allow them only in captured output.
    result = gh_read("--allow-escape-sequences", endpoint)
    if result.returncode and "unknown flag: --allow-escape-sequences" in result.stderr:
        result = gh_read(endpoint)  # Older gh versions did not filter these logs.
    if result.returncode:
        if "(HTTP 404)" in result.stderr or "(HTTP 410)" in result.stderr:
            return None
        raise ValueError(f"could not read job logs at {endpoint}")
    matches = [match for line in result.stdout.splitlines() if (match := MARKER.search(line))]
    return float(matches[0][1]) if len(matches) == 1 else None


def require_private(repo: str) -> None:
    """Refuse automated publication unless GitHub confirms the repo is private."""
    result = gh_read(f"repos/{repo}", "--jq", ".visibility")
    if result.returncode or result.stdout.strip() != "private":
        raise ValueError("dashboard upload requires a verified private repository")


def collect(repo: str, since: datetime, pages=api_pages, read_time=invocation_time) -> list[Observation]:
    """Collect unique terminal build steps, including previous attempts of rerun workflows."""
    base = f"repos/{repo}/actions"
    runs = pages(f"{base}/workflows/bazel.yml/runs", "workflow_runs")
    observations = {}
    seen = set()
    for run in sorted(runs, key=lambda run: (run["id"], run["run_attempt"]), reverse=True):
        if run["id"] in seen:
            continue
        seen.add(run["id"])
        if utc(run["updated_at"]) < since:
            continue
        for attempt in range(1, run["run_attempt"] + 1):
            steps = [
                (job, step)
                for job in pages(f"{base}/runs/{run['id']}/attempts/{attempt}/jobs", "jobs")
                if job["name"] == "bazel"
                for step in job.get("steps", [])
                if step["name"] in (STEP, TIMED_STEP) and step["status"] == "completed"
                and step["conclusion"] != "skipped"
                and step["started_at"] and step["completed_at"]
            ]
            if not steps:
                continue
            if len(steps) != 1:
                raise ValueError(f"ambiguous build step for run {run['id']} attempt {attempt}")
            job, step = steps[0]
            end = utc(step["completed_at"])
            seconds = (end - utc(step["started_at"])).total_seconds()
            if seconds < 0 or not step["conclusion"]:
                raise ValueError(f"invalid build timing for run {run['id']} attempt {attempt}")
            if end >= since:
                exact = None
                if step["name"] == TIMED_STEP and job["status"] == "completed":
                    exact = read_time(f"{base}/jobs/{job['id']}/logs")
                observations[run["id"], attempt] = Observation(
                    end, run["id"], attempt, run["head_sha"],
                    ", ".join(job["labels"]) or "unknown", step["conclusion"], seconds, exact,
                )
    return sorted(observations.values(), key=lambda row: (row.completed_at, row.run_id, row.attempt))


def boundaries(today: date, period: str, count: int) -> list[date]:
    """Return newest-first UTC boundaries, excluding the current partial period."""
    if period == "Day":
        return [today - timedelta(days=i) for i in range(count)]
    if period == "ISO week":
        monday = today - timedelta(days=today.weekday())
        return [monday - timedelta(weeks=i) for i in range(count)]
    month = today.replace(day=1)
    result = []
    for _ in range(count):
        result.append(month)
        month = (month - timedelta(days=1)).replace(day=1)
    return result


def summarize(rows: list[Observation], starts: date, ends: date, exact: bool = False) -> tuple:
    """Count outcomes and compute nearest-rank percentiles from successful builds."""
    items = [row for row in rows if starts <= row.completed_at.date() < ends]
    values = sorted(
        value for row in items if row.outcome == "success"
        if (value := (row.invocation_seconds if exact else row.seconds)) is not None
    )
    n = len(values)
    percentiles = tuple(values[(n * p + 99) // 100 - 1] for p in PERCENTILES) if n >= MIN_SAMPLES else ()
    return n, sum(row.outcome != "success" for row in items), percentiles


def chart_cell(value: float, previous: float | None) -> str:
    """Format the percentile, seconds delta and percent delta if defined."""
    if previous is None:
        return f"{value:.2f} s<br><small>No prior percentile</small>"
    delta = value - previous
    percent = f", {delta / previous:+.1%}" if previous else ""
    return f"{value:.2f} s<br><small>{delta:+.2f} s{percent}</small>"


def period_table(rows: list[Observation], today: date, period: str, count: int, exact: bool) -> str:
    """Render recent complete periods and changes from the previous period."""
    dates = boundaries(today, period, count + 2)
    stats = [summarize(rows, starts, ends, exact) for ends, starts in zip(dates, dates[1:])]
    lines = []
    for i, (success, other, values) in enumerate(stats[:-1]):
        previous = stats[i + 1][2] or (None,) * len(PERCENTILES)
        start, end = dates[i + 1], dates[i] - timedelta(days=1)
        label = str(start) if start == end else f"{start} to {end}"
        cells = "".join(f"<td>{chart_cell(a, b)}</td>" for a, b in zip(values, previous))
        if not values:
            status = "No measured builds" if not success else f"Insufficient data ({success}/{MIN_SAMPLES})"
            cells = f'<td colspan="3">{status}</td>'
        lines.append(f'<tr><th scope="row">{label}</th><td>{success}</td><td>{other}</td>{cells}</tr>')
    columns = "<th>UTC dates</th><th>Success samples</th><th>Other outcomes</th><th>p90</th><th>p95</th><th>p99</th>"
    return f'<div class="table"><table><caption>{period} comparisons</caption><thead><tr>{columns}</tr></thead><tbody>{"".join(lines)}</tbody></table></div>'


def render(rows: list[Observation], now: datetime, repo: str) -> str:
    """Render a self-contained dashboard with links to source attempts."""
    exact_tables = "".join(period_table(rows, now.date(), period, count, True) for period, count in PERIODS)
    step_tables = "".join(period_table(rows, now.date(), period, count, False) for period, count in PERIODS)
    attempts = []
    measured = sum(row.invocation_seconds is not None for row in rows)
    exact_open, step_open = (" open", "") if measured else ("", " open")
    for row in reversed(rows):
        url = f"https://github.com/{quote(repo, safe='/')}/actions/runs/{row.run_id}/attempts/{row.attempt}"
        exact = f"{row.invocation_seconds:.3f} s" if row.invocation_seconds is not None else "Not recorded"
        attempts.append(
            f'<tr><td>{row.completed_at:%Y-%m-%d %H:%M:%S}Z</td><td><a href="{url}">{row.run_id} / {row.attempt}</a></td>'
            f'<td title="{escape(row.head_sha)}">{escape(row.head_sha[:12])}</td><td>{escape(row.runner)}</td>'
            f'<td>{escape(row.outcome)}</td><td>{row.seconds:.2f} s</td><td>{exact}</td></tr>'
        )
    source_rows = "".join(attempts) or '<tr><td colspan="7">No completed build steps in this history.</td></tr>'
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bazel build durations</title>
<style>
*{{box-sizing:border-box}} body{{font:16px system-ui,sans-serif;background:#f2f5fa;color:#14263b;margin:0}}
main{{max-width:1120px;margin:auto;padding:24px}} h1{{margin:0;font-size:clamp(24px,5vw,38px)}}
p,small{{color:#44566e}} a{{color:#005795}} .table{{overflow-x:auto;background:white;margin:18px 0;border-radius:10px}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}} th,td{{text-align:left;padding:9px 12px;border-bottom:1px solid #e1e8ef}}
caption{{text-align:left;font-weight:700;font-size:20px;padding:12px}} thead{{background:#e4edf8}}
summary{{cursor:pointer;font-weight:700;margin-top:24px}}
</style>
<main><h1>Bazel build durations</h1>
<p>Refreshed {now:%Y-%m-%d %H:%M:%S} UTC. <a href="observations.csv">Download observations (CSV)</a>.</p>
<p>{len(rows)} completed build steps, {measured} with invocation timings.
<a href="#source">See source build attempts</a>.</p>
<p>Queueing, fetch, sandbox setup, and tests are excluded. Percentiles use successful builds only,
nearest rank, and at least {MIN_SAMPLES} samples. Changes compare completed UTC periods.</p>
<details{exact_open}><summary>Bazel invocation duration</summary>
<p>Times the offline build command from launch to exit. Builds without the timing marker are not counted in these percentiles.</p>
{exact_tables}</details>
<details{step_open}><summary>GitHub step duration (includes wrapper)</summary>
<p>Uses GitHub step timestamps in whole seconds. Historical and current runs are comparable here, but this series is not mixed with invocation timings.</p>
{step_tables}</details>
<details id="source"><summary>Source build attempts ({len(rows)})</summary>
<div class="table"><table><caption>Build attempts</caption>
<thead><tr><th>Completed UTC</th><th>Run / attempt</th><th>Workflow head SHA</th><th>Runner</th><th>Outcome</th><th>Step duration</th><th>Invocation duration</th></tr></thead>
<tbody>{source_rows}</tbody></table></div></details>
</main></html>"""


def write_artifacts(output: Path, rows: list[Observation], now: datetime, repo: str) -> None:
    """Write the dashboard and machine-readable observations together."""
    output.mkdir(parents=True, exist_ok=True)
    (output / "index.html").write_text(render(rows, now, repo), encoding="utf-8")
    with (output / "observations.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(Observation.__dataclass_fields__))
        writer.writeheader()
        writer.writerows(asdict(row) for row in rows)


def main() -> int:
    """Refresh the dashboard without dispatching or re-running any builds."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="rahulgade11/craftyard")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--require-private", action="store_true", help="Reject non-private repositories.")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    oldest = min(boundaries(now.date(), period, count + 2)[-1] for period, count in PERIODS)
    try:
        if args.require_private:
            require_private(args.repo)
        rows = collect(args.repo, datetime.combine(oldest, time.min, timezone.utc))
        write_artifacts(args.output, rows, now, args.repo)
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"build-duration-dashboard: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {len(rows)} build observations to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
