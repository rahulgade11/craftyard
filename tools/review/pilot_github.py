"""Publish one trusted revision's pilot result, or read maintainer feedback."""

import argparse
import json
from pathlib import Path
import re
import subprocess

from pilot_comment import feedback, recommendation


def api(path, *, pages=False, body=None):
    cmd = ["gh", "api", path]
    if pages:
        cmd.extend(["--paginate", "--slurp"])
    if body is not None:
        cmd.extend(["--method", "POST", "--input", "-"])
    data = json.loads(subprocess.check_output(
        cmd, input=json.dumps(body).encode() if body is not None else None))
    return [item for page in data for item in page] if pages else data


def run(pr, comparison, publisher, maintainers, *, publish, request=api):
    prefix = "repos/rahulgade11/craftyard"
    pull = f"{prefix}/pulls/{pr}"
    ref = request(pull)
    def current(obj):
        return obj["state"] == "open" and obj["base"]["sha"] == comparison["base"] and \
            obj["head"]["sha"] == comparison["head"]
    if not current(ref):
        raise ValueError("Superseded or closed PR; no action.")
    files = request(pull + "/files?per_page=100", pages=True)
    paths = ([f[k] for f in files for k in ("filename", "previous_filename") if k in f]
             if len(files) == ref["changed_files"] else [])
    body = recommendation(pr, comparison["base"], comparison["head"], paths, comparison)
    comments = f"{prefix}/issues/{pr}/comments"
    matches = [c for c in request(comments + "?per_page=100", pages=True)
               if c["user"]["id"] == publisher and c["body"] == body]
    if len(matches) > 1:
        raise ValueError("Duplicate matching comments; reconcile before counting votes.")
    if not matches:
        if not publish:
            return dict(status="not published")
        if not current(request(pull)):
            raise ValueError("Revision changed; no action.")
        new = request(comments, body={"body": body})
        if new["user"]["id"] != publisher:
            raise ValueError("Unexpected publisher identity; check credentials.")
        return dict(status="published", comment_id=new["id"])
    comment_id = matches[0]["id"]
    votes = request(f"{prefix}/issues/comments/{comment_id}/reactions?per_page=100", pages=True)
    return dict(status="existing", comment_id=comment_id, feedback=feedback(votes, maintainers))


def history(pr, publisher, maintainers, request=api):
    """Read votes from earlier revisions, including after the PR closes."""
    root = "repos/rahulgade11/craftyard/issues"
    rows = []
    for c in request(f"{root}/{pr}/comments?per_page=100", pages=True):
        if c["user"]["id"] != publisher:
            continue
        match = re.match(
            rf"<!-- craftyard-review-pilot:v1:{pr}:([a-f0-9]{{64}}) -->\n"
            r"\*\*Trail of Bits pilot: (human review required|no additional human review needed)"
            r"\.\*\* [^\n]+\n\nBase `([a-f0-9]{40})` · Head `([a-f0-9]{40})`\n", c["body"])
        if match:
            assessment, verdict, base, head = match.groups()
            votes = request(f"{root}/comments/{c['id']}/reactions?per_page=100", pages=True)
            rows.append(dict(pr=pr, comment=c["id"], assessment=assessment,
                             base=base, head=head, recommendation=verdict,
                             feedback=feedback(votes, maintainers)))
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pr", type=int)
    p.add_argument("comparison", nargs="?", type=Path)
    p.add_argument("--publisher-id", type=int, required=True)
    p.add_argument("--maintainer-id", type=int, action="append", required=True)
    p.add_argument("--publish", action="store_true", help="Post only if not already present")
    args = p.parse_args()
    if args.comparison:
        result = run(args.pr, json.loads(args.comparison.read_text()), args.publisher_id,
                     set(args.maintainer_id), publish=args.publish)
    elif not args.publish:
        result = history(args.pr, args.publisher_id, set(args.maintainer_id))
    else:
        p.error("--publish needs a comparison packet")
    print(json.dumps(result))
