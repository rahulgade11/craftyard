"""Test whether a hosted Linux runner can build and test in one offline boundary."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from time import monotonic

from bazel_checks import BAZEL, OFFLINE, prepare_sandbox


SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"
NETWORK_NAMESPACE = Path("/proc/self/ns/net")
BUILD_PROBE = "//tools/ci/spike:build_probe"


def bazel_command(bazelisk, state, install_base, phase):
    """Select a separate Bazel output base for each cold phase."""
    return [
        bazelisk, *BAZEL[1:], "--batch", f"--install_base={install_base}",
        f"--output_base={state / phase}",
    ]


def offline_command(state, bazelisk, install_base, host_namespace, port):
    """Enter one network namespace, drop root, and discard the runner environment."""
    return [
        "/usr/bin/sudo", "-n", "/usr/bin/unshare", "--net", "--",
        "/usr/bin/setpriv", "--reuid", str(os.getuid()), "--regid", str(os.getgid()),
        "--clear-groups", "--", "/usr/bin/env", "-i", f"PATH={SYSTEM_PATH}",
        f"HOME={state / 'home'}", f"BAZELISK_HOME={state / 'bazelisk'}", "LANG=C.UTF-8",
        sys.executable, str(Path(__file__).resolve()), "offline", str(state), bazelisk,
        install_base, host_namespace, str(port),
    ]


def check_boundary(host_namespace, port):
    """Reject inherited host environment, namespace, or loopback connectivity."""
    if os.readlink(NETWORK_NAMESPACE) == host_namespace:
        raise RuntimeError("offline process still shares the runner network namespace")
    if "CRAFTYARD_SPIKE_HOST_ONLY" in os.environ:
        raise RuntimeError("offline process inherited a runner-only variable")
    try:
        conn = socket.create_connection(("127.0.0.1", port), timeout=1)
    except OSError:
        print("Offline boundary verified: distinct namespace; runner loopback unreachable", flush=True)
    else:
        conn.close()
        raise RuntimeError("offline process reached the runner loopback listener")


def verify_build_spawn(log):
    """Require Bazel's execution log to show the probe ran in the Linux sandbox."""
    records = log.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    matches = []
    while records := records.lstrip():
        entry, end = decoder.raw_decode(records)
        records = records[end:]
        if entry.get("targetLabel") == BUILD_PROBE and entry.get("mnemonic") == "Genrule":
            matches.append(entry)
    if len(matches) != 1 or matches[0].get("runner") != "linux-sandbox" or matches[0].get("cacheHit"):
        raise RuntimeError("build probe did not execute in linux-sandbox")
    print(f"Build spawn verified: {BUILD_PROBE} ran in linux-sandbox", flush=True)


def run_offline(state, bazelisk, install_base, host_namespace, port):
    """Build and test cold in the same verified namespace with no strategy fallback."""
    check_boundary(host_namespace, port)
    fixture = state / "outside-sandbox"
    if fixture.read_text(encoding="utf-8") != "positive control\n":
        raise RuntimeError("sandbox fixture is not readable outside the Bazel sandbox")
    flags = [
        "--config=hermetic", *OFFLINE, "--remote_cache=", "--disk_cache=",
        "--noremote_accept_cached", "--noremote_upload_local_results", "--symlink_prefix=/",
    ]
    for phase in ("build", "test"):
        log = state / "build-spawns.json"
        if phase == "build":
            phase_flags = ["--strategy=Genrule=linux-sandbox", f"--execution_log_json_file={log}"]
        else:
            phase_flags = [
                "--nocache_test_results", f"--sandbox_block_path={fixture}",
                f"--test_env=CRAFTYARD_HOST_PROBE={fixture}",
                f"--test_env=CRAFTYARD_HOST_NETNS={host_namespace}",
            ]
        started = monotonic()
        subprocess.run(
            [*bazel_command(bazelisk, state, install_base, phase), phase,
             *flags, *phase_flags, "//..."],
            check=True,
        )
        print(f"spike {phase}: {monotonic() - started:.3f} s (fresh output base)", flush=True)
        if phase == "build":
            verify_build_spawn(log)


def run_spike():
    """Prefetch online, then exercise the full spike with a runner-side positive control."""
    if sys.platform != "linux":
        raise RuntimeError("the hosted runner spike requires Linux")
    bazelisk = shutil.which(BAZEL[0])
    if not bazelisk:
        raise RuntimeError("bazelisk is required")
    prepare_sandbox()
    install_base = subprocess.check_output([*BAZEL, "info", "install_base"], text=True).strip()
    host_namespace = os.readlink(NETWORK_NAMESPACE)
    with tempfile.TemporaryDirectory(prefix="craftyard-spike.", dir=os.environ.get("RUNNER_TEMP")) as directory:
        state = Path(directory).resolve()
        (state / "home").mkdir()
        (state / "outside-sandbox").write_text("positive control\n", encoding="utf-8")
        env = {
            "PATH": SYSTEM_PATH, "LANG": "C.UTF-8", "HOME": str(state / "home"),
            "BAZELISK_HOME": str(state / "bazelisk"),
        }
        started = monotonic()
        for phase in ("build", "test"):
            subprocess.run(
                [*bazel_command(bazelisk, state, install_base, phase),
                 "fetch", "--symlink_prefix=/", "//..."],
                check=True, env=env,
            )
        print(f"spike prefetch: {monotonic() - started:.3f} s", flush=True)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            host, port = listener.getsockname()
            with socket.create_connection((host, port), timeout=3):
                pass
            print("Positive control: runner loopback listener reachable before isolation", flush=True)
            subprocess.run(
                offline_command(state, bazelisk, install_base, host_namespace, port),
                check=True, env={**os.environ, "CRAFTYARD_SPIKE_HOST_ONLY": "fixture"},
            )


if __name__ == "__main__":
    if sys.argv[1:2] == ["offline"]:
        root, binary, install, namespace, endpoint = sys.argv[2:]
        run_offline(Path(root), binary, install, namespace, int(endpoint))
    elif len(sys.argv) == 1:
        run_spike()
    else:
        raise SystemExit("usage: hermetic_spike.py")
