"""Publish an existing session's pinned review. Never invokes a model or Actions."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from eligibility import SHA, diff_paths, unique_fields
from pilot_github import run
from premerge import REPO, classify


def publish_session(pr, repo, raw, *, gh=subprocess.check_output, send=run):
    record = json.loads(raw, object_pairs_hook=unique_fields)
    meta = json.loads(gh(["gh", "pr", "view", str(pr), "-R", REPO, "--json",
                          "baseRefOid,headRefOid,reviewDecision,state"]))
    base, head = meta["baseRefOid"], meta["headRefOid"]
    if (meta["state"] != "OPEN" or not SHA.fullmatch(base) or not SHA.fullmatch(head)
            or record.get("base") != base or record.get("head") != head):
        raise ValueError("Closed PR or stale report. Recheck the published revision.")
    paths = [p for p, _ in diff_paths(repo, base, head)]
    # The skill explicitly omits private paths from incomplete reports.
    opinion = ("review" if record.get("complete") is False else
               classify(dict(base=base, head=head, paths=paths), raw))
    publisher = int(gh(["gh", "api", "user", "--jq", ".id"]))
    comparison = dict(advisory=True, base=base, head=head, reviewer_opinion=opinion,
                      report_sha256=hashlib.sha256(raw).hexdigest(),
                      outstanding_review=meta["reviewDecision"] not in ("", None, "APPROVED"))
    return send(pr, comparison, publisher, set(), publish=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pr", type=int)
    parser.add_argument("report", type=Path, help="Trusted skill result, not candidate content")
    parser.add_argument("--repo", type=Path, required=True, help="Clone with both pinned commits")
    args = parser.parse_args()
    print(json.dumps(publish_session(args.pr, args.repo, args.report.read_bytes())))
