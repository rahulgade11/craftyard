# Craftyard

Craftyard is a Python monorepo for libraries, services, and developer tools. Python projects have their own package metadata, dependencies, and tests.

| Project | Location | Status |
| --- | --- | --- |
| In-memory key-value database | [packages/kvdb](packages/kvdb) | [Spec in review](docs/specs/in-memory-kv.md) |

## Development

Install [Bazelisk](https://github.com/bazelbuild/bazelisk#installation) and make sure `bazelisk` is on your `PATH`. On macOS, use `brew install bazelisk` if you have Homebrew, or download the macOS binary for your architecture from the official releases. Bazelisk reads `.bazelversion`, and Bazel provisions Python 3.11 through the pinned `rules_python` release. Initial dependency fetching requires internet access.

From the repository root, run (use Python 3.11+ for the CI helper tests):

```sh
bazelisk fetch //...
bazelisk build //...
bazelisk test //...
python3 -m unittest discover -s tools/ci -v
```

## Local readiness

Readiness is a **read-only local prerequisite diagnostic**, not permission to
claim work, build/test proof, verified credentials, review or Linux isolation.
It needs Git, Bazelisk on `PATH`, Python 3.11+, readable checkout metadata and
installed shared workflow instructions. Install/setup these separately; the
diagnostic never installs, fetches, authenticates, runs Bazelisk or prepares a
sandbox. The direct command also disables bytecode writes.

From the root or a nested directory, run the absolute script path:

```sh
# Set this once from the checkout root; keep it for nested invocations.
CRAFTYARD_ROOT="$(git rev-parse --show-toplevel)"
python3 "$CRAFTYARD_ROOT/tools/ci/readiness.py"
cd "$CRAFTYARD_ROOT/packages/kvdb"
python3 "$CRAFTYARD_ROOT/tools/ci/readiness.py"
```

After the explicit dependency preparation below, the Bazel entry point uses
the workspace Python toolchain. Run this same command from the root or a nested
directory:

```sh
bazelisk --batch --nosystem_rc --nohome_rc run \
  --lockfile_mode=error --nofetch --repository_disable_download --jobs=4 //tools/ci:readiness
```

Bazel supplies `BUILD_WORKING_DIRECTORY`, so the diagnostic inspects the
caller's checkout, not its runfiles directory. Bazel itself may write build
outputs; that infrastructure is outside the read-only diagnostic boundary.
For workers with restricted default cache paths, add
`--output_user_root=/absolute/writable/bazel-root` before `run` (or `build`/`test`)
and `--repository_cache=/absolute/prepared/repository-cache` after it.
These flags do not change diagnostic configuration.

The no-argument command emits one JSON object on stdout. Bazel progress goes to
stderr. Schema version `1` contains:

| Field | Meaning |
| --- | --- |
| `schema_version`, `scope` | `1`, `local_prerequisites` |
| `ready`, `exit_code` | All local prerequisites available; corresponding process exit |
| `repository` | Resolved `root`, committed `head`, `identity_rule`, or `null` on discovery failure |
| `checks` | Stable `id`, `status` (`pass`/`blocked`/`info`), safe `reason`, blocker `remediation`, check-specific `details` |
| `evidence` | `build`, `tests`, `publication_authority`, `linux_isolation` always `not_assessed` |

Exit `0` means local prerequisites ready. Exit `1` means a blocked prerequisite,
such as missing Bazelisk, old Python, malformed metadata or wrong skill bytes.
Exit `2` means invalid arguments or unavailable/wrong invocation checkout, Git
or HEAD. Blockers include remediation and do not emit raw tool errors. An older
system `python3` may report exit `1` even when Bazel's managed Python is suitable.
Use a separately available Python 3.11+ for the direct command; do not treat its
version as the declared toolchain version.

Identity requires committed `MODULE.bazel` to declare `module(name = "craftyard")`
and committed `docs/specs/in-memory-kv.md` to start with
`# Namespaced in-memory key-value database`. This minimal project marker supports
renamed forks and Git worktrees (`.git` files), not deliberate impersonation.
Discovery uses invocation cwd, never the script directory or remote URL.

Instruction checks cover root `AGENTS.md`, `~/.factory/AGENTS.md` and
`~/.local/share/agent-skills/session-instructions.md`. Selected shared workflow
skills need an installed manifest, entry points and required Markdown companions
under `~/.factory/skills`, plus trusted local Git objects in
`~/shared-agent-skills` (or the checkout's sibling if the home checkout is absent).
Explicit repository revision links override floating/global references; otherwise
the actual installed manifest revision is checked. Manifest declarations alone
are not proof: installed bytes and companion hashes must match the required
local Git objects. Missing objects block readiness, with no fetch or substitute.
Availability/integrity never means a workflow or review ran.

Only presence of nonempty `GH_TOKEN`/`GITHUB_TOKEN` is inspected, never values.
Present signals remain `authority: unverified`; absent signals do not prove that
keychain or other uninspected stores are empty (`other_stores: unknown`).
GitHub credentials are for later publication, not diagnostic readiness.
No model-provider credential is a portable prerequisite. Git lookups are local,
bounded to two seconds each and return fixed safe failures.

Run the declared, offline fixture tests from the root:

```sh
bazelisk --batch --nosystem_rc --nohome_rc test \
  --lockfile_mode=error --nofetch --repository_disable_download \
  --jobs=4 --cache_test_results=no //tools/ci:readiness_test //tools/ci:readiness_entrypoint_test
python3 -B -m unittest discover -s tools/ci -p 'test_readiness*.py' -v
```

These targets use workspace Python, declared sources and the declared runnable.
They create disposable Git repositories, home directories, instruction manifests
and skill objects using the system Git prerequisite. They need no developer-home
data, live credentials or network. See [the full JSON/provenance contract](tools/ci/readiness.md).

### Clean Linux worker verification

Use a fresh Ubuntu 24.04 VM/worker. Keep setup separate from the diagnostic and
record the checkout's `git rev-parse HEAD`, commands, exits and platform.

1. **Explicit online/operator preparation:** provision Git, Bazelisk, Python
   3.11+ and Linux namespace support under the worker's setup policy, then clone
   the intended Craftyard revision. Install the shared workflow instructions
   following the [shared skills README](https://github.com/rahulgade11/shared-agent-skills#readme).
   Retain the trusted local checkout/required revision objects, installed manifest,
   entry points, companions, Factory `AGENTS.md` and session instructions described
   above. Honor repository-pinned validation and routing revisions in `AGENTS.md`;
   do not substitute a newer pin. No provider credentials are needed for readiness.
2. **Still preparation, potentially online and privileged:** from the checkout
   root, populate Bazel/toolchain caches and prepare the existing Linux sandbox:

   ```sh
   bazelisk --nosystem_rc --nohome_rc fetch --lockfile_mode=error //...
   python3 tools/ci/bazel_checks.py prepare-sandbox
   ```

   Bazelisk may download the selected Bazel release. `prepare-sandbox` may use
   `sudo`, install `attr` and configure the sandbox's AppArmor permission. Run it
   only on an authorized disposable worker, never as part of readiness. Missing
   inputs or unsupported namespaces are setup blockers, not passing evidence.
3. **Diagnostic/offline verification, after preparation:** run the root/nested
   direct and Bazel readiness commands above, then these existing Linux gates
   from the root:

   ```sh
   python3 -B -m unittest discover -s tools/ci -v
   python3 tools/ci/bazel_checks.py build-offline
   python3 tools/ci/bazel_checks.py test
   ```

   `build-offline` launches the build in a fresh network namespace with Bazel
   downloads disabled. `test` requires the Linux sandbox with further fetching
   disabled and exercises host-file/network probes. These helpers can use `sudo`
   and create normal build/test outputs; they are verification, not diagnostics.
   Running only `--nofetch --repository_disable_download` on another platform
   prevents Bazel downloads, not arbitrary host/network access.

Local macOS results cannot establish Linux namespace/isolation behavior. Record
Linux-only skips as skips and a fresh Linux run as pending until actually run.
This uses existing CI checks without changing them or completing the stronger
[hermetic-runner work](https://github.com/rahulgade11/craftyard/issues/11).

## Daily dependency checks

Dependabot checks at **05:17 UTC every calendar day** (`17 5 * * *`).
`interval: daily` alone would skip weekends. Major updates are not filtered.
Dependabot owns its update branches and refreshes its existing PRs; the
separate 05:37 UTC pin report only writes an Actions job summary.

| Where | What is maintained | Handling |
| --- | --- | --- |
| `.github/workflows/` | `actions/checkout`, `actions/upload-artifact` and `actions/create-github-app-token`, pinned by full commit SHA | `github-actions` at `/`; keep SHA pins; see the CI-only merge scope below. |
| `MODULE.bazel`, `MODULE.bazel.lock` | `rules_python` and resolved modules, registry and extension hashes | `bazel` at `/`; review as tooling. Validate manifest and lockfile together with `bazelisk fetch --lockfile_mode=error //...`, build and test. Never hand-edit a digest to silence an error. |
| `packages/{kvdb,kvscale}/pyproject.toml` | Separate PEP 621 projects; both use the `setuptools>=61` build floor and Python `>=3.11` compatibility floor. Only kvscale has a runtime requirement today. No Python lockfiles. | One `pip` entry per project. Floors are not installed-version pins; don't raise them just because a newer compatible version exists. Build backend changes are manual-review PRs. |
| `packages/kvscale/pyproject.toml` | Exact workspace `craftyard-kvdb` dependency | Ignore **only** this internal name in pip; never source a same-named release from public PyPI. Daily report compares with the local producer's declared version. |
| `.bazelversion`, `MODULE.bazel` | Bazelisk's Bazel selection and the CPython minor line, not `bazel_dep` declarations | Daily report compares to Bazel's latest stable release and the Python release cycle list. `rules_python` selects the patch interpreter. Check compatibility before lifting a hold. |
| `tools/review/premerge.py` | `@factory/cli-linux-x64` tarball URL **and SHA-512** | Daily report compares npm's `latest`. Review binary provenance and update URL and verified integrity together. Never enable the optional pilot just to test a version bump. |

`ubuntu-24.04` is the hosted runner image policy; `gh`, Bazelisk and system
tools come from the runner, not a separate versioned installer. Review skill
snapshot/attribution revisions are human-approved policy, not installed
package versions. Revisit these intentionally held choices when changing the
runner or adopting a new shared skill; document new holds here with a reason.

### CI-only merge and hosted verification (maintainer)

1. Enable Dependabot version updates and Actions on the default branch.
   Under **Insights → Dependency graph → Dependabot**, inspect the latest
   version-update job log for each ecosystem/directory, including “no update”
   results, errors and PR limits. Use **Check for updates** to retry. Inspect
   **Actions → Dependency pin report** for manual updates or lookup errors;
   failed/quota-limited lookups are not evidence of currency.
2. **Default: no automated merge.** Only the repository Actions variable
   `DEPENDABOT_CI_MERGE=true` opts into one direct REST PR merge after trusted
   CI. Unset it to stop future jobs; cancel in-flight merge jobs when disabling.
   Do not enable native auto-merge or grant a PAT, admin override or bypass.
   Clear any pre-existing native enrollments separately. The library-diff
   report is advisory, not an approval or input to this decision.
3. Eligible: verified Dependabot changes to existing full-SHA action pins in
   the dashboard, dependency report, advisory library report and premerge
   pilot workflows; and exact stable external runtime pin increases in the
   two Python manifests. All other paths, including **the tested CI workflow,
   its helpers, this merge workflow, Bazel tooling and locks**, are held.
   This avoids accepting a candidate's changes to the system that tests it.
   Bazel tests workspace source: a green run is not proof that an updated
   action ran or an external package was installed.
4. The trusted `main` workflow finds exactly one open same-repository PR for
   the bot branch, even if the CI run's PR list is empty. It checks the bot
   author and GitHub-verified signature of every commit in a linear chain
   from current `main` (maximum 100). The latest attempt of workflow
   `425333360` must have the exact successful job and steps, including a
   checkout whose two parents match the recorded PR base and head. Missing
   or skipped evidence, changed CI step names/IDs, behind-base branches and
   ambiguous results are holds; rebase or rerun trusted CI as appropriate.
   Older runs without the tested-revision step cannot authorize a merge.
5. Immediately before the request the job rechecks PR identity, open/clean
   state, base, head and latest CI attempt. GitHub's normal merge endpoint
   enforces the supplied **head** SHA and actual server-side protections;
   there is no discretionary review by this workflow. The REST call does
   **not** atomically compare the base, CI state, PR target or repo variable.
   If that race is unacceptable without stricter server-enforced rules,
   leave the variable unset. API denial or an uncertain result is not a
   reason to elevate permissions or blindly retry: inspect the PR, then
   re-evaluate from a fresh run. No persistent enrollment survives a push.
6. Record update jobs for all four configurations, including a weekend run.
   Before operational use, verify with authorization in a protected test
   repository: inspect actual job/step metadata and denied, stale, closed and
   successful outcomes. Record tested base/head, attempt and resulting merge
   SHA. Do not infer hosted results from the local transport fixtures.

### Credential boundary and sandbox setup

The read-only inspector emits only `package` or `workflow`. Each writer uses
a fresh runner, checks out the trusted event's `main` SHA and repeats the full
policy, CI and revision checks. Candidate blobs are never checked out. Package
merges use the ordinary contents-write `GITHUB_TOKEN` and have no App key.
Workflow-file merges instead use a read-only `GITHUB_TOKEN` for inspection;
only the single expected-head PUT receives the installation token. No fallback
to a PAT or the package writer is permitted.

Before **separately authorized** hosted testing, install a dedicated GitHub App
on the single target repo with **Contents: write, Workflows: write** (and
implicit Metadata: read); no administration or ruleset/branch bypass. Restrict
the `dependabot-workflow-merge` Actions environment to trusted `main` only.
Put `DEPENDABOT_MERGE_APP_ID` and `DEPENDABOT_MERGE_APP_PRIVATE_KEY` there as
an environment variable and secret respectively, **not** in repository or
organization secrets accessible to other workflows. Protect trusted workflows
and default-branch changes. If these boundaries cannot be enforced, do not
configure the credential. Missing credentials or mint failure leave workflow
updates unmerged. The pinned `actions/create-github-app-token` v2.2.1 action
(`29824e69f54612133e76f7eaac726eef6c875baf`) requests only the named repository
and the two permissions; its default post step revokes the installation token.

For a disposable sandbox, change the **trusted default branch** copies: set
`REPO`, `WORKFLOW_ID` in `tools/ci/dependency_ci_merge.py`, and match the
repository/CI workflow ID guard and App `owner`/`repositories` in
`.github/workflows/dependency-ci-merge.yml`. Obtain the sandbox CI workflow ID
from its Actions API for `.github/workflows/bazel.yml`. For an **offline mock
rehearsal**, use a made-up owner/repository and numeric workflow ID instead.
In the disposable copy of `tools/ci/test_dependency_ci_merge.py`, set
`REPO["full_name"]` and `WORKFLOW_ID` to those same values. The fixture's PR
lookup, workflow-run URL and expected merge URL use these independent test
values; leave its sample run ID, PR number and SHAs alone. From the copy's
root run `python3 -m unittest discover -s tools/ci -p test_dependency_ci_merge.py -v`.
This needs no credentials or opt-in. Keep the bot ID, protected paths and
CI step/parent checks intact. For hosted testing, install a separate sandbox-only App and key,
never reuse production credentials. Do not take these substitutions from a
candidate or weaken the checks to replay Craftyard run IDs. Test first with
activation off. In a later authorized hosted test, record positive, held and
denied results under actual branch rules; local fixtures cannot establish
credential availability, environment protection or hosted merge behavior.

Only an otherwise eligible PR GET returning null mergeability and `unknown`
state is polled: at most three reads, two seconds between reads, ten-second
timeout per GET. Other states/errors are not retried. A denied or uncertain
merge PUT is never retried by the helper; reconcile PR state before any new run.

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
Open the latest successful run's **Summary** tab to see the timing tables and
recent source runs without downloading anything. For the full history or CSV,
download the optional `bazel-build-duration-dashboard` artifact. Viewing the
summary or downloading the artifact requires repository read access; the
artifact expires after 30 days. The workflow refreshes daily at 06:23 UTC
(GitHub may delay it) and can run manually from `main`. It uses one runner job
to read existing CI results and never starts or reruns a Bazel build.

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

Run required local build, test and documentation checks on the exact commit
before every push, opening a PR (including drafts), marking it ready or dispatching
a workflow that triggers CI. CI skips draft PRs and cancels superseded runs for
the same PR. A skipped draft run is not Linux validation.

For a clean worker, follow [Clean Linux worker verification](#clean-linux-worker-verification)
above, keeping online preparation separate from diagnostics and offline checks.

See [AGENTS.md](AGENTS.md) for shared skills and the project workflow.

## Software factory planning

The [factory requirements](docs/specs/software-factory.md) assess current gaps.
The [platform spike](docs/spikes/factory-platform-selection.md) compares Factory Missions
and OpenHands; its live agent trials are pending. See the
[implementation plan](docs/plans/software-factory.md) for the proposed sequence.
