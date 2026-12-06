"""The resident OCR worker: one thread for the whole session that OCRs the next queued video ahead of time.

VideOCR has no server mode: each run is a new process that starts PaddleOCR again, so its
models cannot stay loaded between videos. What stays resident is this worker. While the
running job translates, the GPU is idle; the worker uses that time to OCR the video that
is next in the queue into a staging file. When that job reaches its OCR step it takes the
file instead of running VideOCR again, but only for exactly the same inputs (the key
covers the video's bytes, the language, the crop, the resolution and VideOCR's settings).
A job that needs VideOCR while the worker runs for another key stops the worker first, so
two VideOCR processes never share the GPU.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any

#: How often a job that waits for the worker checks its cancel and relays progress.
WAIT_POLL_SECONDS = 0.5
#: How long a job waits for a cancelled run of the worker to stop its VideOCR process.
STOP_WAIT_SECONDS = 30.0

#: execute(plan, output_srt, cancel_event, report_progress) runs VideOCR in the worker's thread.
Execute = Callable[[Any, str, threading.Event, Callable[[float], None]], None]


def _remove(path: str) -> None:
    with suppress(OSError):
        os.remove(path)


@dataclass
class _Run:
    job_id: str
    key: str
    cancel: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    progress: float = 0.0

    def report(self, fraction: float) -> None:
        self.progress = min(1.0, max(self.progress, fraction))


class OcrWorker:
    """Runs ahead OCR for the queue, one VideOCR at a time, until ``stop``.

    ``next_job()`` names the job to OCR now ((id, job), or None when the GPU is not free),
    ``plan(job)`` returns (key, plan) with an empty key for a plan that cannot be reused,
    ``still_wanted(job_id)`` tells whether a run in progress is still useful.
    """

    def __init__(
        self,
        *,
        next_job: Callable[[], tuple[str, Any] | None],
        plan: Callable[[Any], tuple[str, Any]],
        execute: Execute,
        still_wanted: Callable[[str], bool],
        prepare_thread: Callable[[], None] = lambda: None,
        log: Callable[[str], None] = lambda _message: None,
        poll_seconds: float = 3.0,
        keep: int = 2,
    ) -> None:
        self._next_job = next_job
        self._plan = plan
        self._execute = execute
        self._still_wanted = still_wanted
        self._prepare_thread = prepare_thread
        self._log = log
        self._poll_seconds = poll_seconds
        self._keep = keep
        self._changed = threading.Condition()
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._foreground = 0
        self._running: _Run | None = None
        self._results: OrderedDict[str, str] = OrderedDict()
        self._tried: set[str] = set()
        self._staging: str | None = None

    def start(self) -> None:
        """Start the resident thread unless it runs already or the worker was stopped."""
        with self._changed:
            if self._stopping or (self._thread is not None and self._thread.is_alive()):
                return
            self._thread = threading.Thread(target=self._loop, name="vietsub-ocr-worker", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """End the worker for good: stop a run in progress and delete every staged result."""
        with self._changed:
            self._stopping = True
            run, thread = self._running, self._thread
            self._changed.notify_all()
        if run is not None:
            run.cancel.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        with self._changed:
            staged, self._results = list(self._results.values()), OrderedDict()
            staging, self._staging = self._staging, None
        for path in staged:
            _remove(path)
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)

    def running_job(self) -> str | None:
        """Id of the job whose video the worker is OCRing now."""
        with self._changed:
            return self._running.job_id if self._running is not None else None

    @contextmanager
    def foreground(
        self,
        key: Callable[[], str],
        *,
        check_cancel: Callable[[], None],
        on_wait: Callable[[], None] | None = None,
        on_progress: Callable[[float], None] | None = None,
    ) -> Generator[str | None, None, None]:
        """Hold the GPU for a job's own OCR and yield the staged result made for its key, or None.

        Nothing starts in the worker while a job is inside this block. A run in progress
        for the same key is waited for, with its progress relayed; one for another key is
        stopped. ``key`` is only computed when the worker has something to compare.
        """
        with self._changed:
            self._foreground += 1
            run = self._running
            busy = run is not None or bool(self._results)
        staged: str | None = None
        try:
            if busy:
                wanted = key()
                if run is not None:
                    adopt = bool(wanted) and run.key == wanted
                    if not adopt:
                        run.cancel.set()
                    elif on_wait is not None:
                        on_wait()
                    self._wait_for(run, check_cancel, on_progress if adopt else None)
                with self._changed:
                    staged = self._results.pop(wanted, None) if wanted else None
            yield staged
        finally:
            with self._changed:
                self._foreground -= 1
                self._changed.notify_all()
            if staged is not None:
                _remove(staged)

    def _wait_for(self, run: _Run, check_cancel: Callable[[], None],
                  on_progress: Callable[[float], None] | None) -> None:
        while not run.done.wait(WAIT_POLL_SECONDS):
            try:
                check_cancel()
            except BaseException:
                run.cancel.set()
                run.done.wait(STOP_WAIT_SECONDS)
                raise
            if on_progress is not None:
                on_progress(run.progress)

    def _loop(self) -> None:
        self._prepare_thread()
        while True:
            with self._changed:
                self._changed.wait(self._poll_seconds)
                if self._stopping:
                    return
                idle = not self._foreground and self._running is None
            if idle:
                try:
                    self._ahead_once()
                except Exception as error:  # noqa: BLE001 - a failed plan only means the job OCRs on its turn
                    self._log(f"Chưa OCR trước được video kế tiếp: {error}")

    def _ahead_once(self) -> None:
        picked = self._next_job()
        if picked is None or picked[0] in self._tried:
            return
        job_id, job = picked
        self._tried.add(job_id)
        key, plan = self._plan(job)
        with self._changed:
            if self._stopping or self._foreground or not key or key in self._results:
                return
            run = self._running = _Run(job_id, key)
        self._log("OCR trước video kế tiếp trong hàng đợi trong lúc video hiện tại đang dịch.")
        self._execute_run(run, plan)

    def _execute_run(self, run: _Run, plan: Any) -> None:
        staged = os.path.join(self._staging_dir(), f"{run.key}.srt")
        threading.Thread(target=self._watch, args=(run,), name="vietsub-ocr-watch", daemon=True).start()
        succeeded = False
        try:
            self._execute(plan, staged, run.cancel, run.report)
            succeeded = not run.cancel.is_set()
        except Exception as error:  # noqa: BLE001 - a failed run only means the job OCRs on its turn
            self._log(f"Dừng OCR trước video kế tiếp: {error}")
        finally:
            with self._changed:
                if succeeded:
                    self._results[run.key] = staged
                    while len(self._results) > self._keep:
                        _remove(self._results.popitem(last=False)[1])
                else:
                    _remove(staged)
                self._running = None
                run.done.set()
                self._changed.notify_all()
        if succeeded:
            self._log("Đã OCR trước xong video kế tiếp; job đó sẽ dùng lại kết quả.")

    def _watch(self, run: _Run) -> None:
        """Stop the run when its job leaves the queue without running (removed, edited, failed) or on stop."""
        while not run.done.wait(self._poll_seconds):
            if self._stopping or not self._still_wanted(run.job_id):
                run.cancel.set()
                return

    def _staging_dir(self) -> str:
        with self._changed:
            if self._staging is None:
                self._staging = tempfile.mkdtemp(prefix="VietSub-OCR-ahead-")
            return self._staging
