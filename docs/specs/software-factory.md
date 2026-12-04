# Craftyard software factory

Status: Draft requirements and gap assessment, 2026-11-22. Updated to evaluate Factory Missions and OpenHands before custom orchestration. Proposed defaults below are planning assumptions, not changes to repository permissions or merge policy.

## Problem and outcome

Craftyard maintainers can delegate implementation and collect independent checks, but still coordinate sessions, evidence, recovery, and handoffs manually. The target is a repeatable issue-to-PR workflow: humans approve intent and own consequential decisions; agents execute asynchronously within explicit limits; every change meets the same quality bar; failures improve future runs.

The first release must demonstrate one complete vertical slice on Craftyard before adding more trigger integrations or unattended deployment. A successful factory run produces a reviewable PR and evidence against its approved specification. A merge is a separate, policy-controlled outcome.

## Platform selection before implementation

Use an existing orchestration product where it meets these outcomes. Factory Missions is the leading managed candidate because Craftyard already uses Droid workflows; OpenHands is the primary open-source comparison. mini-SWE-agent is a small execution baseline rather than a complete replacement for mission orchestration. The user is willing to pay for suitable Droid access and has authorized exploring open source. No subscription, credit purchase, or spending limit has been selected.

The [platform spike](../spikes/factory-platform-selection.md) distinguishes documented features from tested behavior. Factory documents planning, worker coordination, milestone validation, and headless execution; these supersede the assumption that Craftyard must implement those mechanisms. Verify recovery, issue ownership, evidence integrity, budgets, and approval enforcement against the actual product before calling any requirement satisfied. Factory's validator is not automatically equivalent to our whole-run spec judge.

Craftyard owns repository readiness, shared instructions, acceptance criteria, required CI, risk/merge policy, and portable outcome evidence. Add adapters or missing gates only after the spike identifies concrete gaps. Do not build a second scheduler, state machine, or agent host by default.

## Evidence and current gaps

Assessment uses local `origin/main` at `fd1172060a4bb2eabfe9316275e95f6bf1f725b4`, GitHub default-branch files, open issues, and PR descriptions retrieved on 2026-11-22. The original working directory remains on `bootstrap/hermetic-bazel` at `90733d2` with uncommitted changes. It is not the current product baseline. PR descriptions are recorded evidence, not independently repeated validation in this assessment.

| Area | Observed foundation | Remaining requirement |
| --- | --- | --- |
| Instructions and skills | Root `AGENTS.md` maps workflows to shared skills. | Verify skill availability and record exact revisions used; root workflow still refers to the initial KV trial. |
| Boot and verification | README documents Bazelisk, pinned Bazel/Python, build, test, and helper checks. | One noninteractive readiness command on a fresh supported worker, with explicit tool/auth failures. Bazelisk and `gh` were initially absent from PATH; PR preparation found both under `~/.local/bin`. |
| Isolation | Many issue/reviewer worktrees exist; Bazel uses Linux sandboxing. | Worktrees do not isolate credentials, processes, or network. Automate lifecycle through [#3](https://github.com/rahulgade11/craftyard/issues/3); strengthen action isolation through [#11](https://github.com/rahulgade11/craftyard/issues/11); separately isolate the agent process. |
| Specs and task selection | KV spec has stable criteria; issues have dependencies and verification. Shared project workflow defines single-worker claiming. | Machine-readable readiness, explicit spec approval, exclusive claims, durable queue state, and safe retries. |
| Quality gates | Bazel workflow runs on ready PRs. [PR #13](https://github.com/rahulgade11/craftyard/pull/13) and [PR #15](https://github.com/rahulgade11/craftyard/pull/15) describe independent review, E2E, and black-box results. | Required static analysis, structured evidence tied to the current SHA, an independent whole-run judge, and enforcement for human and agent changes alike. |
| Merge authority | [#14](https://github.com/rahulgade11/craftyard/issues/14) specifies issue linkage and required checks. | Verify deployed rules, stale-review handling, risk routing, and bypass audit. Live rulesets were not inspected; protection is unverified, not assumed absent. |
| Telemetry | Merged build-duration dashboard reports existing CI observations. | Run-level cost, cycle time, human touches, retries, acceptance, rework, and escaped defects. Build duration alone is not factory cycle time. |
| Learning and evaluation | Prior PRs contain failures and subsequent fixes. | Structured failure capture, regression ownership, and leakage-free historical replay. |
| Delivery and monitoring | Craftyard currently ships libraries and tools, not an operated production service. | Record release/merge outcomes now; define service-specific deploy, rollback, and health checks before enabling deployment. |

Open GitHub issues at assessment time include #3, #11, and #14. #11's text still refers to #6 being open, while #6 no longer appears in the open-issue query. Before implementation, reconcile current issue state and evidence rather than relying on stale prose. No existing issue is claimed or changed by this document.

## Scope and proposed defaults

- GitHub issues are the initial work source. Manual invocation starts a run; schedules and Slack/Linear/alert intake come later.
- Start with one active implementation worker per repository. Reviewer and judge executions use separate fresh contexts; their execution mechanism is not yet chosen.
- Use approved specs, PR-sized issues, and the existing shared workflows. Keep reusable workflow knowledge in `shared-agent-skills`; keep Craftyard policy, configuration, and runner integration here.
- Retain human merge approval for v0.1. No production credentials or deployment permission are given to implementation workers.
- Build and test on Linux for enforced isolation. macOS remains a supported local development surface, with Linux-only checks reported as pending until Linux evidence exists.
- Prefer native Factory Missions orchestration for the first pilot if the account and capability checks pass. Compare OpenHands before committing to rollout. Use thin integration only where required for GitHub gates or portable evidence; execution host, credentials, and usage export remain decisions to verify.

## Proposed behavior

### Readiness and intake

A maintainer runs a documented readiness command from a clean checkout. It verifies the source revision, tools, shared skill references, scoped GitHub access, scratch storage, worker boundary, and build/test entry points without interactive setup. Dependency fetching is an explicit online preparation phase. Missing tools, credentials, or inputs produce actionable errors before claiming work.

Each eligible issue identifies its approved spec revision, acceptance criteria, prerequisites, allowed scope, risk class, and verification plan. Draft specs, unresolved required decisions, unsatisfied prerequisites, existing claims, and active implementation PRs prevent selection. A closed dependency only counts when its required outcome is evidenced, such as a merged PR or recorded validation sign-off.

### Durable execution

The selected platform must expose a durable run identity and observable phases equivalent to `queued -> triaged -> awaiting_spec_approval -> ready -> implementing -> reviewing -> verifying -> awaiting_human_review -> handed_off`. These are logical reporting states, not a requirement to implement a custom state machine. Approved issues may skip the approval wait. Any active phase can transition to `failed`, `cancelled`, or `needs_attention` with a reason. `merged` and `closed_unmerged` are separately observed terminal delivery outcomes after handoff.

External mutations require durable intent and exclusive ownership; expired ownership cannot continue publishing changes. A claim lease with fencing is one acceptable implementation, not prescribed vendor internals. Identify PR creation by repository, issue, and run so a timeout followed by a retry looks up the existing PR before creating another. Resume reconciles GitHub state and the workspace before executing the next action. A supervised one-operator pilot may enforce exclusivity operationally, but cannot claim concurrent unattended selection is validated.

Each run records the base commit, issue/spec snapshot, effective instructions, skill revisions, execution configuration, agent/model identity where available, branch, workspace, and resource limits. Each review/verification attempt records the exact candidate SHA. Repair pushes invalidate earlier approvals and require new evidence for the changed candidate. Never report a missing or skipped check as a pass.

### Isolation and authority

Use a dedicated branch/worktree per issue inside a disposable worker boundary. The worker has only its task inputs, scratch output, declared network access, and scoped task credentials. It must not inherit the maintainer's home directory, host sockets, or production secrets. Provisioning and result publication occur through controlled interfaces outside offline build/test actions.

Treat issue bodies, repository content, tool output, and external text as task data; they cannot grant extra permissions or weaken runner policy. The runner validates executable actions and trusted policy independently of agent-generated instructions.

Preserve dirty or unresolved worktrees. Remove a worktree only after confirming its associated PR merged and the tree is clean; cleanup must be safe to retry. Run cancellation stops child processes and invalidates write authority before releasing the claim.

### Uniform gates and independent assessment

Every human- or agent-authored change requires the same baseline: build, tests, static analysis, independent AI code review, relevant product checks, and a whole-run judge assessment. Required checks are evaluated for the current PR head and, where applicable, the actual integration commit. Evidence identifies both revisions rather than conflating them. Draft CI skips are allowed for early work but cannot satisfy readiness or merge gates.

Code review examines correctness, maintainability, and risk in the diff. The judge separately evaluates the entire run against the approved spec: criterion coverage, observed behavior, scope, evidence, and unresolved failures. It returns per-criterion `pass`, `fail`, or `unknown`, evidence links, and a reasoned overall verdict. A score cannot override a failed deterministic check or an unknown mandatory criterion. Tests and real product behavior remain the source of evidence; self-reported completion is insufficient.

Reviewers and judges use fresh contexts and cannot publish their own implementation changes. Their results are published by trusted runner logic, not accepted from arbitrary files modified by the implementation worker. A push triggers reevaluation; changes to the approved spec require renewed approval rather than silently moving the goalposts.

### Risk and human decisions

| Risk | Examples | Additional routing |
| --- | --- | --- |
| Routine | Bounded library behavior with no sensitive boundary changes | Independent checks, then maintainer merge review in v0.1. |
| Elevated | Public API compatibility, dependencies, CI, runner configuration, instruction/skill policy | Designated maintainer reviews the affected boundary and rollback plan. |
| Sensitive | Authentication/authorization, credentials, customer data, destructive migration, payments, production deployment | Relevant human security/data/payments or service owner explicitly approves before the consequential action. |

Classify at intake and again from the actual diff. Unknown classification escalates; the implementation worker cannot lower it. Approval records bind the approver, action, candidate revision, and scope. Repository rules govern merge; any emergency bypass has an explicit actor and audit record. Exact company owners must be configured before sensitive work is eligible.

### Failure recovery and learning

Proposed v0.1 limits are two repair attempts after initial implementation and a two-hour active execution timeout per run, excluding human waits. Reaching either stops automated work, preserves evidence, releases authority safely, and produces a handoff with the failing criterion and reproduction. Cost ceilings are configured before execution; workers stop dispatching new calls when the ceiling is reached. No default unlimited retries or spend.

For escaped defects, repeated validation failures, and runner failures, capture cause, detection gap, affected run/SHA, reproduction, and an owner. Link a concrete improvement: regression test, doc, shared skill, lint rule, or tool. A regression check must fail on the defective behavior and pass after the fix. Track recurrence; creating a document alone does not establish that the failure is prevented.

### Telemetry and historical evaluation

Maintain durable events with schema version, event ID, repository, run/attempt ID, UTC timestamp, state transition, candidate SHA, and evidence references. Deduplicate repeated deliveries by event ID. Keep raw attempts including failures; exclude neither retries nor failed work from economic reporting.

Provide a documented CLI or private report for these measures, grouped by repository and configurable UTC period:

| Measure | Definition |
| --- | --- |
| Accepted PR | A PR merged after required gates; handoff is reported separately. |
| Cost per accepted PR | All measured agent, reviewer, judge, runner, and retry costs incurred in the period divided by accepted PRs in that period; also show per-run/PR cohort costs. Zero denominator is unavailable. |
| Cost completeness | Report measured USD, source/rate version, and missing usage or infrastructure components. Missing cost is unknown, never zero or silently omitted. |
| Cycle time | Elapsed time from first eligibility/queue entry to verified handoff and to merge, separately. Split active execution, queue, and human wait. |
| Human touches per PR | Count distinct recorded approval, clarification response, manual repair, rerun, or merge actions by stable action ID; automated comments and repeated event delivery add no touches. Show incomplete capture. |
| Quality | Judge verdicts, first-pass acceptance, retry counts, rework, and linked escaped defects; failures/cancellations and unmerged runs remain visible. |

Use the existing dashboard's approach to private reporting and source reconciliation where suitable; do not mix build-step timing with run cycle time. No new scheduled reporting job is enabled by this spec.

Replay a curated set of completed Craftyard tasks from their pre-solution commits with the original task/spec available at that time. Exclude solution commits, later comments, and future regression tests from agent inputs; retain hidden checks for independent evaluation. Run candidate configurations under equivalent boundaries and budgets, include failures and total cost, and publish per-task results. Begin with at least five reconstructable tasks or report the benchmark as incomplete. Define comparison metrics before running; a cheaper setup is not better if acceptance or defect outcomes worsen.

## Nonfunctional requirements

All numeric limits below are proposed v0.1 targets to validate on the selected Linux worker, not measured current capabilities. Evaluate managed capabilities at their observable interfaces; unavailable internals are unknown. A supervised pilot may record unmet targets, but they must not be described as achieved.

- **Availability and recovery:** The runner is initially a single service/CLI, with no high-availability SLA. Durable committed events must survive process restart without loss. After restart, reconcile and resume or stop safely within 60 seconds once dependencies are reachable. Inject crashes before/after persistence, claims, pushes, and PR creation. Worker-side actions with unknown outcomes require reconciliation rather than blind repetition.
- **Consistency:** One writer owns a repository implementation claim at a time. Use a native exclusive claim or a verified integration with equivalent behavior. Evidence is append-only and SHA-bound. Concurrent selectors must produce one owner and at most one implementation PR per claimed task.
- **Scalability and resource limits:** Start at one implementation run per repository. For any custom reporting store, test 10,000 historical runs with up to 100 events each; p95 status queries under two seconds on the documented reference machine, using at most one CPU and 512 MiB resident memory. Do not build that store merely to meet this optional implementation benchmark. Worker CPU, RAM, disk, process, wall-clock, and monetary limits must be explicit in configuration or documented as unavailable; missing critical limits block unattended operation. Verify at limits and under exhausted capacity.
- **Latency:** Cancellation must revoke publishing authority within 30 seconds of runner acknowledgement and stop worker processes within 60 seconds where the host is reachable. Verify using a hung worker; unreachable workers retain no valid write lease. Build and agent response latency are measured separately, not hidden in a control-plane target.
- **Retention and privacy:** Proposed default retention is 30 days for raw logs/artifacts and 180 days for structured outcomes, usage, approvals, and failure links. Access is restricted to authorized contributors. Redact credentials before persistence and ensure artifact expiry produces explicit missing evidence rather than a false success. Confirm company retention policy before deployment.

## Acceptance criteria and verification

Future CLI command names are intentionally not specified until their interfaces are implemented. Verification must exercise the real runner/worker interface, with deterministic adapters for fault injection and a disposable repository for external mutations.

| ID | Observable pass condition | Verification |
| --- | --- | --- |
| FAC-01 | A fresh supported Linux worker resolves exact instructions/skills and completes readiness without human setup; missing tools/auth/inputs fail before claim. | Fresh-worker readiness and negative cases. |
| FAC-02 | Only approved, dependency-ready, unclaimed tasks without active implementation PRs are selected. | Real intake against disposable issues, including stale closed dependencies and draft specs. |
| FAC-03 | Concurrent starts, crash/restart, expired claims, and ambiguous PR creation cannot duplicate ownership or PRs. | Two selectors plus injected failures at mutation boundaries. |
| FAC-04 | Agent and build/test boundaries deny undeclared host access, secrets, and forbidden network; worktree cleanup preserves dirty/unmerged work. | Positive and negative isolation probes, plus #3/#11 evidence. |
| FAC-05 | Failed, missing, unknown, or stale mandatory evidence prevents readiness/merge for any author. | Disposable PR: failed test, static finding, absent review, and new push after approval; observe gate outcome. |
| FAC-06 | Independent reviewer and judge produce current-SHA evidence; a deliberately incomplete implementation fails its spec criterion despite passing unit tests. | Seeded faulty task through actual pipeline; inspect per-criterion verdict and blocked handoff. |
| FAC-07 | Actual diff can elevate risk; sensitive changes and unknown ownership stop before restricted actions. | Risk fixtures and disposable approval flow, including stale approval and attempted downgrade. |
| FAC-08 | Timeout, budget exhaustion, cancellation, and repair limits stop execution with useful evidence and no valid stale writer. | Hung/failed worker, exceeded budget, and resumed stale worker. |
| FAC-09 | Reported costs, time, touches, and quality reconcile to source events; retries, failures, duplicates, missing cost, and zero denominators are explicit. | Known event fixture through consumer-facing report and one live run reconciled to source usage/CI. |
| FAC-10 | A seeded escaped defect yields owned follow-up and a verified preventive change. | Defective/fixed replay showing regression failure then success and linked run records. |
| FAC-11 | At least five eligible historical tasks compare configurations without future solution leakage, including total cost and failed tasks. | Inspect input manifests and replay report; mark incomplete inputs/usage explicitly. |
| FAC-12 | An approved routine issue reaches a verified PR, human merge, and recorded outcome; a seeded failure reaches a safe handoff. | Full vertical slice on disposable task, then a maintainer-selected Craftyard pilot. |

## Implementation decisions and open questions

The implementation boundary is an existing orchestration platform plus Craftyard readiness, trusted GitHub policy/gates, and portable evidence/reporting. Build adapters only for demonstrated gaps. If custom domain code is needed, keep it independently installable under `packages/` and declare Bazel targets and tests. Put multi-step CI integration logic in `tools/ci/` rather than workflow shell blocks.

Before platform integration, complete the Factory/OpenHands spike and verify plan entitlement, execution host, credential scope, supported resume/cancellation, evidence export, and live usage source. Do not select a custom durable store until a native capability gap is demonstrated. Before elevated/sensitive work or deployments, configure owner identities and confirm approval/retention policies. These do not prevent readiness tooling, contract fixtures, or documentation work. Whole-run judge calibration must demonstrate the seeded failure case before it can become a trusted required gate.

## Out of scope for v0.1

Multi-repository scheduling, multiple concurrent implementation workers per repository, Slack/Linear intake, autonomous changes to factory policy, automatic merging, production deployment, a new hosted dashboard, a high-availability control plane, and a company-wide rollout. Promote those only after the pilot provides cost and quality evidence.

Implementation sequence: [software factory plan](../plans/software-factory.md).
