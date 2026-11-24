import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import dependency_gate as gate
import dependency_report as report


class UpdateTests(unittest.TestCase):
    def test_read_only_candidate_report(self):
        """Drive the workflow entry point with API and git responses, never a token."""
        repo = "sample/repo"
        base = dict(repo=dict(full_name=repo), sha="base", ref="main")
        head = dict(repo=dict(full_name=repo), sha="head", ref="dependabot/pip/sample")
        pr = dict(number=7, base=base, head=head, state="open", draft=False,
                  user=dict(id=gate.BOT), node_id="PR_sample")
        run = dict(pull_requests=[pr], actor=dict(id=gate.BOT), event="pull_request",
                   head_sha="head", id=1, run_attempt=1, path=gate.WORKFLOW)
        latest = dict(run, status="completed", conclusion="success")
        jobs = dict(total_count=1, jobs=[dict(name="bazel", head_sha="head", conclusion="success",
                    steps=[dict(name="Test in the Linux sandbox", conclusion="success")])])
        commit = dict(author=dict(id=gate.BOT), commit=dict(verification=dict(verified=True)))
        old = '[project]\ndependencies = ["sample==1"]\n'
        raw = ":100644 100644 abc def M\0packages/kvdb/pyproject.toml\0"
        for result, path, expected in [("success", raw, "Manual review required"),
                                       ("failure", raw, ""), ("pending", raw, ""),
                                       ("success", raw.replace("packages/kvdb/pyproject.toml", "README.md"), "")]:
            with tempfile.TemporaryDirectory() as tmp:
                event, output = Path(tmp, "event"), Path(tmp, "output")
                event.write_text(json.dumps(dict(workflow_run=run)))
                output.touch()
                responses = [pr, commit, dict(workflow_runs=[dict(latest, conclusion=result)]), jobs]
                refs = ["base", "", "head", "base", path, old, old.replace("1", "2")]
                with patch.dict(os.environ, GITHUB_REPOSITORY=repo, GITHUB_EVENT_PATH=str(event),
                                GITHUB_OUTPUT=str(output)), patch.object(gate, "api", side_effect=responses), \
                        patch.object(gate, "git", side_effect=refs):
                    summary = gate.candidate()
                if expected:
                    self.assertIn(expected, summary)
                else:
                    self.assertIsNone(summary)
                self.assertEqual(output.read_text(), "")

    def test_report(self):
        self.assertEqual(report.compare("tool", "1.9", "2.0"), "- UPDATE: tool 1.9 → 2.0")
        self.assertEqual(report.compare("tool", "2.0", "2.0"), "- Current: tool 2.0")
        with self.assertRaises(ValueError):
            report.compare("tool", "1.9", "2.0rc1")

    def test_equivalent_release_spellings(self):
        for short, padded in [("1.0", "1.0.0"), ("0.1.0", "0.1.0.0")]:
            for a, b in [(short, padded), (padded, short)]:
                with self.subTest(a=a, b=b):
                    self.assertEqual(report.compare("tool", a, b), f"- Current: tool {a}")
                    before = f'[project]\ndependencies = ["sample=={a}"]\n'
                    self.assertFalse(gate.library_update(before, before.replace(a, b)))

    def test_run_evidence(self):
        run = dict(event="pull_request", path=gate.WORKFLOW, id=1, run_attempt=1, head_sha="new")
        latest = dict(run, status="completed", conclusion="success")
        job = dict(name="bazel", head_sha="new", conclusion="success",
                   steps=[dict(name="Test in the Linux sandbox", conclusion="success")])
        jobs = dict(total_count=1, jobs=[job])
        self.assertTrue(gate.passed(run, latest, jobs))
        for result in ["failure", "skipped", "cancelled", "neutral", None]:
            with self.subTest(result=result):
                self.assertFalse(gate.passed(run, dict(latest, conclusion=result), jobs))
                steps = [dict(job["steps"][0], conclusion=result)]
                self.assertFalse(gate.passed(run, latest, dict(jobs, jobs=[dict(job, steps=steps)])))
        for update in [dict(id=2), dict(run_attempt=2), dict(status="in_progress")]:
            self.assertFalse(gate.passed(run, dict(latest, **update), jobs))
        for update in [dict(steps=[]), dict(head_sha="old"), dict(conclusion="skipped")]:
            self.assertFalse(gate.passed(run, latest, dict(jobs, jobs=[dict(job, **update)])))

    def test_pr_identity(self):
        repo = "owner/repo"
        base = dict(repo=dict(full_name=repo), ref="main", sha="base")
        head = dict(repo=dict(full_name=repo), ref="dependabot/pip/sample", sha="head")
        pr = dict(state="open", draft=False, user=dict(id=gate.BOT), base=base, head=head)
        run = dict(head_sha="head", actor=dict(id=gate.BOT))
        link = copy.deepcopy(pr)
        self.assertTrue(gate.matching_pr(pr, run, repo, link))
        for update in [dict(draft=True), dict(user={"id": 123}), dict(state="closed"),
                       dict(head=dict(head, sha="next")), dict(base=dict(base, sha="next")),
                       dict(head=dict(head, repo={"full_name": "fork/repo"}))]:
            self.assertFalse(gate.matching_pr(dict(pr, **update), run, repo, link))

    def test_scope(self):
        old = '[project]\ndependencies = ["sample==1.0"]\n'
        new = old.replace("1.0", "2.0")
        self.assertTrue(gate.library_update(old, new))
        for other in [new + "# unrelated\n", new.replace("2.0", "0.9"),
                      new.replace("==", ">="), new.replace("sample", "another"),
                      new.replace("2.0", "2.0rc1")]:
            self.assertFalse(gate.library_update(old, other))
        for before in [old.replace("sample", "craftyard-kvdb"),
                       old.replace("[project]", "[build-system]").replace("dependencies", "requires")]:
            self.assertFalse(gate.library_update(before, before.replace("1.0", "2.0")))

    def test_git_boundary(self):
        path = "packages/kvdb/pyproject.toml"
        old = '[project]\ndependencies = ["sample==1"]\n'
        record = f":100644 100644 abc def M\0{path}\0"
        for raw, expected in [(record, True), ("", False),
                              (record + record.replace(path, "README.md"), False),
                              (record.replace("100644", "100755", 1), False)]:
            with patch.object(gate, "git", side_effect=["base\n", raw, old, old.replace("1", "2")]):
                self.assertEqual(gate.library_diff("base", "head"), expected)
