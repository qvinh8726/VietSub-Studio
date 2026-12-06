"""Times the steps of the running VietSub job: real progress and the remaining time."""
import math
import threading
import time

from vietsub.core.eta import TIMED_STEPS, StepRates, overall_fraction, remaining_seconds

#: Meta key of the job store that keeps the learned step rates between runs.
RATES_KEY = "eta.vietsub"


class StepTracker:
    """What the running job is doing, since when and how far, plus the rates learned from past jobs."""

    def __init__(self, clock=time.monotonic):
        self._lock = threading.Lock()
        self._clock = clock
        self.rates = StepRates()
        self._job_id = ""
        self._step = ""
        self._started = 0.0
        self._fraction = None
        self._video_seconds = None
        self._timings = {}

    def start_job(self, job_id):
        with self._lock:
            self._job_id, self._step, self._fraction, self._video_seconds = job_id, "", None, None
            self._started = self._clock()
            self._timings = {}

    def _close_step_locked(self):
        if self._step in TIMED_STEPS:
            self._timings[self._step] = self._timings.get(self._step, 0.0) + (self._clock() - self._started)

    def enter(self, step):
        """The job moved on to ``step``; the time of the step it leaves is kept."""
        with self._lock:
            if step == self._step:
                return
            self._close_step_locked()
            self._step, self._fraction, self._started = step, None, self._clock()

    def report(self, fraction):
        """Progress inside the running step (0..1). It only moves forward."""
        if not isinstance(fraction, (int, float)) or isinstance(fraction, bool) or not math.isfinite(fraction):
            return
        with self._lock:
            self._fraction = max(self._fraction or 0.0, min(1.0, max(0.0, float(fraction))))

    def set_video_seconds(self, seconds):
        if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and math.isfinite(seconds) and seconds > 0:
            with self._lock:
                self._video_seconds = float(seconds)

    def finish(self, succeeded):
        """The job ended. A successful job teaches the rates; returns whether they changed."""
        with self._lock:
            self._close_step_locked()
            timings, video_seconds = self._timings, self._video_seconds
            self._step, self._fraction, self._timings = "", None, {}
            if not succeeded or not video_seconds:
                return False
            for step, seconds in timings.items():
                self.rates.observe(step, seconds, video_seconds)
            return bool(timings)

    def snapshot(self):
        """{"step_fraction", "percent", "eta_seconds"} of the running job; unknown values are None."""
        with self._lock:
            step, fraction = self._step, self._fraction
            eta = remaining_seconds(step, elapsed=self._clock() - self._started, fraction=fraction,
                                    video_seconds=self._video_seconds, rates=self.rates)
        return {
            "step_fraction": None if fraction is None else round(fraction, 4),
            "percent": round(overall_fraction(step, fraction) * 100, 1),
            "eta_seconds": None if eta is None else round(eta),
        }
