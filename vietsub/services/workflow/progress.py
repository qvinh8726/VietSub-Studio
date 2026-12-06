"""Live state of the running VietSub job: status, step, result and the visible download progress."""
import contextlib
import copy
import sqlite3
import time

from vietsub import redaction
from vietsub.core.context import HOST as host
from vietsub.core.eta import StepRates
from vietsub.services.workflow.tracker import RATES_KEY, StepTracker

#: Step timing of the running job: real progress and the remaining time shown in the UI.
TRACKER = StepTracker()


def load_step_rates(store):
    """Continue from the step durations learned in earlier sessions."""
    TRACKER.rates = StepRates.load(store.get_meta(RATES_KEY))


def _save_step_rates():
    if host.app.config.get("TESTING") or not host.queue_persistence_enabled:
        return
    # The estimate is a convenience: a failed save is made up for by the next finished job.
    with contextlib.suppress(OSError, RuntimeError, sqlite3.Error):
        host.open_job_store().set_meta(RATES_KEY, TRACKER.rates.dump())


def report_step_progress(done, total):
    """Tell the progress bar how far the running step is, as ``done`` of ``total`` units."""
    if host.download_progress_is_silent() or not total or total <= 0:
        return
    TRACKER.report(done / total)
    host.EVENTS.bump()


def note_video_duration(video_path):
    """Remember how long the job's video is; the remaining time is estimated per second of video."""
    # Without a duration there is simply no estimate.
    with contextlib.suppress(OSError, RuntimeError, ValueError):
        TRACKER.set_video_seconds(host.get_video_duration_seconds(video_path))


def reset_progress(job_id=""):
    with host.status_lock:
        host.progress_status.update({
            "status": "running",
            "step": "resolve",
            "logs": [],
            "log_base_index": 0,
            "error": "",
            "job_id": job_id,
            "result_ready": False,
            "result": {
                "project_name": "",
                "project_dir": "",
                "video": "",
                "source_video": "",
                "thumbnail": "",
                "raw_srt": "",
                "translated_srt": "",
            }
        })
    TRACKER.start_job(job_id)
    host.EVENTS.bump()


def mark_current_job_persistence_error(error):
    message = redaction.redact_error(f"Không thể lưu trạng thái hàng đợi: {error}")
    with host.queue_state_lock:
        candidate_jobs = copy.deepcopy(host.workflow_jobs)
        for job in candidate_jobs:
            if job["id"] == host.current_job_id:
                job.update({"status": "error", "error": message, "result_ready": False})
                break
        host.replace_queue_jobs_locked(candidate_jobs)
    with host.status_lock:
        host.progress_status.update({"status": "error", "error": message, "result_ready": False})
    return host.QueuePersistenceError(message)


def update_progress(*, status=None, step=None, error=None, result=None, result_ready=None):
    safe_error = redaction.redact_error(error) if error is not None else None
    with host.status_lock:
        if status is not None:
            host.progress_status["status"] = status
        if step is not None:
            host.progress_status["step"] = step
        if safe_error is not None:
            host.progress_status["error"] = safe_error
        if result:
            host.progress_status["result"].update(result)
        if result_ready is not None:
            host.progress_status["result_ready"] = bool(result_ready)
    if step is not None:
        TRACKER.enter(step)
    if status in {"success", "error", "cancelled"} and TRACKER.finish(status == "success"):
        _save_step_rates()
    host.EVENTS.bump()
    if host.current_job_id:
        try:
            with host.queue_state_lock:
                candidate_jobs = copy.deepcopy(host.workflow_jobs)
                for job in candidate_jobs:
                    if job["id"] != host.current_job_id:
                        continue
                    if status is not None:
                        job["status"] = status
                    if step is not None:
                        job["step"] = step
                    if safe_error is not None:
                        job["error"] = safe_error
                    if result:
                        job["result"].update(result)
                    if result_ready is not None:
                        job["result_ready"] = bool(result_ready)
                    host.commit_queue_jobs_locked(candidate_jobs, retain_on_failure=True)
                    break
        except host.QueuePersistenceError as persist_error:
            raise host.mark_current_job_persistence_error(persist_error) from persist_error


def idle_download_progress():
    return {
        "active": False,
        "source": "",
        "phase": "",
        "downloaded": 0,
        "total": None,
        "percent": None,
        "speed": None,
        "connections": None,
        "notice": "",
        "logged_bucket": -1,
    }


def download_progress_is_silent():
    # The background prefetch must not overwrite what the visible job or preview shows.
    return bool(getattr(host.workflow_context, "quiet", False))


def reset_download_progress(source=""):
    if host.download_progress_is_silent():
        return
    with host.download_progress_lock:
        host.download_progress.clear()
        host.download_progress.update(host.idle_download_progress())
        host.download_progress.update({"active": True, "source": source, "phase": "start"})
    host.EVENTS.bump()


def clear_download_progress():
    if host.download_progress_is_silent():
        return
    with host.download_progress_lock:
        host.download_progress.clear()
        host.download_progress.update(host.idle_download_progress())
    host.EVENTS.bump()


def set_download_progress(**values):
    if host.download_progress_is_silent():
        return
    with host.download_progress_lock:
        host.download_progress.update(values)
    host.EVENTS.bump()


def format_megabytes(value):
    return f"{(value or 0) / (1024 * 1024):,.1f} MB"


def report_download_progress(downloaded, total=None, speed=None):
    """Progress callback for every downloader: updates /api/progress and logs each 10%."""
    if host.download_progress_is_silent():
        return
    downloaded = max(0, int(downloaded or 0))
    total = int(total) if total else None
    percent = min(100, int(downloaded * 100 / total)) if total else None
    with host.download_progress_lock:
        host.download_progress.update({
            "active": True,
            "phase": "download",
            "downloaded": downloaded,
            "total": total,
            "percent": percent,
            "speed": float(speed) if speed else None,
        })
        bucket = percent // 10 if percent is not None else None
        should_log = bucket is not None and bucket > host.download_progress.get("logged_bucket", -1)
        if should_log:
            host.download_progress["logged_bucket"] = bucket
    if total:
        TRACKER.report(downloaded / total)
    host.EVENTS.bump()
    if should_log:
        speed_text = f", {host.format_megabytes(speed)}/s" if speed else ""
        host.log_to_app(
            f"Tải video: {percent}% ({host.format_megabytes(downloaded)}/{host.format_megabytes(total)}{speed_text})",
            durable=False,
        )


def bound_download_callbacks():
    """(on_progress, on_notice) for stream_download, bound to the calling thread's context.

    stream_download calls them from its own download threads, where the thread-local
    workflow_context is empty; without this the background prefetch would overwrite the
    progress and console of the visible job.
    """
    quiet = host.download_progress_is_silent()

    def on_progress(downloaded, total=None, speed=None):
        if not quiet:
            host.report_download_progress(downloaded, total, speed)

    def on_notice(message):
        host.log_to_app(message, quiet=quiet)

    return on_progress, on_notice


def bound_download_connections_callback():
    """Keep worker-thread connection reports tied to the originating foreground job."""
    quiet = host.download_progress_is_silent()

    def on_connections(count):
        if not quiet:
            with host.download_progress_lock:
                host.download_progress["connections"] = count if type(count) is int and count > 0 else None

    return on_connections


def log_download_summary(result, started, label="video"):
    """One line with the size, time and average speed of a finished stream_download."""
    if not isinstance(result, dict) or not result.get("bytes"):
        return
    elapsed = max(0.001, time.monotonic() - started)
    connections = int(result.get("connections") or 1)
    how = f"{connections} kết nối song song" if connections > 1 else "1 kết nối"
    host.log_to_app(
        f"Đã tải {host.format_megabytes(result['bytes'])} {label} trong {elapsed:,.1f} giây "
        f"({host.format_megabytes(result['bytes'] / elapsed)}/s, {how})."
    )


def download_progress_snapshot():
    with host.download_progress_lock:
        snapshot = dict(host.download_progress) or host.idle_download_progress()
    snapshot.pop("logged_bucket", None)
    return snapshot


def progress_snapshot(after_log_index=0):
    with host.status_lock:
        after_log_index = max(after_log_index, host.progress_status["log_base_index"])
        start_index = min(
            len(host.progress_status["logs"]),
            max(0, after_log_index - host.progress_status["log_base_index"]),
        )
        snapshot = {
            "status": host.progress_status["status"],
            "step": host.progress_status["step"],
            "logs": list(host.progress_status["logs"][start_index:]),
            "log_base_index": host.progress_status["log_base_index"],
            "next_log_index": host.progress_status["log_base_index"] + len(host.progress_status["logs"]),
            "error": host.progress_status["error"],
            "job_id": host.progress_status.get("job_id", ""),
            "result_ready": bool(host.progress_status.get("result_ready")),
            "result": dict(host.progress_status["result"])
        }
    snapshot["download"] = host.download_progress_snapshot()
    # Real progress of the running job: percent of the whole job and the estimated seconds left.
    snapshot["progress"] = TRACKER.snapshot() if snapshot["status"] == "running" else None
    # Validation already ran when the job succeeded; polling only re-checks file presence.
    snapshot["result_ready"] = (
        snapshot["status"] == "success"
        and snapshot["result_ready"]
        and host.project_files_present(snapshot["result"])
    )
    return snapshot
