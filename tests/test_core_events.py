"""ChangeSignal: subscribers sleep until a publisher records a change."""
import threading
import time
import unittest

from vietsub.core.events import ChangeSignal


class ChangeSignalTests(unittest.TestCase):
    def test_a_waiter_returns_at_once_when_it_is_behind_and_times_out_when_nothing_changed(self):
        signal = ChangeSignal()
        self.assertEqual(signal.bump(), 1)
        self.assertEqual(signal.wait(0, timeout=5), 1, "a subscriber that is behind does not sleep")
        started = time.monotonic()
        self.assertEqual(signal.wait(1, timeout=0.05), 1)
        self.assertGreaterEqual(time.monotonic() - started, 0.04)
        self.assertEqual(signal.version, 1)

    def test_a_bump_wakes_every_waiting_subscriber(self):
        signal = ChangeSignal()
        seen = []
        waiting = threading.Barrier(4)

        def subscriber():
            waiting.wait(5)
            seen.append(signal.wait(0, timeout=10))

        threads = [threading.Thread(target=subscriber) for _ in range(3)]
        for thread in threads:
            thread.start()
        waiting.wait(5)
        time.sleep(0.05)                 # let the subscribers reach their wait
        signal.bump()
        for thread in threads:
            thread.join(5)
        self.assertEqual(seen, [1, 1, 1])

    def test_closing_releases_waiters_for_good_until_reopened(self):
        signal = ChangeSignal()
        released = threading.Event()
        thread = threading.Thread(target=lambda: (signal.wait(0, timeout=10), released.set()))
        thread.start()
        time.sleep(0.05)
        signal.close()
        self.assertTrue(released.wait(5))
        thread.join(5)
        self.assertTrue(signal.closed)
        started = time.monotonic()
        signal.wait(signal.version, timeout=10)
        self.assertLess(time.monotonic() - started, 1, "a closed signal never blocks")
        signal.reopen()
        self.assertFalse(signal.closed)


if __name__ == "__main__":
    unittest.main()
