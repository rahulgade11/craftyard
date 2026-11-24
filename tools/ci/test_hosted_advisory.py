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
                       state="open", draft=False, labels=[], created_at="2026-01-01T00:00:00Z")
        self.template = dict(head_sha=self.policy, head_branch="main",
                        display_title="Classify PR 8", path=h.WORKFLOW, event="workflow_run",
                        repository=dict(full_name=self.repo), status="completed",
                        created_at=self.pr["created_at"])
        self.runs = []
        self.jobs = {}
        self.first_attempts = {}
        self.sequence = 0

    def read(self, path):
        if path == "repos/org/demo/pulls/8":
            return self.pr
        if path.endswith("/attempts/1"):
            run_id = int(path.split("/runs/")[1].split("/")[0])
            return self.first_attempts.get(run_id) or dict(
                next(r for r in self.runs if r["id"] == run_id), run_attempt=1)
        if path.endswith("attempts/1/jobs?per_page=100"):
            records = self.jobs[int(path.split("/runs/")[1].split("/")[0])]
            return dict(total_count=len(records), jobs=records)
        if path.endswith("advisory-classifier.yml/runs?event=workflow_run&branch=main&per_page=100&page=1"):
            return dict(workflow_runs=self.runs)
        self.fail(path)

    def invoke(self, action, *, event_head=None):
        self.sequence += 1
        seq = self.sequence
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
                            GITHUB_RUN_ATTEMPT="1", GITHUB_RUN_ID=str(seq),
                            GITHUB_RUN_NUMBER=str(seq))
                            ), patch.object(h, "api", self.read):
                try:
                    h.main()
                finally:
                    self.runs.insert(0, dict(self.template, id=seq, run_number=seq,
                                             conclusion="failure"))
                    self.jobs[seq] = []
            outputs = dict(line.split("=", 1) for line in Path(files["GITHUB_OUTPUT"])
                           .read_text().splitlines())
            record = outputs["state"]
            self.jobs[seq] = [dict(name="checkpoint " + record, conclusion="success")]
            self.runs[0]["conclusion"] = "success"
            summary = Path(files["GITHUB_STEP_SUMMARY"])
            self.precommit_report = summary.read_text() if summary.exists() else ""
            return outputs.get("decision", self.precommit_report)

    def test_superseded_open_then_first_current_observation(self):
        with self.assertRaisesRegex(ValueError, "superseded"):
            self.invoke("opened", event_head="c" * 40)
        self.assertIn("request advisory assessment", self.invoke("synchronize"))
        self.assertIn("skip", self.invoke("edited"))

    def test_cancellation_between_proposal_and_checkpoint(self):
        self.pr["draft"] = True
        self.invoke("opened")
        self.pr["draft"] = False
        proposal = self.invoke("ready_for_review")
        self.assertIn("request advisory assessment", proposal)
        # Cancel before commit, then process the same observation again.
        self.jobs[2][0]["conclusion"] = self.runs[0]["conclusion"] = "cancelled"
        self.assertNotIn("request advisory assessment", self.precommit_report)
        self.assertEqual(proposal, self.invoke("edited"))
        # Cancel only the downstream report: successful checkpoint still counts.
        self.runs[0]["conclusion"] = "cancelled"
        self.assertIn("skip", self.invoke("edited"))

    def test_checkpoint_lifecycle(self):
        self.assertIn("request advisory assessment", self.invoke("opened"))
        self.assertIn("skip.", self.invoke("edited"))
        self.pr["head"]["sha"] = "c" * 40
        self.assertIn("invalidate prior assessment → request advisory assessment",
                      self.invoke("synchronize"))
        self.pr["labels"] = [dict(name="Hold")]
        self.assertIn("invalidate prior assessment.", self.invoke("labeled"))
        self.assertIn("skip.", self.invoke("edited"))

    def test_failed_first_checkpoint_then_successful_selective_rerun(self):
        self.invoke("opened")
        self.jobs[1][0]["conclusion"] = "failure"
        self.first_attempts[1] = dict(self.runs[0], run_attempt=1, conclusion="failure")
        self.runs[0].update(run_attempt=2, conclusion="success")
        self.assertIn("request advisory assessment", self.invoke("edited"))
        self.assertIn("skip.", self.invoke("edited"))

    def test_checkpoint_and_report_are_first_attempt_jobs(self):
        workflow = (Path(__file__).resolve().parents[2] / h.WORKFLOW).read_text()
        for job in ("checkpoint", "report"):
            with self.subTest(job=job):
                body = workflow.split(f"\n  {job}:\n", 1)[1]
                lines = []
                for line in body.splitlines():
                    if line and not line.startswith("    "):
                        break
                    lines.append(line)
                self.assertIn("    if: ${{ github.run_attempt == '1' }}", lines)

    def test_stale_or_missing_evidence_fails(self):
        self.sequence = 1  # a deleted run is not proof there was no commit
        with self.assertRaisesRegex(ValueError, "no retained"):
            self.invoke("edited")
        self.sequence = 0
        self.runs.clear()
        self.invoke("opened")
        with self.assertRaisesRegex(ValueError, "superseded"):
            self.invoke("edited", event_head="c" * 40)
        self.runs[-1]["head_sha"] = "d" * 40
        with self.assertRaisesRegex(ValueError, "misbound"):
            self.invoke("edited")
        self.runs[-1]["event"] = "pull_request"
        with self.assertRaisesRegex(ValueError, "ordering"):
            self.invoke("edited")

    def test_changed_final_readback(self):
        current = h.live(self.read, self.repo, 8, self.policy)
        self.pr["draft"] = True
        observations = iter([current, h.live(self.read, self.repo, 8, self.policy)])
        with self.assertRaisesRegex(ValueError, "during classification"):
            h.reconcile(current, None, lambda: next(observations))
