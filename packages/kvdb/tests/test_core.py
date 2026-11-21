"""Exercise the database through its public API."""

import gc
import math
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from kvdb import CapacityError, Database, Namespace, NamespaceExistsError


class CoreEndToEndTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        clock = patch("kvdb._core.monotonic", new=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def test_namespace_handles_isolate_bindings_and_database_instances(self):
        db = Database()
        a = db.create_namespace("a")
        b = db.create_namespace("b")
        self.assertIsInstance(a, Namespace)
        payload = ["mutable"]
        key = ("tuple", 7)
        self.assertIsNone(a.set(key, payload))
        b.set(key, None)
        a.set(3, b"bytes")
        self.assertIs(a.get(key), payload)
        self.assertIsNone(b.get(key))
        self.assertEqual(a.get(3), b"bytes")
        a.set(key, {"replacement": 1})
        self.assertEqual(a.get(key), {"replacement": 1})
        self.assertTrue(a.delete(key))
        self.assertFalse(a.delete(key))
        self.assertIsNone(b.get(key))
        other = Database().create_namespace("b")
        with self.assertRaises(KeyError):
            other.get(key)
        self.assertEqual(other.metrics().cache_hits, 0)

    def test_count_and_reservation_limits_are_independent(self):
        count_db = Database(default_capacity=1, max_namespaces=1)
        first = count_db.create_namespace("first")
        with self.assertRaises(CapacityError):
            count_db.create_namespace("second")
        first.set("still", "usable")
        self.assertEqual(first.get("still"), "usable")

        reserved_db = Database(max_namespaces=8, max_reserved_entries=5)
        first = reserved_db.create_namespace("first", capacity=2)
        with self.assertRaises(NamespaceExistsError):
            reserved_db.create_namespace("first", capacity=1)
        with self.assertRaises(CapacityError):
            reserved_db.create_namespace("retry", capacity=4)
        second = reserved_db.create_namespace("retry", capacity=3)
        with self.assertRaises(CapacityError):
            reserved_db.create_namespace("third", capacity=1)
        first.set("same", 1)
        second.set("same", 2)
        self.assertEqual((first.get("same"), second.get("same")), (1, 2))

    def test_invalid_settings_names_keys_and_durations_preserve_state(self):
        for setting in ("default_capacity", "max_namespaces", "max_reserved_entries"):
            for invalid in (0, -1, 1.5, True, "2", None):
                with self.subTest(setting=setting, value=invalid):
                    with self.assertRaises(ValueError):
                        Database(**{setting: invalid})
        db = Database(default_capacity=1, max_reserved_entries=2)
        ns = db.create_namespace("a")
        ns.set("keep", "original")
        for invalid in ("", 0, None, []):
            with self.assertRaises(ValueError):
                db.create_namespace(invalid)
        with self.assertRaises(ValueError):
            db.create_namespace("b", capacity=0)
        for invalid in (0, -1, math.inf, math.nan, "1", True, 2j):
            with self.subTest(ttl=invalid):
                with self.assertRaises(ValueError):
                    Database(default_ttl=invalid)
                with self.assertRaises(ValueError):
                    db.create_namespace("b", default_ttl=invalid)
                with self.assertRaises(ValueError):
                    ns.set("keep", "replacement", ttl=invalid)
        for operation in (lambda: ns.set([], "bad"), lambda: ns.get([]), lambda: ns.delete([])):
            with self.assertRaises(TypeError):
                operation()
        self.assertEqual(ns.get("keep"), "original")
        db.create_namespace("b")
        self.assertEqual(db.metrics().capacity_evictions, 0)

    def test_ttl_boundary_inheritance_and_overwrite(self):
        db = Database(default_ttl=4)
        inherited = db.create_namespace("inherited")
        overridden = db.create_namespace("overridden", default_ttl=2)
        inherited.set("four", 4)
        overridden.set("two", 2)
        overridden.set("delete", None)
        overridden.set("explicit", 8, ttl=8)
        inherited.set("replace", "old", ttl=1)
        self.now = 1000.5
        inherited.set("replace", "new")
        self.now = 1001.999
        self.assertEqual(overridden.get("two"), 2)
        self.now = 1002
        with self.assertRaises(KeyError):
            overridden.get("two")
        self.assertFalse(overridden.delete("delete"))
        self.assertEqual(inherited.get("four"), 4)
        self.now = 1004
        with self.assertRaises(KeyError):
            inherited.get("four")
        self.assertEqual(inherited.get("replace"), "new")
        self.now = 1004.5
        self.assertFalse(inherited.delete("replace"))
        self.assertEqual(overridden.get("explicit"), 8)
        self.now = 1008
        with self.assertRaises(KeyError):
            overridden.get("explicit")
        self.assertEqual(db.metrics().capacity_evictions, 0)

    def test_expired_entries_are_reclaimed_even_when_they_were_recently_used(self):
        db = Database(default_capacity=3)
        ns = db.create_namespace("expiry")
        ns.set("long-lived first", 1)
        ns.set("long-lived second", 2)
        ns.set("short-lived last", 3, ttl=1)
        self.now += 2
        ns.set("new", 4)
        self.assertEqual(ns.get("long-lived first"), 1)
        self.assertEqual(ns.get("long-lived second"), 2)
        self.assertEqual(ns.get("new"), 4)
        with self.assertRaises(KeyError):
            ns.get("short-lived last")
        self.assertEqual(ns.metrics().capacity_evictions, 0)
        self.assertEqual(db.metrics().capacity_evictions, 0)

    def test_lru_ties_follow_operation_order_and_eviction_is_local(self):
        db = Database(default_capacity=3)
        a = db.create_namespace("a")
        b = db.create_namespace("b")
        for key in (1, 2, 3):
            a.set(key, key)
            b.set(key, -key)
        a.get(1)
        a.set(2, 20)
        self.assertEqual(a.metrics().capacity_evictions, 0)
        a.set(4, 40)
        with self.assertRaises(KeyError):
            a.get(3)
        self.assertEqual((a.get(1), a.get(2), a.get(4)), (1, 20, 40))
        self.assertEqual(tuple(b.get(k) for k in (1, 2, 3)), (-1, -2, -3))
        self.assertEqual(a.metrics().capacity_evictions, 1)
        self.assertEqual(b.metrics().capacity_evictions, 0)
        self.assertEqual(db.metrics().capacity_evictions, 1)

    def test_expiry_cleanup_does_not_delete_a_binding_refreshed_by_a_finalizer(self):
        db = Database(default_capacity=2, default_ttl=1)
        ns = db.create_namespace("expiry")

        class RefreshOnRelease:
            def __del__(self):
                ns.set("companion", "refreshed")

        ns.set("owner", RefreshOnRelease())
        ns.set("companion", "original")
        self.now += 1
        ns.set("new", "inserted")
        gc.collect()

        self.assertEqual(ns.get("new"), "inserted")
        self.assertEqual(ns.get("companion"), "refreshed")
        self.assertEqual(db.metrics().capacity_evictions, 0)

    def test_metrics_polling_errors_and_immutable_snapshots(self):
        db = Database()
        a = db.create_namespace("a", capacity=3)
        b = db.create_namespace("b")
        self.assertEqual(db.metrics().read_latency.sample_count, 0)
        a.set("none", None)
        a.set("expires", 1, ttl=1)
        before = a.metrics()
        self.now += 1
        self.assertIsNone(a.get("none"))
        for key in ("absent", "expires"):
            with self.assertRaises(KeyError):
                a.get(key)
        with self.assertRaises(TypeError):
            a.get([])
        after = a.metrics()
        hits = after.cache_hits - before.cache_hits
        misses = after.cache_misses - before.cache_misses
        self.assertEqual((hits, misses, hits / (hits + misses)), (1, 2, 1 / 3))
        self.assertEqual(after.read_latency.sample_count, 4)
        self.assertEqual(before.read_latency.sample_count, 0)
        self.assertEqual(after.capacity_evictions, 0)
        with self.assertRaises(FrozenInstanceError):
            after.cache_hits = 10
        with self.assertRaises(TypeError):
            after.read_latency.bucket_counts[0] = 10

        b.set("none", 2)
        self.assertEqual(b.get("none"), 2)
        self.assertFalse(b.delete("absent"))
        with self.assertRaises(ValueError):
            b.set("invalid", 3, ttl=0)
        with self.assertRaises(TypeError):
            b.delete([])
        total = db.metrics()
        self.assertEqual((total.cache_hits, total.cache_misses), (2, 2))
        self.assertEqual(total.read_latency.sample_count, 5)
        self.assertEqual(total.write_latency.sample_count, 6)
        self.assertEqual(b.metrics().write_latency.sample_count, 4)
        hist = total.read_latency
        self.assertEqual(hist.bucket_counts[0], 5)
        self.assertEqual(len(hist.bucket_counts), len(hist.bucket_boundaries) + 1)
        self.assertEqual(hist.bucket_boundaries, total.write_latency.bucket_boundaries)


if __name__ == "__main__":
    unittest.main()
