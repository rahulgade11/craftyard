# Optional hosted differential review

**Off by default. Enabling export sends private PR changes and surrounding
repository text to OpenAI.** GitHub Actions runs this on the trusted `main`
SHA, not as a head-bound check. The classifier still only classifies; only the
separate reviewer calls OpenAI. The writer posts an issue comment on the PR,
never a GitHub review, approval or merge. Do not make either job a required
PR-head check. Leave the unrelated Factory pilot off.

## Owner setup (not performed by this change)

1. Confirm authority to export the code, provider retention terms, project
   billing and budget. ChatGPT subscription access is not API billing. Use a
   dedicated API project and a restricted key for chat completions only.
   Set model/rate limits and spend alerts with an operator cutoff. Alerts are
   not hard spending caps. One eligible request makes at most one call, no
   automatic retry, at most 80,000 ASCII-encoded packet bytes and 1,800 output
   tokens. The model is pinned to `gpt-4.1-mini-2025-04-14`.
2. Restrict the `openai-advisory` Actions environment to trusted `main`,
   require owner approval, and place `OPENAI_ADVISORY_KEY` **only there**.
   Never put the key in repository files, prompts, GitHub variables or logs.
   The publisher does not enter that environment. Its `issues: write` is
   solely for ordinary comments; it has no PR-write or contents-write grant.
3. Authorize only an inspected packet. From the **trusted tools checkout**,
   import `review_packet` with `PYTHONPATH=tools/ci`. In a private local
   inspection session call `p = review_packet.packet(object_repo, binding)`,
   with the two commit objects present and `binding` containing `repo`
   (`rahulgade11/craftyard`), positive integer `pr`, and the full `base`,
   `head` and `policy` SHAs (`policy == base`). Inspect **all** values in `p`,
   including deleted lines, callers/tests and specs, for credentials, sensitive
   content and export rights. Do not log or upload the packet. If acceptable,
   set repository variable `OPENAI_ADVISORY_EXPORT_SHA256` to
   `review_packet.digest(p)` **before the event**. There is no wildcard or
   detector assumed to recognize arbitrary embedded secrets. Any changed pin
   or packet needs new approval. Never copy authorization from PR content.
4. Set repository variable `OPENAI_ADVISORY_ENABLED=true` to opt in. The
   optional `OPENAI_ADVISORY_LOW_POLICY=prose-whitespace-v1` explicitly permits
   no-additional-human routing only for trailing-space changes in existing
   `docs/*.txt` prose, exact reviewed paths, a complete LOW model recommendation,
   no findings and no limitations. Without it, **all** recommendations require
   a person. All code and mixed edits require a person even with it.
5. To stop, unset the enable/export variables and cancel outstanding runs;
   disable the workflow or place `hold` on the PR to block live rechecks.
   Revoke/rotate the key in the API project and environment if needed. A
   request already sent cannot be recalled. No settings are changed by these jobs.

## What is actually evidenced

Only `REQUEST` and `INVALIDATE+REQUEST` from a successful first-attempt
checkpoint dispatch. A separate workflow verifies the completed classifier
attempt and its checkpoint job via the Actions API. Failure or cancellation
of the later report cannot undo an independently verified successful checkpoint;
a missing, failed or cancelled checkpoint cannot dispatch. Waiting for its environment
approval does not hold the classifier lock. Only the publisher serializes
comment writes for a PR. Before export and publication it checks live PR pins,
hold and workflow state and walks the classifier ledger back to the originating
run ID (first attempt only). Later `SKIP` checkpoints with the identical active
snapshot preserve the request. Invalidation or replacement, even at identical
SHAs after a hold/release, retires it. A visible gap, ambiguous checkpoint,
in-progress same-PR attempt, or history beyond ten pages withholds the action.
Before export the helper reads a diff rendered from sorted tree entries and raw
blobs (not checkout-specific Git diff settings). Recompute any pre-change
export digest before opting in. The packet includes the canonical diff,
full old/new changed file text, sibling package/tool Python sources and tests,
README and spec context. No candidate checkout, executable, dependency install,
tool calls, packet artifact or model transcript. Unsupported topology, large
changes, binary content or unusual modes are withheld, never truncated to pass.
Cross-package or external context is not guaranteed. Findings are bounded
reason codes with file/line locations, not arbitrary model prose.

The owner digest authorizes exact source bytes. The trusted dispatcher adds
the originating classifier run ID to the provider packet; the provider must
echo the digest of **that** packet. Evidence, comment identity and replay checks
are specific to the original request, not just the PR revision.
Reviewer output is passed through a job output to the publisher and validated
against a freshly reconstructed approved packet, exact revision, model, all
paths and allowed field types/values. Missing/invalid provider output yields
human-required, explicitly **not** a completed review. A failed job, stale
snapshot, disabled workflow or uncertain comment readback is not a pass.
Check the run summary and the bot-authored revision-specific comment. A
duplicate signal skips; a replay of an identical publication reuses the same
comment and retains its original run link, even on a distinct run ID.
Conflicting prior content is not overwritten. No selective reruns or
automatic retry after an ambiguous POST. If reporting fails, seek human review.

History checks use GitHub's visible Actions history, not a tamper-proof audit log.
Checks immediately before and after publication limit races; GitHub does not
offer a comment POST conditional on PR head. Comments are historical and
apply only to their printed pins. The run and comment are advisory, not proof
of passing CI, owner approval, E2E, black-box review, or merge eligibility.
