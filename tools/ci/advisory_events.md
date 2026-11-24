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
if the revision moved again, use the returned state to retry. No workflow
invokes this module. Decisions do not publish, approve, or merge anything.
