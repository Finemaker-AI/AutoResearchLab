"""Single-host offline accounting of PI-supplied synthetic GPU grants.

All timestamps are integer UTC epoch seconds supplied by the simulator. A planned
release time never closes a grant. Only an explicit close settles occupancy.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3

from .gpu_policy import parse_policy, plan_slot, validate_request, PolicyDenied


APP_ID = 0x4152474C  # ARGL. Distinct from the local CPU queue.
SCHEMA = (
    "CREATE TABLE ledger(policy TEXT NOT NULL, last_at INTEGER)",
    """CREATE TABLE jobs(id TEXT PRIMARY KEY, request TEXT NOT NULL, state TEXT NOT NULL,
                         checkpoint TEXT)""",
    """CREATE TABLE allocations(
        id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id),
        grant_json TEXT NOT NULL, model TEXT NOT NULL, partition TEXT NOT NULL,
        count INTEGER NOT NULL, start_at INTEGER NOT NULL, save_at INTEGER NOT NULL,
        release_at INTEGER NOT NULL, resumed TEXT, ended_at INTEGER, reason TEXT,
        saved TEXT)""",
    "CREATE UNIQUE INDEX one_active ON allocations(job_id) WHERE ended_at IS NULL",
)
REASONS = {"window", "preempted", "failed", "completed"}


def _object(data):
    if type(data) is not dict:
        raise ValueError("expected a JSON object")
    encoded = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))
    if len(encoded.encode()) > 1024 * 1024 or json.loads(encoded) != data:
        raise ValueError("input must round-trip as JSON within 1 MiB")
    return encoded


def _identity(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise ValueError("expected a local identifier (1..128 characters)")


def _time(value):
    if type(value) is not int or not 0 <= value <= 253402300799:
        raise ValueError("expected nonnegative integer UTC epoch seconds through year 9999")


def _clock(db, now):
    last = db.execute("SELECT last_at FROM ledger").fetchone()[0]
    if last is not None and now < last:
        raise ValueError("event predates the last committed ledger event")


def _decode(value):
    return json.loads(value) if value is not None else None


def _start_record(row):
    return {"job_id": row["job_id"], "allocation_id": row["id"],
            "status": "active" if row["ended_at"] is None else "closed",
            "start_at": row["start_at"], "save_at": row["save_at"], "release_at": row["release_at"],
            "count": row["count"], "model": row["model"], "partition": row["partition"],
            "checkpoint": _decode(row["resumed"])}


def _close_record(row):
    return {"job_id": row["job_id"], "allocation_id": row["id"], "status": "closed",
            "reason": row["reason"], "ended_at": row["ended_at"],
            "late_seconds": max(0, row["ended_at"] - row["release_at"]),
            "charged_gpu_seconds": row["count"] * (row["ended_at"] - row["start_at"]),
            "checkpoint_saved": row["saved"] is not None,
            "checkpoint": _decode(row["saved"] if row["saved"] is not None else row["resumed"])}


def _totals(db, budget, now):
    # Python integer arithmetic also preserves accounting for a late release
    # even when gross charges exceed the original policy budget.
    charged = reserved = active = 0
    overdue = []
    for row in db.execute("SELECT id,count,start_at,release_at,ended_at FROM allocations"):
        if row["ended_at"] is None:
            active += row["count"]
            reserved += row["count"] * (max(row["release_at"], now) - row["start_at"])
            if now >= row["release_at"]:
                overdue.append(row["id"])
        else:
            charged += row["count"] * (row["ended_at"] - row["start_at"])
    return {"budget_gpu_seconds": budget, "charged_gpu_seconds": charged,
            "reserved_gpu_seconds": reserved, "remaining_gpu_seconds": budget - charged - reserved,
            "active_gpus": active, "awaiting_release": sorted(overdue)}


class GpuLedger:
    def __init__(self, db_path, policy_data):
        if not str(db_path) or str(db_path) == ":memory:":
            raise ValueError("use a dedicated persistent ledger file")
        self._policy_text = _object(policy_data)
        self._policy = parse_policy(json.loads(self._policy_text))
        self._budget = self._policy.budget_gpu_seconds
        self._path = Path(db_path).resolve()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction(initialize=True):
            pass

    @contextmanager
    def _transaction(self, initialize=False):
        db = sqlite3.connect(self._path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            app = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if initialize and app == 0 and version == 0 and self._path.stat().st_size == 0:
                for ddl in SCHEMA:
                    db.execute(ddl)
                db.execute(f"PRAGMA application_id={APP_ID}")
                db.execute("PRAGMA user_version=1")
                db.execute("INSERT INTO ledger VALUES (?,NULL)", (self._policy_text,))
            elif app != APP_ID or version != 1:
                raise ValueError("not an AutoResearchLab GPU ledger, schema version 1")
            if db.execute("SELECT policy FROM ledger").fetchone()[0] != self._policy_text:
                raise ValueError("persisted GPU policy differs; open the ledger with its original policy")
            yield db
            db.commit()
        finally:
            db.close()

    def enqueue(self, job_id, request):
        """Persist an immutable local job request without reserving a GPU or budget."""
        _identity(job_id)
        req = _object(request)
        validate_request(json.loads(req))
        with self._transaction() as db:
            old = db.execute("SELECT request FROM jobs WHERE id=?", (job_id,)).fetchone()
            if old is not None and old["request"] != req:
                raise ValueError("job request conflicts with persisted protocol")
            if old is None:
                db.execute("INSERT INTO jobs VALUES (?,?,'ready',NULL)", (job_id, req))

    def start(self, job_id, allocation_id, request, grant, now):
        """Reserve a grant. An exact replay includes the original start timestamp."""
        return self._admit(job_id, allocation_id, request, grant, now, reserve=True)

    def preview(self, job_id, allocation_id, request, grant, now):
        """Return a current admission estimate for a new ID without reserving capacity."""
        return self._admit(job_id, allocation_id, request, grant, now, reserve=False)

    def _admit(self, job_id, allocation_id, request, grant, now, *, reserve):
        _identity(job_id)
        _identity(allocation_id)
        _time(now)
        req = _object(request)
        offer = _object(grant)
        with self._transaction() as db:
            job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if job and req != job["request"]:
                raise ValueError("job request conflicts with persisted protocol")
            old = db.execute("SELECT * FROM allocations WHERE id=?", (allocation_id,)).fetchone()
            if old:
                if not reserve:
                    raise ValueError("preview requires a new allocation ID; use status for history")
                if old["job_id"] != job_id or old["grant_json"] != offer or old["start_at"] != now:
                    raise ValueError("allocation ID already bound to a different job, grant, or start time")
                return _start_record(old)
            _clock(db, now)
            if job and job["state"] != "ready":
                raise PolicyDenied("job is already active or terminal")
            totals = _totals(db, self._budget, now)
            if totals["remaining_gpu_seconds"] <= 0:
                raise PolicyDenied("GPU budget is fully reserved or spent")
            if totals["awaiting_release"]:
                raise PolicyDenied("confirm outstanding release before admitting another grant")
            slot = plan_slot(self._policy, json.loads(req), json.loads(offer), now,
                             totals["remaining_gpu_seconds"], totals["active_gpus"])
            checkpoint = job["checkpoint"] if job else None
            if not reserve:
                return {**slot, "job_id": job_id, "allocation_id": allocation_id,
                        "status": "planned", "checkpoint": _decode(checkpoint)}
            if job:
                db.execute("UPDATE jobs SET state='active' WHERE id=?", (job_id,))
            else:
                db.execute("INSERT INTO jobs VALUES (?,?,'active',NULL)", (job_id, req))
            db.execute("""INSERT INTO allocations
                       (id,job_id,grant_json,model,partition,count,start_at,save_at,release_at,resumed)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (allocation_id, job_id, offer, slot["model"], slot["partition"], slot["count"],
                        slot["start_at"], slot["save_at"], slot["release_at"], checkpoint))
            db.execute("UPDATE ledger SET last_at=?", (now,))
            return _start_record(db.execute("SELECT * FROM allocations WHERE id=?", (allocation_id,)).fetchone())

    def close(self, job_id, allocation_id, now, reason, checkpoint=None):
        """Settle at the reported release time, even when it exceeds the planned limit.

        An identical reason/checkpoint replays the first settlement; a later delivery
        timestamp never adds a second charge or rewrites the actual release time.
        The actual end must not precede this allocation's start. Other jobs may
        already have reported later events; their clock watermark never regresses.
        A close with no new checkpoint keeps the last committed training state.
        """
        _identity(job_id)
        _identity(allocation_id)
        _time(now)
        if reason not in REASONS:
            raise ValueError("unknown close reason")
        saved = _object(checkpoint) if checkpoint is not None else None
        with self._transaction() as db:
            row = db.execute("SELECT * FROM allocations WHERE id=? AND job_id=?",
                             (allocation_id, job_id)).fetchone()
            if row is None:
                raise ValueError("unknown job/allocation")
            if row["ended_at"] is not None:
                if reason != row["reason"] or saved != row["saved"]:
                    raise ValueError("conflicting replay of settled release")
                return _close_record(row)
            if now < row["start_at"]:
                raise ValueError("release predates this allocation's start")
            db.execute("UPDATE allocations SET ended_at=?,reason=?,saved=? WHERE id=?",
                       (now, reason, saved, allocation_id))
            state = "completed" if reason == "completed" else "ready"
            db.execute("UPDATE jobs SET state=?, checkpoint=COALESCE(?,checkpoint) WHERE id=?",
                       (state, saved, job_id))
            db.execute("UPDATE ledger SET last_at=MAX(last_at,?)", (now,))
            return _close_record(db.execute("SELECT * FROM allocations WHERE id=?", (allocation_id,)).fetchone())

    def status(self):
        with self._transaction() as db:
            now = db.execute("SELECT last_at FROM ledger").fetchone()[0]
            totals = _totals(db, self._budget, now or 0)
            jobs = [{"job_id": row["id"], "status": row["state"], "request": json.loads(row["request"]),
                     "checkpoint": _decode(row["checkpoint"])}
                    for row in db.execute("SELECT * FROM jobs ORDER BY id")]
            allocations = []
            for row in db.execute("SELECT * FROM allocations ORDER BY start_at,id"):
                summary = _start_record(row)
                if row["ended_at"] is not None:
                    summary["settlement"] = _close_record(row)
                allocations.append(summary)
            return {**totals, "as_of": now, "jobs": jobs, "allocations": allocations}
