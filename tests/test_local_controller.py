"""Local CPU queue controls, admission gates and controller lease boundaries."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearchlab.job_queue import ControllerStopped, LostLease, Queue, _APP_ID, _SCHEMA
from autoresearchlab import cpu_fixture


def test_upgrade_v1_preserves_checkpoint_attempt_and_audit_trail(tmp_path):
    path = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        for statement in _SCHEMA:
            db.execute(statement)
        db.execute(f"PRAGMA application_id={_APP_ID}")
        db.execute("PRAGMA user_version=1")
        db.execute("""INSERT INTO jobs VALUES ('old','{"steps":3}',2,'queued',1,1,'{"step":2}',NULL)""")
        db.execute("INSERT INTO attempts VALUES ('old',1,'mac','released',1,11,2,'interrupted')")
        db.execute("""INSERT INTO events(job_id,kind,attempt,at,owner,detail)
                      VALUES ('old','checkpoint',1,2,'mac','{"step":2}')""")
    queue = Queue(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    lease = queue.claim("windows", 10)
    assert lease.attempt == 2 and lease.checkpoint == {"step": 2} and lease.spec == {"steps": 3}
    queue.finish(lease, {"ok": True}, checkpoint={"step": 3})
    row = Queue(path).status("old")
    assert [a["status"] for a in row["attempts"]] == ["released", "succeeded"]
    assert row["events"][0]["detail"] == {"step": 2} and row["result"] == {"ok": True}


def test_v1_upgrade_defers_while_old_worker_has_a_live_lease(tmp_path):
    path = tmp_path / "active.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        for statement in _SCHEMA:
            db.execute(statement)
        db.execute(f"PRAGMA application_id={_APP_ID}")
        db.execute("PRAGMA user_version=1")
        db.execute("INSERT INTO jobs VALUES ('old','{}',2,'running',1,1,NULL,NULL)")
        db.execute("INSERT INTO attempts VALUES ('old',1,'old-worker','running',1,?,NULL,NULL)",
                   (time.time() + 60,))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="active v1"):
        Queue(path)
    assert path.read_bytes() == before
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE attempts SET expires_at=1")
    assert Queue(path).claim("new", 10).attempt == 2


def test_pause_blocks_new_claims_across_reopens_but_allows_finish(tmp_path):
    path = tmp_path / "queue.sqlite"
    queue = Queue(path)
    session = queue.start_controller("host", 10)
    queue.enqueue("first", {}, 1)
    active = queue.claim("host", 10, controller_id=session)
    assert Queue(path).control("pause") == 1
    assert queue.control("pause") == 0
    queue.enqueue("next", {}, 1)
    assert queue.heartbeat(active, 10) is False
    queue.finish(active, {"ok": True})
    assert Queue(path).claim("legacy", 10) is None
    assert queue.claim("host", 10, controller_id=session) is None
    view = Queue(path).overview()
    assert view["paused"] and view["controllers"][0]["state"] == "paused"
    assert view["counts"] == {"queued": 1, "running": 0, "succeeded": 1, "failed": 0}
    assert Queue(path).control("resume") == 1
    assert queue.control("resume") == 0
    assert queue.claim("host", 10, controller_id=session).attempt == 1
    assert [e["kind"] for e in queue.overview()["recent_events"]] == ["started", "pause", "resume"]


def test_stop_targets_live_sessions_only_even_when_labels_match(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    first, second = [queue.start_controller("worker", 10) for _ in range(2)]
    queue.enqueue("item", {}, 2)
    lease = queue.claim("worker", 10, controller_id=first)
    queue.control("pause")
    assert queue.control("stop") == 2
    assert queue.control("stop") == 0
    assert queue.heartbeat(lease, 10) is True
    assert queue.save_checkpoint(lease, {"step": 2}) is True
    queue.release(lease, "stop")
    fresh = queue.start_controller("worker", 10)
    assert len({first, second, fresh}) == 3
    assert queue.overview()["paused"] and queue.claim("worker", 10, controller_id=fresh) is None
    queue.control("resume")
    for session in (first, second):
        with pytest.raises(ControllerStopped):
            queue.claim("worker", 10, controller_id=session)
        queue.end_controller(session)
    with pytest.raises(LostLease):
        queue.claim("worker", 10, controller_id=first)
    resumed = queue.claim("worker", 10, controller_id=fresh)
    assert resumed.checkpoint == {"step": 2} and resumed.attempt == 2
    assert len(queue.overview()["controllers"]) == 1


def test_expired_session_cannot_reclaim_or_renew_same_owner(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    queue.enqueue("item", {}, 2)
    session = queue.start_controller("same", 10)
    with pytest.raises(LostLease):
        queue.claim("other", 10, controller_id=session)
    lease = queue.claim("same", 0.05, controller_id=session)
    time.sleep(0.08)
    view = queue.overview()
    assert view["controllers"] == [] and view["counts"]["queued"] == 1
    assert view["recent_events"][-1]["kind"] == "expired" and queue.control("stop") == 0
    fresh = queue.start_controller("same", 10)
    with pytest.raises(LostLease):
        queue.claim("same", 10, controller_id=session)
    current = queue.claim("same", 10, controller_id=fresh)
    with pytest.raises(LostLease):
        queue.heartbeat(lease, 10)
    assert current.attempt == 2 and queue.heartbeat(current, 10) is False


@pytest.mark.parametrize("terminal", ["finish", "fail", "release"])
def test_only_one_active_job_per_controller_and_immediate_detach(tmp_path, terminal):
    queue = Queue(tmp_path / "queue.sqlite")
    session = queue.start_controller("worker", 10)
    queue.enqueue("first", {}, 1)
    queue.enqueue("next", {}, 1)
    lease = queue.claim("worker", 10, controller_id=session)
    with pytest.raises(ValueError):
        queue.claim("worker", 10, controller_id=session)
    assert queue.overview()["controllers"][0]["job_id"] == "first"
    getattr(queue, terminal)(lease, {"ok": True} if terminal == "finish" else "stopped")
    current = queue.overview()["controllers"][0]
    assert current["state"] == "idle" and current["job_id"] is None
    assert queue.claim("worker", 10, controller_id=session).job_id == "next"


def test_closed_session_cannot_publish_before_attempt_expiry(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    session = queue.start_controller("worker", 10)
    queue.enqueue("item", {}, 2)
    lease = queue.claim("worker", 10, controller_id=session)
    queue.end_controller(session)
    for operation, value in [(queue.heartbeat, 10), (queue.save_checkpoint, {"step": 1}),
                             (queue.finish, {"ok": True}), (queue.fail, "error"), (queue.release, "stop")]:
        with pytest.raises(LostLease):
            operation(lease, value)
    row = queue.status("item")
    assert row["result"] is None and row["checkpoint"] is None


def test_unknown_action_leaves_queue_unchanged(tmp_path):
    queue = Queue(tmp_path / "queue.sqlite")
    queue.start_controller("worker", 10)
    before = queue.overview()
    with pytest.raises(ValueError):
        queue.control("restart")
    assert queue.overview() == before


@pytest.mark.parametrize(("app", "version"), [(123, 1), (_APP_ID, 99)])
def test_never_upgrades_foreign_or_future_databases(tmp_path, app, version):
    path = tmp_path / "other.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute(f"PRAGMA application_id={app}")
        db.execute(f"PRAGMA user_version={version}")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        Queue(path)
    assert path.read_bytes() == before


def test_failed_job_cannot_strand_later_work(tmp_path):
    db = tmp_path / "local queue.sqlite"
    queue = Queue(db)
    queue.enqueue("invalid", {"workload": "unapproved"}, 2)
    queue.enqueue("healthy", cpu_fixture.make_spec(11, 3, 10), 1)
    script = Path(__file__).resolve().parents[1] / "scripts" / "local_jobs.py"
    with subprocess.Popen([sys.executable, str(script), "--db", str(db), "serve",
                           "--owner", "host", "--poll-seconds", "0.1"], stdout=subprocess.DEVNULL) as proc:
        try:
            deadline = time.monotonic() + 8
            while queue.overview()["counts"]["failed"] != 1:
                assert proc.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
            assert [a["status"] for a in queue.status("invalid")["attempts"]] == ["failed", "failed"]
            assert queue.status("healthy")["status"] == "succeeded"
            assert queue.control("stop") == 1
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
