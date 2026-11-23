"""Trusted Actions driver. Never check out a PR head or execute candidate files."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

from eligibility import SHA, unique_fields
from pilot_github import run


ROOT = Path(__file__).resolve().parent
REPO = "rahulgade11/craftyard"
MAX_DIFF = 96_000


def install():
    url = "https://registry.npmjs.org/@factory/cli-linux-x64/-/cli-linux-x64-1.18.0.tgz"
    expected = "g9xQ2ZQpABOOThfno0TyRiutaYWFjJIhf3i0+3gxOi//mX8ikh0ZhUtuhG7Y8nVVIJVC+okiU4OJVpfsqbvLiQ=="
    with urllib.request.urlopen(url, timeout=60) as response, tempfile.TemporaryFile() as archive:
        h = hashlib.sha512()
        while chunk := response.read(1024 * 1024):
            h.update(chunk)
            archive.write(chunk)
        if base64.b64encode(h.digest()).decode() != expected:
            raise ValueError("Droid package integrity mismatch")
        archive.seek(0)
        with tarfile.open(fileobj=archive) as tar:
            member = tar.getmember("package/bin/droid")
            if not member.isfile():
                raise ValueError("Expected regular executable")
            binary = Path(os.environ["RUNNER_TEMP"]) / "droid"
            with binary.open("xb") as out:
                import shutil
                shutil.copyfileobj(tar.extractfile(member), out)
            binary.chmod(0o700)


def event():
    data = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pr = data["pull_request"]
    number, base, head = data["number"], pr["base"]["sha"], pr["head"]["sha"]
    if (type(number) is not int or number < 1 or pr["base"]["repo"]["full_name"] != REPO
            or not all(SHA.fullmatch(v) for v in (base, head))):
        raise ValueError("Unexpected repository or revision")
    return number, base, head


def git(repo, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", repo, *args])


def prepare():
    number, base, head = event()
    with tempfile.TemporaryDirectory() as repo:
        git(repo, "init", "--bare", "--quiet")
        git(repo, "-c", "credential.helper=!gh auth git-credential", "fetch",
            "--quiet", "--no-tags", f"https://github.com/{REPO}.git",
            base, f"refs/pull/{number}/head:refs/pilot/candidate")
        if git(repo, "rev-parse", "refs/pilot/candidate").decode().strip() != head:
            raise ValueError("Superseded candidate")
        roots = git(repo, "merge-base", "--all", base, head).splitlines()
        if len(roots) != 1:
            raise ValueError("Ambiguous comparison base")
        args = ("diff", "--no-ext-diff", "--no-textconv", "--no-renames")
        paths = git(repo, *args, "--name-only", "-z", roots[0], head).decode().split("\0")[:-1]
        if not paths:
            raise ValueError("Empty diff")
        stats = git(repo, *args, "--numstat", "-z", roots[0], head).split(b"\0")
        if any(s.startswith(b"-\t-") for s in stats):
            raise ValueError("Binary change")
        with tempfile.TemporaryFile() as patch:
            subprocess.run(["git", "--no-replace-objects", "-C", repo, *args, roots[0], head],
                           stdout=patch, check=True)
            if patch.tell() > MAX_DIFF:
                raise ValueError("Diff exceeds pilot inspection limit")
            patch.seek(0)
            diff = patch.read().decode()
    return dict(base=base, head=head, paths=paths, diff=diff)


def classify(packet, raw):
    record = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(record, dict):
        raise ValueError("Invalid assessment")
    paths = record.get("reviewed_paths")
    if (record.get("base") != packet["base"] or record.get("head") != packet["head"]
            or not isinstance(paths, list) or not all(isinstance(p, str) for p in paths)
            or sorted(paths) != sorted(packet["paths"])):
        raise ValueError("Assessment does not cover this complete revision")
    low = (record.get("risk") == "LOW" and record.get("complete") is True
           and record.get("findings") == [] and record.get("limits") == []
           and isinstance(record.get("summary"), str) and bool(record["summary"].strip()))
    return "low" if low else "review"


def assess():
    packet = json.loads((Path(os.environ["RUNNER_TEMP"]) / "pilot-input.json").read_text())
    _, base, head = event()
    if (base, head) != (packet["base"], packet["head"]):
        raise ValueError("Stale review input")
    with tempfile.TemporaryDirectory() as work:
        prompt = Path(work) / "input.json"
        prompt.write_text(json.dumps(packet))
        # No file, shell, network, connector or subagent tools for candidate content.
        raw = subprocess.check_output(
            [Path(os.environ["RUNNER_TEMP"]) / "droid", "exec", "--disable-builtin-skills", "--only-tools", "TodoWrite",
             "--append-system-prompt-file", ROOT / "skill/SKILL.md",
             "--model", os.environ["PILOT_MODEL"], "-o", "text", "-f", prompt],
            cwd=work, timeout=600, stderr=subprocess.DEVNULL)
    status = classify(packet, raw)
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("opinion=" + status, file=out)
        print("digest=" + hashlib.sha256(raw).hexdigest(), file=out)


def publish():
    pr, base, head = event()
    opinion, digest = os.getenv("OPINION", ""), os.getenv("DIGEST", "")
    if opinion not in {"low", "review"} or not re.fullmatch("[a-f0-9]{64}", digest):
        opinion, digest = "unavailable", ""
    # A reviewer opinion is not the five-lane merge-eligibility verdict.
    meta = json.loads(subprocess.check_output(["gh", "pr", "view", str(pr), "-R", REPO,
                                               "--json", "reviewDecision,headRefOid"]))
    packet = dict(advisory=True, base=base, head=head, reviewer_opinion=opinion,
                  report_sha256=digest, outstanding_review=(
                      meta["headRefOid"] != head or meta["reviewDecision"] not in ("", None, "APPROVED")))
    print(json.dumps(run(pr, packet, 41898282, set(), publish=True)))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "prepare":
        (Path(os.environ["RUNNER_TEMP"]) / "pilot-input.json").write_text(json.dumps(prepare()))
    elif cmd == "install":
        install()
    elif cmd == "assess":
        assess()
    elif cmd == "publish":
        publish()
    else:
        raise SystemExit("Expected prepare, assess or publish")
