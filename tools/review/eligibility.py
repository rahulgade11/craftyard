"""Read-only merge eligibility recommendation for one pinned Craftyard PR."""

import argparse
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


def diff_paths(repo, base, head):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])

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


def evaluate(base, head, changes, evidence):
    result = dict(base=base, head=head, policy=POLICY, advisory=True,
                  verdict="human review needed", reasons=[], evidence={})
    reasons = result["reasons"]
    binding = dict(base=base, head=head, policy=POLICY)
    if not changes:
        reasons.append("No reviewable diff.")
    for path, regular_edit in changes:
        if not regular_edit or not ROUTINE.fullmatch(path):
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
            blocked |= status == "fail" and lane != "ownership"
    if blocked:
        result["verdict"] = "blocked"
    elif not reasons:
        result["verdict"] = "auto-merge eligible"
        reasons.append("Routine feature diff; all five current evidence lanes passed.")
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
    args = parser.parse_args()
    if not all(SHA.fullmatch(v) for v in (args.base, args.head)):
        parser.error("base and head must be full lowercase commit SHAs")
    try:
        changes = diff_paths(args.repo, args.base, args.head)
        records = json.loads(args.evidence.read_text(), object_pairs_hook=unique_fields)
        result = evaluate(args.base, args.head, changes, records)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        result = dict(base=args.base, head=args.head, policy=POLICY, advisory=True,
                      verdict="human review needed", reasons=[f"Cannot evaluate: {exc}"],
                      evidence={})
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
