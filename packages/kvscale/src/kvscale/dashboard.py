"""Render saved reports as self-contained HTML and SVG."""

from html import escape
import math

METRICS = (
    ("Throughput (ops/s)", ("ops_per_second",)),
    ("Cache hit rate (%)", ("hit_rate",)),
    ("Cache hits", ("hits",)),
    ("Cache misses", ("misses",)),
    ("Capacity evictions", ("evictions",)),
    ("Read p95 upper bound (ms)", ("read_latency", "p95_upper_ms")),
    ("Write p95 upper bound (ms)", ("write_latency", "p95_upper_ms")),
    ("Errors", ("errors",)),
)
COLORS = ("#0057a8", "#a82e28", "#067647", "#7040a1", "#895600", "#006f80")


def _number(item: dict, keys: tuple[str, ...]) -> float | None:
    """Read a finite non-negative metric or report it as missing."""
    value = item
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    if type(value) in (int, float) and 0 <= value <= 1e300 and math.isfinite(value):
        return value
    return None


def _plot(reports: list[dict], title: str, keys: tuple[str, ...]) -> str:
    """Plot sampled values on common elapsed-time axes, leaving gaps for missing data."""
    series = []
    for report in reports:
        points = []
        for interval in report["intervals"]:
            seconds = _number(interval, ("elapsed_seconds",))
            value = _number(interval.get("database", {}), keys) if keys != ("errors",) else _number(interval, keys)
            if value is not None and keys == ("hit_rate",):
                value *= 100
            points.append((seconds, value))
        series.append(points)

    end = max((x for points in series for x, _ in points if x is not None), default=0)
    values = [y for points in series for x, y in points if x is not None and y is not None]
    high = 100 if keys == ("hit_rate",) else max(values, default=0)
    marks = []
    for index, points in enumerate(series):
        color = COLORS[index % len(COLORS)]
        prior = None
        for x, y in points:
            if x is None or y is None:
                prior = None
                continue
            cx, cy = 68 + 444 * (x / (end or 1)), 140 - 112 * (y / (high or 1))
            if prior is not None:
                px, py = prior
                marks.append(f'<line x1="{px:.2f}" y1="{py:.2f}" x2="{cx:.2f}" y2="{cy:.2f}" stroke="{color}" stroke-width="2"/>')
            marks.append(
                f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="3" fill="{color}">'
                f'<title>Run {index + 1}: {y:.5g} at {x:.5g} s</title></circle>'
            )
            prior = cx, cy
    caption = f'{len(values)} plotted samples; missing samples are gaps.' if values else 'No samples.'
    return (
        f'<section><h2>{escape(title)}</h2><svg viewBox="0 0 540 180" role="img" aria-label="{escape(title)}">'
        '<path d="M68 22 V140 H512" fill="none" stroke="#65718a"/>'
        f'<text x="64" y="29" text-anchor="end">{high:.4g}</text>'
        '<text x="64" y="143" text-anchor="end">0</text><text x="68" y="159">0 s</text>'
        f'<text x="512" y="159" text-anchor="end">{end:.4g} s</text>{"".join(marks)}</svg>'
        f'<p>{caption}</p></section>'
    )


def _summary(report: dict, index: int) -> str:
    """Show one run's settings, totals, and any partial-run diagnostics."""
    color = COLORS[(index - 1) % len(COLORS)]
    status = report.get("status", "missing")
    totals = report.get("totals", {})
    settings = {
        "Outcome": status,
        "Completed operations": report.get("completed_operations"),
        "Runtime (s)": report.get("elapsed_seconds"),
        "Settings": report.get("config"),
        "Host": report.get("host"),
        "Errors": report.get("errors"),
    }
    for title, keys in METRICS:
        if keys == ("errors",):
            continue
        value = _number(totals, keys)
        if value is not None and keys == ("hit_rate",):
            value *= 100
        settings[title] = f"{value:.6g}" if value is not None else "No data"
    fields = "".join(
        f"<dt>{escape(key)}</dt><dd>{escape(str(value) if value is not None else 'No data')}</dd>"
        for key, value in settings.items()
    )
    return (
        f'<article style="border-top-color:{color}"><h2>Run {index}: '
        f'{escape(str(report.get("run_id", "unknown")))}</h2><dl>{fields}</dl></article>'
    )


def render(reports: list[dict]) -> str:
    """Render one run, or overlay several saved runs without scripts or a server."""
    if not reports or any(not isinstance(report, dict) or not isinstance(report.get("intervals"), list)
                          or any(not isinstance(row, dict) for row in report["intervals"]) for report in reports):
        raise ValueError("expected saved run reports containing interval rows")
    summaries = "".join(_summary(report, index) for index, report in enumerate(reports, 1))
    charts = "".join(_plot(reports, title, keys) for title, keys in METRICS)
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>KV scale dashboard</title>
<style>
*{{box-sizing:border-box}} body{{font:15px system-ui,sans-serif;background:#eef2f8;color:#16283e;margin:0}}
main{{max-width:1220px;padding:24px;margin:auto}} h1{{margin:0;font-size:clamp(24px,5vw,40px)}}
h2{{font-size:17px;margin:0 0 8px}} p{{color:#46566f}} article,section{{background:white;border-radius:10px;padding:16px}}
article{{border-top:5px solid;overflow-wrap:anywhere}} .grid{{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));margin:16px 0}}
dl{{display:grid;grid-template-columns:minmax(95px,1fr) 2fr;gap:6px 10px}} dt{{font-weight:600}} dd{{margin:0}}
svg{{display:block;width:100%;height:auto;font:12px system-ui,sans-serif;fill:#334660}} small{{color:#46566f}}
</style>
<main><h1>KV scale dashboard</h1>
<p>Database-wide samples over elapsed seconds. Run colors match their summary cards.</p>
<div class="grid">{summaries}</div>
<div class="grid">{charts}</div>
<small>Latency p95 is the upper bound of the 95th-percentile histogram bucket.
An overflow p95 or an interval with no samples is shown as missing. Partial runs are labeled above.</small>
</main></html>"""
