# Offline advisory event classification

`advisory_events.classify(snapshot, previous)` returns a decision and the next
state for one repository/PR. Supply the **current** trusted snapshot after an
event, not the event's potentially stale payload. Use canonical repository and
PR identifiers, exact base and head revisions, and a trusted policy revision.
Keep state transitions in order per PR. No state is stored by the helper.

Opening a ready PR, reopening it, leaving draft, or lifting a hold requests an
assessment. A request is not a completed review. Duplicate observations skip.
Closing, drafting, or holding a PR invalidates any outstanding assessment and
otherwise skips. Changing base, head, or policy invalidates the prior request
first; the invalidated revision is in the previous state. After processing the
invalidation, pass the returned state and a fresh snapshot with `reassess=True`.
Only a still-matching eligible pending revision gets the replacement request;
if the revision moved again, use the returned state to retry.

## Hosted observations

The no-permission signal job for PRs targeting `main` only emits snapshot
metadata. A separate `workflow_run` job checks out its exact default-branch
SHA, never the PR. The `hold` label (case insensitive) suspends requests.
The job compares the signal with two GETs of the live PR. It recovers prior
state from successful checkpoint jobs of this default-branch classifier,
not from titles, comments, PR files, or artifacts supplied by the PR. Any
current signal can be the first observation, even if opening was superseded.
The classifier must account for consecutive run numbers back to a committed
checkpoint, workflow run 1, or a run strictly older than the PR. A missing
run, truncated history, or success with no checkpoint is not a fresh start.

Classification proposes a transition privately to downstream jobs. Only a
successful checkpoint job commits its pinned state and decision; a cancelled
checkpoint is not a request. The report job requires that commit. If reporting
is cancelled afterward, the named checkpoint still identifies the decision and
the next duplicate observation skips. By default no assessment is dispatched.
The separate [OpenAI advisory integration](openai_advisory.md) can consume
committed requests only when explicitly enabled by an owner.

`Classify PR snapshot (not code review)` reports decisions for the printed
pins only. Its success is **not** a PR-head check, an assessment, an approval,
or merge evidence. Do not require it in branch protection. Events can coalesce;
a base or policy advance without a PR event is observed only on the next
matching signal. A GitHub rerun of the classifier is not a new observation.

**Hosted acceptance, for an authorized publisher:** `workflow_run` needs the
workflow on the default branch. An implementation PR alone cannot prove it.
The hosted trial is deferred until after merge. When authorized, use a
disposable PR with the optional pilot off. Open a draft PR; wait for the
checkpoint and report jobs and record
run URLs, summaries and pins after each change. Expect skip, then request on
ready, skip on a title edit, invalidate then request on a new head, invalidate
on `hold`, request on removal, invalidate on close, and request on reopen.
Advance disposable main, then edit the PR title: expect invalidate then request
for the new base/policy. Rapid updates may fail as superseded; no successful
summary may claim the superseded snapshot is a review. Verify the checkout
SHA, read-only permissions and absence of comments, reviews and enrollment.
Until this trial runs, leave hosted acceptance pending.
