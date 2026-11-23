"""Read-only merge eligibility recommendation for one pinned Craftyard PR."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


POLICY = "craftyard-advisory-v1"
LANES = ("ci", "code_review", "end_to_end", "spec", "ownership")
ROUTINE = re.compile(
    r"packages/(kvdb|kvscale)/(src/[^/]+|tests)/[a-zA-Z0-9_]+\.py"
)
SHA = re.compile(r"[0-9a-f]{40}")
SKILL_REV = "149d7b21f4067765b82e67029730b42d228ef4b4"


def review_authority(path):
    name = path.rsplit("/", 1)[-1]
    return (name in {"CODEOWNERS", "AGENTS.md", "BUILD", "BUILD.bazel",
                     "WORKSPACE", "WORKSPACE.bazel", "MODULE.bazel", "MODULE.bazel.lock",
                     ".bazelrc", ".bazelignore", ".bazelversion", "pyproject.toml"}
            or name.endswith((".bzl", ".bazelrc"))
            or path.startswith((".github/", "tools/review/", "tools/ci/")))


def diff_paths(repo, base, head):
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", "-C", repo, *args])

    roots = git("merge-base", "--all", base, head).decode().splitlines()
    if len(roots) != 1:
        raise ValueError("ambiguous comparison base")
    raw = git("diff", "--raw", "--no-abbrev", "--no-renames", "--no-ext-diff",
              "--no-relative", "--ignore-submodules=none", "-z", roots[0], head, "--")
    fields = raw.split(b"\0")[:-1]
    changes = []
    if len(fields) % 2:
        raise ValueError("incomplete diff metadata")
    for meta, name in zip(fields[::2], fields[1::2]):
        old, new, _, _, status = meta.decode().split()
        changes.append((name.decode(), (old, new, status) in {
            (":000000", "100644", "A"), (":100644", "100644", "M")}))
    return changes


def evaluate(base, head, changes, evidence, *, path_rule=True):
    result = dict(base=base, head=head, policy=POLICY, advisory=True,
                  verdict="human review needed", reasons=[], evidence={})
    reasons = result["reasons"]
    binding = dict(base=base, head=head, policy=POLICY)
    if not changes:
        reasons.append("No reviewable diff.")
    for path, regular_edit in changes:
        if path_rule and (not regular_edit or not ROUTINE.fullmatch(path)):
            reasons.append(f"Outside routine feature scope: {path}")

    blocked = False
    for lane in LANES:
        record = evidence.get(lane) if isinstance(evidence, dict) else None
        if not isinstance(record, dict) or any(record.get(k) != v for k, v in binding.items()):
            reasons.append(f"{lane}: missing or stale evidence.")
            continue
        status = record.get("status")
        note, ref = record.get("reason"), record.get("ref")
        if not all(isinstance(v, str) and v.strip() for v in (note, ref)):
            reasons.append(f"{lane}: missing explanation or evidence reference.")
            continue
        result["evidence"][lane] = dict(status=status, reason=note, ref=ref)
        if status != "pass":
            reasons.append(f"{lane}: {note}")
            blocked |= status == "fail"
    if blocked:
        result["verdict"] = "blocked"
    elif not reasons:
        result["verdict"] = "auto-merge eligible"
        reasons.append("All five current evidence lanes passed.")
    return result


def compare(base, head, changes, records, review, report):
    """Compare security scope, never override the published baseline verdict."""
    lanes = evaluate(base, head, changes, records, path_rule=False)
    paths = {p for p, _ in changes}
    digest = hashlib.sha256(report).hexdigest()
    result = dict(skill_revision=SKILL_REV, report_sha256=digest,
                  routing="human review required", reasons=list(lanes["reasons"]))
    if not isinstance(review, dict) or any(review.get(k) != v for k, v in
            dict(base=base, head=head, policy=POLICY, skill_revision=SKILL_REV,
                 report_sha256=digest).items()) or not report.strip():
        result["reasons"].append("Missing, stale or mismatched differential review.")
        return result
    for key in ("findings", "limits", "reviewed_paths"):
        values = review.get(key)
        if not isinstance(values, list) or not all(isinstance(x, str) and x.strip() for x in values):
            result["reasons"].append(f"Missing or malformed {key}.")
            return result
    result.update(findings=review["findings"], limits=review["limits"])
    if any(review_authority(p) for p in paths):
        result["reasons"].append("Changes to review authority require a person.")
    elif not paths or set(review["reviewed_paths"]) != paths:
        result["reasons"].append("Reviewed paths do not match the complete PR diff.")
    elif review.get("risk") != "LOW" or review.get("complete") is not True or \
            review["limits"] or review["findings"]:
        result["reasons"].append("Differential review is not complete, low risk and free of findings.")
    elif lanes["verdict"] == "auto-merge eligible":
        result["routing"] = "no additional human review needed"
        result["reasons"].append("Pinned low-risk review covers the full diff.")
    return result


def unique_fields(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate evidence field: {key}")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--review-record", type=Path)
    parser.add_argument("--review-report", type=Path)
    args = parser.parse_args()
    if not all(SHA.fullmatch(v) for v in (args.base, args.head)):
        parser.error("base and head must be full lowercase commit SHAs")
    changes, records, errors = [], {}, []
    try:
        changes = diff_paths(args.repo, args.base, args.head)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        errors.append(f"Cannot read diff: {exc}")
    try:
        records = json.loads(args.evidence.read_text(), object_pairs_hook=unique_fields)
    except (OSError, ValueError) as exc:
        errors.append(f"Cannot read evidence: {exc}")
    result = evaluate(args.base, args.head, changes, records)
    result["reasons"].extend(errors)
    if args.review_record or args.review_report:
        try:
            if not args.review_record or not args.review_report:
                raise ValueError("Both review record and original report are required.")
            review = json.loads(args.review_record.read_text(), object_pairs_hook=unique_fields)
            result["shadow"] = compare(args.base, args.head, changes, records, review,
                                       args.review_report.read_bytes())
        except (OSError, ValueError) as exc:
            result["shadow"] = dict(routing="human review required", reasons=[str(exc)])
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
