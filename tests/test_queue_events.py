"""Queue paging and the /api/events stream that replaces polling."""
import json
import unittest
from unittest.mock import patch

try:
    from . import _isolation  # python -m unittest tests.test_queue_events
except ImportError:
    import _isolation  # noqa: F401  (python -m unittest discover -s tests)

import app
from vietsub.core.events import ChangeSignal
from vietsub.services.workflow import events as workflow_events


def job(index, status="queued", **extra):
    return {"id": f"job-{index}", "source_url": f"https://www.douyin.com/video/{index}", "video_id": str(index),
            "video_title": f"Video {index}", "source_video": "", "project_name": f"Dự án {index}", "ocr_lang": "ch",
            "crop_coords": None, "video_resolution": None, "preview_id": "", "use_saved_crop": True,
            "source_type": "douyin", "managed_source": False, "status": status, "step": "resolve", "error": "",
            "result": {}, "needs_edge_login": False, "resume_step": "download", "created_at": index,
            "started_at": None, "finished_at": None, **extra}


def parse(chunk):
    """(event name, payload) of one server-sent event; a comment line has no event name."""
    lines = chunk.strip().split("\n")
    if lines[0].startswith(":"):
        return None, lines[0]
    return lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))


class QueuePagingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        jobs = [job(index, "success" if index % 3 == 0 else "queued") for index in range(1, 8)]
        jobs[1]["source_type"] = "youtube"
        self.enterContext(patch.object(app, "workflow_jobs", jobs))
        self.enterContext(patch.object(app, "queue_revision", 41))
        self.client = app.app.test_client()

    def test_a_page_carries_its_jobs_and_what_the_controls_need_about_the_whole_queue(self):
        page = self.client.get("/api/queue?offset=2&limit=3").get_json()
        self.assertEqual([item["id"] for item in page["jobs"]], ["job-3", "job-4", "job-5"])
        self.assertEqual((page["total"], page["offset"], page["limit"], page["revision"]), (7, 2, 3, 41))
        self.assertEqual(page["counts"], {"queued": 5, "success": 2})
        self.assertEqual(page["queued_sources"], ["douyin", "youtube"])
        last = self.client.get("/api/queue?offset=6&limit=3").get_json()
        self.assertEqual([item["id"] for item in last["jobs"]], ["job-7"])
        self.assertEqual(self.client.get("/api/queue?offset=50&limit=3").get_json()["jobs"], [])

    def test_without_paging_the_whole_queue_is_returned_as_before(self):
        everything = self.client.get("/api/queue").get_json()
        self.assertEqual(len(everything["jobs"]), 7)
        self.assertEqual((everything["total"], everything["offset"], everything["limit"]), (7, 0, None))
        unchanged = self.client.get("/api/queue?revision=41&offset=0&limit=3").get_json()
        self.assertIsNone(unchanged["jobs"], "a client that is up to date gets no job list")
        self.assertEqual((unchanged["total"], unchanged["counts"]["queued"]), (7, 5))

    def test_malformed_paging_is_rejected(self):
        for query in ("offset=-1", "limit=0", "limit=501", "limit=abc", "offset=1.5", "limit=١٠"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(f"/api/queue?{query}").status_code, 400)


class EventStreamTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.enterContext(patch.object(app, "workflow_jobs", [job(1)]))
        self.enterContext(patch.object(app, "queue_revision", 7))
        self.enterContext(patch.object(app, "current_job_id", ""))
        self.enterContext(patch.object(app, "queue_persistence_enabled", False))
        # Earlier tests may have shut the app down or left a workflow lock held.
        self.enterContext(patch.object(app, "EVENTS", ChangeSignal()))
        self.enterContext(patch.object(app, "shutdown_event", app.Event()))
        self.enterContext(patch.object(app, "workflow_lock", app.Lock()))
        app.reset_progress("job-1")
        self.addCleanup(app.update_progress, status="cancelled")

    def stream(self, **options):
        return workflow_events.event_stream(settle=0, **options)

    def test_hello_then_progress_then_only_what_changed(self):
        app.log_to_app("dòng một", durable=False)
        events = self.stream(queue_revision=7)
        self.assertEqual(parse(next(events)), ("hello", {"revision": 7, "running": False, "current_job_id": ""}))
        name, progress = parse(next(events))
        self.assertEqual((name, progress["status"], progress["job_id"]), ("progress", "running", "job-1"))
        self.assertEqual(progress["logs"], ["[*] dòng một"])
        self.assertEqual(set(progress["progress"]), {"step_fraction", "percent", "eta_seconds"})
        app.log_to_app("dòng hai", durable=False)
        name, progress = parse(next(events))
        self.assertEqual((name, progress["logs"]), ("progress", ["[*] dòng hai"]), "earlier lines are not sent again")
        with app.queue_state_lock:
            app.replace_queue_jobs_locked([job(1), job(2)])
        self.assertEqual(parse(next(events)), ("queue", {"revision": 8, "running": False, "current_job_id": ""}))
        events.close()

    def test_a_client_that_is_behind_gets_the_queue_event_and_the_missed_log_lines(self):
        for line in ("một", "hai", "ba"):
            app.log_to_app(line, durable=False)
        events = self.stream(after_log_index=2, queue_revision=3)
        self.assertEqual(parse(next(events))[0], "hello")
        self.assertEqual(parse(next(events)), ("queue", {"revision": 7, "running": False, "current_job_id": ""}))
        self.assertEqual(parse(next(events))[1]["logs"], ["[*] ba"])
        events.close()

    def test_silence_is_broken_by_a_keep_alive_and_shutdown_ends_the_stream(self):
        events = self.stream(queue_revision=7, heartbeat=0.05)
        self.assertEqual([parse(next(events))[0] for _ in range(2)], ["hello", "progress"])
        self.assertEqual(parse(next(events)), (None, ": keep-alive"))
        app.shutdown_event.set()
        app.EVENTS.bump()
        self.assertEqual(parse(next(events)), ("bye", {}))
        self.assertRaises(StopIteration, next, events)

    def test_the_route_streams_events_and_checks_its_parameters(self):
        client = app.app.test_client()
        response = client.get("/api/events?after=0&revision=7", buffered=False)
        self.assertEqual((response.status_code, response.mimetype), (200, "text/event-stream"))
        self.assertEqual(response.headers["Cache-Control"], "no-cache")
        chunks = response.response
        self.assertEqual(parse(next(chunks).decode("utf-8"))[0], "hello")
        self.assertEqual(parse(next(chunks).decode("utf-8"))[0], "progress")
        response.close()
        for query in ("after=x", "revision=1.5", "after=-1"):
            self.assertEqual(client.get(f"/api/events?{query}").status_code, 400, query)
        with patch.dict(app.app.config, TESTING=False):
            self.assertEqual(client.get("/api/events").status_code, 403, "the stream needs the API token")


if __name__ == "__main__":
    unittest.main()
