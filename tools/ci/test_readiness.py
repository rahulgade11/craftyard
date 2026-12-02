"""Disposable, offline tests of the direct readiness command."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name("readiness.py")
GIT = shutil.which("git")
MODULE = '''module(name = "craftyard")
bazel_dep(name = "rules_python", version = "1.8.4")
python = use_extension("@rules_python//python/extensions:python.bzl", "python")
python.toolchain(python_version = "3.11", is_default = True)
'''
SPEC = "# Namespaced in-memory key-value database\n"


class ReadinessTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.env = {
            "HOME": str(self.home), "PATH": str(self.bin),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        }
        if GIT is None:
            self.skipTest("Git is required for the disposable checkout fixtures")
        (self.bin / "git").symlink_to(GIT)
        self.action = self.base / "prohibited-actions"
        self.executable("bazelisk", f'echo bazelisk >> "{self.action}"\nexit 99\n')
        for name in ("curl", "sudo", "gh", "bazel", "pip", "npm"):
            self.executable(name, f'echo {name} >> "{self.action}"\nexit 99\n')
        self.repo = self.base / "checkout"
        self.repo.mkdir()
        self.git("init", "-q", str(self.repo), cwd=self.base)
        (self.repo / "MODULE.bazel").write_text(MODULE)
        (self.repo / ".bazelversion").write_text("8.4.2\n")
        spec = self.repo / "docs/specs/in-memory-kv.md"
        spec.parent.mkdir(parents=True)
        spec.write_text(SPEC)
        (self.repo / "AGENTS.md").write_text("# Fixture instructions\n")
        self.commit_fixture()

    def executable(self, name, body):
        path = self.bin / name
        if path.is_symlink():
            path.unlink()
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def git(self, *args, cwd=None, input=None):
        return subprocess.check_output(
            [GIT, *args], cwd=cwd or self.repo, env=self.env,
            input=input, text=True, stderr=subprocess.DEVNULL, timeout=10,
        ).strip()

    def commit_fixture(self, cwd=None):
        # Synthetic Git object data, not a change to configured author identity.
        self.git("add", ".", cwd=cwd)
        tree = self.git("write-tree", cwd=cwd)
        commit = self.git("hash-object", "-t", "commit", "-w", "--stdin", input=(
            f"tree {tree}\nauthor Fixture <fixture@example.invalid> 1 +0000\n"
            "committer Fixture <fixture@example.invalid> 1 +0000\n\nfixture\n"
        ), cwd=cwd)
        self.git("update-ref", "HEAD", commit, cwd=cwd)
        return commit

    def cli(self, cwd=None, env=None, args=()):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd or self.repo, env=env or self.env,
            text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(result.stderr, "")
        self.assertNotIn("Traceback", result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["exit_code"], result.returncode)
        return result.returncode, report

    def checks(self, report):
        return {check["id"]: check for check in report["checks"]}

    def inventory(self):
        return {
            str(p.relative_to(self.base)): (
                p.lstat().st_mode,
                os.readlink(p) if p.is_symlink() else
                hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None,
            )
            for p in self.base.rglob("*")
        }

    def test_complete_json_keeps_unperformed_evidence_pending(self):
        code, report = self.cli()
        self.assertEqual(code, 0)
        self.assertTrue(report["ready"])
        self.assertEqual(report["scope"], "local_prerequisites")
        self.assertEqual(set(report["evidence"]), {
            "build", "tests", "publication_authority", "linux_isolation",
        })
        self.assertTrue(all(v == "not_assessed" for v in report["evidence"].values()))
        self.assertTrue(all(c["remediation"] for c in report["checks"] if c["status"] == "blocked"))

    def test_root_nested_fork_worktree_and_bazel_invocation_context(self):
        self.git("remote", "add", "origin", "https://example.invalid/a-fork/renamed.git")
        nested = self.repo / "docs/specs"
        root_code, root = self.cli()
        nested_code, nested_report = self.cli(cwd=nested)
        self.assertEqual((root_code, nested_code), (0, 0))
        self.assertEqual(root["repository"], nested_report["repository"])
        self.assertEqual(root["repository"]["root"], str(self.repo))
        self.assertEqual(root["repository"]["head"], self.git("rev-parse", "HEAD"))
        worktree = self.base / "linked"
        self.git("worktree", "add", "--detach", str(worktree), "HEAD")
        self.assertTrue((worktree / ".git").is_file())
        (worktree / ".bazelversion").write_text("8.4.3\n")
        worktree_head = self.commit_fixture(cwd=worktree)
        self.assertNotEqual(worktree_head, root["repository"]["head"])
        code, report = self.cli(cwd=worktree)
        self.assertEqual(code, 0)
        self.assertEqual(report["repository"]["root"], str(worktree))
        self.assertEqual(report["repository"]["head"], worktree_head)
        code, report = self.cli(cwd=self.home, env={
            **self.env, "BUILD_WORKING_DIRECTORY": str(nested),
        })
        self.assertEqual(code, 0)
        self.assertEqual(report["repository"], root["repository"])

    def test_non_git_unrelated_and_same_basename_do_not_pass(self):
        for parent in ("outside", "unrelated"):
            directory = self.base / parent / self.repo.name
            directory.mkdir(parents=True)
            if parent == "unrelated":
                self.git("init", "-q", str(directory), cwd=self.base)
                (directory / "MODULE.bazel").write_text(MODULE)
            code, report = self.cli(cwd=directory)
            self.assertEqual(code, 2)
            self.assertFalse(report["ready"])
            self.assertTrue(self.checks(report)["repository"]["remediation"])
        (self.repo / "MODULE.bazel").write_text(MODULE.replace("craftyard", "lookalike"))
        self.commit_fixture()
        code, report = self.cli()
        self.assertEqual(code, 2)
        self.assertIn("identity", self.checks(report)["repository"]["reason"])

    def test_tools_and_declared_metadata_are_not_observed_versions(self):
        code, report = self.cli()
        self.assertEqual(code, 0)
        checks = self.checks(report)
        self.assertEqual(checks["metadata"]["details"]["declared"], {
            "bazel": "8.4.2", "rules_python": "1.8.4", "python_toolchain": "3.11",
        })
        observed = checks["interpreter"]["details"]
        self.assertEqual(observed["version"], ".".join(map(str, sys.version_info[:3])))
        self.assertEqual(checks["bazelisk"]["details"], {"available": True, "executed": False})
        self.assertFalse(self.action.exists())
        (self.bin / "bazelisk").unlink()
        code, report = self.cli()
        self.assertEqual(code, 1)
        self.assertEqual(self.checks(report)["bazelisk"]["status"], "blocked")
        self.assertTrue(self.checks(report)["bazelisk"]["remediation"])

    def test_missing_and_malformed_metadata_are_actionable(self):
        for filename, content in (
            (".bazelversion", None), (".bazelversion", "latest\n"),
            ("MODULE.bazel", None), ("MODULE.bazel", "not valid (((\n"),
            ("MODULE.bazel", 'module(name = "craftyard")\n'),
            ("MODULE.bazel", MODULE.replace('"3.11"', '"latest"')),
        ):
            with self.subTest(filename=filename, content=content):
                path = self.repo / filename
                original = path.read_bytes()
                try:
                    if content is None:
                        path.unlink()
                    else:
                        path.write_text(content)
                    code, report = self.cli()
                    self.assertEqual(code, 1)
                    check = self.checks(report)["metadata"]
                    self.assertEqual(check["status"], "blocked")
                    self.assertTrue(check["remediation"])
                finally:
                    path.write_bytes(original)

    def test_credential_signals_are_private_and_never_authority(self):
        for signal in ({}, {"GH_TOKEN": "secret-token-canary", "GITHUB_TOKEN": "other-canary"}):
            self.git("remote", "remove", "origin") if self.git("remote") else None
            self.git("remote", "add", "origin", "https://remote-secret-canary@invalid/craftyard")
            code, report = self.cli(env={**self.env, **signal})
            self.assertEqual(code, 0)
            credential = self.checks(report)["credentials"]["details"]
            self.assertEqual(credential["github_environment_signal"], "present" if signal else "absent")
            self.assertEqual(credential["other_stores"], "unknown")
            self.assertEqual(credential["authority"], "unverified")
            self.assertFalse(credential["provider_credential_required"])
            self.assertIn("publication", credential["required_for"])
            output = json.dumps(report)
            for canary in ("secret-token-canary", "other-canary", "remote-secret-canary"):
                self.assertNotIn(canary, output)

    def test_normal_and_failure_direct_runs_are_read_only_without_dash_B(self):
        for broken in (False, True):
            if broken:
                (self.repo / ".bazelversion").unlink()
            before = self.inventory()
            code, _ = self.cli()
            self.assertEqual(code, 1 if broken else 0)
            self.assertEqual(before, self.inventory())
            self.assertFalse(self.action.exists())
        self.assertFalse(list(self.base.rglob("__pycache__")))

    def test_git_error_and_timeout_are_bounded_and_redacted(self):
        self.executable("git", 'echo unsafe-error-secret >&2\nexit 1\n')
        code, report = self.cli()
        self.assertEqual(code, 2)
        self.assertNotIn("unsafe-error-secret", json.dumps(report))
        self.assertTrue(self.checks(report)["repository"]["remediation"])
        self.executable("git", 'exec /bin/sleep 10\n')
        start = time.monotonic()
        code, report = self.cli()
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(code, 2)
        self.assertIn("timeout", self.checks(report)["repository"]["reason"])

    def test_inherited_git_overrides_cannot_redirect_checkout(self):
        code, report = self.cli(env={**self.env, "GIT_DIR": str(self.home)})
        self.assertEqual(code, 0)
        self.assertEqual(report["repository"]["root"], str(self.repo))

    def test_missing_git_is_actionable(self):
        (self.bin / "git").unlink()
        code, report = self.cli()
        self.assertEqual(code, 2)
        self.assertEqual(self.checks(report)["repository"]["reason"], "Git executable is missing")
        self.assertTrue(self.checks(report)["repository"]["remediation"])

    def test_invalid_arguments_are_versioned_json(self):
        code, report = self.cli(args=("--unknown",))
        self.assertEqual(code, 2)
        self.assertTrue(self.checks(report)["invocation"]["remediation"])

    def test_unreadable_metadata_is_structured(self):
        import readiness
        original = Path.open

        def deny(path, *args, **kwargs):
            if path.name == ".bazelversion":
                raise PermissionError("private-error-canary")
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", deny):
            report = readiness.diagnose(self.repo, self.env)
        check = self.checks(report)["metadata"]
        self.assertEqual(check["status"], "blocked")
        self.assertNotIn("private-error-canary", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
