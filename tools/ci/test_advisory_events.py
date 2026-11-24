import unittest
from dataclasses import replace

from advisory_events import Decision, Phase, Revision, Snapshot, classify


class ClassificationTests(unittest.TestCase):
    ready = Snapshot(Revision("owner/repo", 36, "base1", "head1", "policy1"),
                     open=True, draft=False, held=False)

    def test_open_then_duplicate(self):
        decision, state = classify(self.ready)
        self.assertEqual(decision, Decision.REQUEST)
        for reassess in (False, True):
            self.assertEqual(classify(self.ready, state, reassess=reassess),
                             (Decision.SKIP, state))

    def test_close_draft_and_hold_then_resume(self):
        for flag in ({"open": False}, {"draft": True}, {"held": True}):
            with self.subTest(flag=flag):
                blocked = replace(self.ready, **flag)
                decision, inactive = classify(blocked)
                self.assertEqual(decision, Decision.SKIP)
                decision, active = classify(self.ready, inactive)
                self.assertEqual(decision, Decision.REQUEST)
                self.assertEqual(classify(blocked, active), (Decision.INVALIDATE, inactive))
                self.assertEqual(classify(blocked, inactive, reassess=True),
                                 (Decision.SKIP, inactive))

    def test_revision_changes_invalidate_before_explicit_reassessment(self):
        _, active = classify(self.ready)
        for field in ("base", "head", "policy"):
            with self.subTest(field=field):
                changed = replace(self.ready, revision=replace(
                    self.ready.revision, **{field: "new"}))
                decision, pending = classify(changed, active, reassess=True)
                self.assertEqual((decision, pending.phase),
                                 (Decision.INVALIDATE, Phase.AWAITING_REASSESSMENT))
                self.assertEqual(classify(changed, pending), (Decision.SKIP, pending))
                decision, renewed = classify(changed, pending, reassess=True)
                self.assertEqual((decision, renewed.snapshot), (Decision.REQUEST, changed))
                self.assertEqual(classify(changed, renewed), (Decision.SKIP, renewed))
                decision, newer = classify(self.ready, pending, reassess=True)
                self.assertEqual((decision, newer.snapshot), (Decision.SKIP, self.ready))
                self.assertEqual(classify(self.ready, newer, reassess=True)[0], Decision.REQUEST)

    def test_other_pr_state_is_never_reused(self):
        _, state = classify(self.ready)
        for changed in ({"repository": "other/repo"}, {"pr": 37}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                classify(replace(self.ready, revision=replace(
                    self.ready.revision, **changed)), state)
