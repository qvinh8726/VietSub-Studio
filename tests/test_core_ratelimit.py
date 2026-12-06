"""RequestGate: requests in flight, spacing per minute, a shared pause after "slow down", and cancellable waits."""
import itertools
import threading
import time
import unittest

from vietsub.core.ratelimit import RateLimit, RequestGate


def no_cancel():
    return None


class RequestGateTests(unittest.TestCase):
    def test_no_more_than_max_concurrency_requests_are_in_flight(self):
        gate = RequestGate(RateLimit(2))
        lock = threading.Lock()
        state = {"now": 0, "peak": 0}

        def request():
            with gate.slot(no_cancel):
                with lock:
                    state["now"] += 1
                    state["peak"] = max(state["peak"], state["now"])
                time.sleep(0.05)
                with lock:
                    state["now"] -= 1

        threads = [threading.Thread(target=request) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        self.assertEqual(state["peak"], 2)

    def test_requests_per_minute_spaces_the_starts(self):
        gate = RequestGate(RateLimit(4, 1200))  # one start every 50 ms
        starts = []
        for _ in range(4):
            with gate.slot(no_cancel):
                starts.append(time.monotonic())
        gaps = [later - earlier for earlier, later in itertools.pairwise(starts)]
        self.assertGreaterEqual(min(gaps), 0.045)

    def test_back_off_pauses_every_request_and_halves_the_concurrency(self):
        gate = RequestGate(RateLimit(4))
        gate.back_off(0.2)
        self.assertEqual(gate.concurrency, 2)
        started = time.monotonic()
        with gate.slot(no_cancel):
            waited = time.monotonic() - started
        self.assertGreaterEqual(waited, 0.18)
        gate.back_off(0)
        gate.back_off(-5)
        self.assertEqual(gate.concurrency, 1, "never below one request")

    def test_a_cancel_while_waiting_ends_the_wait_without_taking_a_slot(self):
        gate = RequestGate(RateLimit(1))
        calls = []

        def cancel_on_third_check():
            calls.append(1)
            if len(calls) == 3:
                raise RuntimeError("cancelled")

        holder_ready, release = threading.Event(), threading.Event()

        def hold():
            with gate.slot(no_cancel):
                holder_ready.set()
                release.wait(5)

        holder = threading.Thread(target=hold)
        holder.start()
        holder_ready.wait(5)
        try:
            with self.assertRaisesRegex(RuntimeError, "cancelled"), gate.slot(cancel_on_third_check):
                self.fail("the slot is taken")
        finally:
            release.set()
            holder.join(5)
        with gate.slot(no_cancel):
            pass


if __name__ == "__main__":
    unittest.main()
