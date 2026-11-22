"""Verify Linux spike command construction without changing local namespaces."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from hermetic_spike import check_boundary, offline_command, run_offline


class HermeticSpikeTest(unittest.TestCase):
    """Cover the offline launcher, positive control, and failure conditions."""

    def test_launcher_drops_root_and_runner_environment(self):
        """Use one namespace transition and hand off to an unprivileged clean process."""
        command = offline_command(Path("/state"), "/bazelisk", "/install", "net:[123]", 8080)
        self.assertEqual(command[:6], ["/usr/bin/sudo", "-n", "/usr/bin/unshare", "--net", "--", "/usr/bin/setpriv"])
        self.assertIn("--reuid", command)
        self.assertIn("--clear-groups", command)
        self.assertIn("-i", command)
        self.assertIn("HOME=/state/home", command)
        self.assertEqual(command[-5:], ["/state", "/bazelisk", "/install", "net:[123]", "8080"])

    @patch("hermetic_spike.socket.create_connection", side_effect=OSError("unreachable"))
    @patch("hermetic_spike.os.readlink", return_value="net:[200]")
    def test_boundary_refuses_host_access(self, readlink, connect):
        """Accept only a different namespace without the host variable or listener."""
        with patch.dict("hermetic_spike.os.environ", {}, clear=True), redirect_stdout(StringIO()):
            check_boundary("net:[100]", 8080)
            connect.assert_called_once_with(("127.0.0.1", 8080), timeout=1)
            with self.assertRaisesRegex(RuntimeError, "shares the runner"):
                check_boundary("net:[200]", 8080)
            with patch.dict("hermetic_spike.os.environ", {"CRAFTYARD_SPIKE_HOST_ONLY": "fixture"}):
                with self.assertRaisesRegex(RuntimeError, "runner-only variable"):
                    check_boundary("net:[100]", 8080)
            connect.side_effect = None
            connect.return_value = Mock()
            with self.assertRaisesRegex(RuntimeError, "reached the runner"):
                check_boundary("net:[100]", 8080)
            connect.return_value.close.assert_called_once()

    @patch("hermetic_spike.subprocess.run")
    @patch("hermetic_spike.check_boundary")
    def test_fresh_outputs_and_required_probes(self, check, run):
        """Test only after boundary and fixture checks, with independent empty action caches."""
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            root = Path(directory)
            fixture = root / "outside-sandbox"
            with self.assertRaises(FileNotFoundError):
                run_offline(root, "/bazelisk", "/install", "net:[100]", 8080)
            run.assert_not_called()
            fixture.write_text("positive control\n", encoding="utf-8")
            run_offline(root, "/bazelisk", "/install", "net:[100]", 8080)
            check.assert_called_with("net:[100]", 8080)
            build, test = [call.args[0] for call in run.call_args_list]
            self.assertIn(f"--output_base={root / 'build'}", build)
            self.assertIn(f"--output_base={root / 'test'}", test)
            for args in (build, test):
                self.assertIn("--config=hermetic", args)
                self.assertIn("--nofetch", args)
                self.assertIn("--repository_disable_download", args)
                self.assertIn("--noremote_accept_cached", args)
                self.assertIn("--disk_cache=", args)
                self.assertEqual(args[-1], "//...")
            self.assertIn(f"--sandbox_block_path={fixture}", test)
            self.assertIn(f"--test_env=CRAFTYARD_HOST_PROBE={fixture}", test)
            self.assertIn("--nocache_test_results", test)
