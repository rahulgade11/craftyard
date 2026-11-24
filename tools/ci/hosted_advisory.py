"""Read live PR metadata and previous default-branch workflow checkpoints only."""

import json
import os
from pathlib import Path
import re
import subprocess

from advisory_events import Decision, Phase, Revision, Snapshot, State, classify


SIGNAL = ".github/workflows/advisory-signal.yml"
WORKFLOW = ".github/workflows/advisory-classifier.yml"
SHA = re.compile("[0-9a-f]{40}")


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", "--method", "GET", path]))


def snapshot(repo, policy, values):
    number, base, head, draft, opened, held = values
    if (type(number) is not int or number <= 0
            or not all(SHA.fullmatch(s) for s in (base, head, policy))
            or not all(type(s) is bool for s in (draft, opened, held))):
        raise ValueError("invalid PR binding")
    return Snapshot(Revision(repo, number, base, head, policy), opened, draft, held)


def live(read, repo, number, policy):
    pr = read(f"repos/{repo}/pulls/{number}")
    if (pr["number"] != number or pr["base"]["repo"]["full_name"] != repo
            or pr["base"]["ref"] != "main" or pr["state"] not in ("open", "closed")
            or pr["base"]["sha"] != policy):
        raise ValueError("live PR is not bound to this main policy revision")
    return snapshot(repo, policy, [number, policy, pr["head"]["sha"], pr["draft"],
                                  pr["state"] == "open",
                                  any(x["name"].lower() == "hold" for x in pr["labels"])])


def encode(state):
    s = state.snapshot
    r = s.revision
    return json.dumps([r.repository, r.policy, r.pr, r.base, r.head, s.draft, s.open,
                       s.held, state.phase.name], separators=(",", ":"))


def previous(read, repo, number, run_id, sequence):
    """Only first attempts of this workflow_run workflow on main can mint state."""
    root = f"repos/{repo}/actions"
    query = "event=workflow_run&branch=main&per_page=100"
    for page in range(1, 11):
        runs = read(f"{root}/workflows/advisory-classifier.yml/runs?{query}&page={page}")
        for run in runs["workflow_runs"]:
            if run["display_title"] != f"Classify PR {number}" or run["id"] == run_id:
                continue
            if (run["path"] != WORKFLOW or run["event"] != "workflow_run"
                    or run["repository"]["full_name"] != repo or run["head_branch"] != "main"
                    or run["run_number"] >= sequence or run["status"] != "completed"):
                raise ValueError("ambiguous or superseded run ordering")
            jobs = read(f"{root}/runs/{run['id']}/attempts/1/jobs?per_page=100")
            if jobs["total_count"] != len(jobs["jobs"]):
                raise ValueError("incomplete job readback")
            records = [j["name"][11:] for j in jobs["jobs"]
                       if j["name"].startswith("checkpoint ") and j["conclusion"] == "success"]
            if records:
                [record] = records
                owner, policy, *values, phase = json.loads(record)
                prior = snapshot(owner, policy, values)
                if owner != repo or prior.revision.pr != number or policy != run["head_sha"]:
                    raise ValueError("misbound checkpoint")
                return State(prior, Phase[phase])
        if len(runs["workflow_runs"]) < 100:
            return None
    raise ValueError("history search truncated")


def reconcile(expected, prior, read_current):
    if read_current() != expected:
        raise ValueError("superseded PR event")
    decision, state = classify(expected, prior)
    decisions = [decision.value]
    if read_current() != expected:
        raise ValueError("PR changed during classification")
    if decision is Decision.INVALIDATE and expected.eligible:
        decision, state = classify(expected, state, reassess=True)
        decisions.append(decision.value)
    return decisions, state


def main():
    env = os.environ
    repo, policy = env["GITHUB_REPOSITORY"], env["GITHUB_SHA"]
    signal = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())["workflow_run"]
    if (not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or env["GITHUB_REF"] != "refs/heads/main"
            or env["GITHUB_RUN_ATTEMPT"] != "1" or signal["path"] != SIGNAL
            or signal["event"] != "pull_request_target" or signal["conclusion"] != "success"
            or signal["repository"]["full_name"] != repo):
        raise ValueError("untrusted signal or rerun")
    *values, action = json.loads(signal["display_title"])
    expected = snapshot(repo, policy, values)
    n = expected.revision.pr
    prior = previous(api, repo, n, int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_NUMBER"]))
    if prior is None and action != "opened":
        raise ValueError("no retained checkpoint; cannot reconstruct prior classification")
    decisions, state = reconcile(expected, prior, lambda: live(api, repo, n, policy))
    record = encode(state)
    with open(env["GITHUB_STEP_SUMMARY"], "a") as out:
        print(f"Classification only; **no code review performed**. {' → '.join(decisions)}."
              f"\n\nPrevious classifier checkpoint: `{encode(prior) if prior else 'none'}`"
              f"\n\nSnapshot checkpoint: `{record}`", file=out)
    with open(env["GITHUB_OUTPUT"], "a") as out:
        print(f"state={record}", file=out)


if __name__ == "__main__":
    main()
