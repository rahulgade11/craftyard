"""Exercise both workflow commands; only the GitHub and provider boundaries are fakes."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import openai_advisory as a
from review_packet import packet


class DispatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "objects"
        subprocess.run(["git", "init", "--bare", "-q", self.repo], check=True)
        self.base = self.commit("one \n")
        self.head = self.commit("one\n", self.base)
        self.slug = "rahulgade11/craftyard"
        self.env = dict(GITHUB_SHA=self.base, GITHUB_REF="refs/heads/main",
                        GITHUB_EVENT_NAME="workflow_run", GITHUB_RUN_ATTEMPT="1",
                        GITHUB_RUN_ID="123", GITHUB_REPOSITORY=self.slug,
                        REVIEW_ENABLED="true", REVIEW_LOW_POLICY="prose-whitespace-v1",
                        GITHUB_OUTPUT=str(self.root / "output"),
                        GITHUB_STEP_SUMMARY=str(self.root / "summary"))
        self.comments = []
        self.labels = []
        self.active = True
        self.history = []
        self.jobs = {}
        self.configure("REQUEST")
        self.ask = Mock(side_effect=self.model)

    def git(self, args, data):
        return subprocess.check_output(["git", "-C", self.repo, *args], input=data).decode().strip()

    def commit(self, content, parent=None, *, code=False):
        # Inert fixture objects, no checkout, git credentials, identity or network needed.
        blob = self.git(["hash-object", "-w", "--stdin"], content.encode())
        if code:
            caller = self.git(["hash-object", "-w", "--stdin"], b"from value import value\n")
            unit = self.git(["hash-object", "-w", "--stdin"], b"from value import value\nassert value() == 1\n")
            pkg = self.git(["mktree"], (f"100644 blob {blob}\tvalue.py\n"
                            f"100644 blob {caller}\tcaller.py\n100644 blob {unit}\ttest_value.py\n").encode())
            packages = self.git(["mktree"], f"040000 tree {pkg}\texample\n".encode())
            tree = self.git(["mktree"], f"040000 tree {packages}\tpackages\n".encode())
        else:
            docs = self.git(["mktree"], f"100644 blob {blob}\tnote.txt\n".encode())
            tree = self.git(["mktree"], f"040000 tree {docs}\tdocs\n".encode())
        parents = f"parent {parent}\n" if parent else ""
        who = "fixture <fixture@example.invalid> 1 +0000"
        return self.git(["hash-object", "-t", "commit", "-w", "--stdin"],
                        f"tree {tree}\n{parents}author {who}\ncommitter {who}\n\nfixture\n".encode())

    def configure(self, decision):
        self.env["STATE"] = json.dumps([self.slug, self.base, 43, self.base, self.head,
                                        False, True, False, "REQUESTED", decision])
        run = self.record(json.loads(self.env["STATE"]))
        self.env["REQUEST_ID"] = str(run["id"])
        self.env["REVIEW_EXPORT_SHA256"] = a.digest(self.collect(a.binding(self.env)))

    def record(self, state, *, checkpoint="success", conclusion="success"):
        seq = len(self.history) + 1
        run = dict(id=9000+seq, run_number=seq, repository=dict(full_name=self.slug),
                   run_attempt=1, head_branch="main", head_sha=self.base, status="completed",
                   conclusion=conclusion, path=".github/workflows/advisory-classifier.yml",
                   event="workflow_run", display_title="Classify PR 43")
        self.history.insert(0, run)
        self.jobs[run["id"]] = [dict(name="checkpoint " + json.dumps(state),
                                     conclusion=checkpoint, status="completed",
                                     run_id=run["id"], head_sha=self.base)]
        return run

    def collect(self, b):
        return packet(self.repo, b)

    def read(self, path):
        root = f"repos/{self.slug}"
        if path == root + "/actions/workflows/advisory-classifier.yml/runs?per_page=100&page=1":
            return dict(total_count=len(self.history), workflow_runs=self.history)
        if "/actions/runs/" in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            if path.endswith("/attempts/1"):
                return next(r for r in self.history if r["id"] == rid)
            if path.endswith("/attempts/1/jobs?per_page=100"):
                return dict(total_count=len(self.jobs[rid]), jobs=self.jobs[rid])
        if path == root + "/pulls/43":
            return dict(number=43, base=dict(repo=dict(full_name=self.slug), ref="main",
                                             sha=self.base), head=dict(sha=self.head),
                        state="open", draft=False, labels=self.labels)
        if path == root + "/branches/main":
            return dict(commit=dict(sha=self.base))
        if path in (root + "/actions/workflows/advisory-classifier.yml",
                    root + "/actions/workflows/openai-advisory.yml"):
            return dict(state="active" if self.active else "disabled_manually")
        if path == root + "/issues/43/comments?per_page=100&page=1":
            return self.comments
        if path.startswith(root + "/issues/comments/"):
            return self.comments[int(path.rsplit("/", 1)[1]) - 1]
        self.fail(path)

    def send(self, path, body):
        self.assertEqual(path, f"repos/{self.slug}/issues/43/comments")
        c = dict(id=len(self.comments) + 1, user=dict(id=a.BOT_ID), body=body,
                 issue_url=f"https://api.github.com/repos/{self.slug}/issues/43")
        self.comments.append(c)
        return c

    def model(self, p, key):
        self.assertEqual(key, "offline-test-only")
        self.assertNotIn(key, a.wire(p))
        b = p["binding"]
        return dict(base=b["base"], head=b["head"], policy=b["policy"], model=a.MODEL,
                    packet_sha256=a.digest(p), reviewed_paths=p["paths"], risk="LOW",
                    complete=True, limitations=[], findings=[], routing=a.LOW)

    def command(self, verb):
        with ExitStack() as stack:
            env = dict(self.env)
            if verb == "review":
                env["OPENAI_API_KEY"] = "offline-test-only"
            stack.enter_context(patch.dict(os.environ, env, clear=True))
            stack.enter_context(patch.object(sys, "argv", ["advisory", verb]))
            for name, fake in [("api", self.read), ("post", self.send), ("provider", self.ask),
                               ("fetch_packet", self.collect)]:
                stack.enter_context(patch.object(a, name, fake))
            a.main()
        if verb == "review":
            out = Path(env["GITHUB_OUTPUT"]).read_text().splitlines()[-1]
            self.env["EVIDENCE"] = out.split("=", 1)[1]

    def test_committed_request_publish_replay_and_new_head(self):
        self.command("review")
        self.command("publish")
        self.command("publish")
        self.assertEqual(len(self.comments), 1)
        self.assertTrue(self.comments[0]["body"].startswith(a.LOW))
        old = self.head
        self.head = self.commit("two\n", old)
        self.configure("INVALIDATE+REQUEST")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.command("publish")
        self.command("review")
        self.command("publish")
        self.assertEqual(len(self.comments), 2)
        self.assertIn(self.head, self.comments[1]["body"])
        self.assertTrue(self.comments[1]["body"].startswith(a.HUMAN))
        self.assertEqual(self.ask.call_count, 2)

    def test_export_approval_does_not_own_classifier_lock(self):
        workflows = Path(__file__).resolve().parents[2] / ".github/workflows"
        classifier = (workflows / "advisory-classifier.yml").read_text()
        self.assertIn("concurrency:", classifier)
        self.assertNotIn("environment: openai-advisory", classifier)
        consumer = (workflows / "openai-advisory.yml").read_text()
        self.assertIn("workflows: [Advisory event classification]", consumer)
        self.assertIn("environment: openai-advisory", consumer)
        self.assertNotIn("group: advisory-classifier-", consumer)

    def test_distinct_run_reuses_identical_comment_but_rejects_conflict(self):
        self.command("review")
        self.command("publish")
        original = self.comments[0].copy()
        self.env["GITHUB_RUN_ID"] = "456"
        self.command("publish")
        self.assertEqual(self.comments, [original])
        self.env["REVIEW_LOW_POLICY"] = ""
        with self.assertRaisesRegex(ValueError, "conflicting recommendation"):
            self.command("publish")
        self.assertEqual(self.comments, [original])

    def test_independent_object_stores_produce_same_export_digest(self):
        binding = a.binding(self.env)
        self.git(["update-ref", "refs/heads/trial", self.head], b"")
        clone = self.root / "independent"
        subprocess.run(["git", "clone", "--quiet", "--bare", "--no-local",
                        str(self.repo), str(clone)], check=True)
        for key, value in [("diff.noprefix", "true"), ("color.diff", "always"),
                           ("core.abbrev", "12"), ("diff.algorithm", "histogram")]:
            subprocess.run(["git", "-C", clone, "config", key, value], check=True)
        self.assertEqual(a.digest(packet(self.repo, binding)), a.digest(packet(clone, binding)))

    def test_malformed_or_missing_output_requires_human(self):
        self.ask.side_effect = lambda p, key: {}
        self.command("review")
        self.command("publish")
        self.assertIn(a.UNAVAILABLE, self.comments[0]["body"])
        self.assertTrue(self.comments[0]["body"].startswith(a.HUMAN))
        self.env["EVIDENCE"] = "{}"
        with self.assertRaises(ValueError):
            self.command("publish")
        self.assertEqual(len(self.comments), 1)

    def test_code_diff_and_context_reach_provider_and_finding_reaches_comment(self):
        self.base = self.commit("def value(): return 1\n", code=True)
        self.head = self.commit("def value(): return 0\n", self.base, code=True)
        self.env["GITHUB_SHA"] = self.base
        self.configure("REQUEST")
        def assess(p, key):
            path = "packages/example/value.py"
            self.assertEqual(p["paths"], [path])
            self.assertIn("-def value(): return 1", p["diff"])
            self.assertIn("+def value(): return 0", p["diff"])
            self.assertIn("packages/example/caller.py", p["files"][self.head])
            self.assertIn("packages/example/test_value.py", p["files"][self.head])
            return dict(self.model(p, key), findings=[dict(path=path, line=1,
                                                            reason="incorrect behavior")])
        self.ask.side_effect = assess
        self.command("review")
        self.command("publish")
        self.assertTrue(self.comments[0]["body"].startswith(a.HUMAN))
        self.assertIn("incorrect behavior", self.comments[0]["body"])

    def test_low_requires_approved_policy_complete_evidence_and_no_conflicts(self):
        p = self.collect(a.binding(self.env))
        r = self.model(p, "offline-test-only")
        self.assertEqual(a.opinion(p, r, {}), a.HUMAN)
        for fields in (dict(complete=False), dict(risk="UNKNOWN"), dict(routing=a.HUMAN),
                       dict(limitations=["missing caller context"])):
            self.assertEqual(a.opinion(p, dict(r, **fields), self.env), a.HUMAN)
        for fields in (dict(reviewed_paths=[]), dict(policy=self.head), dict(extra="ignored")):
            with self.assertRaises(ValueError):
                a.opinion(p, dict(r, **fields), self.env)

    def test_no_export_without_consent_or_supported_packet(self):
        self.env["REVIEW_EXPORT_SHA256"] = ""
        self.command("review")
        self.assertIn(a.UNAVAILABLE, self.env["EVIDENCE"])
        self.collect = Mock(side_effect=ValueError("unsupported mode"))
        self.command("review")
        self.command("publish")
        self.assertIn(a.HUMAN, self.comments[0]["body"])
        self.ask.assert_not_called()

    def test_hold_shutdown_and_skip_cannot_publish(self):
        self.command("review")
        self.labels = [dict(name="hold")]
        with self.assertRaises(ValueError):
            self.command("publish")
        self.labels = []
        self.active = False
        with self.assertRaises(ValueError):
            self.command("publish")
        self.active = True
        self.env["STATE"] = self.env["STATE"].replace('"REQUEST"', '"SKIP"')
        with self.assertRaises(ValueError):
            self.command("review")
        self.assertFalse(self.comments)
        self.ask.assert_called_once()

    def test_transport_pins_no_tools_and_strict_schema(self):
        p = self.collect(a.binding(self.env))
        report = self.model(p, "offline-test-only")
        with patch.object(a.http.client, "HTTPSConnection") as factory:
            conn = factory.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = a.wire(dict(model=a.MODEL, choices=[
                dict(finish_reason="stop", message=dict(content=a.wire(report)))])).encode()
            self.assertEqual(a.provider(p, "offline-test-only"), report)
            factory.assert_called_once_with("api.openai.com", timeout=60)
            method, url, raw, _ = conn.request.call_args.args
            self.assertEqual((method, url), ("POST", "/v1/chat/completions"))
            payload = json.loads(raw)
            self.assertNotIn("tools", payload)
            self.assertTrue(payload["response_format"]["json_schema"]["strict"])
            self.assertNotIn("offline-test-only", raw)
            response.status = 429
            with self.assertRaises(ValueError):
                a.provider(p, "offline-test-only")

    def test_same_head_hold_release_replaces_request(self):
        self.command("review")
        old = dict(self.env)
        state = json.loads(self.env["STATE"])
        self.record(state[:7] + [True, "INACTIVE", "INVALIDATE"])
        self.configure("REQUEST")
        replacement = self.env
        self.env = old
        with self.assertRaises(ValueError):
            self.command("review")
        with self.assertRaises(ValueError):
            self.command("publish")
        self.env = replacement
        with self.assertRaises(ValueError):
            self.command("publish")  # same bytes, but old provider evidence
        self.command("review")
        self.command("publish")
        self.assertEqual(len(self.comments), 1)
        self.assertEqual(self.ask.call_count, 2)

    def test_successful_checkpoint_outlives_failed_or_cancelled_report(self):
        for conclusion in ("failure", "cancelled"):
            with self.subTest(conclusion=conclusion):
                run = self.record(json.loads(self.env["STATE"]), conclusion=conclusion)
                self.assertEqual(a.committed(self.env, run, self.read)[-1], "REQUEST")
                self.env["REQUEST_ID"] = str(run["id"])
                self.command("review")
                self.command("publish")
                self.jobs[run["id"]][0]["conclusion"] = conclusion
                with self.assertRaisesRegex(ValueError, "uncommitted"):
                    a.committed(self.env, run, self.read)
                with self.assertRaisesRegex(ValueError, "uncommitted"):
                    self.command("review")
        self.assertEqual(len(self.comments), 2)

    def test_duplicate_skip_preserves_request_but_ledger_gap_withholds(self):
        state = json.loads(self.env["STATE"])
        state[-1] = "SKIP"
        self.record(state)
        self.record(state)
        self.command("review")
        self.command("publish")
        p = self.ask.call_args.args[0]
        self.assertEqual(p["request_id"], int(self.env["REQUEST_ID"]))
        self.assertIn(a.digest(p), self.comments[0]["body"])
        self.history.pop(1)
        with self.assertRaisesRegex(ValueError, "incomplete classifier history"):
            self.command("review")
        with self.assertRaisesRegex(ValueError, "incomplete classifier history"):
            self.command("publish")
        self.ask.assert_called_once()

    def test_replacement_during_provider_call_disqualifies_result(self):
        def replace_request(p, key):
            self.record(json.loads(self.env["STATE"]))
            return self.model(p, key)
        self.ask.side_effect = replace_request
        with self.assertRaisesRegex(ValueError, "superseded"):
            self.command("review")
        self.assertNotIn("EVIDENCE", self.env)
        self.assertFalse(self.comments)

    def test_workflow_dispatch_and_secret_separation(self):
        w = (Path(__file__).resolve().parents[2] /
             ".github/workflows/openai-advisory.yml").read_text()
        review, publisher = w.split("\n  review_diff:\n")[1].split("\n  publish_review:\n")
        self.assertIn("needs: committed", review)
        self.assertNotIn("workflow_run.conclusion == 'success'", w)
        for job in (review, publisher):
            self.assertIn("REQUEST_ID: ${{ github.event.workflow_run.id }}", job)
        self.assertNotIn(": write", review)
        self.assertIn("needs.committed.outputs.state != ''", review)
        self.assertIn("needs: [committed, review_diff]", publisher)
        self.assertNotIn("secrets.", publisher)
        self.assertNotIn("environment:", publisher)

    def test_completed_checkpoint_dispatch_while_old_approval_waits(self):
        old = self.env.copy()
        source = dict(id=123, repository=dict(full_name=self.slug), run_attempt=1,
                      head_branch="main", head_sha=self.base, status="completed",
                      conclusion="success", path=".github/workflows/advisory-classifier.yml",
                      event="workflow_run", display_title="Classify PR 43")
        def read(path):
            if path.endswith("/runs/123/attempts/1"):
                return source
            if path.endswith("/runs/123/attempts/1/jobs?per_page=100"):
                return dict(total_count=1, jobs=[dict(name="checkpoint " + self.env["STATE"],
                            conclusion="success", status="completed", run_id=123, head_sha=self.base)])
            self.fail(path)
        self.assertEqual(a.committed(self.env, source, read)[-1], "REQUEST")
        self.head = self.commit("new head\n", self.head)
        self.configure("INVALIDATE+REQUEST")
        self.assertEqual(a.committed(self.env, source, read)[-1], "INVALIDATE+REQUEST")
        with self.assertRaises(ValueError):
            a.review(old, self.read, self.collect, self.ask)
        state = json.loads(self.env["STATE"])
        state[-3:] = [True, "INACTIVE", "INVALIDATE"]
        self.env["STATE"] = json.dumps(state)
        self.assertIsNone(a.committed(self.env, source, read))
        with self.assertRaises(ValueError):
            a.committed(self.env, dict(source, path="other.yml"), read)
        self.ask.assert_not_called()
