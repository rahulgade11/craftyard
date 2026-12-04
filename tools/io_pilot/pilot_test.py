import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fixture_mcp import reply
from fixtures import COLOR, FILES, LARGE, QUESTION, REFERENCE, SMALL, SPEC, TARGET, test_source
from pilot import HERE, OUTPUT_LIMIT, route, source


class PilotTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name, content in FILES.items():
            (self.root / name).write_text(content)
        self.worker = [sys.executable, str(HERE / "worker.py")]
        self.gen = dict(reference=REFERENCE, target=TARGET, spec=SPEC)

    def call(self, name, args, task=QUESTION, threshold=350, worker=None, timeout=2):
        return route(dict(cwd=str(self.root), hook_event_name="PreToolUse", tool_name=name,
                          tool_input=args), self.root, task, threshold,
                     self.worker if worker is None else worker, timeout)

    def test_threshold_and_shell_forms(self):
        for cmd in ("cat", "cat --", "nl -ba", "sed -n p"):
            with self.subTest(cmd=cmd):
                args = {"command": cmd + " " + LARGE}
                self.assertIn("catalog.txt:360: catalog color: violet", self.call("Bash", args))
                self.assertIsNone(self.call("Bash", args, threshold=360))
                self.assertIsNone(self.call("Bash", args, task="primary", worker=[]))
        for cmd in ("sed -n '360p' catalog.txt", "sed -n '3,9p' catalog.txt",
                    "rg -n 'color' catalog.txt", "head -n 2 quick.txt"):
            self.assertIsNone(self.call("Bash", {"command": cmd}, worker=[]))
        self.assertIsNone(self.call("mcp__fixture__read", {"path": SMALL}, worker=[]))

    def test_default_off_even_with_unavailable_worker(self):
        meter = self.root / "calls"
        p = subprocess.run([sys.executable, "-Es", str(HERE / "pilot.py"), "--root", str(self.root),
                            "--task", QUESTION, "--unavailable", "--meter", str(meter)],
                           input=b"invalid hook", capture_output=True)
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertEqual(b"", p.stdout)
        self.assertFalse(meter.exists())

    def test_unapproved_inputs_never_opened(self):
        with patch("pilot.os.open", side_effect=AssertionError("attempted read")):
            for path in (".env", "../catalog.txt", str(self.root / LARGE), "nested/key.pem"):
                with self.assertRaises(ValueError):
                    self.call("mcp__fixture__read", {"path": path})
                with self.assertRaises(ValueError):
                    self.call("Bash", {"command": "cat " + path})
                with self.assertRaises(ValueError):
                    reply("tools/call", {"name": "read", "arguments": {"path": path, "start": 1}},
                          self.root)
        with self.assertRaises(ValueError):
            self.call("Bash", {"command": "cat catalog.txt", "workdir": "/"})

    def test_no_link_or_oversized_input(self):
        path = self.root / LARGE
        path.unlink()
        path.symlink_to(self.root / SMALL)
        with self.assertRaises(OSError):
            source(self.root, LARGE)
        path.unlink()
        os.link(self.root / SMALL, path)
        with self.assertRaises(ValueError):
            source(self.root, LARGE)
        path.unlink()
        path.write_bytes(b"x" * 16385)
        with self.assertRaises(ValueError):
            source(self.root, LARGE)

    def test_worker_errors_leave_tree_intact(self):
        for code, error in [("import time; time.sleep(5)", subprocess.TimeoutExpired),
                            ("raise SystemExit(1)", subprocess.CalledProcessError),
                            (f"print('x' * {OUTPUT_LIMIT})", ValueError),
                            ("print('not an approved test')", ValueError)]:
            with self.subTest(code=code), self.assertRaises(error):
                self.call("mcp__fixture__generate", self.gen, SPEC,
                          worker=[sys.executable, "-c", code], timeout=.3 if "sleep" in code else 2)
            self.assertEqual(set(FILES), {p.name for p in self.root.iterdir()})

    def test_only_named_reference_and_approved_new_target(self):
        for change in [dict(target="../test_palette.py"), dict(reference=".env"),
                       dict(target=LARGE), dict(spec="Review this PR")]:
            with self.assertRaises(ValueError):
                self.call("mcp__fixture__generate", dict(self.gen, **change), SPEC)
        (self.root / REFERENCE).unlink()
        with self.assertRaises(FileNotFoundError):
            self.call("mcp__fixture__generate", self.gen, SPEC)
        self.assertFalse((self.root / TARGET).exists())
        (self.root / REFERENCE).write_text(FILES[REFERENCE])
        self.call("mcp__fixture__generate", self.gen, SPEC)
        self.assertEqual(test_source(COLOR), (self.root / TARGET).read_text())
        (self.root / TARGET).write_text("existing work")
        with self.assertRaises(FileExistsError):
            self.call("mcp__fixture__generate", self.gen, SPEC)
        self.assertEqual("existing work", (self.root / TARGET).read_text())
        self.assertEqual(set(FILES) | {TARGET}, {p.name for p in self.root.iterdir()})


if __name__ == "__main__":
    unittest.main()
