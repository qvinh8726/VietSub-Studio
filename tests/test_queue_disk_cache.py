"""Queue snapshots reuse the on-disk size of finished jobs while their files look unchanged."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from vietsub.core.cache import TtlCache


class QueueDiskCacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-disk-cache-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.now = 1000.0
        self.enterContext(patch.object(app, "DISK_USAGE_CACHE", TtlCache(30.0, clock=lambda: self.now)))
        self.measured = []
        real = app.job_disk_bytes

        def counting(job, keep_srt=True):
            self.measured.append((job["id"], keep_srt))
            return real(job, keep_srt)

        self.enterContext(patch.object(app, "job_disk_bytes", side_effect=counting))
        self.video = self.root / "clip.mp4"
        self.video.write_bytes(b"v" * 4000)
        self.srt = self.root / "clip.vi.srt"
        self.srt.write_bytes(b"s" * 100)

    def job(self, status="success"):
        return {"id": "a" * 32, "status": status, "finished_at": 5.0, "source_video": str(self.video),
                "result": {"video": str(self.video), "translated_srt": str(self.srt), "project_dir": str(self.root)}}

    def sizes(self, status="success"):
        serialized = app.serialize_job(self.job(status))
        return serialized["disk_bytes"], serialized["disk_bytes_with_srt"]

    def test_a_finished_job_is_measured_once_and_keeps_both_numbers(self):
        self.assertEqual(self.sizes(), (4000, 4100))
        self.assertEqual(self.sizes(), (4000, 4100))
        self.assertEqual(self.sizes("error"), (4000, 4100))        # another status is another entry
        self.assertEqual(self.measured, [("a" * 32, True), ("a" * 32, False)] * 2)

    def test_a_file_that_changes_in_place_is_measured_again(self):
        self.sizes()
        self.video.write_bytes(b"v" * 9000)
        self.assertEqual(self.sizes(), (9000, 9100))

    def test_a_deleted_file_and_a_new_leftover_in_the_folder_are_seen_at_once(self):
        self.sizes()
        (self.root / "clip.mp4.0123.part").write_bytes(b"p" * 50)      # a crashed download's leftover
        self.assertEqual(self.sizes(), (4050, 4150))
        self.video.unlink()
        self.assertEqual(self.sizes(), (50, 150))

    def test_a_running_job_is_never_cached(self):
        for _ in range(3):
            self.assertEqual(self.sizes("running"), (4000, 4100))
        self.assertEqual(len(self.measured), 6)
        self.assertEqual(len(app.DISK_USAGE_CACHE), 0)

    def test_the_entry_expires_and_deleting_through_the_app_clears_the_cache(self):
        self.sizes()
        self.now += 29
        self.sizes()
        self.assertEqual(len(self.measured), 2)
        self.now += 2
        self.sizes()
        self.assertEqual(len(self.measured), 4)
        app.DISK_USAGE_CACHE.clear()
        self.sizes()
        self.assertEqual(len(self.measured), 6)

    def test_a_job_without_files_or_with_missing_files_measures_zero(self):
        for job in ({"id": "b" * 32, "status": "error"}, {"id": "c" * 32, "status": "success", "result": {}},
                    {"id": "d" * 32, "status": "cancelled", "result": {"video": str(self.root / "missing.mp4")}}):
            with self.subTest(job=job["id"][0]):
                self.assertEqual(app.job_disk_sizes(job), (0, 0))


if __name__ == "__main__":
    unittest.main()
