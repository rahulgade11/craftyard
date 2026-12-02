"""Bounded, read-only inputs and safe check results for readiness collectors."""

import os
import shutil
import stat
import subprocess


LOOKUP_TIMEOUT = 2
MAX_INPUT_BYTES = 1024 * 1024


class LookupFailure(Exception):
    """A safe, constant diagnostic, never raw tool output."""


def check(identity, status, reason, remediation="", details=None):
    return {
        "id": identity, "status": status, "reason": reason,
        "remediation": remediation, "details": details or {},
    }


def git_output(directory, args, env, raw=False):
    """Only local object/root reads; ignore inherited Git redirection/config."""
    git = shutil.which("git", path=env.get("PATH", os.defpath))
    if git is None:
        raise LookupFailure("Git executable is missing")
    local_env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    local_env.update({
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1",
    })
    try:
        result = subprocess.run(
            [git, "--no-pager", "-c", "core.fsmonitor=false", *args],
            cwd=directory, env=local_env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=LOOKUP_TIMEOUT, check=False,
        )
    except subprocess.TimeoutExpired:
        raise LookupFailure("Git lookup timeout (2 seconds)") from None
    except OSError:
        raise LookupFailure("Git lookup could not execute") from None
    if result.returncode:
        raise LookupFailure("Git lookup failed; checkout or required local objects unavailable")
    if len(result.stdout) > MAX_INPUT_BYTES:
        raise LookupFailure("Git lookup returned oversized metadata")
    if raw:
        return result.stdout
    try:
        return result.stdout.decode("utf-8").strip()
    except UnicodeError:
        raise LookupFailure("Git lookup returned invalid metadata encoding") from None


def read_bytes(path):
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("Required input is not a regular file")
    with path.open("rb") as stream:
        content = stream.read(MAX_INPUT_BYTES + 1)
    if len(content) > MAX_INPUT_BYTES:
        raise ValueError("Required input is too large")
    return content


def read_text(path):
    return read_bytes(path).decode("utf-8")
