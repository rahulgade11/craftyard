# Local readiness JSON

From the checkout root or any nested directory:

```sh
python3 /path/to/craftyard/tools/ci/readiness.py
```

With dependencies already prepared, the declared workspace-toolchain entry is:

```sh
bazelisk --batch --nosystem_rc --nohome_rc run \
  --lockfile_mode=error --nofetch --repository_disable_download --jobs=4 //tools/ci:readiness
```

Bazel may create normal build outputs; the read-only boundary is the diagnostic
it launches. See the root [README](../../README.md#local-readiness) for declared
test commands and separate online preparation/clean Linux verification.

The command takes no arguments and always emits one JSON object. It does not
prompt, claim work, install, fetch, access the network, check live authentication,
execute Bazelisk/Bazel, prepare sandboxes or change configuration. The direct
entry point disables bytecode writes. All Git lookups have a two-second timeout.
Run separate build/test commands for actual verification.

Local prerequisites include Git, Bazelisk on PATH, Python 3.11 or newer for the
CLI, readable pinned checkout metadata, required instructions and verified
shared workflow skill instructions. An older Python that can run this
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
fetching.

## Instructions and shared skill provenance

The bounded instruction population is checkout-root `AGENTS.md`,
`~/.factory/AGENTS.md` and
`~/.local/share/agent-skills/session-instructions.md`. Each must be readable,
nonempty UTF-8; `instructions.repository`, `instructions.factory` and
`instructions.session` report the path and observed SHA-256 without printing
instruction contents. A failure stops the dependent skill assessment.

The selected shared workflow skills are `spec-writing`, `implementation-planning`,
`issue-creation`, `project-workflow`, `factory-run`, `pr-creation`, `pr-review`,
`change-validation` and `premerge-review-routing`. This checks availability for
the shared engineering workflow, not execution of any skill or review.

`skill.<name>` reports `required_revision`, manifest `observed_revision`,
`selection`, and expected/observed SHA-256 for `SKILL.md` and Markdown companions.
The trusted skill Git tree defines the companion population, not a potentially
incomplete manifest (at most 64 Markdown files per selected skill). Entry-point
links to missing local Markdown companions also block readiness. Unrelated
links, other skills and non-instruction assets are not inspected.

Explicit full Git SHA links in repository instructions take precedence over
floating links regardless of link order, and over global/session pins. Conflicting
pins in the same source block the skill. Otherwise global/session explicit pins
apply, or a floating reference uses the actual installed manifest revision.
The diagnostic reads expected bytes from that exact revision's local Git objects.
It looks in `~/shared-agent-skills`, then the checkout's sibling
`shared-agent-skills` if the first checkout is absent; it never accepts a checkout
path supplied by the manifest. Installed bytes come from `~/.factory/skills`,
and revision/file declarations from `~/.local/share/agent-skills/manifest.json`.

Installed revision, manifest hashes and actual bytes must all match the required
local objects. A manifest revision alone is not byte proof. Missing/unreadable
files, malformed manifests, unavailable objects or skills, changed companions,
wrong revisions and bounded Git failures are actionable blockers (exit 1).
No fetching, installation or substitution occurs. `workflow_executed: false`
remains explicit even when integrity passes.
