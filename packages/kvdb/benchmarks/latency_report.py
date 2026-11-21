"""Log benchmark results and collect hardware metadata outside measured calls."""

import logging
import platform
import subprocess

logger = logging.getLogger(__name__)


def hardware() -> str:
    """Describe the host even when a detailed CPU model is unavailable."""
    machine = platform.machine() or "unknown"
    cpu = platform.processor() or machine
    system = platform.system()
    if system == "Darwin":
        try:
            result = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
        else:
            if result.returncode == 0:
                cpu = result.stdout.strip() or cpu
    return f"{cpu}; {machine}; {system} {platform.release()}"


def report_metadata(capacity: int, *, baseline: bool) -> None:
    """Log host metadata and distinguish baseline and custom configurations."""
    logger.info("Hardware: %s", hardware())
    logger.info("Python: %s %s", platform.python_implementation(), platform.python_version())
    logger.info(
        "Configuration: %s; capacity %s",
        "default baseline" if baseline else "custom (not baseline)",
        f"{capacity:,}",
    )


def report_mode(mode: str, warmups: int, samples: int) -> None:
    """Log a mode's sample counts and its workload table header."""
    logger.info(
        "\n%s mode: %s warmups and %s measured calls per workload",
        mode, f"{warmups:,}", f"{samples:,}",
    )
    logger.info(
        "%-24s %10s %10s %10s %12s",
        "Workload", "p50 (ms)", "p95 (ms)", "p99 (ms)", "Target (ms)",
    )


def report_result(name: str, p50: float, p95: float, p99: float, target: float) -> None:
    """Log one workload's percentiles and p95 target in milliseconds."""
    logger.info("%-24s %10.6f %10.6f %10.6f %12.6g", name, p50, p95, p99, target)


def report_targets(met_targets: bool) -> None:
    """Log whether every workload met its p95 target."""
    logger.info("Provisional p95 targets: %s", "met" if met_targets else "not met")
