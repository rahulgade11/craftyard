"""Assemble a bounded review packet from git objects, never a candidate worktree."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile


LIMIT = 80000
PATH = re.compile(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+")


def wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(value):
    return hashlib.sha256(wire(value).encode()).hexdigest()


def git(repo, *args, limit=LIMIT):
    with tempfile.TemporaryFile() as output:
        subprocess.run(["git", "--no-replace-objects", "-C", repo, *args], stdout=output,
                       stderr=subprocess.DEVNULL, timeout=60, check=True)
        if output.tell() > limit:
            raise ValueError("object inspection limit")
        output.seek(0)
        return output.read()


def packet(repo, binding):
    base, head = binding["base"], binding["head"]
    if git(repo, "merge-base", "--all", base, head).decode().splitlines() != [base]:
        raise ValueError("base must be an ancestor for this bounded reviewer")
    def names(*args):
        return git(repo, *args).decode().split("\0")[:-1]

    changed = names("diff", "--no-renames", "--name-only", "-z", base, head)
    if not 0 < len(changed) <= 12 or not all(PATH.fullmatch(p) for p in changed):
        raise ValueError("unsupported paths")
    # Full before/after regular-file contents also cover removals and code outside hunks.
    scopes = {"/".join(p.split("/")[:2]) + "/" for p in changed
              if p.startswith(("packages/", "tools/"))}
    context = {"README.md"}
    for path in names("ls-tree", "-rz", "--name-only", head):
        if (path.endswith(".py") and any(path.startswith(p) for p in scopes)
                or path.startswith("docs/specs/") and path.endswith(".md")):
            context.add(path)
    files = {}
    for rev, paths in ((base, changed), (head, sorted(context | set(changed)))):
        files[rev] = {}
        for path in paths:
            if not PATH.fullmatch(path):
                raise ValueError("unsupported context")
            entry = git(repo, "ls-tree", "-z", rev, "--", path)
            if not entry:
                continue
            if not entry.startswith(b"100644 blob "):
                raise ValueError("unsupported file mode")
            data = git(repo, "cat-file", "blob", f"{rev}:{path}").decode()
            if any(ord(c) < 32 and c not in "\t\r\n" for c in data):
                raise ValueError("non-text input")
            files[rev][path] = data
            if len(wire(files)) > LIMIT:
                raise ValueError("context exceeds limit")
    patch = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                "--binary", base, head).decode()
    result = dict(binding=binding, paths=changed, diff=patch, files=files)
    if len(wire(result)) > LIMIT:
        raise ValueError("packet exceeds limit")
    return result


def fetch_packet(binding):
    with tempfile.TemporaryDirectory() as root:
        repo = Path(root)
        git(repo, "init", "--bare", "--quiet")
        git(repo, "-c", "credential.helper=!gh auth git-credential", "fetch", "--quiet",
            "--no-tags", f"https://github.com/{binding['repo']}.git", binding["base"],
            f"refs/pull/{binding['pr']}/head:refs/review/candidate")
        if git(repo, "rev-parse", "refs/review/candidate").decode().strip() != binding["head"]:
            raise ValueError("superseded")
        return packet(repo, binding)
