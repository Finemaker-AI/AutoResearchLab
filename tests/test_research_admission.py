"""Actual queued CPU-only admission and dispatch regression fixtures."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from autoresearchlab.job_queue import Queue, ResearchQueue
from autoresearchlab import cpu_fixture
from autoresearchlab.native_generation_probe import digest
from test_native_generation_probe import fixture


def full():
    p = fixture()
    return {"research_job_schema": 1, "workload": "native_generation_full_training",
            "native_generation_full_training": True, "native_generation_probe": p,
            "native_generation_probe_sha256": digest(p),
            "native_generation_protocol_sha256": p["protocol_sha256"],
            "native_generation_arm": "method"}


def ordinary():
    return {"research_job_schema": 1, "workload": "metadata_preflight",
            "native_generation_full_training": False}


@pytest.mark.parametrize("mutate", [
    lambda s: s.pop("research_job_schema"),
    lambda s: s.pop("workload"),
    lambda s: s.pop("native_generation_full_training"),
    lambda s: s.update(native_generation_full_training=False),
    lambda s: s.pop("native_generation_probe"),
    lambda s: s["native_generation_probe"].update(evidence_verified=False),
    lambda s: s["native_generation_probe"]["post"][0].update(accuracy=.02),
    lambda s: s.update(native_generation_probe_sha256="f"*64),
    lambda s: s.update(native_generation_protocol_sha256="f"*64),
    lambda s: s.update(native_generation_arm="not-predeclared"),
])
def test_research_enqueue_refuses_bad_spec_before_job_or_lease(tmp_path, mutate):
    queue = ResearchQueue(tmp_path / "new.sqlite")
    spec = full()
    mutate(spec)
    with pytest.raises(ValueError):
        queue.enqueue("bad", spec, 1)
    with pytest.raises(KeyError):
        queue.status("bad")
    assert queue.claim("stub", 5) is None
    queue.enqueue("next", ordinary(), 1)
    assert queue.claim("stub", 5).job_id == "next"


def test_strict_omitted_all_markers_refused_but_legacy_unchanged(tmp_path):
    with pytest.raises(ValueError, match="research_job_schema"):
        ResearchQueue(tmp_path / "new.sqlite").enqueue("missing", {"steps": 3}, 1)
    old = Queue(tmp_path / "old.sqlite")
    old.enqueue("old", {"steps": 3}, 1)
    lease = old.claim("worker", 5)
    assert lease.job_id == "old" and lease.spec == {"steps": 3}
    old.finish(lease, {"done": True})
    assert old.status("old")["status"] == "succeeded"


@pytest.mark.parametrize("mutate", [
    lambda s: s.pop("research_job_schema"),
    lambda s: s.pop("workload"),
    lambda s: s.pop("native_generation_full_training"),
    lambda s: s.pop("native_generation_probe"),
    lambda s: s.clear(),
    lambda s: s.update(native_generation_probe_sha256="0"*64),
    lambda s: s["native_generation_probe"].update(evidence_verified=False),
])
def test_claim_fences_legacy_writer_before_creating_lease(tmp_path, mutate):
    db = tmp_path / "new.sqlite"
    queue = ResearchQueue(db)
    queue.enqueue("first", ordinary(), 1)
    bad = full()
    mutate(bad)
    # Explicit test corruption: emulate an older writer that bypassed the new
    # admission check. No worker has been started or given a GPU.
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE jobs SET spec=? WHERE job_id='first'", (json.dumps(bad),))
    queue.enqueue("next", ordinary(), 1)
    assert queue.claim("stub", 5).job_id == "next"
    first = queue.status("first")
    assert first["status"] == "failed" and first["attempts"] == []
    assert first["result"] is None
    assert first["events"][-1]["kind"] == "admission_rejected"


def test_plain_claim_still_fences_explicitly_marked_new_job(tmp_path):
    db = tmp_path / "mixed.sqlite"
    queue = Queue(db)
    queue.enqueue("first", {"steps": 3}, 1)
    bad = full()
    bad.pop("native_generation_full_training")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE jobs SET spec=? WHERE job_id='first'", (json.dumps(bad),))
    assert queue.claim("stub", 5) is None
    assert queue.status("first")["attempts"] == []


def test_valid_probe_only_passes_queue_not_reviewed_cpu_execution(tmp_path):
    db = tmp_path / "new.sqlite"
    queue = ResearchQueue(db)
    queue.enqueue("full", full(), 1)
    queue.control("pause")
    assert queue.claim("stub", 5) is None  # remaining queue guards preserved
    queue.control("resume")
    # The actual CPU launcher checks its own reviewed workload after claim;
    # a passing native probe must never substitute for execution validation.
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "local_jobs.py"),
                           "--db", str(db), "work", "--owner", "cpu-stub"],
                          capture_output=True, text=True, timeout=10)
    row = queue.status("full")
    assert proc.returncode == 1 and row["status"] == "failed"
    assert row["result"] is None and row["checkpoint"] is None
    assert len(row["attempts"]) == 1
    assert "started" not in proc.stdout and "failed_attempt" in proc.stdout


def test_legacy_cpu_fixture_real_worker_unchanged(tmp_path):
    db = tmp_path / "legacy.sqlite"
    queue = Queue(db)
    queue.enqueue("cpu", cpu_fixture.make_spec(11, 2, 10), 1)
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "local_jobs.py"),
                           "--db", str(db), "work", "--owner", "cpu-stub"],
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0
    assert queue.status("cpu")["status"] == "succeeded"


def test_strict_valid_receipt_claim_is_not_completion(tmp_path):
    queue = ResearchQueue(tmp_path / "new.sqlite")
    spec = full()
    queue.enqueue("admitted", spec, 1)
    lease = queue.claim("cpu-lease-stub-not-an-executor", 5)
    assert lease.spec == spec and lease.job_id == "admitted"
    assert queue.status("admitted")["status"] == "running"
    assert queue.status("admitted")["result"] is None
    queue.release(lease, "CPU admission stub only; no execution")
