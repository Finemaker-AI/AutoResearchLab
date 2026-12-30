"""Regression checks for bounded local attempts and atomic final publication."""
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from autoresearchlab import cpu_fixture
from autoresearchlab.job_queue import Queue


def command(db, *args):
    return [sys.executable, str(ROOT / "scripts" / "local_jobs.py"), "--db", str(db), *args]


def test_worker_renews_lease_across_slow_steps(tmp_path):
    db = tmp_path / "queue.sqlite"
    queue = Queue(db)
    queue.enqueue("slow", cpu_fixture.make_spec(11, 3, 20), 2)
    with subprocess.Popen(command(db, "work", "--owner", "original", "--lease-seconds", "0.5",
                                  "--step-delay", "0.7"), stdout=subprocess.DEVNULL) as worker:
        try:
            ready_by = time.monotonic() + 4
            while not queue.status("slow")["checkpoint"]:
                assert worker.poll() is None and time.monotonic() < ready_by
                time.sleep(0.02)
            # Keep a real contender polling for longer than the initial lease.
            rival = subprocess.run(command(db, "work", "--owner", "rival", "--wait-seconds", "1.7"),
                                   capture_output=True, text=True, timeout=8, check=True)
            assert '"idle"' in rival.stdout
            assert worker.wait(timeout=8) == 0
        finally:
            if worker.poll() is None:
                worker.kill()
    row = queue.status("slow")
    assert row["status"] == "succeeded"
    assert [attempt["owner"] for attempt in row["attempts"]] == ["original"]


def test_worker_stops_at_attempt_budget(tmp_path):
    db = tmp_path / "queue.sqlite"
    queue = Queue(db)
    queue.enqueue("timeout", cpu_fixture.make_spec(11, 20, 1), 1)
    failed = subprocess.run(command(db, "work", "--owner", "bounded", "--step-delay", "0.25"),
                            capture_output=True, text=True, timeout=8)
    row = queue.status("timeout")
    assert failed.returncode == 1
    assert row["status"] == "failed" and row["result"] is None
    assert row["attempts"][0]["reason"] == "attempt_runtime_exceeded"
    assert 0 < row["checkpoint"]["step"] < 20


def test_final_checkpoint_and_result_rollback_together(tmp_path):
    db = tmp_path / "queue.sqlite"
    queue = Queue(db)
    queue.enqueue("atomic", {"steps": 2}, 1)
    lease = queue.claim("original", 10)
    queue.save_checkpoint(lease, {"step": 1})
    # Inject a storage failure inside the same terminal transaction.
    with sqlite3.connect(db) as injector:
        injector.execute("""CREATE TRIGGER stop_finish BEFORE INSERT ON events
                            WHEN NEW.kind='succeeded'
                            BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        queue.finish(lease, {"value": 7}, checkpoint={"step": 2})
    row = queue.status("atomic")
    assert row["checkpoint"] == {"step": 1} and row["result"] is None and row["status"] == "running"
    assert [event["kind"] for event in row["events"]] == ["enqueued", "claimed", "checkpoint"]
    with sqlite3.connect(db) as injector:
        injector.execute("DROP TRIGGER stop_finish")
    queue.finish(lease, {"value": 7}, checkpoint={"step": 2})
    assert queue.status("atomic")["result"] == {"value": 7}


def test_finish_rechecks_deadline_after_waiting_for_write_lock(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    db = tmp_path / "queue.sqlite"
    queue = Queue(db)
    queue.enqueue("late", {"steps": 1}, 1)
    lease = queue.claim("original", 10)
    started = Event()

    def finish():
        deadline = time.monotonic() + 0.2
        started.set()
        queue.finish(lease, {"value": 7}, checkpoint={"step": 1}, monotonic_deadline=deadline)

    with ThreadPoolExecutor(max_workers=1) as pool, sqlite3.connect(db) as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        future = pool.submit(finish)
        assert started.wait(timeout=2)
        time.sleep(0.35)
        blocker.commit()
        with pytest.raises(TimeoutError, match="attempt_runtime_exceeded"):
            future.result(timeout=3)
    row = queue.status("late")
    assert row["result"] is None and row["checkpoint"] is None


def test_worker_refuses_checkpoint_from_different_protocol(tmp_path):
    db = tmp_path / "queue.sqlite"
    queue = Queue(db)
    queue.enqueue("restore", cpu_fixture.make_spec(11, 3, 20), 2)
    lease = queue.claim("previous", 5)
    other = cpu_fixture.make_spec(23, 3, 20)
    queue.save_checkpoint(lease, cpu_fixture.advance(other, cpu_fixture.initial_state(other)))
    queue.release(lease, "test restore")
    refused = subprocess.run(command(db, "work", "--owner", "next"),
                             text=True, capture_output=True, timeout=8)
    row = queue.status("restore")
    assert refused.returncode == 1 and row["result"] is None and row["status"] == "failed"
    assert "different job spec" in row["attempts"][-1]["reason"]


def test_queue_declines_an_existing_unrelated_database(tmp_path):
    db = tmp_path / "existing.sqlite"
    with sqlite3.connect(db) as existing:
        existing.execute("CREATE TABLE research_notes (subject TEXT)")
        existing.execute("INSERT INTO research_notes VALUES ('archive')")
    before = db.read_bytes()
    with pytest.raises(ValueError):
        Queue(db)
    assert db.read_bytes() == before
