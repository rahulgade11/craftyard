"""Read-only local Craftyard prerequisites. See readiness.md for the JSON contract."""

import sys

# The direct command must not create bytecode, including for local collectors.
sys.dont_write_bytecode = True

import ast
import json
import os
from pathlib import Path
import platform
import re
import shutil

from readiness_io import LookupFailure, check, git_output, read_text
from readiness_instructions import collect_instructions

IDENTITY_SPEC = "docs/specs/in-memory-kv.md"
IDENTITY_TITLE = "# Namespaced in-memory key-value database"


def report(checks, repository=None, invalid=False):
    ready = not any(item["status"] == "blocked" for item in checks)
    return {
        "schema_version": 1,
        "scope": "local_prerequisites",
        "ready": ready,
        "exit_code": 2 if invalid else 0 if ready else 1,
        "repository": repository,
        "checks": checks,
        "evidence": {name: "not_assessed" for name in (
            "build", "tests", "publication_authority", "linux_isolation",
        )},
    }


def literal_keywords(call):
    return {
        keyword.arg: keyword.value.value
        for keyword in call.keywords
        if isinstance(keyword.value, ast.Constant)
    }


def module_calls(source):
    """Parse the repository's declarative Starlark subset without executing it."""
    return [
        node.value for node in ast.parse(source).body
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
    ]


def named_calls(calls, name):
    return [
        literal_keywords(call) for call in calls
        if isinstance(call.func, ast.Name) and call.func.id == name
    ]


def discover_repository(directory, env):
    root = Path(git_output(directory, ["rev-parse", "--show-toplevel"], env)).resolve()
    head = git_output(root, ["rev-parse", "--verify", "HEAD^{commit}"], env)
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
        raise LookupFailure("Git HEAD is not a commit identity")
    try:
        committed_module = git_output(root, ["show", f"{head}:MODULE.bazel"], env)
        committed_spec = git_output(root, ["show", f"{head}:{IDENTITY_SPEC}"], env)
        modules = named_calls(module_calls(committed_module), "module")
        valid = modules == [{"name": "craftyard"}] and (
            committed_spec.splitlines()[0] == IDENTITY_TITLE
        )
    except (SyntaxError, ValueError, IndexError, RecursionError):
        valid = False
    if not valid:
        raise LookupFailure("Checkout does not meet the committed Craftyard identity rule")
    return {"root": str(root), "head": head, "identity_rule": "committed_module_and_spec"}


def collect_metadata(root):
    try:
        bazel = read_text(root / ".bazelversion").strip()
        calls = module_calls(read_text(root / "MODULE.bazel"))
        dependencies = [
            item for item in named_calls(calls, "bazel_dep")
            if item.get("name") == "rules_python"
        ]
        toolchains = [
            literal_keywords(call) for call in calls
            if isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "python" and call.func.attr == "toolchain"
        ]
        defaults = [item for item in toolchains if item.get("is_default") is True]
        if len(dependencies) != 1 or len(defaults) != 1:
            raise ValueError("Missing or ambiguous toolchain declarations")
        rules_python = dependencies[0].get("version")
        python = defaults[0].get("python_version")
        if not all(isinstance(value, str) and re.fullmatch(pattern, value)
                   for value, pattern in (
                       (bazel, r"\d+\.\d+\.\d+"),
                       (rules_python, r"\d+\.\d+\.\d+"),
                       (python, r"\d+\.\d+(?:\.\d+)?"),
                   )):
            raise ValueError("Required declarations are not pinned numeric versions")
    except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError):
        return check(
            "metadata", "blocked", "Required Bazel/Python metadata is missing, unreadable or malformed",
            "Restore readable .bazelversion and MODULE.bazel with pinned Bazel, rules_python "
            "and one default python.toolchain declaration.",
        )
    return check("metadata", "pass", "Pinned declarations read; toolchains not executed", details={
        "declared": {"bazel": bazel, "rules_python": rules_python, "python_toolchain": python},
    })


def collect_tools(env):
    available = shutil.which("bazelisk", path=env.get("PATH", os.defpath)) is not None
    return [
        check(
            "bazelisk", "pass" if available else "blocked",
            "Bazelisk executable found; not executed" if available else "Bazelisk executable is missing",
            "" if available else "Install Bazelisk separately and put its executable on PATH, then rerun.",
            {"available": available, "executed": False},
        ),
        check("interpreter", "pass" if sys.version_info >= (3, 11) else "blocked",
              "Actual CLI interpreter observed",
              "" if sys.version_info >= (3, 11) else "Run this command with Python 3.11 or newer.",
              {"implementation": platform.python_implementation(), "version": platform.python_version()}),
    ]


def collect_credentials(env):
    return check("credentials", "info", "Presence is not authentication or publication authority", details={
        "required_for": ["publication"],
        "github_environment_signal": "present" if any(
            bool(env.get(key)) for key in ("GH_TOKEN", "GITHUB_TOKEN")
        ) else "absent",
        "inspected_signals": ["GH_TOKEN", "GITHUB_TOKEN"],
        "other_stores": "unknown",
        "authority": "unverified",
        "provider_credential_required": False,
    })


def diagnose(directory, env=None):
    env = os.environ if env is None else env
    try:
        repository = discover_repository(directory, env)
    except (LookupFailure, OSError) as error:
        reason = str(error) if isinstance(error, LookupFailure) else "Invocation directory is unavailable"
        return report([check(
            "repository", "blocked", reason,
            "Run from a Craftyard checkout or nested directory with readable local Git HEAD, "
            "MODULE.bazel and the committed database spec; ensure Git is available. See readiness.md.",
        )], invalid=True)
    checks = [
        check("repository", "pass", "Invocation checkout and committed identity resolved"),
        *collect_tools(env),
        collect_metadata(Path(repository["root"])),
        *collect_instructions(Path(repository["root"]), env),
        collect_credentials(env),
    ]
    return report(checks, repository)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        result = report([check(
            "invocation", "blocked", "This noninteractive JSON command takes no arguments",
            "Run python3 /path/to/craftyard/tools/ci/readiness.py from the target checkout.",
        )], invalid=True)
    else:
        try:
            directory = os.environ.get("BUILD_WORKING_DIRECTORY") or os.getcwd()
            result = diagnose(directory)
        except OSError:
            result = report([check(
                "invocation", "blocked", "Invocation directory is unavailable",
                "Change into a readable Craftyard checkout and rerun.",
            )], invalid=True)
    print(json.dumps(result, sort_keys=True))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
