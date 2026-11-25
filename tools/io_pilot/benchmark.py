"""Drive real Codex through a closed, deterministic loopback Responses fixture."""

import argparse
from http.server import BaseHTTPRequestHandler
import json
import math
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

from fixtures import COLOR, FILES, LARGE, QUESTION, REFERENCE, ROW, SMALL, SPEC, TARGET, test_source
from fixture_server import FixtureServer
from verifier import verify_generated

HERE = Path(__file__).resolve().parent
FIXTURE_TREE = "4c911b19f85f7ad61a8220a465f46486fb1f2a89"
WRITER_FAILURES = ("missing", "outside", "timeout", "collision")
CASES = ("native", "file", "shell", "small", "range", "search", "verify", "primary",
         "generate", "unavailable", *WRITER_FAILURES)


def compact(value):
    return json.dumps(value, separators=(",", ":"))


class ScriptedPrimary:
    """Only emit the fixed benign tool calls below; check actual client-visible results."""

    def __init__(self, case, enabled, threshold):
        self.case, self.enabled = case, enabled
        self.broad = len(FILES[SMALL if case == "small" else LARGE].splitlines()) > threshold
        self.round = self.input_bytes = self.output_bytes = 0
        self.error = None
        self.final = None

    def reply(self, request):
        self.round += 1
        self.input_bytes += len(compact(request).encode())
        case, enabled = self.case, self.enabled
        prior = [x["output"] for x in request["input"] if x["type"] == "function_call_output"]
        output = compact(prior[-1]) if prior else ""
        if self.round == 1:
            if case in ("native", "verify"):
                name, args = "read_mcp_resource", {"server": "fixture", "uri": "fixture:///" + LARGE}
            elif (case == "generate" and enabled) or case in WRITER_FAILURES:
                name, args = "mcp__fixture__generate", dict(spec=SPEC, reference=REFERENCE, target=TARGET)
                if case == "outside":
                    args["target"] = "../test_palette.py"
            elif case in ("file", "small", "range", "generate"):
                path = {"small": SMALL, "generate": REFERENCE}.get(case, LARGE)
                name, args = "mcp__fixture__read", {"path": path}
                if case == "range":
                    args.update(start=360, count=1)
            else:
                cmd = "grep -n 'catalog color' catalog.txt" if case == "search" else "cat catalog.txt"
                name, args = "exec_command", {"cmd": cmd}
        elif self.round == 2 and case == "verify":
            assert f"{LARGE}:360: catalog color: {COLOR}" in output and ROW not in output
            name, args = "mcp__fixture__read", dict(path=LARGE, start=360, count=1)
        elif self.round == 2 and case == "generate" and not enabled:
            assert "COLOR" in output and COLOR in output, "reference not received"
            name, args = "mcp__fixture__create", dict(target=TARGET, content=test_source(COLOR))
        else:
            assert prior and self.round <= 3, "missing tool output or unexpected retry"
            if case == "unavailable" or case in WRITER_FAILURES:
                assert "Delegation failed" in output and ROW not in output and COLOR not in output
                final = "Delegation failed"
            elif case == "generate":
                assert "Created " + TARGET in output
                if enabled:
                    assert "assertEqual" not in compact(request["input"])
                final = "Created " + TARGET
            else:
                assert "catalog color: " + COLOR in output, "missing fixture answer: " + output[:500]
                delegated = enabled and self.broad and case in ("native", "file", "shell")
                assert ("Local delegation:" in output) == delegated
                assert (ROW in compact(request["input"])) == (
                    case in ("native", "file", "shell", "primary") and not delegated)
                if delegated:
                    assert f"{LARGE}:360:" in output, "missing source attribution"
                final = COLOR
            self.final = final
            return {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": final, "annotations": []}]}
        namespace = {}
        if name.startswith("mcp__fixture__"):
            namespace = {"namespace": "mcp__fixture"}
            name = name.split("__")[-1]
        return {"type": "function_call", "id": f"fc_{self.round}", "call_id": f"call_{self.round}",
                "name": name, **namespace, "arguments": compact(args)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        primary = self.server.primary
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or "Transfer-Encoding" in self.headers:
                raise ValueError("expected one bounded content length")
            n = int(lengths[0])
            if self.path != "/v1/responses" or not 0 < n < 2_000_000:
                raise ValueError("unexpected request")
            raw = self.rfile.read(n)
            if len(raw) != n:
                raise ValueError("incomplete fixture request")
            item = self.server.dispatch(json.loads(raw))
            primary.output_bytes += len(compact(item).encode())
            events = [("response.output_item.done", {"item": item}),
                      ("response.completed", {"response": {"id": f"resp_{primary.round}",
                                                           "status": "completed"}})]
            body = "".join(f"data: {compact(dict(type=k, **v))}\n\n" for k, v in events).encode()
        except Exception as exc:
            primary.error = f"{type(exc).__name__}: {exc}"
            self.close_connection = True
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run(case, enabled, threshold):
    binary = shutil.which("codex")
    if not binary or sys.platform != "darwin" or Path("/etc/codex").exists():
        raise RuntimeError("requires installed Codex and isolated macOS sandbox; no fallback")
    with tempfile.TemporaryDirectory(dir="/tmp") as temp, FixtureServer(Handler) as server:
        base = Path(temp).resolve()
        root, home, scripts = [base / s for s in ("fixture", "home", "scripts")]
        for path in (root, home, scripts):
            path.mkdir()
        for name in ("pilot.py", "worker.py", "fixtures.py", "fixture_mcp.py"):
            shutil.copyfile(HERE / name, scripts / name)
        for name, data in FILES.items():
            (root / name).write_text(data)
        task = SPEC if case in ("generate", *WRITER_FAILURES) else "primary" if case == "primary" else QUESTION
        meter = base / "worker-bytes"
        port = server.server_port
        python = "/usr/bin/python3"
        hook = [python, "-Es", str(scripts / "pilot.py"), "--root", str(root),
                "--task", task, "--meter", str(meter), "--threshold", str(threshold)]
        if enabled:
            hook.append("--enable")
        if case == "unavailable":
            hook.append("--unavailable")
        if case == "timeout":
            hook.extend(["--timeout", "0.000001"])
        # No hooks at all on default/direct runs.
        if enabled:
            (home / "hooks.json").write_text(compact({"hooks": {"PreToolUse": [
                {"hooks": [{"type": "command", "command": shlex.join(hook)}]}]}}))
        (home / "config.toml").write_text(f'''
model = "fixture"
model_provider = "fixture"
approval_policy = "never"
allow_login_shell = false
analytics.enabled = false
feedback.enabled = false
check_for_update_on_startup = false
web_search = "disabled"
[features]
plugins = false
apps = false
shell_snapshot = false
enable_request_compression = false
[model_providers.fixture]
name = "Offline fixture"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
[mcp_servers.fixture]
command = "{python}"
default_tools_approval_mode = "approve"
args = {compact(["-Es", str(scripts / "fixture_mcp.py"), str(root)])}
required = true
''')
        cmd = [binary, "exec", "--ephemeral", "--trust",
               "--sandbox", "danger-full-access", "--color", "never", "-o", str(base / "last")]
        if enabled:
            cmd.append("--dangerously-bypass-hook-trust")
        cmd.append(task if task != "primary" else "Review the fixture's color decision locally.")
        # Refuse external connections even if a client default changes. No user
        # config, credentials, shell startup files, or original checkout in scope.
        # macOS cannot nest seatbelt profiles. Apply the *outer* one to the
        # entire client tree, not just the model's shell. Only this disposable
        # directory is writable, and even read access is restricted.
        profile = (f'(version 1)(allow default)(deny network-outbound)(deny file-write*)'
                   f'(allow network-outbound (remote ip "localhost:{port}"))'
                   f'(allow file-read* file-write* (subpath "{base}") (literal "/dev/null"))'
                   '(deny file-read-data (subpath "/Users") (subpath "/Volumes")'
                   ' (subpath "/private/var/root"))')
        env = dict(PATH="/usr/bin:/bin", HOME=str(home), CODEX_HOME=str(home),
                   TMPDIR=str(base), SHELL="/bin/sh", GIT_CONFIG_NOSYSTEM="1")
        git = partial_run_git(root, env)
        git("init", "-q")
        git("add", "--", *FILES)
        tree = git("write-tree").stdout.strip()
        if tree != FIXTURE_TREE:
            raise RuntimeError(f"fixture tree mismatch: {tree}")
        if case == "missing":
            (root / REFERENCE).unlink()
        if case == "collision":
            (root / TARGET).write_text("existing work\n")
        before = git("status", "--porcelain", "--untracked-files=all").stdout
        sandbox = ["/usr/bin/sandbox-exec", "-p", profile]
        version = subprocess.run([*sandbox, binary, "--version"], cwd=root, env=env,
                                 check=True, capture_output=True, text=True).stdout.strip()
        if version != "codex-cli 0.169.1":
            raise RuntimeError(f"untested client {version}; refusing to start session")
        primary = ScriptedPrimary(case, enabled, threshold)
        with server.running(primary):
            start = time.perf_counter()
            p = subprocess.run([*sandbox, *cmd], cwd=root, stdin=subprocess.DEVNULL,
                               env=env, capture_output=True, text=True, timeout=server.session_seconds)
            elapsed = time.perf_counter() - start
        if primary.error or p.returncode or not primary.final:
            raise RuntimeError(f"exit={p.returncode} round={primary.round} {primary.error}\n{p.stderr[-4000:]}")
        assert (base / "last").read_text().strip() == primary.final
        if case in WRITER_FAILURES:
            status = subprocess.run([*sandbox, "/usr/bin/git", "status", "--porcelain",
                                     "--untracked-files=all"], cwd=root, env=env, text=True,
                                    capture_output=True, check=True, timeout=5)
            assert status.stdout == before
            assert not (base / TARGET).exists()
            if case == "collision":
                assert (root / TARGET).read_text() == "existing work\n"
        calls = [json.loads(l) for l in meter.read_text().splitlines()] if meter.exists() else []
        assert sum(x[0] > 0 for x in calls) == int(enabled and (
            case in ("verify", "generate", "timeout", "collision") or
            (primary.broad and case in ("native", "file", "shell"))))
        if case == "generate":
            print(verify_generated(root), file=sys.stderr)
        estimates = [math.ceil(n / 4) for n in (primary.input_bytes, primary.output_bytes,
                     sum(x[0] for x in calls), sum(x[1] for x in calls))]
        return dict(case=case, enabled=enabled, fixture_tree=tree,
                    seconds=round(elapsed, 3), approx_tokens=estimates,
                    result=primary.final)


def partial_run_git(root, env):
    def git(*args, check=True):
        return subprocess.run(["/usr/bin/git", *args], cwd=root, env=env,
                              check=check, capture_output=True, text=True)
    return git


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Verification requires assertions; remove -O.")
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=(*CASES, "all"))
    parser.add_argument("--route", action="store_true")
    parser.add_argument("--threshold", type=int, default=350)
    args = parser.parse_args()
    if args.case in ("verify", "unavailable", *WRITER_FAILURES) and not args.route:
        parser.error("this scenario requires --route")
    if args.threshold < 1 or (args.threshold != 350 and args.case not in ("native", "file", "shell", "small")):
        parser.error("a custom positive threshold applies to individual read comparisons")
    runs = [(args.case, args.route)] if args.case != "all" else (
        [(c, e) for c in ("native", "file", "shell", "small", "generate") for e in (False, True)]
        + [(c, True) for c in ("range", "search", "verify", "primary", "unavailable", *WRITER_FAILURES)])
    for case, enabled in runs:
        print(json.dumps(run(case, enabled, args.threshold)), flush=True)
