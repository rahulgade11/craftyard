"""Exercise fail-closed verification without requiring runner privileges."""

import errno
import hashlib
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import verified_bazel_inputs as pilot


class InputVerificationTest(unittest.TestCase):
    def setUp(self):
        """Create a small offline input bundle with one content-addressed download."""
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.bundle = Path(root.name)
        self.source = self.bundle / "source"
        self.source.mkdir()
        self.version = self.source / ".bazelversion"
        self.version.write_text(f"{pilot.BAZEL_VERSION}\n", encoding="ascii")
        key = hashlib.sha256(b"locked archive").hexdigest()
        self.archive = self.bundle / "downloads/content_addressable/sha256" / key / "file"
        self.archive.parent.mkdir(parents=True)
        self.archive.write_bytes(b"locked archive")

    def test_download_pin_blocks_execution_of_changed_binary(self):
        """Leave a digest-mismatched download non-executable."""
        with patch.object(pilot, "urlopen", return_value=BytesIO(b"wrong release")):
            with self.assertRaisesRegex(ValueError, "release SHA-256 mismatch"):
                pilot.download_bazel(self.bundle)
        self.assertFalse((self.bundle / "bazel").stat().st_mode & 0o111)

    def test_archive_tampering_fails_even_without_anchor(self):
        """Check cache payload bytes against the content-addressed key."""
        self.archive.write_bytes(b"changed archive")
        with self.assertRaisesRegex(ValueError, "invalid repository cache entry"):
            pilot.bundle_digest(self.bundle)

    def test_missing_one_of_multiple_archives_breaks_anchor(self):
        """Reject a removed cache payload even when other payloads remain valid."""
        second = self.archive.parent.parent / hashlib.sha256(b"second").hexdigest() / "file"
        second.parent.mkdir()
        second.write_bytes(b"second")
        expected = pilot.bundle_digest(self.bundle)
        pilot.verify_bundle(self.bundle, expected)
        second.unlink()
        with self.assertRaisesRegex(ValueError, "input bundle changed"):
            pilot.verify_bundle(self.bundle, expected)

    def test_source_mode_is_covered_by_bundle_digest(self):
        """Reject a mode-only change to otherwise identical source bytes."""
        expected = pilot.bundle_digest(self.bundle)
        self.version.chmod(self.version.stat().st_mode ^ 0o100)
        with self.assertRaisesRegex(ValueError, "input bundle changed"):
            pilot.verify_bundle(self.bundle, expected)

    def test_link_to_outside_file_is_rejected(self):
        """Do not let a bundle path resolve to content outside the mount."""
        (self.source / "outside").symlink_to("/etc/passwd")
        with self.assertRaisesRegex(ValueError, "unsupported bundle entry"):
            pilot.bundle_digest(self.bundle)

    def test_git_objects_not_working_files_supply_source(self):
        """Export the expected blob bytes and executable bit from Git."""
        checkout = self.bundle / "checkout"
        checkout.mkdir()
        (checkout / "tracked").write_bytes(b"dirty")
        (checkout / "untracked").touch()
        revision = "a" * 40
        oid = hashlib.sha1(b"blob 6\0pinned").hexdigest()
        tree = f"100755 blob {oid}\ttracked\0".encode()
        destination = self.bundle / "staged"
        with patch.object(pilot, "_git", side_effect=[revision.encode(), tree, b"pinned"]):
            pilot.stage_source(checkout, revision, destination)
        self.assertEqual(list(destination.iterdir()), [destination / "tracked"])
        self.assertEqual((destination / "tracked").read_bytes(), b"pinned")
        self.assertTrue((destination / "tracked").stat().st_mode & 0o100)

    def test_wrong_checkout_head_is_rejected(self):
        """Require the expected commit before creating staged source."""
        destination = self.bundle / "staged"
        with patch.object(pilot, "_git", return_value=b"b" * 40):
            with self.assertRaisesRegex(ValueError, "checkout HEAD does not match"):
                pilot.stage_source(self.bundle, "a" * 40, destination)
        self.assertFalse(destination.exists())

    def test_writable_bundle_does_not_pass_as_read_only(self):
        """Fail the mount check if it can create the probe file."""
        with self.assertRaisesRegex(RuntimeError, "accepts writes"):
            pilot._require_read_only(self.bundle)
        self.assertFalse((self.bundle / ".mount-write-probe").exists())

    def test_permissions_error_is_not_read_only_evidence(self):
        """Distinguish file permissions from kernel mount enforcement."""
        with patch.object(Path, "open", side_effect=PermissionError(errno.EACCES, "denied")):
            with self.assertRaises(PermissionError):
                pilot._require_read_only(self.bundle)

    @patch.object(pilot, "check_boundary")
    @patch.object(pilot.subprocess, "run")
    def test_bundle_change_prevents_both_bazel_commands(self, run, boundary):
        """Stop before any build or test command if mounted input verification fails."""
        expected = pilot.bundle_digest(self.bundle)
        self.version.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "input bundle changed"):
            pilot.run_offline(self.bundle, self.bundle / "state", expected, "net", "mnt", 1)
        boundary.assert_called_once_with(self.bundle, "net", "mnt", 1)
        run.assert_not_called()

    @patch.object(pilot, "check_boundary")
    @patch.object(pilot.subprocess, "run")
    def test_bazel_phases_use_staged_inputs_and_separate_outputs(self, run, boundary):
        """Check that both Bazel invocations use only the explicitly selected paths."""
        state = self.bundle.parent
        with tempfile.TemporaryDirectory(dir=state) as directory:
            state = Path(directory)
            with patch.dict(os.environ, {"CRAFTYARD_RUNNER_ONLY": "fixture"}):
                pilot.run_offline(self.bundle, state, pilot.bundle_digest(self.bundle), "net", "mnt", 1)
            self.assertEqual(run.call_count, 2)
            for phase, call in zip(("build", "test"), run.call_args_list):
                args = call.args[0]
                self.assertEqual(args[0], str(self.bundle / "bazel"))
                self.assertEqual(call.kwargs["cwd"], self.source)
                self.assertTrue(call.kwargs["check"])
                self.assertIn(f"--repository_cache={self.bundle / 'downloads'}", args)
                self.assertIn("--repository_disable_download", args)
                self.assertIn("--repo_contents_cache=", args)
                self.assertIn("--lockfile_mode=error", args)
                self.assertIn("--remote_cache=", args)
                self.assertIn("--disk_cache=", args)
                self.assertIn("--config=hermetic", args)
                self.assertIn(f"--output_base={state / phase / 'output'}", args)
                self.assertIn(f"--install_base={state / phase / 'install'}", args)
                self.assertEqual((state / phase / "install").readlink(), self.bundle / "install")
                self.assertIn(phase, args)
                self.assertEqual(call.kwargs["env"]["HOME"], str(state / phase / "home"))
                self.assertNotIn("CRAFTYARD_RUNNER_ONLY", call.kwargs["env"])
            self.assertIn("--nocache_test_results", run.call_args.args[0])
