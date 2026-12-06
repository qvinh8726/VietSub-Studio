"""The VietSub job queue: job records, persistence, and adding, retrying and deleting jobs."""
import copy
import hashlib
import json
import os
import sqlite3
import time
import uuid

from vietsub import channel_presets, redaction, storage
from vietsub.core import jobstore
from vietsub.core import queue_filter as queue_filters
from vietsub.core.context import HOST as host
from vietsub.sources import local as local_source

#: The kind of the VietSub queue's jobs in the job store (jobs.sqlite3).
QUEUE_KIND = "vietsub"
#: Meta key holding the SHA-256 of the last workflow_queue.json that was imported.
LEGACY_QUEUE_MARKER = "vietsub.legacy_queue_sha256"


def get_job_retry_step(job):
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    available_video = result.get("video") or ""
    if not os.path.isfile(str(available_video)):
        available_video = result.get("video_destination") or ""
    if os.path.isfile(str(available_video)):
        translation_failed = job.get("step") == "translate" or job.get("resume_step") == "translate"
        if translation_failed and os.path.isfile(str(result.get("raw_srt") or "")):
            return "translate"
        return "ocr"
    return "download"


def job_disk_bytes(job, keep_srt=True):
    try:
        return storage.reclaimable_bytes(storage.inventory(storage.candidates(job, keep_srt)))
    except OSError:
        return 0


def job_disk_cache_key(job):
    """What the cached sizes of a finished job depend on: its recorded files (size and
    modification time) and the folders that hold them (adding, removing or renaming an
    entry changes a folder's modification time)."""
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    values = (job.get("source_video"), *(result.get(key) for key in host.DISK_USAGE_PATH_KEYS))
    paths = sorted({value for value in values if isinstance(value, str) and value})
    fingerprint = []
    for path in (*paths, *sorted({os.path.dirname(path) for path in paths})):
        try:
            info = os.stat(path, follow_symlinks=False)
            fingerprint.append((path, info.st_size, info.st_mtime_ns))
        except OSError:
            fingerprint.append((path, None, None))
    return (job.get("id"), job.get("status"), job.get("finished_at"), tuple(fingerprint))


def job_disk_sizes(job):
    """(bytes freed when keeping the SRTs, bytes freed when deleting them too) for the queue view.

    Deleting recomputes from the disk; these numbers are only what the list shows.
    """
    def measure():
        return host.job_disk_bytes(job), host.job_disk_bytes(job, keep_srt=False)

    if job.get("status") not in {"success", "error", "cancelled"}:
        return measure()                  # a running job's files change all the time
    return host.DISK_USAGE_CACHE.get_or_compute(host.job_disk_cache_key(job), measure)


def _checked_delete_request(ids, delete_files, keep_srt, dry_run):
    """The distinct job ids of a bulk-delete request; a malformed request raises ValueError."""
    if not isinstance(ids, list) or not ids or len(ids) > host.MAX_IN_MEMORY_JOBS:
        raise ValueError("ids phải là danh sách ID không rỗng trong giới hạn hàng đợi.")
    if any(not isinstance(value, str) or not value.strip() for value in ids):
        raise ValueError("ID job không hợp lệ.")
    if any(type(value) is not bool for value in (delete_files, keep_srt, dry_run)):
        raise ValueError("delete_files, keep_srt và dry_run phải là boolean.")
    return list(dict.fromkeys(ids))


def _deletable_jobs(ids, failures):
    """The requested jobs that nothing is working on; the others are reported in ``failures``."""
    jobs_by_id = {job["id"]: job for job in host.workflow_jobs}
    selected = []
    for job_id in ids:
        job = jobs_by_id.get(job_id)
        if not job:
            failures.append({"id": job_id, "error": "Không tìm thấy job."})
        elif (job.get("status") == "running" or job_id in {host.current_job_id, host.prefetch_job_id}
              or host.editor_uses_job(job_id)):
            failures.append({"id": job_id, "error": "Job đang được VietSub/Auto Edit xử lý; chưa thể xoá."})
        else:
            selected.append(job)
    return selected


def _plan_file_deletion(selected, keep_srt, protected, failures):
    """Which files each selected job may delete: ({job id: paths}, {job id: inventory}).

    ``protected`` starts as the paths other features hold and grows with every file a job
    that stays in the queue still refers to.
    """
    if host.preview_lock.locked():
        raise RuntimeError("Hãy chờ chuẩn bị preview xong trước khi xoá file.")
    selected_ids = {job["id"] for job in selected}
    plans, planned_items = {}, {}
    for job in host.workflow_jobs:
        if job["id"] not in selected_ids:
            protected.update(storage.candidates(job, keep_srt=False))
    for job in selected:
        paths = set()
        try:
            paths = storage.candidates(job, keep_srt) - protected
            planned_items[job["id"]] = storage.inventory(paths)
            plans[job["id"]] = paths
        except OSError as error:
            protected.update(paths)
            failures.append({"id": job["id"], "error": redaction.redact_error(error)})
    # A failed inventory protects all its recorded assets, including SRT,
    # from a different selected job. Healthy jobs can still be cleaned.
    for job in selected:
        if job["id"] not in plans:
            protected.update(storage.video_paths(job))
            result = job.get("result") or {}
            protected.update(storage.canonical(result[key]) for key in ("raw_srt", "translated_srt")
                             if isinstance(result.get(key), str) and result[key])
    return {key: paths - protected for key, paths in plans.items()}, planned_items


def _delete_planned_files(items):
    """Delete the planned files: (bytes freed, per-file errors)."""
    if not items:
        return 0, []
    # Fail before any unlink if durable queue state is unavailable. Records
    # with unlink failures remain retryable; missing files are idempotent.
    try:
        host.persist_queue_state_locked()
    except (OSError, UnicodeError) as error:
        raise host.QueuePersistenceError(str(error)) from error
    freed_bytes, file_errors = storage.delete_inventory(items)
    host.DISK_USAGE_CACHE.clear()
    return freed_bytes, file_errors


def _jobs_fully_deleted(selected, plans, delete_files, file_errors, failures):
    """Ids of the jobs whose record can go; a job with a file that would not delete is reported instead."""
    deleted_ids = []
    for job in selected:
        job_id = job["id"]
        if delete_files and job_id not in plans:
            continue
        errors = [redaction.redact_error(entry["error"]) for entry in file_errors if entry["path"] in plans.get(job_id, ())]
        if errors:
            failures.append({"id": job_id, "error": "; ".join(errors)})
        else:
            deleted_ids.append(job_id)
    return deleted_ids


def _pin_kept_inputs(selected, deleted_ids):
    # A record-only choice also survives the next startup cache prune.
    # Pin only app-managed inputs, never write beside external local files.
    for job in selected:
        if job["id"] not in deleted_ids:
            continue
        for path in storage.video_paths(job):
            if (host.is_managed_local_video(path) or host.path_is_within(path, host.get_download_cache_dir())) and storage.safe_regular(path):
                with open(path + ".vietsub-keep", "a", encoding="utf-8"):
                    pass


def _expire_deleted_previews(items, failed_paths):
    # Expire previews only for paths actually removed. Record-only deletion
    # deliberately leaves managed uploads and all other files untouched.
    with host.preview_registry_lock:
        for preview_id, preview in list(host.preview_registry.items()):
            path = preview.get("source_video")
            if path and storage.canonical(path) in items and storage.canonical(path) not in failed_paths:
                host.preview_registry.pop(preview_id, None)

def bulk_delete_jobs(ids, *, delete_files=False, keep_srt=True, dry_run=False):
    ids = _checked_delete_request(ids, delete_files, keep_srt, dry_run)
    failures, deleted_ids, freed_bytes = [], [], 0
    with host.operation_admission_lock, host.queue_state_lock:
        selected = _deletable_jobs(ids, failures)
        plans, planned_items = {}, {}
        protected = host.editor_protected_paths()
        if delete_files:
            plans, planned_items = _plan_file_deletion(selected, keep_srt, protected, failures)
        items = {path: info for key, inventory in planned_items.items()
                 for path, info in inventory.items() if path in plans[key]}
        estimate = storage.reclaimable_bytes(items)
        if dry_run:
            eligible = sum(not delete_files or job["id"] in plans for job in selected)
            return {"selected_count": eligible, "reclaimable_bytes": estimate,
                    "failures": failures, "deleted_ids": [], "freed_bytes": 0}
        freed_bytes, file_errors = _delete_planned_files(items)
        failed_paths = {entry["path"] for entry in file_errors}
        deleted_ids = _jobs_fully_deleted(selected, plans, delete_files, file_errors, failures)
        if deleted_ids and not delete_files:
            _pin_kept_inputs(selected, deleted_ids)
        if deleted_ids:
            candidate_jobs = [job for job in host.workflow_jobs if job["id"] not in deleted_ids]
            host.commit_queue_jobs_locked(candidate_jobs)
    if delete_files:
        _expire_deleted_previews(items, failed_paths)
    return {"deleted_ids": deleted_ids, "freed_bytes": freed_bytes,
            "reclaimable_bytes": estimate, "failures": failures, "jobs": host.queue_snapshot()}


def serialize_job(job):
    serialized = {
        key: job.get(key)
        for key in (
            "id", "source_url", "video_id", "video_title", "project_name", "ocr_lang",
            "crop_coords", "video_resolution", "preview_id", "status", "step", "error",
            "error_code", "result",
            "created_at", "started_at", "finished_at", "source_type", "needs_edge_login",
            "resume_step", "channel_preset_id", "pipeline",
        )
    }
    serialized["retry_step"] = (
        host.get_job_retry_step(job) if job.get("status") in {"error", "cancelled"} else None
    )
    serialized["result_ready"] = (
        job.get("status") == "success"
        and bool(job.get("result_ready"))
        and host.project_files_present(serialized.get("result"))
    )
    serialized["disk_bytes"], serialized["disk_bytes_with_srt"] = host.job_disk_sizes(job)
    return serialized


def persisted_job(job):
    return {key: job.get(key) for key in host.PERSISTED_JOB_KEYS}


def write_queue_file(path, jobs):
    """Write jobs as a v2.1 workflow_queue.json. The app saves its queue in the job store now;
    this format is only read by the importer and written for a downgrade (--export-legacy-queues)."""
    payload = {
        "version": host.QUEUE_SCHEMA_VERSION,
        "jobs": [host.persisted_job(job) for job in jobs[-host.MAX_PERSISTED_JOBS:]],
    }
    host.legacy_write_json(path, payload)


def _store_records(jobs):
    """The jobs as (id, status, payload, creation time) for the job store."""
    for job in jobs[-host.MAX_PERSISTED_JOBS:]:
        created_at = job.get("created_at")
        if isinstance(created_at, bool) or not isinstance(created_at, (int, float)):
            created_at = None
        yield job["id"], job["status"], jobstore.json_safe(host.persisted_job(job)), created_at


def persist_queue_state_locked(jobs=None):
    """Save the queue (the live one by default) in the job store; only rows that changed are written."""
    if host.app.config.get("TESTING") or not host.queue_persistence_enabled:
        return
    try:
        host.open_job_store().replace_jobs(QUEUE_KIND, _store_records(host.workflow_jobs if jobs is None else jobs))
    except (sqlite3.Error, ValueError, TypeError, RuntimeError) as error:
        raise host.QueuePersistenceError(str(error)) from error


def replace_queue_jobs_locked(candidate_jobs):
    host.workflow_jobs[:] = candidate_jobs
    host.queue_revision += 1
    host.EVENTS.bump()


def commit_queue_jobs_locked(candidate_jobs, *, retain_on_failure=False):
    try:
        host.persist_queue_state_locked(candidate_jobs)
    except (OSError, UnicodeError) as error:
        if retain_on_failure:
            host.replace_queue_jobs_locked(candidate_jobs)
        if isinstance(error, host.QueuePersistenceError):
            raise
        raise host.QueuePersistenceError(str(error)) from error
    host.replace_queue_jobs_locked(candidate_jobs)


def normalize_persisted_job(value):
    if not isinstance(value, dict):
        return None
    try:
        ocr_lang = host.validate_ocr_lang(value.get("ocr_lang", "ch"))
        crop_coords = host.validate_crop_coords(value.get("crop_coords"))
        resolution = host.validate_video_resolution(value.get("video_resolution"))
    except ValueError:
        return None

    status = value.get("status")
    if status not in {"queued", "running", "success", "error", "cancelled"}:
        status = "error"
    error = str(value.get("error") or "")
    if status == "running":
        status = "error"
        error = "App đã đóng khi job đang chạy. Bấm Chạy lại để tiếp tục từ file đã có."

    valid_source_types = {"local", *host.DOWNLOAD_SOURCE_TYPES}
    source_type = value.get("source_type") if value.get("source_type") in valid_source_types else "douyin"
    result = value.get("result") if isinstance(value.get("result"), dict) else {}
    source_video = str(value.get("source_video") or "")
    if (source_type == "local" and not result.get("source_video_deleted")
            and not os.path.isfile(source_video) and not os.path.isfile(str(result.get("video") or ""))):
        status = "error"
        error = "Video local không còn tồn tại. Hãy chọn lại file MP4."

    error_code = value.get("error_code") if value.get("error_code") in host.JOB_ERROR_CODES else ""
    result_ready = bool(value.get("result_ready", False))
    if status == "success" and (
        "result_ready" not in value or result_ready
    ):
        # Recheck successful files so older false-positive translations become retryable.
        result_ready = host.project_result_ready(result)
        if not result_ready:
            status = "error"
            if host.project_files_present(result) and os.path.isdir(str(result.get("project_dir") or "")):
                error_code = "translation_invalid"
                error = (
                    "File phụ đề dịch không hợp lệ (thiếu block, sai timestamp hoặc chưa được dịch). "
                    "Hãy chạy lại bước dịch."
                )
            else:
                error_code = "project_missing"
                error = (
                    "Không tìm thấy file dự án ở vị trí cũ; thư mục có thể đã bị di chuyển, "
                    "đổi tên hoặc xoá. Hãy trả thư mục về vị trí cũ rồi mở lại app, hoặc xoá job này."
                )

    return {
        "id": str(value.get("id") or uuid.uuid4().hex),
        "source_url": str(value.get("source_url") or ""),
        "video_id": str(value.get("video_id") or ""),
        "video_title": str(value.get("video_title") or ""),
        "source_video": source_video,
        "project_name": str(value.get("project_name") or ""),
        "ocr_lang": ocr_lang,
        "crop_coords": crop_coords,
        "video_resolution": (
            {"width": resolution[0], "height": resolution[1]} if resolution else None
        ),
        "preview_id": str(value.get("preview_id") or ""),
        "use_saved_crop": bool(value.get("use_saved_crop", False)),
        "source_type": source_type,
        "managed_source": bool(value.get("managed_source", source_type == "local")),
        "status": status,
        "step": value.get("step") if value.get("step") in {"resolve", "download", "ocr", "translate", "done"} else "resolve",
        "error": error,
        "result": dict(result),
        "result_ready": result_ready if status == "success" else False,
        "error_code": error_code if status in {"error", "cancelled"} else "",
        "needs_edge_login": bool(value.get("needs_edge_login", False)),
        "resume_step": (
            "translate"
            if status == "error"
            # Jobs saved before v1.5.4 only carry the legacy Vietnamese message.
            and (error_code == "translation_invalid" or "tiếng Trung" in error)
            else value.get("resume_step")
            if value.get("resume_step") in {"download", "ocr", "translate"}
            else "download"
        ),
        "channel_preset_id": str(value.get("channel_preset_id") or ""),
        "channel_preset_pinned": bool(
            value["channel_preset_pinned"]
            if "channel_preset_pinned" in value
            else bool(value.get("channel_preset_id"))
        ),
        "pipeline": copy.deepcopy(value["pipeline"]) if isinstance(value.get("pipeline"), dict) else None,
        "created_at": value.get("created_at") or int(time.time()),
        "started_at": value.get("started_at"),
        "finished_at": value.get("finished_at"),
    }


def quarantine_corrupt_file(path):
    if not os.path.isfile(path):
        return ""
    # The random suffix keeps two quarantines within the same second apart.
    quarantined = f"{path}.corrupt-{int(time.time())}-{uuid.uuid4().hex[:8]}"
    try:
        os.replace(path, quarantined)
        host.log_to_app(f"Đã tách file dữ liệu hỏng để không làm mất dữ liệu: {quarantined}", "error")
        return quarantined
    except OSError as error:
        host.log_to_app(f"Không thể tách file dữ liệu hỏng: {error}", "error")
        return ""


def load_queue_file(path):
    """Load saved jobs. Raises OSError when the file exists but cannot be read now."""
    if not os.path.isfile(path):
        return []
    try:
        text = host.read_text_file_with_retry(path)
    except FileNotFoundError:
        return []
    try:
        payload = json.loads(text)
    except ValueError:
        host.quarantine_corrupt_file(path)
        return []
    if not isinstance(payload, dict):
        host.quarantine_corrupt_file(path)
        return []
    version = payload.get("version", 1)
    if version not in {1, host.QUEUE_SCHEMA_VERSION}:
        host.quarantine_corrupt_file(path)
        return []
    values = payload.get("jobs", [])
    if not isinstance(values, list):
        host.quarantine_corrupt_file(path)
        return []
    jobs = [host.normalize_persisted_job(value) for value in values[-host.MAX_PERSISTED_JOBS:]]
    return [job for job in jobs if job]


def is_managed_local_video(path):
    if not path:
        return False
    try:
        local_root = os.path.normcase(os.path.abspath(host.LOCAL_VIDEO_DIR))
        candidate = os.path.normcase(os.path.abspath(path))
        return os.path.commonpath([local_root, candidate]) == local_root
    except (OSError, ValueError):
        return False


def remove_managed_source_if_unused(path):
    if not host.is_managed_local_video(path) or os.path.exists(path + ".vietsub-keep"):
        return
    target_canon = storage.canonical(path)
    with host.operation_admission_lock, host.queue_state_lock:
        if target_canon in host.editor_protected_paths():
            return
        in_use = any(
            job.get("source_video") and storage.canonical(job["source_video"]) == target_canon
            for job in host.workflow_jobs
        )
        if in_use:
            return
        with host.preview_registry_lock:
            in_preview = any(
                preview.get("source_video") and storage.canonical(preview["source_video"]) == target_canon
                for preview in host.preview_registry.values()
            )
        if in_preview:
            return
        try:
            if storage.safe_regular(path):
                os.remove(path)
        except (FileNotFoundError, OSError):
            pass


def prune_orphaned_local_videos(referenced_paths=None):
    if not os.path.isdir(host.LOCAL_VIDEO_DIR):
        return 0
    referenced = {
        os.path.normcase(os.path.abspath(path))
        for path in (referenced_paths or [])
        if path
    }
    cutoff = time.time() - host.PREVIEW_TTL_SECONDS
    removed = 0
    for name in os.listdir(host.LOCAL_VIDEO_DIR):
        path = os.path.join(host.LOCAL_VIDEO_DIR, name)
        try:
            if (
                os.path.isfile(path)
                and os.path.splitext(name)[1].lower() in local_source.LOCAL_VIDEO_EXTENSIONS
                and not os.path.exists(path + ".vietsub-keep")
                and os.path.normcase(os.path.abspath(path)) not in referenced
                and os.path.getmtime(path) < cutoff
            ):
                os.remove(path)
                removed += 1
        except OSError:
            pass
    return removed


def _set_legacy_file_aside(path):
    """Keep an imported legacy file as a backup under a name the app never reads."""
    target = path + ".migrated"
    if os.path.exists(target):
        # An earlier backup stays as it is; the random part keeps two imports in one second apart.
        target = f"{path}.migrated-{int(time.time())}-{uuid.uuid4().hex[:8]}"
    try:
        os.replace(path, target)
    except OSError as error:
        # The marker stored with the jobs stops this file from being imported again.
        host.log_to_app(f"Đã chuyển hàng đợi vào jobs.sqlite3 nhưng chưa đổi tên được file cũ: {error}", "error")
        return ""
    return target


def _import_legacy_queue(store):
    """Move the jobs of a v2.1 workflow_queue.json into the job store, once.

    The file stays on disk under a new name. Raises OSError when it exists but cannot be
    read now; it is then left untouched and imported at a later start.
    """
    path = host.QUEUE_PATH
    if not os.path.isfile(path):
        return
    with open(path, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    if store.get_meta(LEGACY_QUEUE_MARKER) != digest:
        legacy_jobs = host.load_queue_file(path)        # a corrupt file is quarantined and yields no jobs
        if not os.path.isfile(path):
            return
        stored = store.list_jobs(QUEUE_KIND, by_insertion=True)
        merged = jobstore.merge_legacy_jobs(stored, _store_records(legacy_jobs))
        store.replace_jobs(QUEUE_KIND, merged, meta={LEGACY_QUEUE_MARKER: digest})
        host.log_to_app(
            f"Đã chuyển {len(legacy_jobs)} job từ {os.path.basename(path)} sang jobs.sqlite3 "
            f"({len(merged) - len(stored)} job mới)."
        )
    backup = _set_legacy_file_aside(path)
    if backup:
        host.log_to_app(f"File hàng đợi cũ được giữ làm bản sao lưu: {backup}")


def _open_queue_store():
    """(store, whether every earlier job is known). (None, False) when the store cannot be used."""
    try:
        store = host.open_job_store()
    except (OSError, RuntimeError, sqlite3.Error) as error:
        host.log_to_app(
            f"Chưa mở được kho hàng đợi jobs.sqlite3 ({error}). Phiên này không lưu hàng đợi; "
            "hãy đóng các chương trình đang giữ file rồi mở lại app.",
            "error",
        )
        return None, False
    try:
        _import_legacy_queue(store)
    except OSError as error:
        host.log_to_app(
            f"Chưa đọc được file hàng đợi cũ ({error}). File được giữ nguyên và sẽ được chuyển vào "
            "jobs.sqlite3 ở lần mở app sau.",
            "error",
        )
        return store, False
    except (sqlite3.Error, ValueError, TypeError) as error:
        host.log_to_app(f"Chưa chuyển được file hàng đợi cũ vào jobs.sqlite3; file được giữ nguyên: {error}", "error")
        return store, False
    return store, True


def initialize_queue_state():
    with host.queue_state_lock:
        if host.queue_state_initialized:
            return
        host.queue_state_initialized = True
        store, complete = _open_queue_store()
        if store is not None:
            host.load_step_rates(store)
        try:
            records = store.list_jobs(QUEUE_KIND, by_insertion=True) if store is not None else None
        except sqlite3.Error as error:
            host.log_to_app(f"Chưa đọc được hàng đợi trong jobs.sqlite3 ({error}). Phiên này không lưu hàng đợi.", "error")
            records = None
        if records is None:
            host.queue_revision += 1
            return
        loaded_jobs = [job for job in (host.normalize_persisted_job(record.payload) for record in records) if job]
        host.workflow_jobs[:] = loaded_jobs
        host.queue_revision += 1
        host.queue_persistence_enabled = True
        referenced_paths = [job.get("source_video") for job in host.workflow_jobs]
        try:
            host.persist_queue_state_locked()
        except OSError as error:
            host.log_to_app(f"Chưa thể chuẩn hoá hàng đợi đã lưu: {error}", "error")
    if not complete:
        # Jobs of a legacy file that could not be read are unknown: never prune videos they may use.
        return
    removed = host.prune_orphaned_local_videos(referenced_paths)
    if removed:
        host.log_to_app(f"Đã dọn {removed} video cache mồ côi quá hạn.")
    try:
        removed_downloads = host.prune_download_cache(referenced_paths)
    except OSError as error:
        removed_downloads = 0
        host.log_to_app(f"Chưa dọn được thư mục tải tạm: {error}", "error")
    if removed_downloads:
        host.log_to_app(f"Đã dọn {removed_downloads} video tải tạm không còn dùng.")


def queue_snapshot():
    # Copy under the lock, then serialize outside it so polling file checks
    # never block the queue worker's progress updates.
    with host.queue_state_lock:
        jobs = [{**job, "result": dict(job.get("result") or {})} for job in host.workflow_jobs]
    return [host.serialize_job(job) for job in jobs]


#: The most jobs one page of the queue may hold.
MAX_PAGE_SIZE = 500


def queue_paging(arguments):
    """(offset, limit) asked for by a request; limit None means the whole queue. Raises ValueError."""
    def whole(name, default, minimum, maximum):
        raw = arguments.get(name)
        if raw is None:
            return default
        if not (raw.isascii() and raw.isdigit()) or not minimum <= int(raw) <= maximum:
            raise ValueError(f"{name} phải là số nguyên từ {minimum} đến {maximum}.")
        return int(raw)

    return whole("offset", 0, 0, 10 ** 9), whole("limit", None, 1, MAX_PAGE_SIZE)


def queue_filter(arguments):
    """The search and filters asked for by a request (q, status, source). Raises ValueError."""
    return queue_filters.parse(arguments, {"local", *host.DOWNLOAD_SOURCE_TYPES})


def queue_page(offset=0, limit=None, wanted=None):
    """One page of the jobs that match wanted (every job without it), with what the controls need
    to know about the whole queue: total and counts never depend on the filter; matched does."""
    # Copy under the lock, then serialize outside it so file checks never block the queue worker.
    with host.queue_state_lock:
        jobs = host.workflow_jobs
        counts, source_counts = {}, {}
        for job in jobs:
            counts[job["status"]] = counts.get(job["status"], 0) + 1
            source = job.get("source_type", "douyin")
            source_counts[source] = source_counts.get(source, 0) + 1
        queued_sources = sorted({job.get("source_type", "douyin") for job in jobs if job["status"] == "queued"})
        total = len(jobs)
        # Positions in the whole queue, so a job keeps its number whatever the filter and page.
        if wanted is not None and wanted.active:
            positions = [index for index, job in enumerate(jobs) if wanted.matches(job)]
        else:
            positions = range(total)
        chosen = positions[offset:] if limit is None else positions[offset:offset + limit]
        page = [(index + 1, {**jobs[index], "result": dict(jobs[index].get("result") or {})}) for index in chosen]
    return {"jobs": [{**host.serialize_job(job), "position": position} for position, job in page], "total": total,
            "matched": len(positions), "offset": offset, "limit": limit, "counts": counts,
            "source_counts": source_counts, "queued_sources": queued_sources}


def enqueue_workflow(
    video_url,
    ocr_lang,
    project_name=None,
    *,
    crop_coords=None,
    video_resolution=None,
    preview_id="",
    use_saved_crop=True,
    autostart=False,
    channel_preset_id=None,
):
    ocr_lang = host.validate_ocr_lang(ocr_lang)
    if project_name is not None and not isinstance(project_name, str):
        raise ValueError("Tên bộ file không hợp lệ.")
    if channel_preset_id is None:
        pinned_preset_id = channel_presets.get_active_preset_id(host.CONFIG_DIR)
    else:
        if not isinstance(channel_preset_id, str):
            raise ValueError("channel_preset_id phải là chuỗi.")
        pinned_preset_id = channel_preset_id.strip()
        if pinned_preset_id:
            channel_presets.get_preset(host.CONFIG_DIR, pinned_preset_id)
    preview = host.get_video_preview(preview_id) if preview_id else None
    if preview_id and not preview:
        raise ValueError("Preview đã hết hạn. Hãy tạo lại preview video.")
    if preview:
        source_url = preview["source_url"]
        if video_url != source_url:
            raise ValueError("Preview không khớp với video đã chọn.")
        source_type = preview.get("source_type", "douyin")
    else:
        request = host.detect_video_source(video_url)
        source_url = request.url
        source_type = request.site
    normalized_crop = host.validate_crop_coords(crop_coords)
    normalized_resolution = host.validate_video_resolution(video_resolution)
    job = {
        "id": uuid.uuid4().hex,
        "source_url": source_url,
        "video_id": preview.get("video_id", "") if preview else "",
        "video_title": preview.get("video_title", "") if preview else "",
        "source_video": preview.get("source_video", "") if preview else "",
        "project_name": project_name or "",
        "ocr_lang": ocr_lang,
        "crop_coords": normalized_crop,
        "video_resolution": (
            {"width": normalized_resolution[0], "height": normalized_resolution[1]}
            if normalized_resolution else None
        ),
        "preview_id": preview_id,
        "use_saved_crop": bool(use_saved_crop),
        "source_type": source_type,
        "managed_source": bool(preview and preview.get("managed_source")),
        "status": "queued",
        "step": "resolve",
        "error": "",
        "error_code": "",
        "result": {},
        "result_ready": False,
        "needs_edge_login": False,
        "resume_step": "download",
        "channel_preset_id": pinned_preset_id,
        "channel_preset_pinned": True,
        "pipeline": None,
        "created_at": int(time.time()),
        "started_at": None,
        "finished_at": None,
    }
    with host.queue_state_lock:
        if len(host.workflow_jobs) >= host.MAX_IN_MEMORY_JOBS:
            raise RuntimeError(
                f"Hàng đợi đã đạt giới hạn {host.MAX_IN_MEMORY_JOBS} job. Hãy dọn job đã hoàn tất trước."
            )
        candidate_jobs = copy.deepcopy(host.workflow_jobs)
        candidate_jobs.append(job)
        host.commit_queue_jobs_locked(candidate_jobs)
    if autostart:
        host.start_workflow_queue()
    return host.serialize_job(job)


def queue_workflow(video_url, ocr_lang, project_name=None):
    host.enqueue_workflow(video_url, ocr_lang, project_name, autostart=False)
    return host.start_workflow_queue()


def remove_queued_job(job_id):
    removed = None
    with host.queue_state_lock:
        candidate_jobs = copy.deepcopy(host.workflow_jobs)
        for index, job in enumerate(candidate_jobs):
            if job["id"] != job_id:
                continue
            if job["status"] == "running" or job_id in {host.current_job_id, host.prefetch_job_id} or host.editor_uses_job(job_id):
                raise RuntimeError("Không thể xoá job đang chạy trong VietSub/Auto Edit; hãy huỷ job trước.")
            removed = candidate_jobs.pop(index)
            host.commit_queue_jobs_locked(candidate_jobs)
            break
    if removed:
        host.remove_managed_source_if_unused(removed.get("source_video"))
        return host.serialize_job(removed)
    raise ValueError("Không tìm thấy video trong hàng đợi.")


def clear_finished_jobs():
    removed_sources = []
    with host.queue_state_lock:
        removable = {"success"}
        if any(job["status"] in removable and host.editor_uses_job(job["id"]) for job in host.workflow_jobs):
            raise RuntimeError("Có dự án đang dùng trong Auto Edit; chờ hoặc huỷ trước khi dọn lịch sử.")
        candidate_jobs = copy.deepcopy(host.workflow_jobs)
        removed_sources = [
            job.get("source_video") for job in candidate_jobs
            if job["status"] in removable and job.get("managed_source")
        ]
        candidate_jobs = [job for job in candidate_jobs if job["status"] not in removable]
        host.commit_queue_jobs_locked(candidate_jobs)
    for source_path in removed_sources:
        host.remove_managed_source_if_unused(source_path)


def retry_queue_job(job_id):
    with host.queue_state_lock:
        if host.editor_uses_job(job_id):
            raise RuntimeError("Dự án đang dùng trong Auto Edit; hãy chờ hoặc huỷ tác vụ editor.")
        candidate_jobs = copy.deepcopy(host.workflow_jobs)
        job = next((item for item in candidate_jobs if item["id"] == job_id), None)
        if not job:
            raise ValueError("Không tìm thấy video trong hàng đợi.")
        if job["status"] not in {"error", "cancelled"}:
            raise RuntimeError("Chỉ có thể chạy lại job bị lỗi hoặc đã huỷ.")

        resume_step = host.get_job_retry_step(job)
        source_video = job.get("source_video") or ""
        if resume_step == "download" and source_video and not os.path.isfile(source_video):
            if job.get("source_type") == "local":
                raise FileNotFoundError(
                    "Video trên máy không còn ở vị trí cũ. Hãy chọn lại file MP4 hoặc MKV."
                )
            # A Douyin preview cache may have been cleaned externally; retry by downloading it again.
            job["source_video"] = ""
            job["preview_id"] = ""

        job.update({
            "status": "queued",
            "step": resume_step if resume_step != "download" else "resolve",
            "error": "",
            "error_code": "",
            "result_ready": False,
            "needs_edge_login": False,
            "resume_step": resume_step,
            "started_at": None,
            "finished_at": None,
        })
        host.commit_queue_jobs_locked(candidate_jobs)
        return host.serialize_job(job)


def update_current_job_metadata(**values):
    if not host.current_job_id:
        return
    with host.queue_state_lock:
        candidate_jobs = copy.deepcopy(host.workflow_jobs)
        for job in candidate_jobs:
            if job["id"] == host.current_job_id:
                job.update(values)
                host.commit_queue_jobs_locked(candidate_jobs)
                break
