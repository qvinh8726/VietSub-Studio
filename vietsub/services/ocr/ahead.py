"""What the resident OCR worker reads from the app: the next queued video, and whether it is still wanted."""
import os

from vietsub.core.context import HOST as host
from vietsub.services.ocr.worker import OcrWorker


def prepare_thread():
    """The worker never writes to the visible job: its lines are marked as background and kept off the console."""
    host.workflow_context.quiet = True
    host.workflow_context.detached = True


def next_job():
    """(id, job) of the job the queue runs next while the running job translates; None otherwise."""
    if host.shutdown_event.is_set():
        return None
    with host.status_lock:
        translating = host.progress_status["status"] == "running" and host.progress_status["step"] == "translate"
    if not translating:
        return None
    with host.queue_state_lock:
        job = next((dict(item) for item in host.workflow_jobs if item["status"] == "queued"), None)
        current_job_id = host.current_job_id
    # A resumed job OCRs the files of its project; only a fresh job starts from its source video.
    if not job or job["id"] == current_job_id or job.get("resume_step", "download") != "download":
        return None
    video = str(job.get("source_video") or "")
    # Until the prefetch has downloaded the video there is nothing to OCR yet.
    return (job["id"], job) if video and os.path.isfile(video) else None


def plan_job(job):
    """(key, plan) of the exact VideOCR run the job's OCR step would make, read now."""
    plan = host.plan_videocr(
        job["source_video"],
        job.get("ocr_lang") or "ch",
        job.get("crop_coords"),
        job.get("use_saved_crop", True),
        job.get("video_resolution"),
    )
    return host.videocr_plan_key(plan), plan


def run_plan(plan, output_srt, cancel_event, report_progress):
    """One ahead run in the worker's thread: its own cancel, its progress kept for a job that waits for it."""
    context = host.workflow_context
    context.cancel_event, context.ocr_progress_observer = cancel_event, report_progress
    try:
        host.execute_videocr_plan(plan, output_srt)
    finally:
        context.cancel_event = context.ocr_progress_observer = context.ocr_span = None


def still_wanted(job_id):
    """True while the job waits in the queue or runs; the queue worker changes both under queue_state_lock."""
    if host.shutdown_event.is_set():
        return False
    with host.queue_state_lock:
        return host.current_job_id == job_id or any(
            item["id"] == job_id and item["status"] == "queued" for item in host.workflow_jobs
        )


def log(message):
    host.log_to_app(message, quiet=True)


def create_worker():
    return OcrWorker(next_job=next_job, plan=plan_job, execute=run_plan, still_wanted=still_wanted,
                     prepare_thread=prepare_thread, log=log)


def start_worker():
    """Start the resident worker when the queue runs; not in tests and not while the app closes."""
    if host.app.config.get("TESTING") or host.shutdown_event.is_set():
        return
    host.OCR_WORKER.start()
