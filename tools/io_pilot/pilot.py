"""Codex PreToolUse policy. No provider selection or shell evaluation here."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import resource
import stat
import subprocess
import sys
import tempfile

from fixtures import COLOR, FILES, LARGE, QUESTION, REFERENCE, SMALL, SPEC, TARGET, test_source

HERE = Path(__file__).absolute().parent
INPUT_LIMIT = 16384
OUTPUT_LIMIT = 1024
# A deliberately small shell grammar, not shlex followed by shell execution.
# No escapes, substitutions, globs, repeated commands, redirections or flags
# which could read another path. Only match a literal, approved file operand.
TARGETED = re.compile(
    r"(?:sed -n '(?:[1-9][0-9]{0,4})(?:,[1-9][0-9]{0,4})?p'"
    r"|(?:head|tail)(?: -n [1-9][0-9]{0,2})?"
    r"|(?:grep|rg)(?: -n)? '[A-Za-z0-9 _.:]{1,64}') "
    r"(?P<name>catalog\.txt|quick\.txt)"
)


def source(root, name):
    # Flat allowlist before opening anything, including for line counting.
    if name not in FILES:
        raise ValueError("not an approved input")
    fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > INPUT_LIMIT:
            raise ValueError("not an approved regular file")
        data = stream.read(INPUT_LIMIT + 1)
    if data != FILES[name].encode():
        raise ValueError("fixture changed")
    return data.decode()


def delegate(root, name, task, adapter, timeout, record):
    if not adapter:
        raise ValueError("worker unavailable")
    request = json.dumps(dict(path=name, task=task, source=source(root, name))).encode()
    # This single-threaded POSIX hook only launches the shipped worker. Bound
    # stdout at the producer, not just after buffering it; never relay stderr.
    def limit_output():
        resource.setrlimit(resource.RLIMIT_FSIZE, (OUTPUT_LIMIT + 1, OUTPUT_LIMIT + 1))

    with tempfile.TemporaryFile(dir=root) as output:
        record([len(request), 0])  # Count attempts, even if validation or publication fails.
        subprocess.run(adapter, input=request, stdout=output, stderr=subprocess.DEVNULL,
                       check=True, env={}, timeout=timeout, cwd=root, preexec_fn=limit_output)
        output.seek(0)
        data = output.read(OUTPUT_LIMIT + 1)
    record([0, len(data)])
    if not 0 < len(data) <= OUTPUT_LIMIT:
        raise ValueError("invalid worker response")
    return data.decode()


def publish_new(root, name, content):
    if name != TARGET or content != test_source(COLOR):
        raise ValueError("unapproved target or boilerplate")
    # Same filesystem; link publishes only complete content, never replaces.
    with tempfile.NamedTemporaryFile(dir=root) as staging:
        staging.write(content.encode())
        staging.flush()
        os.link(staging.name, root / name)


def route(event, root, task, threshold, adapter, timeout=2, record=lambda sizes: None):
    """Return blocking feedback or None to leave the operation with the primary."""
    if event["cwd"] != str(root) or event["hook_event_name"] != "PreToolUse":
        raise ValueError("unexpected hook scope")
    tool, args = event["tool_name"], event["tool_input"]
    if task == "primary":
        return None
    if task == SPEC and tool == "mcp__fixture__generate":
        if args != dict(reference=REFERENCE, target=TARGET, spec=SPEC):
            raise ValueError("expected named reference, approved path and narrow spec")
        generated = delegate(root, REFERENCE, SPEC, adapter, timeout, record)
        publish_new(root, TARGET, generated)
        return f"Created {TARGET} from {REFERENCE}; inspect diff and run unittest."
    if task != QUESTION:
        return None
    if tool == "Bash":
        # Match whole literal commands only. Never infer a path from opaque shell.
        commands = {f"{cmd} {p}": p for p in (LARGE, SMALL)
                    for cmd in ("cat", "cat --", "cat -n", "nl -ba", "sed -n p", "sed -n '1,$p'")}
        if args.get("workdir", str(root)) not in (None, str(root)):
            raise ValueError("unexpected shell directory")
        name = commands.get(args["command"])
        targeted = TARGETED.fullmatch(args["command"])
        if targeted:
            source(root, targeted["name"])
            return None
        if name is None:
            raise ValueError("unsupported shell form in fixture read task")
    elif tool == "read_mcp_resource":
        if args.get("server") != "fixture" or not args.get("uri", "").startswith("fixture:///"):
            raise ValueError("unexpected resource")
        name = args["uri"][len("fixture:///"):]
    elif tool == "mcp__fixture__read":
        name = args["path"]
        if set(args) != {"path"}:
            return None  # Range handling and input validation belong to the reader.
    else:
        return None
    data = source(root, name)
    if len(data.splitlines()) <= threshold:
        return None
    answer = delegate(root, name, task, adapter, timeout, record)
    # Verify the citation against the named source, don't trust worker prose.
    line_no = len(data.splitlines())
    if answer != f"{name}:{line_no}: {data.splitlines()[-1]}":
        raise ValueError("unverified citation")
    return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--task", choices=[QUESTION, SPEC, "primary"], required=True)
    parser.add_argument("--enable", action="store_true")
    parser.add_argument("--unavailable", action="store_true")
    parser.add_argument("--threshold", type=int, default=350)
    parser.add_argument("--timeout", type=float, default=2)
    parser.add_argument("--meter", type=Path, required=True)
    args = parser.parse_args()
    if not args.enable:
        return

    def record(sizes):
        with args.meter.open("a") as meter:
            print(json.dumps(sizes), file=meter)

    try:
        raw = sys.stdin.buffer.read(65537)
        if (len(raw) > 65536 or args.threshold < 1 or not math.isfinite(args.timeout)
                or not 0 < args.timeout <= 2):
            raise ValueError("invalid input")
        adapter = [] if args.unavailable else [sys.executable, "-E", "-s", str(HERE / "worker.py")]
        result = route(json.loads(raw), args.root, args.task, args.threshold, adapter, args.timeout, record)
        if result is None:
            return
        reason = "Local delegation: " + result
    except Exception:
        # Codex may allow a tool on a malformed hook response. Emit valid deny.
        reason = "Delegation failed. No fallback; stop and report the failure."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                      "permissionDecision": "deny", "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    main()
