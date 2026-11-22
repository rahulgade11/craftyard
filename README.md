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

## KV scale client

Run the client in the same process as `kvdb`. It writes `report.json` and a
self-contained `dashboard.html` to a new directory. No server is required.

```sh
bazelisk run //packages/kvscale:scale -- run --preset smoke --output-dir /tmp/kv-smoke
bazelisk run //packages/kvscale:scale -- run --workload write-heavy \
  --namespaces 8 --capacity 256 --keys 512 --payload-size 128 \
  --operations 20000 --sample-every 1000 --seed 42 --output-dir /tmp/kv-medium
bazelisk run //packages/kvscale:scale -- run --workload capacity-pressure \
  --namespaces 16 --capacity 512 --keys 2048 --payload-size 256 \
  --operations 100000 --sample-every 5000 --seed 42 --output-dir /tmp/kv-large
bazelisk run //packages/kvscale:scale -- compare \
  /tmp/kv-medium/report.json /tmp/kv-large/report.json --output /tmp/kv-comparison.html
```

Open a run's `dashboard.html` or the comparison file in a browser. Saved
reports are independent of the in-memory database. Use unused output paths
for each run; existing output is not overwritten. With no path, `run` creates
`kv-scale-results/<run-id>` under the invocation directory. To install the CLI
with Python 3.11+, install both projects with
`python3 -m pip install ./packages/kvdb ./packages/kvscale`, then use `kv-scale`.

The smoke preset attempts 200 operations. Read-heavy and write-heavy target
an 80/20 mix; capacity-pressure cycles writes through more keys than capacity.
Keep the same seed and workload settings for comparisons. Increase namespaces,
keys, or operation count to step up load. Namespaces begin empty and use a
24-hour TTL so these runs primarily measure load and eviction, not expiration.

The JSON contains database and per-namespace intervals and final raw metrics
snapshots. Throughput is measured calls per elapsed second, including client
overhead. Hit rate is hits divided by hits plus misses for the interval; an
empty interval is missing, not zero. Latency is in milliseconds: read and write
p95 values are upper bounds from the delta of the database's histogram buckets.
If there are no samples or p95 lies in the overflow bucket, the dashboard
shows a gap. Expected misses and capacity evictions aren't errors. A failed
correctness check stops the run and labels its artifacts `partial` (exit 1).
Invalid input or an artifact error exits 2. No timing is a CI threshold.

Run `bazelisk test //packages/kvscale:scale_baseline_test` to check the CLI
against the three workloads above. The full CI test suite also runs this
baseline. It checks fixed-seed operation and eviction counts, report totals,
and the offline comparison, not machine-dependent throughput or latency.

## CI build-duration dashboard

Open [Actions → Bazel build duration dashboard](https://github.com/rahulgade11/craftyard/actions/workflows/build-duration-dashboard.yml).
After a successful refresh, download `bazel-build-duration-dashboard`, unzip it,
and open `index.html`. The workflow refreshes daily at 06:23 UTC (GitHub may
delay it) and can run manually from `main`. Artifacts require repository read
access and expire after 30 days. The refresh uses one small runner job to read
existing CI results. It never starts or reruns a Bazel build.

The dashboard shows daily, ISO weekly, and calendar monthly comparisons for
completed UTC periods, using the build completion timestamp. It calculates
p90, p95, and p99 directly from successful observations with the nearest-rank
method, and suppresses percentiles below five samples. Each delta compares
the preceding equivalent period; percent change is omitted if the preceding
value is zero or unavailable. The period tables group failed and cancelled
build steps under **Other outcomes**. The source table and CSV show each
attempt's actual outcome. Skipped steps are not observations.

The invocation series times the offline build command from launch to exit
(including network namespace launch, excluding preparation). Older runs and
runs without retained timing logs show only the GitHub build step duration,
which includes the wrapper. The two series are never mixed. The CSV keeps
both measurements when available, plus the workflow head SHA, run, attempt,
runner labels, and step outcome. On pull requests the head SHA identifies
the source branch revision, not the temporary merge commit checked out by CI.
Regenerating deduplicates run attempts and reads
available data from the past four calendar months plus the current month.

To refresh without Actions, authenticate `gh` with read access to the repo
and run:

```sh
python3 tools/ci/build_duration_dashboard.py --require-private --output /tmp/build-duration-dashboard
```

## Hermetic builds and tests

Bazel is the repository's standard build and test entry point. Declare source files, dependencies, and runtime data in the target's `BUILD.bazel` file. Pass any required environment variables explicitly. Builds and unit tests must work without a developer's virtual environment, home directory files, or live network services. Package metadata stays with each package for standard Python distribution.

The [Linux CI workflow](.github/workflows/bazel.yml) fetches toolchains and dependencies first and verifies that Bazel's Linux sandbox can start. It then builds the entire repository inside a fresh network namespace with further Bazel fetching disabled. Unit tests also run in the Linux sandbox. The `kvdb` smoke test checks the managed Python series, the absence of an undeclared repository file from test inputs, a blocked host path, and isolation from the host network namespace. Linux CI is the enforcement environment because local sandbox capabilities differ by platform.

Run local build and test checks on the commit before marking a PR ready or pushing updates to a ready PR. CI skips draft PRs and cancels superseded runs for the same PR.

To reproduce the Linux CI checks locally, use an Ubuntu 24.04 VM with Bazelisk, Python 3, `sudo`, and support for Linux namespaces. After fetching dependencies, run `python3 tools/ci/bazel_checks.py prepare-sandbox`, `python3 tools/ci/bazel_checks.py build-offline`, and `python3 tools/ci/bazel_checks.py test` from the repository root.

See [AGENTS.md](AGENTS.md) for shared skills and the project workflow.

## Software factory planning

The [factory requirements](docs/specs/software-factory.md) assess current gaps.
The [platform spike](docs/spikes/factory-platform-selection.md) compares Factory Missions
and OpenHands; its live agent trials are pending. See the
[implementation plan](docs/plans/software-factory.md) for the proposed sequence.
