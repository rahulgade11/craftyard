import os
from pathlib import Path
import sys
import unittest

import kvdb


class BuildSmokeTest(unittest.TestCase):
    def test_package_imports_with_workspace_python(self):
        self.assertEqual(sys.version_info[:2], (3, 11))
        self.assertEqual(kvdb.__name__, "kvdb")

    def test_undeclared_files_are_unavailable(self):
        workspace = Path(os.environ["TEST_SRCDIR"]) / os.environ["TEST_WORKSPACE"]
        undeclared_file = workspace / "packages" / "kvdb" / "pyproject.toml"
        self.assertFalse(undeclared_file.exists())

        host_probe = os.environ.get("CRAFTYARD_HOST_PROBE")
        if host_probe:
            with self.assertRaises(OSError):
                Path(host_probe).read_bytes()

    def test_ci_uses_a_separate_network_namespace(self):
        host_network_namespace = os.environ.get("CRAFTYARD_HOST_NETNS")
        if not host_network_namespace:
            self.skipTest("Requires the Linux CI host network namespace")

        self.assertNotEqual(os.readlink("/proc/self/ns/net"), host_network_namespace)


if __name__ == "__main__":
    unittest.main()
