# Offline Codex I/O pilot

Nothing is installed or enabled in Craftyard. This is a synthetic-only experiment for
[issue #46](https://github.com/rahulgade11/craftyard/issues/46), not a router for private
source. The primary is a scripted loopback Responses fixture, the worker is a deterministic
Python subprocess, and the **client is the installed, unmodified `codex exec`**. No LLM runs.

From the repository root on macOS with Codex CLI 0.169.1, `/usr/bin/python3` (3.9+),
Git, `/usr/bin/sandbox-exec` and the existing macOS Command Line Tools
at `/Library/Developer/CommandLineTools` (for the confined verifier):

```sh
python3 tools/io_pilot/benchmark.py native             # default: no hook
python3 tools/io_pilot/benchmark.py native --route     # one disposable opt-in
python3 tools/io_pilot/benchmark.py shell --route --threshold 360
python3 tools/io_pilot/benchmark.py verify --route     # check cited line directly
python3 tools/io_pilot/benchmark.py all                # explicit paired comparison
python3 tools/io_pilot/harness_test.py --client        # inspect both actual verifier launches
bazelisk test //tools/io_pilot:all
```

Every sample starts a new process with its own `HOME`, `CODEX_HOME`, empty Git repository
populated with the same indexed tree, and no inherited API keys. The parent creates
only the three public inputs in `fixtures.py`. Fixture tools never take the host checkout
as their workspace. The outer macOS sandbox runs the **whole client tree**: outbound
connections only to the fixture port on localhost; no user-home or mounted-volume data
reads; filesystem writes limited to the temporary directory and `/dev/null`. macOS
cannot nest Seatbelt profiles, so the inner client sandbox is disabled **only inside**
that outer sandbox. The driver does not offer an unsandboxed fallback. The version gate
and scripted operations are deliberate. Do not use the temporary config with a real
provider or untrusted prompts. The hook trust override is for this disposable client
and the copied, reviewed local hook, not for a user's normal session.

The loopback listener accepts one request at a time, with a body under 2 MB and
one three-second deadline spanning headers, body and response. Receiving more bytes
does not reset it. The watchdog interrupts the active socket; dispatch checks the
deadline again. The session has a 35-second budget, and teardown interrupts any
remaining read and joins for at most one second. Failure is not retried.

## What routes

The opt-in writes a synchronous [Codex `PreToolUse` command hook](https://developers.openai.com/codex/hooks/)
to the temporary user `hooks.json`. `pilot.py` decides; `worker.py` handles only a fixed
fact-extraction question or a fixed unittest spec. The hook denies the original broad call
and supplies the verified worker answer in `permissionDecisionReason`. This means the
client sees a blocked original call with useful feedback, **not** a successful raw read.
The driver checks what actually arrives in the following primary request and the final
client output. It fails if filler or a false delegation reaches the caller.

- The native `read_mcp_resource` reads a named `fixture:///` resource via a
  [local stdio MCP server](https://developers.openai.com/codex/mcp/). The same policy covers
  the registered `fixture.read` file tool and `Bash` for literal `cat`, `cat --`, `cat -n`,
  `nl -ba`, `sed -n p` and `sed -n '1,$p'` on a named fixture. Over **350 lines** by
  default routes; exactly the threshold does not. This is not a general shell parser:
  ambiguous shell forms in the fixture read task are denied rather than evaluated.
- Small files, named line ranges, literal `sed -n` ranges, `head`/`tail` and
  simple literal `grep`/`rg` searches on approved fixtures stay local.
  `verify` follows the worker's `catalog.txt:360` citation with a real one-line read.
  Check cited sections directly before editing. Routing requires the exact fact question
  or generator spec; debugging, architecture, security decisions and reviews are not
  delegated. No changes to the review workflow.
- `fixture.generate` requires the narrow spec, `palette.py` reference and new
  `test_palette.py` path. The worker gets only the reference; the hook checks the
  returned template, stages privately, then hard-links exclusively. No replace or
  truncation, including on collision. The primary gets a receipt, not the file.
  The driver snapshots only the byte-verified reference and generated test into
  a fresh directory outside the client's workspace. It shows `git diff --no-index`
  and runs the actual unittest there, each under its own outer macOS sandbox.
  The unittest gets read access to the snapshot and system runtime, no network,
  no filesystem writes, no fork, and five seconds. Neither path runs Python from
  the client-writable directory on the host; there is no unconfined fallback.
- The flat input allowlist is checked **before opening**. No `.env`, private key, path
  traversal, symlink, hard-linked file or device is an eligible input. Input content
  must match the synthetic fixture and fit in 16 KiB. The adapter runs once with an
  empty environment, a two-second timeout and a 1 KiB response limit. Unavailable,
  timeout, malformed response and unsupported input are explicit failures. No paid or
  raw-read fallback; opting out means starting a fresh direct session. Codex hooks
  aren't a general security boundary; the outer sandbox and fixed corpus matter.

## What the comparison supports

Example run on fixture Git tree `4c911b19f85f7ad61a8220a465f46486fb1f2a89`.
Each cell is **primary in/out; worker in/out; elapsed seconds**. Estimates are compact
serialized request/response bytes divided by four, aggregated per side and rounded up;
they include repeated request context and schemas. They are not tokenizer, billing,
cache-hit or reasoning-token measurements. Times include the fresh client process and
tool round trips, excluding fixture setup, diff inspection and post-run tests.

| Same task/input | Hook off | Hook on | Observed result |
|---|---|---|---|
| Native broad read | 23372/74; 0/0; .155 | 21409/74; 1910/10; .312 | violet; cited line 360 |
| Registered file tool | 23269/69; 0/0; .139 | 21404/69; 1910/10; .274 | same answer |
| Shell `cat` | 23288/65; 0/0; .169 | 21400/65; 1910/10; .276 | same answer |
| One-line read | 21384/69; 0/0; .145 | 21403/69; 0/0; .228 | violet, no delegation |
| New unittest | 32279/156; 0/0; .143 | 21451/99; 30/38; .277 | identical diff, both tests pass |

**Do not roll out.** In the native example, about 1,963 primary input units are avoided
but the worker consumes about 1,920 input+output units. All five opt-in examples take
longer. The generation proxy saves a scripted round trip, not measured model effort.
One observation per mode is not a latency distribution or evidence of live answer quality.
Actual model charges across both sides: **$0**. Real total inference cost and savings
are **unknown** without approved backend(s), measured usage, prices and cache behavior.
The example says nothing about Spotify's workload. Before any live benchmark, the
owner must approve client/backend, allowed data and spend; no installed pilot or rollout.
