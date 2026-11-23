import unittest
import json
from unittest.mock import Mock, patch

from pilot_comment import feedback, recommendation
from pilot_github import history, run
from premerge import classify
from session_review import publish_session


class PilotTest(unittest.TestCase):
    @patch("session_review.diff_paths", return_value=[("README.md", True)])
    def test_session_handoff(self, paths):
        a, b = "a"*40, "b"*40
        meta = dict(baseRefOid=a, headRefOid=b, state="OPEN", reviewDecision="REVIEW_REQUIRED")
        report = dict(base=a, head=b, reviewed_paths=["README.md"], complete=True,
                      risk="LOW", limits=[], findings=[], summary="Corrects a typo.")
        gh = Mock(side_effect=[json.dumps(meta), b"123"])
        send = Mock()
        publish_session(42, ".", json.dumps(report).encode(), gh=gh, send=send)
        pr, packet, publisher, _ = send.call_args.args
        self.assertEqual((pr, publisher, packet["reviewer_opinion"]), (42, 123, "low"))
        self.assertTrue(packet["outstanding_review"])
        send.reset_mock()
        gh.side_effect = [json.dumps({**meta, "headRefOid": "c"*40})]
        with self.assertRaisesRegex(ValueError, "stale"):
            publish_session(42, ".", json.dumps(report).encode(), gh=gh, send=send)
        send.assert_not_called()

    def test_live_opinion_and_missing_evidence(self):
        a, b = "a"*40, "b"*40
        packet = dict(base=a, head=b, paths=["docs/intro.md"])
        record = dict(base=a, head=b, reviewed_paths=packet["paths"], findings=[],
                      limits=[], complete=True, risk="LOW", summary="Spelling only.")
        self.assertEqual(classify(packet, json.dumps(record)), "low")
        self.assertEqual(classify(packet, json.dumps({**record, "complete": False})), "review")
        for bad in [{"head": a}, {"reviewed_paths": []}]:
            with self.assertRaises(ValueError):
                classify(packet, json.dumps({**record, **bad}))
        result = dict(advisory=True, base=a, head=b, reviewer_opinion="low",
                      outstanding_review=False, report_sha256="c"*64)
        for paths, overrides, expect in [
                (packet["paths"], {}, "no additional human review needed"),
                (packet["paths"], {"outstanding_review": True}, "human review required"),
                (packet["paths"], {"reviewer_opinion": "unavailable"}, "human review required"),
                ([".github/CODEOWNERS"], {}, "human review required"),
                ([".bazelrc"], {}, "human review required"),
                (["MODULE.bazel"], {}, "human review required"),
                (["packages/example/BUILD.bazel"], {}, "human review required")]:
            self.assertIn("pilot: " + expect, recommendation(34, a, b, paths, {**result, **overrides}))

    def test_comment_lifecycle(self):
        a, b = "a"*40, "b"*40
        result = dict(advisory=True, base=a, head=b, verdict="human review needed",
                      shadow=dict(routing="no additional human review needed", report_sha256="c"*64))
        def render(paths, head=b):
            return recommendation(34, a, head, paths, result)
        comment = render(["docs/intro.md"])
        self.assertIn("pilot: no additional human review needed", comment)
        self.assertEqual(comment, render(["docs/intro.md"]))
        for changed in (render(["docs/intro.md", ".github/CODEOWNERS"]),
                        render(["docs/intro.md"], "c"*40), render([])):
            self.assertIn("pilot: human review required", changed)
            self.assertNotEqual(comment.splitlines()[0], changed.splitlines()[0])

    def test_feedback(self):
        def vote(uid, direction, kind="User"):
            return dict(user=dict(id=uid, type=kind), content=direction)
        ignored = [vote(3, "+1"), vote(2, "+1", "Bot")]
        for accepted, expected in [([], "unlabeled"), ([vote(1, "+1")]*2, "agree"),
                                   ([vote(1, "-1")], "disagree"),
                                   ([vote(1, "+1"), vote(2, "-1")], "conflicting")]:
            self.assertEqual(feedback(ignored + accepted, {1, 2}), expected)

    def test_publish_retry_and_historical_votes(self):
        base, head = "a"*40, "b"*40
        comments = []
        def api(path, *, body=None, pages=False):
            if path.endswith("/pulls/34"):
                return dict(base=dict(sha=base), head=dict(sha=head), state="open", changed_files=1)
            if "/files?" in path:
                return [dict(filename="README.md")]
            if "/reactions?" in path:
                return [dict(user=dict(id=2, type="User"), content="-1")]
            if body:
                comments.append(dict(id=123, user=dict(id=1), **body))
                return comments[-1]
            return comments
        result = dict(advisory=True, base=base, head=head)
        self.assertEqual(run(34, result, 1, {2}, publish=True, request=api)["status"], "published")
        self.assertEqual(run(34, result, 1, {2}, publish=True, request=api)["feedback"], "disagree")
        self.assertEqual(len(comments), 1)
        self.assertEqual(history(34, 1, {2}, api)[0]["head"], head)
        self.assertEqual(history(34, 1, {2}, api)[0]["feedback"], "disagree")


if __name__ == "__main__":
    unittest.main()
