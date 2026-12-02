"""Fresh-process entry-point contracts using disposable offline prerequisites."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

import test_readiness


class ReadinessEntrypointTest(unittest.TestCase):
    def setUp(self):
        self.fixture = test_readiness.ReadinessTest()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        # rules_python's launcher needs a bootstrap Python on PATH. Reuse the
        # test's workspace interpreter, not a developer installation.
        (self.fixture.bin / "python3").symlink_to(sys.executable)
        binary = os.environ.get("CRAFTYARD_READINESS_BINARY")
        self.command = [str(Path(binary).absolute())] if binary else [
            sys.executable, str(test_readiness.SCRIPT),
        ]

    def run_command(self, cwd, env=None, args=()):
        result = subprocess.run(
            [*self.command, *args], cwd=cwd, env=env or self.fixture.env,
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.stderr, "", result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["exit_code"], result.returncode)
        return result.returncode, report

    def test_root_nested_and_bazel_working_directory_agree(self):
        fixture = self.fixture
        direct_code, direct = fixture.cli()
        self.assertEqual(direct_code, 0)
        before = fixture.inventory()
        for cwd, env in (
            (fixture.repo, fixture.env),
            (fixture.repo / "docs/specs", fixture.env),
            # bazel run starts in runfiles and supplies the original caller cwd.
            (fixture.home, {**fixture.env,
                            "BUILD_WORKING_DIRECTORY": str(fixture.repo / "docs/specs")}),
        ):
            with self.subTest(cwd=cwd):
                code, report = self.run_command(cwd, env)
                self.assertEqual(code, 0)
                self.assertEqual(report, direct)
                self.assertEqual(before, fixture.inventory())
        self.assertFalse(fixture.action.exists())

    def test_blocked_invalid_and_unrelated_invocations_keep_json_exits(self):
        fixture = self.fixture
        (fixture.bin / "bazelisk").unlink()
        before = fixture.inventory()
        code, report = self.run_command(fixture.repo)
        self.assertEqual(code, 1)
        fixture.assert_blocked("bazelisk", report)
        self.assertTrue(all(v == "not_assessed" for v in report["evidence"].values()))
        code, report = self.run_command(fixture.repo, args=("--unknown",))
        self.assertEqual(code, 2)
        fixture.assert_blocked("invocation", report, code=2)
        code, report = self.run_command(fixture.home)
        self.assertEqual(code, 2)
        fixture.assert_blocked("repository", report, code=2)
        self.assertEqual(before, fixture.inventory())
        self.assertFalse(fixture.action.exists())


if __name__ == "__main__":
    unittest.main()
