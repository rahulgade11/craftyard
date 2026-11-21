# Craftyard

Craftyard is a Python monorepo for libraries, services, and developer tools. Python projects have their own package metadata, dependencies, and tests.

| Project | Location | Status |
| --- | --- | --- |
| In-memory key-value database | [packages/kvdb](packages/kvdb) | [Spec in review](docs/specs/in-memory-kv.md) |

## Development

Install [Bazelisk](https://github.com/bazelbuild/bazelisk#installation) and make sure `bazelisk` is on your `PATH`. On macOS, use `brew install bazelisk` if you have Homebrew, or download the macOS binary for your architecture from the official releases. Bazelisk reads `.bazelversion`, and Bazel provisions Python 3.11 through the pinned `rules_python` release. Initial dependency fetching requires internet access.

From the repository root, run:

```sh
bazelisk fetch //...
bazelisk build //...
bazelisk test //...
python3 -m unittest discover -s tools/ci -v
```

## KV latency benchmark

From the repository root, run the default baseline:

```sh
bazelisk run //packages/kvdb:latency_benchmark
```

This runs core and transaction workloads at capacity 1,024, with 2,000 warmups
and 10,000 measured calls per workload. It reports p50, p95, and p99 latency in
milliseconds and checks provisional p95 targets of 1 ms for reads and 2 ms for
writes. Exit status is 0 if both modes meet their targets and 1 if either does not.

For a quick custom run:

```sh
bazelisk run //packages/kvdb:latency_benchmark -- \
  --capacity 8 --warmups 2 --samples 20 --read-target-ms 1 --write-target-ms 2
```

Custom settings are reported as non-baseline. Capacity and samples must be
positive integers; warmups may be zero. Targets must be positive finite
numbers in milliseconds. Invalid options exit with status 2 before timing.

## Hermetic builds and tests

Bazel is the repository's standard build and test entry point. Declare source files, dependencies, and runtime data in the target's `BUILD.bazel` file. Pass any required environment variables explicitly. Builds and unit tests must work without a developer's virtual environment, home directory files, or live network services. Package metadata stays with each package for standard Python distribution.

The [Linux CI workflow](.github/workflows/bazel.yml) fetches toolchains and dependencies first and verifies that Bazel's Linux sandbox can start. It then builds the entire repository inside a fresh network namespace with further Bazel fetching disabled. Unit tests also run in the Linux sandbox. The `kvdb` smoke test checks the managed Python series, the absence of an undeclared repository file from test inputs, a blocked host path, and isolation from the host network namespace. Linux CI is the enforcement environment because local sandbox capabilities differ by platform.

Run local build and test checks on the commit before marking a PR ready or pushing updates to a ready PR. CI skips draft PRs and cancels superseded runs for the same PR.

To reproduce the Linux CI checks locally, use an Ubuntu 24.04 VM with Bazelisk, Python 3, `sudo`, and support for Linux namespaces. After fetching dependencies, run `python3 tools/ci/bazel_checks.py prepare-sandbox`, `python3 tools/ci/bazel_checks.py build-offline`, and `python3 tools/ci/bazel_checks.py test` from the repository root.

See [AGENTS.md](AGENTS.md) for shared skills and the project workflow.
