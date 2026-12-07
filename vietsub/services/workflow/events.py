"""Server-sent events for the VietSub workspace: queue changes and the live progress of the running job."""
import json
import time

from vietsub.core.context import HOST as host

#: Seconds of silence after which a comment line keeps the connection open.
HEARTBEAT_SECONDS = 15.0
#: A burst of changes (OCR prints many lines a second) is sent as one event per this many seconds.
SETTLE_SECONDS = 0.2


def sse(event, data):
    """One server-sent event with a JSON payload."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


def queue_state():
    with host.queue_state_lock:
        return {"revision": host.queue_revision, "running": host.workflow_lock.locked(),
                "current_job_id": host.current_job_id}


def _progress_mark(snapshot):
    """What makes two progress snapshots differ for a client that already has the earlier log lines."""
    download = snapshot.get("download") or {}
    progress = snapshot.get("progress") or {}
    return (snapshot["status"], snapshot["step"], snapshot["next_log_index"], snapshot["error"], snapshot["job_id"],
            snapshot["result_ready"], download.get("active"), download.get("phase"), download.get("percent"),
            download.get("downloaded"), download.get("notice"), progress.get("percent"), progress.get("eta_seconds"))


def event_stream(after_log_index=0, queue_revision=-1, *, heartbeat=HEARTBEAT_SECONDS, settle=SETTLE_SECONDS,
                 clock=time.monotonic, sleep=time.sleep):
    """Yield server-sent events for one client until the app shuts down or the client goes away.

    ``hello`` comes first, then ``queue`` whenever the queue revision moves and ``progress``
    whenever the running job's state or log grows. The client names the last log line and
    queue revision it has, so a reconnect continues where the previous stream stopped.
    """
    signal = host.EVENTS
    state = queue_state()
    yield sse("hello", state)
    seen_version = signal.version
    last_revision = queue_revision
    last_mark = None
    last_sent = clock()
    dirty = True
    while True:
        if host.shutdown_event.is_set() or signal.closed:
            yield sse("bye", {})
            return
        sent = False
        if dirty:
            seen_version = signal.version
            dirty = False
            state = queue_state()
            if state["revision"] != last_revision:
                last_revision = state["revision"]
                yield sse("queue", state)
                sent = True
            snapshot = host.progress_snapshot(after_log_index)
            mark = _progress_mark(snapshot)
            if mark != last_mark:
                last_mark = mark
                after_log_index = snapshot["next_log_index"]
                yield sse("progress", snapshot)
                sent = True
        now = clock()
        if sent:
            last_sent = now
        elif now - last_sent >= heartbeat:
            last_sent = now
            yield ": keep-alive\n\n"
        current = signal.wait(seen_version, min(1.0, max(0.05, heartbeat - (now - last_sent))))
        if current != seen_version:
            dirty = True
            seen_version = current
            if settle > 0:
                sleep(settle)       # let a burst of changes arrive, then send them as one event
