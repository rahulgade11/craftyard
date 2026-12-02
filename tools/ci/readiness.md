# Local readiness JSON

From the checkout root or any nested directory:

```sh
python3 /path/to/craftyard/tools/ci/readiness.py
```

The command takes no arguments and always emits one JSON object. It does not
prompt, claim work, install, fetch, access the network, check live authentication,
execute Bazelisk/Bazel, prepare sandboxes or change configuration. The direct
entry point disables bytecode writes. All Git lookups have a two-second timeout.
Run separate build/test commands for actual verification.

Local prerequisites include Git, Bazelisk on PATH, Python 3.11 or newer for the
CLI, and readable pinned checkout metadata. An older Python that can run this
diagnostic is reported as blocked, not silently treated as the workspace
toolchain.

## Schema version 1

- `schema_version`: integer `1`.
- `scope`: `local_prerequisites`.
- `ready`: whether all collected local prerequisite checks pass.
- `exit_code`: `0` ready, `1` a local prerequisite is blocked, `2` invalid
  arguments, unavailable invocation checkout/Git/HEAD, or wrong checkout identity.
- `repository`: resolved checkout `root`, committed `head` and `identity_rule`,
  or `null` when checkout discovery fails.
- `checks`: stable `id`, `status` (`pass`, `blocked`, `info`), safe `reason`,
  actionable `remediation` for blockers and check-specific `details`.
- `evidence`: `build`, `tests`, `publication_authority`, `linux_isolation` remain
  `not_assessed`, even when `ready` is true.

Readiness is only a prerequisite diagnostic, not execution of shared workflows,
build/test proof, Linux isolation, issue ownership or permission to publish.

## Checkout identity and declarations

Discovery starts at invocation cwd, not at the script location. Under `bazel run`,
`BUILD_WORKING_DIRECTORY` preserves the caller's directory instead of runfiles.
Git resolves ordinary checkouts and linked worktrees (`.git` files). Directory
names and remote URLs are never identity evidence. Remotes are not read.

The minimal identity rule requires committed `HEAD:MODULE.bazel` to declare
`module(name = "craftyard")`, and committed
`HEAD:docs/specs/in-memory-kv.md` to start with
`# Namespaced in-memory key-value database`. This recognizes renamed forks and
worktrees without a canonical remote, a full history or network lookup. It is a
local project marker, not proof of repository authenticity against an attacker
deliberately copying both markers. A fork that removes these markers must restore
them or intentionally revise this identity policy.

The metadata check reads current working-tree `.bazelversion` and `MODULE.bazel`.
It parses the existing declarative Starlark subset without evaluation and requires
numeric pinned Bazel/rules_python versions and one default `python.toolchain`.
These **declared** versions are separate from the **observed** CLI interpreter.
Bazelisk presence means only an executable was found on PATH. No version is
invented and neither Bazelisk nor the configured toolchain is executed.

## Credentials and privacy

GitHub credentials are required for later publication, not this diagnostic.
Only booleans for nonempty `GH_TOKEN`/`GITHUB_TOKEN` are inspected; their values
are never emitted. Absence of these signals says nothing about keychain or other
uninspected stores (`unknown`). Presence remains `authority: unverified`.
No provider credential is required. Git errors are replaced with fixed safe
messages, never raw stderr or credential-bearing remote URLs. Git reads disable
optional locks, inherited Git overrides, system/global Git config and lazy
fetching. Instruction and skill provenance collectors are a separate part of
the issue-23 implementation.
