"""TtlCache: expiry, size bound and behaviour under concurrent misses."""
import threading
import unittest

from vietsub.core.cache import TtlCache


class TtlCacheTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.calls = []

    def compute(self, value):
        def run():
            self.calls.append(value)
            return value
        return run

    def test_a_value_is_reused_until_it_expires(self):
        cache = TtlCache(30, clock=lambda: self.now)
        self.assertEqual(cache.get_or_compute("a", self.compute(1)), 1)
        self.now += 29.9
        self.assertEqual(cache.get_or_compute("a", self.compute(2)), 1)
        self.now += 0.2
        self.assertEqual(cache.get_or_compute("a", self.compute(3)), 3)
        self.assertEqual(self.calls, [1, 3])

    def test_keys_are_independent_and_clear_forgets_everything(self):
        cache = TtlCache(30, clock=lambda: self.now)
        cache.get_or_compute(("job", True), self.compute(10))
        cache.get_or_compute(("job", False), self.compute(20))
        self.assertEqual(len(cache), 2)
        cache.clear()
        self.assertEqual(len(cache), 0)
        self.assertEqual(cache.get_or_compute(("job", True), self.compute(11)), 11)

    def test_the_size_bound_drops_expired_entries_first_then_the_oldest(self):
        cache = TtlCache(10, max_entries=3, clock=lambda: self.now)
        cache.get_or_compute("old", self.compute(0))
        self.now += 11                      # "old" is now expired
        for key in ("a", "b", "c"):
            cache.get_or_compute(key, self.compute(key))
        self.assertEqual(len(cache), 3)
        cache.get_or_compute("d", self.compute("d"))
        self.assertEqual(len(cache), 3)
        self.calls.clear()
        cache.get_or_compute("a", self.compute("recomputed"))     # the oldest live entry was dropped
        cache.get_or_compute("d", self.compute("unused"))
        self.assertEqual(self.calls, ["recomputed"])

    def test_a_failed_computation_caches_nothing(self):
        cache = TtlCache(30, clock=lambda: self.now)

        def fail():
            raise OSError("disk unavailable")

        with self.assertRaises(OSError):
            cache.get_or_compute("a", fail)
        self.assertEqual(cache.get_or_compute("a", self.compute(5)), 5)

    def test_a_slow_computation_does_not_block_other_keys(self):
        cache = TtlCache(30)
        entered, release = threading.Event(), threading.Event()

        def slow():
            entered.set()
            release.wait(10)
            return "slow"

        thread = threading.Thread(target=cache.get_or_compute, args=("slow", slow))
        thread.start()
        self.assertTrue(entered.wait(5))
        self.assertEqual(cache.get_or_compute("fast", lambda: "fast"), "fast")
        release.set()
        thread.join(5)
        self.assertEqual(cache.get_or_compute("slow", lambda: "recomputed"), "slow")

    def test_invalid_settings_are_refused(self):
        for arguments in ((0,), (-1,), (10, 0)):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                TtlCache(arguments[0], max_entries=arguments[1] if len(arguments) > 1 else 10)


if __name__ == "__main__":
    unittest.main()
