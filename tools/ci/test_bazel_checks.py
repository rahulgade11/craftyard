from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from bazel_checks import BAZEL, build_without_network, prepare_sandbox, run_hermetic_tests, verify_checkout


class CheckoutTest(unittest.TestCase):
    @patch("bazel_checks.subprocess.check_output")
    def test_exact_merge_parents_from_shallow_object(self, git):
        git.return_value = b"tree t\nparent b\nparent h\nauthor test\n\nsubject\n"
        verify_checkout("b", "h")
        for parents in [("h", "b"), ("b2", "h"), ("b", "h2")]:
            with self.assertRaises(ValueError):
                verify_checkout(*parents)
        git.return_value = b"tree t\nparent b\nauthor test\n\nparent h\n"
        with self.assertRaises(ValueError):
            verify_checkout("b", "h")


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


class OfflineBuildTest(unittest.TestCase):
    @patch("bazel_checks.monotonic", side_effect=(2.0, 5.125))
    @patch("bazel_checks.shutil.which", return_value="/usr/bin/bazelisk")
    @patch("bazel_checks.subprocess.run")
    @patch(
        "bazel_checks.subprocess.check_output",
        side_effect=["/bazel/install\n", "/bazel/output\n", "/bazel/repository-cache\n"],
    )
    def test_build_reuses_prefetched_state_in_a_fresh_network_namespace(
        self, info, run, which, clock
    ):
        """Time only the build command and preserve its network isolation."""
        output = StringIO()
        with redirect_stdout(output):
            build_without_network()

        which.assert_called_once_with("bazelisk")
        self.assertEqual(
            [call.args[0] for call in info.call_args_list],
            [
                [*BAZEL, "info", "install_base"],
                [*BAZEL, "info", "output_base"],
                [*BAZEL, "info", "repository_cache"],
            ],
        )
        args = run.call_args.args[0]
        self.assertEqual(args[:5], ["sudo", "unshare", "--net", "--", "setpriv"])
        self.assertIn("--clear-groups", args)
        self.assertEqual(
            args[-11:],
            [
                "/usr/bin/bazelisk", "--nosystem_rc", "--nohome_rc", "--batch",
                "--install_base=/bazel/install", "--output_base=/bazel/output",
                "build", "--config=hermetic", "--repository_disable_download",
                "--repository_cache=/bazel/repository-cache",
                "//...",
            ],
        )
        self.assertTrue(run.call_args.kwargs["check"])
        self.assertEqual(clock.call_count, 2)
        self.assertEqual(output.getvalue(), "craftyard-offline-build-seconds: 3.125000\n")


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
