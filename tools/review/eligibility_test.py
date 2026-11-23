import unittest

from eligibility import evaluate, LANES, POLICY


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


if __name__ == "__main__":
    unittest.main()
