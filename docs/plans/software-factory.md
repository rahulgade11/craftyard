# Craftyard software factory implementation plan

Status: Draft, 2026-11-22. Revised to evaluate Factory Missions and open source before building orchestration. Source: [requirements and gap assessment](../specs/software-factory.md).

## Goal and delivery boundary

Use an existing platform to deliver an approved GitHub issue through isolated execution, independent checks, and a verified PR, followed by human merge and a recorded outcome. Factory is the leading managed candidate; OpenHands is the primary open-source alternative. Build Craftyard integrations only for gaps established by a bounded spike.

This plan publishes no issues, purchases no subscription/credits, changes no rulesets, and starts no scheduled jobs. The user has authorized evaluating paid Factory access and open-source alternatives; actual account entitlement and live-run budget remain to be checked.

## Existing work to reuse

| Plan ID | Existing issue | Outcome and readiness |
| --- | --- | --- |
| FAC-E01 | [#3: issue worktrees](https://github.com/rahulgade11/craftyard/issues/3) | Issue workspace, resume, clean merged-only cleanup. Check existing claims and active PRs before starting. |
| FAC-E02 | [#11: hermetic CI](https://github.com/rahulgade11/craftyard/issues/11) | Cold offline build/test boundary and mandatory isolation probes. Reconcile current #6 sign-off and existing issue-11 work before claiming. |
| FAC-E03 | [#14: main rules and issue linkage](https://github.com/rahulgade11/craftyard/issues/14) | Required PR/checks, issue linkage, restricted bypass. Live rules require administrator authority. |

Use the merged CI build-duration dashboard as a reporting pattern; do not treat it as run economics. This worktree is based on merged `origin/main` at `fd1172060a4bb2eabfe9316275e95f6bf1f725b4`. Preserve the dirty bootstrap checkout and other active worktrees.

## Proposed PR-sized tasks

### FAC-P01 — Spike managed and open-source platforms

- **Outcome:** Evidence-based decision between Factory Missions and OpenHands; mini-SWE-agent is an optional execution baseline.
- **Acceptance:** Follow the [spike protocol](../spikes/factory-platform-selection.md). Check real entitlement and installed CLI, execute the same approved readiness task on separate clean workspaces, test pause/resume and failed validation, and record cost/usage and human touches. Separate documented, tested, failed, and unknown capabilities. Produce a buy/adopt/build-gap decision.
- **Verification:** Actual candidate runs and their artifacts, identical base SHA and task, held-out assertions, cancellation/recovery evidence. Preflight-only results cannot count as live agent success.
- **Dependencies:** None.
- **Decisions:** Execution machine; accessible inference route and any agreed live-run spend cap. No silent paid upgrade.

### FAC-P02 — Close Craftyard readiness gaps

- **Outcome:** A fresh selected worker can boot Craftyard and exercise public behavior without human setup.
- **Acceptance:** Resolve pinned skills and effective instructions, diagnose tools/auth/inputs before claiming work, document supported Linux setup and online preparation, and use declared Bazel targets for project tools. Expose real product scenarios through API/CLI checks. Update root instructions beyond the original KV trial.
- **Verification:** Clean Linux worker readiness plus missing tool/skill/input/auth cases. Run the existing build/test path. Report Linux-only checks accurately on macOS. Reuse Factory readiness assessment if available; repo checks remain portable.
- **Dependencies:** None for repo diagnostics; provider-specific checks follow the platform spike.
- **Decisions:** Do not adopt new hosting just to produce the diagnostics.

### FAC-P03 — Integrate the chosen platform with enforced gates

- **Outcome:** One approved task executes through native platform orchestration and produces a PR governed by Craftyard rules.
- **Acceptance:** Use native planning, worker lifecycle, and validation wherever verified. Provide only missing issue/spec linkage, exclusive ownership, current-SHA evidence, static analysis, independent spec judgment, risk routing, and approval handling. Preserve safe worktree lifecycle and scoped worker authority. Reevaluate evidence after pushes. State which requirements remain supervised or unknown.
- **Verification:** Disposable PRs exercise a failed test/static check, incomplete spec with green tests, stale review, changed scope, sensitive diff, ambiguous mutation, stale writer, and cancellation. Verify required statuses block merge rather than merely appearing in a report.
- **Dependencies:** FAC-P01, FAC-P02, FAC-E01, FAC-E02, FAC-E03.
- **Decisions:** Owner identities, native-vs-adapter boundaries, available budget/timeout controls, credential scope, and any gaps that preclude unattended operation.

### FAC-P04 — Record the first pilot and its economics

- **Outcome:** Demonstrate one routine Craftyard issue from approved scope to human merge, with safe failure handoff and portable reporting.
- **Acceptance:** Export native run IDs, candidate SHAs, criterion results, validation evidence, pauses/retries, cost completeness, human decisions, and merge outcome. Report active/queue/human-wait time separately. Count failed work and retries; missing cost is unknown. Keep reports private and confirm cleanup only after observed merge. No new scheduler/dashboard service by default.
- **Verification:** Seed failure and interruption first on disposable work; then run a maintainer-selected Craftyard task. Reconcile consumer-facing report with source usage, CI, and GitHub events, including duplicates and zero accepted PRs.
- **Dependencies:** FAC-P03.
- **Decisions:** Select pilot scope and confirm retention/access. If native export is insufficient, implement the smallest portable report adapter.

### FAC-P05 — Verify prevention and historical replay

- **Outcome:** Turn observed defects into preventive improvements and compare configurations on real Craftyard history.
- **Acceptance:** Capture cause, detection gap, owner, failing reproduction, and linked prevention; demonstrate failure before fix and success afterward. Reconstruct at least five eligible historical tasks from pre-solution inputs, hide future solutions/checks, include all outcomes and complete/unknown costs, and compare two configurations under equivalent budgets.
- **Verification:** Regression replay plus audited input manifests and per-task comparison report. Mark insufficient reconstructable tasks or missing usage as incomplete. Shared workflow improvements go through `shared-agent-skills`; repo checks stay here.
- **Dependencies:** FAC-P04.
- **Decisions:** Select historical tasks and configurations after the pilot establishes usable evidence capture.

## Sequence and readiness

Start with FAC-P01 and the portable diagnostics portion of FAC-P02. Existing issue work remains subject to its own claims and dependencies. FAC-P03 waits for platform evidence and isolation/merge prerequisites; then deliver FAC-P04 and FAC-P05 in order. Do not execute a whole backlog in one run or duplicate an active implementation.

The previous custom runner, durable database, scheduler, and provider-adapter implementation tasks are superseded by this plan. Native capabilities must be tested, not recreated preemptively. If both candidates fail a critical criterion, record that specific gap and scope a separate implementation task.

## Requirements coverage

| Spec criterion | Delivering tasks |
| --- | --- |
| FAC-01: readiness | FAC-P01, FAC-P02 |
| FAC-02: eligibility | FAC-P03 |
| FAC-03: durable exclusivity | FAC-P01, FAC-P03 |
| FAC-04: isolation/cleanup | FAC-E01, FAC-E02, FAC-P03 |
| FAC-05: uniform gates | FAC-E03, FAC-P03 |
| FAC-06: independent assessment | FAC-P03 |
| FAC-07: risk/approval | FAC-P03 |
| FAC-08: bounded recovery | FAC-P01, FAC-P03 |
| FAC-09: telemetry | FAC-P04 |
| FAC-10: prevention | FAC-P05 |
| FAC-11: replay | FAC-P05 |
| FAC-12: complete pilot | FAC-P04 |

## Completion evidence

A successful platform demonstration is not the full factory milestone. The pilot needs spec FAC-01–09 and FAC-12 through the real workflow, including failed gates and recovered interruption; explicitly record exceptions or unknowns. The complete requirements milestone also needs FAC-10/FAC-11 prevention and historical replay. No runtime gate or permission is weakened by changing the implementation strategy.
