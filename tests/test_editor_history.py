"""Durable Auto Edit task history: mirrored into the JobStore, never trusted for file paths."""
import inspect
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from vietsub.core import jobstore
from vietsub.editor.jobs import INTERRUPTED_ERROR, STORE_KIND, EditorJobs
from vietsub.services.workflow import queue as workflow_queue

PROJECT = "a" * 32
HISTORY_FIELDS = {"id", "job_id", "action", "status", "phase", "percent", "error", "warnings", "output_kind",
                  "encoder", "created_at", "started_at", "finished_at", "interrupted"}


class EditorHistoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-editor-history-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = jobstore.JobStore(self.root / "jobs.sqlite3")
        self.addCleanup(self.store.close)
        self.jobs = EditorJobs()
        self.addCleanup(self.jobs.shutdown)
        self.errors = []
        self.jobs.attach_store(self.store, on_error=self.errors.append)

    def run_task(self, execute, *, job_id=PROJECT, **options):
        """Submit a task; the returned event is set once it has reached a terminal state."""
        done = threading.Event()
        task = self.jobs.submit(job_id, "render", execute, after_terminal=lambda task, state: done.set(), **options)
        return task, done

    def blocking_task(self, **options):
        """A task that reports progress, then waits for ``release``."""
        started, release = threading.Event(), threading.Event()

        def execute(identifier, cancel, update):
            update(phase="render", percent=42.5, fps=float("inf"), encoder="libx264")
            started.set()
            release.wait(10)
            return {"output_path": str(self.root / "out.mp4"), "output_kind": "video"}

        task, done = self.run_task(execute, **options)
        self.assertTrue(started.wait(5))
        return task, done, release

    def test_a_task_is_mirrored_from_submit_to_its_terminal_state_without_private_fields(self):
        task, done, release = self.blocking_task(protected_paths=[str(self.root / "source.mp4")])
        record = self.store.get_job(STORE_KIND, task["id"])
        self.assertEqual((record.status, record.state), ("running", jobstore.ACTIVE))
        self.assertEqual((record.payload["phase"], record.payload["encoder"]), ("render", "libx264"),
                         "a new phase is stored, so an interrupted task says where it stopped")
        release.set()
        self.assertTrue(done.wait(5))
        record = self.store.get_job(STORE_KIND, task["id"])
        self.assertEqual(record.status, "success")
        self.assertEqual((record.payload["encoder"], record.payload["output_kind"], record.payload["job_id"]),
                         ("libx264", "video", PROJECT))
        self.assertIsNone(record.payload["fps"], "a non-finite number must not stop the history")
        self.assertEqual([key for key in record.payload if key.startswith("_")], [])
        self.assertEqual(record.created_at, task["created_at"])
        self.assertEqual(self.errors, [])

    def test_a_task_cancelled_while_queued_is_recorded_as_cancelled(self):
        first, first_done, release = self.blocking_task()
        second, _ = self.run_task(lambda identifier, cancel, update: {}, job_id="b" * 32)
        self.jobs.cancel(second["id"])
        self.assertEqual(self.store.get_job(STORE_KIND, second["id"]).status, "cancelled")
        release.set()
        self.assertTrue(first_done.wait(5))
        self.assertEqual(self.store.get_job(STORE_KIND, first["id"]).status, "success")

    def test_a_failing_store_is_reported_once_and_never_fails_the_task(self):
        class BrokenStore:
            def save_job(self, *args, **kwargs):
                raise sqlite3.OperationalError("database or disk is full")

        self.jobs.attach_store(BrokenStore(), on_error=self.errors.append)
        task, done = self.run_task(lambda identifier, cancel, update: {"output_kind": "audio"})
        self.assertTrue(done.wait(5))
        self.assertEqual(self.jobs.snapshot(task["id"])["status"], "success")
        self.assertEqual([type(error) for error in self.errors], [sqlite3.OperationalError])
        self.assertIsNone(self.jobs.store)
        self.assertEqual(self.jobs.history(), {"available": False, "total": 0, "tasks": []})

    def test_a_store_closed_at_shutdown_is_not_reported_as_an_error(self):
        started = threading.Event()

        def execute(identifier, cancel, update):
            started.set()
            cancel.wait(10)
            return {}

        task, done = self.run_task(execute)
        self.assertTrue(started.wait(5))
        self.store.close()
        self.jobs.shutdown()
        self.assertTrue(done.wait(5))
        self.assertEqual(self.jobs.snapshot(task["id"])["status"], "cancelled")
        self.assertEqual(self.errors, [])
        self.assertIsNone(self.jobs.store)

    def seed(self, identifier, status, **extra):
        payload = {"id": identifier, "job_id": PROJECT, "action": "render", "status": status,
                   "output_path": "C:/Windows/win.ini", **extra}
        self.store.save_job(STORE_KIND, identifier, status, payload, created_at=extra.get("created_at"))

    def test_recovery_marks_unfinished_tasks_of_an_earlier_run_as_interrupted_in_the_store_only(self):
        for identifier, status in (("1" * 32, "queued"), ("2" * 32, "running"), ("3" * 32, "success")):
            self.seed(identifier, status)
        self.assertEqual(self.jobs.recover_store(), ["1" * 32, "2" * 32])
        for identifier in ("1" * 32, "2" * 32):
            record = self.store.get_job(STORE_KIND, identifier)
            payload = record.payload
            self.assertEqual((record.status, payload["status"], payload["phase"], payload["error"], payload["interrupted"]),
                             ("error", "error", "interrupted", INTERRUPTED_ERROR, True))
        self.assertEqual(self.store.get_job(STORE_KIND, "3" * 32).status, "success")
        self.assertEqual(self.jobs.recover_store(), [], "a second pass finds nothing left to mark")
        # Nothing is loaded back: the project view and the output endpoint keep using the manifest.
        self.assertIsNone(self.jobs.for_project(PROJECT))
        with self.assertRaises(KeyError):
            self.jobs.snapshot("3" * 32)

    def test_recovery_leaves_a_task_that_is_running_now_alone(self):
        task, done, release = self.blocking_task()
        self.assertEqual(self.jobs.recover_store(), [])
        self.assertEqual(self.store.get_job(STORE_KIND, task["id"]).status, "running")
        release.set()
        self.assertTrue(done.wait(5))

    def test_history_is_newest_first_paginated_and_never_exposes_stored_paths(self):
        for index in range(5):
            self.seed(f"{index}" * 32, "success", phase="done", percent=100, output_kind="video", encoder="h264_nvenc",
                      assets={"edited_video": "C:/secret.mp4"}, warnings=["cảnh báo", 7], error=123,
                      created_at=1000.0 + index)
        page = self.jobs.history(limit=2, offset=1)
        self.assertEqual((page["available"], page["total"]), (True, 5))
        self.assertEqual([entry["id"][0] for entry in page["tasks"]], ["3", "2"])
        entry = page["tasks"][0]
        self.assertEqual(set(entry), HISTORY_FIELDS)
        self.assertNotIn("C:/", repr(page))
        self.assertEqual((entry["warnings"], entry["error"], entry["encoder"], entry["interrupted"], entry["created_at"]),
                         (["cảnh báo"], "", "h264_nvenc", False, 1003.0))

    def test_history_reports_live_progress_of_a_running_task(self):
        task, done, release = self.blocking_task()
        entry = self.jobs.history()["tasks"][0]
        self.assertEqual((entry["id"], entry["status"], entry["phase"], entry["percent"]),
                         (task["id"], "running", "render", 42.5))
        self.assertNotIn("out.mp4", repr(entry))
        release.set()
        self.assertTrue(done.wait(5))
        self.assertEqual(self.jobs.history()["tasks"][0]["status"], "success")


class HostHistoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-host-history-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.enterContext(patch.object(app, "CONFIG_DIR", str(self.root)))
        self.log = self.enterContext(patch.object(app, "log_to_app"))
        self.addCleanup(app.close_job_store)       # runs before the directory is removed
        self.client = app.app.test_client()

    def test_the_store_is_opened_recovered_served_and_closed(self):
        self.assertIsNone(app.JOB_STORE)
        seeded = jobstore.JobStore(self.root / "jobs.sqlite3")
        seeded.save_job("editor", "9" * 32, "running", {"id": "9" * 32, "job_id": PROJECT, "action": "render",
                                                       "status": "running", "output_path": "C:/Windows/win.ini"})
        seeded.close()
        self.assertEqual(self.client.get("/api/editor/history").get_json(), {"available": False, "total": 0, "tasks": []})
        app.initialize_editor_history()
        self.assertIs(app.editor_api.jobs.store, app.JOB_STORE)
        self.log.assert_called_once()
        self.assertIn("1 tác vụ", self.log.call_args.args[0])
        response = self.client.get("/api/editor/history", query_string={"limit": "10"})
        page = response.get_json()
        self.assertEqual((response.status_code, page["available"], page["total"]), (200, True, 1))
        self.assertEqual((page["tasks"][0]["status"], page["tasks"][0]["interrupted"]), ("error", True))
        self.assertNotIn("win.ini", response.get_data(as_text=True))
        self.assertEqual(self.client.get(f"/api/editor/jobs/{'9' * 32}").status_code, 404,
                         "the history is not loaded into the live task list")
        store = app.JOB_STORE
        app.initialize_editor_history()
        self.assertIs(app.JOB_STORE, store, "opening twice keeps the first store")
        app.close_job_store()
        self.assertIsNone(app.JOB_STORE)
        self.assertIsNone(app.editor_api.jobs.store)
        (self.root / "jobs.sqlite3").unlink()        # fails on Windows if a handle were still open

    def test_history_rejects_malformed_paging(self):
        for query in ({"limit": "0"}, {"limit": "201"}, {"limit": "abc"}, {"offset": "-1"}, {"limit": "١٠"}):
            with self.subTest(query=query):
                self.assertEqual(self.client.get("/api/editor/history", query_string=query).status_code, 400)

    def test_an_unopenable_store_is_logged_and_the_app_keeps_working(self):
        (self.root / "jobs.sqlite3").mkdir()          # a directory where the database should be
        app.initialize_editor_history()
        self.assertIsNone(app.JOB_STORE)
        self.assertIn("Không mở được kho lịch sử", self.log.call_args.args[0])
        self.assertFalse(self.client.get("/api/editor/history").get_json()["available"])

    def test_the_entry_points_attach_the_history_and_shutdown_closes_the_store(self):
        for entry in (app.run_web_server, app.run_browser_app, app.run_desktop_app):
            self.assertIn("initialize_editor_history()", inspect.getsource(entry), entry.__name__)
        self.assertIn("close_job_store()", inspect.getsource(app.request_app_shutdown))
        # Tests use the uploader under a temporary config folder; loading it must not open
        # the host's store there. The VietSub queue does open it: that is where it is saved.
        self.assertNotIn("open_job_store", inspect.getsource(app.initialize_uploader_state))
        self.assertNotIn("initialize_editor_history", inspect.getsource(app.initialize_uploader_state))
        self.assertIn("open_job_store()", inspect.getsource(workflow_queue._open_queue_store))

    def test_the_history_attaches_to_a_store_the_queue_already_opened(self):
        store = app.open_job_store()
        self.assertIsNone(app.editor_api.jobs.store)
        app.initialize_editor_history()
        self.assertIs(app.editor_api.jobs.store, store)
        self.assertIs(app.open_job_store(), store)


if __name__ == "__main__":
    unittest.main()
