"""The VietSub job queue lives in jobs.sqlite3; a v2.1 workflow_queue.json is imported once and kept."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# The sandbox must be in place before app.py computes its module-level paths.
try:
    from . import _isolation  # python -m unittest tests.test_queue_store
except ImportError:
    import _isolation  # noqa: F401  (python -m unittest discover -s tests)

import app
from vietsub.core import jobstore
from vietsub.services.workflow import queue as workflow_queue

KIND = workflow_queue.QUEUE_KIND


def legacy_job(job_id, **overrides):
    job = {
        "id": job_id, "source_url": f"https://www.douyin.com/video/{job_id}", "video_id": job_id,
        "video_title": f"Video {job_id}", "source_video": "", "project_name": f"Dự án {job_id}", "ocr_lang": "ch",
        "crop_coords": None, "video_resolution": None, "preview_id": "", "use_saved_crop": True,
        "source_type": "douyin", "managed_source": False, "status": "queued", "step": "resolve", "error": "",
        "result": {}, "needs_edge_login": False, "resume_step": "download", "created_at": 1, "started_at": None,
        "finished_at": None,
    }
    job.update(overrides)
    return job


class QueueStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-queue-store-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.legacy = self.root / "workflow_queue.json"
        for name, value in (("CONFIG_DIR", str(self.root)), ("QUEUE_PATH", str(self.legacy)),
                            ("LOCAL_VIDEO_DIR", str(self.root / "local_videos")), ("queue_state_initialized", False),
                            ("queue_persistence_enabled", False), ("workflow_jobs", []), ("JOB_STORE", None)):
            self.enterContext(patch.object(app, name, value))
        self.log = self.enterContext(patch.object(app, "log_to_app"))
        self.addCleanup(app.close_job_store)        # runs before the directory is removed

    def write_legacy(self, *jobs):
        app.write_queue_file(str(self.legacy), list(jobs))
        return self.legacy.read_bytes()

    def restart(self):
        """What the next launch does with the same config folder."""
        app.close_job_store()
        app.workflow_jobs[:] = []
        app.queue_state_initialized = False
        app.queue_persistence_enabled = False
        app.initialize_queue_state()

    def stored(self):
        with jobstore.JobStore(self.root / "jobs.sqlite3") as store:
            return store.list_jobs(KIND, by_insertion=True)

    def logged(self):
        return " | ".join(str(call.args[0]) for call in self.log.call_args_list)

    def test_the_first_start_imports_the_legacy_file_and_keeps_it_as_a_backup(self):
        original = self.write_legacy(legacy_job("a"), legacy_job("b", status="error", error="lỗi cũ"),
                                     legacy_job("c", status="running", step="ocr"))
        app.initialize_queue_state()
        self.assertEqual([(job["id"], job["status"]) for job in app.workflow_jobs],
                         [("a", "queued"), ("b", "error"), ("c", "error")])
        self.assertIn("App đã đóng", app.workflow_jobs[2]["error"])
        records = self.stored()
        self.assertEqual([(record.id, record.status) for record in records], [("a", "queued"), ("b", "error"), ("c", "error")])
        self.assertEqual(records[1].payload["project_name"], "Dự án b")
        self.assertFalse(self.legacy.exists(), "the file is not read again")
        self.assertEqual((self.root / "workflow_queue.json.migrated").read_bytes(), original, "nothing is lost")
        self.assertIn("3 job", self.logged())
        self.assertTrue(app.queue_persistence_enabled)

    def test_changes_go_to_the_store_and_the_next_start_restores_them_in_order(self):
        self.write_legacy(legacy_job("a"))
        app.initialize_queue_state()
        added = app.enqueue_workflow("https://www.douyin.com/video/456", "ch", "Việt hoá")
        app.enqueue_workflow("https://www.douyin.com/video/789", "ja")
        app.remove_queued_job("a")
        self.assertFalse(self.legacy.exists(), "the JSON file is never written again")
        self.restart()
        self.assertEqual([job["source_url"] for job in app.workflow_jobs],
                         ["https://www.douyin.com/video/456", "https://www.douyin.com/video/789"])
        self.assertEqual((app.workflow_jobs[0]["id"], app.workflow_jobs[0]["project_name"]), (added["id"], "Việt hoá"))
        self.assertEqual([record.status for record in self.stored()], ["queued", "queued"])

    def test_a_job_that_was_running_when_the_app_closed_can_be_retried_after_the_restart(self):
        app.initialize_queue_state()
        job = app.enqueue_workflow("https://www.douyin.com/video/123", "ch")
        with app.queue_state_lock:
            candidate = [dict(app.workflow_jobs[0], status="running", step="translate", started_at=5)]
            app.commit_queue_jobs_locked(candidate)
        self.assertEqual(self.stored()[0].status, "running")
        self.restart()
        self.assertEqual((app.workflow_jobs[0]["id"], app.workflow_jobs[0]["status"], app.workflow_jobs[0]["step"]),
                         (job["id"], "error", "translate"))
        self.assertEqual(self.stored()[0].status, "error", "the corrected state is saved, not only shown")

    def test_a_legacy_file_that_cannot_be_read_now_is_left_alone_and_imported_at_a_later_start(self):
        original = self.write_legacy(legacy_job("a"), legacy_job("b"))
        locked = PermissionError(13, "The process cannot access the file")
        with patch.object(app, "read_text_file", side_effect=locked, create=True), patch.object(app.time, "sleep"):
            app.initialize_queue_state()
            app.enqueue_workflow("https://www.douyin.com/video/789", "ch")
        self.assertEqual(self.legacy.read_bytes(), original)
        self.assertEqual(list(self.root.glob("*.corrupt-*")) + list(self.root.glob("*.migrated*")), [])
        self.assertEqual(len(self.stored()), 1, "the new job is saved even though the old file is locked")
        self.assertIn("lần mở app sau", self.logged())
        self.restart()
        self.assertEqual(sorted(job["id"] for job in app.workflow_jobs if job["id"] in {"a", "b"}), ["a", "b"])
        self.assertEqual(len(app.workflow_jobs), 3)
        self.assertFalse(self.legacy.exists())

    def test_a_corrupt_legacy_file_is_quarantined_and_the_stored_jobs_still_load(self):
        app.initialize_queue_state()
        app.enqueue_workflow("https://www.douyin.com/video/123", "ch")
        self.legacy.write_text("{broken", encoding="utf-8")
        self.restart()
        self.assertEqual(len(app.workflow_jobs), 1)
        self.assertEqual(len(list(self.root.glob("workflow_queue.json.corrupt-*"))), 1)
        self.assertEqual(list(self.root.glob("*.migrated*")), [])

    def test_a_file_written_by_an_older_version_later_is_merged_without_moving_jobs_backwards(self):
        self.write_legacy(legacy_job("a"), legacy_job("b", status="success", step="done", finished_at=50,
                                                      result_ready=False))
        app.initialize_queue_state()
        # The user went back to v2.1 for a while: it finished "a", knew nothing newer about "b" and added "c".
        newer = self.write_legacy(legacy_job("a", status="cancelled", finished_at=90), legacy_job("b"),
                                  legacy_job("c", created_at=70))
        self.restart()
        self.assertEqual([(job["id"], job["status"]) for job in app.workflow_jobs],
                         [("a", "cancelled"), ("b", "success"), ("c", "queued")])
        backups = sorted(path.name for path in self.root.glob("workflow_queue.json.migrated*"))
        self.assertEqual(len(backups), 2, "the second backup does not replace the first")
        self.assertIn(newer, [(self.root / name).read_bytes() for name in backups])

    def test_a_file_that_was_already_imported_is_not_imported_again(self):
        original = self.write_legacy(legacy_job("a"), legacy_job("b"))
        app.initialize_queue_state()
        app.remove_queued_job("a")
        self.legacy.write_bytes(original)       # as if renaming the file had failed after the import
        self.restart()
        self.assertEqual([job["id"] for job in app.workflow_jobs], ["b"], "a deleted job does not come back")
        self.assertFalse(self.legacy.exists())

    def test_without_a_usable_store_the_queue_works_in_memory_and_the_legacy_file_is_untouched(self):
        original = self.write_legacy(legacy_job("a"))
        (self.root / "jobs.sqlite3").mkdir()          # a directory where the database should be
        app.initialize_queue_state()
        self.assertFalse(app.queue_persistence_enabled)
        self.assertEqual(app.workflow_jobs, [])
        app.enqueue_workflow("https://www.douyin.com/video/123", "ch")
        self.assertEqual(len(app.workflow_jobs), 1)
        self.assertEqual(self.legacy.read_bytes(), original)
        self.assertIn("jobs.sqlite3", self.logged())

    def test_a_write_the_store_refuses_is_a_persistence_error_and_the_queue_rolls_back(self):
        app.initialize_queue_state()
        app.enqueue_workflow("https://www.douyin.com/video/123", "ch")
        full = sqlite3.OperationalError("database or disk is full")
        with (patch.object(app.JOB_STORE, "replace_jobs", side_effect=full),
              self.assertRaises(app.QueuePersistenceError) as raised):
            app.enqueue_workflow("https://www.douyin.com/video/456", "ch")
        self.assertIsInstance(raised.exception, OSError)
        self.assertIn("disk is full", str(raised.exception))
        self.assertEqual(len(app.workflow_jobs), 1)
        self.assertEqual(len(self.stored()), 1)

    def test_a_value_json_cannot_hold_does_not_block_saving_and_a_closed_store_reopens(self):
        app.initialize_queue_state()
        app.enqueue_workflow("https://www.douyin.com/video/123", "ch")
        app.close_job_store()                       # the desktop window failed and the app falls back to the browser
        with app.queue_state_lock:
            candidate = [dict(app.workflow_jobs[0], result={"ratio": float("nan"), "size": 12})]
            app.commit_queue_jobs_locked(candidate)
        self.assertEqual(self.stored()[0].payload["result"], {"ratio": None, "size": 12})

    def test_the_legacy_writer_and_reader_still_round_trip_for_import_and_export(self):
        self.write_legacy(legacy_job("a"), legacy_job("b", status="error"))
        self.assertEqual(json.loads(self.legacy.read_text(encoding="utf-8"))["version"], app.QUEUE_SCHEMA_VERSION)
        self.assertEqual([job["id"] for job in app.load_queue_file(str(self.legacy))], ["a", "b"])


if __name__ == "__main__":
    unittest.main()
