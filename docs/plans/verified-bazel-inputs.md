# Verified Bazel inputs pilot

This is one slice of [#11](https://github.com/rahulgade11/craftyard/issues/11).
It follows the [Ubuntu feasibility spike](https://github.com/rahulgade11/craftyard/pull/16).
The pilot is an extra, branch-scoped check, not a required merge check. The
existing Bazel workflow is unchanged.

## Online preparation

1. Check out the exact PR head without persisting checkout credentials. Export
   regular files from that Git commit by verifying each Git blob ID. No `.git`
   directory, local modifications, or untracked files go into the source input.
2. Download the official Linux x86-64 Bazel release and require its pinned
   SHA-256 before executing it. A `.bazelversion` change requires updating this
   pin. Extract the Bazel installation and verify its Linux sandbox is usable.
3. Fetch `//...` using the committed lockfile in error mode and a fresh
   download cache. Bazel verifies downloads against Bzlmod's locked registry
   digests, repository archive checksums and the rules_python toolchain pins.
   Discard the prefetch output base and HOME. Check the cache's SHA-256
   content-addressed payloads and hash the staged paths, modes, and bytes.

## Offline consumption

One private Linux mount/network namespace covers both commands. It mounts the
bundle read-only, drops root, clears the environment, and checks that the
runner loopback listener is unreachable. The offline helper requires an
actual kernel `EROFS` response for the bundle and its input directories and
rechecks the bundle against the online phase's digest before invoking Bazel.

Build and test use separate fresh output bases, output-user roots, HOME and
temporary directories. They reconstruct repositories from the same read-only
download cache, including locally generated toolchain configuration. Each
phase points to the read-only Bazel installation through a symlink so Bazel
can write its adjacent lock outside the input mount. `--nofetch` would
reject a fresh output base before Bazel can reconstruct its repositories.
`--repository_disable_download` permits cache hits but not repository-rule
downloads, and the network namespace blocks network access even for subprocesses.
There is no disk/remote action cache or remote executor. Build spawns and
tests require `linux-sandbox`; Bazel's internal actions are not spawns.

## What this proves

The hosted pilot logs the exact commit, Bazel pin, per-run bundle digest,
observed namespace IDs, failed write probes, and prepare/build/test times.
Local helper tests exercise missing and changed inputs and fail-closed checks.
The bundle checksum detects changes between phases; it is not a signed manifest,
a stable artifact across runners, or proof of reproducible outputs.

The runner image, system tools and the online preparer are trusted here. This
is not a chroot or a host filesystem allowlist: unrelated host files and
filesystem sockets are not hidden by this mount. A digest-pinned minimal
image, full host-file/credential/socket isolation, mandatory build- and
test-action probes, and rollout as a required merge gate are separate
milestones.
