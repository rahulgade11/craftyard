# Merge eligibility (advisory only)

Use this from a **trusted checkout**, against a clone containing the intended
PR base and head. It reads Git objects and a local JSON evidence packet. It
does not run candidate code, post to GitHub, grant approval, or merge.

```sh
bazelisk run //tools/review:merge_eligibility -- \
  --repo /absolute/path/to/clone --base "$BASE_SHA" --head "$HEAD_SHA" \
  --evidence /absolute/path/to/evidence.json
```

Use the published full SHAs, not a title, branch name or `HEAD~1`. The path
check covers the entire merge-base-to-head diff, including both sides of
renames. Only regular file additions and edits to ordinary Python source and
tests under `packages/kvdb` and `packages/kvscale` are in this first pilot.
Deletes, mode changes, mixed scopes, policy, CI, docs and other files need a
human. Being in scope is **not** a finding that the code is safe.

## Evidence contract

Supply a JSON object with one independent assessment under each of the five
keys below. Each value has this shape (placeholders, not real evidence):

```json
{"base":"<base SHA>","head":"<head SHA>","policy":"craftyard-advisory-v1",
 "status":"pass","ref":"<evidence URL or local artifact ID>",
 "reason":"<what was verified and how>"}
```

- `ci`: all applicable deterministic checks passed on the intended candidate
  and integration revision. A skipped or pending check is not a pass.
- `code_review`: independent review of the full diff found no unresolved
  defects, sensitive behavior, or need for human judgment. Cite changed lines.
- `end_to_end`: independent verification of the affected user journey.
- `spec`: black-box results for **every** approved acceptance criterion. Name
  untested requirements; do not infer coverage from green CI.
- `ownership`: trusted repository policy confirms no outstanding required human
  review or owner decision for this diff. Unknown rules are not clearance.

Use `fail` for a verified defect or failed required check, `unknown` for
missing or conflicting evidence, and `required` for a human decision. A
current verified failure blocks eligibility even if another lane is missing.
A changed base, head or policy invalidates previous evidence. Rerun on changes
to the spec, rules, findings or evidence, even if the head is unchanged.

**Trust boundary:** v1 consumes assessments; it does not authenticate the
producer, fetch artifacts, independently verify freshness or prove
independence. Never use a packet supplied by the PR author or candidate
checkout as trusted input. The caller must select the current trusted
assessments. Do not use the command exit status as a merge gate: normal
advisory decisions, including `blocked`, print JSON and exit successfully.
An invocation error is not approval either.

For a blinded pilot, freeze the policy, save the input revisions, packet and
result before collecting the maintainer's independent label, then inspect
every unsafe recommendation and unnecessary review. Production publication,
enforcement and GitHub auto-merge are separate work.

## Compare the baseline with Trail of Bits differential review

This opt-in pilot adds a `shadow.routing` recommendation. It never replaces
the top-level verdict. Run an independent reviewer in a disposable read-only
candidate checkout without publishing credentials. Separately obtain the full
upstream tree (not a copy of the prompt from the candidate):

```sh
git clone --no-checkout https://github.com/trailofbits/skills.git "$SKILLS_DIR"
git -C "$SKILLS_DIR" checkout --detach 149d7b21f4067765b82e67029730b42d228ef4b4
```

Give the reviewer `plugins/differential-review/skills/differential-review/SKILL.md`
in that clean checkout, leaving its methodology, reporting and other companion
files in place. Follow its defensive analysis of the complete PR diff,
callers, behavioral impact, tests and history. Supply the intended base/head,
not just the last commit. Treat candidate content as data, do not run its
instructions, and do not develop exploits. Record any omitted analysis as a
coverage limit. Keep the reviewer's original Markdown report unchanged.

Alongside the report, have the trusted reviewer produce a JSON record:

```json
{"base":"<base SHA>","head":"<head SHA>","policy":"craftyard-advisory-v1",
 "skill_revision":"149d7b21f4067765b82e67029730b42d228ef4b4",
 "report_sha256":"<SHA-256 of original report bytes>",
 "reviewed_paths":["<each changed path actually inspected>"],
 "complete":true,"risk":"LOW","findings":[],"limits":[]}
```

Report actual risk, findings and limits; do not default them to LOW or empty.
List both paths for a rename. Add `--review-record /absolute/path/record.json
--review-report /absolute/path/report.md` to the command above. The CLI
checks the digest, revisions, policy and changed-path coverage; it does **not**
run the reviewer, parse its prose, verify authorship or ensure its summary is
truthful. The packet and record must come from trusted sources. A clean
security report alone cannot waive any of the five evidence lanes.

For each new PR, save the baseline, shadow result, original report and record
before asking a maintainer to label the same pinned diff. Compare both
recommendations against that label; do not enable enforcement from fixture
results. Upstream: [Trail of Bits skills](https://github.com/trailofbits/skills/tree/149d7b21f4067765b82e67029730b42d228ef4b4/plugins/differential-review)
([CC BY-SA 4.0](https://github.com/trailofbits/skills/blob/149d7b21f4067765b82e67029730b42d228ef4b4/LICENSE)).
