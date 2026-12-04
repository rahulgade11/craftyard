"""Run the actual generated test with read-only access to a verified snapshot."""

import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

from fixtures import COLOR, FILES, REFERENCE, TARGET, test_source

CLT = "/Library/Developer/CommandLineTools"


def verify_generated(root):
    # Never use a client-writable directory as a host interpreter's import path,
    # Git worktree or config. Snapshot only these exact, bounded source bytes.
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        snapshot = Path(temp).resolve()
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for name, expected in ((REFERENCE, FILES[REFERENCE]), (TARGET, test_source(COLOR))):
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                with os.fdopen(fd, "rb") as stream:
                    meta = os.fstat(fd)
                    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                        raise ValueError("expected a regular fixture file")
                    data = stream.read(len(expected.encode()) + 1)
                if data != expected.encode():
                    raise ValueError("generated fixture differs from fixed corpus")
                (snapshot / name).write_bytes(data)
        finally:
            os.close(directory)

        # A separate invocation of the outer OS sandbox. Unlike the client, the
        # verifier needs neither loopback nor any writable paths. No site packages,
        # bytecode, client config, inherited environment or host-execution fallback.
        profile = (f'(version 1)(allow default)(deny network*)(deny file-write*)'
                   f'(deny process-fork)(deny file-read-data)'
                   f'(allow file-read-data (subpath "/System") (subpath "/usr/lib")'
                   f' (subpath "{CLT}") (literal "/dev/null") (literal "/dev/urandom")'
                   f' (literal "/") (subpath {json.dumps(str(snapshot))}))')
        sandbox = ["/usr/bin/sandbox-exec", "-p", profile]
        options = dict(cwd=snapshot, env={"PATH": "/usr/bin:/bin", "HOME": str(snapshot),
                       "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"},
                       stdin=subprocess.DEVNULL, timeout=5)
        git_sandbox = [*sandbox[:2], profile + '(allow file-write-data (literal "/dev/null"))']
        diff = subprocess.run([*git_sandbox, CLT + "/usr/bin/git", "diff", "--no-index", "--no-ext-diff",
                               "--no-textconv", "--", "/dev/null", TARGET], **options,
                              capture_output=True, text=True)
        if diff.returncode != 1 or f"+++ b/{TARGET}" not in diff.stdout:
            raise RuntimeError("could not verify generated diff: " + diff.stderr[:300])
        subprocess.run([*sandbox, CLT + "/usr/bin/python3", "-BEsS", "-m", "unittest", "-v", TARGET],
                       **options, check=True)
        return diff.stdout
