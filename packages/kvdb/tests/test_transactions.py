"""Exercise transaction behavior through the public database API."""

import gc
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from kvdb import Database, TransactionError


class TransactionEndToEndTest(unittest.TestCase):
    """Verify transaction state, recovery, and metrics."""

    def setUp(self):
        """Use a controllable clock for exact deadlines."""
        self.now = 1000.0
        clock = patch("kvdb._core.monotonic", new=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def assert_missing(self, namespace, *keys):
        """Check that every requested key raises KeyError."""
        for key in keys:
            with self.subTest(key=key), self.assertRaises(KeyError):
                namespace.get(key)

    def test_two_namespace_spec_scenario(self):
        """Rollback and commit A while keeping independent writes to B."""
        db = Database()
        a = db.create_namespace("A")
        b = db.create_namespace("B")
        a.set("update", "old")
        a.set("delete", "original")
        a.set("untouched", "stable")
        b.set("update", "other")
        self.assert_missing(a, "insert")

        for finish in (a.rollback, a.commit):
            with self.subTest(finish=finish.__name__):
                self.assertIsNone(a.begin())
                a.set("update", "new")
                a.set("insert", "added")
                self.assertTrue(a.delete("delete"))
                if finish == a.rollback:
                    self.assertEqual(b.get("update"), "other")
                    b.set("update", "independent")
                self.assertEqual(a.get("update"), "new")
                self.assertEqual(a.get("insert"), "added")
                self.assert_missing(a, "delete")
                self.assertEqual(a.get("untouched"), "stable")
                self.assertEqual(b.get("update"), "independent")

                self.assertIsNone(finish())
                if finish == a.rollback:
                    self.assertEqual(a.get("update"), "old")
                    self.assert_missing(a, "insert")
                    self.assertEqual(a.get("delete"), "original")
                else:
                    self.assertEqual(a.get("update"), "new")
                    self.assertEqual(a.get("insert"), "added")
                    self.assert_missing(a, "delete")
                self.assertEqual(a.get("untouched"), "stable")
                self.assertEqual(b.get("update"), "independent")

    def test_ordering_and_invalid_requests_leave_handles_usable(self):
        """Reject lifecycle errors without changing ownership or bindings."""
        db = Database()
        a = db.create_namespace("a")
        b = db.create_namespace("b")
        other_db = Database().create_namespace("a")
        for operation in (a.commit, a.rollback):
            with self.assertRaises(TransactionError):
                operation()

        a.begin()
        other_db.begin()
        a.set("keep", "pending")
        other_db.set("keep", "separate")
        for operation in (
            a.begin,
            b.begin,
            b.commit,
            b.rollback,
            lambda: db.create_namespace("new"),
            lambda: db.create_namespace("a"),
        ):
            with self.subTest(operation=operation), self.assertRaises(TransactionError):
                operation()
        self.assertEqual(a.get("keep"), "pending")
        self.assertEqual(other_db.get("keep"), "separate")
        other_db.rollback()
        self.assert_missing(other_db, "keep")

        with self.assertRaises(ValueError):
            a.set("keep", "invalid", ttl=0)
        with self.assertRaises(TypeError):
            a.set([], "invalid")
        with self.assertRaises(TypeError):
            a.delete([])
        self.assertEqual(a.get("keep"), "pending")
        b.set("keep", "independent")
        a.commit()
        self.assertEqual(a.get("keep"), "pending")
        self.assertEqual(b.get("keep"), "independent")
        b.begin()
        b.rollback()
        a.begin()
        a.rollback()
        created = db.create_namespace("new")
        created.set("keep", "usable")
        self.assertEqual(created.get("keep"), "usable")

    def test_failed_begin_does_not_leave_a_transaction_active(self):
        """Reject a begin reentered during snapshot creation and release the slot."""
        db = Database()
        a = db.create_namespace("a")
        b = db.create_namespace("b")
        reenter = False

        class ReentrantKey:
            """Use a stable hash, even when checking transaction ordering."""

            def __hash__(self):
                """Try to open another transaction when the snapshot hashes this key."""
                if reenter:
                    b.begin()
                return 42

        key = ReentrantKey()
        a.set(key, "original")
        reenter = True
        with self.assertRaises(TransactionError):
            a.begin()
        reenter = False
        b.begin()
        b.rollback()
        a.begin()
        self.assertEqual(a.get(key), "original")
        a.commit()

    def test_rollback_restores_bindings_not_mutations_to_values(self):
        """Keep reference semantics when a transaction rolls back."""
        ns = Database().create_namespace("references")
        original = []
        ns.set("key", original)
        ns.begin()
        self.assertIs(ns.get("key"), original)
        original.append("visible")
        ns.set("key", ["replacement"])
        ns.rollback()
        self.assertIs(ns.get("key"), original)
        self.assertEqual(ns.get("key"), ["visible"])

    def test_rollback_respects_the_original_deadline(self):
        """Restore a still-live binding without reviving an expired one."""
        ns = Database().create_namespace("ttl")
        ns.set("expires", "original", ttl=2)
        ns.set("survives", "original", ttl=3)
        ns.begin()
        ns.set("expires", "pending", ttl=10)
        ns.set("survives", "pending", ttl=1)
        ns.set("pending delete", 1, ttl=1)
        self.now = 1000.999
        self.assertEqual(ns.get("survives"), "pending")
        self.now = 1001.0
        self.assert_missing(ns, "survives")
        self.assertFalse(ns.delete("pending delete"))
        self.now = 1002.0
        self.assertEqual(ns.get("expires"), "pending")
        ns.rollback()
        self.assert_missing(ns, "expires")
        self.assertEqual(ns.get("survives"), "original")
        self.now = 1003.0
        self.assertFalse(ns.delete("survives"))
        self.assertEqual(ns.metrics().capacity_evictions, 0)

    def test_commit_preserves_pending_deadlines_and_reclaims_expiry(self):
        """Reclaim expired entries without eviction and keep deadlines on commit."""
        db = Database(default_capacity=3, default_ttl=4)
        ns = db.create_namespace("ttl")
        ns.set("stable", 1, ttl=10)
        ns.set("overwrite", "old", ttl=10)
        ns.set("short", 2, ttl=1)
        ns.begin()
        self.now = 1001.0
        ns.set("added", 3, ttl=2)
        ns.set("overwrite", "new")
        self.assert_missing(ns, "short")
        self.assertEqual(ns.get("stable"), 1)
        self.now = 1002.0
        ns.commit()
        self.now = 1002.999
        self.assertEqual(ns.get("added"), 3)
        self.now = 1003.0
        self.assert_missing(ns, "added")
        self.now = 1004.999
        self.assertEqual(ns.get("overwrite"), "new")
        self.now = 1005.0
        self.assertFalse(ns.delete("overwrite"))
        self.assertEqual(ns.get("stable"), 1)
        self.assertEqual(ns.metrics().capacity_evictions, 0)
        self.assertEqual(db.metrics().capacity_evictions, 0)

    def test_rollback_restores_eviction_victim_and_recency(self):
        """Discard transactional eviction and make the original LRU the next victim."""
        db = Database(default_capacity=3)
        ns = db.create_namespace("lru")
        for key in (1, 2, 3):
            ns.set(key, key)
        ns.begin()
        ns.get(1)
        ns.set(4, 4)
        self.assert_missing(ns, 2)
        self.assertEqual(ns.metrics().capacity_evictions, 0)
        self.assertEqual(db.metrics().capacity_evictions, 0)
        ns.rollback()
        self.assertEqual(ns.metrics().capacity_evictions, 0)
        self.assertEqual(db.metrics().capacity_evictions, 0)
        ns.set(5, 5)
        self.assert_missing(ns, 1, 4)
        self.assertEqual(tuple(ns.get(k) for k in (2, 3, 5)), (2, 3, 5))
        self.assertEqual(db.metrics().capacity_evictions, 1)

    def test_commit_keeps_evictions_and_final_recency(self):
        """Publish all pending evictions once and preserve the final read order."""
        db = Database(default_capacity=3)
        a = db.create_namespace("a")
        b = db.create_namespace("b", capacity=1)
        for key in (1, 2, 3):
            a.set(key, key)
        b.set(1, "other")
        a.begin()
        a.get(1)
        a.set(4, 4)
        a.set(5, 5)
        a.get(1)
        self.assert_missing(a, 2, 3)
        b.set(2, "independent")
        self.assertEqual(a.metrics().capacity_evictions, 0)
        self.assertEqual(b.metrics().capacity_evictions, 1)
        self.assertEqual(db.metrics().capacity_evictions, 1)
        a.commit()
        self.assertEqual(a.metrics().capacity_evictions, 2)
        self.assertEqual(b.metrics().capacity_evictions, 1)
        self.assertEqual(db.metrics().capacity_evictions, 3)
        self.assert_missing(a, 2, 3)
        a.set(6, 6)
        self.assert_missing(a, 4)
        self.assertEqual(tuple(a.get(k) for k in (1, 5, 6)), (1, 5, 6))
        self.assertEqual(db.metrics().capacity_evictions, 4)

    def test_transaction_metrics_are_immediate_and_survive_finalization(self):
        """Verify polling, immutable snapshots, and namespace and database totals."""
        db = Database()
        a = db.create_namespace("a")
        b = db.create_namespace("b")
        for finish in (a.rollback, a.commit):
            with self.subTest(finish=finish.__name__):
                a.begin()
                before = a.metrics()
                total_before = db.metrics()
                a.set("none", None)
                a.set("expires", 1, ttl=1)
                self.now += 1
                self.assertIsNone(a.get("none"))
                self.assert_missing(a, "absent", "expires")
                with self.assertRaises(TypeError):
                    a.get([])
                with self.assertRaises(ValueError):
                    a.set("none", 1, ttl=0)
                with self.assertRaises(TypeError):
                    a.delete([])
                self.assertFalse(a.delete("absent"))
                b.set("none", "other")
                self.assertEqual(b.get("none"), "other")

                after = a.metrics()
                total = db.metrics()
                hits = after.cache_hits - before.cache_hits
                misses = after.cache_misses - before.cache_misses
                self.assertEqual((hits, misses, hits / (hits + misses)), (1, 2, 1 / 3))
                self.assertEqual(
                    after.read_latency.sample_count - before.read_latency.sample_count, 4
                )
                self.assertEqual(
                    after.write_latency.sample_count - before.write_latency.sample_count, 5
                )
                self.assertEqual(total.cache_hits - total_before.cache_hits, 2)
                self.assertEqual(total.cache_misses - total_before.cache_misses, 2)
                self.assertEqual(
                    total.read_latency.sample_count - total_before.read_latency.sample_count, 5
                )
                self.assertEqual(
                    total.write_latency.sample_count - total_before.write_latency.sample_count, 6
                )
                self.assertEqual((after.capacity_evictions, total.capacity_evictions), (0, 0))

                with self.assertRaises(FrozenInstanceError):
                    after.cache_hits = 10
                with self.assertRaises(TypeError):
                    after.read_latency.bucket_counts[0] = 10
                finish()
                self.assertEqual(a.metrics(), after)
                self.assertEqual(db.metrics(), total)
        other = b.metrics()
        self.assertEqual((other.cache_hits, other.cache_misses), (2, 0))
        self.assertEqual(other.read_latency.sample_count, 2)
        self.assertEqual(other.write_latency.sample_count, 2)

    def test_finalization_releases_objects_after_state_and_metrics_are_published(self):
        """Let discarded values reenter only after the owning slot is released."""
        for commit in (False, True):
            with self.subTest(commit=commit):
                db = Database(default_capacity=1)
                ns = db.create_namespace("a")
                observed = []

                class ObserveOnRelease:
                    """Record state and write when a discarded value is freed."""

                    def __del__(self):
                        """Observe completed state, then start a new transaction."""
                        observed.append((ns.get("live"), db.metrics().capacity_evictions))
                        ns.begin()
                        ns.set("live", "from finalizer")
                        ns.commit()

                if commit:
                    ns.set("discarded", ObserveOnRelease())
                    ns.begin()
                    ns.set("live", "committed")
                    self.assertEqual(observed, [])
                    ns.commit()
                    expected = [("committed", 1)]
                else:
                    ns.set("live", "original")
                    ns.begin()
                    ns.set("discarded", ObserveOnRelease())
                    self.assertEqual(observed, [])
                    ns.rollback()
                    expected = [("original", 0)]
                gc.collect()
                self.assertEqual(observed, expected)
                self.assertEqual(ns.get("live"), "from finalizer")


if __name__ == "__main__":
    unittest.main()
