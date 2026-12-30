"""Exercise the public offline controller at interrupted-save and preview boundaries."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/gpu_windows"


def command(db, *args, ok=True):
    proc = subprocess.run([sys.executable, str(ROOT / "scripts/gpu_schedule.py"),
                           "--db", str(db), "--policy", str(EXAMPLE / "policy.json"), *args],
                          capture_output=True, text=True, timeout=10)
    if not ok:
        assert proc.returncode != 0
        return proc.stderr
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def altered(tmp_path, name, **changes):
    data = json.loads((EXAMPLE / name).read_text(encoding="utf-8"))
    data.update(changes)
    output = tmp_path / name
    output.write_text(json.dumps(data), encoding="utf-8")
    return output


def test_preview_leaves_existing_empty_file_untouched(tmp_path):
    db = tmp_path / "queue.sqlite"
    db.touch()
    rendered = command(db, "preview", EXAMPLE / "job.json", EXAMPLE / "first.json")
    assert rendered["kind"] == "offline_slurm_preview"
    assert db.read_bytes() == b""


def test_preempt_during_first_save_does_not_publish_partial_checkpoint(tmp_path):
    db = tmp_path / "queue.sqlite"
    interrupted = altered(tmp_path, "first.json", preempt_at="2026-12-12T00:58:30+08:00")
    event = command(db, "apply", EXAMPLE / "job.json", interrupted)
    assert event["computed_through_step"] == 5
    assert event["save_started_at"] < event["settlement"]["ended_at"]
    assert event["settlement"]["reason"] == "preempted"
    assert event["settlement"]["checkpoint"] is None
    assert event["settlement"]["charged_gpu_seconds"] == 630
    again = command(db, "apply", EXAMPLE / "job.json", EXAMPLE / "finish.json")
    assert again["resumed_step"] == 0


def test_workload_definition_and_start_time_frozen_across_processes(tmp_path):
    db = tmp_path / "queue.sqlite"
    command(db, "apply", EXAMPLE / "job.json", EXAMPLE / "first.json")
    original = command(db, "status")
    different = altered(tmp_path, "job.json", total_steps=13)
    assert "protocol" in command(db, "apply", different, EXAMPLE / "finish.json", ok=False)
    shifted = altered(tmp_path, "first.json", at="2026-12-12T00:49:00+08:00")
    command(db, "apply", EXAMPLE / "job.json", shifted, ok=False)
    assert command(db, "status") == original


@pytest.mark.parametrize("at", ["2026-12-12T00:48:00", "2026-12-12T00:48:00.5+08:00",
                                "2026-12-12T00:48:00+08:00:00.5", "2026-12-12T00:48:00.0000001Z"])
def test_ambiguous_simulated_clock_rejected_before_allocation(tmp_path, at):
    db = tmp_path / "queue.sqlite"
    bad = altered(tmp_path, "first.json", at=at)
    command(db, "apply", EXAMPLE / "job.json", bad, ok=False)
    assert not db.exists()
