"""Build and test from verified inputs in a private mount and network namespace."""

import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import socket
import stat
import subprocess
import sys
import tempfile
from time import monotonic
from urllib.request import urlopen

from bazel_checks import ensure_sandbox


BAZEL_VERSION = "8.4.2"
BAZEL_SHA256 = "4dc8e99dfa802e252dac176d08201fd15c542ae78c448c8a89974b6f387c282c"
BAZEL_URL = (
    f"https://github.com/bazelbuild/bazel/releases/download/{BAZEL_VERSION}"
    f"/bazel-{BAZEL_VERSION}-linux-x86_64"
)
SYSTEM_PATH = "/usr/bin:/bin"
HEX256 = re.compile(r"[0-9a-f]{64}")
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
NETWORK_NS = Path("/proc/self/ns/net")
MOUNT_NS = Path("/proc/self/ns/mnt")

# This is the only privileged part. Mount only the bundle, then drop privilege
# before starting Python or Bazel. Arguments are passed literally to the shell.
ENTER = """\
/usr/bin/mount --bind "$1" "$1"
/usr/bin/mount -o remount,bind,ro,nosuid,nodev "$1"
shift
uid=$1
gid=$2
shift 2
exec /usr/bin/env CRAFTYARD_RUNNER_ONLY=positive /usr/bin/setpriv \\
    --reuid "$uid" --regid "$gid" --clear-groups --no-new-privs -- \\
    /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 "$@"
"""


def _git(checkout, *args):
    """Read Git objects from the named checkout, not the working files."""
    return subprocess.check_output(
        ["/usr/bin/git", "--no-replace-objects", "-C", str(checkout), *args]
    )


def stage_source(checkout, revision, destination):
    """Export exactly the regular files of the expected Git commit."""
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("expected an exact Git SHA-1 commit ID")
    if _git(checkout, "rev-parse", "HEAD").decode().strip() != revision:
        raise ValueError("checkout HEAD does not match the expected revision")
    destination.mkdir()
    for entry in _git(checkout, "ls-tree", "-rz", revision).split(b"\0")[:-1]:
        record, name = entry.split(b"\t", 1)
        mode, kind, oid = record.decode("ascii").split()
        relative = Path(os.fsdecode(name))
        if (kind != "blob" or mode not in {"100644", "100755"}
                or relative.is_absolute() or not relative.parts
                or {".git", ".."}.intersection(relative.parts)):
            raise ValueError(f"unsupported Git tree entry: {relative}")
        content = _git(checkout, "cat-file", "blob", oid)
        if hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest() != oid:
            raise ValueError(f"Git blob hash mismatch: {relative}")
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(content)
        path.chmod(int(mode, 8) & 0o777)


def file_sha256(path):
    """Hash a file without loading the entire file into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def download_bazel(bundle):
    """Install the pinned Bazel executable only after its release digest matches."""
    if (bundle / "source/.bazelversion").read_text(encoding="ascii").strip() != BAZEL_VERSION:
        raise ValueError(".bazelversion does not match the verified Linux release")
    bazel = bundle / "bazel"
    with urlopen(BAZEL_URL, timeout=60) as response, bazel.open("xb") as output:
        while data := response.read(1024 * 1024):
            output.write(data)
    if file_sha256(bazel) != BAZEL_SHA256:
        raise ValueError("Bazel release SHA-256 mismatch")
    bazel.chmod(0o755)


def _tree_entries(root):
    """List modes and hashes without accepting links or special files."""
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        mode = path.lstat()
        if stat.S_ISDIR(mode.st_mode):
            digest = None
        elif stat.S_ISREG(mode.st_mode) and mode.st_nlink == 1:
            digest = file_sha256(path)
        else:
            raise ValueError(f"unsupported bundle entry: {relative}")
        yield relative, mode.st_mode, digest


def bundle_digest(bundle):
    """Hash the bundle and verify the content-addressed Bazel downloads."""
    entries = []
    payloads = set()
    marker_keys = set()
    for relative, mode, digest in _tree_entries(bundle):
        if relative.parts[0] == "downloads" and digest is not None:
            if (len(relative.parts) != 5 or relative.parts[1:3] != ("content_addressable", "sha256")
                    or not HEX256.fullmatch(relative.parts[3])):
                raise ValueError(f"unexpected repository cache entry: {relative}")
            key = relative.parts[3]
            if relative.name == "file" and digest == key:
                payloads.add(key)
            elif re.fullmatch(r"id-[0-9a-f]{64}", relative.name) and digest == EMPTY_SHA256:
                marker_keys.add(key)
            else:
                raise ValueError(f"invalid repository cache entry: {relative}")
        entries.append((relative.as_posix(), mode, digest))
    if not payloads or marker_keys - payloads:
        raise ValueError("missing repository cache payload")
    return hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()


def verify_bundle(bundle, expected):
    """Reject any change to the staged bundle before Bazel runs."""
    actual = bundle_digest(bundle)
    if actual != expected:
        raise ValueError(f"input bundle changed: expected {expected}, got {actual}")


def phase_environment(state):
    """Give one Bazel invocation an empty HOME and a dedicated temporary directory."""
    home, temporary = state / "home", state / "tmp"
    state.mkdir()
    home.mkdir(mode=0o700)
    temporary.mkdir(mode=0o700)
    return {
        "PATH": SYSTEM_PATH, "LANG": "C.UTF-8",
        "HOME": str(home), "TMPDIR": str(temporary),
    }


def bazel_command(bundle, state, command, *flags):
    """Use only the staged executable and download cache with fresh output state."""
    install = bundle / "install" if command == "fetch" else state / "install"
    return [
        str(bundle / "bazel"), "--nosystem_rc", "--nohome_rc", "--batch",
        f"--install_base={install}",
        f"--output_user_root={state / 'user-root'}", f"--output_base={state / 'output'}",
        command, "--lockfile_mode=error", "--symlink_prefix=/",
        f"--repository_cache={bundle / 'downloads'}", "--repo_contents_cache=",
        "--noexperimental_repository_cache_hardlinks", *flags, "//...",
    ]


def _require_read_only(bundle):
    """Require an actual kernel read-only mount, not merely file permissions."""
    probe = bundle / ".mount-write-probe"
    try:
        with probe.open("xb"):
            pass
    except OSError as error:
        if error.errno == errno.EROFS:
            return
        raise
    probe.unlink()
    raise RuntimeError("input bundle accepts writes")


def check_boundary(bundle, host_net, host_mount, port):
    """Check the runner namespaces, sanitized environment, and mount enforcement."""
    if os.getuid() == 0 or not set(os.environ) <= {"PATH", "LANG", "LC_CTYPE"}:
        raise RuntimeError("offline helper retained root or the runner environment")
    if os.readlink(NETWORK_NS) == host_net or os.readlink(MOUNT_NS) == host_mount:
        raise RuntimeError("offline helper shares a runner namespace")
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass
    except OSError:
        pass
    else:
        raise RuntimeError("offline helper reached the runner loopback listener")
    _require_read_only(bundle)
    for name in ("source", "install", "downloads"):
        _require_read_only(bundle / name)
    print(
        f"Verified distinct network ({host_net} -> {os.readlink(NETWORK_NS)}) and "
        f"mount ({host_mount} -> {os.readlink(MOUNT_NS)}) namespaces; "
        "runner loopback unreachable; source, install and downloads reject writes with EROFS",
        flush=True,
    )


def run_offline(bundle, state, expected, host_net, host_mount, port):
    """Verify the mounted view and run build and test without reusable action state."""
    check_boundary(bundle, host_net, host_mount, port)
    verify_bundle(bundle, expected)
    print(f"Verified mounted input bundle SHA-256: {expected}", flush=True)
    flags = (
        "--config=hermetic", "--repository_disable_download", "--remote_cache=",
        "--remote_executor=", "--disk_cache=", "--noremote_accept_cached",
        "--noremote_upload_local_results",
    )
    for phase in ("build", "test"):
        phase_flags = () if phase == "build" else (
            "--nocache_test_results", f"--test_env=CRAFTYARD_HOST_NETNS={host_net}",
        )
        working = state / phase
        env = phase_environment(working)
        # Bazel opens a writable lock next to the install path, not inside it.
        (working / "install").symlink_to(bundle / "install", target_is_directory=True)
        started = monotonic()
        subprocess.run(
            bazel_command(bundle, working, phase, *flags, *phase_flags),
            check=True, cwd=bundle / "source", env=env,
        )
        print(f"verified inputs {phase}: {monotonic() - started:.3f} s", flush=True)


def run_hosted(revision):
    """Prepare inputs online and enter one offline boundary for the full workload."""
    if sys.platform != "linux" or platform.machine() != "x86_64" or os.getuid() == 0:
        raise RuntimeError("requires an unprivileged Linux x86-64 runner with sudo")
    host_net, host_mount = os.readlink(NETWORK_NS), os.readlink(MOUNT_NS)
    with tempfile.TemporaryDirectory(prefix="craftyard-verified.", dir=os.environ.get("RUNNER_TEMP")) as directory:
        root = Path(directory).resolve()
        bundle, state = root / "inputs", root / "state"
        bundle.mkdir()
        state.mkdir()
        started = monotonic()
        source = bundle / "source"
        stage_source(Path.cwd(), revision, source)
        original_source = list(_tree_entries(source))
        download_bazel(bundle)
        with tempfile.TemporaryDirectory(prefix="prefetch.", dir=root) as prep_root:
            prep = Path(prep_root) / "state"
            subprocess.run(
                bazel_command(bundle, prep, "fetch"), check=True,
                cwd=source, env=phase_environment(prep),
            )
        (bundle / "install.lock").unlink()
        if list(_tree_entries(source)) != original_source:
            raise ValueError("repository preparation modified the staged Git source")
        if file_sha256(bundle / "bazel") != BAZEL_SHA256:
            raise ValueError("repository preparation modified the Bazel release")
        ensure_sandbox(bundle / "install/linux-sandbox")
        expected = bundle_digest(bundle)
        print(
            f"verified inputs prepare: {monotonic() - started:.3f} s; source {revision}; "
            f"Bazel {BAZEL_VERSION} SHA-256 {BAZEL_SHA256}; bundle {expected}", flush=True,
        )
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            address, port = listener.getsockname()
            with socket.create_connection((address, port), timeout=2):
                pass
            print("Positive control: runner loopback listener reachable", flush=True)
            subprocess.run(
                ["/usr/bin/sudo", "-n", "/usr/bin/unshare", "--mount", "--net",
                 "--propagation", "private", "--", "/bin/sh", "-ec", ENTER,
                 "enter", str(bundle), str(os.getuid()), str(os.getgid()),
                 "/usr/bin/python3", "-B", str(bundle / "source/tools/ci/verified_bazel_inputs.py"),
                 "offline", str(bundle), str(state), expected, host_net, host_mount, str(port)],
                check=True, cwd=state,
            )


if __name__ == "__main__":
    if len(sys.argv) == 2:
        run_hosted(sys.argv[1])
    elif len(sys.argv) == 8 and sys.argv[1] == "offline":
        bundle, state, expected, host_net, host_mount, port = sys.argv[2:]
        run_offline(Path(bundle), Path(state), expected, host_net, host_mount, int(port))
    else:
        raise SystemExit("usage: verified_bazel_inputs.py COMMIT_SHA")
