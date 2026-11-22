# Hermetic Bazel runner spike

This experiment for [issue #11](https://github.com/rahulgade11/craftyard/issues/11)
does not replace the existing validation workflow. The draft PR runs a
separate job on the Ubuntu 24.04 GitHub-hosted runner to answer one question:
can a cold Bazel build and test both finish inside one offline boundary?

The job first prepares the same Linux sandbox used by the normal CI job and
fetches dependencies into two fresh output bases without running build
actions. It then enters one new network namespace, drops root, and gives both
commands a dedicated home and an explicit environment. Each command uses a
different fresh output base, so the test command cannot reuse build outputs.
Remote and disk action caches are disabled, as is test result caching.
`.bazelrc` requires the Linux sandbox rather than falling back to local
execution.

Success requires a reachable host-side loopback listener that the offline
process cannot reach, a different network namespace, no runner-only
environment marker in the offline process, and both Bazel commands passing.
The build also checks Bazel's execution log for an uncached build probe
spawned under `linux-sandbox`. The normal Python build emits only internal
actions, so its success alone cannot show that the sandbox ran a build spawn.
The existing sandboxed test also checks an undeclared host file and its
network namespace. The job logs prefetch, build, and test wall times
separately.

Compare with the previous
[Ubuntu CI job](https://github.com/rahulgade11/craftyard/actions/runs/44941707267/job/136960125506):
16 seconds to fetch, 14 seconds for the offline build step, and 9 seconds for
the sandboxed test step. Those values come from GitHub's step timestamps.
The old build and test share state; this spike intentionally rebuilds in the
test output base, so the timings are not interchangeable.

The spike is not the finished merge gate. The host filesystem is still
visible to the Bazel process; the image and prefetch inputs are not yet a
verified bundle mounted read-only. The spike does not yet have mandatory
action-level file, environment, and network probes for both build and test.
Those and branch protection need separate validation.
