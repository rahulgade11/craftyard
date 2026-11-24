import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hosted_advisory as h


class HostedTests(unittest.TestCase):
    def setUp(self):
        self.repo = "org/demo"
        self.policy, self.head = "a" * 40, "b" * 40
        self.pr = dict(number=8, base=dict(repo=dict(full_name=self.repo), ref="main",
                                           sha=self.policy), head=dict(sha=self.head),
                       state="open", draft=False, labels=[])
        self.run = dict(id=1, run_number=1, head_sha=self.policy, head_branch="main",
                        display_title="Classify PR 8", path=h.WORKFLOW, event="workflow_run",
                        repository=dict(full_name=self.repo), status="completed")
        self.records = []

    def read(self, path):
        if path == "repos/org/demo/pulls/8":
            return self.pr
        if path.endswith("attempts/1/jobs?per_page=100"):
            return dict(total_count=len(self.records), jobs=self.records)
        if path.endswith("advisory-classifier.yml/runs?event=workflow_run&branch=main&per_page=100&page=1"):
            return dict(workflow_runs=[self.run] if self.records else [])
        self.fail(path)

    def invoke(self, action, *, event_head=None):
        signal = [8, self.policy, event_head or self.pr["head"]["sha"], self.pr["draft"],
                  self.pr["state"] == "open", bool(self.pr["labels"]), action]
        with tempfile.TemporaryDirectory() as d:
            files = {k: str(Path(d, k)) for k in ("GITHUB_EVENT_PATH", "GITHUB_STEP_SUMMARY",
                                                   "GITHUB_OUTPUT")}
            Path(files["GITHUB_EVENT_PATH"]).write_text(json.dumps(dict(workflow_run=dict(
                display_title=json.dumps(signal), path=h.SIGNAL, event="pull_request_target",
                conclusion="success", repository=dict(full_name=self.repo)))))
            with patch.dict(os.environ, dict(files, GITHUB_REPOSITORY=self.repo,
                            GITHUB_SHA=self.policy, GITHUB_REF="refs/heads/main",
                            GITHUB_RUN_ATTEMPT="1", GITHUB_RUN_ID="2", GITHUB_RUN_NUMBER="2")
                            ), patch.object(h, "api", self.read):
                h.main()
            record = Path(files["GITHUB_OUTPUT"]).read_text().strip().split("=", 1)[1]
            self.records = [dict(name="checkpoint " + record, conclusion="success")]
            return Path(files["GITHUB_STEP_SUMMARY"]).read_text()

    def test_checkpoint_lifecycle(self):
        self.assertIn("request advisory assessment", self.invoke("opened"))
        self.assertIn("skip.", self.invoke("edited"))
        self.pr["head"]["sha"] = "c" * 40
        self.assertIn("invalidate prior assessment → request advisory assessment",
                      self.invoke("synchronize"))
        self.pr["labels"] = [dict(name="Hold")]
        self.assertIn("invalidate prior assessment.", self.invoke("labeled"))
        self.assertIn("skip.", self.invoke("edited"))

    def test_stale_or_missing_evidence_fails(self):
        with self.assertRaisesRegex(ValueError, "no retained"):
            self.invoke("edited")
        self.invoke("opened")
        with self.assertRaisesRegex(ValueError, "superseded"):
            self.invoke("edited", event_head="c" * 40)
        self.run["head_sha"] = "d" * 40
        with self.assertRaisesRegex(ValueError, "misbound"):
            self.invoke("edited")
        self.run["event"] = "pull_request"
        with self.assertRaisesRegex(ValueError, "ordering"):
            self.invoke("edited")

    def test_changed_final_readback(self):
        current = h.live(self.read, self.repo, 8, self.policy)
        self.pr["draft"] = True
        observations = iter([current, h.live(self.read, self.repo, 8, self.policy)])
        with self.assertRaisesRegex(ValueError, "during classification"):
            h.reconcile(current, None, lambda: next(observations))
