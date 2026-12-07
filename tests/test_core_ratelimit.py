"""RequestGate: requests in flight, spacing per minute, a shared pause after "slow down", and cancellable waits."""
import itertools
import threading
import time
import unittest

from vietsub.core.ratelimit import (
    JITTER_RATIO,
    MAX_JITTER_SECONDS,
    RateLimit,
    RequestGate,
    _default_jitter,
)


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

    def test_back_off_coalesces_concurrent_429_burst_into_one_halving(self):
        now = [10.0]
        gate = RequestGate(RateLimit(8), clock=lambda: now[0], coalesce_seconds=0.5, jitter=lambda _delay: 0.0)
        gate.back_off(2.0)
        self.assertEqual(gate.concurrency, 4)
        # Additional 429s arriving inside the same backoff window extend pause without halving again.
        now[0] = 10.2
        gate.back_off(3.0)
        self.assertEqual(gate.concurrency, 4)
        self.assertAlmostEqual(gate._resume_at, 13.2)
        now[0] = 13.0
        gate.back_off(1.0)
        self.assertEqual(gate.concurrency, 4)
        # Once the coalescing/pause window has elapsed, a new 429 halves again.
        now[0] = 14.5
        gate.back_off(0.0)
        self.assertEqual(gate.concurrency, 2)
        # Immediate duplicate zero-second back_off within coalesce_seconds is also coalesced.
        now[0] = 14.7
        gate.back_off(0.0)
        self.assertEqual(gate.concurrency, 2)
        now[0] = 15.1
        gate.back_off(0.0)
        self.assertEqual(gate.concurrency, 1)

    def test_back_off_adds_bounded_jitter(self):
        now = [100.0]
        gate = RequestGate(RateLimit(4), clock=lambda: now[0], jitter=lambda delay: min(0.5, delay * 0.1))
        gate.back_off(2.0)
        self.assertAlmostEqual(gate._resume_at, 102.2)
        self.assertEqual(_default_jitter(0.0), 0.0)
        self.assertEqual(_default_jitter(-1.0), 0.0)
        for delay in (0.5, 2.0, 30.0):
            sample = _default_jitter(delay)
            self.assertGreaterEqual(sample, 0.0)
            self.assertLessEqual(sample, min(MAX_JITTER_SECONDS, delay * JITTER_RATIO))


if __name__ == "__main__":
    unittest.main()
