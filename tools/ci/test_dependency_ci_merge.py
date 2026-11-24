"""Offline GitHub responses and immutable blob fixtures; no credentials or HTTP."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch

import dependency_ci_merge as m


BASE = "a" * 40
HEAD = "db563ca02b6418545756a58b261936f45396eabd"
BRANCH = "dependabot/github_actions/actions/upload-artifact-7.0.2"
FILE = ".github/workflows/build-duration-dashboard.yml"
BOT = {"id": 49699333}
REPO = {"full_name": "rahulgade11/craftyard"}
WORKFLOW_ID = 425333360
OLD = "      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02\n"
NEW = "      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n"


class MergeTests(TestCase):
    def setUp(self):
        self.event = dict(id=45410430586, workflow_id=WORKFLOW_ID, run_attempt=1, event="pull_request",
                          status="completed", conclusion="success", actor=BOT, repository=REPO,
                          head_repository=REPO, head_branch=BRANCH, head_sha=HEAD,
                          path=".github/workflows/bazel.yml", pull_requests=[])
        self.latest = deepcopy(self.event)
        self.pr = dict(number=39, state="open", draft=False, merged=False, user=BOT,
                       auto_merge=None, mergeable=True, mergeable_state="clean", commits=1,
                       base=dict(repo=REPO, ref="main", sha=BASE),
                       head=dict(repo=REPO, ref=BRANCH, sha=HEAD))
        self.commits = [dict(sha=HEAD, author=BOT, committer=dict(login="web-flow"),
                             parents=[dict(sha=BASE)], commit=dict(verification=dict(
                                 verified=True, reason="valid")))]
        action = "actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683"
        names = ["Set up job", "Run " + action, f"Tested PR 39 base {BASE} head {HEAD}",
                 "Refuse existing native enrollment on Dependabot PRs", "Test the CI helpers",
                 "Fetch the pinned toolchains and dependencies", "Verify the Linux sandbox is available",
                 "Build the repo without network access (timed)", "Test in the Linux sandbox",
                 "Post Run " + action, "Complete job"]
        self.job = dict(name="bazel", run_id=45410430586, run_attempt=1, head_sha=HEAD,
                        status="completed", conclusion="success",
                        steps=[dict(name=n, status="completed", conclusion="success") for n in names])
        self.jobs = dict(total_count=1, jobs=[self.job])
        self.found = [dict(number=39)]
        self.base = BASE
        self.write = Mock(return_value={"merged": True})

    def get(self, path):
        owner = REPO["full_name"].split("/")[0]
        if path == f"pulls?state=open&base=main&head={owner}%3Adependabot%2Fgithub_actions%2Factions%2Fupload-artifact-7.0.2&per_page=2":
            return self.found
        return {"pulls/39": self.pr, "pulls/39/commits?per_page=100": self.commits,
                "actions/runs/45410430586/attempts/1/jobs?per_page=100": self.jobs,
                "git/ref/heads/main": {"object": {"sha": self.base}},
                f"actions/workflows/{WORKFLOW_ID}/runs?event=pull_request&head_sha=" + HEAD +
                "&per_page=1": {"workflow_runs": [self.latest]}}[path]

    def decide(self, **kwargs):
        with patch.object(m, "git", side_effect=["", HEAD, f":100644 100644 aa bb M\0{FILE}\0",
                                                 OLD, NEW]):
            return m.decide("true", self.event, BASE, kwargs.get("get", self.get),
                            kwargs.get("diff", m.verify_diff), self.write, mode=kwargs.get("mode", "workflow"))

    def held(self):
        with self.assertRaises(m.Hold):
            self.decide()
        self.write.assert_not_called()

    def test_open_action_update_with_empty_links_and_closed_retry(self):
        self.decide()
        self.write.assert_called_once_with("pulls/39/merge", HEAD)
        self.write.reset_mock()
        self.found.clear()
        self.held()

    def test_disabled_performs_no_io(self):
        forbidden = Mock(side_effect=AssertionError)
        for setting in ["false", "", None, "True"]:
            self.assertEqual(m.decide(setting, {}, BASE, forbidden, forbidden, forbidden, mode="inspect"), "Disabled")

    def test_new_attempt_needs_new_jobs(self):
        self.event["run_attempt"] = self.latest["run_attempt"] = 2

        def read_second_attempt(path):
            if path == "actions/runs/45410430586/attempts/2/jobs?per_page=100":
                return self.jobs
            self.assertNotIn("/attempts/1/", path)
            return self.get(path)

        with self.assertRaises(m.Hold):
            self.decide(get=read_second_attempt)
        self.write.assert_not_called()
        self.job["run_attempt"] = 2
        self.decide(get=read_second_attempt)
        self.write.assert_called_once_with("pulls/39/merge", HEAD)

    def test_job_and_attempt_evidence(self):
        for key, value in [("conclusion", "failure"), ("conclusion", "skipped"),
                           ("status", "in_progress"), ("run_attempt", 2),
                           ("head_sha", BASE), ("name", "other"), ("steps", [])]:
            with self.subTest(key=key, value=value), patch.dict(self.job, {key: value}):
                self.held()
        for conclusion in ["skipped", None, "failure", "cancelled", "neutral"]:
            with patch.dict(self.job["steps"][6], conclusion=conclusion):
                self.held()
        with patch.dict(self.job["steps"][2], name=f"Tested PR 39 base {HEAD} head {BASE}"):
            self.held()
        for updates in [dict(jobs=[], total_count=0), dict(jobs=[self.job, self.job], total_count=2)]:
            with patch.dict(self.jobs, updates):
                self.held()
        for updates in [dict(run_attempt=2), dict(id=2), dict(workflow_id=1), dict(conclusion="failure")]:
            with patch.dict(self.latest, updates):
                self.held()

    def test_pr_identity_scope_and_protection(self):
        for update in [dict(state="closed"), dict(merged=True), dict(draft=True),
                       dict(user={"id": 123}), dict(mergeable_state="blocked"),
                       dict(head=dict(self.pr["head"], repo={"full_name": "sample/fork"})),
                       dict(base=dict(self.pr["base"], ref="other")),
                       dict(head=dict(self.pr["head"], sha=BASE))]:
            with patch.dict(self.pr, update):
                self.held()
        with patch.dict(self.event, actor={"id": 123}):
            self.held()
        with patch.dict(self.latest, pull_requests=[dict(number=40)]):
            self.held()
        self.found *= 2
        self.held()

    def test_every_commit_verified_on_linear_chain_from_base(self):
        first = deepcopy(self.commits[0])
        first["sha"] = "b" * 40
        self.commits.insert(0, first)
        self.commits[1]["parents"] = [dict(sha=first["sha"])]
        self.pr["commits"] = 2
        self.decide()
        self.write.reset_mock()
        for update in [dict(author={"id": 123}), dict(committer=None), dict(parents=[]),
                       dict(commit=dict(verification=dict(verified=False, reason="unsigned")))]:
            with patch.dict(first, update):
                self.held()

    def test_recheck_immediately_before_merge(self):
        for path in ["git/ref/heads/main", "pulls/39", "actions/workflows/"]:
            calls = 0

            def reads(key):
                nonlocal calls
                if key == path or (path.endswith("/") and key.startswith(path)):
                    calls += 1
                    if calls == 2:
                        self.base = "b" * 40
                        self.pr["head"]["sha"] = BASE
                        self.latest["run_attempt"] = 2
                return self.get(key)

            with self.subTest(path=path), self.assertRaises(m.Hold):
                self.decide(get=reads)
            self.write.assert_not_called()
            self.base, self.pr["head"]["sha"], self.latest["run_attempt"] = BASE, HEAD, 1

    def test_policy_edits_and_ci_workflow_rejected_even_for_bot(self):
        for path in [".github/workflows/bazel.yml", ".github/workflows/dependency-ci-merge.yml",
                     "tools/ci/bazel_checks.py"]:
            with patch.object(m, "git", side_effect=["", HEAD, f":100644 100644 aa bb M\0{path}\0"]):
                with self.assertRaises(m.Hold):
                    m.verify_diff(39, BASE, HEAD, BRANCH)
        self.assertFalse(m.action_update(OLD, NEW + "      # additional edit\n"))
        self.assertFalse(m.action_update(OLD, NEW.replace("upload-artifact", "checkout")))

    def test_inspection_and_wrong_writer_never_merge(self):
        self.assertEqual(self.decide(mode="inspect"), "workflow")
        with self.assertRaises(m.Hold):
            self.decide(mode="package")
        with self.assertRaises(m.Hold):
            self.decide(mode="workflow", diff=lambda *args: "package")
        self.write.assert_not_called()
        self.decide(mode="package", diff=lambda *args: "package")
        self.write.assert_called_once_with("pulls/39/merge", HEAD)

    @patch("dependency_ci_merge.time.sleep")
    def test_null_mergeability_is_bounded(self, sleep):
        unknown = dict(self.pr, mergeable=None, mergeable_state="unknown")
        for answers, expect_hold, waits in [
                ([unknown, self.pr], False, 1), ([unknown] * 3, True, 2),
                ([dict(unknown, draft=True)], True, 0),
                ([dict(self.pr, mergeable=False)], True, 0)]:
            responses = iter(answers)
            def read(path):
                return next(responses) if path == "pulls/39" else self.get(path)
            sleep.reset_mock()
            if expect_hold:
                with self.assertRaises(m.Hold):
                    m.current_pr(read, self.event, BASE)
            else:
                self.assertEqual(m.current_pr(read, self.event, BASE), self.pr)
            self.assertEqual([c.args for c in sleep.call_args_list], [(2,)] * waits)

    def test_uncertain_write_not_retried(self):
        self.write.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.decide()
        self.write.assert_called_once()

    def test_rejected_request_not_retried_and_normal_api_contract(self):
        self.write.return_value = {"merged": False}
        with self.assertRaises(RuntimeError):
            self.decide()
        self.write.assert_called_once()
        with patch.object(m, "HTTPSConnection") as transport:
            with self.assertRaises(m.Hold):
                m.put("pulls/39/merge", HEAD, "")
            transport.assert_not_called()
            conn = transport.return_value
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.return_value = b'{"merged":true}'
            self.assertEqual(m.put("pulls/39/merge", HEAD, "fixture"), {"merged": True})
        transport.assert_called_once_with("api.github.com", timeout=20)
        conn.request.assert_called_once()
        method, path, body, headers = conn.request.call_args.args
        self.assertEqual((method, path), ("PUT", f"/repos/{REPO['full_name']}/pulls/39/merge"))
        self.assertEqual(m.json.loads(body), {"sha": HEAD, "merge_method": "merge"})
        self.assertEqual(headers["Authorization"], "Bearer fixture")
        conn.close.assert_called_once()
