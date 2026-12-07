"""JobStore (SQLite WAL) and ResourceLocks: the durable, unified job model."""
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from vietsub.core import jobstore
from vietsub.core.resources import ResourceBusy, ResourceLocks


class JobStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-jobs-")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "jobs.sqlite3"
        self.now = 1000.0
        self.store = jobstore.JobStore(self.path, clock=lambda: self.now)
        # Closed through the guard below, so a leaked store lock fails the test instead of hanging it.
        self.addCleanup(self.call_from_another_thread, self.store.close)

    def test_jobs_survive_a_restart_and_keep_their_creation_time_and_order(self):
        self.store.save_job("editor", "a", "queued", {"tên": "Việt"})
        self.now = 1005.0
        self.store.save_job("editor", "b", "running", {"n": 2})
        self.store.save_job("editor", "a", "success", {"tên": "Việt", "output": "x.mp4"})
        self.store.close()
        reopened = jobstore.JobStore(self.path)
        self.addCleanup(reopened.close)
        first, second = reopened.list_jobs("editor")
        self.assertEqual((first.id, first.status, first.created_at, first.updated_at), ("a", "success", 1000.0, 1005.0))
        self.assertEqual(first.payload, {"tên": "Việt", "output": "x.mp4"})
        self.assertEqual((second.id, second.state), ("b", jobstore.ACTIVE))
        self.assertEqual([job.id for job in reopened.list_jobs("editor", newest_first=True, limit=1)], ["b"])
        self.assertEqual([job.id for job in reopened.list_jobs("editor", states=(jobstore.DONE,))], ["a"])
        self.assertEqual((reopened.count_jobs("editor"), reopened.count_jobs("upload")), (2, 0))
        connection = sqlite3.connect(self.path)
        self.addCleanup(connection.close)
        self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_kinds_are_separate_and_steps_follow_their_job(self):
        self.store.save_job("vietsub", "same-id", "running", {})
        self.store.save_job("upload", "same-id", "scheduled", {})
        self.store.record_step("vietsub", "same-id", "ocr", "running", percent=40, detail="12/30 s")
        self.store.record_step("vietsub", "same-id", "ocr", "success", percent=100)
        self.now = 1001.0
        self.store.record_step("vietsub", "same-id", "translate", "running", percent=10)
        steps = self.store.steps("vietsub", "same-id")
        self.assertEqual([(step.name, step.status, step.percent) for step in steps],
                         [("ocr", "success", 100.0), ("translate", "running", 10.0)])
        self.assertEqual(self.store.get_job("upload", "same-id").state, jobstore.PENDING)
        self.assertEqual(self.store.delete_jobs("vietsub", ["same-id", "missing"]), 1)
        self.assertEqual(self.store.steps("vietsub", "same-id"), [])
        self.assertIsNotNone(self.store.get_job("upload", "same-id"))

    def test_unknown_statuses_and_non_json_payloads_are_refused_without_writing(self):
        with self.assertRaises(ValueError):
            self.store.save_job("editor", "a", "exploded", {})
        with self.assertRaises(ValueError):
            self.store.save_job("editor", "a", "queued", {"x": float("nan")})
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.record_step("editor", "no-such-job", "render", "running")
        self.assertEqual(self.store.count_jobs("editor"), 0)
        self.assertEqual(jobstore.canonical_state("awaiting_user_submit"), jobstore.ACTIVE)
        self.assertEqual(jobstore.canonical_state("uncertain"), jobstore.FAILED)

    def test_replacing_a_kind_writes_only_the_difference_and_keeps_the_order_of_arrival(self):
        first = [("a", "queued", {"n": 1}, 50.0), ("b", "running", {"n": 2}, 10.0), ("c", "success", {"n": 3}, 30.0)]
        self.assertEqual(self.store.replace_jobs("vietsub", first), (3, 0, 0))
        self.store.save_job("upload", "a", "scheduled", {"other": "kind"})
        # "b" is gone, "c" changed, "d" is new; "a" is untouched and keeps its row.
        self.now = 2000.0
        second = [("a", "queued", {"n": 1}, 50.0), ("c", "error", {"n": 3, "error": "x"}, 30.0), ("d", "queued", {}, 5.0)]
        self.assertEqual(self.store.replace_jobs("vietsub", second), (1, 1, 1))
        jobs = self.store.list_jobs("vietsub", by_insertion=True)
        self.assertEqual([(job.id, job.status, job.payload) for job in jobs],
                         [("a", "queued", {"n": 1}), ("c", "error", {"n": 3, "error": "x"}), ("d", "queued", {})])
        self.assertEqual([job.updated_at for job in jobs], [1000.0, 2000.0, 2000.0], "an unchanged row is not rewritten")
        self.assertEqual([job.id for job in self.store.list_jobs("vietsub")], ["d", "c", "a"], "the default order is by creation time")
        self.assertEqual(self.store.replace_jobs("vietsub", second), (0, 0, 0))
        self.assertEqual(self.store.get_job("upload", "a").payload, {"other": "kind"}, "other kinds are left alone")
        self.assertEqual(self.store.replace_jobs("vietsub", []), (0, 0, 3))
        self.assertEqual(self.store.count_jobs("vietsub"), 0)

    def test_a_replacement_that_cannot_be_stored_changes_nothing(self):
        self.store.replace_jobs("vietsub", [("a", "queued", {"n": 1}, 1.0)])
        for bad in ([("b", "queued", {}, 2.0), ("c", "exploded", {}, 3.0)],
                    [("b", "queued", {"x": float("inf")}, 2.0)],
                    [("b", "queued", {}, 2.0), ("b", "queued", {}, 2.0)]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.store.replace_jobs("vietsub", bad)
            self.assertEqual([job.id for job in self.store.list_jobs("vietsub")], ["a"])
        self.store.save_job("vietsub", "after", "queued", {})           # the store is still usable

    def test_a_marker_is_stored_with_the_replacement_or_not_at_all(self):
        self.store.replace_jobs("vietsub", [("a", "queued", {}, 1.0)], meta={"vietsub.legacy": "digest-1"})
        self.assertEqual(self.store.get_meta("vietsub.legacy"), "digest-1")
        with self.assertRaises(ValueError):
            self.store.replace_jobs("vietsub", [("b", "exploded", {}, 1.0)], meta={"vietsub.legacy": "digest-2"})
        self.assertEqual(self.store.get_meta("vietsub.legacy"), "digest-1", "a failed replacement leaves no marker")
        self.assertEqual([job.id for job in self.store.list_jobs("vietsub")], ["a"])

    def test_merging_a_legacy_file_adds_unknown_jobs_and_never_moves_a_job_backwards(self):
        for job_id, status, payload in (
                ("waiting", "queued", {"v": "store"}),
                ("done", "success", {"v": "store", "finished_at": 200}),
                ("failed-then-fixed", "error", {"v": "store", "finished_at": 100}),
                ("only-in-store", "scheduled", {"v": "store"})):
            self.store.save_job("upload", job_id, status, payload, created_at=10.0)
        legacy = [
            ("waiting", "success", {"v": "file", "finished_at": 300}, 99.0),           # the older version finished it
            ("done", "queued", {"v": "file"}, 99.0),                                  # an out-of-date file
            ("failed-then-fixed", "success", {"v": "file", "finished_at": 150}, 99.0),  # finished later in the file
            ("new", "uncertain", {"v": "file"}, 50.0),
            ("new", "queued", {"v": "repeated id"}, 51.0),
        ]
        merged = jobstore.merge_legacy_jobs(self.store.list_jobs("upload", by_insertion=True), legacy)
        self.assertEqual([(job_id, status, payload["v"], created) for job_id, status, payload, created in merged], [
            ("waiting", "success", "file", 10.0),
            ("done", "success", "store", 10.0),
            ("failed-then-fixed", "success", "file", 10.0),
            ("only-in-store", "scheduled", "store", 10.0),
            ("new", "uncertain", "file", 50.0),
        ])
        older = [("done", "error", {"v": "file", "finished_at": 199}, 1.0), ("waiting", "running", {"v": "file"}, 1.0)]
        kept = jobstore.merge_legacy_jobs(self.store.list_jobs("upload", by_insertion=True), older)
        self.assertEqual([payload["v"] for _, _, payload, _ in kept], ["store"] * 4)

    def test_a_committed_write_is_flushed_to_disk(self):
        # synchronous=FULL: the upload queue's "about to publish" checkpoint must survive a power loss.
        self.assertEqual(self.store._db.execute("PRAGMA synchronous").fetchone()[0], 2)

    def test_after_a_restart_unfinished_jobs_become_interrupted(self):
        for job_id, status in (("done", "success"), ("run", "running"), ("wait", "queued"), ("stop", "cancelled")):
            self.store.save_job("editor", job_id, status, {})
        self.assertEqual(self.store.fail_unfinished("editor"), ["run", "wait"])
        self.assertEqual({job.id: job.status for job in self.store.list_jobs("editor")},
                         {"done": "success", "run": "interrupted", "wait": "interrupted", "stop": "cancelled"})
        with self.assertRaises(ValueError):
            self.store.fail_unfinished("editor", "running")

    def test_pruning_keeps_the_newest_finished_jobs_and_every_unfinished_one(self):
        for index, status in enumerate(("success", "queued", "error", "cancelled", "running", "success")):
            self.now = 1000.0 + index
            self.store.save_job("editor", f"job{index}", status, {})
        self.store.save_job("upload", "other-kind", "success", {})
        self.assertEqual(self.store.prune_finished("editor", 2), 2)
        self.assertEqual([job.id for job in self.store.list_jobs("editor")], ["job1", "job3", "job4", "job5"])
        self.assertEqual(self.store.prune_finished("editor", 2), 0)
        self.assertEqual(self.store.count_jobs("upload"), 1)
        for invalid in (-1, True):
            with self.subTest(keep=invalid), self.assertRaises(ValueError):
                self.store.prune_finished("editor", invalid)

    def test_meta_and_a_newer_schema(self):
        self.assertIsNone(self.store.get_meta("migrated_queue_json"))
        self.store.set_meta("migrated_queue_json", "1")
        self.store.set_meta("migrated_queue_json", "2")
        self.assertEqual(self.store.get_meta("migrated_queue_json"), "2")
        self.store.set_meta("schema_version", str(jobstore.SCHEMA_VERSION + 1))
        self.store.close()
        with self.assertRaisesRegex(RuntimeError, "newer version"):
            jobstore.JobStore(self.path)

    def call_from_another_thread(self, function):
        """Run ``function`` on a second thread; fails the test instead of hanging on a leaked lock."""
        outcome = []

        def run():
            try:
                outcome.append(function())
            except (sqlite3.Error, OSError, ValueError) as error:      # handed to the caller to inspect
                outcome.append(error)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive(), "the store lock was not released")
        return outcome[0]

    def test_a_write_that_cannot_start_releases_the_lock_and_the_store_stays_usable(self):
        store = jobstore.JobStore(self.path, busy_timeout=0.05)
        self.addCleanup(self.call_from_another_thread, store.close)
        other = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")              # another process holds the write lock
        with self.assertRaises(sqlite3.OperationalError):
            store.save_job("editor", "a", "queued", {})
        other.execute("COMMIT")
        self.assertIsNone(self.call_from_another_thread(lambda: store.save_job("editor", "a", "queued", {})))
        self.assertEqual(store.get_job("editor", "a").status, "queued")

    def test_a_closed_store_raises_instead_of_deadlocking_later_callers(self):
        self.store.close()
        error = self.call_from_another_thread(lambda: self.store.save_job("editor", "a", "queued", {}))
        self.assertIsInstance(error, sqlite3.ProgrammingError)
        self.assertIsNone(self.call_from_another_thread(self.store.close))

    def test_concurrent_writers_lose_nothing(self):
        def write(worker):
            for index in range(50):
                self.store.save_job("vietsub", f"{worker}-{index}", "queued", {"worker": worker})
        threads = [threading.Thread(target=write, args=(worker,)) for worker in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(self.store.count_jobs("vietsub"), 400)

    def test_pragma_failure_during_init_closes_connection(self):
        fake_db = MagicMock()
        fake_db.execute.side_effect = sqlite3.OperationalError("database is locked")
        with (
            patch.object(jobstore.sqlite3, "connect", return_value=fake_db),
            self.assertRaises(sqlite3.OperationalError),
        ):
            jobstore.JobStore(self.path.parent / "locked.sqlite3")
        fake_db.close.assert_called_once_with()

    def test_read_only_mode_uses_ro_uri_skips_schema_and_refuses_writes(self):
        spaced = self.path.parent / "dự án #1" / "jobs.sqlite3"
        writer = jobstore.JobStore(spaced, clock=lambda: self.now)
        writer.save_job("editor", "ro-1", "success", {"ok": True})
        writer.record_step("editor", "ro-1", "render", "success", percent=100.0)
        writer.set_meta("version_note", "v3")
        writer.close()

        with jobstore.JobStore(spaced, read_only=True) as reader:
            self.assertTrue(reader.read_only)
            self.assertEqual(reader.get_meta("version_note"), "v3")
            self.assertEqual(reader.count_jobs("editor"), 1)
            self.assertEqual(reader.get_job("editor", "ro-1").payload, {"ok": True})
            self.assertEqual([step.name for step in reader.steps("editor", "ro-1")], ["render"])
            with self.assertRaises(sqlite3.OperationalError):
                reader.save_job("editor", "ro-2", "queued", {})

        missing_dir = self.path.parent / "does-not-exist"
        with self.assertRaises(sqlite3.OperationalError):
            jobstore.JobStore(missing_dir / "jobs.sqlite3", read_only=True)
        self.assertFalse(missing_dir.exists(), "read_only must not create directories or files")


class ResourceLockTests(unittest.TestCase):
    def test_different_groups_run_together_and_the_same_group_waits(self):
        locks = ResourceLocks({"gpu": 1, "network": 2})
        with locks.hold(["gpu"]):
            with locks.hold(["network"]), locks.hold(["network"]):
                self.assertEqual(locks.in_use(), {"gpu": 1, "network": 2})
                with self.assertRaises(ResourceBusy), locks.hold(["network"], timeout=0):
                    self.fail("a third network slot must not exist")
            with self.assertRaises(ResourceBusy), locks.hold(["network", "gpu"], timeout=0):
                self.fail("the GPU is taken")
            self.assertEqual(locks.in_use(), {"gpu": 1, "network": 0}, "a failed request releases what it took")
        self.assertEqual(locks.in_use(), {"gpu": 0, "network": 0})

    def test_waiting_ends_on_release_or_on_cancel(self):
        locks = ResourceLocks({"gpu": 1})
        entered, release = threading.Event(), threading.Event()

        def worker():
            with locks.hold(["gpu"]):
                entered.set()
                release.wait(10)

        thread = threading.Thread(target=worker)
        thread.start()
        self.assertTrue(entered.wait(5))
        cancel = threading.Event()
        cancel.set()
        with self.assertRaisesRegex(ResourceBusy, "Cancelled"), locks.hold(["gpu"], cancel=cancel):
            self.fail("cancelled before the GPU was free")
        release.set()
        thread.join(5)
        with locks.hold(["gpu"], timeout=5):
            self.assertEqual(locks.in_use(), {"gpu": 1})

    def test_invalid_groups_and_capacities(self):
        with self.assertRaises(ValueError):
            ResourceLocks({"gpu": 0})
        with self.assertRaisesRegex(ValueError, "Unknown resource groups"), ResourceLocks().hold(["disk"]):
            self.fail("unknown group")


if __name__ == "__main__":
    unittest.main()
