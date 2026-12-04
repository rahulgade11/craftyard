"""Prepare Bazel and run Craftyard's hermetic Linux CI checks."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import monotonic


BAZEL = ("bazelisk", "--nosystem_rc", "--nohome_rc")
OFFLINE = ("--nofetch", "--repository_disable_download")


def verify_checkout(base, head):
    # Read the commit object: rev-list can hide parents in a shallow checkout.
    commit = subprocess.check_output(["git", "cat-file", "-p", "HEAD"])
    header = commit.partition(b"\n\n")[0].splitlines()
    parents = [line[7:].decode("ascii") for line in header if line.startswith(b"parent ")]
    if parents != [base, head]:
        raise ValueError("Checkout is not the PR event's exact test merge")


def prepare_sandbox():
    """Prepare the sandbox executable used by the existing CI job."""
    install_base = subprocess.check_output(
        [*BAZEL, "info", "install_base"], text=True
    ).strip()
    if ensure_sandbox(Path(install_base) / "linux-sandbox"):
        subprocess.run([*BAZEL, "shutdown"], check=True)


def ensure_sandbox(sandbox):
    """Probe the given executable and report whether AppArmor needed a profile."""
    probe = [str(sandbox), "/bin/true"]
    if subprocess.run(probe, check=False).returncode == 0:
        return False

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
    return True


def build_without_network():
    """Run the offline build and log the elapsed build invocation time."""
    bazelisk = shutil.which(BAZEL[0])
    if bazelisk is None:
        raise FileNotFoundError("bazelisk is required for the offline build")

    install_base = subprocess.check_output(
        [*BAZEL, "info", "install_base"], text=True
    ).strip()
    output_base = subprocess.check_output(
        [*BAZEL, "info", "output_base"], text=True
    ).strip()
    repository_cache = subprocess.check_output(
        [*BAZEL, "info", "repository_cache"], text=True
    ).strip()

    # Batch mode keeps the Bazel process inside the new network namespace.
    # Reuse the fetched repositories and the runner's configured sandbox binary.
    # Local repository setup can run here, but it cannot reach the network.
    command = [
        "sudo", "unshare", "--net", "--",
        "setpriv", "--reuid", str(os.getuid()), "--regid", str(os.getgid()),
        "--clear-groups", "--",
        "env", f"HOME={Path.home()}", f"PATH={os.environ['PATH']}",
        bazelisk, *BAZEL[1:], "--batch",
        f"--install_base={install_base}", f"--output_base={output_base}",
        "build", "--config=hermetic", "--repository_disable_download",
        f"--repository_cache={repository_cache}", "//...",
    ]
    started = monotonic()
    try:
        subprocess.run(command, check=True)
    finally:
        print(f"craftyard-offline-build-seconds: {monotonic() - started:.6f}", flush=True)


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
                *OFFLINE,
                f"--sandbox_block_path={directory}",
                f"--test_env=CRAFTYARD_HOST_PROBE={probe}",
                f"--test_env=CRAFTYARD_HOST_NETNS={host_network_namespace}",
                "//...",
            ],
            check=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("verify-checkout", "prepare-sandbox", "build-offline", "test"))
    args = parser.parse_args()
    if args.command == "verify-checkout":
        verify_checkout(os.environ["BASE"], os.environ["HEAD"])
    elif args.command == "prepare-sandbox":
        prepare_sandbox()
    elif args.command == "build-offline":
        build_without_network()
    else:
        run_hermetic_tests(os.environ.get("RUNNER_TEMP"))
