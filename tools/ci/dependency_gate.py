"""Evaluate trusted GitHub run metadata and git blobs; never import candidate code."""

import copy
import json
import os
from pathlib import Path
import re
import subprocess

from release_version import version

BOT = 49699333
MANIFESTS = {"packages/kvdb/pyproject.toml", "packages/kvscale/pyproject.toml"}
PIN = re.compile(r"([a-zA-Z0-9][a-zA-Z0-9._-]*)==(\d+(?:\.\d+)*)")
WORKFLOW = ".github/workflows/bazel.yml"


def library_update(before, after):
    """Allow only byte-for-byte substitutions of existing stable runtime pins."""
    import tomllib

    old = tomllib.loads(before)
    new = tomllib.loads(after)
    expected = copy.deepcopy(old)
    deps = expected.get("project", {}).get("dependencies", [])
    changed = new.get("project", {}).get("dependencies", [])
    if not isinstance(deps, list) or not isinstance(changed, list) or len(deps) != len(changed):
        return False
    for index, (a, b) in enumerate(zip(deps, changed)):
        if a == b:
            continue
        x, y = PIN.fullmatch(a), PIN.fullmatch(b)
        if not x or not y or x[1] != y[1] or re.sub("[-_.]+", "-", x[1].lower()).startswith("craftyard-"):
            return False
        if version(y[2]) <= version(x[2]):
            return False
        if before.count(f'"{a}"') != 1:
            return False
        before = before.replace(f'"{a}"', f'"{b}"')
        deps[index] = b
    return expected != old and new == expected and after == before


def git(*args):
    return subprocess.check_output(["git", *args]).decode()


def library_diff(base, head):
    if git("merge-base", base, head).strip() != base:
        return False
    raw = git("diff", "--no-renames", "--raw", "-z", base, head).split("\0")
    if raw == [""]:
        return False
    for metadata, path in zip(raw[0:-1:2], raw[1::2]):
        modes = metadata.split()
        if path not in MANIFESTS or modes[:2] != [":100644", "100644"] or modes[-1] != "M":
            return False
        if not library_update(git("show", f"{base}:{path}"), git("show", f"{head}:{path}")):
            return False
    return True


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path]))


def matching_pr(pr, run, repo, link):
    return (pr["state"] == "open" and not pr["draft"]
            and pr["user"]["id"] == BOT and run["actor"]["id"] == BOT
            and pr["base"]["repo"]["full_name"] == pr["head"]["repo"]["full_name"] == repo
            and pr["base"]["ref"] == "main" and pr["base"]["sha"] == link["base"]["sha"]
            and pr["head"]["ref"].startswith("dependabot/pip/")
            and pr["head"]["sha"] == run["head_sha"] == link["head"]["sha"])


def passed(run, latest, jobs):
    return (run["event"] == "pull_request" and run["path"] == WORKFLOW
            and run["id"] == latest["id"] and run["run_attempt"] == latest["run_attempt"]
            and latest["status"] == "completed" and latest["conclusion"] == "success"
            and jobs["total_count"] == len(jobs["jobs"]) == 1
            and jobs["jobs"][0]["name"] == "bazel"
            and jobs["jobs"][0]["head_sha"] == run["head_sha"]
            and jobs["jobs"][0]["conclusion"] == "success"
            and any(s["name"] == "Test in the Linux sandbox" for s in jobs["jobs"][0]["steps"])
            and all(s["conclusion"] == "success" for s in jobs["jobs"][0]["steps"]))


def candidate():
    run = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["workflow_run"]
    repo = os.environ["GITHUB_REPOSITORY"]
    root = f"repos/{repo}"
    if len(run["pull_requests"]) != 1:
        return
    link, = run["pull_requests"]
    number = int(link["number"])
    pr = api(f"{root}/pulls/{number}")
    if not matching_pr(pr, run, repo, link):
        return
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    commit = api(f"{root}/commits/{head}")
    if ((commit["author"] or {}).get("id") != BOT
            or not commit["commit"]["verification"]["verified"]):
        return
    latest = api(f"{root}/actions/workflows/bazel.yml/runs?event=pull_request&head_sha={head}&per_page=1")
    if not latest["workflow_runs"]:
        return
    jobs = api(f"{root}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs")
    if not passed(run, latest["workflow_runs"][0], jobs) or git("rev-parse", "HEAD").strip() != base:
        return
    git("-c", "credential.helper=!gh auth git-credential", "fetch", "--no-tags",
        "origin", f"refs/pull/{number}/head")
    if git("rev-parse", "FETCH_HEAD").strip() == head and library_diff(base, head):
        return (f"Library-only diff on tested head `{head}`. Manual review required: "
                "neither manifest has exact-pin installation and runtime evidence.")


if __name__ == "__main__":
    print(candidate() or "No verified library-only candidate. No enrollment requested.")
