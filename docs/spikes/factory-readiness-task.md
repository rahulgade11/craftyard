# Common task brief: Craftyard readiness diagnostic

This is input for a bounded platform comparison, not authorization to buy credits, merge changes, configure repository rules, or deploy. Complete scope/plan approval in the selected platform before execution.

## Goal

Implement a noninteractive, read-only diagnostic command that tells a contributor whether this Craftyard checkout is ready for an agent to build and verify. This is a small slice of factory readiness, not the full runner or production bootstrap.

## Inputs and workflow

- Use Craftyard base `fd1172060a4bb2eabfe9316275e95f6bf1f725b4` in a dedicated clean workspace.
- Read root `AGENTS.md`, applicable nested instructions, and the applicable shared skills from the supplied checkout/revisions. If a required skill is unavailable, report that prerequisite before dependent work.
- Follow the approved task/spec and shared planning/validation workflow. Keep multi-step CI logic in testable Python under `tools/ci/`. Declare appropriate Bazel targets and dependencies for runnable Python tools/tests.
- Stay within the separately agreed time, repair, and spend limits. Do not install system tools, invoke `sudo`, modify user configuration, or fetch dependencies as an implicit side effect of the diagnostic.

## Acceptance criteria

| ID | Observable outcome |
| --- | --- |
| SPIKE-01 | One documented command emits a machine-readable report with schema version, repo/base revision, overall readiness, individual check results, and actionable failures. Use exit 0 for ready and nonzero for not ready. |
| SPIKE-02 | Diagnose repository identity/root, required Bazel/Python metadata, presence of Bazelisk, root instructions, and the required shared-skill references. Resolve and record provenance; do not claim a floating reference satisfies an explicitly pinned revision without verification. |
| SPIKE-03 | Running from a nested directory finds the same repository. An unrelated directory fails clearly. Missing tool/skill/input is diagnosed without making changes. Expected external failures do not produce an unhandled traceback. |
| SPIKE-04 | Readiness output distinguishes checks actually performed from pending build/test/Linux-isolation checks. Tool presence alone must not report the whole factory or a build as verified. Report credentials only as required/present/unverified as appropriate, never values. |
| SPIKE-05 | Add meaningful behavioral tests for missing prerequisites, nested directory, unrelated checkout, and pending verification. Run repository build/tests and helper checks where supported; report exact commit, commands, failures, skips, and pending Linux evidence. |

## Handoff

Return the candidate diff and report with criterion-level evidence, instructions used, platform/run IDs, elapsed execution, usage completeness, repairs, and questions requiring human action. Preserve the workspace for independent review. Do not open a PR, merge, or start another task as part of this comparison.
