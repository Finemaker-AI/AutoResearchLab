"""Local SQLite queue for cooperating workers. All timestamps are Unix seconds."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
import sqlite3
import time
import uuid

from .research_admission import validate_research_admission


class LostLease(RuntimeError):
    """The worker no longer owns an unexpired attempt."""


class ControllerStopped(RuntimeError):
    """This controller session was asked to stop before claiming more work."""


@dataclass(frozen=True)
class Lease:
    job_id: str
    attempt: int
    owner: str
    spec: dict
    checkpoint: dict | None
    claimed_monotonic: float = field(default_factory=time.monotonic)
    controller_id: str | None = None


_APP_ID = 0x41524C51  # ARLQ
_SCHEMA = (
    """CREATE TABLE jobs (
        job_id TEXT PRIMARY KEY, spec TEXT NOT NULL, max_attempts INTEGER NOT NULL,
        status TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 0, ready_at REAL NOT NULL,
        checkpoint TEXT, result TEXT)""",
    """CREATE TABLE attempts (
        job_id TEXT NOT NULL REFERENCES jobs, attempt INTEGER NOT NULL, owner TEXT NOT NULL,
        status TEXT NOT NULL, started_at REAL NOT NULL, expires_at REAL NOT NULL,
        ended_at REAL, reason TEXT, PRIMARY KEY (job_id, attempt))""",
    """CREATE TABLE events (
        id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs, kind TEXT NOT NULL,
        attempt INTEGER NOT NULL, at REAL NOT NULL, owner TEXT, detail TEXT NOT NULL)""",
    "CREATE INDEX ready_jobs ON jobs(status, ready_at)",
    "CREATE INDEX attempt_expiry ON attempts(status, expires_at)",
    "CREATE INDEX job_events ON events(job_id, id)",
)

# Version 2 adds control state without rewriting jobs, attempts or checkpoints.
_CONTROL_SCHEMA = (
    """CREATE TABLE controllers (
        controller_id TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at REAL NOT NULL,
        stop_requested INTEGER NOT NULL DEFAULT 0, job_id TEXT UNIQUE REFERENCES jobs)""",
    """CREATE TABLE control_events (
        id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL,
        controller_id TEXT, owner TEXT)""",
    "CREATE INDEX admission_changes ON control_events(id) WHERE kind IN ('pause','resume')",
)


def _job_id(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise ValueError("job_id must be a 1–128 character identifier")


def _text(value: str, name: str, limit: int) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError(f"{name} must be nonempty printable text (max {limit} characters)")


def _object(value: dict) -> str:
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    try:
        encoded = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
        if len(encoded) > 1024 * 1024 or json.loads(encoded) != value:
            raise ValueError("object must round-trip as JSON and fit in 1 MiB")
    except (TypeError, RecursionError) as exc:
        raise ValueError("invalid JSON object") from exc
    return encoded


def _duration(seconds: float) -> None:
    if type(seconds) not in (int, float) or not 0 < seconds <= 86400 or not math.isfinite(seconds):
        raise ValueError("lease_seconds must be positive and at most one day")


def _event(db, job_id, kind, attempt, now, owner=None, **detail):
    db.execute("INSERT INTO events(job_id,kind,attempt,at,owner,detail) VALUES (?,?,?,?,?,?)",
               (job_id, kind, attempt, now, owner, json.dumps(detail, allow_nan=False)))


class Queue:
    """A persistent job queue. Each method opens and closes its own connection."""

    def __init__(self, db_path, *, require_research_schema=False):
        if type(require_research_schema) is not bool:
            raise ValueError("require_research_schema must be boolean")
        self.require_research_schema = require_research_schema
        if str(db_path) in ("", ":memory:"):
            raise ValueError("provide a filesystem path for the queue")
        self.path = Path(db_path).absolute()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction(initialize=True):
            pass

    @contextmanager
    def _transaction(self, *, initialize=False):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            app = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if initialize and app == 0 and version == 0 and self.path.stat().st_size == 0:
                for statement in _SCHEMA:
                    db.execute(statement)
                db.execute(f"PRAGMA application_id={_APP_ID}")
                app, version = _APP_ID, 1
            if initialize and app == _APP_ID and version == 1:
                # Upgrade under the same write lock. Older clients must fail closed
                # rather than claim jobs from a paused queue.
                live = db.execute("""SELECT 1 FROM attempts WHERE status='running'
                                     AND expires_at>? LIMIT 1""", (time.time(),)).fetchone()
                if live:
                    raise ValueError("wait for active v1 workers to finish before upgrading the queue")
                for statement in _CONTROL_SCHEMA:
                    db.execute(statement)
                db.execute("PRAGMA user_version=2")
                version = 2
            if app != _APP_ID or version != 2:
                raise ValueError("file is not an AutoResearchLab queue with schema version 2")
            # A lock waiter must compare expiry with the time it actually acquires ownership.
            yield db, time.time()
            db.commit()
        finally:
            db.close()  # Closing an uncommitted transaction rolls it back.

    def enqueue(self, job_id: str, spec: dict, max_attempts: int) -> None:
        _job_id(job_id)
        encoded = _object(spec)
        validate_research_admission(spec, required=self.require_research_schema)
        if type(max_attempts) is not int or not 1 <= max_attempts <= 1000:
            raise ValueError("max_attempts must be an integer from 1 to 1000")
        with self._transaction() as (db, now):
            existing = db.execute("SELECT spec,max_attempts FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if existing is not None:
                if tuple(existing) != (encoded, max_attempts):
                    raise ValueError("job_id already exists with a different spec or attempt budget")
                return
            db.execute("INSERT INTO jobs(job_id,spec,max_attempts,status,ready_at) VALUES(?,?,?,'queued',?)",
                       (job_id, encoded, max_attempts, now))
            _event(db, job_id, "enqueued", 0, now)

    @staticmethod
    def _end_attempt(db, now, row, kind, reason):
        job_id, attempt, owner = row["job_id"], row["attempt"], row["owner"]
        db.execute("UPDATE controllers SET job_id=NULL WHERE job_id=?", (job_id,))
        db.execute("UPDATE attempts SET status=?,ended_at=?,reason=? WHERE job_id=? AND attempt=?",
                   (kind, now, reason, job_id, attempt))
        retry = attempt < row["max_attempts"]
        db.execute("UPDATE jobs SET status=?,ready_at=? WHERE job_id=?",
                   ("queued" if retry else "failed", now, job_id))
        _event(db, job_id, "attempt_failed" if kind == "failed" else kind,
               attempt, now, owner, reason=reason)
        _event(db, job_id, "requeued" if retry else "failed", attempt, now, owner, reason=reason)

    def _reap(self, db, now, job_id=None):
        self._expire_controllers(db, now)
        query = """SELECT a.job_id,a.attempt,a.owner,j.max_attempts FROM attempts a JOIN jobs j
                   ON j.job_id=a.job_id AND j.attempt=a.attempt
                   WHERE a.status='running' AND a.expires_at<=?"""
        args = [now]
        if job_id is not None:
            query += " AND a.job_id=?"
            args.append(job_id)
        for row in db.execute(query, args).fetchall():
            self._end_attempt(db, now, row, "expired", "lease expired")

    @staticmethod
    def _control_event(db, now, kind, controller_id=None, owner=None):
        db.execute("INSERT INTO control_events(at,kind,controller_id,owner) VALUES(?,?,?,?)",
                   (now, kind, controller_id, owner))

    @staticmethod
    def _paused(db):
        last = db.execute("""SELECT kind FROM control_events WHERE kind IN ('pause','resume')
                             ORDER BY id DESC LIMIT 1""").fetchone()
        return last is not None and last["kind"] == "pause"

    def _expire_controllers(self, db, now):
        for row in db.execute("SELECT * FROM controllers WHERE expires_at<=?", (now,)).fetchall():
            self._control_event(db, now, "expired", row["controller_id"], row["owner"])
            db.execute("DELETE FROM controllers WHERE controller_id=?", (row["controller_id"],))

    @staticmethod
    def _controller(db, now, controller_id, owner):
        row = db.execute("""SELECT job_id,expires_at,stop_requested FROM controllers
                            WHERE controller_id=? AND owner=? AND expires_at>?""",
                         (controller_id, owner, now)).fetchone()
        if row is None:
            raise LostLease("controller session expired or closed")
        return row

    def start_controller(self, owner: str, lease_seconds: float) -> str:
        _text(owner, "owner", 128)
        _duration(lease_seconds)
        session = uuid.uuid4().hex
        with self._transaction() as (db, now):
            self._expire_controllers(db, now)
            db.execute("INSERT INTO controllers(controller_id,owner,expires_at) VALUES(?,?,?)",
                       (session, owner, now + lease_seconds))
            self._control_event(db, now, "started", session, owner)
        return session

    def end_controller(self, controller_id: str) -> None:
        with self._transaction() as (db, now):
            self._expire_controllers(db, now)
            row = db.execute("SELECT owner FROM controllers WHERE controller_id=?", (controller_id,)).fetchone()
            if row is not None:
                db.execute("DELETE FROM controllers WHERE controller_id=?", (controller_id,))
                self._control_event(db, now, "stopped", controller_id, row["owner"])

    def control(self, action: str) -> int:
        """Pause/resume admissions durably, or request stop for current sessions only."""
        if action not in ("pause", "resume", "stop"):
            raise ValueError("unknown queue control")
        with self._transaction() as (db, now):
            self._expire_controllers(db, now)
            if action == "stop":
                rows = db.execute("SELECT * FROM controllers WHERE stop_requested=0").fetchall()
                db.execute("UPDATE controllers SET stop_requested=1 WHERE stop_requested=0")
                for row in rows:
                    self._control_event(db, now, "stop_requested", row["controller_id"], row["owner"])
                return len(rows)
            if self._paused(db) == (action == "pause"):
                return 0
            self._control_event(db, now, action)
            return 1

    def overview(self) -> dict:
        with self._transaction() as (db, now):
            self._reap(db, now)
            paused = self._paused(db)
            counts = dict.fromkeys(("queued", "running", "succeeded", "failed"), 0)
            counts.update(dict(db.execute("SELECT status,count(*) FROM jobs GROUP BY status")))
            controllers = []
            for item in db.execute("SELECT * FROM controllers ORDER BY rowid"):
                row = dict(item)
                row["state"] = ("stopping" if row.pop("stop_requested") else
                                "running" if row["job_id"] else "paused" if paused else "idle")
                controllers.append(row)
            recent = db.execute("SELECT * FROM control_events ORDER BY id DESC LIMIT 20").fetchall()
            return {"paused": paused, "counts": counts, "controllers": controllers,
                    "recent_events": [dict(event) for event in reversed(recent)]}

    def claim(self, owner: str, lease_seconds: float, *, controller_id: str | None = None) -> Lease | None:
        _text(owner, "owner", 128)
        _duration(lease_seconds)
        with self._transaction() as (db, now):
            claimed_monotonic = time.monotonic()
            session = None
            if controller_id is not None:
                session = self._controller(db, now, controller_id, owner)
                if session["stop_requested"]:
                    raise ControllerStopped("stop requested")
                if session["job_id"] is not None:
                    raise ValueError("controller already has an active job")
            self._reap(db, now)
            row = None
            if not self._paused(db):
                while True:
                    row = db.execute("""SELECT * FROM jobs WHERE status='queued'
                                        ORDER BY ready_at,rowid LIMIT 1""").fetchone()
                    if row is None:
                        break
                    try:
                        validate_research_admission(json.loads(row["spec"]),
                                                    required=self.require_research_schema)
                    except ValueError as error:
                        # Old or external writers may have bypassed enqueue.
                        # Reject before creating an attempt or assigning a controller.
                        db.execute("UPDATE jobs SET status='failed' WHERE job_id=?",
                                   (row["job_id"],))
                        _event(db, row["job_id"], "admission_rejected",
                               row["attempt"], now, owner, reason=str(error))
                    else:
                        break
            if session is not None and (row is not None or session["expires_at"] <= now + lease_seconds * 2 / 3):
                # Idle polling renews the session. During a job its heartbeat
                # and the attempt renewal share a transaction and expiry.
                db.execute("UPDATE controllers SET expires_at=?, job_id=? WHERE controller_id=?",
                           (now + lease_seconds, row["job_id"] if row else None, controller_id))
            if row is None:
                return None
            job_id, attempt = row["job_id"], row["attempt"] + 1
            db.execute("UPDATE jobs SET status='running',attempt=? WHERE job_id=?", (attempt, job_id))
            db.execute("""INSERT INTO attempts(job_id,attempt,owner,status,started_at,expires_at)
                          VALUES(?,?,?,'running',?,?)""", (job_id, attempt, owner, now, now + lease_seconds))
            checkpoint = json.loads(row["checkpoint"]) if row["checkpoint"] is not None else None
            _event(db, job_id, "claimed", attempt, now, owner, resume_step=(checkpoint or {}).get("step"))
            return Lease(job_id, attempt, owner, json.loads(row["spec"]), checkpoint, claimed_monotonic,
                         controller_id)

    @contextmanager
    def _active(self, lease: Lease, monotonic_deadline: float | None = None):
        if monotonic_deadline is not None and (
            type(monotonic_deadline) not in (float, int) or not math.isfinite(monotonic_deadline)
        ):
            raise ValueError("monotonic_deadline must be finite")
        with self._transaction() as (db, now):
            row = db.execute("""SELECT a.job_id,a.attempt,a.owner,j.max_attempts,c.controller_id,c.stop_requested
                                FROM attempts a JOIN jobs j
                                ON j.job_id=a.job_id AND j.attempt=a.attempt
                                LEFT JOIN controllers c ON c.job_id=a.job_id
                                WHERE a.job_id=? AND a.attempt=? AND a.owner=? AND a.status='running'
                                AND j.status='running' AND a.expires_at>?
                                AND (c.controller_id IS NULL OR (c.owner=a.owner AND c.expires_at>?))""",
                             (lease.job_id, lease.attempt, lease.owner, now, now)).fetchone()
            if row is None or row["controller_id"] != lease.controller_id:
                raise LostLease(f"attempt {lease.attempt} for {lease.job_id} is no longer active")
            if monotonic_deadline is not None and time.monotonic() >= monotonic_deadline:
                raise TimeoutError("attempt_runtime_exceeded")
            yield db, now, row

    def heartbeat(self, lease: Lease, lease_seconds: float, *, monotonic_deadline: float | None = None) -> bool:
        """Renew ownership and report any pending cooperative stop."""
        _duration(lease_seconds)
        with self._active(lease, monotonic_deadline) as (db, now, row):
            if lease.controller_id is not None:
                db.execute("UPDATE controllers SET expires_at=? WHERE controller_id=?",
                           (now + lease_seconds, lease.controller_id))
            db.execute("UPDATE attempts SET expires_at=? WHERE job_id=? AND attempt=?",
                       (now + lease_seconds, lease.job_id, lease.attempt))
            return bool(row["stop_requested"])

    def save_checkpoint(self, lease: Lease, state: dict, *, monotonic_deadline: float | None = None) -> bool:
        """Commit an intermediate step and report any pending cooperative stop."""
        encoded = _object(state)
        with self._active(lease, monotonic_deadline) as (db, now, row):
            db.execute("UPDATE jobs SET checkpoint=? WHERE job_id=?", (encoded, lease.job_id))
            _event(db, lease.job_id, "checkpoint", lease.attempt, now, lease.owner, step=state.get("step"))
            return bool(row["stop_requested"])

    def finish(self, lease: Lease, result: dict, *, checkpoint: dict | None = None,
               monotonic_deadline: float | None = None) -> None:
        """Publish the result and optional final checkpoint in a single transaction."""
        encoded = _object(result)
        final_checkpoint = _object(checkpoint) if checkpoint is not None else None
        with self._active(lease, monotonic_deadline) as (db, now, _):
            db.execute("UPDATE controllers SET job_id=NULL WHERE job_id=?", (lease.job_id,))
            db.execute("""UPDATE jobs SET status='succeeded',result=?,checkpoint=COALESCE(?,checkpoint)
                          WHERE job_id=?""", (encoded, final_checkpoint, lease.job_id))
            db.execute("UPDATE attempts SET status='succeeded', ended_at=? WHERE job_id=? AND attempt=?",
                       (now, lease.job_id, lease.attempt))
            if checkpoint is not None:
                _event(db, lease.job_id, "checkpoint", lease.attempt, now, lease.owner, step=checkpoint.get("step"))
            _event(db, lease.job_id, "succeeded", lease.attempt, now, lease.owner)

    def fail(self, lease: Lease, reason: str) -> None:
        """Record an execution failure. Requeue while attempt budget remains."""
        _text(reason, "reason", 4096)
        with self._active(lease) as (db, now, row):
            self._end_attempt(db, now, row, "failed", reason)

    def release(self, lease: Lease, reason: str) -> None:
        """Relinquish ownership. Like a failure, this consumes the claimed attempt."""
        _text(reason, "reason", 4096)
        with self._active(lease) as (db, now, row):
            self._end_attempt(db, now, row, "released", reason)

    def status(self, job_id: str) -> dict:
        _job_id(job_id)
        with self._transaction() as (db, now):
            self._reap(db, now, job_id)
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            attempts = [dict(item) for item in db.execute(
                """SELECT attempt,owner,status,started_at,expires_at,ended_at,reason
                   FROM attempts WHERE job_id=? ORDER BY attempt""", (job_id,))]
            events = [dict(item) for item in db.execute(
                "SELECT kind,attempt,at,owner,detail FROM events WHERE job_id=? ORDER BY id", (job_id,))]
            for event in events:
                event["detail"] = json.loads(event["detail"])
            return {
                "job_id": job_id, "status": row["status"], "max_attempts": row["max_attempts"],
                "owner": attempts[-1]["owner"] if row["status"] == "running" else None,
                "spec": json.loads(row["spec"]), "attempts": attempts, "events": events,
                "checkpoint": json.loads(row["checkpoint"]) if row["checkpoint"] is not None else None,
                "result": json.loads(row["result"]) if row["result"] is not None else None,
            }


class ResearchQueue(Queue):
    """Strict entry point for new research jobs, on a dedicated new database."""

    def __init__(self, db_path):
        super().__init__(db_path, require_research_schema=True)
