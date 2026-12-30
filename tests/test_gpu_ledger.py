"""Offline accounting tests. Grant data and clock values are synthetic."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Barrier, Event

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearchlab.gpu_ledger import GpuLedger
from autoresearchlab.gpu_policy import PolicyDenied
from autoresearchlab.job_queue import Queue


T = int(datetime(2026, 12, 11, 23, 58, tzinfo=timezone.utc).timestamp())
DAY = 86400
POLICY = {
    "simulation_authorized": True, "timezone": "UTC", "window": {"start": "23:00", "end": "02:00"},
    "partitions": {"test": {"RTX3090": 24, "A6000": 48}}, "max_gpus_per_job": 2,
    "max_concurrent_gpus": 4, "max_runtime_seconds": 120, "save_lead_seconds": 5,
    "budget_gpu_seconds": 2000,
}
REQUEST = {"allowed_models": ["RTX3090", "A6000"], "min_vram_gb": 24, "min_gpus": 1,
           "max_gpus": 2, "max_runtime_seconds": 100, "workload_sha256": "a" * 64}


def grant(t=T, count=2, model="RTX3090"):
    return {"model": model, "count": count, "partition": "test", "expires_at": t + 110}


def test_reopen_preemption_and_restart(tmp_path):
    path = tmp_path / "ledger"
    ledger = GpuLedger(path, POLICY)
    start = ledger.start("job", "A", REQUEST, grant(), T)
    assert start["checkpoint"] is None
    assert (start["save_at"], start["release_at"]) == (T + 95, T + 100)
    assert ledger.start("job", "A", REQUEST, grant(), T) == start
    with pytest.raises(ValueError):
        ledger.start("job", "A", REQUEST, grant(), T + 8)
    assert ledger.status()["reserved_gpu_seconds"] == 200
    checkpoint = {"step": 19, "weights": [1.25, -0.5]}
    closed = ledger.close("job", "A", T + 100, "window", checkpoint)
    assert closed["charged_gpu_seconds"] == 200  # includes the five checkpoint seconds
    assert GpuLedger(path, POLICY).close("job", "A", T + DAY, "window", checkpoint) == closed
    assert ledger.status()["as_of"] == T + 100
    with pytest.raises(ValueError):
        ledger.close("job", "A", T + 101, "window", {"step": 20})
    assert ledger.start("job", "A", REQUEST, grant(), T)["status"] == "closed"
    reopened = GpuLedger(path, POLICY)
    nxt = reopened.start("job", "B", REQUEST, grant(T + DAY, 1, "A6000"), T + DAY)
    assert nxt["count"] == 1 and nxt["checkpoint"] == checkpoint
    preempted = reopened.close("job", "B", T + DAY + 7, "preempted")
    assert preempted["checkpoint_saved"] is False and preempted["checkpoint"] == checkpoint
    assert preempted["charged_gpu_seconds"] == 7
    third = GpuLedger(path, POLICY).start("job", "C", REQUEST, grant(T + DAY + 8), T + DAY + 8)
    assert third["checkpoint"] == checkpoint
    reopened.close("job", "C", T + DAY + 11, "completed", {"step": 20})
    status = reopened.status()
    assert status["charged_gpu_seconds"] == 213
    assert status["reserved_gpu_seconds"] == 0 and status["active_gpus"] == 0
    assert status["jobs"] == [{"job_id": "job", "status": "completed", "request": REQUEST, "checkpoint": {"step": 20}}]
    with pytest.raises(PolicyDenied):
        reopened.start("job", "D", REQUEST, grant(T + DAY + 12), T + DAY + 12)


@pytest.mark.parametrize("field,value", [("budget_gpu_seconds", 200), ("max_concurrent_gpus", 2)])
def test_concurrent_admission_cannot_double_reserve(tmp_path, field, value):
    path = tmp_path / "ledger"
    config = {**POLICY, field: value}
    gate = Barrier(2)

    def compete(name):
        ledger = GpuLedger(path, config)
        gate.wait(timeout=10)
        try:
            return ledger.start(name, name, REQUEST, grant(), T)["status"]
        except PolicyDenied:
            return "denied"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, ("first", "second"))) == ["active", "denied"]
    snapshot = GpuLedger(path, config).status()
    assert len(snapshot["allocations"]) == 1 and snapshot["active_gpus"] == 2
    assert snapshot["reserved_gpu_seconds"] == 200


def test_overrun_requires_release_and_reports_all_actual_cost(tmp_path):
    ledger = GpuLedger(tmp_path / "ledger", {**POLICY, "budget_gpu_seconds": 220})
    ledger.start("job", "A", REQUEST, grant(), T)
    with pytest.raises(PolicyDenied):
        ledger.start("other", "B", REQUEST, grant(T + 101, count=1), T + 101)
    assert ledger.status()["active_gpus"] == 2 and ledger.status()["charged_gpu_seconds"] == 0
    settled = ledger.close("job", "A", T + 130, "failed")
    assert settled["charged_gpu_seconds"] == 260 and settled["late_seconds"] == 30
    assert ledger.status()["remaining_gpu_seconds"] == -40
    with pytest.raises(PolicyDenied):
        ledger.start("job", "B", REQUEST, grant(T + 131, count=1), T + 131)
    assert ledger.status()["charged_gpu_seconds"] == 260


def test_conflicts_and_clock_rollback_leave_state_intact(tmp_path):
    path = tmp_path / "ledger"
    ledger = GpuLedger(path, POLICY)
    ledger.start("job", "A", REQUEST, grant(), T)
    before = ledger.status()
    with pytest.raises(PolicyDenied):
        ledger.start("job", "different-allocation", REQUEST, grant(), T)
    with pytest.raises(ValueError):
        ledger.start("different-job", "A", REQUEST, grant(), T)
    with pytest.raises(ValueError):
        ledger.start("job", "A", REQUEST, grant(count=1), T)
    with pytest.raises(ValueError):
        ledger.start("job", "A", {**REQUEST, "workload_sha256": "b" * 64}, grant(), T)
    with pytest.raises(ValueError):
        ledger.close("job", "A", T - 1, "failed")
    with pytest.raises(ValueError):
        GpuLedger(path, {**POLICY, "save_lead_seconds": 6})
    assert ledger.status() == before
    ledger.close("job", "A", T + 11, "preempted", {"step": 7})
    with pytest.raises(ValueError):
        ledger.start("job", "B", REQUEST, grant(), T + 10)


@pytest.mark.parametrize("foreign", ["cpu-queue", "user-table", "empty-sqlite"])
def test_refuse_other_databases(tmp_path, foreign):
    path = tmp_path / "foreign.sqlite"
    if foreign == "cpu-queue":
        queue = Queue(path)
        queue.enqueue("job", {"v": 1}, 1)
    else:
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE unrelated(x)")
        if foreign == "empty-sqlite":
            con.execute("DROP TABLE unrelated")
        con.close()
    before = path.read_bytes()
    with pytest.raises(ValueError):
        GpuLedger(path, POLICY)
    assert path.read_bytes() == before


def test_read_only_preview_matches_admission_but_never_reserves(tmp_path):
    ledger = GpuLedger(tmp_path / "ledger", POLICY)
    empty = ledger.status()
    planned = ledger.preview("first", "A", REQUEST, grant(), T)
    assert planned["status"] == "planned" and ledger.status() == empty
    active = ledger.start("first", "A", REQUEST, grant(), T)
    assert {**planned, "status": "active"} == active
    before = ledger.status()
    with pytest.raises(ValueError):
        ledger.preview("first", "A", REQUEST, grant(), T)
    with pytest.raises(PolicyDenied):
        ledger.preview("first", "B", REQUEST, grant(), T)
    with pytest.raises(ValueError):
        ledger.preview("other", "B", REQUEST, grant(), T - 1)
    with pytest.raises(PolicyDenied):
        ledger.preview("other", "B", REQUEST, grant(T + 110), T + 110)
    assert ledger.status() == before


def test_persistent_enqueue_idempotency_and_admission(tmp_path):
    path = tmp_path / "ledger"
    ledger = GpuLedger(path, POLICY)
    with pytest.raises(ValueError):
        ledger.enqueue("bad", {**REQUEST, "min_gpus": 0})
    ledger.enqueue("job", REQUEST)
    reopened = GpuLedger(path, POLICY)
    reopened.enqueue("job", dict(reversed(list(REQUEST.items()))))
    ready = reopened.status()
    assert ready["jobs"] == [{"job_id": "job", "status": "ready", "request": REQUEST, "checkpoint": None}]
    assert ready["allocations"] == [] and ready["as_of"] is None
    assert ready["active_gpus"] == ready["reserved_gpu_seconds"] == 0
    assert ready["remaining_gpu_seconds"] == POLICY["budget_gpu_seconds"]
    with pytest.raises(ValueError):
        reopened.enqueue("job", {**REQUEST, "workload_sha256": "d" * 64})
    assert reopened.preview("job", "A", REQUEST, grant(), T)["status"] == "planned"
    assert reopened.status() == ready
    reopened.start("job", "A", REQUEST, grant(), T)
    reopened.enqueue("job", REQUEST)
    assert reopened.status()["jobs"][0]["status"] == "active"
    reopened.close("job", "A", T + 7, "completed")
    reopened.enqueue("job", REQUEST)
    assert reopened.status()["jobs"][0]["status"] == "completed"


def test_disabled_admission_preserves_unfunded_local_request(tmp_path):
    ledger = GpuLedger(tmp_path / "ledger", {**POLICY, "simulation_authorized": False})
    ledger.enqueue("job", REQUEST)
    with pytest.raises(PolicyDenied):
        ledger.start("job", "A", REQUEST, grant(), T)
    status = ledger.status()
    assert status["jobs"][0]["status"] == "ready" and status["allocations"] == []
    assert status["reserved_gpu_seconds"] == 0


def test_late_close_after_process_death_and_concurrent_newer_job(tmp_path):
    path = tmp_path / "ledger"
    # The originating process commits the reservation and dies before reporting
    # the actual end. Its SQLite transaction is the sole persistent handoff.
    child_code = """import json, os, sys
sys.path.insert(0, 'src')
from autoresearchlab.gpu_ledger import GpuLedger
db, policy, request, offer, start = json.load(sys.stdin)
GpuLedger(db, policy).start('early', 'A', request, offer, start)
os._exit(17)
"""
    proc = subprocess.run([sys.executable, "-c", child_code],
                          cwd=Path(__file__).resolve().parents[1],
                          input=json.dumps([str(path), POLICY, REQUEST, grant(), T]), text=True, timeout=10)
    assert proc.returncode == 17
    newer_reported = Event()

    def report_newer():
        ledger = GpuLedger(path, POLICY)
        ledger.start("later", "B", REQUEST, grant(T + 10, count=1), T + 10)
        ledger.close("later", "B", T + 50, "completed")
        before_recovery = ledger.status()
        newer_reported.set()
        return before_recovery

    def recover_earlier():
        ledger = GpuLedger(path, POLICY)
        assert newer_reported.wait(timeout=5)
        # Mirrors the controller's start/close replay after an interrupted apply.
        assert ledger.start("early", "A", REQUEST, grant(), T)["status"] == "active"
        return ledger.close("early", "A", T + 4, "preempted")

    with ThreadPoolExecutor(max_workers=2) as pool:
        waiting = pool.submit(recover_earlier)
        before = pool.submit(report_newer).result(timeout=10)
        early = waiting.result(timeout=10)
    assert before["reserved_gpu_seconds"] == 200 and before["active_gpus"] == 2
    assert early["charged_gpu_seconds"] == 8 and early["ended_at"] == T + 4
    ledger = GpuLedger(path, POLICY)
    assert ledger.close("early", "A", T + 200, "preempted") == early
    status = ledger.status()
    assert status["as_of"] == T + 50 and status["charged_gpu_seconds"] == 48
    assert status["reserved_gpu_seconds"] == status["active_gpus"] == 0
    with pytest.raises(ValueError):
        ledger.start("next", "C", REQUEST, grant(T + 49), T + 49)
