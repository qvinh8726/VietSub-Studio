"""How far a job is and how long it still needs, learned from how long earlier jobs took."""
from __future__ import annotations

import json
import math
from collections.abc import Mapping

#: The steps that take time, in the order a job runs them.
TIMED_STEPS = ("download", "ocr", "translate")
#: The part of the whole job each step covers, as (start, end) fractions of the progress bar.
STEP_SPANS: Mapping[str, tuple[float, float]] = {
    "resolve": (0.0, 0.02), "download": (0.02, 0.2), "ocr": (0.2, 0.7), "translate": (0.7, 1.0), "done": (1.0, 1.0),
}


def overall_fraction(step: str, step_fraction: float | None) -> float:
    """Progress of the whole job, given the running step and how far that step is (0..1, or unknown)."""
    start, end = STEP_SPANS.get(step, (0.0, 0.0))
    inside = 0.0 if step_fraction is None or not math.isfinite(step_fraction) else min(1.0, max(0.0, step_fraction))
    return start + (end - start) * inside


class StepRates:
    """Seconds of work per second of video for each step: a moving average over finished jobs."""

    def __init__(self, rates: Mapping[str, float] | None = None, *, weight: float = 0.3) -> None:
        if not 0 < weight <= 1:
            raise ValueError("weight must be in (0, 1]")
        self._weight = weight
        self._rates: dict[str, float] = {}
        for step, rate in (rates or {}).items():
            if step in TIMED_STEPS and _positive(rate):
                self._rates[step] = float(rate)

    def observe(self, step: str, seconds: float, video_seconds: float) -> None:
        """Record that ``step`` took ``seconds`` for a video of ``video_seconds``."""
        if step not in TIMED_STEPS or not _positive(seconds) or not _positive(video_seconds):
            return
        rate = seconds / video_seconds
        known = self._rates.get(step)
        self._rates[step] = rate if known is None else known + self._weight * (rate - known)

    def seconds(self, step: str, video_seconds: float | None) -> float | None:
        """How long ``step`` is expected to take for this video, or None without history."""
        rate = self._rates.get(step)
        if rate is None or video_seconds is None or not _positive(video_seconds):
            return None
        return rate * video_seconds

    def dump(self) -> str:
        return json.dumps(self._rates, sort_keys=True)

    @classmethod
    def load(cls, text: str | None) -> StepRates:
        """Rates saved by ``dump``; anything unreadable yields empty rates."""
        try:
            value: object = json.loads(text) if text else {}
        except ValueError:
            value = {}
        rates: dict[str, float] = {}
        if isinstance(value, dict):
            for step, rate in value.items():        # pyright: ignore[reportUnknownVariableType]
                if isinstance(step, str) and isinstance(rate, (int, float)) and not isinstance(rate, bool):
                    rates[step] = float(rate)
        return cls(rates)


def _positive(value: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def remaining_seconds(step: str, *, elapsed: float, fraction: float | None, video_seconds: float | None,
                      rates: StepRates) -> float | None:
    """Seconds until the job finishes, or None when there is nothing to base an estimate on.

    The running step is extrapolated from its own progress when that is known, otherwise
    from the history; the steps after it come from the history.
    """
    if step not in TIMED_STEPS:
        return None
    if fraction is not None and math.isfinite(fraction) and 0.02 <= fraction <= 1:
        current = max(0.0, elapsed) * (1 - fraction) / fraction
    else:
        expected = rates.seconds(step, video_seconds)
        if expected is None:
            return None
        current = max(0.0, expected - max(0.0, elapsed))
    later = 0.0
    for name in TIMED_STEPS[TIMED_STEPS.index(step) + 1:]:
        expected = rates.seconds(name, video_seconds)
        if expected is None:
            return None
        later += expected
    return current + later
