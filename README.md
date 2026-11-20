# Craftyard

Craftyard is a Python monorepo for libraries, services, and developer tools. Python projects have their own package metadata, dependencies, and tests.

| Project | Location | Status |
| --- | --- | --- |
| In-memory key-value database | [packages/kvdb](packages/kvdb) | [Spec in review](docs/specs/in-memory-kv.md) |

## Development

Use [Bazelisk](https://github.com/bazelbuild/bazelisk) from the repository root. It reads `.bazelversion`, and Bazel provisions the Python 3.11 toolchain through the pinned `rules_python` release.

```sh
bazelisk build //packages/kvdb:kvdb
bazelisk test //packages/kvdb:build_smoke_test
bazelisk test //...
```

## Hermetic builds and tests

Bazel is the repository's standard build and test entry point. Declare source files, dependencies, and runtime data in the target's `BUILD.bazel` file. Pass any required environment variables explicitly. Builds and unit tests must work without a developer's virtual environment, home directory files, or live network services. Package metadata stays with each package for standard Python distribution.

The [Linux CI workflow](.github/workflows/bazel.yml) fetches toolchains and dependencies first and verifies that Bazel's Linux sandbox can start. It then builds the entire repository inside a fresh network namespace with further Bazel fetching disabled. Unit tests also run in the Linux sandbox. The `kvdb` smoke test checks the managed Python series, the absence of an undeclared repository file from test inputs, a blocked host path, and isolation from the host network namespace. Linux CI is the enforcement environment because local sandbox capabilities differ by platform.

Run local build and test checks on the commit before marking a PR ready or pushing updates to a ready PR. CI skips draft PRs and cancels superseded runs for the same PR.

See [AGENTS.md](AGENTS.md) for shared skills and the project workflow.
