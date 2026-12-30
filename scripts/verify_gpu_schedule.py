"""Verify the offline GPU schedule through independent controller processes."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "gpu_windows"


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify(work, out):
    db = work / "ledger.sqlite"
    job = EXAMPLES / "job.json"
    base = [sys.executable, str(ROOT / "scripts" / "gpu_schedule.py"),
            "--policy", str(EXAMPLES / "policy.json"), "--db", str(db)]

    def run(*args, denied=None):
        proc = subprocess.run(base + list(args), text=True, capture_output=True, timeout=15)
        if denied:
            check(proc.returncode != 0 and denied in proc.stderr, f"expected refusal: {denied}")
            return proc.stderr.strip()
        check(proc.returncode == 0, proc.stderr.strip())
        return json.loads(proc.stdout)

    first = EXAMPLES / "first.json"
    preview = run("preview", job, first)
    check(not db.exists(), "preview created a persistent ledger")
    check(preview["admission"]["wall_seconds"] == 720 and preview["gpu"]["count"] == 1,
          "Slurm duration or count changed")
    save(out / "slurm-preview.json", preview)
    run("enqueue", job)
    before = run("status")
    run("enqueue", job)
    check(run("status") == before and before["jobs"][0]["status"] == "ready"
          and before["active_gpus"] == before["reserved_gpu_seconds"] == 0,
          "enqueue must persist a waiting job without reserving cards")
    off_hours = json.loads(first.read_text(encoding="utf-8"))
    off_hours.update(at="2026-12-11T18:00:00+08:00", expires="2026-12-11T19:00:00+08:00")
    save(work / "outside.json", off_hours)
    refusal = run("apply", job, work / "outside.json", denied="window")
    check(run("status") == before, "denied offer changed the waiting job or ledger")

    logs = []
    for fixture, saved, resumed, reason, charge in [
        ("first", 5, 0, "window", 660), ("preemption", 5, 5, "preempted", 720),
        ("finish", 12, 5, "completed", 1800),
    ]:
        receipt = run("apply", job, EXAMPLES / f"{fixture}.json")
        settled = receipt["settlement"]
        check(receipt["resumed_step"] == resumed and settled["checkpoint"]["step"] == saved,
              "unexpected checkpoint or restore position")
        check(settled["reason"] == reason and settled["charged_gpu_seconds"] == charge,
              "incorrect release or GPU charge")
        check(charge == receipt["count"] * (settled["ended_at"] - receipt["start_at"]),
              "usage does not equal granted cards times actual occupancy")
        logs.append(receipt)
    check(logs[0]["settlement"]["ended_at"] == logs[0]["release_deadline"] - 60,
          "first window did not release one minute early")
    check(logs[1]["computed_through_step"] == 8 and not logs[1]["settlement"]["checkpoint_saved"],
          "preemption incorrectly promoted unsaved work")
    final = run("status")
    check(final["active_gpus"] == 0 and final["reserved_gpu_seconds"] == 0
          and final["charged_gpu_seconds"] == 3180 and final["remaining_gpu_seconds"] == 420
          and final["jobs"][0]["status"] == "completed", "incorrect final ledger")

    # Historical delivery after a restart must reuse the original per-grant snapshot.
    for label, receipt in zip(("first", "preemption", "finish"), logs):
        check(run("apply", job, EXAMPLES / f"{label}.json") == receipt, "replay changed the receipt")
    check(run("status") == final, "replay changed the settled ledger")
    return {"mode": "offline_simulation", "scenario_sha256": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(EXAMPLES.glob("*.json"))},
            "outside_window_refusal": refusal, "duplicate_submit_and_delivery_idempotent": True,
            "grants": logs, "ending_balance": {k: final[k] for k in (
                "budget_gpu_seconds", "charged_gpu_seconds", "remaining_gpu_seconds",
                "reserved_gpu_seconds", "active_gpus")}, "final_job_state": final["jobs"][0]["status"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="New or empty evidence directory")
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error("choose a new or empty directory")
    report = {"status": "failed", "python": platform.python_version(),
              "platform": platform.system(), "observed_utc": datetime.now(timezone.utc).isoformat()}
    try:
        with tempfile.TemporaryDirectory(prefix="arl-gpu-") as tmp:
            report.update(verify(Path(tmp), out))
        report["status"] = "passed"
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        save(out / "verification.json", report)
    print(json.dumps(report["ending_balance"], indent=2))


if __name__ == "__main__":
    main()
