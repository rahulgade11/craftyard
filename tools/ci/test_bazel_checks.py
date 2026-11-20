from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from bazel_checks import BAZEL, prepare_sandbox, run_hermetic_tests


class SandboxPreparationTest(unittest.TestCase):
    @patch("bazel_checks.subprocess.run")
    @patch("bazel_checks.subprocess.check_output", return_value="/bazel/install\n")
    def test_available_sandbox_needs_no_runner_changes(self, info, run):
        run.return_value.returncode = 0

        prepare_sandbox()

        info.assert_called_once_with([*BAZEL, "info", "install_base"], text=True)
        run.assert_called_once_with(["/bazel/install/linux-sandbox", "/bin/true"], check=False)

    @patch("bazel_checks.shutil.which", return_value="/usr/bin/setfattr")
    @patch("bazel_checks.subprocess.run")
    @patch("bazel_checks.subprocess.check_output", return_value="/bazel/install\n")
    def test_retry_grants_user_namespaces_to_only_the_marked_binary(self, info, run, which):
        run.return_value.returncode = 1

        prepare_sandbox()

        marker = run.call_args_list[1]
        self.assertEqual(
            marker.args[0],
            ["sudo", "setfattr", "-n", "security.apparmor", "-v", "trusted",
             "/bazel/install/linux-sandbox"],
        )
        profile = run.call_args_list[2]
        self.assertEqual(profile.args[0], ["sudo", "apparmor_parser", "-r"])
        self.assertIn('"/bazel/install/linux-sandbox" xattrs=(security.apparmor="trusted")',
                      profile.kwargs["input"])
        self.assertIn("userns,", profile.kwargs["input"])
        self.assertEqual(run.call_args_list[3].args[0], ["/bazel/install/linux-sandbox", "/bin/true"])
        self.assertTrue(run.call_args_list[3].kwargs["check"])
        run.assert_called_with([*BAZEL, "shutdown"], check=True)


class HermeticTestInvocationTest(unittest.TestCase):
    @patch("bazel_checks.os.readlink", return_value="net:[123]")
    @patch("bazel_checks.subprocess.run")
    def test_probe_is_readable_for_bazel_and_cleaned_up_after_failure(self, run, readlink):
        with tempfile.TemporaryDirectory() as temp_root:
            def fail_bazel(args, *, check):
                self.assertTrue(check)
                (probe,) = list(Path(temp_root).glob("craftyard-host.*/input"))
                self.assertEqual(probe.read_text(encoding="utf-8"), "host-only input\n")
                self.assertEqual(args, [
                    *BAZEL, "test", "--config=hermetic", "--nofetch",
                    "--repository_disable_download",
                    f"--sandbox_block_path={probe.parent}",
                    f"--test_env=CRAFTYARD_HOST_PROBE={probe}",
                    "--test_env=CRAFTYARD_HOST_NETNS=net:[123]", "//...",
                ])
                raise subprocess.CalledProcessError(1, args)

            run.side_effect = fail_bazel
            with self.assertRaises(subprocess.CalledProcessError):
                run_hermetic_tests(temp_root)
            self.assertEqual(list(Path(temp_root).iterdir()), [])
            readlink.assert_called_once_with("/proc/self/ns/net")
