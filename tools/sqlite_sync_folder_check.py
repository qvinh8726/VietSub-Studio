"""Stress the job database inside a folder that a sync client watches (OneDrive, Dropbox...).

    python tools/sqlite_sync_folder_check.py              a scratch folder inside this checkout
    python tools/sqlite_sync_folder_check.py --dir PATH   a scratch folder of your choice (must not exist)

Running from source keeps jobs.sqlite3 next to app.py, which may be a synced folder. The
script uses the database the way the app does, all at once: a long-lived store written by
several threads (the VietSub queue and the Auto Edit history), a second process that opens,
writes and closes it over and over (the Publish Hub queue) and a third that reads. It then
checks that no call failed, that nothing was lost and that SQLite finds the file intact,
also after the sync client had time to react. The scratch folder is removed afterwards.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vietsub.core.jobstore import JobStore  # needs the repository root on sys.path

THREADS, WRITES_PER_THREAD, UPLOADER_CYCLES, READS = 4, 300, 150, 300


def role_uploader(database):
    """Open, replace the upload jobs, close: every cycle creates and removes the -wal and -shm files."""
    for cycle in range(UPLOADER_CYCLES):
        with JobStore(database) as store:
            store.replace_jobs("upload", [(f"upload-{index}", "queued", {"cycle": cycle}, 1.0) for index in range(20)])


def role_reader(database):
    for _ in range(READS):
        with JobStore(database) as store:
            store.list_jobs("vietsub", limit=50)
            store.count_jobs("upload")
        time.sleep(0.005)


def host_writes(store, thread, latencies, errors):
    for index in range(WRITES_PER_THREAD):
        started = time.perf_counter()
        try:
            store.save_job("vietsub", f"job-{thread}-{index}", "queued", {"n": index, "tên": "Việt"})
            store.record_step("vietsub", f"job-{thread}-{index}", "ocr", "running", percent=index % 100)
        except (sqlite3.Error, OSError) as error:
            errors.append(f"{type(error).__name__}: {error}")
        latencies.append(time.perf_counter() - started)


def integrity(database):
    connection = sqlite3.connect(database)
    try:
        verdict = connection.execute("PRAGMA integrity_check").fetchone()[0]
        counts = dict(connection.execute("SELECT kind, COUNT(*) FROM jobs GROUP BY kind").fetchall())
    finally:
        connection.close()
    return verdict, counts


def sync_roots():
    return [Path(value).resolve() for name, value in os.environ.items()
            if name.lower() in {"onedrive", "onedriveconsumer", "onedrivecommercial"} and value]


def run(folder, settle):
    database = folder / "jobs.sqlite3"
    latencies, errors = [], []
    started = time.perf_counter()
    with JobStore(database) as store:
        children = [subprocess.Popen([sys.executable, __file__, "--role", role, "--database", str(database)],
                                     stderr=subprocess.PIPE, text=True) for role in ("uploader", "reader")]
        threads = [threading.Thread(target=host_writes, args=(store, thread, latencies, errors))
                   for thread in range(THREADS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for child in children:
            _, stderr = child.communicate(timeout=600)
            if child.returncode:
                errors.append(f"child exit {child.returncode}: {stderr.strip().splitlines()[-1] if stderr.strip() else ''}")
    elapsed = time.perf_counter() - started
    first = integrity(database)
    time.sleep(settle)                                   # the sync client uploads the closed files now
    second = integrity(database)
    with JobStore(database) as store:
        readable = store.count_jobs("vietsub")
    ordered = sorted(latencies)
    expected = {"vietsub": THREADS * WRITES_PER_THREAD, "upload": 20}
    return {
        "errors": errors, "elapsed_seconds": round(elapsed, 2),
        "host_transactions": len(latencies) * 2, "uploader_open_write_close_cycles": UPLOADER_CYCLES,
        "latency_ms": {"median": round(ordered[len(ordered) // 2] * 1000, 2),
                       "p99": round(ordered[int(len(ordered) * 0.99)] * 1000, 2), "max": round(ordered[-1] * 1000, 2)},
        "integrity_check": [first[0], second[0]], "rows": second[1], "rows_expected": expected,
        "passed": not errors and first[0] == second[0] == "ok" and first[1] == second[1] == expected
        and readable == expected["vietsub"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", type=Path, default=ROOT / f".sqlite-sync-check-{os.getpid()}")
    parser.add_argument("--settle", type=float, default=8.0, help="seconds to wait before the second integrity check")
    parser.add_argument("--role", choices=("uploader", "reader"), help=argparse.SUPPRESS)
    parser.add_argument("--database", type=Path, help=argparse.SUPPRESS)
    arguments = parser.parse_args(argv)
    if arguments.role:
        {"uploader": role_uploader, "reader": role_reader}[arguments.role](arguments.database)
        return 0
    folder = arguments.dir.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    try:
        report = run(folder, arguments.settle)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    tasklist = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "tasklist.exe"
    client = subprocess.run([str(tasklist), "/FI", "IMAGENAME eq OneDrive.exe"], capture_output=True, text=True,
                            check=False).stdout if os.name == "nt" else ""
    report = {"inside_a_onedrive_folder": any(folder.is_relative_to(root) for root in sync_roots()),
              "onedrive_running": "OneDrive.exe" in client, "scratch_folder_removed": not folder.exists(), **report}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if report["passed"] and report["scratch_folder_removed"] else 1


if __name__ == "__main__":
    sys.exit(main())
