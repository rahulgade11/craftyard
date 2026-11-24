"""One normal merge request after revision-bound checks; candidate blobs are data only."""

from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlencode

from dependency_gate import BOT, MANIFESTS, WORKFLOW, git, library_update

REPO = "rahulgade11/craftyard"
ROOT = f"repos/{REPO}"
WORKFLOW_ID = 425333360
CHECKOUT = "actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683"
SHA = re.compile("[0-9a-f]{40}")
ACTION = re.compile(r"(\s*(?:- )?uses: [\w./-]+@)([0-9a-f]{40})(\s*(?:# v[\d.]+)?\n?)")
ACTION_FILES = {
    ".github/workflows/build-duration-dashboard.yml",
    ".github/workflows/dependency-report.yml",
    ".github/workflows/premerge-review.yml",
    ".github/workflows/dependency-enrollment.yml",
}


class Hold(Exception):
    """Known ineligible or superseded event; never a reason to retry a write."""


def require(condition, reason):
    if not condition:
        raise Hold(reason)


def action_update(old, new):
    before, after = old.splitlines(keepends=True), new.splitlines(keepends=True)
    if before == after or len(before) != len(after):
        return False
    for a, b in zip(before, after):
        if a != b:
            x, y = ACTION.fullmatch(a), ACTION.fullmatch(b)
            if not x or not y or x[1] != y[1] or x[2] == y[2]:
                return False
    return True


def verify_diff(number, base, head, branch):
    # Fetch objects only: never check out, execute or consume a candidate artifact.
    git("-c", "credential.helper=!gh auth git-credential", "fetch", "--no-tags",
        "--depth=1", "origin", f"refs/pull/{number}/head")
    require(git("rev-parse", "FETCH_HEAD").strip() == head, "superseded git head")
    raw = git("diff", "--no-renames", "--raw", "-z", base, head).split("\0")
    require(raw[-1] == "" and len(raw) > 1 and len(raw) % 2 == 1, "empty or unknown diff")
    route = None
    for meta, path in zip(raw[0:-1:2], raw[1::2]):
        fields = meta.split()
        require(fields[:2] == [":100644", "100644"] and fields[-1] == "M", "not a regular edit")
        if branch.startswith("dependabot/github_actions/") and path in ACTION_FILES:
            route, check = "workflow", action_update
        elif branch.startswith("dependabot/pip/") and path in MANIFESTS:
            route, check = "package", library_update
        else:
            raise Hold("unsupported path or CI/policy change")
        require(check(git("show", f"{base}:{path}"), git("show", f"{head}:{path}")),
                "not an isolated version bump")
    return route


def expected_steps(number, base, head):
    return ["Set up job", f"Run {CHECKOUT}", f"Tested PR {number} base {base} head {head}",
            "Refuse existing native enrollment on Dependabot PRs", "Test the CI helpers",
            "Fetch the pinned toolchains and dependencies", "Verify the Linux sandbox is available",
            "Build the repo without network access (timed)", "Test in the Linux sandbox",
            f"Post Run {CHECKOUT}", "Complete job"]


def verify_jobs(jobs, run, number, base, head):
    require(jobs["total_count"] == len(jobs["jobs"]) == 1, "missing or extra CI job")
    job, = jobs["jobs"]
    require(job["name"] == "bazel" and job["run_id"] == run["id"]
            and job["run_attempt"] == run["run_attempt"] and job["head_sha"] == head
            and job["status"] == "completed" and job["conclusion"] == "success", "wrong CI job")
    require([s["name"] for s in job["steps"]] == expected_steps(number, base, head)
            and all(s["status"] == "completed" and s["conclusion"] == "success"
                    for s in job["steps"]), "incomplete CI contract or wrong tested revision")


def verify_commits(commits, count, base, head):
    require(0 < count == len(commits) <= 100, "empty or incomplete commit list")
    parent = base
    for commit in commits:
        signature = commit["commit"]["verification"]
        require((commit["author"] or {}).get("id") == BOT
                and (commit["committer"] or {}).get("login") == "web-flow"
                and signature["verified"] is True and signature["reason"] == "valid"
                and [p["sha"] for p in commit["parents"]] == [parent],
                "unsigned, non-bot or non-linear history")
        parent = commit["sha"]
    require(parent == head, "commit list no longer matches head")


def verify_run(run):
    require(run["event"] == "pull_request" and run["workflow_id"] == WORKFLOW_ID
            and run["path"] == WORKFLOW and run["actor"]["id"] == BOT
            and run["head_repository"]["full_name"] == REPO and run["repository"]["full_name"] == REPO
            and run["status"] == "completed" and run["conclusion"] == "success"
            and SHA.fullmatch(run["head_sha"]) and run["head_branch"].startswith("dependabot/"),
            "not a successful trusted Dependabot PR run")


def current_pr(get, event, base):
    head, branch = event["head_sha"], event["head_branch"]
    owner = REPO.split("/", 1)[0]
    query = urlencode(dict(state="open", base="main", head=f"{owner}:{branch}", per_page=2))
    found = get(f"pulls?{query}")
    require(len(found) == 1, "no unique open PR for branch")
    n = found[0]["number"]
    require(type(n) is int and n > 0, "invalid PR number")
    for attempt in range(3):
        pr = get(f"pulls/{n}")
        require(pr["number"] == n and pr["state"] == "open" and not pr["merged"]
            and pr["draft"] is False and pr["auto_merge"] is None and pr["user"]["id"] == BOT
            and pr["base"]["repo"]["full_name"] == pr["head"]["repo"]["full_name"] == REPO
            and pr["base"]["ref"] == "main" and pr["base"]["sha"] == base
            and pr["head"]["ref"] == branch and pr["head"]["sha"] == head,
                "PR not current, open and bot-owned")
        if pr["mergeable"] is None and pr["mergeable_state"] == "unknown" and attempt < 2:
            time.sleep(2)
            continue
        require(pr["mergeable"] is True and pr["mergeable_state"] == "clean", "PR not clean")
        break
    latest = get(f"actions/workflows/{WORKFLOW_ID}/runs?event=pull_request&head_sha={head}&per_page=1")
    require(len(latest["workflow_runs"]) == 1, "no current CI run")
    run, = latest["workflow_runs"]
    verify_run(run)
    require(all(run[k] == event[k] for k in ("id", "run_attempt", "head_sha", "head_branch")),
            "superseded workflow run or attempt")
    for record in (event, run):
        links = record["pull_requests"]
        require(links == [] or (len(links) == 1 and links[0]["number"] == n
                and links[0]["base"]["sha"] == base and links[0]["head"]["sha"] == head),
                "conflicting linked PR")
    require(get("git/ref/heads/main")["object"]["sha"] == base, "main moved")
    return pr


def decide(enabled, event, base, get, diff, put, *, mode):
    if enabled != "true":
        return "Disabled"
    verify_run(event)
    head = event["head_sha"]
    pr = current_pr(get, event, base)
    n = pr["number"]
    verify_commits(get(f"pulls/{n}/commits?per_page=100"), pr["commits"], base, head)
    route = diff(n, base, head, event["head_branch"])
    require(route in ("workflow", "package"), "unrecognized credential route")
    jobs = get(f"actions/runs/{event['id']}/attempts/{event['run_attempt']}/jobs?per_page=100")
    verify_jobs(jobs, event, n, base, head)
    require(current_pr(get, event, base)["number"] == n, "PR association changed")
    if mode == "inspect":
        return route
    require(mode == route, "credential route does not match verified diff")
    result = put(f"pulls/{n}/merge", head)
    if result.get("merged") is not True:
        raise RuntimeError("GitHub did not confirm merge; do not retry automatically")
    return f"Merged PR {n} at verified head {head}"


def get(path):
    return json.loads(subprocess.check_output(["gh", "api", f"{ROOT}/{path}"], timeout=10))


def put(path, head, token):
    require(token, "merge credential unavailable; no fallback")
    connection = HTTPSConnection("api.github.com", timeout=20)
    try:
        connection.request("PUT", f"/{ROOT}/{path}", json.dumps({"sha": head, "merge_method": "merge"}),
                           {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                            "User-Agent": "craftyard-dependency-ci-merge"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Merge returned HTTP {response.status}; inspect PR before retry")
        return json.load(response)
    finally:
        connection.close()


if __name__ == "__main__":
    enabled = os.environ.get("DEPENDABOT_CI_MERGE")
    if enabled != "true":
        print("Disabled")
    else:
        # Remove the App token before starting any read-side subprocess.
        writer_token = os.environ.pop("MERGE_TOKEN", "")
        mode = os.environ["MERGE_MODE"]
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        try:
            require(os.environ["GITHUB_EVENT_NAME"] == "workflow_run"
                    and os.environ["GITHUB_REPOSITORY"] == REPO and event["action"] == "completed"
                    and os.environ["GITHUB_REF"] == "refs/heads/main", "unexpected event context")
            base = git("rev-parse", "HEAD").strip()
            require(base == os.environ["GITHUB_SHA"], "wrong trusted checkout")
            result = decide(enabled, event["workflow_run"], base, get, verify_diff,
                            lambda path, head: put(path, head, writer_token), mode=mode)
            if mode == "inspect":
                with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                    print(f"route={result}", file=output)
            print(result)
        except Hold as exc:
            print(f"No merge: {exc}")
