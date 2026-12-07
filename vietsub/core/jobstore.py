"""Durable Job -> Step store on SQLite (WAL): one model for every kind of job in the app.

A job belongs to a ``kind`` ("vietsub", "editor", "upload"), has a status and an opaque
JSON payload owned by that kind. Steps record what a job did (download, ocr, render...).
Statuses keep each kind's own vocabulary; ``canonical_state`` maps them onto one small
state machine so generic code (lists, events, restart recovery) needs no per-kind rules.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self, cast

SCHEMA_VERSION = 1
PENDING, ACTIVE, DONE, FAILED, CANCELLED = "pending", "active", "done", "failed", "cancelled"
_STATES = {
    "queued": PENDING, "scheduled": PENDING, "waiting": PENDING,
    "running": ACTIVE, "awaiting_user_submit": ACTIVE,
    "success": DONE,
    "error": FAILED, "needs_verification": FAILED, "uncertain": FAILED, "interrupted": FAILED,
    "cancelled": CANCELLED,
}
TERMINAL_STATES = frozenset({DONE, FAILED, CANCELLED})
_SELECT_JOBS = "SELECT id, kind, status, payload, created_at, updated_at FROM jobs WHERE kind = ?"
#: One job handed to replace_jobs / import_jobs: (id, status, payload, creation time or None for "now").
JobInput = tuple[str, str, dict[str, Any], float | None]


def canonical_state(status: str) -> str:
    """Map a kind-specific status onto pending / active / done / failed / cancelled."""
    try:
        return _STATES[status]
    except KeyError:
        raise ValueError(f"Unknown job status: {status!r}") from None


@dataclass(frozen=True)
class JobRecord:
    id: str
    kind: str
    status: str
    payload: dict[str, Any]
    created_at: float
    updated_at: float

    @property
    def state(self) -> str:
        return canonical_state(self.status)


@dataclass(frozen=True)
class StepRecord:
    job_id: str
    name: str
    status: str
    percent: float
    detail: str
    updated_at: float


class _Transaction:
    """BEGIN IMMEDIATE ... COMMIT under the store lock; rolls back on any error."""

    def __init__(self, db: sqlite3.Connection, lock: threading.RLock) -> None:
        self._db = db
        self._lock = lock
        self._owner = False

    def __enter__(self) -> None:
        self._lock.acquire()
        try:
            self._owner = not self._db.in_transaction
            if self._owner:
                self._db.execute("BEGIN IMMEDIATE")
        except BaseException:
            # __exit__ does not run when __enter__ raises (closed connection, or the
            # database stayed locked by another process), so release the lock here.
            self._lock.release()
            raise

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        try:
            if not self._owner:
                return
            if exc_type is not None:
                self._rollback_quietly()
                return
            try:
                self._db.execute("COMMIT")
            except BaseException:
                # A failed COMMIT can leave the transaction open; the next call must start clean.
                self._rollback_quietly()
                raise
        finally:
            self._lock.release()

    def _rollback_quietly(self) -> None:
        try:
            self._db.execute("ROLLBACK")
        except sqlite3.Error:
            # SQLite already rolled back, or the connection is closed. The error that
            # brought us here is the one the caller needs to see.
            pass


class JobStore:
    """Thread-safe store; every public method is one committed transaction."""

    def __init__(self, path: str | os.PathLike[str], *, clock: Callable[[], float] = time.time,
                 busy_timeout: float = 10.0, read_only: bool = False) -> None:
        """``busy_timeout`` is how long a write waits for another process that holds the database."""
        self.path = Path(path)
        self.read_only = bool(read_only)
        if not self.read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._lock = threading.RLock()
        if self.read_only:
            uri = f"{self.path.resolve().as_uri()}?mode=ro"
            self._db = sqlite3.connect(uri, uri=True, check_same_thread=False, isolation_level=None,
                                       timeout=busy_timeout)
        else:
            self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=busy_timeout)
        try:
            if not self.read_only:
                self._db.execute("PRAGMA journal_mode=WAL")
                # FULL: a committed write is on disk. The upload queue records "about to publish" before
                # the irreversible click, and that record must survive a power loss.
                self._db.execute("PRAGMA synchronous=FULL")
            self._db.execute("PRAGMA foreign_keys=ON")
            if not self.read_only:
                self._create_schema()
        except BaseException:
            self._db.close()      # a store that failed to open must not keep the file locked
            raise

    def _create_schema(self) -> None:
        with self._transaction():
            self._db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS jobs (id TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, "
                "payload TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY (kind, id))")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS steps (kind TEXT NOT NULL, job_id TEXT NOT NULL, name TEXT NOT NULL, "
                "status TEXT NOT NULL, percent REAL NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '', "
                "updated_at REAL NOT NULL, PRIMARY KEY (kind, job_id, name), "
                "FOREIGN KEY (kind, job_id) REFERENCES jobs (kind, id) ON DELETE CASCADE)")
            self._db.execute("CREATE INDEX IF NOT EXISTS jobs_kind_created ON jobs (kind, created_at)")
            stored = self._db.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            if stored is None:
                self._db.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
            elif int(stored[0]) > SCHEMA_VERSION:
                raise RuntimeError(f"{self.path.name} was written by a newer version (schema {stored[0]}).")

    def _transaction(self) -> _Transaction:
        return _Transaction(self._db, self._lock)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    # -- meta -----------------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return None if row is None else str(row[0])

    def set_meta(self, key: str, value: str) -> None:
        with self._transaction():
            self._db.execute("INSERT INTO meta (key, value) VALUES (?, ?) "
                             "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, value))

    # -- jobs -----------------------------------------------------------------
    def save_job(self, kind: str, job_id: str, status: str, payload: dict[str, Any], *,
                 created_at: float | None = None) -> None:
        """Insert or update one job; its creation time is kept on update."""
        canonical_state(status)
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        now = self._clock()
        with self._transaction():
            self._db.execute(
                "INSERT INTO jobs (id, kind, status, payload, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (kind, id) DO UPDATE SET status = excluded.status, payload = excluded.payload, "
                "updated_at = excluded.updated_at",
                (job_id, kind, status, encoded, now if created_at is None else created_at, now))

    @staticmethod
    def _encoded(jobs: Iterable[JobInput]) -> list[tuple[str, str, str, float | None]]:
        """Check and serialize jobs before any of them is written."""
        seen: set[str] = set()
        encoded: list[tuple[str, str, str, float | None]] = []
        for job_id, status, payload, created_at in jobs:
            canonical_state(status)
            if job_id in seen:
                raise ValueError(f"Duplicate job id: {job_id!r}")
            seen.add(job_id)
            encoded.append((job_id, status, json.dumps(payload, ensure_ascii=False, allow_nan=False), created_at))
        return encoded

    def replace_jobs(self, kind: str, jobs: Iterable[JobInput], *,
                     meta: Mapping[str, str] | None = None) -> tuple[int, int, int]:
        """Make the jobs of ``kind`` exactly ``jobs`` in one transaction: (added, changed, deleted).

        A job whose status and payload are unchanged is not rewritten, and a job keeps its row,
        so ``list_jobs(by_insertion=True)`` returns the jobs in the order they first arrived.
        ``meta`` values are stored in the same transaction: a marker that says "this file
        was imported" then exists exactly when its jobs do.
        """
        wanted = self._encoded(jobs)
        now = self._clock()
        added = changed = 0
        with self._transaction():
            stored: dict[str, tuple[str, str]] = {
                row[0]: (row[1], row[2])
                for row in self._db.execute("SELECT id, status, payload FROM jobs WHERE kind = ?", (kind,))}
            for job_id, status, payload, created_at in wanted:
                current = stored.pop(job_id, None)
                if current is None:
                    self._db.execute(
                        "INSERT INTO jobs (id, kind, status, payload, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (job_id, kind, status, payload, now if created_at is None else created_at, now))
                    added += 1
                elif current != (status, payload):
                    self._db.execute("UPDATE jobs SET status = ?, payload = ?, updated_at = ? WHERE kind = ? AND id = ?",
                                     (status, payload, now, kind, job_id))
                    changed += 1
            for job_id in stored:
                self._db.execute("DELETE FROM jobs WHERE kind = ? AND id = ?", (kind, job_id))
            for key, value in (meta or {}).items():
                self._db.execute("INSERT INTO meta (key, value) VALUES (?, ?) "
                                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, value))
        return added, changed, len(stored)

    def get_job(self, kind: str, job_id: str) -> JobRecord | None:
        with self._lock:
            row = self._db.execute(_SELECT_JOBS + " AND id = ?", (kind, job_id)).fetchone()
        return None if row is None else _job(row)

    def list_jobs(self, kind: str, *, states: Iterable[str] | None = None, limit: int | None = None,
                  offset: int = 0, newest_first: bool = False, by_insertion: bool = False) -> list[JobRecord]:
        """Jobs of a kind by creation time, or with ``by_insertion`` in the order they were first stored."""
        direction = "DESC" if newest_first else "ASC"
        order = f" ORDER BY rowid {direction}" if by_insertion else f" ORDER BY created_at {direction}, rowid {direction}"
        with self._lock:
            rows = self._db.execute(_SELECT_JOBS + order, (kind,)).fetchall()
        records = [_job(row) for row in rows]
        if states is not None:
            wanted = frozenset(states)
            records = [record for record in records if record.state in wanted]
        return records[offset:None if limit is None else offset + limit]

    def count_jobs(self, kind: str) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM jobs WHERE kind = ?", (kind,)).fetchone()[0])

    def delete_jobs(self, kind: str, job_ids: Iterable[str]) -> int:
        with self._transaction():
            return sum(self._db.execute("DELETE FROM jobs WHERE kind = ? AND id = ?", (kind, job_id)).rowcount
                       for job_id in job_ids)

    def prune_finished(self, kind: str, keep: int) -> int:
        """Delete the oldest finished jobs of a kind beyond the newest ``keep``.

        Unfinished jobs are never deleted, whatever their age.
        """
        if isinstance(keep, bool) or keep < 0:
            raise ValueError("keep must be a non-negative integer")
        finished = [record.id for record in self.list_jobs(kind, newest_first=True)
                    if record.state in TERMINAL_STATES]
        return self.delete_jobs(kind, finished[keep:])

    def fail_unfinished(self, kind: str, status: str = "interrupted") -> list[str]:
        """After a restart nothing is running: give every unfinished job of a kind a terminal status."""
        if canonical_state(status) not in TERMINAL_STATES:
            raise ValueError("fail_unfinished needs a terminal status")
        unfinished = [record.id for record in self.list_jobs(kind, states=(ACTIVE, PENDING))]
        now = self._clock()
        with self._transaction():
            for job_id in unfinished:
                self._db.execute("UPDATE jobs SET status = ?, updated_at = ? WHERE kind = ? AND id = ?",
                                 (status, now, kind, job_id))
        return unfinished

    # -- steps ----------------------------------------------------------------
    def record_step(self, kind: str, job_id: str, name: str, status: str, *, percent: float = 0.0,
                    detail: str = "") -> None:
        canonical_state(status)
        with self._transaction():
            self._db.execute(
                "INSERT INTO steps (kind, job_id, name, status, percent, detail, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (kind, job_id, name) DO UPDATE SET status = excluded.status, "
                "percent = excluded.percent, detail = excluded.detail, updated_at = excluded.updated_at",
                (kind, job_id, name, status, float(percent), detail, self._clock()))

    def steps(self, kind: str, job_id: str) -> list[StepRecord]:
        with self._lock:
            rows = self._db.execute(
                "SELECT job_id, name, status, percent, detail, updated_at FROM steps "
                "WHERE kind = ? AND job_id = ? ORDER BY updated_at, rowid", (kind, job_id)).fetchall()
        return [StepRecord(*row) for row in rows]


def json_safe(value: Any) -> Any:
    """A copy of ``value`` that always serializes as strict JSON.

    Non-finite numbers become None, keys become strings, tuples and sets become lists and
    any other object becomes its string form, so one odd value never blocks saving a job.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in cast("dict[Any, Any]", value).items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [json_safe(item) for item in cast("Iterable[Any]", value)]
    return str(value)


def _finished_at(payload: Mapping[str, Any]) -> float:
    value = payload.get("finished_at")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def merge_legacy_jobs(stored: Iterable[JobRecord], legacy: Iterable[JobInput]) -> list[JobInput]:
    """What a kind should hold after importing a file written by a version that kept its jobs in JSON.

    A job the store does not know is added after the stored ones. For a job both sides
    know, the stored record stays unless the file's record is further along: finished
    while the stored one is not, or finished later (``finished_at`` of the payload). That
    way a job completed by the older version is never run again, and an out-of-date
    file never moves a finished job back.
    """
    merged: list[JobInput] = []
    position: dict[str, int] = {}
    known: dict[str, JobRecord] = {}
    for record in stored:
        position[record.id] = len(merged)
        known[record.id] = record
        merged.append((record.id, record.status, record.payload, record.created_at))
    for job_id, status, payload, created_at in legacy:
        current = known.get(job_id)
        if current is None:
            if job_id not in position:              # a repeated id inside the file: the first one counts
                position[job_id] = len(merged)
                merged.append((job_id, status, payload, created_at))
            continue
        finished = canonical_state(status) in TERMINAL_STATES
        if finished and (current.state not in TERMINAL_STATES or _finished_at(payload) > _finished_at(current.payload)):
            merged[position[job_id]] = (job_id, status, payload, current.created_at)
    return merged


def _job(row: tuple[Any, ...]) -> JobRecord:
    return JobRecord(row[0], row[1], row[2], json.loads(row[3]), row[4], row[5])
