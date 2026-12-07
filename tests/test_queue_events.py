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


class QueueFilterTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        jobs = [
            job(1, "queued", project_name="Tiên Hiệp tập 1"),
            job(2, "error", project_name="Đấu La Đại Lục", source_type="youtube"),
            job(3, "success", project_name="Tiên hiệp tập 2", source_type="local", video_id=""),
            job(4, "cancelled", project_name="", video_title="Kiếm Lai 12"),
            job(5, "success", project_name="Phàm Nhân Tu Tiên", source_type="youtube"),
        ]
        self.enterContext(patch.object(app, "workflow_jobs", jobs))
        self.enterContext(patch.object(app, "queue_revision", 9))
        self.client = app.app.test_client()

    def page(self, query):
        response = self.client.get(f"/api/queue?{query}")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        data = response.get_json()
        return [item["id"] for item in data["jobs"] or []], data

    def test_search_ignores_case_and_vietnamese_accents_and_needs_every_word(self):
        ids, data = self.page("q=tien%20hiep")
        self.assertEqual(ids, ["job-1", "job-3"], "Phàm Nhân Tu Tiên has 'tien' but not 'hiep'")
        self.assertEqual([item["position"] for item in data["jobs"]], [1, 3], "a job keeps its number in the whole queue")
        self.assertEqual((data["matched"], data["total"]), (2, 5))
        self.assertEqual(self.page("q=dau%20LA")[0], ["job-2"])
        self.assertEqual(self.page("q=ki%E1%BA%BEm%20lai")[0], ["job-4"], "the video title is searched when there is no name")
        self.assertEqual(self.page("q=douyin.com/video/2")[0], ["job-2"], "the link is searched")
        self.assertEqual(self.page("q=%20%20")[1]["matched"], 5, "blank search text is no filter")

    def test_status_and_type_filters_combine_with_search_and_paging(self):
        self.assertEqual(self.page("status=success&source=youtube")[0], ["job-5"])
        ids, data = self.page("status=success,error&offset=1&limit=1")
        self.assertEqual(ids, ["job-3"], "offset and limit apply to the matching jobs")
        self.assertEqual(data["matched"], 3)
        self.assertEqual(self.page("q=tien&source=local")[0], ["job-3"])
        self.assertEqual(data["counts"], {"queued": 1, "error": 1, "success": 2, "cancelled": 1}, "counts describe the whole queue")
        self.assertEqual(data["source_counts"], {"douyin": 2, "youtube": 2, "local": 1})

    def test_an_up_to_date_client_still_gets_the_filtered_totals(self):
        data = self.page("revision=9&status=success")[1]
        self.assertIsNone(data["jobs"])
        self.assertEqual((data["matched"], data["total"]), (2, 5))

    def test_unknown_filter_values_are_rejected(self):
        for query in ("status=done", "status=queued,bogus", "source=vimeo", "q=" + "x" * 201):
            with self.subTest(query=query[:24]):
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

    def test_idle_timeouts_do_not_recompute_queue_state_or_progress_snapshot(self):
        now = [0.0]

        class IdleSignal(ChangeSignal):
            def wait(self, seen, timeout):
                now[0] += 1.0
                return super().wait(seen, 0.0)

        idle_signal = IdleSignal()
        real_queue_state = workflow_events.queue_state
        real_snapshot = app.progress_snapshot
        with (
            patch.object(app, "EVENTS", idle_signal),
            patch.object(workflow_events, "queue_state", side_effect=real_queue_state) as q_spy,
            patch.object(app, "progress_snapshot", side_effect=real_snapshot) as p_spy,
        ):
            events = workflow_events.event_stream(
                queue_revision=7, heartbeat=5.0, settle=0, clock=lambda: now[0]
            )
            self.assertEqual(parse(next(events))[0], "hello")
            self.assertEqual(parse(next(events))[0], "progress")
            # Initial hello + initial dirty check: 2 queue_state calls, 1 progress_snapshot call.
            self.assertEqual((q_spy.call_count, p_spy.call_count), (2, 1))
            # Five 1s idle waits pass until keep-alive fires; neither snapshot helper should re-run.
            self.assertEqual(parse(next(events)), (None, ": keep-alive"))
            self.assertEqual((q_spy.call_count, p_spy.call_count), (2, 1))
            # Once a real change bumps signal.version, both helpers run once to emit the update.
            app.log_to_app("cập nhật mới", durable=False)
            name, payload = parse(next(events))
            self.assertEqual(name, "progress")
            self.assertEqual(payload["logs"], ["[*] cập nhật mới"])
            self.assertEqual((q_spy.call_count, p_spy.call_count), (3, 2))
            events.close()


if __name__ == "__main__":
    unittest.main()
