"""Prepare Bazel and run Craftyard's hermetic Linux CI checks."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


BAZEL = ("bazelisk", "--nosystem_rc", "--nohome_rc")


def prepare_sandbox():
    install_base = subprocess.check_output(
        [*BAZEL, "info", "install_base"], text=True
    ).strip()
    sandbox = Path(install_base) / "linux-sandbox"
    probe = [str(sandbox), "/bin/true"]
    if subprocess.run(probe, check=False).returncode == 0:
        return

    if shutil.which("setfattr") is None:
        subprocess.run(["sudo", "apt-get", "update"], check=True)
        subprocess.run(["sudo", "apt-get", "install", "-y", "attr"], check=True)

    # Trust only the Bazel sandbox executable marked by root.
    subprocess.run(
        ["sudo", "setfattr", "-n", "security.apparmor", "-v", "trusted", str(sandbox)],
        check=True,
    )
    profile = (
        "abi <abi/4.0>,\n"
        "include <tunables/global>\n"
        f'profile craftyard-bazel-linux-sandbox "{sandbox}" '
        'xattrs=(security.apparmor="trusted") flags=(unconfined) {\n'
        "  userns,\n"
        "}\n"
    )
    subprocess.run(["sudo", "apparmor_parser", "-r"], input=profile, text=True, check=True)
    subprocess.run(probe, check=True)
    subprocess.run([*BAZEL, "shutdown"], check=True)


def run_hermetic_tests(temp_root=None):
    with tempfile.TemporaryDirectory(prefix="craftyard-host.", dir=temp_root) as directory:
        probe = Path(directory) / "input"
        probe.write_text("host-only input\n", encoding="utf-8")
        host_network_namespace = os.readlink("/proc/self/ns/net")
        subprocess.run(
            [
                *BAZEL,
                "test",
                "--config=hermetic",
                "--nofetch",
                "--repository_disable_download",
                f"--sandbox_block_path={directory}",
                f"--test_env=CRAFTYARD_HOST_PROBE={probe}",
                f"--test_env=CRAFTYARD_HOST_NETNS={host_network_namespace}",
                "//...",
            ],
            check=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare-sandbox", "test"))
    args = parser.parse_args()
    if args.command == "prepare-sandbox":
        prepare_sandbox()
    else:
        run_hermetic_tests(os.environ.get("RUNNER_TEMP"))
