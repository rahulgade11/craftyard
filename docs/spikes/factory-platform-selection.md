# Factory Missions vs open-source execution spike

Status: Documentation review and local preflight completed on 2026-11-22; live agent comparison pending. No model calls, purchases, or deployments were made. Related: [requirements](../specs/software-factory.md), [plan](../plans/software-factory.md).

## Decision to test

Prefer buying/adopting orchestration over building it. Factory Missions is the first managed candidate; OpenHands is the open-source comparison. The current recommendation is provisional until a live Craftyard task passes. Open-source software still incurs inference, execution, hosting, and maintenance costs.

## Official-source findings

### Factory

Missions documents collaborative planning, milestone worker coordination, existing skills/AGENTS.md inheritance, validation workers, and headless `droid exec --mission -f mission.md`. CLI entry is `/missions` (also `/mission`). Validation settings can skip scrutiny or user testing, so their presence alone is not a required GitHub gate. Repository-specific evidence and enforcement still need verification. Sources: [overview](https://docs.factory.com/missions/overview), [reference](https://docs.factory.com/missions/reference), [planning](https://docs.factory.com/missions/planning).

Current public prices are Free with bring-your-own inference, Pro $20/month, Plus $100/month, Max $200/month; Teams is $60/month per team plus $40/month per individual, up to 10 seats. The individual usage page says Missions requires Extra Usage enabled; credits have a $10 minimum. It does not establish this account's Mission entitlement. The February launch article says Max/Enterprise; do not infer current account access from launch terms or assume Pro guarantees Missions. Check the actual account before paying. Sources: [pricing](https://factory.com/pricing), [individual usage](https://docs.factory.com/pricing/individuals), [launch announcement](https://factory.com/news/missions).

Start by checking the existing Free account and inference connection. If unavailable, verify the lowest eligible tier in the account before upgrading. Pro is the first paid tier to investigate, not a verified entitlement. Increase usage tier only after measuring a representative mission. No unlimited Extra Usage, auto-top-up, or Max upgrade is authorized by this document.

#### Compute, sandboxing, and worker isolation

These mechanisms address different boundaries; starting a fresh agent conversation does not by itself create a clean machine or restrict host access.

| Component | Boundary or lifecycle |
| --- | --- |
| Droid worker | Agent execution and conversation context; not an execution sandbox by itself. |
| Mission | Coordinates workers and validation; its selected compute and sandbox policy determine execution boundaries. |
| Built-in sandbox | Factory documents `per-command` and `whole-process` modes with filesystem access rules and network controls. Verify the enabled mode and effective policy on the chosen runtime. |
| Environment-backed Mission workers | Where offered, select a Ready Environment in the worker-machine chooser or Mission defaults. Workers use separate instances based on the prepared baseline. Availability and compute policy must be checked for the actual account. |
| Persistent Droid Computer | Retains files, installed packages, services, and configuration across sessions. Reusing it does not reset the machine; later Environment rebuilds do not replace its existing state. |

Sources: [sandbox controls](https://docs.factory.com/enterprise/llm-safety-and-agent-controls#sandboxing), [Mission compute and Environment instances](https://docs.factory.com/environments/run-droids#configure-mission-compute), [persistent Computers](https://docs.factory.com/droid-computers/overview).

For the Craftyard pilot, prefer separate Environment-backed worker instances when available, dedicated branches/worktrees, scoped task credentials, and enforced filesystem/network rules. If that compute is unavailable, evaluate an explicitly isolated local container or VM and record the actual boundary. Worktrees separate edits, not host credentials, processes, or network. Neither separate instances nor fresh contexts alone proves that our full isolation requirement is satisfied. This is a proposed pilot configuration, not a tested account capability.

Environment instance changes do not update the baseline snapshot. Publish a branch or save authorized durable artifacts before another instance needs the output. A new worker must receive explicit revision/evidence references rather than relying on another worker's disk. Persistent Computer reuse and fresh Environment launches must be reported as different lifecycle choices. Source: [instance state and persistence](https://docs.factory.com/environments/run-droids#run-multiple-droids-in-parallel).

**Live verification remains pending.** Record worker/instance IDs, workspace/base revisions, sandbox enabled state/mode, filesystem and egress rules, and permitted credential scope without secret values. Use disposable canaries and positive controls to verify allowed baseline inputs remain readable, undeclared host inputs are inaccessible, forbidden egress is blocked, and separate workers do not share working-tree mutations. Then compare a fresh Environment launch with persistent Computer reuse to establish what state survives. Preserve the distinction between agent-process isolation and the existing Linux Bazel action sandbox checks. Do not report product documentation or successful Bazel CI as a live Mission isolation test.

### OpenHands

The current main repository is Agent Canvas, a self-hosted control center with local/remote/container backends and support for multiple coding agents. Its README offers a Docker sandbox and persistent state; the direct-host route requires Node 24+ and `uv`. The observed image tag is `ghcr.io/openhands/agent-canvas:1.43.0`; resolve a digest before the live run. Choose a disposable project-only mount, not the developer home. Source: [current README](https://github.com/OpenHands/OpenHands/blob/main/README.md).

The SDK provides agents/conversations/workspaces; its observed package version is 1.63.1 and requires Python 3.12+. Automation is a separate beta service owning schedules, webhooks, dispatch, and history. These are building blocks, not verified parity with Missions' project planning/validation. Sources: [SDK](https://github.com/OpenHands/software-agent-sdk), [SDK package metadata](https://github.com/OpenHands/software-agent-sdk/blob/main/openhands-sdk/pyproject.toml), [automation](https://github.com/OpenHands/automation), [automation MIT license](https://github.com/OpenHands/automation/blob/main/LICENSE).

### mini-SWE-agent

SWE-agent's maintainers recommend mini-SWE-agent going forward. The successor is MIT-licensed, supports local/container execution, and requires Python 3.10+. Use it only as an optional issue-execution baseline: it does not establish a complete factory control plane. Sources: [maintainer recommendation](https://github.com/SWE-agent/SWE-agent), [mini-SWE-agent](https://github.com/SWE-agent/mini-swe-agent), [package metadata](https://github.com/SWE-agent/mini-swe-agent/blob/main/pyproject.toml), [quickstart](https://mini-swe-agent.com/latest/quickstart/).

## Comparison before live tests

`Documented` means an official source describes it, not that this spike tested it.

| Capability | Factory Missions | OpenHands stack | mini-SWE-agent |
| --- | --- | --- | --- |
| Project decomposition/milestones | Documented | Evaluate native support; do not assume parity | Not established; execution baseline |
| Worker execution | Documented | Documented | Documented |
| Milestone scrutiny/product validation | Documented; verify real artifact/gate | Evaluate composition and setup effort | Requires an external process |
| Existing Craftyard skills | Documented inheritance; verify resolved revisions | Verify actual instruction/skill loading | Verify explicit context integration |
| Isolated execution | Sandbox modes and separate Environment-backed instances documented; verify effective runtime policy and lifecycle | Container route documented; probe it | Environment-dependent; probe it |
| Restart/cancel/budget guarantees | Test exact installed behavior | Test exact deployed components | Test limits; outer orchestration remains |
| GitHub required gates/risk ownership | Craftyard responsibility | Craftyard responsibility | Craftyard responsibility |
| Cost/touch/evidence export | Verify export and completeness | Verify SDK/service output and integration effort | Verify trajectory/usage plus outer reporting |

## Completed preflight and environment limits

In this execution surface, Python is 3.9.6 on Darwin. `droid`, `docker`, `podman`, `uv`, `bazelisk`, Python 3.11, and Python 3.12 were absent from PATH; `openhands` and `minisweagent` were not importable. Initial absolute-path checks did not exhaust the machine's tool locations. PR preparation subsequently found Bazelisk and GitHub CLI in `~/.local/bin`, plus a cached Bazel binary and dependencies. This corrects the initial assumption that those two tools were unavailable; it does not make Droid or a container runtime available.

A timed Python HTTPS request to `https://pypi.org/pypi/mini-swe-agent/json` failed with `URLError` / DNS resolution error; a later shell Git fetch likewise could not resolve GitHub. Browser-backed official documentation and connected GitHub retrieval worked. The system Python cannot satisfy either OSS package's current Python requirement; Bazel's managed Python is a separate toolchain. No installation or live model execution was attempted after these prerequisite failures. Live coding, recovery, latency, and cost results are **unknown**, not failed quality scores.

## Bounded live protocol

1. **Prepare:** Use a machine with reachable package/model services, Docker or a verified isolated Linux worker, and Bazelisk. Check `droid --version`, `droid exec --help`, `/limits`, account Mission entitlement, and inference access. Install selected versions only in the spike environment. Record image digest/CLI/package/model versions. Do not expose secret values in the record.
2. **Use equal inputs:** Create separate clean workspaces from Craftyard base `fd1172060a4bb2eabfe9316275e95f6bf1f725b4`. Give both candidates the [same readiness task](factory-readiness-task.md), repo instructions, skill revisions, and declared tool access. Keep held-out checks outside worker inputs. This task is a diagnostic slice, not a benchmark of five historical PRs.
3. **Set bounds:** Propose one 60-minute execution per candidate and at most two repairs. Before paid inference, set an explicit permitted incremental dollar ceiling and confirm the platform can enforce it or use a supervised stop. These are proposed test bounds, not newly approved spend. Record setup time separately from execution. Never run both candidates on the same writable workspace.
4. **Run Factory:** Start a fresh Droid session, invoke `/missions`, supply the brief, inspect and approve its features/validation plan, and run. Explicitly choose and record worker compute plus effective sandbox policy using the isolation checks above; a fresh session is not proof of a fresh machine. For a previously approved headless brief, the documented entry is `droid exec --mission -f <approved-brief>`; check the installed CLI first. Keep scrutiny/product validation enabled. Do not auto-merge or push to main.
5. **Run OpenHands:** Use its documented container-backed path with only the disposable project mounted. Supply the identical brief and verify it loads the same instruction/skill inputs. Record any extra coordination/validator code needed; do not hide integration effort or expand the test into building a platform.
6. **Exercise recovery:** Pause and resume once during execution. Then restart the relevant process and inspect persisted state before resuming; do not assume pause proves crash recovery. Observe duplicate work/PR behavior, stale write authority, and cancellation separately. Use only disposable outputs for fault injection.
7. **Evaluate independently:** Run documented Bazel checks, black-box readiness cases, and a deliberately broken verification case. Check the candidate commit, criterion coverage, unknowns, and actual blocked handoff. A worker's self-report is not the result. Verify Linux boundary evidence separately from local macOS results.
8. **Record and decide:** Export native IDs/artifacts, usage sources and completeness, setup/active/wait time, human touches, retries, gate outcomes, and recovery evidence. Use the worksheet below. Do not create a live implementation PR until its scope and issue linkage are established.

## Evidence worksheet

For each candidate record: task/base SHA; candidate SHA; platform/CLI/package/container digest; model/inference route; skill/spec hashes; actual commands; run/attempt IDs; worker/instance IDs and fresh/persistent lifecycle; effective sandbox policy and isolation-probe results; setup minutes; active/wait minutes; human actions; initial and final criterion verdicts; validation artifacts; restart/cancel behavior; measured USD and missing components; repairs; limitations; operator maintenance estimate. Never put credential tokens or API keys in these artifacts.

| Result | Factory | OpenHands |
| --- | --- | --- |
| Preflight in this session | Blocked: CLI/runtime unavailable | Blocked: container/runtime unavailable |
| Task acceptance | Not run | Not run |
| Failed check blocks handoff | Not run | Not run |
| Worker/host isolation and state lifecycle | Not run; documented controls only | Not run |
| Crash/resume and cancellation | Not run | Not run |
| Incremental usage cost | Unknown; no calls made | Unknown; no calls made |
| Decision | Leading managed candidate | Primary OSS comparison |

## Exit criteria

Adopt Factory for the first pilot if entitlement and bounded usage are clear, the task succeeds, and recovery/evidence/gate tests pass with less operating effort. Prefer OpenHands if it passes the same tests and its control/portability benefits justify hosting and integration effort. If quality passes but a critical control is unknown, allow only a clearly supervised pilot. Build custom orchestration only for a specific blocking gap demonstrated in both candidates. After two bounded candidate trials, decide or record the concrete blocker; do not extend this into an indefinite platform survey.
