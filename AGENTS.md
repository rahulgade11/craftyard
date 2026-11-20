# Craftyard agent instructions

Keep each Python project independently installable. Put reusable libraries under `packages/` and specifications under `docs/specs/`.

## Build and test requirements

Run Bazel checks from the repository root using Bazelisk. Declare dependencies and test data on each target and use the workspace toolchain. Build and unit test actions must work with declared inputs and without network access. The Linux CI workflow enforces sandboxed execution. Use the `kvdb` targets as the starting point for new Python packages.

Keep workflow steps to short commands. Put multi-step CI logic in testable Python functions under `tools/ci/` and verify them locally before triggering CI.

## Shared agent skills

[Shared Agent Skills](https://github.com/rahulgade11/shared-agent-skills) is the source of truth for workflow instructions. Resolve each skill below from the shared checkout's `skills/<name>/SKILL.md`. Check `../shared-agent-skills` and `~/shared-agent-skills` for the checkout, or read the linked instructions through authenticated GitHub access. Follow the shared repo's README for installing skills into an agent's discovery directory.

| Work | Shared skill |
| --- | --- |
| Draft or revise a spec | [spec-writing](https://github.com/rahulgade11/shared-agent-skills/blob/main/skills/spec-writing/SKILL.md) |
| Prepare an implementation plan | [implementation-planning](https://github.com/rahulgade11/shared-agent-skills/blob/main/skills/implementation-planning/SKILL.md) |
| Plan and execute dependency-ordered work | [project-workflow](https://github.com/rahulgade11/shared-agent-skills/blob/main/skills/project-workflow/SKILL.md) |
| Create issues | [issue-creation](https://github.com/rahulgade11/shared-agent-skills/blob/main/skills/issue-creation/SKILL.md) |
| Validate changes | [change-validation](https://github.com/rahulgade11/shared-agent-skills/blob/756ccaadea47528394dc5f0cef95849164910551/skills/change-validation/SKILL.md) |
| Open or review a PR | [pr-creation](https://github.com/rahulgade11/shared-agent-skills/blob/main/skills/pr-creation/SKILL.md), [pr-review](https://github.com/rahulgade11/shared-agent-skills/blob/main/skills/pr-review/SKILL.md) |

The validation skill links to the published revision in [shared-agent-skills PR #1](https://github.com/rahulgade11/shared-agent-skills/pull/1).

## First project

Review the [database spec](docs/specs/in-memory-kv.md) before creating implementation tickets. For the Factory trial, run the core ticket first, then transactions after core merges, using a fresh Droid session for each ticket. Use another fresh session for integrated validation.
