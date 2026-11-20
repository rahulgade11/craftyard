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

The [Linux CI workflow](.github/workflows/bazel.yml) fetches toolchains and dependencies first, then requires the Linux sandbox with action networking disabled and further Bazel fetching disabled. The `kvdb` smoke test checks that the pinned Python series is used, that an undeclared repository file is absent from test inputs, and that a designated host file is blocked in CI. Linux CI is the enforcement environment because local sandbox capabilities differ by platform.

See [AGENTS.md](AGENTS.md) for shared skills and the project workflow.
