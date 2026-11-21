"""Command-line entry point for workouts and saved-run comparisons."""

import argparse
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from .dashboard import render, valid_chart_data
from .workload import Config, SCHEMA_VERSION, WORKLOADS, run


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    """Parse the run and compare commands."""
    parser = argparse.ArgumentParser(description="Run local KV scale tests and render saved dashboards.")
    commands = parser.add_subparsers(dest="command", required=True)
    workload = commands.add_parser("run", help="Run the smoke preset or override its settings.")
    workload.add_argument("--preset", choices=["smoke"], default="smoke")
    workload.add_argument("--workload", choices=WORKLOADS)
    for name in ("namespaces", "capacity", "keys", "payload-size", "operations", "seed", "sample-every"):
        workload.add_argument(f"--{name}", type=int)
    workload.add_argument("--output-dir", type=Path, help="New directory for the JSON and HTML.")
    compare = commands.add_parser("compare", help="Overlay two or more saved run reports.")
    compare.add_argument("reports", nargs="+", type=Path)
    compare.add_argument("--output", type=Path, required=True, help="New HTML output file.")
    return parser.parse_args(argv)


def _save(path: Path, content: str) -> None:
    """Write a new artifact and remove incomplete files after write errors."""
    data = content.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    output = path.open("xb")
    try:
        with output:
            output.write(data)
    except OSError:
        path.unlink(missing_ok=True)
        raise


def _read_report(path: Path) -> dict:
    """Read a saved report and check its version and required dashboard data."""
    with path.open(encoding="utf-8") as source:
        report = json.load(source)
    if (
        not isinstance(report, dict)
        or type(report.get("schema_version")) is not int
        or report["schema_version"] != SCHEMA_VERSION
    ):
        raise ValueError(f"{path}: unsupported report schema")
    fields = {
        "run_id": str, "completed_operations": int, "config": dict, "host": dict,
        "errors": list, "totals": dict, "intervals": list, "final_metrics": dict,
    }
    if (
        any(type(report.get(key)) is not kind for key, kind in fields.items())
        or not report["run_id"]
        or report.get("status") not in ("complete", "partial")
        or not report["intervals"]
        or not valid_chart_data(report)
    ):
        raise ValueError(f"{path}: incomplete saved report")
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the selected command and return 0 for success, 1 for partial, or 2 for invalid input."""
    args = _arguments(argv)
    root = Path(os.environ.get("BUILD_WORKING_DIRECTORY", os.getcwd()))
    try:
        if args.command == "compare":
            if len(args.reports) < 2:
                raise ValueError("compare requires at least two reports")
            output = root / args.output
            html = render([_read_report(root / path) for path in args.reports])
            _save(output, html)
            print(output)
            return 0

        params = {name: value for name, value in vars(args).items()
                  if name in Config.__dataclass_fields__ and value is not None}
        config = Config(**params)
        config.validate()
        run_id = uuid4().hex
        directory = root / (args.output_dir or Path("kv-scale-results") / run_id)
        if directory.exists():
            raise FileExistsError(f"output directory already exists: {directory}")
        try:
            report = run(config, run_id)
        except MemoryError as error:
            raise ValueError("workload exceeds available memory") from error
        directory.mkdir(parents=True, exist_ok=False)
        _save(directory / "report.json", json.dumps(report, indent=2, allow_nan=False) + "\n")
        _save(directory / "dashboard.html", render([report]))
        print(f'{report["status"]}: {directory / "report.json"} and {directory / "dashboard.html"}')
        return 0 if report["status"] == "complete" else 1
    except (ValueError, OSError) as error:
        print(f"kv-scale: {error}", file=sys.stderr)
        return 2
