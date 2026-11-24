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


def encode(state, decisions):
    s = state.snapshot
    r = s.revision
    return json.dumps([r.repository, r.policy, r.pr, r.base, r.head, s.draft, s.open,
                       s.held, state.phase.name, decisions], separators=(",", ":"))


def previous(read, repo, number, run_id, sequence, created):
    """Only first attempts of this workflow_run workflow on main can mint state."""
    root = f"repos/{repo}/actions"
    query = "event=workflow_run&branch=main&per_page=100"
    next_number = sequence - 1
    for page in range(1, 11):
        runs = read(f"{root}/workflows/advisory-classifier.yml/runs?{query}&page={page}")
        for run in runs["workflow_runs"]:
            matches = run["display_title"] == f"Classify PR {number}"
            if run["id"] == run_id or (run["run_number"] > sequence and not matches):
                continue
            if run["run_number"] != next_number:
                raise ValueError("no retained contiguous history; ambiguous run ordering")
            next_number -= 1
            # GitHub supplies UTC timestamps in the same ISO 8601 format.
            if run["created_at"] < created:
                return None  # no classifier run for this PR could predate its creation
            if not matches:
                continue
            if (run["path"] != WORKFLOW or run["event"] != "workflow_run"
                    or run["repository"]["full_name"] != repo or run["head_branch"] != "main"
                    or run["run_number"] >= sequence):
                raise ValueError("ambiguous or superseded run ordering")
            # The list entry reports the latest attempt, including selective reruns.
            first = f"{root}/runs/{run['id']}/attempts/1"
            attempt = read(first)
            if (attempt["id"] != run["id"] or attempt["run_attempt"] != 1
                    or attempt["head_sha"] != run["head_sha"] or attempt["status"] != "completed"):
                raise ValueError("incomplete or misbound first attempt")
            jobs = read(f"{first}/jobs?per_page=100")
            if jobs["total_count"] != len(jobs["jobs"]):
                raise ValueError("incomplete job readback")
            records = [j["name"][11:] for j in jobs["jobs"]
                       if j["name"].startswith("checkpoint ") and j["conclusion"] == "success"]
            if records:
                [record] = records
                owner, policy, *values, phase, decision = json.loads(record)
                prior = snapshot(owner, policy, values)
                if (owner != repo or prior.revision.pr != number or policy != run["head_sha"]
                        or prior.revision.base != policy or decision not in {
                            "SKIP", "REQUEST", "INVALIDATE", "INVALIDATE+REQUEST"}
                        or phase != ("REQUESTED" if prior.eligible else "INACTIVE")):
                    raise ValueError("misbound checkpoint")
                return State(prior, Phase[phase])
            if attempt["conclusion"] not in ("cancelled", "failure", "timed_out"):
                raise ValueError("missing checkpoint from a completed classification")
        if len(runs["workflow_runs"]) < 100:
            if next_number:
                raise ValueError("no retained proof of first observation")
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
    *values, _action = json.loads(signal["display_title"])
    expected = snapshot(repo, policy, values)
    n = expected.revision.pr
    created = api(f"repos/{repo}/pulls/{n}")["created_at"]
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", created):
        raise ValueError("invalid PR creation timestamp")
    prior = previous(api, repo, n, int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_NUMBER"]), created)
    decisions, state = reconcile(expected, prior, lambda: live(api, repo, n, policy))
    record = encode(state, "+".join(Decision(value).name for value in decisions))
    with open(env["GITHUB_OUTPUT"], "a") as out:
        print(f"state={record}", file=out)
        print(f"decision={' → '.join(decisions)}.", file=out)
        if prior:
            rev = prior.snapshot.revision
            print(f"previous={rev.base}/{rev.head}/{rev.policy} {prior.phase.name}", file=out)
        else:
            print("previous=verified first observation", file=out)


if __name__ == "__main__":
    main()
