import hashlib
import unittest

from eligibility import compare, evaluate, LANES, POLICY, SKILL_REV


class EligibilityTest(unittest.TestCase):
    def setUp(self):
        self.base, self.head = "1" * 40, "2" * 40
        self.paths = [("packages/kvdb/src/kvdb/database.py", True)]
        self.records = {lane: dict(base=self.base, head=self.head, policy=POLICY,
                                   status="pass", ref=f"fixture:{lane}", reason="Verified")
                        for lane in LANES}

    def verdict(self):
        return evaluate(self.base, self.head, self.paths, self.records)["verdict"]

    def test_feature(self):
        self.assertEqual(self.verdict(), "auto-merge eligible")

    def test_untested_requirement(self):
        self.records["spec"].update(status="unknown", reason="Rollback not exercised")
        self.assertEqual(self.verdict(), "human review needed")

    def test_stale_or_missing(self):
        for key in ("head", "base", "policy", "reason", "ref"):
            with self.subTest(key=key):
                old = self.records["code_review"].pop(key)
                self.assertEqual(self.verdict(), "human review needed")
                self.records["code_review"][key] = old
        del self.records["spec"]
        self.assertEqual(self.verdict(), "human review needed")

    def test_owner_and_failed_check(self):
        self.records["ownership"]["status"] = "required"
        self.assertEqual(self.verdict(), "human review needed")
        self.records["ci"]["status"] = "fail"
        self.assertEqual(self.verdict(), "blocked")

    def test_policy_diff_and_special_changes(self):
        for change in [("AGENTS.md", True), (".github/workflows/test.yml", True),
                       (self.paths[0][0], False)]:
            with self.subTest(change=change):
                self.paths.append(change)
                self.assertEqual(self.verdict(), "human review needed")
                self.paths.pop()

    def test_differential_review_is_shadow_only(self):
        self.paths = [("packages/new/src/new/display.py", True)]
        report = b"# Reviewer report\nDisplay-only change; tests cover formatting.\n"
        review = dict(base=self.base, head=self.head, policy=POLICY,
                      skill_revision=SKILL_REV, report_sha256=hashlib.sha256(report).hexdigest(),
                      reviewed_paths=[self.paths[0][0]], complete=True, risk="LOW",
                      findings=[], limits=[])

        def route(**overrides):
            return compare(self.base, self.head, self.paths, self.records,
                           {**review, **overrides}, report)["routing"]

        self.assertEqual(self.verdict(), "human review needed")
        self.assertEqual(route(), "no additional human review needed")
        for changes in (dict(base=self.head), dict(head=self.base), dict(skill_revision="main"),
                        dict(policy="old"), dict(reviewed_paths=[]), dict(report_sha256="bad"),
                        dict(findings=["unresolved finding"]), dict(limits=["unread caller"]),
                        dict(complete=False), dict(risk="HIGH"), dict(limits=None)):
            with self.subTest(changes=changes):
                self.assertEqual(route(**changes), "human review required")
        self.records["ownership"]["status"] = "required"
        self.assertEqual(route(), "human review required")


if __name__ == "__main__":
    unittest.main()
