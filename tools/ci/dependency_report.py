"""Report stable upgrades for pins outside Dependabot's manifest support."""

import json
from pathlib import Path
import re
import sys
from urllib.request import urlopen


def field(path, pattern):
    values = re.findall(pattern, Path(path).read_text(), re.MULTILINE)
    if len(values) != 1:
        raise ValueError(f"Expected exactly one pin in {path}")
    return values[0]


def remote(url):
    with urlopen(url, timeout=20) as response:
        return json.load(response)


def version(value):
    if not re.fullmatch(r"\d+(?:\.\d+)*", value):
        raise ValueError("Expected a stable numeric version")
    return tuple(map(int, value.split(".")))


def compare(name, current, latest):
    before, after = version(current), version(latest)
    if before < after:
        return f"- UPDATE: {name} {current} → {latest}"
    if before > after:
        return f"- REVIEW: {name} {current} ahead of {latest}"
    return f"- Current: {name} {current}"


def pins():
    yield "Bazel", lambda: (
        Path(".bazelversion").read_text().strip(),
        remote("https://api.github.com/repos/bazelbuild/bazel/releases/latest")["tag_name"],
    )
    yield "Factory CLI linux-x64", lambda: (
        field("tools/review/premerge.py", r'cli-linux-x64-([\d.]+)\.tgz"'),
        remote("https://registry.npmjs.org/@factory%2fcli-linux-x64/latest")["version"],
    )
    yield "Workspace craftyard-kvdb", lambda: (
        field("packages/kvscale/pyproject.toml", r'"craftyard-kvdb==([\d.]+)"'),
        field("packages/kvdb/pyproject.toml", r'^version = "([\d.]+)"$'),
    )
    yield "CPython minor line", lambda: (
        field("MODULE.bazel", r'python_version = "([\d.]+)"'),
        ".".join(remote("https://endoflife.date/api/v1/products/python/")[
            "result"]["releases"][0]["name"].split(".")[:2]),
    )


def main():
    failed = False
    for name, get_versions in pins():
        try:
            print(compare(name, *get_versions()))
        except Exception as exc:
            print(f"- ERROR: {name}: {type(exc).__name__}", flush=True)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
