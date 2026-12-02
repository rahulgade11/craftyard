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
SKILLS = (
    "spec-writing", "implementation-planning", "issue-creation", "project-workflow",
    "factory-run", "pr-creation", "pr-review", "change-validation",
    "premerge-review-routing",
)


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
        self.install_skills()
        (self.repo / "AGENTS.md").write_text(self.instructions())
        self.commit_fixture()

    def install_skills(self):
        self.shared = self.home / "shared-agent-skills"
        self.shared.mkdir()
        self.git("init", "-q", str(self.shared), cwd=self.base)
        self.installed = self.home / ".factory/skills"
        self.manifest = self.home / ".local/share/agent-skills/manifest.json"
        self.manifest.parent.mkdir(parents=True)
        (self.manifest.parent / "session-instructions.md").write_text("# Session workflows\n")
        self.installed.mkdir(parents=True)
        (self.home / ".factory/AGENTS.md").write_text("# Global workflows\n")
        records = {}
        for name in SKILLS:
            directory = self.shared / "skills" / name
            directory.mkdir(parents=True)
            (directory / "SKILL.md").write_text(f"# {name}\n")
            if name == "pr-review":
                (directory / "references").mkdir()
                (directory / "references/code.md").write_text("# Required companion\n")
                (directory / "SKILL.md").write_text("# Review\nRead [code](references/code.md).\n")
            shutil.copytree(directory, self.installed / name)
            records[name] = {"files": {
                str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in directory.rglob("*") if path.is_file()
            }}
        self.revision = self.commit_fixture(cwd=self.shared)
        for entry in records.values():
            entry["revision"] = self.revision
        self.manifest.write_text(json.dumps({"skills": records}))

    def instructions(self):
        return "# Fixture instructions\n" + "\n".join(
            f"[{name}](https://github.com/rahulgade11/shared-agent-skills/blob/"
            f"{self.revision if name in ('change-validation', 'premerge-review-routing') else 'main'}"
            f"/skills/{name}/SKILL.md)" for name in SKILLS
        )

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

    def assert_blocked(self, identity, report, code=1):
        self.assertEqual(report["exit_code"], code)
        self.assertFalse(report["ready"])
        result = self.checks(report)[identity]
        self.assertEqual(result["status"], "blocked")
        self.assertTrue(result["remediation"])
        return result

    def test_required_instructions_report_availability_and_content(self):
        code, report = self.cli()
        self.assertEqual(code, 0)
        for identity, path in (
            ("instructions.repository", self.repo / "AGENTS.md"),
            ("instructions.factory", self.home / ".factory/AGENTS.md"),
            ("instructions.session", self.manifest.parent / "session-instructions.md"),
        ):
            result = self.checks(report)[identity]
            self.assertEqual(result["status"], "pass")
            self.assertEqual(result["details"]["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            original = path.read_bytes()
            path.unlink()
            code, broken = self.cli()
            self.assertEqual(code, 1)
            self.assert_blocked(identity, broken)
            self.assert_blocked("skills", broken)
            path.write_bytes(original)

    def test_unreadable_instructions_and_skill_bytes_stop_dependents(self):
        import readiness
        original = Path.open
        for target, identity in (
            (self.repo / "AGENTS.md", "instructions.repository"),
            (self.home / ".factory/AGENTS.md", "instructions.factory"),
            (self.manifest.parent / "session-instructions.md", "instructions.session"),
            (self.installed / "pr-review/references/code.md", "skill.pr-review"),
            (self.manifest, "skills"),
        ):
            with self.subTest(identity=identity):
                def deny(path, *args, **kwargs):
                    if path == target:
                        raise PermissionError("private-instruction-canary")
                    return original(path, *args, **kwargs)
                with patch.object(Path, "open", deny):
                    report = readiness.diagnose(self.repo, self.env)
                self.assert_blocked(identity, report)
                self.assertNotIn("private-instruction-canary", json.dumps(report))

    def test_skill_provenance_records_observed_revisions_and_trusted_hashes(self):
        code, report = self.cli()
        self.assertEqual(code, 0)
        for name in SKILLS:
            result = self.checks(report)["skill." + name]
            self.assertEqual(result["status"], "pass")
            details = result["details"]
            self.assertEqual(details["observed_revision"], self.revision)
            self.assertEqual(details["required_revision"], self.revision)
            self.assertEqual(details["selection"], "repository_pin" if name in (
                "change-validation", "premerge-review-routing",
            ) else "installed_revision")
            for item in details["files"]:
                self.assertEqual(item["expected_sha256"], item["observed_sha256"])
                self.assertEqual(item["status"], "pass")
            self.assertFalse(details["workflow_executed"])
        self.assertFalse(self.action.exists())

    def test_explicit_pin_wins_over_floating_links_and_wrong_manifest_revision(self):
        # A different available commit with identical skill bytes is still the wrong revision.
        (self.shared / "unrelated").write_text("new revision\n")
        other = self.commit_fixture(cwd=self.shared)
        manifest = json.loads(self.manifest.read_text())
        manifest["skills"]["pr-review"]["revision"] = other
        self.manifest.write_text(json.dumps(manifest))
        floating = self.instructions()
        explicit = (
            f"\n[review pin](https://github.com/rahulgade11/shared-agent-skills/blob/"
            f"{self.revision}/skills/pr-review/SKILL.md)\n"
        )
        # Test both link orders, not last-link-wins.
        for content in (floating + explicit, explicit + floating):
            (self.repo / "AGENTS.md").write_text(content)
            code, report = self.cli()
            self.assertEqual(code, 1)
            result = self.assert_blocked("skill.pr-review", report)
            self.assertEqual(result["details"]["required_revision"], self.revision)
            self.assertEqual(result["details"]["observed_revision"], other)
        # Repository pin outranks a different global pin too.
        (self.home / ".factory/AGENTS.md").write_text(explicit.replace(self.revision, other))
        code, report = self.cli()
        self.assertEqual(code, 1)
        self.assertEqual(self.checks(report)["skill.pr-review"]["details"]["required_revision"],
                         self.revision)

    def test_changed_entry_and_required_companion_cannot_be_hidden_by_manifest(self):
        for relative in ("SKILL.md", "references/code.md"):
            with self.subTest(relative=relative):
                path = self.installed / "pr-review" / relative
                original = path.read_bytes()
                original_manifest = self.manifest.read_bytes()
                path.write_bytes(original + b"changed bytes\n")
                manifest = json.loads(original_manifest)
                manifest["skills"]["pr-review"]["files"][relative] = hashlib.sha256(path.read_bytes()).hexdigest()
                self.manifest.write_text(json.dumps(manifest))
                before = self.inventory()
                code, report = self.cli()
                self.assertEqual(code, 1)
                result = self.assert_blocked("skill.pr-review", report)
                files = {item["path"]: item for item in result["details"]["files"]}
                self.assertEqual(files[relative]["status"], "blocked")
                self.assertNotEqual(files[relative]["expected_sha256"], files[relative]["observed_sha256"])
                self.assertEqual(before, self.inventory())
                path.write_bytes(original)
                self.manifest.write_bytes(original_manifest)
        # Removing a companion from the manifest must not remove the obligation.
        manifest = json.loads(self.manifest.read_text())
        del manifest["skills"]["pr-review"]["files"]["references/code.md"]
        self.manifest.write_text(json.dumps(manifest))
        (self.installed / "pr-review/references/code.md").unlink()
        code, report = self.cli()
        self.assertEqual(code, 1)
        self.assert_blocked("skill.pr-review", report)

    def test_missing_skill_entry_installed_file_and_local_object_are_actionable(self):
        original_manifest = self.manifest.read_bytes()
        for mutation in ("entry", "file", "object", "shared"):
            with self.subTest(mutation=mutation):
                manifest = json.loads(original_manifest)
                entry = self.installed / "pr-review/SKILL.md"
                original = entry.read_bytes()
                if mutation == "entry":
                    del manifest["skills"]["pr-review"]
                elif mutation == "file":
                    entry.unlink()
                elif mutation == "object":
                    manifest["skills"]["pr-review"]["revision"] = "0" * 40
                else:
                    (self.shared / ".git").rename(self.shared / "saved-git")
                self.manifest.write_text(json.dumps(manifest))
                before = self.inventory()
                code, report = self.cli()
                self.assertEqual(code, 1)
                self.assertTrue(any(c["status"] == "blocked" and c["remediation"]
                                    for c in report["checks"] if c["id"].startswith("skill")))
                self.assertEqual(before, self.inventory())
                self.assertFalse(self.action.exists())
                entry.write_bytes(original)
                if mutation == "shared":
                    (self.shared / "saved-git").rename(self.shared / ".git")
                self.manifest.write_bytes(original_manifest)

    def test_manifest_missing_malformed_shapes_and_revisions_are_structured(self):
        original = self.manifest.read_bytes()
        for value in (None, b"{", b"[]", b'{"skills":[]}', b'{"skills":{"pr-review":null}}',
                      original.replace(self.revision.encode(), b"not-a-revision")):
            with self.subTest(value=value is None):
                if value is None:
                    self.manifest.unlink()
                else:
                    self.manifest.write_bytes(value)
                code, report = self.cli()
                self.assertEqual(code, 1)
                self.assertTrue(any(c["status"] == "blocked" and c["remediation"]
                                    for c in report["checks"] if c["id"].startswith("skill")))
                self.manifest.write_bytes(original)

    def test_shared_git_error_and_timeout_are_bounded_private_and_read_only(self):
        for body, expected in (
            ('echo unsafe-shared-secret >&2\nexit 1\n', "failed"),
            ('exec /bin/sleep 10\n', "timeout"),
        ):
            self.executable("git", f'if [ "$PWD" = "{self.shared}" ]; then\n{body}fi\nexec "{GIT}" "$@"\n')
            before = self.inventory()
            start = time.monotonic()
            code, report = self.cli()
            self.assertLess(time.monotonic() - start, 5)
            self.assertEqual(code, 1)
            result = self.assert_blocked("skills", report)
            self.assertIn(expected, result["reason"])
            self.assertNotIn("unsafe-shared-secret", json.dumps(report))
            self.assertEqual(before, self.inventory())
            self.assertFalse(self.action.exists())

    def test_absent_required_pin_and_absent_trusted_skill_stop_assessment(self):
        original = (self.repo / "AGENTS.md").read_text()
        (self.repo / "AGENTS.md").write_text(original.replace(self.revision, "0" * 40))
        code, report = self.cli()
        self.assertEqual(code, 1)
        result = self.assert_blocked("skill.change-validation", report)
        self.assertEqual(result["details"]["required_revision"], "0" * 40)
        self.assertEqual(result["details"]["observed_revision"], self.revision)
        (self.repo / "AGENTS.md").write_text(original)
        (self.shared / "skills/pr-review/SKILL.md").unlink()
        other = self.commit_fixture(cwd=self.shared)
        manifest = json.loads(self.manifest.read_text())
        manifest["skills"]["pr-review"]["revision"] = other
        self.manifest.write_text(json.dumps(manifest))
        code, report = self.cli()
        self.assertEqual(code, 1)
        self.assert_blocked("skill.pr-review", report)

    def test_required_companion_missing_from_trusted_revision_does_not_pass(self):
        # The entry point still requires this file, even if omitted by both tree and manifest.
        (self.shared / "skills/pr-review/references/code.md").unlink()
        other = self.commit_fixture(cwd=self.shared)
        manifest = json.loads(self.manifest.read_text())
        manifest["skills"]["pr-review"]["revision"] = other
        del manifest["skills"]["pr-review"]["files"]["references/code.md"]
        self.manifest.write_text(json.dumps(manifest))
        (self.installed / "pr-review/references/code.md").unlink()
        code, report = self.cli()
        self.assertEqual(code, 1)
        self.assert_blocked("skill.pr-review", report)

    def test_manifest_tree_object_is_not_an_observed_commit_revision(self):
        manifest = json.loads(self.manifest.read_text())
        manifest["skills"]["pr-review"]["revision"] = self.git(
            "rev-parse", "HEAD^{tree}", cwd=self.shared,
        )
        self.manifest.write_text(json.dumps(manifest))
        code, report = self.cli()
        self.assertEqual(code, 1)
        self.assert_blocked("skill.pr-review", report)

    def test_unreadable_shared_checkout_discovery_is_structured(self):
        import readiness
        original = Path.exists

        def deny(path):
            if path == self.shared / ".git":
                raise PermissionError("private-discovery-canary")
            return original(path)

        with patch.object(Path, "exists", deny):
            report = readiness.diagnose(self.repo, self.env)
        self.assert_blocked("skills", report)
        self.assertNotIn("private-discovery-canary", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
